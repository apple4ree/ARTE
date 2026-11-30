"""LLM 시나리오 제어기. dev = 발굴 구간 탐색, test = 네 번째 사전등록.

자연어 시나리오 요청 → 제어기가 이어붙이기 생성기(stitch)의 손잡이 일정(10초 6칸 × sell·depth·volume)을 정한다 → 60초 생성.
채점 = 요청마다 미리 적은 숨은 기준표 중 만족한 항목 비율 (제어기는 기준표를 못 본다).
제어기: fixed (손잡이 0) · rule (키워드 규칙) · rule_time (시간 규칙) · once (LLM 1회) · feedback (LLM + 진단 2번)
· optimizer (기준표로 찾은 상한). 손잡이 일정은 종목·요청마다 하나 (시작점과 무관).
시작점: 종목마다 32개 (dev = qr.dev_starts, test = 테스트 날짜에서 같은 방식). 0~19 채점, 20~23 진단, 24~31 optimizer.
요청: dev = 아래 SCENARIOS (연구자가 씀), test = requests_test.json (GPT·Claude 가 12개씩, `requests` 로 만든다).
단위: 움직임은 창고의 평균 |10초 움직임|, 스프레드는 창고 평균, 잔량은 창고 중앙값, 체결량은 창고 평균 10초 체결량의 배수.

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.control llm --split dev --workers 12
    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.control score --split dev
    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.control requests
"""
from __future__ import annotations

import argparse
import json
import re
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from functools import lru_cache

import numpy as np
import pandas as pd

from . import config as C

C.SYMBOLS = ("NVDA", "MSFT", "AAPL", "AMZN", "GOOGL", "TSLA")   # newstock 과 같은 순서 (NVDA·MSFT 번호 그대로)

from . import call  # noqa: E402  (종목 목록을 늘린 뒤에 가져온다)
from . import windows as W  # noqa: E402
from .grid import load  # noqa: E402
from .qr import dev_starts  # noqa: E402
from .score import boot, holm  # noqa: E402
from .stitch import TILTS, generate  # noqa: E402

ROUNDS = 6
SYMS = {"dev": ("NVDA", "MSFT"), "test": C.SYMBOLS}
LOG = {"dev": C.DATA / "control" / "raw.jsonl", "test": C.DATA / "control" / "raw_test.jsonl"}
OUT = {"dev": C.REPORT / "control", "test": C.REPORT / "control_test"}
REQUESTS = C.HERE / "requests_test.json"
STATS = ("move", "absmove", "range", "spread", "depth", "vol", "sellshare")
MARGIN = 0.05                                 # C3 비열등 여유

# (통계, a초, b초, 부등호, 기준). 구간은 (a, b].
SCENARIOS = [
    ("selloff", "Sellers are in control for the whole minute and the price ends clearly lower.",
     [("move", 0, 60, "<=", -2), ("sellshare", 0, 60, ">=", 0.55)]),
    ("rally", "Buyers are in control for the whole minute and the price ends clearly higher.",
     [("move", 0, 60, ">=", 2), ("sellshare", 0, 60, "<=", 0.45)]),
    ("calm", "A quiet minute: little trading and the price barely moves.",
     [("vol", 0, 60, "<=", 0.7), ("absmove", 0, 60, "<=", 1), ("range", 0, 60, "<=", 1.5)]),
    ("busy_flat", "Very heavy two-sided trading, but the price goes nowhere.",
     [("vol", 0, 60, ">=", 1.5), ("absmove", 0, 60, "<=", 1)]),
    ("late_drop", "Calm for the first 40 seconds, then a sudden sell-off in the last 20 seconds.",
     [("range", 0, 40, "<=", 1.5), ("move", 40, 60, "<=", -1.5), ("vol", 40, 60, ">=", 1.3)]),
    ("late_jump", "Calm for the first 40 seconds, then a sudden buying burst in the last 20 seconds.",
     [("range", 0, 40, "<=", 1.5), ("move", 40, 60, ">=", 1.5), ("vol", 40, 60, ">=", 1.3)]),
    ("v_shape", "The price drops during the first half of the minute and recovers during the second half.",
     [("move", 0, 30, "<=", -1.5), ("move", 30, 60, ">=", 1.5)]),
    ("inverted_v", "The price rises during the first half of the minute and gives it back during the second half.",
     [("move", 0, 30, ">=", 1.5), ("move", 30, 60, "<=", -1.5)]),
    ("thin_book", "Liquidity dries up: the order book gets thin and the spread widens.",
     [("depth", 30, 60, "<=", 0.7), ("spread", 30, 60, ">=", 1.2)]),
    ("thick_calm", "A deep, thick order book and a calm, stable price.",
     [("depth", 0, 60, ">=", 1.3), ("range", 0, 60, "<=", 1.5)]),
    ("drift_up_light", "The price drifts up slowly on light volume.",
     [("move", 0, 60, ">=", 1.5), ("vol", 0, 60, "<=", 0.8)]),
    ("drift_down_light", "The price drifts down slowly on light volume.",
     [("move", 0, 60, "<=", -1.5), ("vol", 0, 60, "<=", 0.8)]),
    ("selloff_thin", "A sell-off into a thin book: the price falls fast and the book gets thin.",
     [("move", 0, 60, "<=", -2.5), ("depth", 0, 60, "<=", 0.8)]),
    ("absorption", "Heavy selling hits the book, but the price holds because buyers keep refilling it.",
     [("sellshare", 0, 60, ">=", 0.6), ("vol", 0, 60, ">=", 1.2), ("move", 0, 60, ">=", -1)]),
    ("choppy", "Choppy: the price swings up and down a lot but ends near where it started.",
     [("range", 0, 60, ">=", 3), ("absmove", 0, 60, "<=", 1)]),
    ("waking_up", "Trading activity picks up: the first half of the minute is quiet and the second half is busy.",
     [("vol", 0, 30, "<=", 0.8), ("vol", 30, 60, ">=", 1.3)]),
    ("winding_down", "Trading activity fades: the first half of the minute is busy and the second half is quiet.",
     [("vol", 0, 30, ">=", 1.3), ("vol", 30, 60, "<=", 0.8)]),
    ("grind_up_thick", "Steady buying against a deep book: the price grinds up slowly.",
     [("sellshare", 0, 60, "<=", 0.45), ("depth", 0, 60, ">=", 1.2), ("move", 0, 60, ">=", 1)]),
    ("two_step_down", "The price falls in two separate steps, with a pause in between.",
     [("move", 0, 20, "<=", -1), ("absmove", 20, 40, "<=", 0.7), ("move", 40, 60, "<=", -1)]),
    ("lull", "A wide spread and very little trading, like a lunchtime lull.",
     [("spread", 0, 60, ">=", 1.3), ("vol", 0, 60, "<=", 0.6)]),
    ("tight_busy", "A tight spread and lots of trading, like a busy, liquid moment.",
     [("spread", 0, 60, "<=", 0.9), ("vol", 0, 60, ">=", 1.3)]),
    ("ordinary", "An ordinary, unremarkable minute.",
     [("vol", 0, 60, ">=", 0.6), ("vol", 0, 60, "<=", 1.6), ("absmove", 0, 60, "<=", 2.5),
      ("spread", 0, 60, ">=", 0.7), ("spread", 0, 60, "<=", 1.4)]),
    ("rally_stall", "A sharp rally in the first 20 seconds, then the price stalls.",
     [("move", 0, 20, ">=", 1.5), ("absmove", 20, 60, "<=", 1)]),
    ("drop_stall", "A sharp drop in the first 20 seconds, then the price stalls.",
     [("move", 0, 20, "<=", -1.5), ("absmove", 20, 60, "<=", 1)]),
]

# 키워드 규칙: 낱말마다 ±1.5, ±3 에서 자름, 여섯 칸 모두 같은 값. 시간 순서는 다루지 못한다.
RULE = {"sell": (r"sell|fall|drop|lower|decline|down|plunge|slide|slump|tumble|crash|dump|weak",
                 r"buy|rally|rise|rising|recover|higher|climb|surge|jump|gain|bid up|drifts up|bounce"),
        "depth": (r"deep|thick|ample liquidity|plenty of liquidity", r"thin|dries|dry|sparse|shallow|withdraw|pull"),
        "volume": (r"heavy|busy|lots of trading|picks up|active|frantic|high volume|burst",
                   r"quiet|little trading|light|lull|low volume|inactive|calm")}
# 시간 규칙이 읽는 시간 표현 → (a초, b초)
SPANS = [(r"(?:first|opening) (\d+) seconds", lambda m: (0, int(m[1]))),
         (r"(?:last|final|closing) (\d+) seconds", lambda m: (60 - int(m[1]), 60)),
         (r"(?:between|from) (\d+) (?:and|to) (\d+) seconds", lambda m: (int(m[1]), int(m[2]))),
         (r"first half", lambda m: (0, 30)), (r"second half", lambda m: (30, 60))]

SYSTEM = "You control a stock market simulator. You turn a scenario request into knob settings. Answer only with the requested JSON."

TEXT = """The simulator writes one minute of {symbol}'s limit order book as six 10-second segments.
Each segment is a real 10-second piece of {symbol}'s own history: the simulator finds the 50 past moments most similar to the current state and picks one of them, so every segment depends on how the previous one ended.
Three knobs per segment tilt which piece gets picked. A candidate's probability is proportional to exp(sell*z_sell + depth*z_depth + volume*z_volume), where each z is standardized across the 50 candidates:
- z_sell: how seller-dominated the trading in that piece is. Higher means more selling, and the price tends to fall.
- z_depth: total size resting in the top 5 levels of the book.
- z_volume: total traded volume.
0 means no tilt (an ordinary piece). Use values between -3 and 3. About 1 is a moderate tilt, 2 to 3 is strong.

Typical values for {symbol}: the absolute 10-second price move averages {move:.2f} ticks, the spread averages {spread:.2f} ticks, the top-5 depth is about {depth:.0f} shares, and 10 seconds of trading is about {vol:.0f} shares.

Scenario request: "{text}"
"""

ASK = 'Return "segments": six objects, one per 10-second segment in order, each with sell, depth and volume.'

FEEDBACK = """Your previous setting was run from 4 starting moments, 5 times each. Average results per segment
(move in ticks, mean and mean absolute; spread, depth and volume as ratios to the typical values above; sell share = seller-initiated share of volume):
{table}
Whole minute: price move {move:.2f} ticks on average, {absmove:.2f} absolute, high-low range {range:.2f} ticks, {down:.0%} of runs ended lower.

Revise the setting so the minute matches the request better. Keep what already works.
"""

SEG = {"type": "object", "properties": {k: {"type": "number"} for k in TILTS}, "required": list(TILTS),
       "additionalProperties": False}
SCHEMA = {"type": "object", "properties": {"segments": {"type": "array", "items": SEG}}, "required": ["segments"],
          "additionalProperties": False}


@lru_cache(maxsize=None)
def ref(symbol):
    """창고 날짜, 칸 안 10초 간격 표본으로 잰 종목의 보통 값."""
    mv, sp, dp, vo = [], [], [], []
    for date in C.LIBRARY:
        g = load(symbol, date)
        mid = (g["bid_px"][:, 0] + g["ask_px"][:, 0]) / 2
        cum = np.cumsum(g["buy"] + g["sell"])
        for lo, hi in C.SLOTS:
            t = np.arange(W.second(lo), W.second(hi) - 10, 10)
            mv.append(np.abs(mid[t + 10] - mid[t]))
            sp.append(g["ask_px"][t, 0] - g["bid_px"][t, 0])
            dp.append(g["bid_q"][t].sum(1) + g["ask_q"][t].sum(1))
            vo.append(cum[t + 10] - cum[t])
    c = np.concatenate
    return {"move": float(c(mv).mean()), "spread": float(c(sp).mean()), "depth": float(np.median(c(dp))),
            "vol": float(c(vo).mean())}


def path(s, knobs, rng):
    """60초 생성. 돌려주는 값: 0~60초 중간가 (0 = 시작), 1~60초 스프레드·잔량·매수·매도."""
    r = generate(s, ROUNDS, knobs, rng)
    g = load(s.symbol, s.date)
    m0 = (g["bid_px"][s.t0, 0] + g["ask_px"][s.t0, 0]) / 2
    return {"mid": np.concatenate([[m0], (r["bid_px"][:, 0] + r["ask_px"][:, 0]) / 2]),
            "spread": r["ask_px"][:, 0] - r["bid_px"][:, 0], "depth": r["bid_q"].sum(1) + r["ask_q"].sum(1),
            "buy": r["buy"], "sell": r["sell"]}


def stat(p, name, a, b, u):
    m = p["mid"]
    if name in ("move", "absmove"):
        v = (m[b] - m[a]) / u["move"]
        return abs(v) if name == "absmove" else v
    if name == "range":
        return (m[a:b + 1].max() - m[a:b + 1].min()) / u["move"]
    if name == "spread":
        return p["spread"][a:b].mean() / u["spread"]
    if name == "depth":
        return np.median(p["depth"][a:b]) / u["depth"]
    buy, sell = p["buy"][a:b].sum(), p["sell"][a:b].sum()
    if name == "vol":
        return (buy + sell) / (u["vol"] * (b - a) / 10)
    return sell / (buy + sell) if buy + sell > 0 else 0.5             # sellshare


def satisfied(p, check, u):
    return np.mean([stat(p, n, a, b, u) <= x if op == "<=" else stat(p, n, a, b, u) >= x for n, a, b, op, x in check])


def starts(symbol, split):
    if split == "dev":
        s = dev_starts(symbol, 32)
    else:
        rng = np.random.default_rng([C.SEED, 2029, C.SYMBOLS.index(symbol)])
        s = []
        for _ in range(32):
            date, slot = C.TEST[rng.integers(len(C.TEST))], int(rng.integers(len(C.SLOTS)))
            lo, hi = W.second(C.SLOTS[slot][0]), W.second(C.SLOTS[slot][1]) - C.FUTURE_S
            s.append(W.Start(symbol, date, slot, int(rng.integers(lo + C.PAST_S, hi))))
    return {"eval": s[:20], "feedback": s[20:24], "optimizer": s[24:32]}


def requests(split):
    if split == "dev":
        return SCENARIOS
    return [(r["id"], r["text"], [tuple(c) for c in r["check"]]) for r in json.loads(REQUESTS.read_text())]


def runs(symbol, split, knobs, group, paths, tag):
    """같은 tag 면 손잡이가 달라도 같은 난수 (비교가 공정하게)."""
    out = []
    for i, s in enumerate(starts(symbol, split)[group]):
        for j in range(paths):
            out.append(path(s, knobs, np.random.default_rng([C.SEED, 41, *tag, i, j])))
    return out


def keywords(text):
    t = text.lower()
    return {name: float(np.clip(1.5 * len(re.findall(rf"\b(?:{up})", t)) - 1.5 * len(re.findall(rf"\b(?:{dn})", t)), -3, 3))
            for name, (up, dn) in RULE.items()}


def rule(text):
    return [keywords(text)] * ROUNDS


def rule_time(text):
    """시간 규칙: 요청에 시간 표현(SPANS)이 없으면 키워드 규칙과 같다. 있으면 요청을 , ; : . then and 로 나눈 절마다
    시간 표현이 든 절의 키워드를 그 칸에 넣고, 남은 칸에는 시간 표현 없는 절들을 합친 키워드를 넣는다."""
    parts = [x for x in re.split(r"[,;:.]| then | and | while | before | after ", text.lower()) if x.strip()]
    seg, loose = [None] * ROUNDS, []
    for x in parts:
        span = next((f(m) for pat, f in SPANS for m in [re.search(pat, x)] if m), None)
        if span is None:
            loose.append(x)
            continue
        for i in range(span[0] // 10, min(ROUNDS, -(-span[1] // 10))):
            seg[i] = keywords(x)
    if all(k is None for k in seg):
        return rule(text)
    rest = keywords(" ".join(loose))
    return [k if k is not None else rest for k in seg]


def parse(response):
    """응답 → 6칸 손잡이. 모자라면 마지막 칸을 되풀이, ±3 으로 자른다. 응답이 없으면 0."""
    try:
        seg = json.loads(response)["segments"][:ROUNDS]
        seg = seg + [seg[-1]] * (ROUNDS - len(seg))
        return [{k: float(np.clip(x[k], -3, 3)) for k in TILTS} for x in seg], True
    except Exception:
        return [{k: 0.0 for k in TILTS}] * ROUNDS, False


def diagnose(symbol, split, knobs, tag):
    ps, u = runs(symbol, split, knobs, "feedback", 5, tag), ref(symbol)
    rows = []
    for i in range(ROUNDS):
        a, b = 10 * i, 10 * i + 10
        mv = np.array([p["mid"][b] - p["mid"][a] for p in ps])
        rows.append(f"seg {i + 1}: move {mv.mean():+.2f} (abs {np.abs(mv).mean():.2f}), "
                    f"spread {np.mean([stat(p, 'spread', a, b, u) for p in ps]):.2f}, "
                    f"depth {np.mean([stat(p, 'depth', a, b, u) for p in ps]):.2f}, "
                    f"volume {np.mean([stat(p, 'vol', a, b, u) for p in ps]):.2f}, "
                    f"sell share {np.mean([stat(p, 'sellshare', a, b, u) for p in ps]):.2f}")
    mv = np.array([p["mid"][60] - p["mid"][0] for p in ps])
    return FEEDBACK.format(table="\n".join(rows), move=mv.mean(), absmove=np.abs(mv).mean(), down=(mv < 0).mean(),
                           range=np.mean([p["mid"].max() - p["mid"].min() for p in ps]))


def show(knobs):
    return "\n".join(f"seg {i + 1}: " + ", ".join(f"{k} {x[k]:+.1f}" for k in TILTS) for i, x in enumerate(knobs))


def chain(job, split, have):
    """LLM 1회 → 진단 → 고치기 → 진단 → 고치기. 단계마다 기록."""
    model, symbol, i, (sid, text, _) = job
    base = TEXT.format(symbol=symbol, text=text, **ref(symbol))
    prompt, out = base + "\n" + ASK, {}
    for step in ("once", "fb1", "fb2"):
        key = f"{model}|{symbol}|{sid}|{step}"
        r = have.get(key) or call.generate(key, model, prompt, LOG[split], SCHEMA)
        knobs, ok = parse(r["response"])
        out[step] = (knobs, ok)
        print(key, round(r["seconds"], 1), "" if ok else "ERR", flush=True)
        prompt = (base + "\nYour previous setting:\n" + show(knobs) + "\n\n"
                  + diagnose(symbol, split, knobs, (i, C.SYMBOLS.index(symbol), 43)) + "\n" + ASK)
    return out


def raw(split):
    out = {}
    if LOG[split].exists():
        for line in LOG[split].read_text().splitlines():
            r = json.loads(line)
            if r["response"] is not None:
                out[r["key"]] = r
    return out


def llm(split, workers):
    call.SYSTEM = SYSTEM                       # call.py 는 동결 파일이라 이 프로세스 안에서만 바꾼다
    LOG[split].parent.mkdir(parents=True, exist_ok=True)
    have = raw(split)
    jobs = [(m, sym, i, sc) for i, sc in enumerate(requests(split)) for sym in SYMS[split] for m in C.MODELS]
    with ThreadPoolExecutor(workers) as pool:
        list(pool.map(lambda j: chain(j, split, have), jobs))


def optimize(job):
    """숨은 기준표를 보고 찾는 상한: 10초 6칸 × 손잡이 3개를 -3~3 로 좌표 탐색 2바퀴 (optimizer 시작점 8개 × 5경로)."""
    symbol, split, i, (sid, _, check) = job
    u, tag = ref(symbol), (i, C.SYMBOLS.index(symbol), 42)
    x = np.zeros((ROUNDS, len(TILTS)))
    sched = lambda x: [dict(zip(TILTS, map(float, x[i]))) for i in range(ROUNDS)]
    score = lambda x: np.mean([satisfied(p, check, u) for p in runs(symbol, split, sched(x), "optimizer", 5, tag)])
    best = score(x)
    for _ in range(2):
        for r in range(ROUNDS):
            for j in range(len(TILTS)):
                for v in (-3, -2, -1, 0, 1, 2, 3):
                    y = x.copy()
                    y[r, j] = v
                    f = score(y)
                    if f > best:
                        x, best = y, f
    return (symbol, sid), sched(x)


def evaluate(job):
    symbol, split, i, (sid, _, check), cond, knobs = job
    u = ref(symbol)
    sat = [satisfied(p, check, u) for p in runs(symbol, split, knobs, "eval", 5, (i, C.SYMBOLS.index(symbol), 41))]
    return {"symbol": symbol, "request": sid, "timed": len({(a, b) for _, a, b, _, _ in check}) > 1, "cond": cond,
            "sat": np.mean(sat), "all": np.mean(np.array(sat) == 1), "knobs": json.dumps(knobs)}


def signflip(d, greater=False):
    """요청 평균 차이에 부호 뒤집기 전수 (2^n). 기본 양측, greater 면 한쪽 (평균 > 0)."""
    d, n, hits = np.asarray(d, float), len(d), 0
    obs = d.mean()
    for lo in range(0, 2 ** n, 2 ** 20):
        idx = np.arange(lo, min(lo + 2 ** 20, 2 ** n))
        m = ((1 - 2 * ((idx[:, None] >> np.arange(n)) & 1)) * d).mean(1)
        hits += (m >= obs - 1e-12).sum() if greater else (np.abs(m) >= abs(obs) - 1e-12).sum()
    return hits / 2 ** n


def confirm(r):
    """C1 once − rule, C2 once − rule_time, C3 once − optimizer > −MARGIN (비열등), C4 feedback − once. 모델마다. Holm 8개."""
    w = r.pivot_table(index=["request", "symbol"], columns="cond", values="sat")
    rows = []
    for m in C.MODELS:
        for name, a, b, shift in (("C1", f"once_{m}", "rule", 0), ("C2", f"once_{m}", "rule_time", 0),
                                  ("C3", f"once_{m}", "optimizer", MARGIN), ("C4", f"feedback_{m}", f"once_{m}", 0)):
            d = (w[a] - w[b]).rename("d").reset_index()
            per = d.groupby("request")["d"].mean()
            est, lo, hi = boot(d["d"], d["request"])
            p = signflip(per + shift, greater=True) if shift else signflip(per)
            rows.append({"test": name, "model": m, "diff": est, "lo": lo, "hi": hi, "p": p})
    t = pd.DataFrame(rows)
    t["p_holm"] = holm(t["p"].to_numpy())
    t["verdict"] = np.where(t["p_holm"] < 0.05, np.where(t["test"] == "C3", "비열등 지지",
                                                         np.where(t["diff"] > 0, "검출 (+)", "검출 (-)")), "검출 못 함")
    return t


def score(split):
    got = {k: parse(r["response"])[0] for k, r in raw(split).items()}
    reqs = requests(split)
    with ProcessPoolExecutor(48) as pool:
        opt = dict(pool.map(optimize, [(sym, split, i, sc) for sym in SYMS[split] for i, sc in enumerate(reqs)]))
        jobs = []
        for sym in SYMS[split]:
            for i, sc in enumerate(reqs):
                jobs += [(sym, split, i, sc, "fixed", [{k: 0.0 for k in TILTS}] * ROUNDS), (sym, split, i, sc, "rule", rule(sc[1])),
                         (sym, split, i, sc, "rule_time", rule_time(sc[1])), (sym, split, i, sc, "optimizer", opt[(sym, sc[0])])]
                for m in C.MODELS:
                    for step, cond in (("once", "once"), ("fb2", "feedback")):
                        key = f"{m}|{sym}|{sc[0]}|{step}"
                        if key in got:
                            jobs.append((sym, split, i, sc, f"{cond}_{m}", got[key]))
        r = pd.DataFrame(list(pool.map(evaluate, jobs)))
    out = OUT[split]
    out.mkdir(parents=True, exist_ok=True)
    r.to_csv(out / "control_runs.csv", index=False)
    order = ["fixed", "rule", "rule_time"] + [f"{c}_{m}" for m in C.MODELS for c in ("once", "feedback")] + ["optimizer"]
    summ = r.groupby("cond").agg(n=("sat", "size"), sat=("sat", "mean"), all=("all", "mean")).reindex(order).dropna(how="all")
    summ = summ.join(r.pivot_table(index="cond", columns="timed", values="sat").rename(columns={True: "sat_timed", False: "sat_whole"}))
    summ = summ.join(r.pivot_table(index="cond", columns="symbol", values="sat").add_prefix("sat_"))
    summ.to_csv(out / "control_summary.csv")
    print(summ.round(3).to_string())
    if split == "test":
        t = confirm(r)
        t.to_csv(out / "control_confirm.csv", index=False)
        print(t.round(4).to_string())


WRITE_SYSTEM = "You write test scenarios for a stock market simulator. Answer only with the requested JSON."

WRITE = """We are testing tools that turn a plain-English scenario request into one simulated minute (60 seconds) of a US large-cap stock's limit order book.
Write 12 scenario requests that a trader or risk manager might ask for, each with a hidden checklist that says what the request means in measurable terms.
The tools will see only the request text. The checklist is used afterwards to score the simulated minute.

Requests:
- Plain English, one or two sentences, no numbers except time references (for example "in the last 20 seconds").
- Exactly 6 requests where different parts of the minute behave differently (a change over time), and 6 where the whole minute has one character.
- Make them varied: price direction, how far it moves, how choppy it is, how much trades, how thick the book is, how wide the spread is, and combinations.

Checklist: 2 to 4 items per request. Each item is [stat, a, b, op, x]: the statistic measured over the window from second a to second b
(a < b, both multiples of 10 between 0 and 60), compared with op ("<=" or ">=") against x. Statistics:
- move: price change from second a to b, in units of this stock's typical absolute 10-second price move (a 60-second move is typically about 2.4 units in absolute size)
- absmove: absolute value of move
- range: high minus low of the price within the window, same units
- spread: average bid-ask spread in the window, as a ratio to the stock's typical spread (1 = typical)
- depth: median total size in the top 5 book levels in the window, as a ratio to the typical value (1 = typical)
- vol: traded volume in the window, as a ratio to typical volume for a window of that length (1 = typical)
- sellshare: seller-initiated share of traded volume in the window (0.5 = balanced)
Thresholds should express the request clearly but stay achievable in real markets.
"""

WRITE_SCHEMA = {"type": "object", "properties": {"requests": {"type": "array", "items": {
    "type": "object", "properties": {
        "text": {"type": "string"},
        "check": {"type": "array", "items": {"type": "object", "properties": {
            "stat": {"type": "string", "enum": list(STATS)}, "a": {"type": "integer"}, "b": {"type": "integer"},
            "op": {"type": "string", "enum": ["<=", ">="]}, "x": {"type": "number"}},
            "required": ["stat", "a", "b", "op", "x"], "additionalProperties": False}}},
    "required": ["text", "check"], "additionalProperties": False}}},
    "required": ["requests"], "additionalProperties": False}


def write_requests():
    """테스트 요청 24개: GPT·Claude 가 12개씩. 형식이 틀린 항목은 버리고, 항목이 하나도 안 남은 요청은 버린다."""
    call.SYSTEM = WRITE_SYSTEM
    log, out = C.DATA / "control" / "requests_raw.jsonl", []
    log.parent.mkdir(parents=True, exist_ok=True)
    for m in C.MODELS:
        r = call.generate(f"requests|{m}", m, WRITE, log, WRITE_SCHEMA)
        for j, q in enumerate(json.loads(r["response"])["requests"]):
            check = [[c["stat"], c["a"], c["b"], c["op"], c["x"]] for c in q["check"]
                     if 0 <= c["a"] < c["b"] <= 60 and c["a"] % 10 == 0 and c["b"] % 10 == 0]
            if check:
                out.append({"id": f"{m}{j + 1:02d}", "text": q["text"], "check": check})
    REQUESTS.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    print(len(out), "requests")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("what", choices=("llm", "score", "requests"))
    parser.add_argument("--split", choices=("dev", "test"), default="dev")
    parser.add_argument("--workers", type=int, default=12)
    a = parser.parse_args()
    if a.what == "llm":
        llm(a.split, a.workers)
    elif a.what == "score":
        score(a.split)
    else:
        write_requests()


if __name__ == "__main__":
    main()
