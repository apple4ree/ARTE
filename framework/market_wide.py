"""시장 전체 시계열. 그날 전 보통주와 지수 ETF 를 1초 격자로 모아 둔다 (2026-10-26).

feature 는 종목-일 하나(`catalog.Book`)로 계산되는데, 시장 전체 흐름은 다른 종목들을 봐야 안다.
그래서 날짜마다 한 번 만들어 캐시하고, feature 는 자기 틱 시각의 초로 찾아 읽는다.

    초 s 의 값은 시각 ≤ s 인 원본만 쓴다 (인과적). 틱 시각 t 는 초 ⌊t⌋ 를 읽는다.

담는 것 (09:00:00 ~ 15:20:00, 22,801초):
  kospi200_mid, kosdaq150_mid   지수 ETF(069500 KODEX 200 · 229200 KODEX 코스닥150) 중간가, 마지막 값 이어 붙임
  up_share_300s                 보통주 중 중간가가 300초 전보다 오른 비율 (두 값이 다 있는 종목 중)
  signed_flow_60s               보통주 전체 (매수 주도 − 매도 주도) 체결대금 ÷ 합, 최근 60초
  return_300s_quantiles         10초 격자마다 보통주 300초 수익률(bps)의 0~100 분위 (2,281 × 101)
"""

from __future__ import annotations

import fcntl
import warnings
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from pathlib import Path

import numpy as np
import pyarrow.compute as pc
import pyarrow.parquet as pq

from .config import BACKTEST_CACHE_ROOT, TICK_ROOT

SCHEMA = "market_wide_timeline.v1"
OPEN_S, CLOSE_S = 9 * 3600, 15 * 3600 + 20 * 60
SECONDS = CLOSE_S - OPEN_S + 1
QUANTILE_STEP = 10
INDEX_ETFS = {"kospi200": "069500", "kosdaq150": "229200"}
RETURN_SECONDS, FLOW_SECONDS = 300, 60


def _per_second(path: Path) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
    """한 종목-일: (초마다 마지막 중간가, 초마다 매수 주도 체결대금, 매도 주도 체결대금)."""
    try:
        table = pq.read_table(path, columns=["data_type", "local_time", "bid1_price", "ask1_price",
                                             "current_price", "trading_volume", "askbid_type"])
    except (OSError, ValueError):
        return None
    t = table["local_time"].to_numpy() // 10**6
    seconds = t // 10000 * 3600 + t // 100 % 100 * 60 + t % 100 - OPEN_S
    kind = table["data_type"].to_numpy()
    inside = (seconds >= 0) & (seconds < SECONDS)
    quote = inside & (kind == 12)
    bid, ask = table["bid1_price"].to_numpy().astype(float), table["ask1_price"].to_numpy().astype(float)
    quote &= (bid > 0) & (ask > bid)
    mid = np.full(SECONDS, np.nan)
    if quote.any():
        order = np.argsort(t[quote], kind="stable")
        s, m = seconds[quote][order], ((bid + ask) / 2)[quote][order]
        mid[s] = m                                   # 같은 초면 마지막 값이 남는다
        filled = np.where(np.isfinite(mid), np.arange(SECONDS), -1)
        filled = np.maximum.accumulate(filled)
        mid = np.where(filled >= 0, mid[np.maximum(filled, 0)], np.nan)
    trade = inside & (kind == 11)
    buy, sell = np.zeros(SECONDS), np.zeros(SECONDS)
    if trade.any():
        value = table["current_price"].to_numpy().astype(float) * table["trading_volume"].to_numpy().astype(float)
        side = table["askbid_type"].to_numpy()
        np.add.at(buy, seconds[trade & (side == 2)], value[trade & (side == 2)])
        np.add.at(sell, seconds[trade & (side == 1)], value[trade & (side == 1)])
    return mid, buy, sell


def _chunk(paths: list[str]) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    up = np.zeros(SECONDS); valid = np.zeros(SECONDS); buy = np.zeros(SECONDS); sell = np.zeros(SECONDS)
    grid = np.arange(0, SECONDS, QUANTILE_STEP)
    returns = []
    for path in paths:
        out = _per_second(Path(path))
        if out is None:
            continue
        mid, b, s = out
        before = np.r_[np.full(RETURN_SECONDS, np.nan), mid[:-RETURN_SECONDS]]
        ok = np.isfinite(mid) & np.isfinite(before) & (before > 0)
        up += ok & (mid > before)
        valid += ok
        buy += b
        sell += s
        returns.append(np.where(ok, (mid / np.where(ok, before, 1.0) - 1.0) * 1e4, np.nan)[grid].astype(np.float32))
    return up, valid, buy, sell, (np.vstack(returns) if returns else np.empty((0, len(grid)), np.float32))


def _rolling(values: np.ndarray, window: int) -> np.ndarray:
    total = np.concatenate(([0.0], np.cumsum(values)))
    start = np.maximum(np.arange(SECONDS) + 1 - window, 0)
    return total[np.arange(SECONDS) + 1] - total[start]


def build(date: str, root: Path = TICK_ROOT, *, workers: int = 1) -> dict[str, np.ndarray]:
    from .modules.common_stock_cache import stock_batch_symbols
    folder = Path(root) / str(date)
    common = set(stock_batch_symbols(str(date), Path(root)))
    paths = sorted(str(p) for p in folder.glob("*.parquet") if p.name[:6] in common)
    if not paths:
        raise FileNotFoundError(f"{date} 의 보통주 원본이 없다: {folder}")
    chunks = [paths[i::max(1, workers * 4)] for i in range(max(1, workers * 4))]
    if workers > 1:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            parts = list(pool.map(_chunk, chunks))
    else:
        parts = [_chunk(c) for c in chunks]
    up = sum(p[0] for p in parts); valid = sum(p[1] for p in parts)
    buy = sum(p[2] for p in parts); sell = sum(p[3] for p in parts)
    returns = np.vstack([p[4] for p in parts])
    out = {"schema": np.array(SCHEMA), "symbols": np.array(len(paths)),
           "up_share_300s": np.divide(up, valid, out=np.full(SECONDS, np.nan), where=valid > 0)}
    b, s = _rolling(buy, FLOW_SECONDS), _rolling(sell, FLOW_SECONDS)
    out["signed_flow_60s"] = np.divide(b - s, b + s, out=np.full(SECONDS, np.nan), where=(b + s) > 0)
    with np.errstate(all="ignore"), warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)       # 장 시작 300초 전은 모든 종목이 NaN 이다
        out["return_300s_quantiles"] = np.nanpercentile(returns, np.arange(101), axis=0).T.astype(np.float32)
    for name, code in INDEX_ETFS.items():
        etf = next(folder.glob(f"{code}_*.parquet"), None)
        per = _per_second(etf) if etf is not None else None
        out[f"{name}_mid"] = per[0] if per is not None else np.full(SECONDS, np.nan)
    return out


def _cache_path(date: str, cache_root: Path) -> Path:
    return Path(cache_root) / "market_wide" / f"{date}.npz"


@lru_cache(maxsize=8)
def timeline(date: str, root: str = str(TICK_ROOT), cache_root: str = str(BACKTEST_CACHE_ROOT),
             workers: int = 1) -> dict[str, np.ndarray]:
    """그날 시장 시계열. 캐시에 없으면 만든다 — 여러 프로세스가 같이 부르면 잠금으로 하나만 만든다.

    feature 계산(worker 안)에서는 한 프로세스로 만든다(하루 약 12초). 미리 만들 때는 `workers` 를 준다.
    """
    path = _cache_path(str(date), Path(cache_root))
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path.with_suffix(".lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if path.is_file():
            with np.load(path, allow_pickle=False) as stored:
                if str(stored["schema"]) == SCHEMA:
                    return {k: np.asarray(stored[k]) for k in stored.files}
        out = build(str(date), Path(root), workers=workers)
        temporary = path.with_name(path.name + ".tmp")
        with temporary.open("wb") as stream:
            np.savez(stream, **out)
        temporary.replace(path)
        return out


def second_index(time_s: np.ndarray) -> np.ndarray:
    """틱 시각(그날 0시부터 초) → 격자 초. 장 밖은 끝으로 붙인다."""
    return np.clip(np.floor(np.asarray(time_s, dtype=float)) - OPEN_S, 0, SECONDS - 1).astype(np.int64)
