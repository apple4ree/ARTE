"""성과 표 알고리즘마다 장중 시간대별 누적 net 곡선 데이터를 만든다.

카탈로그의 거래를 체결 틱의 실제 시각으로 옮겨 5분 칸에 담는다.
상세 페이지가 이 파일을 읽어 SVG 로 그린다.
"""

from __future__ import annotations

import json
import os
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from framework import data  # noqa: E402

SITE = Path(__file__).parent / "hybrid_site"
INDEX_PATH = SITE / "performance-index.json"
PAYLOAD_PATH = SITE / "evaluation-trade-replay.json"
OUT_DIR = SITE / "performance-intraday"

SESSION_START_SEC = 9 * 3600
BIN_MINUTES = 5
BINS = 390 // BIN_MINUTES
STAGES = ("discovery", "validation", "oos", "exploration")


def read_json(path: Path | str) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def catalog_paths() -> list[tuple[str, Path]]:
    index = read_json(INDEX_PATH)
    wanted = {
        a["algorithm_id"]
        for g in index["hierarchy"] for w in g["windows"] for a in w["algorithms"]
    }
    payload = read_json(PAYLOAD_PATH)
    found = []
    for group in payload["hierarchy"]:
        for window in group.get("windows", []):
            for algorithm in window.get("algorithms", []):
                if algorithm["algorithm_id"] not in wanted:
                    continue
                url = algorithm.get("trade_catalog_url")
                if url and (SITE / url).exists():
                    found.append((algorithm["algorithm_id"], SITE / url))
    return found


def main() -> None:
    entries = catalog_paths()
    # (종목, 날짜) 를 한 번만 읽으려고 거래를 쌍 기준으로 모은다.
    by_pair: dict[tuple[str, str], list[dict]] = defaultdict(list)
    per_algorithm: dict[str, list[dict]] = {}
    for algorithm_id, path in entries:
        trades = [t for s in read_json(path).get("symbols", []) for t in s.get("trades", [])]
        per_algorithm[algorithm_id] = trades
        for trade in trades:
            by_pair[(str(trade["symbol"]), str(trade["date"]))].append(trade)

    missing = 0
    for done, (pair, trades) in enumerate(sorted(by_pair.items()), start=1):
        symbol, date = pair
        try:
            arrays, _source = data.load(symbol, date)
        except Exception:
            missing += len(trades)
            continue
        time_s = arrays["time_s"]
        last = len(time_s) - 1
        for trade in trades:
            index = int(trade.get("fill_i", trade["signal_i"]))
            if not 0 <= index <= last:
                missing += 1
                continue
            trade["_minute"] = (float(time_s[index]) - SESSION_START_SEC) / 60.0
        if done % 500 == 0:
            print(f"  {done}/{len(by_pair)}쌍", flush=True)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    written = 0
    for algorithm_id, trades in per_algorithm.items():
        stages: dict[str, dict] = {}
        for stage in STAGES:
            rows = [t for t in trades if t.get("stage") == stage and "_minute" in t]
            if not rows:
                continue
            net = [0.0] * BINS
            fills = [0] * BINS
            for trade in rows:
                slot = min(BINS - 1, max(0, int(trade["_minute"] // BIN_MINUTES)))
                net[slot] += float(trade.get("stored_net_bps") or 0.0)
                fills[slot] += 1
            cumulative = []
            running = 0.0
            for value in net:
                running += value
                cumulative.append(round(running, 2))
            stages[stage] = {
                "cum_net": cumulative,
                "fills": fills,
                "total_net": cumulative[-1],
                "total_fills": len(rows),
                "dates": sorted({str(t["date"]) for t in rows}),
            }
        if not stages:
            continue
        (OUT_DIR / f"{algorithm_id}.json").write_text(json.dumps({
            "schema": "performance_intraday.v1",
            "algorithm_id": algorithm_id,
            "bin_minutes": BIN_MINUTES,
            "bins": BINS,
            "stages": stages,
        }, ensure_ascii=False), encoding="utf-8")
        written += 1

    size = sum(p.stat().st_size for p in OUT_DIR.glob("*.json"))
    print(f"알고리즘 {written}개 · {size / 1024:.0f} KB · 시각을 못 구한 거래 {missing:,}건")


if __name__ == "__main__":
    main()
