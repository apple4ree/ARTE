"""10종목 틱에서 ARTE 와 같은 호가창 feature 를 계산해 1분마다 한 줄로 남긴다. 학습 비교군(Linear · LSTM ·
PatchTST · DQN · DDPG)의 입력.

framework 는 읽기만 한다 (catalog.compute_features · data.load). ARTE Agent 가 보는 feature 와 계산 정의가 같아야
"같은 정보를 보고 방법만 다르다" 는 비교가 되기 때문이다. 종목 간 비교가 안 되는 가격 수준 feature 는
framework 의 학습 비교군과 같은 규칙으로 뺀다 (baselines_ml.default_features).

한 분의 값은 그 분 [t, t+60s) 안 마지막 틱의 값이다. 봉 t 를 보고 한 결정은 t+1분부터 집행하므로 미래를 보지 않는다.

    FRAMEWORK_MARKET=framework/Experiments/databento_us_split_20260918/us_market.json \\
      taskset -c 0-14,16-63 .venv/bin/python baseline/make_lob_features.py --processes 4
"""
from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))   # framework 를 읽기 전용으로 부른다
SPLIT = Path("/home/dgu/tick/databento_us/split")
A10 = ("AAPL", "AMZN", "GOOGL", "INTC", "IREN", "KLAC", "MSFT", "MU", "NVDA", "PLTR")
DATES = ("20260817", "20260818", "20260819", "20260820", "20260821",
         "20260824", "20260825", "20260826", "20260827", "20260828",
         "20260831", "20260901", "20260902", "20260903", "20260904")


def one(job):
    symbol, date, seconds = job
    from framework import baselines_ml, catalog, data
    arrays, _ = data.load(symbol, date, root=SPLIT, cache_root=None)
    names = baselines_ml.default_features()
    # `mid_price` 는 학습 feature 가 아니라 **label 기준점**으로만 쓴다. 종목 간 비교가 안 되는
    # 가격 수준이라 feature 에서는 계속 빠진다. 1초 표본마다 그 순간의 중간가가 있어야
    # 20분 앞 수익률을 그 초 기준으로 만들 수 있다.
    values = catalog.compute_features(tuple(names) + ("mid_price",), catalog.Book(arrays))
    anchor = values.pop("mid_price")
    time_s = np.asarray(arrays["time_s"], dtype=float)
    slot = np.floor((time_s - float(arrays["session_open_s"])) / float(seconds)).astype(np.int64)
    frame = pd.DataFrame(values).assign(minute=slot, mid=anchor)
    last = frame.groupby("minute").last()
    last["ticks"] = frame.groupby("minute").size()
    day = pd.Timestamp(date)
    open_time = day + pd.to_timedelta(float(arrays["session_open_s"]), unit="s")
    last.index = open_time + pd.to_timedelta(last.index * seconds, unit="s")
    last = last.rename_axis("datetime").reset_index().assign(instrument=symbol)
    return last.astype({c: "float32" for c in last.columns if c not in ("datetime", "instrument", "ticks")})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--processes", type=int, default=4)
    parser.add_argument("--seconds", type=int, default=60,
                        help="표본 간격(초). 60 이 기존 분봉, 1 이면 초 단위")
    args = parser.parse_args()
    Path("/proc/self/oom_score_adj").write_text("1000")
    jobs = [(s, d, args.seconds) for d in DATES for s in A10]
    parts = []
    with ProcessPoolExecutor(args.processes) as pool:
        for (symbol, date, _), part in zip(jobs, pool.map(one, jobs)):
            parts.append(part)
            print(f"{date} {symbol} {len(part)}칸", flush=True)
    tag = "1min" if args.seconds == 60 else f"{args.seconds}s"
    out = HERE / "data" / "a10" / f"lob_features_{tag}.parquet"
    table = pd.concat(parts, ignore_index=True)
    table.to_parquet(out, index=False)
    from framework import market
    (out.with_suffix(".json")).write_text(json.dumps({
        "rows": len(table), "features": [c for c in table.columns
                                         if c not in ("datetime", "instrument", "ticks", "mid")],
        "mid": "label anchor only; excluded from model inputs",
        "rule": f"value of the last tick in [t, t+{args.seconds}s), label = slot start (America/New_York)",
        "seconds": args.seconds,
        "market": market.identity(),
    }, indent=1, default=str))
    print(f"{len(table):,}행 · feature {table.shape[1] - 3}개 → {out}")


if __name__ == "__main__":
    main()
