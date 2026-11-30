"""목표값 생성기와 LLM 제어기 (control.py 의 개선판). dev = 발굴 구간 탐색.

control.py 의 손잡이(sell·depth·volume 기울이기)로는 "조용함"과 "스프레드"를 요청할 수 없었다 (개발 진단: 출렁임 ≤ 항목 통과 0.08).
여기서는 제어기가 10초 칸마다 목표값 6개를 정한다 (move·range·spread·depth·vol·sellshare, 단위는 control 기준표와 같은
종목의 보통 값, 신경 안 쓰는 값은 null). 생성기는 지금 상태와 가까운 창고 순간 K 개 중에서
비용 = Σ 목표와 조각 통계의 차이² + ALPHA × (상태 거리 / 중앙 거리)² 가 작은 조각을 확률 ∝ exp(−비용/2) 로 고른다.
고른 조각은 control 과 같이 지금 가격에 맞춰 옮겨 붙인다. control.py·stitch.py 는 네 번째 등록 동결 파일이라 고치지 않는다.

test2 = 다섯 번째 사전등록: 새 요청 24개 (`requests`), 테스트 날짜 새 시작점, 6종목. 같은 요청에서 손잡이판(control, v1)과 비교한다.

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.steer llm --split dev --workers 12
    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.steer score --split dev
    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.steer requests
"""
from __future__ import annotations

import argparse
import json
import re
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from functools import lru_cache

import numpy as np
import pandas as pd

from . import control as K
from . import call
from . import config as C
from . import windows as W
from .baselines import follow
from .grid import load

TARGETS = ("level", "range", "spread", "depth", "vol", "sellshare")
POOL = 200
ALPHA = 1.0
# 목표 차이를 재는 눈금. level 은 보통 값 단위 그대로, range 와 비율 셋은 로그, sellshare 는 비율 그대로.
SCALE = {"level": 0.5, "range": 0.3, "spread": 0.25, "depth": 0.3, "vol": 0.4, "sellshare": 0.1}
LOG_STATS = ("range", "spread", "depth", "vol")
LOG = {"dev": C.DATA / "control" / "steer_raw.jsonl", "test2": C.DATA / "control" / "steer_raw_test2.jsonl"}
OUT = {"dev": C.REPORT / "steer", "test2": C.REPORT / "steer_test2"}
REQUESTS = C.HERE / "requests_test2.json"
SYMS = {"dev": K.SYMS["dev"], "test2": C.SYMBOLS}


@lru_cache(maxsize=None)
def pieces(symbol, date):
    """날짜의 모든 t 에 대해 다음 10초 조각 통계 (종목 보통 값 단위). 행 = t."""
    g, u = load(symbol, date), K.ref(symbol)
    mid = (g["bid_px"][:, 0] + g["ask_px"][:, 0]) / 2
    n = len(mid) - C.FUTURE_S
    win = np.lib.stride_tricks.sliding_window_view(mid, C.FUTURE_S + 1)[:n]
    nxt = lambda a: np.lib.stride_tricks.sliding_window_view(a[1:], C.FUTURE_S)[:n]
    spread = (g["ask_px"][:, 0] - g["bid_px"][:, 0]).astype(float)
    depth = g["bid_q"].sum(1) + g["ask_q"].sum(1)
    buy, sell = nxt(g["buy"]).sum(1), nxt(g["sell"]).sum(1)
    tot = buy + sell
    return np.stack([(win[:, -1] - win[:, 0]) / u["move"], (win.max(1) - win.min(1)) / u["move"],
                     nxt(spread).mean(1) / u["spread"], np.median(nxt(depth), 1) / u["depth"],
                     tot / u["vol"], np.where(tot > 0, sell / np.maximum(tot, 1e-9), 0.5)], 1)


def cost(stats, target, level):
    """level = 지금 가격 위치 (시작 대비, 보통 값 단위). level 목표는 조각의 움직임이 메워야 할 차이로 바꿔 잰다."""
    c = np.zeros(len(stats))
    for j, name in enumerate(TARGETS):
        x = target.get(name)
        if x is None:
            continue
        v = stats[:, j]
        if name == "level":
            x = x - level
        d = np.log(np.maximum(v, 1e-3) / max(x, 1e-3)) if name in LOG_STATS else v - x
        c += (d / SCALE[name]) ** 2
    return c


def generate(s, targets, rng, pool=POOL, alpha=ALPHA):
    """시작점 s 에서 len(targets) × 10초. targets = 칸마다 {통계: 목표 또는 None}."""
    hist = W.window(W.past(s), W.current(s))
    u, m0 = K.ref(s.symbol)["move"], (hist["bid_px"][-1, 0] + hist["ask_px"][-1, 0]) / 2
    out = []
    for target in targets:
        level = ((hist["bid_px"][-1, 0] + hist["ask_px"][-1, 0]) / 2 - m0) / u
        picks = W.nearest(s.symbol, s.slot, W.features(hist, True), True, pool, C.PAST_S)
        dist = np.array([d for _, d in picks])
        stats = np.array([pieces(s.symbol, date)[t] for (date, t), _ in picks])
        c = cost(stats, target, level) + alpha * (dist / np.median(dist)) ** 2
        p = np.exp(-(c - c.min()) / 2)
        new = follow(s.symbol, hist, [picks[rng.choice(len(picks), p=p / p.sum())]])[0]
        out.append(new)
        hist = {k: np.concatenate([hist[k], new[k]])[-(C.PAST_S + 1):] for k in W.KEYS}
    return {k: np.concatenate([o[k] for o in out]) for k in W.KEYS}


def path(s, targets, rng):
    r = generate(s, targets, rng)
    g = load(s.symbol, s.date)
    m0 = (g["bid_px"][s.t0, 0] + g["ask_px"][s.t0, 0]) / 2
    return {"mid": np.concatenate([[m0], (r["bid_px"][:, 0] + r["ask_px"][:, 0]) / 2]),
            "spread": r["ask_px"][:, 0] - r["bid_px"][:, 0], "depth": r["bid_q"].sum(1) + r["ask_q"].sum(1),
            "buy": r["buy"], "sell": r["sell"]}


def starts(symbol, split):
    """dev 는 control 과 같은 시작점. test2 는 control.starts("test") 와 같은 방식, 새 시드 2030."""
    if split != "test2":
        return K.starts(symbol, split)
    rng = np.random.default_rng([C.SEED, 2030, C.SYMBOLS.index(symbol)])
    s = []
    for _ in range(20):
        date, slot = C.TEST[rng.integers(len(C.TEST))], int(rng.integers(len(C.SLOTS)))
        lo, hi = W.second(C.SLOTS[slot][0]), W.second(C.SLOTS[slot][1]) - C.FUTURE_S
        s.append(W.Start(symbol, date, slot, int(rng.integers(lo + C.PAST_S, hi))))
    return {"eval": s}


def requests(split):
    if split != "test2":
        return K.requests(split)
    return [(r["id"], r["text"], [tuple(c) for c in r["check"]]) for r in json.loads(REQUESTS.read_text())]


def runs(symbol, split, plan, group, paths, tag, gen=None):
    """control.runs 와 같은 난수 규칙. gen = 경로 하나 만드는 함수 (기본 = 목표값 생성기, K.path = 손잡이 생성기)."""
    gen = gen or path
    out = []
    for i, s in enumerate(starts(symbol, split)[group]):
        for j in range(paths):
            out.append(gen(s, plan, np.random.default_rng([C.SEED, 41, *tag, i, j])))
    return out


EMPTY = {k: None for k in TARGETS}

# 키워드 규칙 (목표값판). 낱말이 있으면 그 목표를 정한다. 방향은 10초 칸마다 ±1.
WORDS = [(r"sell|fall|drop|lower|decline|plunge|slide|slump|tumble|crash|dump|weak", {"step": -1.0, "sellshare": 0.65}),
         (r"buy|rally|rise|rising|recover|higher|climb|surge|jump|gain|bid up|drifts up|bounce", {"step": 1.0, "sellshare": 0.35}),
         (r"calm|quiet|flat|stable|steady|pinned|stall|barely|uneventful|settle|directionless|pause", {"step": 0.0, "range": 0.7}),
         (r"chop|volatile|swing|whipsaw|wild", {"range": 2.5}),
         (r"thin|dries|dry|sparse|shallow|illiquid|withdraw|pull", {"depth": 0.6}),
         (r"deep|thick|ample liquidity|plenty of liquidity", {"depth": 1.6}),
         (r"wide|blow out|widen", {"spread": 1.5}),
         (r"tight|narrow", {"spread": 0.85}),
         (r"heavy|busy|lots of trading|picks up|active|frantic|high volume|burst|explode", {"vol": 1.8}),
         (r"light|little trading|low volume|inactive|lull|quiet", {"vol": 0.5})]


def keywords(text):
    t, out = text.lower(), dict(EMPTY)
    for pat, set_ in WORDS:
        if re.search(rf"\b(?:{pat})", t):
            out.update(set_)
    return out


def levels(segs):
    """규칙의 칸별 방향(step, 칸마다 움직일 양)을 쌓아 level 목표로. step 이 없는 칸은 level 을 비운다."""
    out, at = [], 0.0
    for k in segs:
        k = dict(k)
        step = k.pop("step", None)
        if step is not None:
            at += step
            k["level"] = at
        out.append(k)
    return out


def rule(text):
    return levels([keywords(text)] * K.ROUNDS)


def rule_time(text):
    """control.rule_time 과 같은 절 나누기, 절마다 목표값판 키워드."""
    parts = [x for x in re.split(r"[,;:.]| then | and | while | before | after ", text.lower()) if x.strip()]
    seg, loose = [None] * K.ROUNDS, []
    for x in parts:
        span = next((f(m) for pat, f in K.SPANS for m in [re.search(pat, x)] if m), None)
        if span is None:
            loose.append(x)
            continue
        for i in range(span[0] // 10, min(K.ROUNDS, -(-span[1] // 10))):
            seg[i] = keywords(x)
    if all(k is None for k in seg):
        return rule(text)
    rest = keywords(" ".join(loose))
    return levels([k if k is not None else rest for k in seg])


TEXT = """The simulator writes one minute of {symbol}'s limit order book as six 10-second segments.
Each segment is a real 10-second piece of {symbol}'s own history: the simulator takes the 200 past moments most similar to the current state and picks the one whose next 10 seconds best match your targets for that segment (pieces far from the current state are penalized, so extreme targets are met only approximately).

For each segment you may set these targets, or null if you do not care:
- level: where the price should be at the end of the segment, relative to the start of the minute, in units of {symbol}'s typical absolute 10-second move ({move:.2f} ticks). Signed. The simulator steers toward it, so a level of 0 in every segment keeps the price near its start.
- range: high minus low of the price within the 10 seconds, in the same units. Typical about 1.3.
- spread: average bid-ask spread as a ratio to the typical spread ({spread:.2f} ticks). 1 = typical.
- depth: median total size in the top 5 book levels as a ratio to the typical value ({depth:.0f} shares). 1 = typical.
- vol: traded volume in the 10 seconds as a ratio to the typical value ({vol:.0f} shares). 1 = typical.
- sellshare: seller-initiated share of traded volume. 0.5 = balanced.

Scenario request: "{text}"

Return "segments": six objects, one per 10-second segment in order, each with level, range, spread, depth, vol and sellshare (a number or null)."""

SEG = {"type": "object", "properties": {k: {"type": ["number", "null"]} for k in TARGETS}, "required": list(TARGETS),
       "additionalProperties": False}
SCHEMA = {"type": "object", "properties": {"segments": {"type": "array", "items": SEG}}, "required": ["segments"],
          "additionalProperties": False}
LIMIT = {"level": (-15, 15), "range": (0, 8), "spread": (0.3, 4), "depth": (0.2, 5), "vol": (0.05, 6), "sellshare": (0, 1)}


def parse(response):
    """응답 → 6칸 목표. 모자라면 마지막 칸을 되풀이, LIMIT 으로 자른다. 응답이 없으면 전부 null."""
    try:
        seg = json.loads(response)["segments"][:K.ROUNDS]
        seg = seg + [seg[-1]] * (K.ROUNDS - len(seg))
        return [{k: None if x.get(k) is None else float(np.clip(x[k], *LIMIT[k])) for k in TARGETS} for x in seg], True
    except Exception:
        return [dict(EMPTY)] * K.ROUNDS, False


def raw(split):
    out = {}
    if LOG[split].exists():
        for line in LOG[split].read_text().splitlines():
            r = json.loads(line)
            if r["response"] is not None:
                out[r["key"]] = r
    return out


def llm(split, workers):
    call.SYSTEM = K.SYSTEM
    LOG[split].parent.mkdir(parents=True, exist_ok=True)
    have = raw(split)

    def one(job):
        m, sym, (sid, text, _), kind = job
        key = f"{m}|{sym}|{sid}|{kind}"
        if kind == "steer":
            prompt, schema, ok = TEXT.format(symbol=sym, text=text, **K.ref(sym)), SCHEMA, parse
        else:                                   # 손잡이판 1회 (control 과 같은 프롬프트)
            prompt, schema, ok = K.TEXT.format(symbol=sym, text=text, **K.ref(sym)) + "\n" + K.ASK, K.SCHEMA, K.parse
        r = have.get(key) or call.generate(key, m, prompt, LOG[split], schema)
        print(key, round(r["seconds"], 1), "" if ok(r["response"])[1] else "ERR", flush=True)

    kinds = ("steer", "once") if split == "test2" else ("steer",)
    jobs = [(m, sym, sc, k) for sc in requests(split) for sym in SYMS[split] for m in C.MODELS for k in kinds]
    with ThreadPoolExecutor(workers) as pool:
        list(pool.map(one, jobs))


def evaluate(job):
    symbol, split, i, (sid, _, check), cond, targets = job
    u = K.ref(symbol)
    ps = runs(symbol, split, targets, "eval", 5, (i, C.SYMBOLS.index(symbol), 41), None if cond.startswith("steer") else K.path)
    sat = [K.satisfied(p, check, u) for p in ps]
    return {"symbol": symbol, "request": sid, "timed": len({(a, b) for _, a, b, _, _ in check}) > 1, "cond": cond,
            "sat": np.mean(sat), "all": np.mean(np.array(sat) == 1), "seam": seam(ps), "targets": json.dumps(targets)}


def seam(ps):
    """이음매 점검: 조각이 바뀌는 초(10·20·…·50 → 다음 초)의 평균 |중간가 변화| / 나머지 초의 평균. 1 이면 이음매가 티 나지 않는다."""
    d = np.abs(np.diff(np.array([p["mid"] for p in ps]), axis=1))
    at = np.zeros(d.shape[1], bool)
    at[10::10] = True
    return d[:, at].mean() / max(d[:, ~at].mean(), 1e-9)


def score(split):
    got = {k: (parse if k.endswith("steer") else K.parse)(r["response"])[0] for k, r in raw(split).items()}
    reqs = requests(split)
    jobs = []
    for sym in SYMS[split]:
        for i, sc in enumerate(reqs):
            jobs += [(sym, split, i, sc, "steer_empty", [dict(EMPTY)] * K.ROUNDS),
                     (sym, split, i, sc, "steer_rule", rule(sc[1])), (sym, split, i, sc, "steer_rule_time", rule_time(sc[1]))]
            if split == "test2":
                jobs += [(sym, split, i, sc, "rule", K.rule(sc[1])), (sym, split, i, sc, "rule_time", K.rule_time(sc[1]))]
            for m in C.MODELS:
                for kind, cond in (("steer", f"steer_{m}"), ("once", f"once_{m}")):
                    key = f"{m}|{sym}|{sc[0]}|{kind}"
                    if key in got:
                        jobs.append((sym, split, i, sc, cond, got[key]))
    with ProcessPoolExecutor(48) as pool:
        r = pd.DataFrame(list(pool.map(evaluate, jobs)))
    out = OUT[split]
    out.mkdir(parents=True, exist_ok=True)
    r.to_csv(out / "steer_runs.csv", index=False)
    summ = r.groupby("cond").agg(n=("sat", "size"), sat=("sat", "mean"), all=("all", "mean"), seam=("seam", "mean"))
    summ = summ.join(r.pivot_table(index="cond", columns="timed", values="sat").rename(columns={True: "sat_timed", False: "sat_whole"}))
    summ.to_csv(out / "steer_summary.csv")
    print(summ.round(3).to_string())
    if split == "test2":
        t = confirm(r)
        t.to_csv(out / "steer_confirm.csv", index=False)
        print(t.round(4).to_string())


def confirm(r):
    """D1 목표값 LLM − 손잡이 LLM 1회 (같은 모델), D2 목표값 LLM − 목표값 시간 규칙. 모델마다. Holm 4개. 양측."""
    w = r.pivot_table(index=["request", "symbol"], columns="cond", values="sat")
    rows = []
    for m in C.MODELS:
        for name, a, b in (("D1", f"steer_{m}", f"once_{m}"), ("D2", f"steer_{m}", "steer_rule_time")):
            d = (w[a] - w[b]).rename("d").reset_index()
            est, lo, hi = K.boot(d["d"], d["request"])
            rows.append({"test": name, "model": m, "diff": est, "lo": lo, "hi": hi,
                         "p": K.signflip(d.groupby("request")["d"].mean())})
    t = pd.DataFrame(rows)
    t["p_holm"] = K.holm(t["p"].to_numpy())
    t["verdict"] = np.where(t["p_holm"] < 0.05, np.where(t["diff"] > 0, "검출 (+)", "검출 (-)"), "검출 못 함")
    return t


def write_requests():
    """다섯 번째 등록 요청 24개: control.WRITE 와 같은 지시 + 네 번째 등록 요청과 겹치지 않게. GPT·Claude 12개씩."""
    call.SYSTEM = K.WRITE_SYSTEM
    used = "\n".join(f"- {t}" for _, t, _ in K.requests("test"))
    prompt = K.WRITE + "\nThese requests were already used. Write new ones that differ from them:\n" + used + "\n"
    log, out = C.DATA / "control" / "requests2_raw.jsonl", []
    for m in C.MODELS:
        r = call.generate(f"requests2|{m}", m, prompt, log, K.WRITE_SCHEMA)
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
    parser.add_argument("--split", choices=("dev", "test2"), default="dev")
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
