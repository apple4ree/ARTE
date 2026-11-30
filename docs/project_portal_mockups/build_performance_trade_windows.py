"""성과 표에 실린 알고리즘의 거래 가격경로 창 파일을 틱 데이터에서 만든다.

백테스트를 다시 돌리지 않는다. 카탈로그에 저장된 signal_i·fill_i·exit_i 로
같은 틱 배열의 구간만 잘라 evaluation_trade_window.v1 을 쓰고,
카탈로그의 각 거래에 window_url 을 채운다.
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
WINDOWS_DIR = SITE / "evaluation-trade-replay-windows"
PRE_TICKS = 80
POST_TICKS = 120
POST_FILL_SECONDS = 30.0


def format_time(seconds: float) -> str:
    whole = int(seconds)
    hour, remainder = divmod(whole, 3600)
    minute, second = divmod(remainder, 60)
    return f"{hour:02d}:{minute:02d}:{second:02d}"


def window_points(arrays: dict, signal_i: int, fill_i: int, exit_i: int) -> dict:
    time_s = arrays["time_s"]
    last_i = len(time_s) - 1
    post_fill_i = int(time_s.searchsorted(time_s[fill_i] + POST_FILL_SECONDS, side="left"))
    start_i = max(0, signal_i - PRE_TICKS)
    end_i = min(last_i, max(exit_i + POST_TICKS, post_fill_i))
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


def catalog_paths() -> list[Path]:
    index = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
    wanted = {
        algorithm["algorithm_id"]
        for group in index["hierarchy"]
        for window in group["windows"]
        for algorithm in window["algorithms"]
    }
    payload = json.loads(PAYLOAD_PATH.read_text(encoding="utf-8"))
    paths = []
    for group in payload["hierarchy"]:
        for window in group.get("windows", []):
            for algorithm in window.get("algorithms", []):
                if algorithm["algorithm_id"] not in wanted:
                    continue
                url = algorithm.get("trade_catalog_url")
                if url and (SITE / url).exists():
                    paths.append(SITE / url)
    return paths


def main() -> None:
    only = sys.argv[1] if len(sys.argv) > 1 else None
    paths = [p for p in catalog_paths() if only is None or only in p.name]
    catalogs = {path: json.loads(path.read_text(encoding="utf-8")) for path in paths}

    by_pair: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for catalog in catalogs.values():
        for symbol in catalog.get("symbols", []):
            for trade in symbol.get("trades", []):
                by_pair[(str(trade["symbol"]), str(trade["date"]))].append(trade)

    WINDOWS_DIR.mkdir(parents=True, exist_ok=True)
    written = skipped = 0
    failures: dict[str, int] = defaultdict(int)
    for done, (pair, trades) in enumerate(sorted(by_pair.items()), start=1):
        symbol, date = pair
        try:
            arrays, _source = data.load(symbol, date)
        except Exception as error:  # 종목·날짜 단위 결손은 건너뛰고 집계만 남긴다
            failures[type(error).__name__] += len(trades)
            continue
        last_i = len(arrays["time_s"]) - 1
        for trade in trades:
            signal_i, fill_i, exit_i = int(trade["signal_i"]), int(trade["fill_i"]), int(trade["exit_i"])
            if max(signal_i, fill_i, exit_i) > last_i or min(signal_i, fill_i, exit_i) < 0:
                failures["IndexOutOfRange"] += 1
                continue
            name = f"{trade['trade_id']}.json"
            trade["window_url"] = f"evaluation-trade-replay-windows/{name}"
            target = WINDOWS_DIR / name
            if target.exists():
                skipped += 1
                continue
            artifact = {
                "schema": "evaluation_trade_window.v1",
                "trade_id": trade["trade_id"],
                "window": window_points(arrays, signal_i, fill_i, exit_i),
            }
            target.write_text(json.dumps(artifact, ensure_ascii=False), encoding="utf-8")
            written += 1
        if done % 250 == 0:
            print(f"  {done}/{len(by_pair)}쌍 · 창 {written:,}개 작성", flush=True)

    for path, catalog in catalogs.items():
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)

    total = sum(len(v) for v in by_pair.values())
    print(f"카탈로그 {len(catalogs)}개 · 거래 {total:,}건")
    print(f"창 파일 새로 작성 {written:,} · 이미 있어 건너뜀 {skipped:,}")
    if failures:
        print("실패:", dict(failures))


if __name__ == "__main__":
    main()
