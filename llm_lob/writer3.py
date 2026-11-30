"""질감을 검사 안에 넣은 작성자 (발굴 구간 탐색).

질감을 나중에 입히면 (texture.py) 작성자가 맞춘 거래 초 비율·가격 바뀐 초 비율·출렁임이 깨져 과거 부재 칸 완전 만족이 20% → 3% 로 떨어졌다.
여기서는 작성자가 거친 경로를 쓰면 check 가 질감을 입힌 결과를 요약해 보여 주고, 제출물도 같은 난수로 질감을 입힌 그 결과다.
작성자는 질감이 들어간 뒤에도 요청이 분명히 보이도록 거친 경로를 고친다. 질감 = texture.apply (열 번째 등록 규칙, 그대로).

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.writer3 run --workers 12
"""
from __future__ import annotations

import argparse
import json
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from . import call
from . import config as C
from . import heldout as H
from . import texture as T
from . import writer as X
from .grid import units

LOG = C.DATA / "writer3" / "raw.jsonl"
OUT = C.REPORT / "writer3"

NOTE = """

Your path is rendered before it is used: the seconds inside each 10-second block get real texture borrowed from this stock's history
(volume arrives in bursts with quiet seconds between, depth and spread wiggle, price moves in real steps), keeping your block totals and block start and end prices.
The check tool shows the rendered result, and the rendered result is exactly what you submit. Make the request clearly visible in the rendered result, not borderline."""


TEX = "v3"   # v3: texture.apply / v10: texture2.apply7 (채널별 질감, 체결 구간은 총량으로만 고르고 자기 가격 변화 순위로 짝)


def render(s, i, path):
    rng = np.random.default_rng([C.SEED, 97, i, C.SYMBOLS.index(s.symbol), s.t0])
    p, bad = X.to_frame(s, path)
    if TEX == "v10":
        from . import texture2 as T2
        return T2.apply7(s, p, rng, vol_key=(0,), couple=True), bad
    return T.apply(s, p, rng), bad


def check(s, i, path):
    if not path:
        return "No readable path."
    p, bad = render(s, i, path)
    u, unit = H.ref(s.symbol), units()[s.symbol]
    lines = [f"rows that break book rules (ask must exceed bid, sizes and volumes non-negative): {bad} of {X.SECONDS}", "Rendered result:"]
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
    return "\n".join(lines) + "\n\nReference:\n" + X.reference(s.symbol)


def episode(s, i, request, model, have):
    notes, steps = [], []
    for step in range(1, X.MAX_STEPS + 1):
        last = step == X.MAX_STEPS
        prompt = X.task(s, request) + NOTE + "".join(notes) + \
            ("\n\nThis is the last step. You must submit now." if last else f"\n\nStep {step} of {X.MAX_STEPS}.")
        key = f"writer3{'' if TEX == 'v3' else TEX}|{model}|{s.symbol}|{s.date}|{s.t0}|{i}|{step}"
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
    jobs = [(s, i, sc) for i, sc in enumerate(reqs) for sym in X.SYMS for s in X.starts(sym)][:limit]

    def one(job):
        s, i, (sid, text, _) = job
        path, steps = episode(s, i, text, model, have)
        print(model, sid, s.symbol, s.t0, steps, "rows", len(path or []), flush=True)
        return {"model": model, "request": sid, "symbol": s.symbol, "date": s.date, "t0": s.t0, "i": i, "steps": steps, "path": path}

    with ThreadPoolExecutor(workers) as pool:
        res = list(pool.map(one, jobs))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"episodes_{model}{'' if TEX == 'v3' else '_' + TEX}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in res))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("what", choices=("run",))
    parser.add_argument("--model", choices=("gpt", "claude"), default="gpt")
    parser.add_argument("--workers", type=int, default=12)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--tex", choices=("v3", "v10"), default="v3")
    a = parser.parse_args()
    TEX = a.tex
    run(a.model, a.workers, a.limit)
