"""H1 청산 변형 원장을 기존 성과 포털의 실행 기록으로 내보낸다."""

from __future__ import annotations

import sys
from collections import defaultdict
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from framework import data
from build_framework_entry_replay import format_time, read_json, refresh_group_counts, window_points, write_json


ROOT = Path(__file__).parent / "hybrid_site"
RUN = Path("framework/Experiments/catalog_policy_high_spread_regime_discovery_20260824/runs/SIDEWAYS_full_framework_04")
VARIANT = RUN / "08_exit_variant_stop120_horizon900_trail10"
LEDGER = VARIANT / "ledger.parquet"
SUMMARY = VARIANT / "summary.json"
ALGORITHM_ID = "FRAMEWORK-MK03-SIDEWAYS-H1-STOP120-H900-TRAIL10-20260824"


def remove_existing_record(payload: dict) -> None:
    payload["runs"] = [row for row in payload.get("runs", []) if row.get("algorithm_id") != ALGORITHM_ID]
    for group in payload.get("hierarchy", []):
        for window in group.get("windows", []):
            window["algorithms"] = [
                row for row in window.get("algorithms", [])
                if row.get("algorithm_id") != ALGORITHM_ID
            ]


def trade_record(row: pd.Series, arrays: dict) -> tuple[dict, dict]:
    symbol = str(row["symbol"])
    date = str(row["date"])
    signal_i = int(row["entry_tick"])
    fill_i = int(row["fill_tick"])
    exit_i = int(row["exit_tick"])
    if not (0 <= signal_i <= fill_i <= exit_i < len(arrays["time_s"])):
        raise RuntimeError(f"원장 tick이 원본 호가 범위를 벗어남: {symbol}/{date}/{row['decision_index']}")
    trade_id = f"{ALGORITHM_ID}-{symbol}-{date}-entry-{int(row['decision_index'])}"
    entry_price = float(row["entry_price"])
    exit_price = entry_price * (1.0 + float(row["gross_bps"]) / 1e4)
    reason = str(row["exit_reason"])
    is_maker = reason in {"trailing_ask1", "trailing_repriced_ask1"}
    time_s = arrays["time_s"]
    window_name = f"{trade_id}.json"
    trade = {
        "trade_id": trade_id,
        "symbol": symbol,
        "date": date,
        "signal_i": signal_i,
        "fill_i": fill_i,
        "policy_i": exit_i,
        "exit_i": exit_i,
        "entry_price": entry_price,
        "exit_price": exit_price,
        "passive_exit_price": exit_price if is_maker else None,
        "exit_mode": "maker" if is_maker else "taker",
        "passive_exit_order_posted": is_maker,
        "stored_net_bps": float(row["net_bps"]),
        "signal_time": format_time(float(time_s[signal_i])),
        "fill_time": format_time(float(time_s[fill_i])),
        "policy_time": format_time(float(time_s[exit_i])),
        "exit_time": format_time(float(time_s[exit_i])),
        "signal_to_fill_seconds": float(time_s[fill_i] - time_s[signal_i]),
        "hold_seconds": float(row["holding_seconds"]),
        "window_url": f"evaluation-trade-replay-windows/{window_name}",
    }
    artifact = {
        "schema": "evaluation_trade_window.v1",
        "trade_id": trade_id,
        "window": window_points(arrays, signal_i, fill_i, exit_i),
    }
    return trade, artifact


def main() -> None:
    payload_path = ROOT / "evaluation-trade-replay.json"
    payload = read_json(payload_path)
    summary_source = read_json(SUMMARY)
    frame = pd.read_parquet(LEDGER)
    filled = frame.loc[frame["status"].eq("FILLED")].copy()
    if len(filled) != 163:
        raise RuntimeError(f"예상한 163개 체결과 다름: {len(filled)}")

    catalog_symbols: dict[str, list[dict]] = defaultdict(list)
    windows_dir = ROOT / "evaluation-trade-replay-windows"
    for (symbol, date), rows in filled.groupby(["symbol", "date"], sort=True):
        arrays, _ = data.load(str(symbol), str(date))
        for _, row in rows.sort_values("decision_index").iterrows():
            trade, artifact = trade_record(row, arrays)
            catalog_symbols[str(symbol)].append(trade)
            write_json(windows_dir / Path(trade["window_url"]).name, artifact)

    symbols = [
        {"id": symbol, "label": symbol, "trade_count": len(trades), "trades": trades}
        for symbol, trades in sorted(catalog_symbols.items())
    ]
    catalog = {
        "schema": "evaluation_trade_algorithm_catalog.v1",
        "algorithm_id": ALGORITHM_ID,
        "trade_count": int(len(filled)),
        "symbols": symbols,
    }
    write_json(ROOT / "evaluation-trade-replay-catalogs" / f"{ALGORITHM_ID}.json", catalog)

    net = filled["net_bps"].astype(float)
    wins = int((net > 0.0).sum())
    losses = int((net < 0.0).sum())
    unfilled = int((frame["status"] == "UNFILLED").sum())
    censored = int((frame["status"] == "CENSORED").sum())
    flats = int((net == 0.0).sum()) + unfilled + censored
    attempts = int(len(frame))
    scorable = attempts - censored
    total_net = float(net.sum())
    profit_factor = float(net[net > 0.0].sum() / abs(net[net < 0.0].sum())) if losses else None
    maker_exits = int(filled["exit_reason"].isin(["trailing_ask1", "trailing_repriced_ask1"]).sum())
    completed_at = summary_source["created_at"]
    summary = {
        "schema": "evaluation_trade_common_evaluation_summary.v1",
        "evaluation_run_id": "SIDEWAYS_full_framework_04_exit_variant",
        "completed_at": completed_at,
        "evaluation_state": "EXIT_VARIANT_REPLAY_COMPLETE",
        "synthesis": {
            "status": "EXIT_VARIANT_REPLAY_COMPLETE",
            "summary": "The unchanged H1 entry ledger was replayed only to compare a -120bp stop, a -10bp trailing exit, and a 900-second cap. This is discovery replay, not validation or OOS.",
            "summary_ko": "H1 진입은 그대로 두고 −120bps 손절·−10bps 추적 청산·900초 종료만 비교 재생했습니다. 발굴 재생일 뿐 Validation이나 OOS는 아닙니다.",
            "display_scope": "discovery exit-variant replay only; not validation or OOS",
            "authority": {"promotion": "none", "gate_override": "forbidden"},
        },
        "specialists": [],
        "status_counts": {"EXIT_VARIANT_REPLAY_COMPLETE": 1},
        "ledger": {
            "attempts": attempts,
            "fills": int(len(filled)),
            "unfilled": unfilled,
            "censored": censored,
            "fill_rate": float(len(filled) / attempts),
            "wins": wins,
            "losses": losses,
            "flats": flats,
            "filled_win_rate": float(wins / len(filled)),
            "net_bps": total_net,
            "profit_factor": profit_factor,
        },
        "robustness": {"status": "NOT_RUN", "summary": "청산 변형의 Validation/OOS 장부와 강건성 분석은 실행하지 않았습니다."},
        "evidence_boundary": {
            "sealed_holdout_present": False,
            "multiple_testing_correction_documented": False,
            "missing_evidence": ["parameter lock", "validation backtest", "OOS backtest"],
        },
    }
    record = {
        "id": "framework_sideways_h1_stop120_h900_trail10_20260824",
        "path": str(VARIANT),
        "experiment_date": "2026-08-24",
        "evaluation_state": "EXIT_VARIANT_REPLAY_COMPLETE",
        "evaluation_run_id": "SIDEWAYS_full_framework_04_exit_variant",
        "evaluation_started_at": None,
        "evaluation_completed_at": completed_at,
        "evaluation_subject": "catalog_policy_high_spread_regime_discovery_20260824/SIDEWAYS/H1/exit_variant",
        "evaluation_label": "MK03 · SIDEWAYS · H1 청산 변형",
        "group_id": "FRAMEWORK",
        "window_id": "MK03-SIDEWAYS-DISCOVERY",
        "algorithm_id": ALGORITHM_ID,
        "algorithm_label": "Framework H1 · 손절 −120bp · 900초 · 추적 −10bp",
        "package_content_hash": "h1-stop120-h900-trail10",
        "performance_status_label": "발굴 청산 변형 재생 · 음수",
        "performance_status_class": "is-inconclusive",
        "profit_check": {
            "verdict": "NOT_SUPPORTED",
            "primary": "sum_queue_net_bps",
            "secondary": "mean_queue_net_bps_per_scorable_decision",
            "sum_queue_net_bps": total_net,
            "mean_queue_net_bps_per_attempt": float(total_net / scorable),
            "attempts": attempts,
            "scorable_decisions": scorable,
            "fills": int(len(filled)),
            "robustness_used": False,
        },
        "evaluation_summary": summary,
        "adapter_version": "framework_h1_exit_variant_replay.v1",
        "symbols": [{key: value for key, value in symbol.items() if key != "trades"} for symbol in symbols],
        "discovery_dates": ["20260318", "20260330", "20260403"],
        "oos_dates": [],
        "display_dates": ["20260318", "20260330", "20260403"],
        "display_dates_label": "발굴 청산 변형 재생 날짜",
        "entry_structure": [["ofi_depth_10", "<", 0.8]],
        "entry_rule_labels": [
            "진입 · H1 원본과 동일합니다. ofi_depth_10은 1~10호가에서 매수호가가 줄거나 아래로 내려가고, 매도호가가 늘거나 아래로 내려오는 변화를 합친 순호가흐름입니다. 전일 같은 종목의 80백분위보다 낮을 때 BID1 매수 주문을 냅니다.",
        ],
        "hypothesis_summary": "이 기록은 H1의 진입 가설을 새로 검증한 것이 아니라, 같은 H1 체결 뒤 기본 −10bps 손절이 손실을 키웠는지를 분리해 본 청산 비교입니다. 손절을 −120bps로 넓히고, 최고 ASK1에서 −10bps 밀리는 추적 청산은 유지하며, 900초 안에 끝나지 않으면 BID1으로 청산했습니다. 체결 수와 총손실은 줄었지만 합계는 여전히 음수라서, 이 청산 변경만으로 진입 가설의 수익성은 확인되지 않았습니다.",
        "exit_rule": [],
        "exit_rule_labels": [
            "손절 · 체결 뒤 BID1이 진입가보다 gross 기준 120bps 이상 내려가면, 그 즉시 BID1으로 시장가 매도합니다. 이전 H1의 −10bps 손절만 이 값으로 바꿨습니다.",
            "추적 청산 · 체결 뒤 지금까지 가장 높았던 ASK1에서 10bps 이상 밀리면 ASK1 지정가 매도를 시작합니다. ASK1이 바뀌면 새 ASK1으로 다시 게시합니다.",
            "추적 주문 실패 · 추적 ASK1 지정가가 60초 안에 체결되지 않으면 BID1으로 시장가 매도합니다. 대기 중에도 −120bps 손절은 우선합니다.",
            "시간 종료 · 체결 뒤 900초 안에 청산되지 않으면, 900초가 지난 뒤 처음 관측된 BID1으로 시장가 매도합니다. 호가 스냅샷 사이에는 체결 시점을 만들지 않습니다.",
        ],
        "execution_model": "BID1 maker entry · −120bp stop · −10bp highest-ASK1 trail · 900s BID1 cap",
        "attempts": attempts,
        "modeled_entry_fills": int(len(filled)),
        "completed_trades": int(len(filled)),
        "maker_exits": maker_exits,
        "taker_exits": int(len(filled)) - maker_exits,
        "trade_count": int(len(filled)),
        "trade_catalog_url": f"evaluation-trade-replay-catalogs/{ALGORITHM_ID}.json",
    }

    remove_existing_record(payload)
    payload["runs"].append(record)
    framework = next((group for group in payload["hierarchy"] if group.get("id") == "FRAMEWORK"), None)
    if framework is None:
        raise RuntimeError("기존 Framework 실행 기록을 찾지 못함")
    window = next((item for item in framework["windows"] if item.get("id") == "MK03-SIDEWAYS-DISCOVERY"), None)
    if window is None:
        raise RuntimeError("기존 Framework 실행 창을 찾지 못함")
    window["algorithms"].append(record)
    refresh_group_counts(payload)
    payload["created_at"] = completed_at
    payload["population"]["framework_research_records"] = 2
    source = str(LEDGER)
    if source not in payload["source_artifacts"]:
        payload["source_artifacts"].append(source)
    payload["window_artifact"]["count"] = sum(
        int(row.get("trade_count", 0))
        for group in payload["hierarchy"]
        for window in group["windows"]
        for row in window["algorithms"]
    )
    payload["catalog_artifact"]["count"] = sum(
        len(window["algorithms"])
        for group in payload["hierarchy"]
        for window in group["windows"]
    )
    write_json(payload_path, payload)
    print(f"wrote {len(filled)} fills, {len(symbols)} symbols, {payload['window_artifact']['count']} windows")


if __name__ == "__main__":
    main()
