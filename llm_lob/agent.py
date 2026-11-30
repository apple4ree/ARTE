"""도구를 쓰는 에이전트 작성자 (발굴 구간 탐색). LLM 이 다음 10초 호가를 직접 쓰되, 한 번에 쓰지 않고 도구로 초안을 고친다.

감사에서 동결 LLM 이 쓴 10초는 실제 움직임의 14~20% 였다 (정지 현상). 조종 방식(control·steer)은 숫자를 실제 창고 조각에서
가져와 이 문제를 피했지만 MarS 와 뼈대가 같다. 여기서는 숫자를 LLM 이 끝까지 쓴다. 도구:
- reference: 이 종목·지금 변동성 구간(창고 과거 30초 변동성 3분위)의 10초 중간가 변화 분위수, 스프레드·잔량 요약 (요약 통계만, 경로 없음)
- simulate: 큐 반응형 시뮬레이터(qr.py)를 매개변수(mo_bid·mo_ask·liquidity·activity)로 10초씩 5번 돌린 호가 경로 (체결량은 기록 안 됨)
- check: 내 초안 5개의 호가 규칙 위반, 10초 움직임, 스프레드를 reference 와 나란히
- submit: 최종 5개 (서로 독립인 표본)
과제·단위·표는 감사 A1 과 같다 (과거 30초 + 현재). 변형: tools (도구 셋 다), nosim (simulate 없음).

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.agent run --variant tools --workers 12
    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.agent score
"""
from __future__ import annotations

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

import numpy as np
import pandas as pd

from . import call
from . import config as C
from . import prompt as P
from . import qr as Q
from . import windows as W
from .grid import load, units
from .repair import repair
from .score import crps

N_PATHS = 5
MAX_STEPS = 5
LOG = C.DATA / "agent" / "raw.jsonl"
OUT = C.REPORT / "agent"
A1_DEV = C.DATA / "runs" / "a_dev_0c061d804279b58d" / "raw.jsonl"
KNOBS = ("mo_bid", "mo_ask", "liquidity", "activity")

SYSTEM = "You are a limit order book simulator agent. You may use tools before you answer. Respond only with JSON that matches the given schema."

TASK = """Below is the limit order book of one stock, sampled once per second.
Each row is the book at the end of that second. t=0 is now.
Prices (p) are integer ticks relative to the best bid at t=0, so bid1_p at t=0 is 0.
Quantities (q) and traded volumes are in units of this stock's typical best-level size.
buy = buyer-initiated volume during that second, sell = seller-initiated volume.

{table}

Your job: produce {k} independent random samples of the next {n} seconds, t=1 to t={n}. Together they should look like draws from what this market would actually produce, as varied in price movement, spread and depth as the real market is. Do not output averages or most-likely paths. Each path has exactly {n} rows, each with {levels} bid levels (best first), {levels} ask levels (best first), and buy and sell volume.

You can use tools first. You have at most {steps} steps, and the last step must be submit. Tools:
{tools}
Each step, return one action: "action" plus its arguments (set unused arguments to null)."""

TOOLS = {
    "reference": '- reference: summary statistics from this stock\'s history at a similar recent volatility: quantiles of the 10-second mid-price change, spread and depth. No paths.',
    "simulate": '- simulate: runs a queue-reactive order book simulator from the current book for 10 seconds, 5 times, and shows the book paths (it does not record traded volume). Arguments mo_bid, mo_ask (market order rates hitting the bid / lifting the ask), liquidity (limit order supply) and activity (overall event rate), each a multiplier where 1 = typical, between 0.2 and 5.',
    "check": '- check: give your draft paths; returns book-rule problems and each path\'s 10-second mid-price change and spread next to the reference.',
    "submit": '- submit: give your final paths.',
}
VARIANTS = {"tools": ("reference", "simulate", "check", "submit"), "nosim": ("reference", "check", "submit"),
            "plain5": ("submit",), "ref5": ("submit",), "knn": ("reference", "check", "submit"), "knnq": ("reference", "check", "submit")}
K_REF = 50                                    # knn·knnq: reference 를 지금 상태와 가장 비슷한 창고 순간 50개의 다음 10초 요약으로
QUANT = ("Spread your {k} paths so that their 10-second mid-price changes sit near the 10th, 30th, 50th, 70th and 90th percentiles "
         "of the distribution you expect, in random order. ")
ONE_SHOT = {"plain5": "", "ref5": "reference"}       # 반복 없이 한 번에 5개 (ref5 는 reference 결과를 처음부터 보여줌)

ROWS = P.SCHEMA["properties"]["seconds"]
PATH = {"type": "object", "properties": {"seconds": ROWS}, "required": ["seconds"], "additionalProperties": False}


def schema(variant):
    props = {"action": {"type": "string", "enum": list(VARIANTS[variant])},
             "paths": {"type": ["array", "null"], "items": PATH}}
    if "simulate" in VARIANTS[variant]:
        props.update({k: {"type": ["number", "null"]} for k in KNOBS})
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


@lru_cache(maxsize=None)
def library_moves(symbol):
    """창고 칸 안 5초 간격: 과거 30초 변동성(1초 |중간가 변화| 합), 다음 10초 중간가 변화, 평균 스프레드, 잔량 중앙값."""
    out = []
    for date in C.LIBRARY:
        g = load(symbol, date)
        mid = (g["bid_px"][:, 0] + g["ask_px"][:, 0]) / 2
        absd = np.concatenate([[0], np.abs(np.diff(mid))])
        cum = np.cumsum(absd)
        sp = g["ask_px"][:, 0] - g["bid_px"][:, 0]
        dep = g["bid_q"].sum(1) + g["ask_q"].sum(1)
        for lo, hi in C.SLOTS:
            t = np.arange(W.second(lo) + C.PAST_S, W.second(hi) - C.FUTURE_S, 5)
            out.append(np.stack([cum[t] - cum[t - C.PAST_S], mid[t + 10] - mid[t],
                                 np.array([sp[x + 1:x + 11].mean() for x in t]), np.array([np.median(dep[x + 1:x + 11]) for x in t])], 1))
    return np.concatenate(out)


def reference(s):
    lib, unit = library_moves(s.symbol), units()[s.symbol]
    hist = W.window(W.past(s), W.current(s))
    mid = (hist["bid_px"][:, 0] + hist["ask_px"][:, 0]) / 2
    pv = np.abs(np.diff(mid)).sum()
    edges = np.quantile(lib[:, 0], [1 / 3, 2 / 3])
    b = int(np.searchsorted(edges, pv, side="right"))
    sel = lib[np.searchsorted(edges, lib[:, 0], side="right") == b]
    q = np.quantile(sel[:, 1], [0.05, 0.25, 0.5, 0.75, 0.95])
    name = ("calm", "middle", "volatile")[b]
    return (f"Recent 30-second volatility is in the {name} third of this stock's history ({len(sel)} past moments).\n"
            f"10-second mid-price change in ticks: 5% {q[0]:+.1f}, 25% {q[1]:+.1f}, median {q[2]:+.1f}, 75% {q[3]:+.1f}, 95% {q[4]:+.1f}; "
            f"mean absolute change {np.abs(sel[:, 1]).mean():.2f}; unchanged in {np.mean(sel[:, 1] == 0):.0%} of cases.\n"
            f"Average spread over the next 10 seconds: median {np.median(sel[:, 2]):.2f} ticks, 90% {np.quantile(sel[:, 2], 0.9):.2f}.\n"
            f"Total size in the top 5 levels: median {np.median(sel[:, 3]) / unit:.1f} units.")


def knn_futures(s):
    """kNN 기준선과 같은 특징·같은 창고에서 가장 가까운 K_REF 개 순간의 다음 10초 (지금 매수 1호가에 맞춰 옮김)."""
    from .baselines import follow
    hist = W.window(W.past(s), W.current(s))
    picks = W.nearest(s.symbol, s.slot, W.features(hist, True), True, K_REF, C.PAST_S)
    return follow(s.symbol, hist, picks)


def reference_knn(s):
    """가까운 K_REF 개 순간의 다음 10초 요약 통계 (경로는 주지 않는다)."""
    unit = units()[s.symbol]
    g = W.current(s)
    m0 = (g["bid_px"][0, 0] + g["ask_px"][0, 0]) / 2
    fut = knn_futures(s)
    mv = np.array([(f["bid_px"][9, 0] + f["ask_px"][9, 0]) / 2 for f in fut]) - m0
    q = np.quantile(mv, [0.05, 0.1, 0.25, 0.5, 0.75, 0.9, 0.95])
    sp = np.array([(f["ask_px"][:, 0] - f["bid_px"][:, 0]).mean() for f in fut])
    dep = np.array([np.median(f["bid_q"].sum(1) + f["ask_q"].sum(1)) for f in fut])
    flow = np.array([f["buy"].sum() - f["sell"].sum() for f in fut]) / unit
    return (f"The {len(fut)} past moments of this stock most similar to now (current book and the last 30 seconds) were followed by:\n"
            f"10-second mid-price change in ticks: 5% {q[0]:+.1f}, 10% {q[1]:+.1f}, 25% {q[2]:+.1f}, median {q[3]:+.1f}, 75% {q[4]:+.1f}, "
            f"90% {q[5]:+.1f}, 95% {q[6]:+.1f}; mean {mv.mean():+.2f}, mean absolute {np.abs(mv).mean():.2f}; up {np.mean(mv > 0):.0%}, "
            f"down {np.mean(mv < 0):.0%}, unchanged {np.mean(mv == 0):.0%}.\n"
            f"Average spread over the 10 seconds: median {np.median(sp):.2f} ticks, 90% {np.quantile(sp, 0.9):.2f}.\n"
            f"Total size in the top 5 levels: median {np.median(dep) / unit:.1f} units. Net buy minus sell volume over 10 seconds: "
            f"median {np.median(flow):+.2f} units.")


def ref_for(s, variant):
    return reference_knn(s) if variant in ("knn", "knnq") else reference(s)


def simulate(s, knobs, seed):
    unit, m = units()[s.symbol], Q.model(s.symbol)
    ref = int(W.current(s)["bid_px"][0, 0])
    k = {name: float(np.clip(v if v is not None else 1.0, 0.2, 5)) for name, v in knobs.items()}
    rng = np.random.default_rng(seed)
    blocks = []
    for i in range(N_PATHS):
        states, _ = Q.simulate(m, Q.start_book(s.symbol, s.date, s.t0), C.FUTURE_S, k, rng)
        rows = {"bid_px": np.array([[p - ref for p in st["bid"][0]] for st in states]),
                "bid_q": np.round(np.array([st["bid"][1] for st in states]) / unit, 2),
                "ask_px": np.array([[p - ref for p in st["ask"][0]] for st in states]),
                "ask_q": np.round(np.array([st["ask"][1] for st in states]) / unit, 2),
                "buy": np.zeros(len(states)), "sell": np.zeros(len(states))}
        blocks.append(f"Simulated path {i + 1} (buy and sell not recorded, shown as 0)\n{P.table(rows, 1)}")
    return f"Multipliers used: {k}\n\n" + "\n\n".join(blocks)


def now_model(s):
    unit = units()[s.symbol]
    return P.encode(W.current(s), int(W.current(s)["bid_px"][0, 0]), unit)


def read_paths(paths, s):
    """paths → [(10행 모델 단위, 상태 목록)]."""
    out = []
    for p in (paths or [])[:N_PATHS]:
        seconds, _ = P.parse(json.dumps(p))
        out.append(repair(seconds, now_model(s)))
    return out


def mid_moves(rows_list):
    return [float((r["bid_px"][-1, 0] + r["ask_px"][-1, 0]) / 2) for r, _ in rows_list]


def check(s, paths, variant="tools"):
    got = read_paths(paths, s)
    if not got:
        return "No readable paths."
    now = now_model(s)
    m0 = float((now["bid_px"][0, 0] + now["ask_px"][0, 0]) / 2)
    lines = []
    for i, (r, st) in enumerate(got):
        bad = sum(x != "ok" for x in st)
        lines.append(f"path {i + 1}: 10-second mid change {((r['bid_px'][-1, 0] + r['ask_px'][-1, 0]) / 2 - m0):+.1f} ticks, "
                     f"mean spread {(r['ask_px'][:, 0] - r['bid_px'][:, 0]).mean():.2f}, rows breaking book rules {bad}")
    mv = np.array(mid_moves(got)) - m0
    lines.append(f"Your paths: mean absolute 10-second change {np.abs(mv).mean():.2f} ticks, range {mv.min():+.1f} to {mv.max():+.1f}.")
    return "\n".join(lines) + "\n\nReference:\n" + ref_for(s, variant)


def task(s, variant):
    unit, ref = units()[s.symbol], int(W.current(s)["bid_px"][0, 0])
    table = P.history(P.encode(W.past(s), ref, unit), now_model(s))
    if variant in ONE_SHOT:
        text = TASK.split("You can use tools first.")[0].format(table=table, k=N_PATHS, n=C.FUTURE_S, levels=C.LEVELS)
        if ONE_SHOT[variant]:
            text += "\nSummary statistics from this stock's history at a similar recent volatility:\n" + reference(s) + "\n"
        return text + '\nReturn action "submit" with your paths.'
    text = TASK.format(table=table, k=N_PATHS, n=C.FUTURE_S, levels=C.LEVELS, steps=MAX_STEPS,
                       tools="\n".join(TOOLS[t] for t in VARIANTS[variant]))
    if variant in ("knn", "knnq"):
        text = text.replace(TOOLS["reference"], '- reference: summary statistics of what followed the past moments of this stock most similar to now: quantiles of the 10-second mid-price change, spread, depth and net volume. No paths.')
    if variant == "knnq":
        text = text.replace("Do not output averages or most-likely paths.", "Do not output averages or most-likely paths. " + QUANT.format(k=N_PATHS))
    return text


def big_starts():
    """개발 구간 시작점 198개 (qr.dev_starts 종목마다 100개 중 교체 과거가 너무 먼 2개 제외). 키는 id_t0."""
    out = []
    for sym in ("NVDA", "MSFT"):
        for s in Q.dev_starts(sym, 100):
            try:
                W.swap_past(s)
            except ValueError:
                continue
            out.append(s)
    return out


def sid_of(s, big):
    return f"{s.id}_{s.t0}" if big else s.id


def episode(s, model, variant, have, big=False):
    """한 시작점·모델의 에이전트 실행. 돌려주는 값: 최종 paths (없으면 None) 와 단계 기록."""
    notes, steps = [], []
    n_steps = 1 if variant in ONE_SHOT else MAX_STEPS
    for step in range(1, n_steps + 1):
        last = step == n_steps
        prompt = task(s, variant) if variant in ONE_SHOT else \
            task(s, variant) + "".join(notes) + ("\n\nThis is the last step. You must submit now." if last else f"\n\nStep {step} of {MAX_STEPS}.")
        key = f"{variant}|{model}|{sid_of(s, big)}|{step}"
        r = have.get(key) or call.generate(key, model, prompt, LOG, schema(variant))
        try:
            act = json.loads(r["response"])
        except Exception:
            notes.append(f"\n\nStep {step}: your response could not be read.")
            steps.append("bad")
            continue
        a = act.get("action")
        steps.append(a)
        if a == "submit" or last:
            return act.get("paths"), steps
        if a == "reference":
            obs = ref_for(s, variant)
        elif a == "simulate":
            obs = simulate(s, {k: act.get(k) for k in KNOBS}, [C.SEED, 61, int(s.date), s.t0, step])
        else:
            obs = check(s, act.get("paths"), variant)
        shown = "" if a != "check" else "\n(you passed " + str(len(act.get("paths") or [])) + " draft paths)"
        notes.append(f"\n\nStep {step}: you called {a}{shown}.\nResult:\n{obs}")
    return None, steps


def raw():
    out = {}
    if LOG.exists():
        for line in LOG.read_text().splitlines():
            r = json.loads(line)
            if r["response"] is not None:
                out[r["key"]] = r
    return out


def run(variant, workers, limit, big=False):
    call.SYSTEM = SYSTEM
    LOG.parent.mkdir(parents=True, exist_ok=True)
    have = raw()
    jobs = [(s, m) for s in (big_starts() if big else W.starts("dev")) for m in C.MODELS][:limit]

    def one(job):
        s, m = job
        paths, steps = episode(s, m, variant, have, big)
        print(variant, m, sid_of(s, big), steps, "paths", len(paths or []), flush=True)
        return {"variant": variant, "model": m, "sid": sid_of(s, big), "steps": steps, "paths": paths}

    with ThreadPoolExecutor(workers) as pool:
        res = list(pool.map(one, jobs))
    name = OUT / (f"big/episodes_{variant}.jsonl" if big else f"episodes_{variant}.jsonl")
    name.parent.mkdir(parents=True, exist_ok=True)
    name.write_text("".join(json.dumps(r) + "\n" for r in res))


def score(big=False):
    """에이전트 변형과 감사 A1 (개발 구간, 같은 시작점, 독립 호출 5번) 을 같은 잣대로. big 이면 198개 (A1 없음)."""
    starts = {sid_of(s, big): s for s in (big_starts() if big else W.starts("dev"))}
    out_dir = OUT / "big" if big else OUT
    a1 = {}
    for line in ([] if big else A1_DEV.read_text().splitlines()):
        r = json.loads(line)
        k = r["key"]
        if k[3] == "A1" and r["response"]:
            a1.setdefault((k[2], k[4]), []).append(json.loads(r["response"]))
    rows = []
    sets = [("A1", m, sid, v) for (m, sid), v in a1.items()]
    for f in sorted(out_dir.glob("episodes_*.jsonl")):
        for line in f.read_text().splitlines():
            e = json.loads(line)
            sets.append((e["variant"], e["model"], e["sid"], e["paths"] or []))
    for method, m, sid, paths in sets:
        s = starts[sid]
        g = load(s.symbol, s.date)
        ref = int(g["bid_px"][s.t0, 0])
        m0 = (g["bid_px"][s.t0, 0] + g["ask_px"][s.t0, 0]) / 2 - ref
        y = (g["bid_px"][s.t0 + 10, 0] + g["ask_px"][s.t0 + 10, 0]) / 2 - ref - m0
        got = read_paths(paths, s)
        if not got:
            rows.append({"method": method, "model": m, "sid": sid, "symbol": s.symbol, "n": 0, "real": y})
            continue
        mv = np.array(mid_moves(got)) - m0
        st = [x for _, sts in got for x in sts]
        rows.append({"method": method, "model": m, "sid": sid, "symbol": s.symbol, "n": len(got), "real": y,
                     "gen_abs": np.abs(mv).mean(), "crps": crps(mv, y) if len(mv) > 1 else abs(mv[0] - y), "exact": crps(mv, y, False),
                     "ok": np.mean([x == "ok" for x in st]), "fallback": np.mean([x == "fallback" for x in st]),
                     "spread": np.mean([(r["ask_px"][:, 0] - r["bid_px"][:, 0]).mean() for r, _ in got])})
    from .baselines import retrieval
    for sid, s in starts.items():
        g = load(s.symbol, s.date)
        m0 = (g["bid_px"][s.t0, 0] + g["ask_px"][s.t0, 0]) / 2
        y = (g["bid_px"][s.t0 + 10, 0] + g["ask_px"][s.t0 + 10, 0]) / 2 - m0
        k5 = np.array([(f["bid_px"][9, 0] + f["ask_px"][9, 0]) / 2 for f in retrieval(s)]) - m0
        rows.append({"method": "kNN-5", "model": "-", "sid": sid, "symbol": s.symbol, "n": 5, "real": y, "gen_abs": np.abs(k5).mean(),
                     "crps": crps(k5, y, True), "exact": crps(k5, y, False), "ok": 1.0, "fallback": 0.0, "spread": np.nan})
        fut = knn_futures(s)
        mv50 = np.array([(f["bid_px"][9, 0] + f["ask_px"][9, 0]) / 2 for f in fut]) - m0
        order = np.argsort(mv50, kind="stable")
        q5 = mv50[order[[int(round(p * (len(fut) - 1))) for p in (0.1, 0.3, 0.5, 0.7, 0.9)]]]
        rows.append({"method": "kNN-50q", "model": "-", "sid": sid, "symbol": s.symbol, "n": 5, "real": y, "gen_abs": np.abs(q5).mean(),
                     "crps": crps(q5, y, True), "exact": crps(q5, y, False), "ok": 1.0, "fallback": 0.0, "spread": np.nan})
        rows.append({"method": "persistence", "model": "-", "sid": sid, "symbol": s.symbol, "n": 1, "real": y, "gen_abs": 0.0,
                     "crps": abs(y), "exact": abs(y), "ok": 1.0, "fallback": 0.0, "spread": np.nan})
    d = pd.DataFrame(rows)
    out_dir.mkdir(parents=True, exist_ok=True)
    d.to_csv(out_dir / "agent_runs.csv", index=False)
    common = set.intersection(*[set(g.sid) for _, g in d.dropna(subset=["crps"]).groupby(["method", "model"])])
    c = d[d.sid.isin(common)]
    summ = c.groupby(["method", "model"])[["gen_abs", "real", "crps", "exact", "ok", "fallback", "spread"]].apply(lambda g: pd.Series({
        "starts": len(g), "move_ratio": g.gen_abs.sum() / g.real.abs().sum(), "fair": g.crps.mean(), "exact": g.exact.mean(), "ok": g.ok.mean(),
        "fallback": g.fallback.mean(), "spread": g.spread.mean()}))
    summ.to_csv(out_dir / "agent_summary.csv")
    print(f"common starts {len(common)}")
    print(summ.round(3).to_string())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("what", choices=("run", "score"))
    parser.add_argument("--variant", choices=tuple(VARIANTS), default="tools")
    parser.add_argument("--workers", type=int, default=12)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--big", action="store_true", help="개발 구간 시작점 198개")
    a = parser.parse_args()
    run(a.variant, a.workers, a.limit, a.big) if a.what == "run" else score(a.big)


if __name__ == "__main__":
    main()
