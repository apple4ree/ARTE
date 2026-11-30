"""시작점 뽑기, 과거·현재·미래 자르기, 교체 과거 찾기.

시각 t0 는 개장 후 초. 현재 = 격자의 t0 행, 과거 = t0-30 ~ t0-1, 미래 = t0+1 ~ t0+10.
미래는 `future()` 로만 꺼내며, 이것을 부르는 곳은 채점과 검색 기준선의 창고뿐이다.

교체 과거(A2): 창고 날짜·같은 종목·같은 칸에서, **후보의 현재 행**이 목표의 현재 행과 가장 비슷한
구간을 고른다 (스프레드, 5단계 불균형, 5단계 총수량의 로그). 후보의 미래는 보지 않는다.
고른 후보의 과거 30초를 가격만 평행 이동해 붙이고, 현재 행은 목표의 실제 행을 그대로 쓴다.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import numpy as np
import pandas as pd

from . import config as C
from .grid import load

KEYS = ("bid_px", "bid_q", "ask_px", "ask_q", "buy", "sell")


@dataclass(frozen=True)
class Start:
    symbol: str
    date: str
    slot: int
    t0: int

    @property
    def id(self):
        return f"{self.symbol}_{self.date}_{self.slot}"


def second(hms):
    return int((pd.Timedelta(hms) - pd.Timedelta(C.SESSION[0])).total_seconds())


def starts(split):
    out = []
    for i, symbol in enumerate(C.SYMBOLS):
        for date in C.SPLITS[split]:
            for slot, (lo, hi) in enumerate(C.SLOTS):
                rng = np.random.default_rng([C.SEED, i, int(date), slot])
                out.append(Start(symbol, date, slot, int(rng.integers(second(lo), second(hi) - C.FUTURE_S))))
    return out


def b_starts():
    """실험 B: 테스트의 종목×날짜마다 하나 (칸은 시드로). 20개."""
    rng = np.random.default_rng([C.SEED, 99])
    by_day = {}
    for s in starts("test"):
        by_day.setdefault((s.symbol, s.date), []).append(s)
    out = [days[int(rng.integers(len(days)))] for _, days in sorted(by_day.items())]
    assert len(out) == C.B_STARTS
    return out


def rows(symbol, date, lo, hi):
    g = load(symbol, date)
    return {k: g[k][lo:hi] for k in KEYS}


def current(s):
    return rows(s.symbol, s.date, s.t0, s.t0 + 1)


def past(s):
    return rows(s.symbol, s.date, s.t0 - C.PAST_S, s.t0)


def future(s):
    return rows(s.symbol, s.date, s.t0 + 1, s.t0 + 1 + C.FUTURE_S)


def shift(w, ticks):
    return {**w, "bid_px": w["bid_px"] + ticks, "ask_px": w["ask_px"] + ticks}


def window(past_rows, now_rows):
    return {k: np.concatenate([past_rows[k], now_rows[k]]) for k in KEYS}


def state_features(g, t):
    """행 t(배열 가능)의 스프레드(틱), 5단계 불균형, 5단계 총수량 로그."""
    bid, ask = g["bid_q"][t].sum(-1), g["ask_q"][t].sum(-1)
    return np.stack([g["ask_px"][t, 0] - g["bid_px"][t, 0], (bid - ask) / (bid + ask), np.log(bid + ask)], -1)


def motion_features(g, t):
    """과거 30초 움직임: 중간가 변화(틱), 1초 변화 절댓값 합, 체결량 로그."""
    mid = (g["bid_px"][:, 0] + g["ask_px"][:, 0]) / 2
    idx = t[..., None] + np.arange(-C.PAST_S, 1)
    m = mid[idx]
    vol = g["buy"][idx[..., :-1]].sum(-1) + g["sell"][idx[..., :-1]].sum(-1)
    return np.stack([m[..., -1] - m[..., 0], np.abs(np.diff(m, axis=-1)).sum(-1), np.log1p(vol)], -1)


@lru_cache(maxsize=None)
def library(symbol, slot, motion):
    """창고 후보: (날짜, 초) 와 표준화한 특징. 후보의 미래 10초가 칸 안에 들도록 자른다."""
    lo, hi = second(C.SLOTS[slot][0]), second(C.SLOTS[slot][1]) - C.FUTURE_S
    t = np.arange(lo, hi)
    keys, feats = [], []
    for date in C.LIBRARY:
        g = load(symbol, date)
        f = state_features(g, t)
        if motion:
            f = np.concatenate([f, motion_features(g, t)], -1)
        keys += [(date, int(x)) for x in t]
        feats.append(f)
    feats = np.concatenate(feats)
    mu, sd = feats.mean(0), feats.std(0) + 1e-9
    return keys, (feats - mu) / sd, mu, sd


def features(w, motion):
    """과거 30행 + 현재 1행(w) 의 특징. 창고 특징과 정의가 같다."""
    end = np.array([len(w["buy"]) - 1])
    f = state_features(w, end)
    return np.concatenate([f, motion_features(w, end)], -1) if motion else f


def nearest(symbol, slot, f, motion, k, gap, exclude=None):
    """특징 f 와 가까운 창고 후보 k 개. 같은 날 후보끼리는 gap 초 이상 떨어뜨린다.
    exclude=(날짜, 초) 이면 그 구간과 과거·미래가 겹치는 후보를 뺀다 (A2 출처를 검색이 다시 가져오지 않게)."""
    keys, feats, mu, sd = library(symbol, slot, motion)
    dist = np.sqrt((((f - mu) / sd - feats) ** 2).sum(-1))
    picked = []
    for i in np.argsort(dist, kind="stable"):
        date, t = keys[i]
        if exclude and date == exclude[0] and abs(t - exclude[1]) <= C.PAST_S + C.FUTURE_S:
            continue
        if all(d != date or abs(t - u) >= gap for (d, u), _ in picked):
            picked.append(((date, t), float(dist[i])))
            if len(picked) == k:
                break
    return picked


@lru_cache(maxsize=None)
def swap_past(s):
    """A2 의 과거 30초. 현재 행의 상태 특징만으로 고른다. 돌려주는 값: (과거, 출처 (날짜, 초), 거리)."""
    ((date, t), dist), = nearest(s.symbol, s.slot, features(current(s), False), False, 1, 0)
    if dist > C.SWAP_MAX_DIST:
        raise ValueError(f"{s.id}: 교체 과거 거리 {dist:.3f} > {C.SWAP_MAX_DIST}")
    w = rows(s.symbol, date, t - C.PAST_S, t)
    move = int(current(s)["bid_px"][0, 0] - load(s.symbol, date)["bid_px"][t, 0])
    return shift(w, move), (date, t), dist
