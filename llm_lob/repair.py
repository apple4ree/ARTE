"""검사 → 고정 보정 → 실패 시 대체. 초마다 상태를 ok / fixed / fallback 으로 남긴다.

ok       원본이 시장 규칙을 다 지킴 (단계 5개씩, 가격 순서, 같은 가격 없음, 수량 양수, 안 겹침, 체결량 ≥ 0)
fixed    아래 보정으로 고쳐짐
fallback 고쳐도 5단계가 안 남거나 그 초가 없음 → 직전 상태(첫 초는 현재 행)를 그대로

보정 순서 (결정적): 같은 가격 수량 합치기 → 수량 ≤ 0 단계 빼기 → 매수 내림차순·매도 오름차순 정렬
→ 매수 1호가 ≥ 매도 1호가인 동안 양쪽 1호가를 함께 빼기 → 각 6단계 이상이면 위 5단계만
→ 음수 체결량은 0. 응답 10초보다 길면 뒤를 버린다. 부족한 단계를 지어내거나 실제 미래로 채우지 않는다.
모두 모델 단위(상대 틱, 단위 배수)에서 한다.
"""
from __future__ import annotations

import numpy as np

from . import config as C

L = C.LEVELS


def is_ok(s):
    bid, ask = s["bid"], s["ask"]
    if len(bid) != L or len(ask) != L or s["buy"] < 0 or s["sell"] < 0:
        return False
    bp, ap = [p for p, _ in bid], [p for p, _ in ask]
    return (all(q > 0 for _, q in bid + ask) and all(a > b for a, b in zip(bp, bp[1:]))
            and all(b > a for a, b in zip(ap, ap[1:])) and bp[0] < ap[0])


def fix(s):
    def side(levels, reverse):
        merged = {}
        for p, q in levels:
            merged[p] = merged.get(p, 0.0) + q
        return sorted(((p, q) for p, q in merged.items() if q > 0), reverse=reverse)
    bid, ask = side(s["bid"], True), side(s["ask"], False)
    while bid and ask and bid[0][0] >= ask[0][0]:
        bid, ask = bid[1:], ask[1:]
    if len(bid) < L or len(ask) < L:
        return None
    return {"bid": bid[:L], "ask": ask[:L], "buy": max(s["buy"], 0.0), "sell": max(s["sell"], 0.0)}


def to_row(s):
    return {"bid_px": np.array([[p for p, _ in s["bid"]]]), "bid_q": np.array([[q for _, q in s["bid"]]]),
            "ask_px": np.array([[p for p, _ in s["ask"]]]), "ask_q": np.array([[q for _, q in s["ask"]]]),
            "buy": np.array([s["buy"]]), "sell": np.array([s["sell"]])}


def repair(seconds, now_model):
    """seconds: parse 결과(None 가능). now_model: 현재 1행(모델 단위). → (10행, 상태 목록)."""
    last, out, status = now_model, [], []
    for i in range(C.FUTURE_S):
        s = seconds[i] if seconds is not None and i < len(seconds) else None
        if s is not None and is_ok(s):
            last, tag = to_row(s), "ok"
        elif s is not None and (f := fix(s)) is not None:
            last, tag = to_row(f), "fixed"
        else:
            tag = "fallback"
        out.append(last)
        status.append(tag)
    return {k: np.concatenate([r[k] for r in out]) for k in now_model}, status
