"""뼈대 + 채우기 (발굴 구간 탐색). 에이전트 작성자 경로에서 10초 칸마다 뼈대만 뽑고, 초 단위는 다른 생성기가 채운다.

뼈대 = 칸 끝 가격 위치 (시작 대비, 보통 10초 움직임 단위), 평균 스프레드, 잔량 중앙값, 체결량, 매도 비율 (steer.TARGETS 와 같은 단위).
채우기:
- qr_fill     큐 반응형 (체결량 기록판 writer_eval.qr_with_trades). 칸마다 매개변수(mo_bid·mo_ask·liquidity·activity, 0.25~4 로그 균등)
              를 바꾼 후보 N_CAND 개 + 기본값 1개를 지금 상태에서 10초 돌리고, steer.cost 가 가장 작은 후보로 이어간다.
- stitch_fill 이어붙이기 생성기 (steer.generate) 에 같은 뼈대를 목표로.
LLM 호출 없음 (이미 있는 작성자 경로를 쓴다).

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.skeleton dev
"""
from __future__ import annotations

import json
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import StratifiedKFold, cross_val_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from . import config as C
from . import control as K
from . import heldout as H
from . import qr as Q
from . import steer as S
from . import windows as W
from . import writer as X
from . import writer_eval as E

N_CAND = 30
KNOBS = ("mo_bid", "mo_ask", "liquidity", "activity")
OUT = C.REPORT / "skeleton"


def skeleton(s, p):
    """작성자 채점용 경로 → 칸별 목표 (steer.TARGETS 단위)."""
    u = K.ref(s.symbol)
    m0 = p["mid"][0]
    out = []
    for a in range(0, 60, 10):
        b = a + 10
        buy, sell = p["buy"][a:b].sum(), p["sell"][a:b].sum()
        out.append({"level": (p["mid"][b] - m0) / u["move"], "range": None,
                    "spread": p["spread"][a:b].mean() / u["spread"], "depth": float(np.median(p["depth"][a:b])) / u["depth"],
                    "vol": (buy + sell) / u["vol"], "sellshare": sell / (buy + sell) if buy + sell > 0 else 0.5})
    return out


def piece_stats(rows, mid0, u):
    """10초 후보 → steer.pieces 와 같은 통계 (move, range, spread, depth, vol, sellshare)."""
    mid = np.array([(b[0][0] + a[0][0]) / 2 for b, a in ((st["bid"], st["ask"]) for st, _ in rows)])
    path = np.concatenate([[mid0], mid])
    sp = np.array([st["ask"][0][0] - st["bid"][0][0] for st, _ in rows], float)
    dep = np.array([sum(st["bid"][1]) + sum(st["ask"][1]) for st, _ in rows])
    buy, sell = sum(tr["buy"] for _, tr in rows), sum(tr["sell"] for _, tr in rows)
    tot = buy + sell
    return np.array([(path[-1] - path[0]) / u["move"], (path.max() - path.min()) / u["move"], sp.mean() / u["spread"],
                     np.median(dep) / u["depth"], tot / u["vol"], sell / tot if tot > 0 else 0.5])


def qr_fill(s, targets, rng):
    m, u = Q.model(s.symbol), K.ref(s.symbol)
    book = Q.start_book(s.symbol, s.date, s.t0)
    m0 = (book["bid"][0][0] + book["ask"][0][0]) / 2
    rows = {k: [] for k in W.KEYS}
    for tg in targets:
        mid0 = (book["bid"][0][0] + book["ask"][0][0]) / 2
        level = (mid0 - m0) / u["move"]
        cands = [{}] + [{k: float(np.exp(rng.uniform(np.log(0.25), np.log(4)))) for k in KNOBS} for _ in range(N_CAND)]
        sims = [E.qr_with_trades(m, book, 10, kn, rng) for kn in cands]
        cost = [S.cost(piece_stats(sim, mid0, u)[None, :], tg, level)[0] for sim in sims]
        best = sims[int(np.argmin(cost))]
        for st, tr in best:
            rows["bid_px"].append(st["bid"][0]); rows["bid_q"].append(st["bid"][1])
            rows["ask_px"].append(st["ask"][0]); rows["ask_q"].append(st["ask"][1])
            rows["buy"].append(tr["buy"]); rows["sell"].append(tr["sell"])
        last = best[-1][0]
        book = {side: [[p, q] for p, q in zip(*last[side])] for side in ("bid", "ask")}
    return {k: np.array(v, float) for k, v in rows.items()}


def job(a):
    s, i, (sid, text, checks), path = a
    u = H.ref(s.symbol)
    wp = X.to_frame(s, path)[0]
    tg = skeleton(s, wp)
    rows = []
    for kind in ("writer", "qr_fill", "stitch_fill"):
        for j in range(1 if kind == "writer" else 2):
            rng = np.random.default_rng([C.SEED, 93, i, C.SYMBOLS.index(s.symbol), s.t0, j])
            p = wp if kind == "writer" else H.frame(s, qr_fill(s, tg, rng) if kind == "qr_fill" else S.generate(s, tg, rng))
            row = {"kind": kind, "request": sid, "symbol": s.symbol, "t0": s.t0}
            for w in checks:
                row[w] = H.satisfied(p, checks[w], u, False)
            row["panel"] = np.mean([row[w] for w in checks])
            row.update(E.facts(p, u))
            rows.append(row)
    return rows


def auc(d, real):
    out = {}
    for kind, g in d.groupby("kind"):
        x = pd.concat([real.assign(y=0), g.assign(y=1)], ignore_index=True)
        Xf = np.column_stack([x[list(E.FEATS)].fillna(0).to_numpy()] + [(x["symbol"] == sym).to_numpy(float) for sym in sorted(x["symbol"].unique())])
        clf = make_pipeline(StandardScaler(), LogisticRegression(max_iter=3000, class_weight="balanced"))
        out[kind] = cross_val_score(clf, Xf, x["y"].to_numpy(), cv=StratifiedKFold(5, shuffle=True, random_state=0), scoring="roc_auc").mean()
    return pd.Series(out)


def dev():
    reqs = X.requests()
    eps = {}
    for line in (X.OUT / "episodes_gpt.jsonl").read_text().splitlines():
        e = json.loads(line)
        eps[(e["request"], e["symbol"], e["t0"])] = e["path"]
    jobs = [(s, i, sc, eps[(sc[0], sym, s.t0)]) for i, sc in enumerate(reqs) for sym in X.SYMS for s in X.starts(sym)
            if eps.get((sc[0], sym, s.t0))]
    with ProcessPoolExecutor(48) as pool:
        d = pd.DataFrame([r for res in pool.map(job, jobs, chunksize=1) for r in res])
    real = pd.DataFrame([{"symbol": sym, **E.facts(p, H.ref(sym))} for sym in X.SYMS for _, p in E.real_minutes(sym)])
    rare = pd.read_csv(X.OUT / "rarity.csv")
    d = d.merge(rare, on=["request", "symbol"])
    d["rare"] = d["real_rate"] <= rare["real_rate"].median()
    OUT.mkdir(parents=True, exist_ok=True)
    d.to_csv(OUT / "skeleton_dev_runs.csv", index=False)
    summ = d.groupby("kind").agg(paths=("panel", "size"), panel=("panel", "mean"), **{f: (f, "mean") for f in E.FEATS})
    summ = summ.join(d[d.rare].groupby("kind")["panel"].mean().rename("panel_rare"))
    summ["auc"] = auc(d, real)
    summ = pd.concat([summ, real[list(E.FEATS)].mean().to_frame("real").T])
    summ.to_csv(OUT / "skeleton_dev_summary.csv")
    print(summ.round(3).to_string())


if __name__ == "__main__":
    {"dev": dev}[sys.argv[1]]()
