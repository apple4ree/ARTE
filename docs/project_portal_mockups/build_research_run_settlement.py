"""전종목 탐색 run 의 중간 결산을 포털에 올린다. run 이 도는 동안 N초마다 다시 만든다.

run 디렉터리의 status.json · run.log · 단계별 summary.json · 원장을 읽기만 한다.
결과: hybrid_site/research-run-settlement/<run>.json 과 index.json. research-run-settlement.html 이 읽는다.

- 양수 = 그 구간 계좌 순손익(net_pnl_krw) > 0. 승률 = 양수 수 ÷ 총 알고리즘 수
- 장중 곡선은 performance-intraday 와 같은 5분 칸 78개에 그 구간 날짜들을 겹쳐 담는다. 값은 청산 시각 기준 계좌 순손익(원)
- 발굴은 청산 탐색이 끝난 부모면 고른 청산의 발굴 날 결과, 아니면 Optuna 가 고른 variant 결과

    .venv/bin/python docs/project_portal_mockups/build_research_run_settlement.py <run_dir> --every 300
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq

SITE = Path(__file__).parent / "hybrid_site"
OUT = SITE / "research-run-settlement"
BIN_MINUTES = 5
BINS = 390 // BIN_MINUTES
SESSION_START = 9 * 3600           # 원장 시각은 한국 시각을 그대로 epoch 초로 적었다
STAGES = (("validation", "05_validation"), ("final", "06_final"), ("oos2", "07_oos2"))
LOG_LINE = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})\S* ([A-Z0-9_]+) (.*)$")


def read(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def payload(path):
    return (read(path) or {}).get("payload")


def result(summary):
    """summary.json 하나 → (보일 값, 원장 출처). 끝나지 않은 재생이면 (None, None)."""
    if not isinstance(summary, dict) or summary.get("state") != "BACKTEST_COMPLETE":
        return None, None
    metrics = summary.get("metrics") or {}
    portfolio = metrics.get("portfolio") or {}
    if portfolio.get("net_pnl_krw") is None:
        return None, None
    shown = {"net": round(float(portfolio["net_pnl_krw"])), "fills": int(metrics.get("fills") or 0),
             "complete": portfolio.get("state") == "COMPLETE"}
    source = (summary.get("ledger"), summary.get("ledger_contract_id"))
    return shown, (source if all(source) else None)


def curve_key(ledger, contract):
    try:
        stamp = Path(ledger).stat().st_mtime_ns
    except OSError:
        return None
    return hashlib.sha1(f"{ledger}|{contract}|{stamp}".encode()).hexdigest()[:16]


def read_curves(ledger, contracts):
    columns = ["contract_id", "status", "symbol", "exit_time", "net_pnl_krw"]
    if not set(columns) <= set(pq.read_schema(ledger).names):  # 체결이 하나도 없는 원장은 청산 열이 없다
        empty = [0] * BINS
        return {c: {"cum_net": empty, "fills": empty, "total_net": 0, "total_fills": 0, "symbols": 0} for c in contracts}
    try:
        table = pq.read_table(ledger, columns=columns, filters=[("status", "=", "FILLED"),
                                                                ("contract_id", "in", sorted(contracts))]).to_pandas()
    except (TypeError, ValueError):  # 조각마다 열 타입이 다르면(전부 빈 칸이면 null) 거르기를 판다스에서 한다
        table = pq.read_table(ledger, columns=columns).to_pandas()
        table = table[(table["status"] == "FILLED") & table["contract_id"].isin(contracts)]
    out = {}
    for contract in contracts:
        rows = table[(table["contract_id"] == contract) & table["exit_time"].notna()]
        seconds = rows["exit_time"].to_numpy() % 86400 - SESSION_START
        slot = np.clip(seconds // (BIN_MINUTES * 60), 0, BINS - 1).astype(int)
        net = np.bincount(slot, weights=rows["net_pnl_krw"].to_numpy(), minlength=BINS)
        fills = np.bincount(slot, minlength=BINS)
        cumulative = np.cumsum(net)
        out[contract] = {"cum_net": [round(float(v)) for v in cumulative], "fills": [int(v) for v in fills],
                         "total_net": round(float(cumulative[-1])), "total_fills": int(fills.sum()),
                         "symbols": int(rows["symbol"].nunique())}
    return out


def fill_curves(rows, sources, cache):
    wanted = {}
    for (unit_id, stage), (ledger, contract) in sources.items():
        key = curve_key(ledger, contract)
        if key is None:
            continue
        if key not in cache:
            wanted.setdefault(ledger, {})[contract] = key
        rows[unit_id].setdefault("curves", {})[stage] = key
    for ledger, contracts in wanted.items():
        try:
            got = read_curves(ledger, list(contracts))
        except Exception as error:  # 원장이 아직 쓰이는 중이면 다음 차례에 다시 읽는다
            print("curve skip", Path(ledger).name, repr(error)[:120], flush=True)
            continue
        for contract, key in contracts.items():
            cache[key] = {"key": key, **got[contract]}
    for row in rows.values():
        row["curves"] = {stage: cache[key] for stage, key in (row.get("curves") or {}).items() if key in cache}


def build(run: Path, cache: dict) -> dict:
    status = read(run / "status.json") or {}
    launch = read(run / "launch.json") or {}
    context = payload(run / "00_research_context.json") or {}
    knowledge = payload(run / "01_knowledge_strategies.json") or {}
    discovery_artifact = payload(run / "02_discovery" / "discovery_artifact.json") or {}
    frozen_set = payload(run / "04_frozen_strategies.json")
    universe = read(run / "universe.json") or {}
    exit_cells = ((context.get("optimizer") or {}).get("exit_search") or {}).get("cells")

    log, first_seen = [], {}
    for line in (run / "run.log").read_text(errors="replace").splitlines() if (run / "run.log").exists() else []:
        match = LOG_LINE.match(line)
        if match:
            log.append({"at": match[1], "state": match[2], "details": match[3][:200]})
            first_seen.setdefault(match[2], match[1])
    started = [m[1] for l in log if l["state"] == "DISCOVERY_RUNNING"
               and (m := re.search(r"'strategy_id': '([^']+)'", l["details"]))]
    # 발굴은 부모를 차례로 돈다. 다음 부모가 시작했거나 발굴 artifact 가 생겼으면 앞 부모는 끝났다
    discovery_done = set(started[:-1] + (started[-1:] if discovery_artifact else []))

    rows, sources, exit_rows = {}, {}, []
    strategies = knowledge.get("strategies") or []
    for strategy in strategies:
        unit_id = str(strategy["strategy_id"])
        unit_dir = run / "02_discovery" / "units" / unit_id
        variants = len(list(unit_dir.glob("variants/*/summary.json")))
        finished = unit_id in discovery_done
        selected = ((discovery_artifact.get("units") or {}).get(unit_id) or {}).get("selected_variant_id")
        if selected is None and finished:
            selected = (read(unit_dir / "optuna_study.json") or {}).get("best_variant_id")
        summary = read(unit_dir / "variants" / selected / "summary.json") if selected else None
        state = f"발굴 끝 · variant {variants}개" if finished else (f"발굴 중 · variant {variants}개 끝" if unit_dir.exists() else "대기")
        exit_label = None
        if exit_cells:
            root = run / "02_discovery" / "exit_search" / unit_id
            done = read(root / "exit_search.json")
            cells = sorted(root.glob("cells/*/summary.json"))
            item = {"parent": unit_id, "cells": len(cells), "cells_total": exit_cells}
            if done:
                exit_label = done.get("selected_exit")
                item.update(state="끝", selected_exit=exit_label, base_net=done.get("base_net_pnl_krw"),
                            selected_net=done.get("selected_net_pnl_krw"))
                summary = read(root / "cells" / exit_label / "summary.json") or summary
                state = "청산 탐색 끝"
            elif cells:
                nets = [(r[0]["net"], p.parent.name) for p in cells if (r := result(read(p)))[0]]
                base = next((n for n, name in nets if name == "BASE"), None)
                best = max(nets, default=(None, None))
                item.update(state="도는 중", base_net=base, best_net_so_far=best[0], best_exit_so_far=best[1])
                state = f"청산 탐색 중 · {len(cells)}/{exit_cells}칸"
            else:
                item["state"] = "대기"
            exit_rows.append(item)
        shown, source = result(summary)
        rows[unit_id] = {"id": unit_id, "title": strategy.get("title"), "parent": None, "round": 0,
                         "exit": exit_label, "state": state, "stages": {"discovery": shown} if shown else {}}
        if source:
            sources[(unit_id, "discovery")] = source

    exits_by_root = {r["parent"]: r.get("selected_exit") for r in exit_rows}
    rounds = {}
    for candidate in sorted(run.glob("03_refinement/rounds/*/*/*/candidates/*")):
        unit_id = candidate.name
        round_no = int(candidate.parts[-5])
        frozen = read(candidate / "frozen_strategy.json")
        lineage = (frozen or {}).get("refinement_lineage") or {}
        strategy = read(candidate / "strategy.json") or {}
        optimization = read(candidate / "optimization.json") or {}
        variants = len(list(candidate.glob("variants/*/summary.json")))
        if frozen:
            state = "정제 끝"
        elif optimization.get("state"):
            state = str(optimization["state"])
        else:
            state = f"정제 중 · variant {variants}개 끝"
        counts = rounds.setdefault(round_no, {"started": 0, "done": 0})
        counts["started"] += 1
        counts["done"] += bool(frozen or optimization.get("state"))
        root_id = lineage.get("root_strategy_id") or candidate.parts[-3]
        shown, source = result((frozen or {}).get("discovery_summary"))
        rows[unit_id] = {"id": unit_id, "title": strategy.get("title"), "parent": lineage.get("parent_strategy_id"),
                         "round": round_no, "exit": exits_by_root.get(root_id), "state": state,
                         "stages": {"discovery": shown} if shown else {}}
        if source:
            sources[(unit_id, "discovery")] = source

    frozen_units = (frozen_set or {}).get("units") or {}
    for unit_id, unit in frozen_units.items():
        row = rows.setdefault(unit_id, {"id": unit_id, "title": (unit.get("strategy") or {}).get("title"),
                                        "parent": None, "round": 0, "exit": None, "state": "", "stages": {}})
        shown, source = result(unit.get("discovery_summary"))
        if shown:
            row["stages"]["discovery"] = shown
            if source:
                sources[(unit_id, "discovery")] = source
        row["state"] = "동결"
    for stage, folder in STAGES:
        for path in (run / folder / "units").glob("*/summary.json"):
            if path.parent.name in rows:
                shown, source = result(read(path))
                if shown:
                    rows[path.parent.name]["stages"][stage] = shown
                    if source:
                        sources[(path.parent.name, stage)] = source
    fill_curves(rows, sources, cache)

    algorithms = [r for r in rows.values() if frozen_units and r["id"] in frozen_units
                  or not frozen_units and r["stages"].get("discovery")]
    total = len(algorithms)
    positive = {s: sum((r["stages"].get(s) or {}).get("net", 0) > 0 for r in algorithms)
                for s in ("discovery", "validation", "final", "oos2")}
    reported = {s: sum(bool(r["stages"].get(s)) for r in algorithms) for s in positive}
    three = sum(all((r["stages"].get(s) or {}).get("net", 0) > 0 for s in ("discovery", "validation", "final"))
                for r in algorithms)


    pid = status.get("pid")
    try:
        os.kill(int(pid), 0)
        alive = True
    except (TypeError, ValueError, OSError):
        alive = False

    parents = len(strategies)
    stage_done = lambda folder, name: (run / folder / name).exists()  # noqa: E731
    progress = [
        {"label": "가설 생성", "done": int(bool(strategies)), "total": 1,
         "text": f"가설 {knowledge.get('hypothesis_count') or '-'}개 · 부모 {parents}개" if strategies else "대기",
         "started": first_seen.get("HYPOTHESIS_GENERATION")},
        {"label": "발굴", "done": len(discovery_done), "total": parents, "started": first_seen.get("DISCOVERY_RUNNING")},
    ]
    if exit_cells:
        progress.append({"label": "청산 탐색", "done": sum(r.get("state") == "끝" for r in exit_rows), "total": parents,
                         "text": f"부모마다 {exit_cells}칸 × 발굴 날", "started": first_seen.get("EXIT_SEARCH_RUNNING")})
    progress.append({"label": "정제", "done": int(stage_done("03_refinement", "refinement_artifact.json")), "total": 1,
                     "text": " · ".join(f"R{k:02d} 끝 {v['done']}/시작 {v['started']}" for k, v in sorted(rounds.items())) or "대기",
                     "started": first_seen.get("REFINEMENT_RUNNING")})
    for (stage, folder), label, state in zip(STAGES, ("검증", "Final", "OOS2"), ("VALIDATION_RUNNING", "OOS_RUNNING", "OOS2_RUNNING")):
        progress.append({"label": label, "done": reported[stage], "total": len(frozen_units), "started": first_seen.get(state)})

    symbols = universe.get("symbols_by_date") or {}
    dates = {s: context.get(f"{s}_dates") or [] for s in ("discovery", "validation", "final")}
    oos2_launch = read(run / "07_oos2" / "launch.json") or {}
    if oos2_launch.get("dates"):
        dates["oos2"] = oos2_launch["dates"]
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return {
        "schema": "research_run_settlement.v1", "run": run.name, "generated_at": now,
        "launch": {"created_at": launch.get("created_at"), "size": launch.get("size"), "git_head": launch.get("git_head")},
        "status": {"state": status.get("state"), "updated_at": status.get("updated_at"), "alive": alive,
                   "details": {k: v for k, v in status.items() if k not in ("state", "updated_at", "pid")}},
        "dates": dates, "symbols": {d: len(v) for d, v in symbols.items()},
        "progress": progress,
        "totals": {"algorithms": total, "positive": positive, "reported": reported, "three_stage_positive": three},
        "bin_minutes": BIN_MINUTES, "bins": BINS,
        "algorithms": algorithms, "exit_search": exit_rows, "log": log[-15:],
    }


def write(doc):
    OUT.mkdir(parents=True, exist_ok=True)
    target = OUT / f"{doc['run']}.json"
    temp = target.with_suffix(".json.tmp")
    temp.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    temp.replace(target)
    index = read(OUT / "index.json") or {"runs": []}
    runs = [r for r in index["runs"] if r["run"] != doc["run"]]
    runs.insert(0, {"run": doc["run"], "state": doc["status"]["state"], "generated_at": doc["generated_at"]})
    temp = OUT / "index.json.tmp"
    temp.write_text(json.dumps({"runs": runs}, ensure_ascii=False), encoding="utf-8")
    temp.replace(OUT / "index.json")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("run", type=Path)
    parser.add_argument("--every", type=int, default=0, help="초. 0 이면 한 번만 만든다. run 프로세스가 끝나면 마지막으로 한 번 더 만들고 멈춘다")
    args = parser.parse_args()
    run = args.run.resolve()
    cache = {c["key"]: c for r in (read(OUT / f"{run.name}.json") or {}).get("algorithms", [])
             for c in (r.get("curves") or {}).values()}
    while True:
        started = time.monotonic()
        try:
            doc = build(run, cache)
            write(doc)
            print(doc["generated_at"], doc["status"]["state"], f"algorithms={doc['totals']['algorithms']}",
                  f"{time.monotonic() - started:.1f}s", flush=True)
        except Exception as error:
            if not args.every:
                raise
            print(datetime.now(timezone.utc).isoformat(timespec="seconds"), "build error", repr(error)[:300], flush=True)
            doc = None
        if not args.every or (doc is not None and not doc["status"]["alive"]):
            return
        time.sleep(args.every)


if __name__ == "__main__":
    main()
