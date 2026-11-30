"""기준선. 출력 모양은 API 생성 경로와 같다 (미래 행 × 호가 5단계).

상태 유지: 현재 행을 그대로.
검색: 창고에서 비슷한 구간 5개를 찾아 각 구간의 실제 후속 10초를 가격만 평행 이동해 쓴다.
  A0 = 현재 상태 특징만 / A1 = 현재 + 실제 과거 움직임 / A2 = 현재 + 교체 과거 움직임.
  A1·A2 는 같은 특징 함수, 과거만 다르다. 세 조건 모두 A2 출처 구간과 겹치는 후보는 뺀다.
  창고는 테스트보다 이전 날짜뿐이라 그 후속 10초도 과거다.
검색 이어 쓰기(B): 10초마다 생성된 과거·현재로 다시 검색한다. 실제 미래로 갱신하지 않는다.
후보(candidates): A1 특징으로 가까운 순 K개. 검색 기준선 A1 = 앞 5개, A3 예시 = 앞 3개, 고르기 = 전부.
고르기에서 LLM 에게 보여주는 순서는 시드로 섞는다 (가까운 순을 그대로 보여주면 위치가 답을 흘린다).
결과 고르기는 후보의 미래 10초를, 상황 고르기는 후보의 직전 10초 + 그 순간만 보여준다 (미래는 안 보여줌).
"""
from __future__ import annotations

import numpy as np

from . import config as C
from .grid import load
from .windows import KEYS, current, features, nearest, past, rows, shift, swap_past, window


def persistence(s, n=C.FUTURE_S):
    return [{k: np.repeat(v, n, axis=0) for k, v in current(s).items()}]


def follow(symbol, w, picks):
    """창고 후보들의 후속 10초를 w 의 마지막 매수 1호가에 맞춰 옮긴다."""
    out = []
    for (date, t), _ in picks:
        move = int(w["bid_px"][-1, 0] - load(symbol, date)["bid_px"][t, 0])
        out.append(shift(rows(symbol, date, t + 1, t + 1 + C.FUTURE_S), move))
    return out


def retrieval(s, cond="A1", k=C.SAMPLES_A):
    assert cond in ("A0", "A1", "A2"), cond
    _, source, _ = swap_past(s)
    now = current(s)
    if cond == "A0":
        w, motion = now, False
    else:
        w, motion = window(past(s) if cond == "A1" else swap_past(s)[0], now), True
    picks = nearest(s.symbol, s.slot, features(w, motion), motion, k, C.PAST_S, exclude=source)
    return follow(s.symbol, w, picks)


def retrieval_rollout(s, path):
    """B 의 검색 기준선: path 번째로 가까운 후보를 10초마다 다시 골라 60초를 잇는다."""
    hist, out = window(past(s), current(s)), []
    for _ in range(C.B_ROUNDS):
        picks = nearest(s.symbol, s.slot, features(hist, True), True, path + 1, C.PAST_S)
        new = follow(s.symbol, hist, picks[path:path + 1])[0]
        out.append(new)
        hist = {k: np.concatenate([hist[k], new[k]])[-(C.PAST_S + 1):] for k in KEYS}
    return {k: np.concatenate([o[k] for o in out]) for k in KEYS}


def candidates(s):
    return retrieval(s, "A1", C.K_CANDIDATES)


def candidate_contexts(s, seconds=C.CONTEXT_S):
    """상황 고르기용: 후보마다 그 순간까지의 직전 seconds 초 + 그 순간 행 (후보의 미래는 없음).
    candidates(s) 와 같은 후보, 같은 순서, 같은 평행 이동."""
    _, source, _ = swap_past(s)
    w = window(past(s), current(s))
    picks = nearest(s.symbol, s.slot, features(w, True), True, C.K_CANDIDATES, C.PAST_S, exclude=source)
    out = []
    for (date, t), _ in picks:
        move = int(w["bid_px"][-1, 0] - load(s.symbol, date)["bid_px"][t, 0])
        out.append(shift(rows(s.symbol, date, t - seconds, t + 1), move))
    return out


def shown_order(s):
    """고르기 프롬프트의 후보 순서: shown_order(s)[i] = i 번째로 보여주는 후보의 가까운 순 번호."""
    return np.random.default_rng([C.SEED, 7, C.SYMBOLS.index(s.symbol), int(s.date), s.slot]).permutation(C.K_CANDIDATES)
