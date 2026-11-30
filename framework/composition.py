"""2층 하네스: 1층이 동결한 규칙들을 엮은 조합 전략(composite)을 만들고 평가한다.

    규칙 모음   1층 run 의 04_frozen_strategies.json 단위들
      → 단독 평가   규칙마다 혼자 계좌 하나. composite 가 이겨야 할 기준
      → 전처리 표   코드. 규칙별 30분 칸 손익·손익 겹침·같은 종목 충돌·쓰는 자리
      → 설계        composite 안 (지금은 손으로 쓴 JSON, 나중에 Agent)
      → 안 검사 → 백테스트 → 2층 메모리에 기록 → 다음 설계로

모든 평가는 같은 계좌 프로필 하나로 돈다: trailing900 · 자리 10 · 장 마감 규칙 · 주문 지연 100ms.
1층 규칙이 0ms 로 동결됐어도 여기서는 프로필이 정한 지연으로 다시 잰다. 청산만 규칙마다 자기 것.

설계에는 Discovery 표와 Discovery·Validation net 만 준다. Final·OOS2 는 이 모듈이 돌리지 않는다.
시도마다 번호를 매겨 메모리에 남기고, 상한을 넘으면 더 돌리지 않는다. 4일치로 안을 계속 고치면
그 4일에만 맞는 조합이 나오기 때문이다.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import numpy as np
import pandas as pd

from . import canonical as K, ledger, market
from .config import TICK_ROOT, now_utc, read_json, write_json

SCHEMA = "composite_memory.v1"
STAGES = ("discovery", "validation")
MAX_ATTEMPTS = 30
BUCKET_SECONDS = 1800
SESSION = (9 * 3600, 15 * 3600 + 20 * 60)


def profile() -> dict[str, Any]:
    """2층의 계좌 프로필. 1층 탐색 CLI 기본과 같은 실행에 지연은 프로필 기본(100ms)."""
    return K.trailing900_exit_profile(max_open_orders=10, close_guard=K.CLOSE_GUARD)


def load_pool(runs: Sequence[Path]) -> tuple[dict[str, dict[str, Any]], dict[str, list[str]]]:
    """규칙 모음과 날짜. 규칙 이름은 `<run 시각>__<1층 단위 이름>`. run 끼리 날짜가 같아야 섞는다."""
    pool, dates = {}, None
    for run in map(Path, runs):
        context = read_json(run / "00_research_context.json")["payload"]
        run_dates = {stage: list(context[f"{stage}_dates"]) for stage in (*STAGES, "final")}
        if dates is not None and run_dates != dates:
            raise ValueError(f"{run.name}: 날짜 구성이 다른 run 은 한 규칙 모음에 섞지 않는다")
        dates = run_dates
        stamp = run.name.rsplit("_", 1)[-1]
        # --symbol 로 돈 run 은 unit 에 날짜별 종목이 없다. 그때는 run 전체 종목을 모든 날에 쓴다
        by_date = context.get("symbols_by_date") or {
            d: list(context["symbols"]) for days in run_dates.values() for d in days}
        for key, unit in read_json(run / "04_frozen_strategies.json")["payload"]["units"].items():
            pool[f"{stamp}__{key}"] = {"symbols_by_date": by_date, **unit}
    if not pool:
        raise ValueError("규칙 모음이 비었다")
    return pool, dates


def _seconds(clock: str) -> float:
    h, m = clock.split(":")[:2]
    return int(h) * 3600 + int(m) * 60.0


def check(spec: Mapping[str, Any], pool: Mapping[str, Any]) -> tuple[list[str], dict[str, Any]]:
    """안 하나를 검사한다. 문제 목록과, 엔진에 넘길 `{규칙: {"windows": [(초, 초)]}}` 를 돌려준다.

    안 모양: {"name": "...", "members": {"<규칙>": {"windows": [["09:00", "10:30"]]}}}.
    windows 를 빼면 종일. 시간대는 새 진입만 막는다.
    """
    problems, members = [], {}
    if not isinstance(spec.get("name"), str) or not spec["name"].strip():
        problems.append("name 이 없다")
    given = spec.get("members")
    if not isinstance(given, Mapping) or not given:
        return problems + ["members 가 비었다"], {}
    for rule, item in given.items():
        if rule not in pool:
            problems.append(f"없는 규칙: {rule}")
            continue
        windows = []
        for window in (item or {}).get("windows") or []:
            try:
                start, end = (_seconds(str(w)) for w in window)
            except (TypeError, ValueError):
                problems.append(f"{rule}: 시간대 형식이 HH:MM 쌍이 아니다: {window}")
                continue
            if not SESSION[0] <= start < end <= SESSION[1]:
                problems.append(f"{rule}: 시간대 {window} 가 09:00~15:20 안의 [시작, 끝) 이 아니다")
                continue
            windows.append((start, end))
        members[rule] = {"windows": windows}
    return problems, members


def replay(composites: Mapping[str, Mapping[str, Any]], pool: Mapping[str, Mapping[str, Any]],
           dates: Sequence[str], output: Path, workers: int, root: Path,
           symbols: Sequence[str] | None = None) -> tuple[dict[str, Any], pd.DataFrame]:
    """composite 들을 한 번의 원본 로드로 재생한다. 요약과 체결 원장(FILLED 행)을 돌려준다."""
    rules = sorted({rule for members in composites.values() for rule in members})
    allowed = None if symbols is None else set(symbols)
    contracts, members, table, overrides = {}, {}, {}, {}
    for rule in rules:
        unit = pool[rule]
        contracts[rule] = unit["contract"]
        members[rule] = {d: [s for s in unit["symbols_by_date"][d] if allowed is None or s in allowed]
                         for d in dates}
        rolling = {p["name"]: float(unit["parameters"][p["name"]])
                   for p in unit["strategy"]["parameters"] if p["kind"] == "rolling_quantile"}
        if rolling:
            table.update({f"{rule}:{s}:{d}": rolling for d in dates for s in members[rule][d]})
        overrides[rule] = ledger.exit_job_fields(unit["execution_profile"]["exit"])
    frames = []
    output = Path(output)
    manifest = K.run_backtest(contracts, members, list(dates), output / "ledger.parquet",
                              canonical=profile(), parameter_table=table, workers=workers, root=root,
                              exit_overrides=overrides, composites=composites, frame_sink=frames.append)
    frame = frames.pop() if frames else pd.read_parquet(output / "ledger.parquet")
    # 결정이 하나도 없으면 원장 기본 칼럼뿐이라 member_id 가 없다
    if "member_id" not in frame:
        frame["member_id"] = pd.Series(index=frame.index, dtype=object)
    return manifest["portfolio"], frame[frame["status"] == "FILLED"].copy()


def _result(summary: Mapping[str, Any], filled: pd.DataFrame) -> dict[str, Any]:
    by_member = filled.groupby("member_id")["net_pnl_krw"].agg(["sum", "size"])
    return {"net_pnl_krw": float(summary["net_pnl_krw"]), "fills": int(summary["fills"]),
            "state": summary["state"], "max_drawdown": summary.get("max_drawdown"),
            "by_member": {str(m): {"net_pnl_krw": float(r["sum"]), "fills": int(r["size"])}
                          for m, r in by_member.iterrows()}}


def trace(filled: pd.DataFrame) -> dict[str, Any]:
    """단독 평가 체결 원장에서 설계용 표를 만든다. 규칙마다 혼자 돈 결과라 서로 영향이 없다.

    - buckets: 규칙 × 30분 칸 (체결 시각 기준) 의 net·체결 수
    - overlap: 규칙 쌍의 (날짜, 30분 칸) net 상관. 낮을수록 서로 다른 때에 번다
    - conflicts: 규칙 쌍이 같은 종목을 같은 때에 들고 있던 횟수. 한 계좌에선 한쪽만 든다
    - slots: 규칙 × 30분 칸 의 평균 보유 포지션 수. 자리 10개를 얼마나 쓰나
    """
    if filled.empty:
        return {"bucket_seconds": BUCKET_SECONDS, "buckets": {}, "overlap": {}, "conflicts": {}, "slots": {}}
    f = filled.assign(start=filled["fill_time"] % 86400, end=filled["exit_time"] % 86400)
    f["bucket"] = ((f["start"] - SESSION[0]) // BUCKET_SECONDS).astype(int)
    label = {b: f"{(SESSION[0] + b * BUCKET_SECONDS) // 3600:02d}:{(b * BUCKET_SECONDS // 60) % 60:02d}"
             for b in range(int(np.ceil((SESSION[1] - SESSION[0]) / BUCKET_SECONDS)))}
    rules = sorted(f["member_id"].unique())
    buckets = {r: {label[b]: {"net_pnl_krw": float(g["net_pnl_krw"].sum()), "fills": len(g)}
                   for b, g in f[f["member_id"] == r].groupby("bucket")} for r in rules}
    grid = f.pivot_table(index=["date", "bucket"], columns="member_id", values="net_pnl_krw",
                         aggfunc="sum", fill_value=0.0)
    corr = grid.corr()
    overlap = {f"{a}|{b}": (None if pd.isna(corr.loc[a, b]) else float(corr.loc[a, b]))
               for i, a in enumerate(rules) for b in rules[i + 1:]}
    held = f[["member_id", "symbol", "date", "start", "end"]]
    pairs = held.merge(held, on=["symbol", "date"])
    pairs = pairs[(pairs["member_id_x"] < pairs["member_id_y"])
                  & (pairs["start_x"] < pairs["end_y"]) & (pairs["start_y"] < pairs["end_x"])]
    conflicts = {f"{a}|{b}": int(n) for (a, b), n in pairs.groupby(["member_id_x", "member_id_y"]).size().items()}
    days = max(1, f["date"].nunique())
    slots = {}
    for r in rules:
        g = f[f["member_id"] == r]
        slots[r] = {}
        for b, name in label.items():
            lo = SESSION[0] + b * BUCKET_SECONDS
            used = (np.minimum(g["end"], lo + BUCKET_SECONDS) - np.maximum(g["start"], lo)).clip(lower=0).sum()
            if used > 0:
                slots[r][name] = float(used / BUCKET_SECONDS / days)
    return {"bucket_seconds": BUCKET_SECONDS, "buckets": buckets, "overlap": overlap,
            "conflicts": conflicts, "slots": slots}


def _features(node: Any) -> set[str]:
    if isinstance(node, Mapping):
        found = {str(node["primitive_id"])} if "primitive_id" in node else set()
        return found.union(*(_features(v) for v in node.values()))
    if isinstance(node, list):
        return set().union(*(_features(v) for v in node))
    return set()


def _rule_record(rule: str, unit: Mapping[str, Any]) -> dict[str, Any]:
    strategy = unit["strategy"]
    return {"rule": rule, "strategy_id": strategy["strategy_id"], "hypothesis_id": strategy["hypothesis_id"],
            "title": strategy.get("title"), "features": sorted(_features(strategy["entry_expression"])),
            "exit": unit["execution_profile"]["exit"].get("exit_catalog_choice")}


def load_memory(path: Path) -> dict[str, Any]:
    return read_json(path) if Path(path).is_file() else {"schema": SCHEMA, "rules": {}, "attempts": []}


def singles(pool, dates, output, memory, workers, root, symbols=None) -> dict[str, Any]:
    """규칙마다 혼자 평가한다 (한 번만). Discovery 체결 원장으로 전처리 표를 만든다."""
    output = Path(output)
    if all(stage in memory["rules"].get(rule, {}) for rule in pool for stage in STAGES) \
            and (output / "trace.json").is_file():
        return read_json(output / "trace.json")
    alone = {rule: {rule: {}} for rule in pool}
    for stage in STAGES:
        summaries, filled = replay(alone, pool, dates[stage], output / "singles" / stage, workers, root, symbols)
        for rule in pool:
            record = memory["rules"].setdefault(rule, _rule_record(rule, pool[rule]))
            record[stage] = _result(summaries[rule], filled[filled["contract_id"] == rule])
            record[stage].pop("by_member")
        if stage == "discovery":
            write_json(output / "trace.json", trace(filled))
    return read_json(output / "trace.json")


def run(runs: Sequence[Path], output: Path, designer: Callable[[dict[str, Any]], list[dict[str, Any]]], *,
        rounds: int = 1, max_attempts: int = MAX_ATTEMPTS, workers: int = 8, root: Path = TICK_ROOT,
        symbols: Sequence[str] | None = None) -> dict[str, Any]:
    """하네스 루프. 매 라운드 설계 → 검사 → Discovery·Validation 백테스트 → 메모리 기록.

    `designer(context)` 는 안 목록을 돌려준다. context 는 규칙 기록, 전처리 표, 지난 시도.
    composite 는 단독 규칙 중 Validation net 1등을 이겨야 `beats_best_single` 이 참이 된다.
    """
    output = Path(output)
    root = Path(market.data_root(root))
    pool, dates = load_pool(runs)
    memory_path = output / "composite_memory.json"
    memory = load_memory(memory_path)
    memory.update(runs=[str(r) for r in runs], dates={s: dates[s] for s in STAGES},
                  profile_id=profile()["profile_id"], order_latency_ms=profile()["portfolio"]["order_latency_ms"])
    table = singles(pool, dates, output, memory, workers, root, symbols)
    write_json(memory_path, memory)
    best = max(pool, key=lambda r: memory["rules"][r]["validation"]["net_pnl_krw"])
    for number in range(rounds):
        specs = designer({"rules": memory["rules"], "trace": table, "attempts": memory["attempts"],
                          "round": number, "attempts_left": max_attempts - len(memory["attempts"])})
        if not specs:
            break
        accepted = {}
        for spec in specs:
            if len(memory["attempts"]) >= max_attempts:
                break
            problems, members = check(spec, pool)
            attempt = {"attempt": len(memory["attempts"]) + 1, "round": number, "created_at": now_utc(),
                       "name": spec.get("name"), "members": spec.get("members"), "note": spec.get("note")}
            if problems:
                attempt.update(state="REJECTED", problems=problems)
            else:
                accepted[f"C{attempt['attempt']:03d}"] = (attempt, members)
            memory["attempts"].append(attempt)
        for stage in STAGES if accepted else ():
            summaries, filled = replay({cid: members for cid, (_, members) in accepted.items()}, pool,
                                       dates[stage], output / "attempts" / f"round_{number:02d}" / stage,
                                       workers, root, symbols)
            for cid, (attempt, _) in accepted.items():
                attempt.update(state="EVALUATED", composite_id=cid)
                attempt[stage] = _result(summaries[cid], filled[filled["contract_id"] == cid])
        for attempt, _ in accepted.values():
            attempt["best_single"] = {"rule": best, "validation_net_pnl_krw":
                                      memory["rules"][best]["validation"]["net_pnl_krw"]}
            attempt["beats_best_single"] = (attempt["validation"]["net_pnl_krw"]
                                            > attempt["best_single"]["validation_net_pnl_krw"])
        write_json(memory_path, memory)
        if len(memory["attempts"]) >= max_attempts:
            break
    return memory


def file_designer(path: Path) -> Callable[[dict[str, Any]], list[dict[str, Any]]]:
    """손으로 쓴 안 파일(JSON 목록)을 첫 라운드에 한 번 낸다. Agent 가 붙기 전 하네스 확인용."""
    def design(context):
        return list(read_json(Path(path))) if context["round"] == 0 else []
    return design
