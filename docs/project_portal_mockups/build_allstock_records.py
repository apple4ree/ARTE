"""Publish all allstock 5/7-day runs, including losses and explicit stage errors."""
from __future__ import annotations

import hashlib
import json
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from framework import data
from framework.workflows.resume_research import discovery_parents
from build_prereg2_records import entry_labels, exit_labels, hypothesis_of, LEDGER_COLUMNS
from build_performance_trade_windows import window_points, format_time
from build_performance_index import ALGORITHM_KEYS

REPO = Path(__file__).resolve().parents[2]
SITE = Path(__file__).parent / "hybrid_site"
EXPERIMENTS = REPO / "Sandbox_12/framework/Experiments"
GROUPS = {5: ("ALLSTOCK_OOS5_20260906", "전종목 · OOS 5일"),
          7: ("ALLSTOCK_OOS7_20260906", "전종목 · OOS 7일")}
RUNS = [(5, 1, "allstock_W1_0316"), (5, 2, "allstock_W2_0325"),
        (5, 4, "allstock_W4_0415"),
        (7, 1, "allstock_oos7_20260906/W1_0316"),
        (7, 2, "allstock_oos7_20260906/W2_0327"),
        (7, 3, "allstock_oos7_20260906/W3_0410"),
        (5, 3, "allstock_W3_0403")]


def read(path):
    return json.loads(Path(path).read_text())


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False))
    temporary.replace(path)


def optional(path):
    return read(path) if path.exists() else {}


def build_run(days, number, name):
    root = EXPERIMENTS / name
    context = read(root / "00_research_context.json")
    c = context["payload"]
    frozen = optional(root / "04_frozen_strategies.json").get("payload", {}).get("units")
    if frozen is None:
        frozen = discovery_parents(read(root / "01_knowledge_strategies.json"),
                                   read(root / "02_discovery/discovery_artifact.json"))
    validation = optional(root / "05_validation/validation_artifact.json").get("payload", {}).get("units", {})
    final = optional(root / "06_final/final_artifact.json").get("payload", {}).get("units", {})
    terminal = optional(root / "research_run.json")
    dates = {"discovery": c["discovery_dates"], "validation": c["validation_dates"], "oos": c["final_dates"]}
    window_id = f"ALLSTOCK{days}-W{number}"
    group_id, group_label = GROUPS[days]
    algorithms, previews = [], []
    cache = {}

    def frame_of(summary, unit_id):
        path = Path(summary["ledger"])
        if not path.is_absolute():
            path = REPO / "Sandbox_12" / path
        key = str(path)
        if key not in cache:
            frame = pd.read_parquet(path, columns=LEDGER_COLUMNS)
            cache[key] = {str(k): f for k, f in frame[frame.status.eq("FILLED")].groupby("contract_id")}
        return cache[key].get(summary.get("ledger_contract_id", unit_id), pd.DataFrame(columns=LEDGER_COLUMNS)).copy()

    for unit_id, unit in sorted(frozen.items()):
        algorithm_id = f"ALLSTOCK{days}_W{number}__{unit_id}"
        summaries = {"discovery": unit["discovery_summary"], "validation": validation.get(unit_id), "oos": final.get(unit_id)}
        metrics, rates, frames = {}, {}, []
        for stage, summary in summaries.items():
            state = (summary or {}).get("state", "PENDING")
            metrics[stage] = {"dates": dates[stage], "state": state, "net_bps": None, "fills": None, "attempts": None}
            if state != "BACKTEST_COMPLETE":
                continue
            frame = frame_of(summary, unit_id)
            m = summary["metrics"]
            if len(frame) != m["fills"] or not np.isclose(frame.net_bps.sum(), m["net_bps_total"], atol=1e-6):
                raise ValueError(f"Ledger/summary mismatch: {algorithm_id} {stage}")
            if len(frame) and not np.allclose(frame.gross_bps - frame.net_bps, 23, atol=1e-6):
                raise ValueError(f"Cost mismatch: {algorithm_id} {stage}")
            frame["stage"] = stage
            frames.append(frame)
            wins = int(frame.net_bps.gt(0).sum())
            rates[stage] = {"trades": len(frame), "wins": wins, "rate": wins / len(frame) if len(frame) else None}
            metrics[stage].update(net_bps=m["net_bps_total"], fills=m["fills"], attempts=m["orders"], scorable=m["scorable"])
            preview = frame.sort_values(["date", "symbol", "entry_tick"])
            if len(preview) > 5:
                preview = preview.iloc[np.linspace(0, len(preview) - 1, 5).astype(int)]
            for row in preview.itertuples():
                signal, fill, exit_tick = int(row.entry_tick), int(row.fill_tick), int(row.exit_tick)
                previews.append({"algorithm_id": algorithm_id,
                    "trade_id": f"{algorithm_id}:{stage}:{row.symbol}:{row.date}:{signal}",
                    "symbol": str(row.symbol), "date": str(row.date), "stage": stage,
                    "signal_i": signal, "fill_i": fill, "exit_i": exit_tick,
                    "entry_price": float(row.entry_price),
                    "exit_price": float(row.entry_price) * (1 + float(row.gross_bps) / 10000),
                    "stored_net_bps": float(row.net_bps), "gross_bps": float(row.gross_bps),
                    "explicit_cost_bps": 23, "exit_reason": str(row.exit_reason),
                    "hold_seconds": float(row.holding_seconds)})
        combined = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=[*LEDGER_COLUMNS, "stage"])
        ledger_url = f"individual-ledgers/{algorithm_id}.csv.gz"
        csv_path = SITE / ledger_url
        csv_path.parent.mkdir(exist_ok=True)
        combined.to_csv(csv_path, index=False, compression={"method": "gzip", "compresslevel": 3, "mtime": 0})
        ledger_hash = hashlib.sha256(csv_path.read_bytes()).hexdigest()
        oos = summaries["oos"] or {}
        state = oos.get("state", "PENDING")
        status = "OOS 계산 오류" if state == "BACKTEST_ERROR" else "OOS 진행 중" if state != "BACKTEST_COMPLETE" else (
            "OOS 무체결" if not oos["metrics"]["fills"] else "OOS 양수" if oos["metrics"]["net_bps_total"] > 0 else "OOS 음수")
        if not final and not validation:
            status = "정제 진행 중"
        a = {
            "algorithm_id": algorithm_id, "algorithm_label": f"{days}일 W{number} · {unit_id}" + (f" · {status}" if state != "BACKTEST_COMPLETE" else ""),
            "group_id": group_id, "family_id": group_label, "window_id": window_id,
            "unit_id": unit_id, "variant_id": unit["variant_id"],
            "performance_status_label": status, "evaluation_state": state,
            "experiment_date": context["created_at"][:10], "evaluation_started_at": context["created_at"],
            "trade_count": len(combined), "symbol_count": len(c["symbols"]),
            "symbol_scope_label": f"{group_label} · 평가 {len(c['symbols']):,}종목 · 체결 {combined.symbol.nunique():,}종목",
            "stage_metrics": metrics, "stage_win_rates": rates,
            "discovery_dates": dates["discovery"], "validation_dates": dates["validation"], "oos_dates": dates["oos"],
            "display_dates": dates["oos"], "display_dates_label": "OOS 날짜",
            "path": str(root.relative_to(REPO)),
            "execution_model": c["runtime_identity"]["canonical_profile_id"],
            "source_framework_code_sha256": c["runtime_identity"]["framework_code_sha256"],
            "frozen_parameters": unit["parameters"], "contract_sha256": unit["contract"]["contract_sha256"],
            "hypothesis_summary": hypothesis_of(unit),
            "entry_rule_labels": entry_labels(unit, frozen.get(unit_id.split("__R01__")[0])),
            "exit_rule_labels": exit_labels(unit),
            "individual_ledger": {"url": ledger_url, "rows": len(combined), "format": "csv.gz",
                "scope": "계산이 완료된 구간의 모든 체결. 계산 오류 구간은 제외.", "sha256": ledger_hash,
                "stage_rows": {s: r["trades"] for s, r in rates.items()}},
            "condition_artifact": {"url": f"performance-details/{algorithm_id}-conditions.json", "label": "동결 조건·구간별 결과·오류 내역 JSON 다운로드"},
        }
        if terminal:
            a["evaluation_completed_at"] = terminal["created_at"]
        if len(combined):
            a["trade_win_rate"] = float(combined.net_bps.gt(0).mean())
        if state == "BACKTEST_COMPLETE":
            m, rate = oos["metrics"], rates["oos"]
            a["evaluation_summary"] = {"ledger": {"net_bps": m["net_bps_total"], "attempts": m["orders"], "scorable": m["scorable"],
                "fills": m["fills"], "fill_rate": m["fill_rate"], "wins": rate["wins"],
                "losses": int(frames[-1].net_bps.lt(0).sum()), "filled_win_rate": rate["rate"]}}
            a["profit_check"] = {"sum_queue_net_bps": m["net_bps_total"], "mean_queue_net_bps_per_attempt": m["net_bps_per_decision"]}
        write(SITE / a["condition_artifact"]["url"], {"schema": "allstock_frozen_conditions.v1", "algorithm_id": algorithm_id,
            "strategy": unit["strategy"], "frozen_parameters": unit["parameters"],
            "execution_profile": unit.get("execution_profile"), "stage_results": summaries,
            "source_context": {"artifact_id": context["artifact_id"], "source": str(root.relative_to(REPO))}})
        algorithms.append(a)

    # Only previews need quote paths; CSV downloads contain every successful-stage fill.
    by_pair = defaultdict(list)
    for t in previews:
        by_pair[(t["symbol"], t["date"])].append(t)
    for (symbol, date), trades in by_pair.items():
        arrays, _ = data.load(symbol, date)
        for t in trades:
            for field, index in (("signal_time", "signal_i"), ("fill_time", "fill_i"), ("exit_time", "exit_i")):
                t[field] = format_time(float(arrays["time_s"][t[index]]))
            t["window_url"] = f"evaluation-trade-replay-windows/{t['trade_id']}.json"
            write(SITE / t["window_url"], {"schema": "evaluation_trade_window.v1", "trade_id": t["trade_id"],
                "window": window_points(arrays, t["signal_i"], t["fill_i"], t["exit_i"])})
    for a in algorithms:
        selected = [t for t in previews if t["algorithm_id"] == a["algorithm_id"]]
        if not selected:
            continue
        a["trade_catalog_url"] = f"evaluation-trade-replay-catalogs/{a['algorithm_id']}.json"
        a["trade_catalog_scope"] = {"rows": len(selected), "total_rows": a["trade_count"], "is_preview": len(selected) < a["trade_count"]}
        by_symbol = defaultdict(list)
        for t in selected:
            by_symbol[t["symbol"]].append(t)
        write(SITE / a["trade_catalog_url"], {"schema": "evaluation_trade_catalog.v1", "algorithm_id": a["algorithm_id"],
            "trade_count": a["trade_count"], "preview_count": len(selected), "is_preview": a["trade_catalog_scope"]["is_preview"],
            "symbols": [{"id": s, "label": s, "trade_count": len(ts), "trades": ts} for s, ts in sorted(by_symbol.items())]})
    window = {"id": window_id, "label": f"W{number} · 발굴 {dates['discovery'][0]} · Val {dates['validation'][0]} · OOS {days}일",
        "algorithms": algorithms, "trade_count": sum(a["trade_count"] for a in algorithms)}
    print(f"{window_id}: {len(algorithms)} algorithms, {window['trade_count']} fills; terminal={bool(terminal)}", flush=True)
    return window


def main():
    windows = defaultdict(list)
    for days, number, name in RUNS:
        windows[days].append(build_run(days, number, name))
    groups = [{"id": GROUPS[d][0], "label": GROUPS[d][1], "windows": sorted(ws, key=lambda w: w["id"])} for d, ws in sorted(windows.items())]
    group_ids = {g["id"] for g in groups}
    # Re-read at publication time to preserve unrelated portal additions.
    payload = read(SITE / "evaluation-trade-replay.json")
    payload["hierarchy"] = [g for g in payload["hierarchy"] if g["id"] not in group_ids] + groups
    payload["created_at"] = datetime.now(timezone.utc).isoformat()
    index = read(SITE / "performance-index.json")
    slim_groups = [{"id": g["id"], "label": g["label"], "windows": [
        {"id": w["id"], "label": w["label"], "algorithms": [
            {k: a[k] for k in ALGORITHM_KEYS if k in a} for a in w["algorithms"]]} for w in g["windows"]]} for g in groups]
    index["hierarchy"] = [g for g in index["hierarchy"] if g["id"] not in group_ids] + slim_groups
    index["created_at"] = payload["created_at"]
    index["algorithm_total"] = sum(len(w["algorithms"]) for g in index["hierarchy"] for w in g["windows"])
    for g in groups:
        for w in g["windows"]:
            for a in w["algorithms"]:
                write(SITE / f"performance-details/{a['algorithm_id']}.json", {"schema": payload["schema"],
                    "created_at": payload["created_at"], "algorithm_total": index["algorithm_total"],
                    "hierarchy": [{"id": g["id"], "label": g["label"], "windows": [{"id": w["id"], "label": w["label"], "algorithms": [a]}]}]})
    write(SITE / "evaluation-trade-replay.json", payload)
    write(SITE / "performance-index.json", index)
    print(f"Published {sum(len(w['algorithms']) for g in groups for w in g['windows'])} algorithms; index total {index['algorithm_total']}", flush=True)


if __name__ == "__main__":
    main()
