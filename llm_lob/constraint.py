"""조건 작성자 (발굴 구간). LLM 은 요청이 요구하는 칸·항목만 조건으로 적고, 나머지는 가린 계획 렌더러 (renderer2) 가 실제 분포에서 채운다.

작성자 (writer4) 는 60초 × 6채널을 다 써서, 요청과 상관없는 부분의 이상함까지 렌더러로 옮겨졌다 (1분 전체 판별 0.97).
여기서는 호출 1번: 요청·지금 호가·이 종목 실제 10초 칸 범위를 보고, 조건 목록 [{항목, 시작 초, 끝 초, 값}] 을 낸다.
항목 = 계획 8항목 (renderer.plan) 을 쉬운 단위로: 중간가 변화·출렁임 (틱), 매수·매도 체결량 (이 종목 보통 10초 체결량 배수),
잔량 (보통 잔량 배수), 스프레드 (틱), 불균형 (−1~1), 가격 바뀐 초 비율 (0~1).

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.constraint run --workers 16
"""
from __future__ import annotations

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

import numpy as np

from . import call
from . import config as C
from . import heldout as H
from . import renderer as R
from . import windows as W
from . import writer as X

LOG = C.DATA / "constraint" / "raw.jsonl"
OUT = C.REPORT / "constraint"
FEATURES = ("mid change", "high-low", "buy volume", "sell volume", "depth", "spread", "imbalance", "price change share", "trade share")
VERSION = 2   # 1: 8항목 (첫 실행) / 2: + trade share, 활동·멈춤 요청이면 두 비율도 정하라는 지시
SYSTEM = "You translate market scenario requests into constraints. Respond only with JSON that matches the given schema."

TASK = """A tester asks for this scenario for the next 60 seconds of {symbol}:
"{request}"

Now (t=0): spread {spread:.0f} ticks, depth {depth:.2f} times typical, imbalance {imb:+.2f}.

A model trained on this stock's real market will generate the 60 seconds. You only state constraints on 10-second blocks
(seconds 0-10, 10-20, ..., 50-60). Constrain only what the request requires, so that the request is clearly visible.
Leave everything else unconstrained: the model fills it in the way the real market behaves.

Constraint items, per 10-second block:
- mid change: net change of the mid price over the block, in ticks (negative = down)
- high-low: highest minus lowest mid price within the block, in ticks
- buy volume, sell volume: buyer- and seller-initiated volume in the block, in multiples of this stock's typical total 10-second volume
- depth: total size on the 5 best bid and ask levels, in multiples of this stock's typical depth
- spread: average best ask minus best bid, in ticks
- imbalance: (bid depth - ask depth) / (bid depth + ask depth), from -1 to 1
- price change share: fraction of the block's 10 seconds in which the mid price changes, from 0 to 1
- trade share: fraction of the block's 10 seconds with any trade, from 0 to 1

When the request is about how active or quiet trading is, or about the price moving often or staying frozen, also constrain trade share and price change share.

Real 10-second blocks of {symbol} (1%, 10%, 50%, 90%, 99%):
{ranges}

Return a list of constraints. Each has an item, a start second and an end second (multiples of 10, start < end; the value applies to every block in between) and a value.
Values outside the real range are allowed when the request asks for something unusual."""

SCHEMA = {"type": "object", "properties": {"constraints": {"type": "array", "items": {
    "type": "object", "properties": {"item": {"type": "string", "enum": list(FEATURES)}, "start": {"type": "integer"}, "end": {"type": "integer"},
                                     "value": {"type": "number"}},
    "required": ["item", "start", "end", "value"], "additionalProperties": False}}},
    "required": ["constraints"], "additionalProperties": False}


def to_plan(v, k):
    """쉬운 단위 → renderer.plan 단위."""
    if k in (2, 3):
        return np.log1p(max(v, 0.0))
    if k == 4:
        return np.log(max(v, 1e-3))
    return v


def from_plan(x, k):
    if k in (2, 3):
        return np.expm1(x)
    if k == 4:
        return np.exp(x)
    return x


@lru_cache(maxsize=None)
def ranges(symbol):
    from .renderer2 import build9
    sym, P, _, _, _ = build9()
    x = P[sym == C.SYMBOLS.index(symbol)].reshape(-1, len(FEATURES))
    q = np.quantile(x, (0.01, 0.1, 0.5, 0.9, 0.99), 0)
    return "\n".join(f"- {name}: " + ", ".join(f"{from_plan(q[j, k], k):.2f}" for j in range(5)) for k, name in enumerate(FEATURES))


def prompt(s, request):
    u, a = H.ref(s.symbol), R.arrays(s.symbol, s.date)
    return TASK.format(symbol=s.symbol, request=request, spread=a["spread"][s.t0], depth=a["depth"][s.t0] / u["depth"], imb=a["imb"][s.t0],
                       ranges=ranges(s.symbol))


def parse(text):
    """응답 → (plan (6, 8), mask (6, 8)). 읽을 수 없는 조건은 버린다."""
    pl, mk = np.zeros((6, len(FEATURES)), np.float32), np.zeros((6, len(FEATURES)), bool)
    try:
        cons = json.loads(text)["constraints"]
    except Exception:
        return pl, mk
    for c in cons:
        if c.get("item") not in FEATURES:
            continue
        k = FEATURES.index(c["item"])
        a, b = int(c["start"]) // 10, int(np.ceil(int(c["end"]) / 10))
        for blk in range(max(a, 0), min(b, 6)):
            pl[blk, k], mk[blk, k] = to_plan(float(c["value"]), k), True
    return pl, mk


def raw():
    out = {}
    if LOG.exists():
        for line in LOG.read_text().splitlines():
            r = json.loads(line)
            if r["response"] is not None:
                out[r["key"]] = r
    return out


def run(model, workers, reqs, starts, log=LOG, tag="dev"):
    have = raw() if log == LOG else {}
    log.parent.mkdir(parents=True, exist_ok=True)
    call.SYSTEM = SYSTEM
    for s in {s.symbol: s for s in starts}.values():
        ranges(s.symbol)

    def one(job):
        s, i, (sid, text, _) = job
        key = f"constraint{'' if VERSION == 1 else VERSION}|{model}|{s.symbol}|{s.date}|{s.t0}|{i}"
        r = have.get(key) or call.generate(key, model, prompt(s, text), log, SCHEMA)
        return {"request": sid, "symbol": s.symbol, "date": s.date, "t0": s.t0, "i": i, "response": r["response"]}

    with ThreadPoolExecutor(workers) as pool:
        res = list(pool.map(one, [(s, i, sc) for i, sc in enumerate(reqs) for s in starts]))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"constraints_{tag}_{model}{'' if VERSION == 1 else '_v' + str(VERSION)}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in res))
    return res


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("what", choices=("run",))
    parser.add_argument("--model", choices=("gpt", "claude"), default="gpt")
    parser.add_argument("--workers", type=int, default=16)
    a = parser.parse_args()
    run(a.model, a.workers, X.requests(), [s for sym in X.SYMS for s in X.starts(sym)])
