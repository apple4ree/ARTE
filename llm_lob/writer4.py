"""고르지 않음을 보여 주는 질감 검사 작성자 (발굴 구간 탐색). writer3.py 는 열두 번째 등록 동결 파일이라 고치지 않는다.

LLM 거친 계획은 1분 안 10초 칸끼리 너무 고르다 (칸별 체결량 변동계수 0.18 대 실제 0.67, 가장 바쁜 칸 / 가장 조용한 칸 1.6배 대 9.2배,
가격 활동 변동계수 0.17 대 0.42). 질감은 칸 윤곽을 따르므로 이것을 고칠 수 없다. 여기서는 writer3 처럼 check 가 질감 (texture3.apply8
exact) 을 입힌 결과를 보여 주고, 칸별 체결량·가격 활동이 얼마나 고르지 않은지와 이 종목 실제 1분의 범위를 함께 보여 준다.

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.writer4 run --workers 16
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
from . import texture3 as T3
from . import writer as X
from . import writer3 as W3
from . import writer_eval as E
from .grid import units

LOG = C.DATA / "writer4" / "raw.jsonl"
OUT = C.REPORT / "writer4"

NOTE = W3.NOTE + """
In real markets activity comes in bursts: within a minute, some 10-second blocks are busy and others are quiet, in both volume and price movement.
The check tool shows how uneven your blocks are next to real minutes of this stock. Unless the request asks for steady activity, make your blocks as uneven as real minutes."""


def uneven(p):
    """10초 칸별 체결량 (단위 아님, 원 수량) 과 가격 활동 (1초 |중간가 변화| 합): 칸 값, 가장 바쁜 칸 / 가장 조용한 칸, 변동계수."""
    d, v = np.abs(np.diff(p["mid"])), p["buy"] + p["sell"]
    out = {}
    for name, x in (("volume", v), ("price", d)):
        b = np.array([x[a:a + 10].sum() for a in range(0, 60, 10)])
        out[name] = (b, (b.max() + 1e-9) / (b.min() + 1e-9 if name == "price" else b.min() + 1), b.std() / (b.mean() + 1e-9))
    return out


@lru_cache(maxsize=None)
def real_uneven(symbol):
    rows = [uneven(p) for _, p in E.real_minutes(symbol)]
    return {n: (np.array([r[n][1] for r in rows]), np.array([r[n][2] for r in rows])) for n in ("volume", "price")}


def render(s, i, path):
    rng = np.random.default_rng([C.SEED, 97, i, C.SYMBOLS.index(s.symbol), s.t0])
    p, bad = X.to_frame(s, path)
    return T3.apply8(s, p, rng, exact=True), bad


def check(s, i, path):
    if not path:
        return "No readable path."
    p, bad = render(s, i, path)
    lines = [f"rows that break book rules (ask must exceed bid, sizes and volumes non-negative): {bad} of {X.SECONDS}", "Rendered result:"]
    u, unit = H.ref(s.symbol), units()[s.symbol]
    for a in range(0, X.SECONDS, 10):
        b = a + 10
        m = p["mid"][a:b + 1]
        lines.append(f"seconds {a}-{b}: mid change {m[-1] - m[0]:+.1f} ticks, high-low {m.max() - m.min():.1f}, "
                     f"spread {p['spread'][a:b].mean():.2f}, depth {np.median(p['depth'][a:b]) / unit:.1f} units, "
                     f"volume {(p['buy'][a:b].sum() + p['sell'][a:b].sum()) / unit:.1f} units, sell share {H.stat(p, 'sellshare', a, b, u):.2f}, "
                     f"seconds with trades {int(((p['buy'][a:b] + p['sell'][a:b]) > 0).sum())}/10, seconds with a price change {int((np.diff(m) != 0).sum())}/10")
    m = p["mid"]
    lines.append(f"whole minute: mid change {m[-1] - m[0]:+.1f}, high-low {m.max() - m.min():.1f}, low at t={int(np.argmin(m))}, high at t={int(np.argmax(m))}, "
                 f"largest drop from a high {(np.maximum.accumulate(m) - m).max():.1f}, largest rise from a low {(m - np.minimum.accumulate(m)).max():.1f}")
    un, ru = uneven(p), real_uneven(s.symbol)
    q = lambda x: ", ".join(f"{int(k * 100)}% {v:.1f}" for k, v in zip((0.1, 0.5, 0.9), np.quantile(x, (0.1, 0.5, 0.9))))
    lines.append("Unevenness across your six 10-second blocks:")
    lines.append(f"- volume per block (units): {', '.join(f'{x / unit:.1f}' for x in un['volume'][0])}; busiest/quietest {un['volume'][1]:.1f}, "
                 f"spread of blocks (std/mean) {un['volume'][2]:.2f}. Real minutes: busiest/quietest {q(ru['volume'][0])}; std/mean {q(ru['volume'][1])}")
    lines.append(f"- price activity per block (sum of absolute 1-second mid changes, ticks): {', '.join(f'{x:.1f}' for x in un['price'][0])}; "
                 f"std/mean {un['price'][2]:.2f}. Real minutes: std/mean {q(ru['price'][1])}")
    return "\n".join(lines) + "\n\nReference:\n" + X.reference(s.symbol)


def episode(s, i, request, model, have):
    notes, steps = [], []
    for step in range(1, X.MAX_STEPS + 1):
        last = step == X.MAX_STEPS
        prompt = X.task(s, request) + NOTE + "".join(notes) + \
            ("\n\nThis is the last step. You must submit now." if last else f"\n\nStep {step} of {X.MAX_STEPS}.")
        key = f"writer4|{model}|{s.symbol}|{s.date}|{s.t0}|{i}|{step}"
        r = have.get(key) or call.generate(key, model, prompt, LOG, X.SCHEMA)
        try:
            act = json.loads(r["response"])
        except Exception:
            notes.append(f"\n\nStep {step}: your response could not be read.")
            steps.append("bad")
            continue
        a = act.get("action")
        steps.append(a)
        if a == "submit" or last:
            return act.get("path"), steps
        obs = X.reference(s.symbol) if a == "reference" else check(s, i, act.get("path"))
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
        real_uneven(sym)
    jobs = [(s, i, sc) for i, sc in enumerate(reqs) for sym in X.SYMS for s in X.starts(sym)][:limit]

    def one(job):
        s, i, (sid, text, _) = job
        path, steps = episode(s, i, text, model, have)
        print(model, sid, s.symbol, s.t0, steps, "rows", len(path or []), flush=True)
        return {"model": model, "request": sid, "symbol": s.symbol, "date": s.date, "t0": s.t0, "i": i, "steps": steps, "path": path}

    with ThreadPoolExecutor(workers) as pool:
        res = list(pool.map(one, jobs))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"episodes_{model}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in res))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("what", choices=("run",))
    parser.add_argument("--model", choices=("gpt", "claude"), default="gpt")
    parser.add_argument("--workers", type=int, default=16)
    parser.add_argument("--limit", type=int, default=None)
    a = parser.parse_args()
    run(a.model, a.workers, a.limit)
