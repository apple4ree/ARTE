"""Sandbox_4 Catalog 탐색 상위 5개를 성과 포털 기록으로 내보낸다."""

from __future__ import annotations

import csv
import json
import re
import sys
from collections import defaultdict
from datetime import datetime, timezone
from itertools import groupby
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from framework import data  # noqa: E402
from framework.config import TICK_ROOT  # noqa: E402

SITE = Path(__file__).parent / "hybrid_site"
PAYLOAD_PATH = SITE / "evaluation-trade-replay.json"
DISCOVERY_PATH = PROJECT_ROOT / (
    "Sandbox_4/catalog_causal_search/"
    "stop120_trail30_900s_focused_screen_300_first15/candidate_summary.csv"
)
VALIDATION_PATH = PROJECT_ROOT / (
    "Sandbox_4/catalog_causal_search/"
    "stop120_trail30_900s_validation_all_common/candidate_summary.csv"
)
TRADE_LEDGER_ROOT = PROJECT_ROOT / (
    "Sandbox_4/catalog_causal_search/stop120_trail30_900s_top5_trade_ledgers"
)
DISCOVERY_TRADE_LEDGER_PATH = TRADE_LEDGER_ROOT / "discovery/filled_trade_ledger.csv"
VALIDATION_TRADE_LEDGER_PATH = TRADE_LEDGER_ROOT / "validation/filled_trade_ledger.csv"
GROUP_ID = "SANDBOX4_CATALOG_STOP120_TRAIL30_H900"
WINDOW_ID = "CATALOG-CAUSAL-STOP120-TRAIL30-H900"
ALGORITHM_PREFIX = "SANDBOX4-CATALOG-STOP120-TRAIL30-H900-"
DISCOVERY_DATES = [
    "20260316", "20260317", "20260318", "20260319", "20260320",
    "20260323", "20260324", "20260325", "20260326", "20260327",
    "20260330", "20260331", "20260401", "20260402", "20260403",
]
VALIDATION_DATES = [
    "20260407", "20260408", "20260409", "20260410", "20260413", "20260414", "20260415",
]


def read_csv(path: Path) -> dict[str, dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return {row["candidate_id"]: row for row in csv.DictReader(handle)}


def integer(row: dict[str, str], key: str) -> int:
    return int(row[key])


def decimal(row: dict[str, str], key: str) -> float:
    return float(row[key])


def feature_values(candidate_id: str) -> tuple[int, int, int, int]:
    pattern = (
        r"ratio(?P<ratio>\d+)__book_imbalance__>=q(?P<imbalance>[\d.]+)"
        r"__AND__signed_aggr_flow_20__>=q(?P<flow>[\d.]+)"
        r"__AND__bid_depth_total_5__>=q(?P<depth>[\d.]+)"
    )
    match = re.fullmatch(pattern, candidate_id)
    if match is None:
        raise ValueError(f"예상하지 않은 Catalog 후보 ID: {candidate_id}")
    values = match.groupdict()
    return (
        int(values["ratio"]),
        round(float(values["imbalance"]) * 100),
        round(float(values["flow"]) * 100),
        round(float(values["depth"]) * 100),
    )


def stage(row: dict[str, str], dates: list[str]) -> dict:
    return {
        "dates": dates,
        "net_bps": decimal(row, "net_bps_total"),
        "attempts": integer(row, "decisions"),
        "fills": integer(row, "fills"),
        "unfilled": integer(row, "unfilled"),
        "censored": integer(row, "censored"),
        "wins": integer(row, "positive_fills"),
        "net_bps_per_decision": decimal(row, "net_bps_per_decision"),
        "net_bps_per_fill": decimal(row, "net_bps_per_fill"),
    }


def write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def read_trade_ledger(path: Path, stage_name: str) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return [{**row, "stage": stage_name} for row in csv.DictReader(handle)]


def format_time(seconds: float) -> str:
    whole = int(seconds)
    return f"{whole // 3600:02d}:{(whole % 3600) // 60:02d}:{whole % 60:02d}"


def window_points(arrays: dict[str, Any], signal_i: int, fill_i: int, exit_i: int) -> dict:
    time_s = arrays["time_s"]
    last_i = len(time_s) - 1
    post_fill_i = int(time_s.searchsorted(time_s[fill_i] + 30.0, side="left"))
    start_i = max(0, signal_i - 80)
    end_i = min(last_i, max(exit_i + 120, post_fill_i))
    bid = arrays["bid_price"][:, 0]
    ask = arrays["ask_price"][:, 0]
    return {
        "start_i": start_i,
        "end_i": end_i,
        "points": [{
            "i": int(index),
            "relative_tick": int(index - signal_i),
            "t_sec": float(time_s[index]),
            "time": format_time(float(time_s[index])),
            "bid": float(bid[index]),
            "ask": float(ask[index]),
            "mid": float((bid[index] + ask[index]) / 2.0),
        } for index in range(start_i, end_i + 1)],
    }


def build_trade_catalog(algorithm_id: str, rows: list[dict[str, str]]) -> tuple[list[dict], int, int]:
    catalog_symbols: dict[str, list[dict]] = defaultdict(list)
    maker_exits = 0
    ordered_rows = sorted(rows, key=lambda row: (row["symbol"], row["date"], int(row["decision_index"])))
    for (symbol, date), grouped in groupby(ordered_rows, key=lambda row: (row["symbol"], row["date"])):
        grouped_rows = list(grouped)
        arrays, _ = data.load(symbol, date, TICK_ROOT)
        time_s = arrays["time_s"]
        for row in grouped_rows:
            signal_i = int(row["entry_tick"])
            fill_i = int(row["fill_tick"])
            exit_i = int(row["exit_tick"])
            if not (0 <= signal_i <= fill_i <= exit_i < len(time_s)):
                raise RuntimeError(f"원장 tick이 원본 호가 범위를 벗어남: {symbol}/{date}/{row['decision_index']}")
            reason = row["exit_reason"]
            maker = reason in {"trailing_ask1", "trailing_repriced_ask1"}
            maker_exits += int(maker)
            trade_id = f"{algorithm_id}-{symbol}-{date}-decision-{row['decision_index']}"
            window_name = f"{trade_id}.json"
            catalog_symbols[symbol].append({
                "trade_id": trade_id,
                "stage": row["stage"],
                "symbol": symbol,
                "date": date,
                "signal_i": signal_i,
                "fill_i": fill_i,
                "policy_i": exit_i,
                "exit_i": exit_i,
                "entry_price": float(row["entry_price"]),
                "exit_price": float(row["exit_price"]),
                "passive_exit_price": float(row["exit_price"]) if maker else None,
                "exit_mode": "maker" if maker else "taker",
                "passive_exit_order_posted": maker,
                "exit_reason": reason,
                "stored_net_bps": float(row["net_bps"]),
                "signal_time": format_time(float(time_s[signal_i])),
                "fill_time": format_time(float(time_s[fill_i])),
                "policy_time": format_time(float(time_s[exit_i])),
                "exit_time": format_time(float(time_s[exit_i])),
                "signal_to_fill_seconds": float(time_s[fill_i] - time_s[signal_i]),
                "hold_seconds": float(row["holding_seconds"]),
                "window_url": f"evaluation-trade-replay-windows/{window_name}",
            })
            write_json(SITE / "evaluation-trade-replay-windows" / window_name, {
                "schema": "evaluation_trade_window.v1",
                "trade_id": trade_id,
                "window": window_points(arrays, signal_i, fill_i, exit_i),
            })
    symbols = [
        {"id": symbol, "label": symbol, "trade_count": len(trades), "trades": trades}
        for symbol, trades in sorted(catalog_symbols.items())
    ]
    write_json(SITE / "evaluation-trade-replay-catalogs" / f"{algorithm_id}.json", {
        "schema": "evaluation_trade_algorithm_catalog.v1",
        "algorithm_id": algorithm_id,
        "trade_count": len(rows),
        "symbols": symbols,
    })
    return ([{key: value for key, value in symbol.items() if key != "trades"} for symbol in symbols],
            maker_exits, len(rows) - maker_exits)


def record(rank: int, discovery: dict[str, str], validation: dict[str, str],
           trade_rows: list[dict[str, str]], completed_at: str) -> dict:
    ratio, imbalance_q, flow_q, depth_q = feature_values(discovery["candidate_id"])
    discovery_stage = stage(discovery, DISCOVERY_DATES)
    validation_stage = stage(validation, VALIDATION_DATES)
    attempts = discovery_stage["attempts"] + validation_stage["attempts"]
    fills = discovery_stage["fills"] + validation_stage["fills"]
    unfilled = discovery_stage["unfilled"] + validation_stage["unfilled"]
    censored = discovery_stage["censored"] + validation_stage["censored"]
    wins = discovery_stage["wins"] + validation_stage["wins"]
    total_net = discovery_stage["net_bps"] + validation_stage["net_bps"]
    algorithm_id = (
        f"{ALGORITHM_PREFIX}R{ratio}-BI{imbalance_q}-FLOW{flow_q}-BID{depth_q}"
    )
    if len(trade_rows) != fills:
        raise RuntimeError(f"{discovery['candidate_id']}의 체결 행 수가 집계와 다름")
    symbols, maker_exits, taker_exits = build_trade_catalog(algorithm_id, trade_rows)
    condition = (
        f"스프레드/왕복수수료 비율 ≥ {ratio} ∧ book_imbalance ≥ 전일 q{imbalance_q} "
        f"∧ signed_aggr_flow_20 ≥ 전일 q{flow_q} ∧ bid_depth_total_5 ≥ 전일 q{depth_q}"
    )
    return {
        "id": algorithm_id.lower(),
        "path": [
            str(DISCOVERY_PATH.relative_to(PROJECT_ROOT)),
            str(VALIDATION_PATH.relative_to(PROJECT_ROOT)),
            str(DISCOVERY_TRADE_LEDGER_PATH.relative_to(PROJECT_ROOT)),
            str(VALIDATION_TRADE_LEDGER_PATH.relative_to(PROJECT_ROOT)),
        ],
        "experiment_date": completed_at[:10],
        "evaluation_state": "DISCOVERY_POSITIVE_VALIDATION_NEGATIVE",
        "evaluation_run_id": f"sandbox4_catalog_top5/{rank}",
        "evaluation_completed_at": completed_at,
        "evaluation_subject": discovery["candidate_id"],
        "evaluation_label": f"Catalog Top {rank} · 발굴 총 NET 순위",
        "group_id": GROUP_ID,
        "window_id": WINDOW_ID,
        "algorithm_id": algorithm_id,
        "algorithm_label": f"Catalog Top {rank} · ratio {ratio} · BI q{imbalance_q} / Flow q{flow_q} / Bid q{depth_q}",
        "package_content_hash": "sandbox4-catalog-stop120-trail30-h900-top5",
        "performance_status_label": "발굴 양수 · Val 음수",
        "performance_status_class": "is-inconclusive",
        "profit_check": {
            "verdict": "VALIDATION_NEGATIVE",
            "primary": "discovery_and_validation_net_bps",
            "secondary": "validation_net_bps",
            "sum_queue_net_bps": total_net,
            "mean_queue_net_bps_per_attempt": total_net / attempts,
            "attempts": attempts,
            "fills": fills,
            "robustness_used": False,
        },
        "evaluation_summary": {
            "schema": "evaluation_trade_common_evaluation_summary.v1",
            "evaluation_run_id": f"sandbox4_catalog_top5/{rank}",
            "completed_at": completed_at,
            "evaluation_state": "DISCOVERY_POSITIVE_VALIDATION_NEGATIVE",
            "synthesis": {
                "status": "DISCOVERY_POSITIVE_VALIDATION_NEGATIVE",
                "summary": "This Catalog candidate ranked in the top five by positive discovery net result, then produced a negative result in the next all-common-stock validation window. It is an exploration record, not a validated profitable algorithm or OOS result.",
                "summary_ko": "이 Catalog 후보는 발굴 구간 총 NET 상위 5개였지만, 다음 전 보통주 Validation 구간에서는 음수였습니다. 탐색 기록이며 검증된 수익 알고리즘이나 OOS 결과가 아닙니다.",
                "display_scope": "300-common-stock discovery screen followed by all-common-stock validation; no OOS run",
                "authority": {"promotion": "none", "gate_override": "forbidden"},
            },
            "specialists": [],
            "status_counts": {
                "DISCOVERY_REPLAY_COMPLETE": 1,
                "VALIDATION_REPLAY_COMPLETE": 1,
                "VALIDATION_NEGATIVE": 1,
            },
            "ledger": {
                "attempts": attempts,
                "fills": fills,
                "unfilled": unfilled,
                "censored": censored,
                "fill_rate": fills / attempts,
                "wins": wins,
                "losses": fills - wins,
                "flats": unfilled + censored,
                "filled_win_rate": wins / fills,
                "net_bps": total_net,
                "profit_factor": None,
            },
            "robustness": {"status": "NOT_RUN", "summary": "Validation이 음수여서 OOS 백테스트는 실행하지 않았습니다."},
            "evidence_boundary": {
                "sealed_holdout_present": False,
                "multiple_testing_correction_documented": False,
                "missing_evidence": ["positive validation", "OOS backtest"],
            },
        },
        "adapter_version": "sandbox4_catalog_trade_ledger.v1",
        "symbol_count": 2497,
        "symbol_scope_label": "발굴 300 보통주 · Validation 2,497 보통주",
        "symbols": symbols,
        "discovery_dates": DISCOVERY_DATES,
        "validation_dates": VALIDATION_DATES,
        "oos_dates": [],
        "display_dates": DISCOVERY_DATES + VALIDATION_DATES,
        "display_dates_label": "발굴 300 보통주 15일 · Validation 2,497 보통주 7일",
        "entry_structure": [
            ["spread_to_round_trip_cost_ratio", ">=", ratio],
            ["book_imbalance", ">=", imbalance_q / 100],
            ["signed_aggr_flow_20", ">=", flow_q / 100],
            ["bid_depth_total_5", ">=", depth_q / 100],
        ],
        "entry_rule_labels": [
            f"진입 · {condition}. 분위수는 같은 종목의 직전 유효일 분포로 계산하고, 모든 조건이 맞으면 BID1 매수 주문을 냅니다.",
        ],
        "hypothesis_summary": (
            "넓은 스프레드가 23bps 왕복 수수료를 덮을 만큼 크고, 호가창의 매수 쏠림·공격적 순매수 체결·"
            "1~5호가 매수 잔량이 함께 강한 순간을 고르는 탐색 조건입니다. 발굴에서는 양수였지만 Validation에서 "
            "음수였으므로, 이 조합이 안정적으로 수익을 낸다고 볼 수 없습니다."
        ),
        "exit_rule": [],
        "exit_rule_labels": [
            "손절 · 체결 뒤 BID1이 진입가보다 gross 기준 120bps 이상 내려가면 BID1으로 시장가 매도합니다.",
            "추적 청산 · 최고 ASK1에서 30bps 이상 밀리면 ASK1 지정가 매도를 시작하고, ASK1이 바뀌면 새 ASK1으로 다시 게시합니다.",
            "추적 주문 실패 · 지정가가 60초 안에 체결되지 않으면 BID1으로 시장가 매도합니다. 대기 중에도 −120bps 손절은 우선합니다.",
            "시간 종료 · 체결 뒤 900초 안에 끝나지 않으면, 900초가 지난 뒤 처음 관측된 BID1으로 시장가 매도합니다.",
            "수수료 · 왕복 23bps를 순수익 계산에 반영했습니다.",
        ],
        "execution_model": "BID1 maker entry · −120bp stop · −30bp highest-ASK1 trail · 60s limit fallback · 900s BID1 cap · 23bps round-trip fee",
        "attempts": attempts,
        "modeled_entry_fills": fills,
        "completed_trades": fills,
        "maker_exits": maker_exits,
        "taker_exits": taker_exits,
        "trade_count": fills,
        "trade_catalog_url": f"evaluation-trade-replay-catalogs/{algorithm_id}.json",
        "stage_metrics": {
            "note": "재생된 개별 체결 장부 기준 순 성과입니다.",
            "discovery": discovery_stage,
            "validation": validation_stage,
        },
    }


def refresh_group_counts(payload: dict) -> None:
    for group in payload["hierarchy"]:
        for window in group["windows"]:
            window["trade_count"] = sum(int(row.get("trade_count", 0)) for row in window["algorithms"])
            window["profitable_algorithm_count"] = sum(
                row.get("profit_check", {}).get("verdict") == "PROFITABLE"
                for row in window["algorithms"]
            )
        group["evaluation_window_count"] = len(group["windows"])
        group["trade_count"] = sum(window["trade_count"] for window in group["windows"])
        group["profitable_algorithm_count"] = sum(
            window["profitable_algorithm_count"] for window in group["windows"]
        )


def main() -> None:
    discovery = read_csv(DISCOVERY_PATH)
    validation = read_csv(VALIDATION_PATH)
    trade_rows_by_candidate: dict[str, list[dict[str, str]]] = defaultdict(list)
    for path, stage_name in (
            (DISCOVERY_TRADE_LEDGER_PATH, "discovery"),
            (VALIDATION_TRADE_LEDGER_PATH, "validation")):
        for row in read_trade_ledger(path, stage_name):
            trade_rows_by_candidate[row["candidate_id"]].append(row)
    top_five = sorted(discovery.values(), key=lambda row: decimal(row, "net_bps_total"), reverse=True)[:5]
    completed_at = datetime.now(timezone.utc).isoformat()
    records = [
        record(rank, row, validation[row["candidate_id"]],
               trade_rows_by_candidate[row["candidate_id"]], completed_at)
        for rank, row in enumerate(top_five, 1)
    ]

    with PAYLOAD_PATH.open(encoding="utf-8") as handle:
        payload = json.load(handle)
    ids = {row["algorithm_id"] for row in records}
    payload["runs"] = [row for row in payload.get("runs", []) if row.get("algorithm_id") not in ids]
    payload["hierarchy"] = [row for row in payload["hierarchy"] if row.get("id") != GROUP_ID]
    payload["runs"].extend(records)
    payload["hierarchy"].append({
        "id": GROUP_ID,
        "label": "Sandbox 4 · Catalog 발굴 상위 5",
        "windows": [{
            "id": WINDOW_ID,
            "label": "전일 분위수 Catalog · −120bp / −30bp / 900초",
            "algorithms": records,
        }],
    })
    refresh_group_counts(payload)
    payload["created_at"] = completed_at
    payload.setdefault("population", {})["sandbox4_catalog_top5_records"] = len(records)
    payload.setdefault("source_artifacts", [])
    for path in (DISCOVERY_PATH, VALIDATION_PATH,
                 DISCOVERY_TRADE_LEDGER_PATH, VALIDATION_TRADE_LEDGER_PATH):
        source = str(path.relative_to(PROJECT_ROOT))
        if source not in payload["source_artifacts"]:
            payload["source_artifacts"].append(source)
    note = "Sandbox_4 Catalog top-five records are discovery-ranked and validation-negative; they are not profitable validation or OOS algorithms."
    if note not in payload.setdefault("limitations", []):
        payload["limitations"].append(note)
    with PAYLOAD_PATH.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    print(f"wrote {len(records)} Sandbox_4 Catalog top-five records")


if __name__ == "__main__":
    main()
