"""렌더러를 검사 안에 넣은 작성자 (발굴 구간 탐색). writer4 는 열세 번째 등록 동결 파일이라 고치지 않는다.

writer4 는 check 에서 빌린 질감 (apply8) 결과를 보고, 제출 뒤 렌더러가 다시 그렸다. 렌더러가 드문 계획을 평범한 쪽으로 끌어
새로움이 조금 줄었다 (22.3% → 20.6%). LLM 계획은 요청과 상관없는 부분까지 실제 계획답지 않았다 (실제 계획 렌더 국소 0.74 대 LLM 계획 0.91).
여기서는
- check 가 렌더러 (critic.render_many, 고정 시드) 가 그린 결과를 보여 주고, 제출물도 같은 시드로 그린 그 결과다.
- check 가 계획의 칸·항목 중 이 종목 실제 10초 칸의 1%~99% 밖에 있는 것을 알려 주고, 요청이 요구하지 않는 곳은 보통 범위에 두라고 한다.
- 칸별 고르지 않음 피드백은 writer4 와 같다.

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.writer5 run --workers 16
"""
from __future__ import annotations

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

import numpy as np

from . import call
from . import config as C
from . import critic as CR
from . import heldout as H
from . import renderer as R
from . import writer as X
from . import writer4 as W4
from .grid import units

VERSION = "b"   # a: 심판 고르기 렌더, accept 없음 (첫 실행) / b: 계획에 가장 가까운 렌더 + accept (마지막으로 검사한 경로를 그대로 제출)
LOG = C.DATA / "writer5" / "raw.jsonl"
OUT = C.REPORT / "writer5"
NAMES = ("mid change (ticks)", "high-low (ticks)", "buy volume", "sell volume", "depth level", "spread (ticks)", "imbalance",
         "share of seconds with a price change")

NOTE = """

Your path is used as a plan. A model trained on this stock's real market redraws every second of it, following your 10-second blocks
(price change, high-low, buy and sell volume, depth level, spread, imbalance, how often the price changes). The check tool shows the redrawn result,
and the redrawn result is exactly what you submit. If the redrawn result misses the request, push your plan further in that direction.
The check tool also lists parts of your plan that are outside the range of real 10-second blocks of this stock.
Make unusual only what the request asks for; keep everything else within the real range.
In real markets activity comes in bursts: within a minute, some 10-second blocks are busy and others are quiet. Unless the request asks for steady activity,
make your blocks as uneven as real minutes."""


def seed(s, i):
    return (i * 1_000_003 + C.SYMBOLS.index(s.symbol) * 7_919 + s.t0) % 2 ** 31


def render(s, i, path):
    p, bad = X.to_frame(s, path)
    return (CR.render_many if VERSION == "a" else R.render_many)([(s, p)], seed(s, i))[0], bad


SCHEMA = {"type": "object", "properties": {"action": {"type": "string", "enum": ["reference", "check", "accept", "submit"]},
                                           "path": {"type": ["array", "null"], "items": X.ROW}},
          "required": ["action", "path"], "additionalProperties": False}
ACCEPT = """
Actions: reference, check (give a path), accept (path null: submit the path you last checked, exactly as redrawn), submit (give a new path, used without checking).
If a redrawn result shows the request clearly, accept it. A new path given with submit is redrawn without you seeing the result."""


@lru_cache(maxsize=None)
def plan_range(symbol):
    """이 종목 창고 실제 10초 칸 계획 항목별 1%·99%."""
    sym, P, _, _, _ = R.build()
    x = P[sym == C.SYMBOLS.index(symbol)].reshape(-1, R.N_PLAN)
    return np.quantile(x, 0.01, 0), np.quantile(x, 0.99, 0)


def unusual(s, p):
    lo, hi = plan_range(s.symbol)
    pl = R.plan(p, H.ref(s.symbol))
    out = []
    for b in range(6):
        for f in range(R.N_PLAN):
            if pl[b, f] < lo[f] or pl[b, f] > hi[f]:
                out.append(f"- seconds {b * 10}-{b * 10 + 10}: {NAMES[f]} is {'below' if pl[b, f] < lo[f] else 'above'} the real range "
                           f"({pl[b, f]:.2f}; real 1%-99%: {lo[f]:.2f} to {hi[f]:.2f})")
    return out


def check(s, i, path):
    if not path:
        return "No readable path."
    plan_frame, _ = X.to_frame(s, path)
    p, bad = render(s, i, path)
    u, unit = H.ref(s.symbol), units()[s.symbol]
    lines = [f"rows that break book rules (ask must exceed bid, sizes and volumes non-negative): {bad} of {X.SECONDS}", "Redrawn result:"]
    for a in range(0, X.SECONDS, 10):
        b = a + 10
        m = p["mid"][a:b + 1]
        lines.append(f"seconds {a}-{b}: mid change {m[-1] - m[0]:+.1f} ticks, high-low {m.max() - m.min():.1f}, "
                     f"spread {p['spread'][a:b].mean():.2f}, depth {np.median(p['depth'][a:b]) / unit:.1f} units, "
                     f"volume {(p['buy'][a:b].sum() + p['sell'][a:b].sum()) / unit:.1f} units, sell share {H.stat(p, 'sellshare', a, b, u):.2f}, "
                     f"imbalance {p['imb'][a:b].mean():+.2f}, seconds with trades {int(((p['buy'][a:b] + p['sell'][a:b]) > 0).sum())}/10, "
                     f"seconds with a price change {int((np.diff(m) != 0).sum())}/10")
    m = p["mid"]
    lines.append(f"whole minute: mid change {m[-1] - m[0]:+.1f}, high-low {m.max() - m.min():.1f}, low at t={int(np.argmin(m))}, high at t={int(np.argmax(m))}, "
                 f"largest drop from a high {(np.maximum.accumulate(m) - m).max():.1f}, largest rise from a low {(m - np.minimum.accumulate(m)).max():.1f}")
    un, ru = W4.uneven(p), W4.real_uneven(s.symbol)
    q = lambda x: ", ".join(f"{int(k * 100)}% {v:.1f}" for k, v in zip((0.1, 0.5, 0.9), np.quantile(x, (0.1, 0.5, 0.9))))
    lines.append(f"Unevenness of the redrawn blocks: volume std/mean {un['volume'][2]:.2f} (real {q(ru['volume'][1])}); "
                 f"price activity std/mean {un['price'][2]:.2f} (real {q(ru['price'][1])})")
    flags = unusual(s, plan_frame)
    lines.append("Parts of your plan outside the real range of 10-second blocks:" if flags else "Every part of your plan is within the real range of 10-second blocks.")
    lines += flags
    return "\n".join(lines) + "\n\nReference:\n" + X.reference(s.symbol)


def episode(s, i, request, model, have):
    notes, steps, checked = [], [], None
    for step in range(1, X.MAX_STEPS + 1):
        last = step == X.MAX_STEPS
        prompt = X.task(s, request) + NOTE + (ACCEPT if VERSION == "b" else "") + "".join(notes) + \
            ("\n\nThis is the last step. You must submit now." if last else f"\n\nStep {step} of {X.MAX_STEPS}.")
        key = f"writer5{'' if VERSION == 'a' else VERSION}|{model}|{s.symbol}|{s.date}|{s.t0}|{i}|{step}"
        r = have.get(key) or call.generate(key, model, prompt, LOG, X.SCHEMA if VERSION == "a" else SCHEMA)
        try:
            act = json.loads(r["response"])
        except Exception:
            notes.append(f"\n\nStep {step}: your response could not be read.")
            steps.append("bad")
            continue
        a = act.get("action")
        steps.append(a)
        if a == "accept" and checked is not None:
            return checked, steps
        if a == "submit" or last:
            return act.get("path") or checked, steps
        if a == "check":
            checked = act.get("path")
        obs = X.reference(s.symbol) if a == "reference" else check(s, i, act.get("path")) if a == "check" else "Nothing was checked yet."
        notes.append(f"\n\nStep {step}: you called {a}.\nResult:\n{obs}")
    return None, steps


def run(model, workers, limit):
    reqs = X.requests()
    call.SYSTEM = X.SYSTEM
    LOG.parent.mkdir(parents=True, exist_ok=True)
    have = {}
    if LOG.exists():
        for line in LOG.read_text().splitlines():
            r = json.loads(line)
            if r["response"] is not None:
                have[r["key"]] = r
    for sym in X.SYMS:
        W4.real_uneven(sym)
        plan_range(sym)
    jobs = [(s, i, sc) for i, sc in enumerate(reqs) for sym in X.SYMS for s in X.starts(sym)][:limit]

    def one(job):
        s, i, (sid, text, _) = job
        path, steps = episode(s, i, text, model, have)
        print(model, sid, s.symbol, s.t0, steps, "rows", len(path or []), flush=True)
        return {"model": model, "request": sid, "symbol": s.symbol, "date": s.date, "t0": s.t0, "i": i, "steps": steps, "path": path}

    with ThreadPoolExecutor(workers) as pool:
        res = list(pool.map(one, jobs))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"episodes_{model}{'' if VERSION == 'a' else '_' + VERSION}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in res))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("what", choices=("run",))
    parser.add_argument("--model", choices=("gpt", "claude"), default="gpt")
    parser.add_argument("--workers", type=int, default=16)
    parser.add_argument("--limit", type=int, default=None)
    a = parser.parse_args()
    run(a.model, a.workers, a.limit)
