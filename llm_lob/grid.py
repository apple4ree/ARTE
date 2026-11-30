"""원본 parquet → 1초 격자. 정규장(09:30~16:00 ET) 23,400초.

초 s 의 호가 = [s, s+1) 안 마지막 메시지 직후의 상위 5단계. 메시지가 없던 초는 앞 초 값.
체결량 = 그 초 안 체결 행(data_type 11)의 수량 합. 방향은 Databento 의 `source_side` 로
B = 매수 주도, A = 매도 주도. N(방향 없음)은 어느 쪽에도 넣지 않는다.

수량 단위(unit) = 창고 날짜의 1호가 수량(매수·매도) 중앙값. 프롬프트의 수량은 이 배수다.

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.grid
"""
from __future__ import annotations

import json
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from . import config as C

SECONDS = 23_400
COLS = [f"{side}{i}_{kind}" for side in ("bid", "ask") for i in range(1, C.LEVELS + 1)
        for kind in ("price", "quantity")]


def path(symbol, date):
    return C.DATA / "grid" / f"{symbol}_{date}.npz"


def build(job):
    symbol, date = job
    df = pd.read_parquet(C.SOURCE / date / f"{symbol}_XNAS_{date}.parquet",
                         columns=["ts_event", "data_type", "source_side", "trading_volume"] + COLS)
    open_ns = pd.Timestamp(f"{date} {C.SESSION[0]}", tz=ZoneInfo(C.TZ)).value
    sec = (df["ts_event"].to_numpy(np.int64) - open_ns) // 1_000_000_000
    before = sec < 0
    df = df.assign(sec=sec)

    book = df[~before & (sec < SECONDS)].groupby("sec")[COLS].last()
    first = df[before][COLS].iloc[-1]            # 개장 전 마지막 상태로 0초를 채울 수 있게
    book = book.reindex(np.arange(SECONDS))
    if pd.isna(book.iloc[0, 0]):
        book.iloc[0] = first
    book = book.ffill()

    px = lambda side: book[[f"{side}{i}_price" for i in range(1, C.LEVELS + 1)]].to_numpy(float)
    qty = lambda side: book[[f"{side}{i}_quantity" for i in range(1, C.LEVELS + 1)]].to_numpy(float)
    bid_px, ask_px = np.round(px("bid") / C.TICK).astype(np.int64), np.round(px("ask") / C.TICK).astype(np.int64)
    bid_q, ask_q = qty("bid"), qty("ask")

    trades = df[(df["data_type"] == 11) & ~before & (sec < SECONDS)]
    vol = lambda s: (trades[trades["source_side"] == s].groupby("sec")["trading_volume"].sum()
                     .reindex(np.arange(SECONDS), fill_value=0).to_numpy(float))
    out = dict(bid_px=bid_px, bid_q=bid_q, ask_px=ask_px, ask_q=ask_q, buy=vol("B"), sell=vol("A"))

    # 5단계가 다 차 있고 교차하지 않아야 정상 호가다. 원본이 이걸 어기면 여기서 멈춘다.
    assert (bid_px > 0).all() and (ask_px > 0).all() and (bid_q > 0).all() and (ask_q > 0).all(), (symbol, date)
    assert (bid_px[:, 0] < ask_px[:, 0]).all(), (symbol, date)
    path(symbol, date).parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(path(symbol, date), **out)
    return symbol, date


@lru_cache(maxsize=None)
def load(symbol, date):
    with np.load(path(symbol, date)) as z:
        return {k: z[k] for k in z.files}


def units():
    """종목별 수량 단위. 창고 날짜만으로 계산한다."""
    f = C.DATA / "units.json"
    if not f.exists():
        out = {}
        for s in C.SYMBOLS:
            q = np.concatenate([np.concatenate([load(s, d)["bid_q"][:, 0], load(s, d)["ask_q"][:, 0]])
                                for d in C.LIBRARY])
            out[s] = float(np.median(q))
        f.write_text(json.dumps(out, indent=1))
    return json.loads(f.read_text())


def main():
    jobs = [(s, d) for s in C.SYMBOLS for split in C.SPLITS.values() for d in split
            if not path(s, d).exists()]
    with ProcessPoolExecutor(4) as pool:
        for done in pool.map(build, jobs):
            print(*done, flush=True)
    print(units())


if __name__ == "__main__":
    main()
