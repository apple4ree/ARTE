"""범위 목표 생성기와 제어기 (steer.py 의 개선판). dev = 발굴 구간, test4 = 일곱 번째 사전등록.

여섯 번째 등록의 조사: 기준표는 한쪽 부등식("잔량 1.5배 이상")인데 점 목표를 기준 근처에 두면 절반 넘게 못 넘는다
(기준 20% 안쪽 0.10, 너머 0.56). 여기서는 제어기가 칸마다 통계별 최소·최대(없으면 null)를 정하고, 생성기는 범위 밖으로
벗어난 만큼만 벌점(범위 안은 0)을 주어 상태가 가까운 창고 조각을 고른다. 통계·단위·눈금·후보 수는 steer 와 같다.
규칙도 범위판으로 만들고, 시간 규칙은 "twenty" 같은 글자 숫자와 early·middle·end 같은 말을 더 읽는다.

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.bounds llm --split dev --workers 12
    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.bounds score --split dev
"""
from __future__ import annotations

import argparse
import json
import re
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor

import numpy as np
import pandas as pd

from . import call
from . import config as C
from . import control as K
from . import heldout as H
from . import steer as S
from . import windows as W
from .baselines import follow

STATS = S.TARGETS                              # level, range, spread, depth, vol, sellshare
KEYS = tuple(f"{n}_{e}" for n in STATS for e in ("min", "max"))
EMPTY = {k: None for k in KEYS}
LOG = {"dev": C.DATA / "control" / "bounds_raw.jsonl", "test4": C.DATA / "control" / "bounds_raw_test4.jsonl"}
OUT = {"dev": C.REPORT / "bounds", "test4": C.REPORT / "bounds_test4"}
REQUESTS = C.HERE / "requests_test4.json"
SYMS = {"dev": K.SYMS["dev"], "test4": C.SYMBOLS}


def gap(v, lo, hi, name):
    """범위 밖으로 벗어난 양 (눈금 단위). 안이면 0."""
    if name in S.LOG_STATS:
        v = np.log(np.maximum(v, 1e-3))
        lo = None if lo is None else np.log(max(lo, 1e-3))
        hi = None if hi is None else np.log(max(hi, 1e-3))
    d = np.zeros_like(v)
    if lo is not None:
        d = np.maximum(d, lo - v)
    if hi is not None:
        d = np.maximum(d, v - hi)
    return d / S.SCALE[name]


def cost(stats, seg, level):
    c = np.zeros(len(stats))
    for j, name in enumerate(STATS):
        lo, hi = seg.get(f"{name}_min"), seg.get(f"{name}_max")
        if lo is None and hi is None:
            continue
        v = stats[:, j] + level if name == "level" else stats[:, j]     # level 은 조각의 움직임 + 지금 위치
        c += gap(v, lo, hi, name) ** 2
    return c


def generate(s, plan, rng):
    hist = W.window(W.past(s), W.current(s))
    u, m0 = K.ref(s.symbol)["move"], (hist["bid_px"][-1, 0] + hist["ask_px"][-1, 0]) / 2
    out = []
    for seg in plan:
        level = ((hist["bid_px"][-1, 0] + hist["ask_px"][-1, 0]) / 2 - m0) / u
        picks = W.nearest(s.symbol, s.slot, W.features(hist, True), True, S.POOL, C.PAST_S)
        dist = np.array([d for _, d in picks])
        st = np.array([S.pieces(s.symbol, date)[t] for (date, t), _ in picks])
        c = cost(st, seg, level) + S.ALPHA * (dist / np.median(dist)) ** 2
        p = np.exp(-(c - c.min()) / 2)
        new = follow(s.symbol, hist, [picks[rng.choice(len(picks), p=p / p.sum())]])[0]
        out.append(new)
        hist = {k: np.concatenate([hist[k], new[k]])[-(C.PAST_S + 1):] for k in W.KEYS}
    return {k: np.concatenate([o[k] for o in out]) for k in W.KEYS}


# 범위 규칙. 낱말마다 범위를 정한다. 방향은 칸마다 1 씩 쌓는 level 범위.
WORDS = [(r"sell|fall|drop|lower|decline|plunge|slide|slump|tumble|crash|dump|weak|dive|sag|bleed|slip", {"step": -1.0, "sellshare_min": 0.55}),
         (r"buy|rally|rise|rising|recover|higher|climb|surge|jump|gain|bid up|bounce|spike|rip|lift|breaks? out higher|edge higher", {"step": 1.0, "sellshare_max": 0.45}),
         (r"calm|quiet|flat|stable|steady|pinned|stall|barely|uneventful|settle|directionless|pause|frozen|dead", {"step": 0.0, "range_max": 0.8}),
         (r"chop|volatile|swing|whipsaw|wild|restless|chaotic|fluctuat", {"range_min": 2.0}),
         (r"thin|dries|dry|sparse|shallow|illiquid|vanish|withdraw|pull", {"depth_max": 0.7}),
         (r"deep|thick|liquid\b|ample|absorb", {"depth_min": 1.3}),
         (r"wide|blow out|widen", {"spread_min": 1.3}),
         (r"tight|narrow", {"spread_max": 0.9}),
         (r"heavy|busy|lots of trading|picks up|active|frantic|high volume|burst|explode|massive|aggressive", {"vol_min": 1.5}),
         (r"light|little trading|low volume|inactive|lull|quiet|few trades|dead", {"vol_max": 0.6})]
NUM = {"ten": 10, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50}
SPANS = [(r"(?:first|opening|initial) (\d+) seconds", lambda m: (0, int(m[1]))),
         (r"(?:last|final|closing) (\d+) seconds", lambda m: (60 - int(m[1]), 60)),
         (r"(?:between|from) (\d+) (?:and|to) (\d+) seconds", lambda m: (int(m[1]), int(m[2]))),
         (r"first half", lambda m: (0, 30)), (r"second half", lambda m: (30, 60)),
         (r"\b(?:early|at first|initially|to start|starts?|begin\w*|open\w*)\b", lambda m: (0, 20)),
         (r"\b(?:middle|mid-minute|midway)\b", lambda m: (20, 40)),
         (r"\b(?:end|late|later|final\w*|finish\w*|close|closing|by the end)\b", lambda m: (40, 60))]


def keywords(text):
    """낱말 범위를 모은다. 같은 통계에 최소 > 최대로 모순이면 둘 다 버린다."""
    t, out = text.lower(), {}
    for pat, set_ in WORDS:
        if re.search(rf"\b(?:{pat})", t):
            out.update(set_)
    for n in STATS:
        lo, hi = out.get(f"{n}_min"), out.get(f"{n}_max")
        if lo is not None and hi is not None and lo > hi:
            out.pop(f"{n}_min"), out.pop(f"{n}_max")
    return out


def levels(segs):
    """칸마다 step 을 쌓아 level 범위로: 움직이면 그 방향으로 최소 1 (내려가면 최대), 멈추면 지금 위치 ±0.5."""
    out, at = [], 0.0
    for k in segs:
        k = dict(k)
        step = k.pop("step", None)
        b = dict(EMPTY)
        b.update(k)
        if step is not None:
            at += step
            if step > 0:
                b["level_min"] = at
            elif step < 0:
                b["level_max"] = at
            else:
                b["level_min"], b["level_max"] = at - 0.5, at + 0.5
        out.append(b)
    return out


def rule(text):
    return levels([keywords(text)] * K.ROUNDS)


def rule_time(text):
    """절 (, ; : . then and while before after but) 마다 시간 표현을 찾아 그 칸에 그 절의 키워드. 시간 없는 절은 남은 칸에 합쳐서."""
    t = text.lower()
    for w, n in NUM.items():
        t = t.replace(w, str(n))
    parts = [x for x in re.split(r"[,;:.]| then | and | while | before | after | but ", t) if x.strip()]
    seg, loose = [None] * K.ROUNDS, []
    for x in parts:
        span = next((f(m) for pat, f in SPANS for m in [re.search(pat, x)] if m), None)
        if span is None:
            loose.append(x)
            continue
        for i in range(span[0] // 10, min(K.ROUNDS, -(-span[1] // 10))):
            seg[i] = {**(seg[i] or {}), **keywords(x)}
    if all(k is None for k in seg):
        return rule(text)
    rest = keywords(" ".join(loose))
    return levels([k if k is not None else rest for k in seg])


TEXT = """The simulator writes one minute of {symbol}'s limit order book as six 10-second segments.
Each segment is a real 10-second piece of {symbol}'s own history: the simulator takes the 200 past moments most similar to the current state and picks one whose next 10 seconds stay inside your bounds for that segment (pieces far from the current state are penalized, so bounds that real pieces rarely meet are met only approximately).

For each segment you may set a minimum and a maximum for each quantity below, or null if you do not care. Use only the bounds the request implies, and set them so that they express the request clearly (a bound is met or not, so put it where the request is clearly satisfied, not at a borderline value).
- level: where the price should be at the end of the segment, relative to the start of the minute, in units of {symbol}'s typical absolute 10-second move ({move:.2f} ticks). Signed.
- range: high minus low of the price within the 10 seconds, in the same units. Typical about 1.3.
- spread: average bid-ask spread as a ratio to the typical spread ({spread:.2f} ticks). 1 = typical.
- depth: median total size in the top 5 book levels as a ratio to the typical value ({depth:.0f} shares). 1 = typical.
- vol: traded volume in the 10 seconds as a ratio to the typical value ({vol:.0f} shares). 1 = typical.
- sellshare: seller-initiated share of traded volume. 0.5 = balanced.

Scenario request: "{text}"

Return "segments": six objects, one per 10-second segment in order, each with level_min, level_max, range_min, range_max, spread_min, spread_max, depth_min, depth_max, vol_min, vol_max, sellshare_min and sellshare_max (a number or null)."""

SEG = {"type": "object", "properties": {k: {"type": ["number", "null"]} for k in KEYS}, "required": list(KEYS),
       "additionalProperties": False}
SCHEMA = {"type": "object", "properties": {"segments": {"type": "array", "items": SEG}}, "required": ["segments"],
          "additionalProperties": False}


def parse(response):
    """응답 → 6칸 범위. 모자라면 마지막 칸 되풀이, steer.LIMIT 로 자른다. 응답이 없으면 전부 null."""
    try:
        seg = json.loads(response)["segments"][:K.ROUNDS]
        seg = seg + [seg[-1]] * (K.ROUNDS - len(seg))
        return [{k: None if x.get(k) is None else float(np.clip(x[k], *S.LIMIT[k.rsplit("_", 1)[0]])) for k in KEYS}
                for x in seg], True
    except Exception:
        return [dict(EMPTY)] * K.ROUNDS, False


def requests(split):
    """dev = 연구자 개발 요청 24개 + 여섯 번째 등록 Gemma 요청 24개 (개발 날짜에서). test4 = 새 Gemma 요청."""
    if split == "dev":
        return K.requests("dev") + H.requests()
    return [(r["id"], r["text"], [tuple(c) for c in r["check"]]) for r in json.loads(REQUESTS.read_text())]


def starts(symbol, split):
    if split == "dev":
        return K.starts(symbol, "dev")["eval"]
    rng = np.random.default_rng([C.SEED, 2032, C.SYMBOLS.index(symbol)])
    out = []
    for _ in range(20):
        date, slot = C.TEST[rng.integers(len(C.TEST))], int(rng.integers(len(C.SLOTS)))
        lo, hi = W.second(C.SLOTS[slot][0]), W.second(C.SLOTS[slot][1]) - C.FUTURE_S
        out.append(W.Start(symbol, date, slot, int(rng.integers(lo + C.PAST_S, hi))))
    return out


def raw(split):
    out = {}
    for log in (LOG[split],):
        if log.exists():
            for line in log.read_text().splitlines():
                r = json.loads(line)
                if r["response"] is not None:
                    out[r["key"]] = r
    return out


def old_raw(split):
    """점 목표·손잡이 응답. dev 는 이미 받은 것 (개발 요청 = steer dev, control dev / Gemma 요청 = heldout, 종목별 일정이라 그대로)."""
    if split != "dev":
        return raw(split)
    out = {**K.raw("dev"), **S.raw("dev"), **H.raw()}
    return out


def llm(split, workers):
    call.SYSTEM = K.SYSTEM
    LOG[split].parent.mkdir(parents=True, exist_ok=True)
    have = raw(split)
    kinds = ("bounds",) if split == "dev" else ("bounds", "steer")

    def one(job):
        m, sym, (sid, text, _), kind = job
        key = f"{m}|{sym}|{sid}|{kind}"
        if kind == "bounds":
            prompt, schema, ok = TEXT.format(symbol=sym, text=text, **K.ref(sym)), SCHEMA, parse
        else:
            prompt, schema, ok = S.TEXT.format(symbol=sym, text=text, **K.ref(sym)), S.SCHEMA, S.parse
        r = have.get(key) or call.generate(key, m, prompt, LOG[split], schema)
        print(key, round(r["seconds"], 1), "" if ok(r["response"])[1] else "ERR", flush=True)

    jobs = [(m, sym, sc, k) for sc in requests(split) for sym in SYMS[split] for m in ("gpt", "claude") for k in kinds]
    with ThreadPoolExecutor(workers) as pool:
        list(pool.map(one, jobs))


def runs(symbol, split, kind, plan, tag):
    out = []
    for i, s in enumerate(starts(symbol, split)):
        for j in range(5):
            rng = np.random.default_rng([C.SEED, 41, *tag, i, j])
            r = generate(s, plan, rng) if kind == "bounds" else S.generate(s, plan, rng)
            out.append(H.frame(s, r))
    return out


def evaluate(job):
    symbol, split, i, (sid, _, check), cond, kind, plan = job
    u = H.ref(symbol)
    ps = runs(symbol, split, kind, plan, (i, C.SYMBOLS.index(symbol), 41))
    held = [H.satisfied(p, check, u, True) for p in ps]
    every = [H.satisfied(p, check, u, False) for p in ps]
    return {"symbol": symbol, "request": sid, "gemma": sid.startswith("gemma"), "cond": cond,
            "held": np.nanmean(held) if not np.all(np.isnan(held)) else np.nan, "sat": np.mean(every),
            "all": np.mean(np.array(every) == 1), "seam": S.seam(ps)}


def score(split):
    new = {k: parse(r["response"])[0] for k, r in raw(split).items() if k.endswith("|bounds")}
    old = old_raw(split)
    jobs = []
    for sym in SYMS[split]:
        for i, sc in enumerate(requests(split)):
            jobs += [(sym, split, i, sc, "bounds_empty", "bounds", [dict(EMPTY)] * K.ROUNDS),
                     (sym, split, i, sc, "bounds_rule", "bounds", rule(sc[1])),
                     (sym, split, i, sc, "bounds_rule_time", "bounds", rule_time(sc[1])),
                     (sym, split, i, sc, "steer_rule_time", "steer", S.rule_time(sc[1]))]
            for m in ("gpt", "claude"):
                if f"{m}|{sym}|{sc[0]}|bounds" in new:
                    jobs.append((sym, split, i, sc, f"bounds_{m}", "bounds", new[f"{m}|{sym}|{sc[0]}|bounds"]))
                r = old.get(f"{m}|{sym}|{sc[0]}|steer")
                if r is not None:
                    jobs.append((sym, split, i, sc, f"steer_{m}", "steer", S.parse(r["response"])[0]))
    with ProcessPoolExecutor(48) as pool:
        r = pd.DataFrame(list(pool.map(evaluate, jobs, chunksize=2)))
    out = OUT[split]
    out.mkdir(parents=True, exist_ok=True)
    r.to_csv(out / "bounds_runs.csv", index=False)
    summ = r.pivot_table(index="cond", columns="gemma", values=["sat", "held", "all"]).round(3)
    summ.to_csv(out / "bounds_summary.csv")
    print(summ.to_string())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("what", choices=("llm", "score"))
    parser.add_argument("--split", choices=("dev", "test4"), default="dev")
    parser.add_argument("--workers", type=int, default=12)
    a = parser.parse_args()
    llm(a.split, a.workers) if a.what == "llm" else score(a.split)


if __name__ == "__main__":
    main()
