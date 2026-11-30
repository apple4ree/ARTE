"""성과 표에 실을 알고리즘만 골라 가벼운 목록 파일을 만든다.

CUTOFF_DATE 이후에 실행된 기록만 남긴다. 창·카탈로그 파일은 건드리지 않는다.
"""

from __future__ import annotations

import csv
import gzip
import json
from datetime import date
from pathlib import Path

SITE = Path(__file__).parent / "hybrid_site"
PAYLOAD_PATH = SITE / "evaluation-trade-replay.json"
OUT_PATH = SITE / "performance-index.json"
CUTOFF_DATE = date(2026, 8, 31)

STAGE_ORDER = ("discovery", "validation", "oos", "exploration")

ALGORITHM_KEYS = (
    "algorithm_id",
    "algorithm_label",
    "performance_status_label",
    "performance_status_class",
    "family_id",
    "group_id",
    "window_id",
    "trade_count",
    "symbol_count",
    "symbol_scope_label",
    "trade_win_rate",
    "stage_win_rates",
    "stage_metrics",
    "oos_dates",
    "profit_check",
    "evaluation_summary",
    "experiment_date",
    "evaluation_started_at",
    "evaluation_completed_at",
)



def win_rates(algorithm: dict) -> tuple[float | None, dict[str, dict]]:
    """전체 체결 장부를 우선 사용하고, 없으면 카탈로그에서 승률을 센다."""
    def trades():
        ledger_url = (algorithm.get("individual_ledger") or {}).get("url")
        if ledger_url and (SITE / ledger_url).exists():
            with gzip.open(SITE / ledger_url, "rt", encoding="utf-8", newline="") as source:
                yield from csv.DictReader(source)
            return
        url = algorithm.get("trade_catalog_url")
        if url and (SITE / url).exists():
            catalog = json.loads((SITE / url).read_text(encoding="utf-8"))
            for symbol in catalog.get("symbols", []):
                yield from symbol.get("trades", [])

    total = wins = 0
    per: dict[str, list[int]] = {}
    for trade in trades():
        value = float(trade.get("net_bps") or trade.get("stored_net_bps") or 0.0)
        total += 1
        wins += value > 0
        row = per.setdefault(trade.get("stage") or "미분류", [0, 0])
        row[0] += 1
        row[1] += value > 0
    if not total:
        return None, {}
    stages = {
        stage: {"trades": per[stage][0], "wins": per[stage][1],
                "rate": round(per[stage][1] / per[stage][0], 4)}
        for stage in STAGE_ORDER if stage in per
    }
    return round(wins / total, 4), stages


def execution_date(algorithm: dict) -> date | None:
    raw = str(
        algorithm.get("evaluation_completed_at")
        or algorithm.get("evaluation_started_at")
        or algorithm.get("experiment_date")
        or ""
    )
    if len(raw) == 8 and raw.isdigit():
        return date(int(raw[:4]), int(raw[4:6]), int(raw[6:]))
    try:
        return date.fromisoformat(raw[:10])
    except ValueError:
        return None


def slim(algorithm: dict) -> dict:
    row = {key: algorithm[key] for key in ALGORITHM_KEYS if key in algorithm}
    rate, stages = win_rates(algorithm)
    if rate is not None:
        row["trade_win_rate"] = rate
        row["stage_win_rates"] = stages
    ledger = (algorithm.get("evaluation_summary") or {}).get("ledger")
    if ledger is None:
        row.pop("evaluation_summary", None)
    else:
        row["evaluation_summary"] = {"ledger": ledger}
    check = algorithm.get("profit_check") or {}
    if "sum_queue_net_bps" in check:
        row["profit_check"] = {"sum_queue_net_bps": check["sum_queue_net_bps"]}
    else:
        row.pop("profit_check", None)
    return row


def main() -> None:
    payload = json.loads(PAYLOAD_PATH.read_text(encoding="utf-8"))
    hierarchy = []
    kept = 0
    dropped = 0
    for group in payload["hierarchy"]:
        windows = []
        for window in group.get("windows", []):
            rows = []
            for algorithm in window.get("algorithms", []):
                run_date = execution_date(algorithm)
                if run_date is None or run_date < CUTOFF_DATE:
                    dropped += 1
                    continue
                rows.append(slim(algorithm))
                kept += 1
            if rows:
                windows.append({"id": window.get("id"), "label": window.get("label"), "algorithms": rows})
        if windows:
            hierarchy.append({"id": group.get("id"), "label": group.get("label"), "windows": windows})

    index = {
        "schema": payload["schema"],
        "created_at": payload["created_at"],
        "cutoff_date": CUTOFF_DATE.isoformat(),
        "algorithm_total": kept,
        "hierarchy": hierarchy,
    }
    OUT_PATH.write_text(json.dumps(index, ensure_ascii=False), encoding="utf-8")
    size = OUT_PATH.stat().st_size
    print(f"{kept}개 유지 · {dropped}개 제외 · {OUT_PATH.name} {size / 1024:.0f} KB")


if __name__ == "__main__":
    main()
