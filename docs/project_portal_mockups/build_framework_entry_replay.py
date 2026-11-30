"""Framework entry-refinement 원장을 성과 포털의 기존 거래 장부 형식으로 내보낸다."""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from framework import data


ROOT = Path(__file__).parent / "hybrid_site"
RUN = Path("framework/Experiments/catalog_policy_high_spread_regime_discovery_20260824/runs/SIDEWAYS_full_framework_04")
LEDGER = RUN / "04_entry_refinement/units/H1/rounds/01/parent/ledger.parquet"
STATE = RUN / "framework_run_state.json"
ALGORITHM_ID = "FRAMEWORK-MK03-SIDEWAYS-H1-20260824"


def read_json(path: Path) -> dict:
    return json.loads(path.read_text())


def write_json(path: Path, value: dict) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def format_time(seconds: float) -> str:
    whole = int(seconds)
    hour, remainder = divmod(whole, 3600)
    minute, second = divmod(remainder, 60)
    return f"{hour:02d}:{minute:02d}:{second:02d}"


def window_points(arrays: dict, signal_i: int, fill_i: int, exit_i: int) -> dict:
    time_s = arrays["time_s"]
    last_i = len(time_s) - 1
    post_fill_i = int(time_s.searchsorted(time_s[fill_i] + 30.0, side="left"))
    start_i = max(0, signal_i - 80)
    end_i = min(last_i, max(exit_i + 120, post_fill_i))
    bid = arrays["bid_price"][:, 0]
    ask = arrays["ask_price"][:, 0]
    points = [
        {
            "i": int(index),
            "relative_tick": int(index - signal_i),
            "t_sec": float(time_s[index]),
            "time": format_time(float(time_s[index])),
            "bid": float(bid[index]),
            "ask": float(ask[index]),
            "mid": float((bid[index] + ask[index]) / 2.0),
        }
        for index in range(start_i, end_i + 1)
    ]
    return {"start_i": start_i, "end_i": end_i, "points": points}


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
    exit_price = float(arrays["bid_price"][exit_i, 0])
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
        "passive_exit_price": None,
        "exit_mode": "taker",
        "passive_exit_order_posted": False,
        "stored_net_bps": float(row["net_bps"]),
        "signal_time": format_time(float(time_s[signal_i])),
        "fill_time": format_time(float(time_s[fill_i])),
        "policy_time": format_time(float(time_s[exit_i])),
        "exit_time": format_time(float(time_s[exit_i])),
        "signal_to_fill_seconds": float(time_s[fill_i] - time_s[signal_i]),
        "hold_seconds": float(row["holding_seconds"])
        if pd.notna(row["holding_seconds"]) else float(time_s[exit_i] - time_s[fill_i]),
        "window_url": f"evaluation-trade-replay-windows/{window_name}",
    }
    artifact = {
        "schema": "evaluation_trade_window.v1",
        "trade_id": trade_id,
        "window": window_points(arrays, signal_i, fill_i, exit_i),
    }
    return trade, artifact


def remove_existing_record(payload: dict) -> None:
    payload["runs"] = [row for row in payload.get("runs", []) if row.get("algorithm_id") != ALGORITHM_ID]
    groups = []
    for group in payload.get("hierarchy", []):
        windows = []
        for window in group.get("windows", []):
            algorithms = [row for row in window.get("algorithms", []) if row.get("algorithm_id") != ALGORITHM_ID]
            if algorithms:
                window["algorithms"] = algorithms
                windows.append(window)
        if windows:
            group["windows"] = windows
            groups.append(group)
    payload["hierarchy"] = groups


def refresh_group_counts(payload: dict) -> None:
    for group in payload["hierarchy"]:
        for window in group["windows"]:
            window["trade_count"] = sum(int(row.get("trade_count", 0)) for row in window["algorithms"])
            window["profitable_algorithm_count"] = sum(
                row.get("profit_check", {}).get("verdict") == "PROFITABLE" for row in window["algorithms"]
            )
        group["evaluation_window_count"] = len(group["windows"])
        group["trade_count"] = sum(int(window["trade_count"]) for window in group["windows"])
        group["profitable_algorithm_count"] = sum(
            int(window["profitable_algorithm_count"]) for window in group["windows"]
        )


def main() -> None:
    payload_path = ROOT / "evaluation-trade-replay.json"
    payload = read_json(payload_path)
    state = read_json(STATE)
    frame = pd.read_parquet(LEDGER)
    filled = frame.loc[frame["status"].eq("FILLED")].copy()
    if len(filled) != 504:
        raise RuntimeError(f"예상한 504개 체결과 다름: {len(filled)}")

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
    flats = int((net == 0.0).sum()) + int((frame["status"] == "UNFILLED").sum())
    profit_factor = float(net[net > 0.0].sum() / abs(net[net < 0.0].sum())) if losses else None
    completed_at = state["updated_at"]
    summary = {
        "schema": "evaluation_trade_common_evaluation_summary.v1",
        "evaluation_run_id": "SIDEWAYS_full_framework_04",
        "completed_at": completed_at,
        "evaluation_state": "NO_VALIDATION_BACKTEST_SUPPORT",
        "synthesis": {
            "status": "NO_VALIDATION_BACKTEST_SUPPORT",
            "summary": "The entry-refinement replay completed, but parameter search did not lock a value, so no validation or OOS backtest was run.",
            "summary_ko": "진입 재생은 끝났지만 Parameter lock이 없어 Validation과 OOS 백테스트는 실행되지 않았습니다.",
            "display_scope": "discovery entry-refinement replay only; not validation or OOS",
            "authority": {"promotion": "none", "gate_override": "forbidden"},
        },
        "specialists": [],
        "status_counts": {
            "ENTRY_REFINEMENT_NO_CHANGE": 1,
            "PARAMETER_SEARCH_INCONCLUSIVE": 1,
            "NO_VALIDATION_BACKTEST_SUPPORT": 1,
        },
        "ledger": {
            "attempts": int(len(frame)),
            "fills": int(len(filled)),
            "unfilled": int((frame["status"] == "UNFILLED").sum()),
            "fill_rate": float(len(filled) / len(frame)),
            "wins": wins,
            "losses": losses,
            "flats": flats,
            "filled_win_rate": float(wins / len(filled)),
            "net_bps": float(net.sum()),
            "profit_factor": profit_factor,
        },
        "robustness": {
            "status": "NOT_RUN",
            "summary": "Parameter lock이 없어 Validation/OOS 장부와 강건성 분석은 실행하지 않았습니다.",
        },
        "evidence_boundary": {
            "sealed_holdout_present": False,
            "multiple_testing_correction_documented": False,
            "missing_evidence": ["parameter lock", "validation backtest", "OOS backtest"],
        },
    }
    record = {
        "id": "framework_sideways_h1_20260824",
        "path": str(RUN),
        "experiment_date": "2026-08-24",
        "evaluation_state": "NO_VALIDATION_BACKTEST_SUPPORT",
        "evaluation_run_id": "SIDEWAYS_full_framework_04",
        "evaluation_started_at": "2026-08-24T10:23:50.495530+00:00",
        "evaluation_completed_at": completed_at,
        "evaluation_subject": "catalog_policy_high_spread_regime_discovery_20260824/SIDEWAYS/H1",
        "evaluation_label": "MK03 · SIDEWAYS · H1",
        "group_id": "FRAMEWORK",
        "window_id": "MK03-SIDEWAYS-DISCOVERY",
        "algorithm_id": ALGORITHM_ID,
        "algorithm_label": "Framework H1 · ofi_depth_10 < q80",
        "package_content_hash": state["artifacts"]["implementation_set"],
        "performance_status_label": "발굴 진입 재생 · 음수",
        "performance_status_class": "is-inconclusive",
        "profit_check": {
            "verdict": "NOT_SUPPORTED",
            "primary": "sum_queue_net_bps",
            "secondary": "mean_queue_net_bps_per_attempt",
            "sum_queue_net_bps": float(net.sum()),
            "mean_queue_net_bps_per_attempt": float(net.sum() / len(frame)),
            "attempts": int(len(frame)),
            "fills": int(len(filled)),
            "robustness_used": False,
        },
        "evaluation_summary": summary,
        "adapter_version": "framework_entry_refinement_replay.v1",
        "symbols": [{key: value for key, value in symbol.items() if key != "trades"} for symbol in symbols],
        "discovery_dates": ["20260318", "20260330", "20260403"],
        "oos_dates": [],
        "display_dates": ["20260318", "20260330", "20260403"],
        "display_dates_label": "발굴 진입 재생 날짜",
        "entry_structure": [["ofi_depth_10", "<", 0.8]],
        "entry_rule_labels": [
            "진입 · ofi_depth_10은 1~10호가에서 매수호가가 줄거나 아래로 내려가고, 매도호가가 늘거나 아래로 내려오는 변화를 합친 순호가흐름입니다. 전일 같은 종목의 80백분위보다 낮을 때 BID1 매수 주문을 냅니다. 즉 강한 매수 쏠림 상위 20%는 빼고, 약한 매수 또는 매도 쪽으로 기운 호가 변화를 포착합니다.",
        ],
        "hypothesis_summary": "이 가설은 10단계 호가창이 매도 쪽으로 기운 순간을 일시적 유동성 압력의 대용치로 봅니다. 압력이 일시적이면 매수호가가 다시 채워지고 BID1이 회복돼, BID1에 매수 체결된 뒤에도 팔 수 있는 BID1 가격이 더 올라갈 수 있다는 생각입니다. 다만 ofi_depth_10은 신규 주문과 취소를 구분하지 못하고, 이 H1에서는 단기 가격 변화와의 시간 순서도 확인되지 않았습니다. 그래서 이는 검증할 가설이지 확인된 메커니즘은 아닙니다. q80도 확정값이 아니라 진입 재생에 쓴 초기값이며 Parameter lock은 얻지 못했습니다.",
        "exit_rule": [],
        "exit_rule_labels": [
            "손절 · 체결 뒤 BID1이 진입가보다 gross 기준 10bps 이상 내려가면, 그 즉시 BID1으로 시장가 매도합니다. 이 규칙이 먼저 발동하면 추적 청산보다 우선합니다.",
            "추적 청산 · 고정 익절선은 없습니다. 체결 뒤 지금까지 가장 높았던 ASK1에서 10bps 이상 밀리면 ASK1 지정가 매도를 시작합니다. ASK1이 바뀌면 새 ASK1으로 다시 게시합니다.",
            "추적 주문 실패 · 추적 ASK1 지정가가 60초 안에 체결되지 않으면 BID1으로 시장가 매도합니다. 그 대기 중에도 -10bps 손절은 계속 우선합니다.",
            "시간 종료 · 체결 뒤 30초 안에 손절이나 추적 청산이 시작되지 않으면 BID1으로 시장가 매도합니다.",
        ],
        "execution_model": "BID1 maker entry · canonical queue exit",
        "attempts": int(len(frame)),
        "modeled_entry_fills": int(len(filled)),
        "completed_trades": int(len(filled)),
        "maker_exits": 0,
        "taker_exits": int(len(filled)),
        "trade_count": int(len(filled)),
        "trade_catalog_url": f"evaluation-trade-replay-catalogs/{ALGORITHM_ID}.json",
    }

    remove_existing_record(payload)
    payload["runs"].append(record)
    payload["hierarchy"].append({
        "id": "FRAMEWORK",
        "label": "Framework",
        "evaluation_window_count": 1,
        "profitable_algorithm_count": 0,
        "trade_count": int(len(filled)),
        "windows": [{
            "id": "MK03-SIDEWAYS-DISCOVERY",
            "label": "MK03 · SIDEWAYS · Discovery entry replay",
            "profitable_algorithm_count": 0,
            "trade_count": int(len(filled)),
            "algorithms": [record],
        }],
    })
    refresh_group_counts(payload)
    payload["created_at"] = completed_at
    payload["title"] = "최근 공용 실행 · 알고리즘 전체 거래 리플레이"
    payload["filter"]["execution_records"] = "final-OOS profitable packages plus explicitly labeled framework discovery entry replays"
    payload["population"]["framework_research_records"] = 1
    payload["display_contract"]["hierarchy"] = "group > evaluation window > execution record > symbol > completed trade interval"
    note = "framework discovery entry replays are shown with their actual status and are not final-OOS profitability evidence"
    if note not in payload["limitations"]:
        payload["limitations"].append(note)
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
