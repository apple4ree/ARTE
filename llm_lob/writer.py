"""에이전트 시나리오 작성자 (발굴 구간 탐색). 요청을 받은 LLM 이 60초 경로를 직접 쓰고, 도구로 검사하며 고친다.

검색·이어붙이기 조종(steer, MarS 계열)은 지금 상태 근처의 과거에 없는 시나리오(조용한 1분, 얇은 호가 + 넓은 스프레드)를
만들지 못했다. 여기서는 숫자를 LLM 이 쓰되, 시장다움은 도구로 맞춘다. 경로 형식은 초마다
bid (매수 1호가, 지금 매수 1호가 기준 틱) · ask · bd · ad (매수·매도 5단계 잔량 합, 종목 수량 단위) · buy · sell (체결량, 단위).
도구:
- reference: 이 종목 창고의 분포 요약 (10초 움직임, 스프레드, 잔량, 1초 움직임, 가격 바뀐 초 비율, 10초 체결량) 보통·극단
- check: 초안을 10초 칸별 요약 (움직임·출렁임·스프레드·잔량·체결량·매도 비율·불균형) + 시장다움 점검
- submit
채점: 여섯 번째 등록 Gemma 요청 24개에 Gemma·GPT·Claude 기준표 (checks.agreement_checklists), 패널 = 평균.
비교: 같은 시작점의 이어붙이기 목표값 조종 (heldout 의 steer 응답, 종목별 일정).

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.writer run --model gpt --workers 12
    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.writer score
"""
from __future__ import annotations

import argparse
import json
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from functools import lru_cache

import numpy as np
import pandas as pd

from . import call
from . import config as C
from . import control as K
from . import heldout as H
from . import prompt as P
from . import steer as S
from . import windows as W
from .grid import load, units

LOG = C.DATA / "writer" / "raw.jsonl"
OUT = C.REPORT / "writer"
MAX_STEPS = 5
SECONDS = 60
N_STARTS = 5
SYMS = ("NVDA", "MSFT")

SYSTEM = "You are a market scenario writer agent. You may use tools before you answer. Respond only with JSON that matches the given schema."

TASK = """Below is the limit order book of one stock, sampled once per second. t=0 is now.
Prices (p) are integer ticks relative to the best bid at t=0. Quantities and volumes are in units of this stock's typical best-level size.

{table}

A tester asks for this scenario for the next {n} seconds:
"{request}"

Write one path for t=1 to t={n} that realizes the request and still looks like this stock's real market second by second.
Each row: bid = best bid price, ask = best ask price (ticks, ask > bid), bd = total size on the 5 best bid levels, ad = total size on the 5 best ask levels (units), buy = buyer-initiated volume and sell = seller-initiated volume during that second (units).

You can use tools first. You have at most {steps} steps, and the last step must be submit. Tools:
- reference: summary statistics of this stock's real market (typical and extreme values of moves, spread, depth, volume, and how prices change second by second).
- check: give your draft path; returns a 10-second summary of what it does and realism checks against the reference.
- submit: give your final path.
Each step, return one action: "action" plus "path" (set path to null for reference)."""

ROW = {"type": "object", "properties": {k: {"type": "number"} for k in ("t", "bid", "ask", "bd", "ad", "buy", "sell")},
       "required": ["t", "bid", "ask", "bd", "ad", "buy", "sell"], "additionalProperties": False}
SCHEMA = {"type": "object", "properties": {"action": {"type": "string", "enum": ["reference", "check", "submit"]},
                                           "path": {"type": ["array", "null"], "items": ROW}},
          "required": ["action", "path"], "additionalProperties": False}


@lru_cache(maxsize=None)
def library(symbol):
    """창고 칸 안 10초 간격: 10초 움직임, 평균 스프레드, 잔량 합 중앙값 (단위), 10초 체결량 (단위). 1초 |움직임|, 가격 바뀐 초."""
    unit, rows, d1, ch = units()[symbol], [], [], []
    for date in C.LIBRARY:
        g = load(symbol, date)
        mid = (g["bid_px"][:, 0] + g["ask_px"][:, 0]) / 2
        sp = g["ask_px"][:, 0] - g["bid_px"][:, 0]
        dep = (g["bid_q"].sum(1) + g["ask_q"].sum(1)) / unit
        vol = np.cumsum(g["buy"] + g["sell"]) / unit
        for lo, hi in C.SLOTS:
            t = np.arange(W.second(lo), W.second(hi) - 10, 10)
            rows.append(np.stack([mid[t + 10] - mid[t], [sp[x + 1:x + 11].mean() for x in t],
                                  [np.median(dep[x + 1:x + 11]) for x in t], vol[t + 10] - vol[t]], 1))
            dd = np.diff(mid[W.second(lo):W.second(hi)])
            d1.append(np.abs(dd))
            ch.append(dd != 0)
    return np.concatenate(rows), np.concatenate(d1), np.concatenate(ch)


def q(x, ps=(0.01, 0.1, 0.5, 0.9, 0.99)):
    return ", ".join(f"{int(p * 100)}% {v:.2f}" for p, v in zip(ps, np.quantile(x, ps)))


def reference(symbol):
    r, d1, ch = library(symbol)
    return (f"Real market of this stock (10-second windows):\n"
            f"- 10-second mid-price change (ticks): {q(r[:, 0])}\n"
            f"- average spread (ticks): {q(r[:, 1])}\n"
            f"- total size on 5 bid + 5 ask levels (units): {q(r[:, 2])}\n"
            f"- traded volume in 10 seconds (units): {q(r[:, 3])}\n"
            f"Second by second: the mid price changes in {ch.mean():.0%} of seconds; absolute 1-second mid change (ticks): {q(d1, (0.5, 0.9, 0.99))}.")


def now_rows(s):
    unit, ref = units()[s.symbol], int(W.current(s)["bid_px"][0, 0])
    return P.encode(W.current(s), ref, unit), P.encode(W.past(s), ref, unit)


def to_frame(s, path):
    """작성자 경로 → 채점용 경로 (heldout.frame 과 같은 키). 고칠 수 없는 행(ask ≤ bid, 음수)은 직전 행으로, 수를 센다."""
    unit, ref = units()[s.symbol], int(W.current(s)["bid_px"][0, 0])
    now, _ = now_rows(s)
    last = {"bid": float(now["bid_px"][0, 0]), "ask": float(now["ask_px"][0, 0]), "bd": float(now["bid_q"][0].sum()),
            "ad": float(now["ask_q"][0].sum()), "buy": 0.0, "sell": 0.0}
    rows, bad = [], 0
    for i in range(SECONDS):
        r = path[i] if path and i < len(path) else None
        ok = r is not None and r["ask"] > r["bid"] and min(r["bd"], r["ad"], r["buy"], r["sell"]) >= 0 and r["bd"] + r["ad"] > 0
        if ok:
            last = r
        else:
            bad += 1
        rows.append(last)
    bid = np.array([x["bid"] for x in rows]) + ref
    ask = np.array([x["ask"] for x in rows]) + ref
    bd, ad = np.array([x["bd"] for x in rows]) * unit, np.array([x["ad"] for x in rows]) * unit
    m0 = (W.current(s)["bid_px"][0, 0] + W.current(s)["ask_px"][0, 0]) / 2
    return {"mid": np.concatenate([[m0], (bid + ask) / 2]), "spread": ask - bid, "depth": bd + ad, "imb": (bd - ad) / (bd + ad),
            "buy": np.array([x["buy"] for x in rows]) * unit, "sell": np.array([x["sell"] for x in rows]) * unit}, bad


def check(s, path):
    if not path:
        return "No readable path."
    p, bad = to_frame(s, path)
    u = H.ref(s.symbol)
    lines = [f"rows that break book rules (ask must exceed bid, sizes and volumes non-negative): {bad} of {SECONDS}"]
    for a in range(0, SECONDS, 10):
        b = a + 10
        lines.append(f"seconds {a}-{b}: mid change {p['mid'][b] - p['mid'][a]:+.1f} ticks, high-low {p['mid'][a:b + 1].max() - p['mid'][a:b + 1].min():.1f}, "
                     f"spread {p['spread'][a:b].mean():.2f}, depth {np.median(p['depth'][a:b]) / units()[s.symbol]:.1f} units, "
                     f"volume {(p['buy'][a:b].sum() + p['sell'][a:b].sum()) / units()[s.symbol]:.1f} units, "
                     f"sell share {H.stat(p, 'sellshare', a, b, u):.2f}, imbalance {p['imb'][a:b].mean():+.2f}")
    d = np.diff(p["mid"])
    lines.append(f"second by second: mid changes in {np.mean(d != 0):.0%} of seconds, absolute 1-second change median {np.median(np.abs(d)):.2f}, "
                 f"90% {np.quantile(np.abs(d), 0.9):.2f}, max {np.abs(d).max():.2f} ticks.")
    return "\n".join(lines) + "\n\nReference:\n" + reference(s.symbol)


def task(s, request, once=False):
    now, past = now_rows(s)
    text = TASK.format(table=P.history(past, now), n=SECONDS, request=request, steps=MAX_STEPS)
    if once:                                      # 도구 없이 한 번에: 도구 설명을 빼고 reference 도 주지 않는다
        text = text.split("You can use tools first.")[0] + 'Return action "submit" with your path.'
    return text


def episode(s, i, request, model, have, once=False):
    notes, steps = [], []
    n_steps = 1 if once else MAX_STEPS
    for step in range(1, n_steps + 1):
        last = step == n_steps
        prompt = task(s, request, True) if once else \
            task(s, request) + "".join(notes) + ("\n\nThis is the last step. You must submit now." if last else f"\n\nStep {step} of {MAX_STEPS}.")
        key = f"{'writeronce' if once else 'writer'}|{model}|{s.symbol}|{s.date}|{s.t0}|{i}|{step}"
        r = have.get(key) or call.generate(key, model, prompt, LOG, SCHEMA)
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
        obs = reference(s.symbol) if a == "reference" else check(s, act.get("path"))
        notes.append(f"\n\nStep {step}: you called {a}.\nResult:\n{obs}")
    return None, steps


def starts(symbol):
    return K.starts(symbol, "dev")["eval"][:N_STARTS]


def requests():
    """여섯 번째 등록 Gemma 요청 + 세 작성자 기준표."""
    from .checks import agreement_checklists
    checks = agreement_checklists()
    return [(sid, text, {w: checks[w][sid] for w in ("gemma", "gpt", "claude")}) for sid, text, _ in H.requests()]


def raw():
    out = {}
    if LOG.exists():
        for line in LOG.read_text().splitlines():
            r = json.loads(line)
            if r["response"] is not None:
                out[r["key"]] = r
    return out


def run(model, workers, limit, once=False):
    reqs = requests()                             # agreement_checklists 가 call.SYSTEM 을 바꾸므로 먼저 부른다
    call.SYSTEM = SYSTEM
    LOG.parent.mkdir(parents=True, exist_ok=True)
    have = raw()
    jobs = [(s, i, sc) for i, sc in enumerate(reqs) for sym in SYMS for s in starts(sym)][:limit]

    def one(job):
        s, i, (sid, text, _) = job
        path, steps = episode(s, i, text, model, have, once)
        print(model, sid, s.symbol, s.t0, steps, "rows", len(path or []), flush=True)
        return {"model": model, "request": sid, "symbol": s.symbol, "date": s.date, "t0": s.t0, "steps": steps, "path": path}

    with ThreadPoolExecutor(workers) as pool:
        res = list(pool.map(one, jobs))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"episodes_{'once_' if once else ''}{model}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in res))


def realism(p, unit):
    d = np.diff(p["mid"])
    return {"changes": np.mean(d != 0), "d1_med": np.median(np.abs(d)), "d1_max": np.abs(d).max()}


def score_job(a):
    kind, s, i, (sid, text, checks), plan = a
    u = H.ref(s.symbol)
    if kind == "writer":
        p, bad = to_frame(s, plan)
        ps = [p]
    else:                                         # 이어붙이기 목표값 조종, 시작점마다 경로 4개
        ps, bad = [], 0
        for j in range(4):
            rng = np.random.default_rng([C.SEED, 41, i, C.SYMBOLS.index(s.symbol), 41, s.t0, j])
            ps.append(H.frame(s, S.generate(s, plan, rng)))
    row = {"kind": kind, "request": sid, "symbol": s.symbol, "t0": s.t0, "bad_rows": bad}
    for w in ("gemma", "gpt", "claude"):
        row[w] = np.mean([H.satisfied(p, checks[w], u, False) for p in ps])
    row["panel"] = np.mean([row[w] for w in ("gemma", "gpt", "claude")])
    row.update({k: np.mean([realism(p, units()[s.symbol])[k] for p in ps]) for k in ("changes", "d1_med", "d1_max")})
    return row


def score():
    reqs = requests()
    old = H.raw()
    jobs = []
    eps = {}
    for f in OUT.glob("episodes_*.jsonl"):
        if f.name.startswith("episodes_once"):     # 한 번에 쓰기는 writer_eval 에서 따로 채점
            continue
        for line in f.read_text().splitlines():
            e = json.loads(line)
            eps[(e["model"], e["request"], e["symbol"], e["t0"])] = e["path"]
    for i, sc in enumerate(reqs):
        for sym in SYMS:
            r = old.get(f"gpt|{sym}|{sc[0]}|steer")
            for s in starts(sym):
                if r is not None:
                    jobs.append(("steer_gpt", s, i, sc, S.parse(r["response"])[0]))
                for m in ("gpt", "claude"):
                    if (m, sc[0], sym, s.t0) in eps:
                        jobs.append(("writer", s, i, sc, eps[(m, sc[0], sym, s.t0)]))
    with ProcessPoolExecutor(48) as pool:
        d = pd.DataFrame(list(pool.map(score_job, jobs, chunksize=2)))
    OUT.mkdir(parents=True, exist_ok=True)
    d.to_csv(OUT / "writer_runs.csv", index=False)
    real = []
    for sym in SYMS:
        for s in starts(sym):
            g = load(s.symbol, s.date)
            x = {k: g[k][s.t0 + 1:s.t0 + 61] for k in W.KEYS}
            p = H.frame(s, x)
            real.append({"kind": "real", "symbol": sym, **realism(p, units()[sym])})
    summ = pd.concat([d, pd.DataFrame(real)]).groupby("kind")[["panel", "gemma", "gpt", "claude", "bad_rows", "changes", "d1_med", "d1_max"]].mean()
    summ.to_csv(OUT / "writer_summary.csv")
    print(summ.round(3).to_string())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("what", choices=("run", "score"))
    parser.add_argument("--model", choices=("gpt", "claude"), default="gpt")
    parser.add_argument("--workers", type=int, default=12)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--once", action="store_true", help="도구 없이 한 번에 쓰기")
    a = parser.parse_args()
    run(a.model, a.workers, a.limit, a.once) if a.what == "run" else score()


if __name__ == "__main__":
    main()
