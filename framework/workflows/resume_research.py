"""Resume an interrupted research run from saved Discovery or frozen strategies.

The original stages and source files stay intact. A live Refinement export can
preserve completed candidates; without an export, partial refinement runs again.
Use spawn to avoid inheriting native-library locks from earlier replay stages.
"""
from __future__ import annotations

from framework.agents import journal

import argparse
import fcntl
import multiprocessing
import os
import sys
from dataclasses import replace
from pathlib import Path

from ..evaluation.results import account_counts
from . import free_research as F
from .. import market, memory
from ..agents.runtime import AgentCallError, CodexAgentRunner
from ..config import REPO, TICK_ROOT, now_utc, read_json, sha256_file, write_json
from ..contracts.artifacts import create_artifact, read_artifact, write_artifact


class RetryRunner(CodexAgentRunner):
    def run(self, **kwargs):
        for attempt in range(3):
            try:
                return super().run(**kwargs)
            except AgentCallError as error:
                print(f"Agent attempt {attempt + 1}: {error.code}", flush=True)
                if error.code != "INVALID_RESPONSE" or attempt == 2:
                    raise


def request_from(context, workers, unit_concurrency: int = 1, agent_timeout: int | None = None):
    p = context["payload"]
    profile = p["optimizer"]["execution_profile"]
    return F.FreeResearchRequest(
        symbols=tuple(p["symbols"]),
        discovery_dates=tuple(p["discovery_dates"]),
        validation_dates=tuple(p["validation_dates"]),
        final_dates=tuple(p["final_dates"]),
        **{f"{stage}_symbols": tuple(p["stage_symbols"][stage]["symbols"])
           for stage in ("discovery", "validation", "final")},
        model=p["agent"]["model"], effort=p["agent"]["effort"],
        # 900초로는 정제 호출이 끊긴다 — 정제 Agent 는 부모 발굴 원장의 손실 구간·feature별
        # 손익·청산 사유를 함께 읽어 프롬프트가 가설 생성보다 훨씬 길다 (실측: 생성 40초,
        # 정제 900초 초과). 운영값이라 결과를 바꾸지 않으므로 재개할 때 늘릴 수 있다.
        agent_timeout_seconds=int(agent_timeout or p["agent"]["timeout_seconds"]),
        workers=workers,
        # 벽시계만 바꾸는 값이라 원본과 달라도 된다. 시도 횟수 N 은 그대로다
        unit_concurrency=int(unit_concurrency),
        trials_per_strategy=p["optimizer"]["trials_per_strategy"],
        save_discovery_equity=p["optimizer"].get("save_discovery_equity", True),
        market_discovery=p.get("market_discovery", False),
        optuna_processes=p["optimizer"]["processes"],
        optuna_seed=p["optimizer"]["seed"],
        spread_floor_bps=tuple(p["optimizer"]["spread_floor_bps"]),
        spread_floor_ticks=tuple(p["optimizer"].get("spread_floor_ticks") or ()),
        # 분위 문턱은 계약에서 되짚을 수 없다. 안 살리면 비용 게이트가 통째로 사라진다
        spread_floor_quantiles=tuple(p["optimizer"].get("spread_floor_quantiles") or ()),
        # 실행 프로필도 되짚지 않고 그대로 쓴다. 되짚으면 통화·세션·마감 시각을 잃는다
        execution_profile=profile,
        refinement_rounds=p["refinement"]["rounds"],
        refinement_judgment_dates=tuple(p["refinement"].get("judgment_dates", ())),
        refinement_beam=int(p["refinement"].get("beam", 1)),
        refinement_beam_rounds=int(p["refinement"].get("beam_rounds", 1)),
        refinement_max_proposals=p["refinement"]["max_proposals_per_branch"],
        refinement_trials_per_strategy=p["refinement"].get(
            "trials_per_strategy", p["optimizer"]["trials_per_strategy"]),
        refinement_populations=tuple(p["refinement"]["populations"]),
        memory_path=p["memory"]["path"],
        memory_past_only=p["memory"]["past_only"],
        portfolio_mode=("compound" if profile["portfolio"]["equity_fraction"] is not None
                        else "fixed"),
        exit_profile=("ask1" if profile["exit"].get("posted_at_entry")
                      else "trailing900" if profile["exit"].get("stop_gross_bps") is None else "trailing"),
        exit_search=bool((p["optimizer"].get("exit_search") or {}).get("enabled", False)),
        max_open_orders=profile["portfolio"].get("max_open_orders"),
        close_guard=profile["portfolio"].get("close_guard") is not None,
        variants_per_hypothesis=p.get("variants_per_hypothesis"),
        symbols_by_date=p.get("symbols_by_date"),
    )


def original_memory(context):
    identity = context["payload"]["memory"]
    entries = memory.load(identity["path"])
    if memory.fingerprint(entries) != identity["sha256"]:
        # Later sibling runs may have appended entries after this run stopped.
        later = set()
        for path in Path(identity["path"]).parent.glob("*/research_run.json"):
            if read_json(path)["created_at"] > context["created_at"]:
                later.add(path.parent.name)
        entries = [entry for entry in entries if entry["run"] not in later]
    if memory.fingerprint(entries) != identity["sha256"]:
        raise ValueError("Cannot recover the exact original Agent memory")
    return entries


def discovery_parents(knowledge, discovery, execution_profile, symbols_by_date=None, exit_search=None,
                      exit_search_root=None):
    """발굴 격자에서 부모를 다시 만든다. 청산 탐색이 돌았으면 그 선택을 다시 입힌다.

    청산을 다시 입히지 않으면 탐색한 시간이 조용히 버려진다 — research_20260929T084919Z 가
    그렇게 됐다. 네 부모 전부 0.1% 를 골랐는데(기준 0.2% 의 3~5배) 재개가 기준 청산으로
    되돌려 검증·Final 을 돌았다.
    """
    strategies = {s["strategy_id"]: s for s in knowledge["payload"]["strategies"]}
    searched = (exit_search or {}).get("payload", {}).get("units", {}) if exit_search else {}
    parents = {}
    for key, unit in discovery["payload"]["units"].items():
        if unit["selected_variant_id"] is None:
            continue
        selected = next(c for c in unit["candidates"]
                        if c["variant_id"] == unit["selected_variant_id"])
        frozen = F._frozen_strategy(strategies[key], selected["parameters"], execution_profile, symbols_by_date)
        if frozen["variant_id"] != selected["variant_id"]:
            raise ValueError(f"Saved variant identity mismatch: {key}")
        parents[key] = {**frozen, "discovery_summary": selected["summary"]}
        chosen = (searched.get(key) or {}).get("selected_exit")
        if chosen and chosen != F.EXIT_SEARCH_BASE:
            cells = None if exit_search_root is None else Path(exit_search_root) / key / "cells"
            parents[key] = _reapply_exit(parents[key], searched[key], cells)
    return parents


def _reapply_exit(parent, unit, cells_root):
    """청산 탐색이 고른 칸의 실행 프로필을 부모에 되돌려 놓는다. 재생은 하지 않는다."""
    from .. import exits

    chosen = unit["selected_exit"]
    base = parent["execution_profile"]
    for choice in exits.exit_grid():
        if exits.exit_choice_id(choice) != chosen:
            continue
        profile = exits.apply_exit_choice(base, choice)
        if profile["profile_id"] != unit["selected_profile_id"]:
            raise ValueError(f"Saved exit profile mismatch: {chosen} "
                             f"원본={unit['selected_profile_id']} 지금={profile['profile_id']}")
        summary = None if cells_root is None else F._read_summary(cells_root / chosen / "summary.json")
        return {**parent, "execution_profile": profile,
                **({"discovery_summary": summary} if summary else {}),
                "exit_search": {key: unit[key] for key in ("selected_exit", "cells", "base_net_pnl_krw",
                                                           "selected_net_pnl_krw")}}
    raise ValueError(f"Saved exit choice is not in this market's grid: {chosen}")


def capture_live_refinement(output, limit=40):
    """Called inside the original process to export its existing strategies.

    This does not reconstruct or regenerate Agent proposals. It requires the
    original _run_refinement frame and the saved user-limit record.
    """
    output = Path(output).resolve()
    matches = []
    for frame in sys._current_frames().values():
        while frame is not None:
            if (frame.f_code.co_name == "_run_refinement"
                    and Path(frame.f_locals.get("output", "/")).resolve() == output):
                matches.append(frame.f_locals.copy())
            frame = frame.f_back
    if len(matches) != 1:
        raise ValueError("The original live Refinement frame is required")
    local = matches[0]
    pause = read_json(output / "refinement_limit_pause.json")
    if pause["pid"] != os.getpid() or pause["requested_limit"] != limit:
        raise ValueError("Pause record does not match this process and limit")
    if (output / "04_frozen_strategies.json").exists():
        raise ValueError("Frozen strategies already exist")
    completed = pause["completed_studies"][:limit]
    if len(completed) != limit:
        raise ValueError("The requested candidate prefix is not complete")
    selected = {}
    excluded = []
    for relative in completed:
        path = output / relative
        snapshot = read_json(path)
        trials = snapshot["trials"]
        if (len(trials) < snapshot["trial_budget"] or
                any(t["state"] not in {"COMPLETE", "FAIL", "PRUNED"} for t in trials)):
            raise ValueError(f"Candidate is unfinished: {path.parent.name}")
        candidate_id = path.parent.name
        frozen = local["refined_units"].get(candidate_id)
        if frozen is None:
            if any(t["state"] == "COMPLETE" for t in trials):
                raise ValueError(f"Successful candidate missing from memory: {candidate_id}")
            excluded.append(candidate_id)
            continue
        matching = [t for t in trials if t["variant_id"] == frozen["variant_id"]
                    and t["state"] == "COMPLETE"]
        if not matching or read_json(matching[0]["summary_path"]) != frozen["discovery_summary"]:
            raise ValueError(f"Saved result differs from live strategy: {candidate_id}")
        if F._objective(frozen["discovery_summary"]) is None:
            raise ValueError(f"Invalid Discovery objective: {candidate_id}")
        selected[candidate_id] = frozen
    units = {**local["parents"], **selected}
    parents = {"research_context": local["context_id"],
               "knowledge_strategy_set": local["strategy_set_id"],
               "direct_net_discovery_set": local["discovery_id"]}
    refinement = create_artifact("refined_strategy_set", {
        "state": "REFINEMENT_STOPPED_USER_LIMIT", "candidate_limit": limit,
        "processed_candidate_count": limit, "refined_candidate_count": len(selected),
        "parent_retained_count": len(local["parents"]),
        "excluded_failed_candidates": excluded, "completed_studies": completed,
        "recovered_from_pid": os.getpid(), "units": units,
        "selection_policy": "KEEP_ORIGINAL_PARENTS_AND_SUCCESSFUL_FIRST_N_CANDIDATES",
    }, parents=parents)
    frozen = create_artifact("frozen_strategy_set", {
        "state": "STRATEGIES_FROZEN", "frozen_before_validation": True, "units": units,
    }, parents={**parents, "refined_strategy_set": refinement["artifact_id"]})
    write_artifact(output / "03_refinement/refinement_artifact.json", refinement)
    write_artifact(output / "04_frozen_strategies.json", frozen)
    write_json(output / "live_refinement_export.json", {
        "created_at": now_utc(), "pid": os.getpid(), "candidate_limit": limit,
        "frozen_artifact_id": frozen["artifact_id"], "frozen_count": len(units),
        "runtime_identity": local["runtime"],
        "export_code_sha256": sha256_file(Path(__file__)),
    })
    return frozen


def check_market(context):
    """이 프로세스의 시장이 원본과 같은지. 다르면 한국 카탈로그로 조용히 이어 도는 사고가 난다.

    원본에 기록이 없으면(구 run) 한국장으로 돈 것이므로 지금도 한국장이어야 한다.
    """
    saved = context["payload"].get("market") or {"market_id": "KRX"}
    now = market.identity()
    for key in ("market_id", "catalog_sha256", "observation_profile_sha256",
                "workflow_policy_sha256", "fee_bps"):
        if key in saved and saved[key] != now.get(key):
            raise ValueError(
                f"시장이 원본과 다르다: {key} 원본={saved[key]} 지금={now.get(key)}. "
                f"{market.ENV} 로 원본과 같은 spec 을 주고 다시 실행해라")
    return now


@journal.record_run
def resume(output, workers, inspect_only=False, *, allow_framework_update=False,
           oos2_start=None, oos2_end=None, oos2_root=None, root=None, unit_concurrency=1,
           agent_timeout=None):
    # 데이터 뿌리. 한국장이 아닌 시장을 재개할 때만 준다(기본은 정본 TICK_ROOT)
    root = Path(root) if root is not None else market.data_root(TICK_ROOT)
    output = Path(output).resolve()
    context = read_artifact(output / "00_research_context.json")
    knowledge = read_artifact(output / "01_knowledge_strategies.json")
    discovery = read_artifact(output / "02_discovery/discovery_artifact.json")
    runtime = F.runtime_identity()
    previous = context["payload"]["runtime_identity"]
    for key in ("framework_code_sha256", "canonical_profile_sha256", "python", "dependencies"):
        if runtime[key] != previous[key]:
            if key == "framework_code_sha256" and allow_framework_update:
                exported = read_json(output / "live_refinement_export.json")
                frozen = read_artifact(output / "04_frozen_strategies.json")
                if (exported["runtime_identity"] != previous or
                        exported["frozen_artifact_id"] != frozen["artifact_id"]):
                    raise ValueError("Export provenance differs from the original run")
                continue
            raise ValueError(f"Original runtime mismatch: {key}")
    if bool(oos2_start) != bool(oos2_end):
        raise ValueError("Both OOS2 start and end are required")
    dates = []
    if oos2_start:
        if oos2_start > oos2_end or oos2_start <= max(context["payload"]["final_dates"]):
            raise ValueError("OOS2 must follow Final")
        oos2_root = Path(oos2_root or REPO / "data/nas_orderbook_preprocessed")
        dates = sorted(p.name for p in oos2_root.iterdir() if p.is_dir()
                       and len(p.name) == 8 and p.name.isdigit()
                       and oos2_start <= p.name <= oos2_end)
        if not dates:
            raise ValueError("No OOS2 dates found")
    check_market(context)
    request = request_from(context, workers, unit_concurrency=unit_concurrency,
                           agent_timeout=agent_timeout)
    frozen_path = output / "04_frozen_strategies.json"
    recovered_memory = None if frozen_path.exists() else original_memory(context)
    exit_search_path = output / "02_discovery/exit_search_artifact.json"
    exit_search = read_artifact(exit_search_path) if exit_search_path.exists() else None
    parents = discovery_parents(
        knowledge, discovery, context["payload"]["optimizer"]["execution_profile"], request.symbols_by_date,
        exit_search=exit_search, exit_search_root=output / "02_discovery/exit_search")
    if inspect_only:
        print({"output": str(output), "resume_stage": "VALIDATION" if frozen_path.exists()
               else "REFINEMENT", "discovery_parents": len(parents),
               "original_memory_entries": None if recovered_memory is None
               else len(recovered_memory), "runtime_match": runtime == previous,
               "oos2_dates": dates}, flush=True)
        return
    if (output / "research_run.json").exists():
        raise ValueError("Run already has a terminal artifact")

    status = {"pid": os.getpid(), "started_at": now_utc(), "workers": workers,
              "multiprocessing_start_method": multiprocessing.get_start_method(),
              "original_framework_code_sha256": previous["framework_code_sha256"],
              "resume_script_sha256": sha256_file(Path(__file__))}
    write_json(output / "resume_runtime.json", {
        "created_at": now_utc(), "original_runtime_identity": previous,
        "evaluation_runtime_identity": runtime,
        "allow_framework_update": allow_framework_update, "oos2_dates": dates,
    })

    def progress(state, **details):
        status.update(state=state, updated_at=now_utc(), **details)
        write_json(output / "resume_status.json", status)
        write_json(output / "status.json", status)
        print(status["updated_at"], state, details, flush=True)

    validation_cache = {}
    try:
        if frozen_path.exists():
            frozen = read_artifact(frozen_path)
            refinement = read_artifact(output / "03_refinement/refinement_artifact.json")
        else:
            attempt = output / "resume_refinement"
            if attempt.exists():
                raise ValueError("A previous resume_refinement attempt exists")
            attempt.mkdir()
            snapshot = attempt / "agent_memory_at_start.json"
            memory.save(snapshot, recovered_memory)
            progress("REFINEMENT_RUNNING", note="Original partial refinement preserved",
                     attempt_output=str(attempt), discovery_parents=len(parents))
            refinement = F._run_refinement(
                replace(request, memory_path=str(snapshot)), attempt,
                symbols=F._stage_symbols(request)["discovery"], parents=parents,
                context_id=context["artifact_id"], strategy_set_id=knowledge["artifact_id"],
                discovery_id=discovery["artifact_id"],
                runner=RetryRunner(timeout_seconds=request.agent_timeout_seconds),
                replay=F.replay_variant, root=root, runtime=runtime,
                judgment_symbols=F._stage_symbols(request)["validation"], validation_cache=validation_cache)
            write_artifact(output / "03_refinement/refinement_artifact.json", refinement)
            frozen = create_artifact("frozen_strategy_set", {
                "state": "STRATEGIES_FROZEN",
                "frozen_before_validation": not refinement["payload"].get("validation_used_during_refinement", False),
                "frozen_before_final": True,
                "units": refinement["payload"]["units"],
            }, parents={"research_context": context["artifact_id"],
                        "knowledge_strategy_set": knowledge["artifact_id"],
                        "direct_net_discovery_set": discovery["artifact_id"],
                        "refined_strategy_set": refinement["artifact_id"]})
            write_artifact(frozen_path, frozen)

        units = frozen["payload"]["units"]
        validation_path = output / "05_validation/validation_artifact.json"
        if validation_path.exists():
            validation = read_artifact(validation_path)
            if validation["parents"]["frozen_strategy_set"] != frozen["artifact_id"]:
                raise ValueError("Validation belongs to a different frozen set")
        else:
            progress("VALIDATION_RUNNING", frozen_count=len(units))
            summaries = F.replay_stage(
                units, F._stage_symbols(request)["validation"], request.validation_dates,
                output / "05_validation", workers, root, validation_cache=validation_cache)
            validation = create_artifact("validation_replay_set", {
                "state": "VALIDATION_COMPLETE", "units": summaries, "strategy_changed": False,
            }, parents={"research_context": context["artifact_id"],
                        "frozen_strategy_set": frozen["artifact_id"]})
            write_artifact(validation_path, validation)

        progress("OOS_RUNNING", frozen_count=len(units),
                 validation_count=len(validation["payload"]["units"]))
        summaries = F.replay_stage(
            units, F._stage_symbols(request)["final"], request.final_dates,
            output / "06_final", workers, root, batch_name="resume_batch")
        final = create_artifact("final_replay_set", {
            "state": "FINAL_COMPLETE", "units": summaries,
            "strategy_changed_after_freeze": False, "validation_used_for_selection": False,
            "selection_scope": "FINAL_EVALUATION_SET",
            "validation_used_during_refinement": refinement["payload"].get("validation_used_during_refinement", False),
        }, parents={"research_context": context["artifact_id"],
                    "frozen_strategy_set": frozen["artifact_id"],
                    "validation_replay_set": validation["artifact_id"]})
        write_artifact(output / "06_final/final_artifact.json", final)
        from ..agents.refinement import currency
        memory.update(request.memory_path, memory.entries_from(
            output.name, units, validation["payload"]["units"], root=output, currency=currency()))
        artifacts = {a["kind"]: a["artifact_id"] for a in
                     (context, knowledge, discovery, refinement, frozen, validation, final)}
        final_accounts = account_counts(summaries)
        run = create_artifact("free_research_run", {
            "final_accounts": final_accounts,
            "state": "FINAL_COMPLETE", "created_at": now_utc(),
            "strategy_count": len(knowledge["payload"]["strategies"]),
            "discovery_frozen_strategy_count": len(parents),
            "refined_strategy_count": refinement["payload"]["refined_candidate_count"],
            "frozen_strategy_count": len(units),
            "rejected_strategy_count": len(knowledge["payload"]["rejected"]),
            "artifacts": artifacts,
        }, parents=artifacts)
        write_artifact(output / "research_run.json", run)
        progress("FINAL_COMPLETE", oos_count=len(summaries), final_accounts=final_accounts,
                 backtest_errors=sum(s["state"] != "BACKTEST_COMPLETE" for s in summaries.values()))
        if dates:
            from . import oos2
            progress("OOS2_RUNNING", frozen_count=len(units), dates=dates)
            extra = oos2.run(output, dates, oos2_root, TICK_ROOT, workers=workers)
            progress(extra["payload"]["state"], oos2_count=len(extra["payload"]["units"]))
    except Exception as error:
        progress("ERROR", error=repr(error))
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--workers", type=int, default=12)
    parser.add_argument("--inspect", action="store_true")
    parser.add_argument("--unit-concurrency", type=int, default=1,
                        help="unit 을 몇 개 겹쳐 돌릴지. 시도 횟수는 그대로고 벽시계만 준다")
    parser.add_argument("--agent-timeout", type=int, default=2700,
                        help="Agent 호출 한도(초). 정제는 프롬프트가 길어 900초로는 끊긴다")
    parser.add_argument("--allow-framework-update", action="store_true",
                        help="Use updated evaluation code only with a verified live export")
    parser.add_argument("--oos2-start")
    parser.add_argument("--oos2-end")
    parser.add_argument("--oos2-root", type=Path)
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("workers must be positive")
    # 시장 설정은 FRAMEWORK_MARKET 으로 워커까지 따라가므로 spawn 이어도 안전하다
    multiprocessing.set_start_method("spawn", force=True)
    options = dict(allow_framework_update=args.allow_framework_update,
                   oos2_start=args.oos2_start, oos2_end=args.oos2_end,
                   oos2_root=args.oos2_root, unit_concurrency=args.unit_concurrency,
                   agent_timeout=args.agent_timeout)
    if args.inspect:
        resume(args.output, args.workers, True, **options)
    else:
        with ((args.output / "resume.lock").open("a") as lock,
              (args.output / "run.lock").open("a") as run_lock):
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(run_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            resume(args.output, args.workers, **options)


if __name__ == "__main__":
    main()
