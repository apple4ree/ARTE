"""에이전트 시나리오 작성자의 비교군·평가지표 보강 (발굴 구간 탐색).

비교군 (같은 요청·같은 시작점):
- writer      에이전트 작성자 (writer.py, GPT)
- once        도구 없이 한 번에 쓰기 (writer.py --once)
- steer       이어붙이기 목표값 조종 (MarS 계열, 여섯 번째 등록의 GPT 목표 응답)
- render      같은 GPT 목표를 단순 확률 렌더러가 숫자로 (LLM 은 목표만): 칸마다 level 로 가는 표류 + 창고 1초 변화 표본(range 목표로 크기 조절),
              스프레드·잔량·체결량은 목표 × 창고 보통 값 × 로그정규 잡음, 매도 비율은 목표(없으면 0.5)
- qr_llm      큐 반응형 + LLM 이 칸마다 정한 매개변수 (mo_bid·mo_ask·liquidity·activity), 체결량 기록판 (qr.simulate 를 그대로 옮기고 시장가를 센다)
평가지표:
- 요청 달성: 세 작성자 기준표 평균 (writer.requests)
- 시장다움 성질 (시나리오와 무관하게 실제 시장이 지키는 관계): 1초 중간가 변화 lag-1 상관, 10초 칸 체결 흐름과 가격 방향 일치,
  10초 칸 체결량과 |움직임| 의 상관, 초마다 잔량과 스프레드의 상관, 1초 변화의 첨도, 가격이 바뀐 초 비율
- 판별기: 위 성질을 특징으로 진짜 1분 (창고) 대 생성 1분 로지스틱 회귀, 5겹 교차검증 AUC (0.5 = 구분 못 함)
- 희귀도: 창고 실제 1분 중 그 요청 패널 기준표 만족 비율 (낮을수록 희귀). 중앙값으로 흔함/희귀 나눔

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.writer_eval qrllm --workers 12
    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.writer_eval score
"""
from __future__ import annotations

import argparse
import json
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from functools import lru_cache

import numpy as np
import pandas as pd
from scipy.stats import kurtosis
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import cross_val_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from . import call
from . import config as C
from . import control as K
from . import heldout as H
from . import qr as Q
from . import steer as S
from . import windows as W
from . import writer as X
from .grid import load, units

OUT = C.REPORT / "writer"
QR_KNOBS = ("mo_bid", "mo_ask", "liquidity", "activity")


# ---------- render: LLM 목표 → 단순 확률 렌더러
def render(s, targets, rng):
    lib, d1, _ = X.library(s.symbol)
    unit, u = units()[s.symbol], K.ref(s.symbol)
    g = load(s.symbol, s.date)
    bid0, ask0 = float(g["bid_px"][s.t0, 0]), float(g["ask_px"][s.t0, 0])
    m0, mid = (bid0 + ask0) / 2, (bid0 + ask0) / 2
    signed = np.diff(np.concatenate([[0], np.cumsum(rng.choice(d1, 10000) * rng.choice([-1, 1], 10000))]))
    rows = {k: [] for k in W.KEYS}
    for tg in targets:
        scale = 1.0 if tg.get("range") is None else tg["range"] / 1.3
        need = 0.0 if tg.get("level") is None else (tg["level"] * u["move"] - (mid - m0)) / 10
        sp_t = (tg.get("spread") or 1.0) * u["spread"]
        dep_t = (tg.get("depth") or 1.0) * u["depth"]
        vol_t = (tg.get("vol") or 1.0) * u["vol"] / 10
        ss = 0.5 if tg.get("sellshare") is None else tg["sellshare"]
        for _ in range(10):
            mid = mid + np.round((need + scale * rng.choice(signed)) * 2) / 2
            sp = max(1, int(round(sp_t * rng.lognormal(0, 0.3))))
            bid = np.floor(mid - sp / 2)
            ask = bid + sp
            mid = (bid + ask) / 2
            dep = dep_t * rng.lognormal(0, 0.3)
            vol = vol_t * rng.exponential(1)
            rows["bid_px"].append(bid - np.arange(5))
            rows["ask_px"].append(ask + np.arange(5))
            rows["bid_q"].append(np.full(5, dep / 10))
            rows["ask_q"].append(np.full(5, dep / 10))
            rows["sell"].append(vol * ss)
            rows["buy"].append(vol * (1 - ss))
    return {k: np.array(v) for k, v in rows.items()}


# ---------- qr_llm: 큐 반응형 + LLM 매개변수 (체결량 기록판)
def qr_with_trades(m, book, seconds, knobs, rng):
    """qr.simulate 와 같은 사건 규칙. 다른 점: 초마다 시장가 체결량(매수 = ask 쪽을 먹음, 매도 = bid 쪽을 먹음)을 센다."""
    knobs = Q.expand(knobs)
    SIDES = ("bid", "ask")
    px = {s: [p for p, _ in book[s]] for s in SIDES}
    qs = {s: [float(v) for _, v in book[s]] for s in SIDES}
    edges = Q.EDGES * m["unit"]
    sgn = {"bid": -1, "ask": 1}
    out, t, nxt, traded = [], 0.0, 1.0, {"buy": 0.0, "sell": 0.0}

    def refill(s):
        while len(px[s]) < Q.LV:
            px[s].append(px[s][-1] + sgn[s] * max(1, int(m["gap"][s][rng.integers(len(m["gap"][s]))])))
            qs[s].append(float(m["deep"][s][rng.integers(len(m["deep"][s]))]))

    def drop(s, i):
        old = px[s][0]
        del px[s][i], qs[s][i]
        refill(s)
        if i == 0 and rng.random() < m["theta"][SIDES.index(s)]:
            pool = m["size"][f"imp|{s}"]
            px[s].insert(0, old)
            qs[s].insert(0, max(float(pool[rng.integers(len(pool))][1]), 1.0))
            del px[s][Q.LV:], qs[s][Q.LV:]

    while True:
        events, rates = [], []
        spread = px["ask"][0] - px["bid"][0]
        for s in SIDES:
            for i in range(Q.LV):
                b = int(np.searchsorted(edges, qs[s][i], side="right"))
                events.append(("add", s, i)); rates.append(m["rate"][f"add|{s}|{i}"][b] * knobs.get(f"add_{s}", 1))
                events.append(("cancel", s, i)); rates.append(m["rate"][f"cancel|{s}|{i}"][b] * knobs.get(f"cancel_{s}", 1))
            b0 = int(np.searchsorted(edges, qs[s][0], side="right"))
            events.append(("mo", s, 0)); rates.append(m["rate"][f"mo|{s}|0"][b0] * knobs.get(f"mo_{s}", 1))
            gaps_open = [k for k in range(Q.LV - 1) if abs(px[s][k + 1] - px[s][k]) > 1]
            if gaps_open:
                events.append(("ins", s, gaps_open)); rates.append(m["ins_rate"][SIDES.index(s)] * len(gaps_open) * knobs.get(f"add_{s}", 1))
            if spread > 1:
                sb = int(np.searchsorted(Q.SP_EDGES, spread, side="right"))
                events.append(("imp", s, 0)); rates.append(m["imp_rate"][SIDES.index(s)][sb] * m.get("imp_scale", 1) * knobs.get(f"imp_{s}", 1))
        total = sum(rates)
        t += rng.exponential(1 / total)
        while t >= nxt and len(out) < seconds:
            out.append(({s: (list(px[s]), list(qs[s])) for s in SIDES}, dict(traded)))
            traded = {"buy": 0.0, "sell": 0.0}
            nxt += 1
        if len(out) >= seconds:
            return out
        kind, s, i = events[rng.choice(len(events), p=np.array(rates) / total)]
        if kind == "ins":
            k = i[rng.integers(len(i))]
            lo_p, hi_p = sorted((px[s][k], px[s][k + 1]))
            pool = m["size"][f"ins|{s}"]
            px[s].insert(k + 1, int(rng.integers(lo_p + 1, hi_p)))
            qs[s].insert(k + 1, max(float(pool[rng.integers(len(pool))]), 1.0))
            del px[s][Q.LV:], qs[s][Q.LV:]
            continue
        if kind == "imp":
            off, size = m["size"][f"imp|{s}"][rng.integers(len(m["size"][f"imp|{s}"]))]
            off = int(min(max(off, 1), spread - 1))
            px[s].insert(0, px[s][0] - sgn[s] * off)
            qs[s].insert(0, max(size, 1.0))
            del px[s][Q.LV:], qs[s][Q.LV:]
            continue
        if kind == "cancel":
            b = int(np.searchsorted(edges, qs[s][i], side="right"))
            pool = m["size"][f"cancel|{s}|{i}|{b}"]
            qs[s][i] -= qs[s][i] * float(pool[rng.integers(len(pool))]) if len(pool) else qs[s][i]
            if qs[s][i] < 0.5:
                drop(s, i)
            continue
        pool = m["size"][f"{kind}|{s}|{i}"]
        size = float(pool[rng.integers(len(pool))])
        if kind == "add":
            qs[s][i] += size
        else:
            traded["sell" if s == "bid" else "buy"] += size
            while size > 0:
                take = min(size, qs[s][0])
                qs[s][0] -= take
                size -= take
                if qs[s][0] <= 0:
                    drop(s, 0)


def qr_llm_path(s, plan, rng):
    m = Q.model(s.symbol)
    book = Q.start_book(s.symbol, s.date, s.t0)
    rows = {k: [] for k in W.KEYS}
    for seg in plan:
        knobs = {k: float(np.clip(seg.get(k) if seg.get(k) is not None else 1.0, 0.2, 5)) for k in QR_KNOBS}
        out = qr_with_trades(m, book, 10, knobs, rng)
        for st, tr in out:
            rows["bid_px"].append(st["bid"][0]); rows["bid_q"].append(st["bid"][1])
            rows["ask_px"].append(st["ask"][0]); rows["ask_q"].append(st["ask"][1])
            rows["buy"].append(tr["buy"]); rows["sell"].append(tr["sell"])
        last = out[-1][0]
        book = {side: [[p, q] for p, q in zip(*last[side])] for side in ("bid", "ask")}
    return {k: np.array(v, float) for k, v in rows.items()}


QR_TEXT = """A queue-reactive order book simulator will produce one minute of {symbol}'s limit order book as six 10-second segments, starting from the current book.
For each segment, set four multipliers (1 = typical, between 0.2 and 5):
- mo_bid: rate of market sell orders hitting the bid (more selling pressure, price tends to fall)
- mo_ask: rate of market buy orders lifting the ask (more buying pressure, price tends to rise)
- liquidity: supply of limit orders (higher = thicker book, tighter spread)
- activity: overall event rate (higher = busier, more volume and movement)

Scenario request: "{text}"

Return "segments": six objects, one per 10-second segment in order, each with mo_bid, mo_ask, liquidity and activity."""
QR_SEG = {"type": "object", "properties": {k: {"type": "number"} for k in QR_KNOBS}, "required": list(QR_KNOBS), "additionalProperties": False}
QR_SCHEMA = {"type": "object", "properties": {"segments": {"type": "array", "items": QR_SEG}}, "required": ["segments"], "additionalProperties": False}
QR_LOG = C.DATA / "writer" / "qr_llm_raw.jsonl"


def qrllm(workers):
    reqs = X.requests()
    call.SYSTEM = K.SYSTEM
    have = {}
    if QR_LOG.exists():
        have = {json.loads(l)["key"]: json.loads(l) for l in QR_LOG.read_text().splitlines() if json.loads(l)["response"]}

    def one(job):
        sym, (sid, text, _) = job
        key = f"qrllm|gpt|{sym}|{sid}"
        r = have.get(key) or call.generate(key, "gpt", QR_TEXT.format(symbol=sym, text=text), QR_LOG, QR_SCHEMA)
        print(key, round(r["seconds"], 1), flush=True)

    with ThreadPoolExecutor(workers) as pool:
        list(pool.map(one, [(sym, sc) for sc in reqs for sym in X.SYMS]))


def qr_plans():
    out = {}
    for l in QR_LOG.read_text().splitlines():
        r = json.loads(l)
        if r["response"]:
            seg = json.loads(r["response"])["segments"][:6]
            out[r["key"]] = seg + [seg[-1]] * (6 - len(seg))
    return out


# ---------- 시장다움 성질
def facts(p, u):
    """p = 채점용 경로 (mid 61, spread·depth·buy·sell 60)."""
    d = np.diff(p["mid"])
    seg = range(0, 60, 10)
    flow = np.array([p["buy"][a:a + 10].sum() - p["sell"][a:a + 10].sum() for a in seg])
    mv = np.array([p["mid"][a + 10] - p["mid"][a] for a in seg])
    vol = np.array([p["buy"][a:a + 10].sum() + p["sell"][a:a + 10].sum() for a in seg])
    c = lambda a, b: float(np.corrcoef(a, b)[0, 1]) if np.std(a) > 0 and np.std(b) > 0 else 0.0
    nz = mv != 0
    return {"lag1": c(d[:-1], d[1:]), "agree": float(np.mean(np.sign(flow[nz]) == np.sign(mv[nz]))) if nz.any() else 0.5,
            "vol_move": c(vol, np.abs(mv)), "depth_spread": c(p["depth"], p["spread"]),
            "kurt": float(kurtosis(d)) if np.std(d) > 0 else 0.0, "changes": float(np.mean(d != 0)),
            "d1_rel": float(np.median(np.abs(d)) / u["spread"])}


FEATS = ("lag1", "agree", "vol_move", "depth_spread", "kurt", "changes")


@lru_cache(maxsize=None)
def real_minutes(symbol, step=60):
    """창고 칸 안 실제 1분 (60초 간격). (시작 Start, 채점용 경로)."""
    out = []
    for date in C.LIBRARY:
        g = load(symbol, date)
        for slot, (lo, hi) in enumerate(C.SLOTS):
            for t in range(W.second(lo) + C.PAST_S, W.second(hi) - 61, step):
                s = W.Start(symbol, date, slot, t)
                out.append((s, H.frame(s, {k: g[k][t + 1:t + 61] for k in W.KEYS})))
    return out


def rarity_job(a):
    sid, checks, sym = a
    u = H.ref(sym)
    return sid, sym, np.mean([np.mean([H.satisfied(p, checks[w], u, False) for w in ("gemma", "gpt", "claude")]) for _, p in real_minutes(sym)])


# ---------- 채점
def score_job(a):
    kind, s, i, (sid, text, checks), plan, n = a
    u = H.ref(s.symbol)
    ps = []
    for j in range(n):
        rng = np.random.default_rng([C.SEED, 91, i, C.SYMBOLS.index(s.symbol), s.t0, j])
        if kind in ("writer", "once"):
            ps.append(X.to_frame(s, plan)[0])
        elif kind == "steer":
            ps.append(H.frame(s, S.generate(s, plan, rng)))
        elif kind == "render":
            ps.append(H.frame(s, render(s, plan, rng)))
        else:
            ps.append(H.frame(s, qr_llm_path(s, plan, rng)))
    rows = []
    for p in ps:
        row = {"kind": kind, "request": sid, "symbol": s.symbol, "t0": s.t0}
        for w in ("gemma", "gpt", "claude"):
            row[w] = H.satisfied(p, checks[w], u, False)
        row["panel"] = np.mean([row[w] for w in ("gemma", "gpt", "claude")])
        row.update(facts(p, u))
        rows.append(row)
    return rows


def score():
    reqs = X.requests()
    old = H.raw()
    eps = {}
    for name, kind in (("episodes_gpt.jsonl", "writer"), ("episodes_once_gpt.jsonl", "once")):
        f = OUT / name
        if f.exists():
            for line in f.read_text().splitlines():
                e = json.loads(line)
                eps[(kind, e["request"], e["symbol"], e["t0"])] = e["path"]
    qp = qr_plans() if QR_LOG.exists() else {}
    jobs = []
    for i, sc in enumerate(reqs):
        for sym in X.SYMS:
            r = old.get(f"gpt|{sym}|{sc[0]}|steer")
            tg = S.parse(r["response"])[0] if r is not None else None
            for s in X.starts(sym):
                for kind in ("writer", "once"):
                    if (kind, sc[0], sym, s.t0) in eps:
                        jobs.append((kind, s, i, sc, eps[(kind, sc[0], sym, s.t0)], 1))
                if tg is not None:
                    jobs += [("steer", s, i, sc, tg, 4), ("render", s, i, sc, tg, 4)]
                if f"qrllm|gpt|{sym}|{sc[0]}" in qp:
                    jobs.append(("qr_llm", s, i, sc, qp[f"qrllm|gpt|{sym}|{sc[0]}"], 4))
    with ProcessPoolExecutor(48) as pool:
        d = pd.DataFrame([r for res in pool.map(score_job, jobs, chunksize=2) for r in res])
        rare = pd.DataFrame(list(pool.map(rarity_job, [(sid, checks, sym) for sid, _, checks in reqs for sym in X.SYMS])),
                            columns=["request", "symbol", "real_rate"])
    real = pd.DataFrame([{"kind": "real", "symbol": sym, **facts(p, H.ref(sym))} for sym in X.SYMS for _, p in real_minutes(sym)])
    d = d.merge(rare, on=["request", "symbol"])
    d["rare"] = d["real_rate"] <= rare["real_rate"].median()
    OUT.mkdir(parents=True, exist_ok=True)
    d.to_csv(OUT / "eval_runs.csv", index=False)
    rare.to_csv(OUT / "rarity.csv", index=False)
    # 판별기: 진짜 1분 대 각 방법, 특징 FEATS, 종목 더미 포함, 5겹 AUC
    auc = {}
    for kind, g in d.groupby("kind"):
        x = pd.concat([real.assign(y=0), g.assign(y=1)])[list(FEATS) + ["symbol", "y"]]
        X_ = np.column_stack([x[list(FEATS)].fillna(0).to_numpy(), (x["symbol"] == "NVDA").to_numpy(float)])
        clf = make_pipeline(StandardScaler(), LogisticRegression(max_iter=2000, class_weight="balanced"))
        auc[kind] = cross_val_score(clf, X_, x["y"].to_numpy(), cv=5, scoring="roc_auc").mean()
    summ = d.groupby("kind").agg(paths=("panel", "size"), panel=("panel", "mean"), gemma=("gemma", "mean"), gpt=("gpt", "mean"),
                                 claude=("claude", "mean"), **{f: (f, "mean") for f in FEATS})
    summ = summ.join(d[d.rare].groupby("kind")["panel"].mean().rename("panel_rare")).join(d[~d.rare].groupby("kind")["panel"].mean().rename("panel_common"))
    summ["auc"] = pd.Series(auc)
    summ = pd.concat([summ, real[list(FEATS)].mean().to_frame("real").T])
    summ.to_csv(OUT / "eval_summary.csv")
    print(summ.round(3).to_string())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("what", choices=("qrllm", "score"))
    parser.add_argument("--workers", type=int, default=12)
    a = parser.parse_args()
    qrllm(a.workers) if a.what == "qrllm" else score()


if __name__ == "__main__":
    main()
