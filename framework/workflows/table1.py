"""Run Table 1 tick baselines sequentially through the canonical account engine."""
from __future__ import annotations

import argparse
import fcntl
import os
from pathlib import Path

from framework import baselines, market
from framework.config import now_utc, read_json, write_json
from framework.workflows import free_research as F


def select_validation(units, summaries):
    eligible = {key: F._objective(summaries.get(key, {})) for key in units}
    eligible = {key: score for key, score in eligible.items() if score is not None}
    if not eligible:
        raise ValueError("No complete account result is eligible on Validation")
    # Stable tie break, without consulting Test.
    key = min(eligible, key=lambda key: (-eligible[key], key))
    return key


def run_rule(method, context, output, workers):
    output.mkdir(parents=True, exist_ok=True)
    profile = context["optimizer"]["execution_profile"]
    request = F.FreeResearchRequest(
        symbols=tuple(context["symbols"]),
        discovery_dates=tuple(context["discovery_dates"]),
        validation_dates=tuple(context["validation_dates"]),
        final_dates=tuple(context["final_dates"]),
        symbols_by_date=context["symbols_by_date"],
        execution_profile=profile,
        workers=workers, optuna_processes=4,
        trials_per_strategy=context["optimizer"]["trials_per_strategy"],
        optuna_seed=context["optimizer"]["seed"],
        refinement_rounds=0,
        spread_floor_bps=tuple(context["optimizer"]["spread_floor_bps"]),
        spread_floor_ticks=(),
        exit_search=True,
    )
    F._validate_dates(request)
    F._check_date_data(request, Path(context["market"]["data_root"]))
    raw = {"ofi": baselines.order_flow_imbalance,
           "book": baselines.book_imbalance}[method]()
    if request.spread_floor_bps:
        raw = F.with_spread_floor(raw, request.spread_floor_bps)
    # These controls do not make Agent path predictions.
    strategy, errors = F.validate_strategy(raw, require_path_prediction=False)
    if errors:
        raise ValueError(errors)
    write_json(output / "strategy.json", strategy)
    runtime = F.runtime_identity()
    write_json(output / "run_config.json", {
        "created_at": now_utc(), "method": method,
        "source_context": context, "runtime_identity": runtime,
        "selection": "highest complete Validation account net P&L; strategy ID breaks ties",
        "workers": workers, "optuna_processes": request.optuna_processes,
        "refinement_rounds": 0, "exit_search": True,
    })
    root = Path(context["market"]["data_root"])

    def progress(stage):
        write_json(output / "status.json", {
            "state": stage, "method": method, "pid": os.getpid(), "updated_at": now_utc()})
        print(now_utc(), method, stage, flush=True)

    progress("DISCOVERY_RUNNING")
    unit, frozen = F._optimize_strategy(
        strategy, request, request.symbols, output, F.replay_variant, root, runtime)
    write_json(output / "02_discovery/discovery.json", unit)
    if frozen is None:
        raise ValueError("Discovery produced no eligible strategy")
    progress("EXIT_SEARCH_RUNNING")
    _, frozen = F._search_exit(
        frozen, request, request.symbols, output, F.replay_variant, root)
    units = {strategy["strategy_id"]: frozen}
    write_json(output / "04_frozen_strategies.json", units)
    progress("VALIDATION_RUNNING")
    validation = F.replay_variant_batch(
        units, request.symbols, request.validation_dates, output / "05_validation", workers, root)
    write_json(output / "05_validation/summaries.json", validation)
    selected = select_validation(units, validation)
    write_json(output / "selection.json", {
        "selected_strategy_id": selected, "selected_before_test": True,
        "validation_net_pnl": F._objective(validation[selected]),
        "frozen_strategy": units[selected],
    })
    progress("TEST_RUNNING")
    final = F.replay_variant_batch(
        {selected: units[selected]}, request.symbols, request.final_dates,
        output / "06_final", workers, root)
    write_json(output / "06_final/summaries.json", final)
    if F._objective(final[selected]) is None:
        raise ValueError("Test account evaluation did not complete")
    account = final[selected]["metrics"]["portfolio"]
    write_json(output / "result.json", {
        "method": method, "selected_strategy_id": selected,
        "return_pct": account["total_return"] * 100,
        "mdd_pct": account["max_drawdown"] * 100,
        "sharpe": account["sharpe"],
        "sharpe_unavailable_reason": account.get("sharpe_unavailable_reason"),
        "account": account,
    })
    progress("COMPLETE")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--context", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--method", choices=("ofi", "book"), action="append", required=True)
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()
    if market.identity()["market_id"] != "XNAS":
        parser.error("Set FRAMEWORK_MARKET to the existing US market spec")
    context = read_json(args.context)["payload"]
    if len(set(args.method)) != len(args.method):
        parser.error("Methods must be unique")
    args.output.mkdir(parents=True, exist_ok=True)
    with (args.output / "run.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if any((args.output / name).exists() for name in args.method):
            parser.error("Use a new output directory; existing runs are preserved")
        from framework.Experiments.databento_us_split_20260918.us_research import check_memory
        plan = check_memory(1, context["symbols"],
                            [context[f"{stage}_dates"] for stage in
                             ("discovery", "validation", "final")], args.workers, 4)
        os.environ["FRAMEWORK_DATE_CHUNK"] = str(plan["date_chunk"])
        os.environ["FRAMEWORK_CONTRACT_BATCH"] = str(plan["contract_batch"])
        write_json(args.output / "queue.json", {"methods": args.method, "context": str(args.context),
                                                "memory_plan": plan})
        completed = []
        for method in args.method:
            write_json(args.output / "status.json", {
                "state": "RUNNING", "current": method, "completed": completed,
                "pid": os.getpid(), "updated_at": now_utc()})
            try:
                run_rule(method, context, args.output / method, args.workers)
            except Exception as error:
                write_json(args.output / "status.json", {
                    "state": "FAILED", "current": method, "completed": completed,
                    "error": repr(error), "updated_at": now_utc()})
                raise
            completed.append(method)
        write_json(args.output / "status.json", {
            "state": "COMPLETE", "completed": completed, "updated_at": now_utc()})


if __name__ == "__main__":
    main()
