"""작성자 경로에 초 단위 질감 입히기 (발굴 구간 탐색). LLM 호출 없음.

LLM 작성자 경로는 체결량·잔량이 너무 매끈했다 (체결 없는 초 2~3% 대 실제 52%). 가격·스프레드와 10초 칸별 체결 총량(매수·매도 따로)·
잔량 수준은 LLM 것을 그대로 두고, 초 단위 배분만 실제 시장 패턴으로 바꾼다:
- 칸마다 창고(같은 종목)의 실제 10초 구간 중 체결 총량이 가장 비슷한 K 개에서 하나를 무작위로 고른다.
- 체결량: 그 구간의 초별 매수·매도 비율로 LLM 총량을 나눈다. 단, 실제 구간 초들을 |중간가 변화| 순위로, LLM 초들도 |중간가 변화|
  순위로 줄 세워 같은 순위끼리 짝짓는다 (움직임이 큰 초에 거래가 몰리는 관계를 살림).
- 잔량: LLM 잔량 × (실제 구간 잔량 / 그 구간 잔량 중앙값), 같은 순위 짝으로.
평가는 writer2 와 같다 (패널, 보여준 특징 FEATS, 보여주지 않은 특징 HELD_FEATS, 섞은 5겹 판별기).

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.texture dev
"""
from __future__ import annotations

import json
import sys
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache

import numpy as np
import pandas as pd

from . import config as C
from . import heldout as H
from . import steer as S
from . import windows as W
from . import writer as X
from . import writer2 as Z
from . import writer_eval as E
from .grid import load

K_NEAR = 50
OUT = C.REPORT / "texture"


@lru_cache(maxsize=None)
def windows10(symbol):
    """창고 칸 안 겹치지 않는 실제 10초: 초별 매수·매도·잔량·|중간가 변화|, 그리고 체결 총량."""
    out = []
    for date in C.LIBRARY:
        g = load(symbol, date)
        mid = (g["bid_px"][:, 0] + g["ask_px"][:, 0]) / 2
        dep = g["bid_q"].sum(1) + g["ask_q"].sum(1)
        for lo, hi in C.SLOTS:
            for t in range(W.second(lo), W.second(hi) - 11, 10):
                sl = slice(t + 1, t + 11)
                sp = (g["ask_px"][sl, 0] - g["bid_px"][sl, 0]).astype(float)
                out.append((g["buy"][sl], g["sell"][sl], dep[sl], np.abs(mid[t + 1:t + 11] - mid[t:t + 10]), sp,
                            mid[t + 1:t + 11] - mid[t:t + 10]))
    tot = np.array([w[0].sum() + w[1].sum() for w in out])
    key = np.array([[np.log1p(w[0].sum() + w[1].sum()), w[5].sum(), np.cumsum(w[5]).max() - min(0, np.cumsum(w[5]).min())] for w in out])
    return out, tot, key


VERSION = 3   # 1: 매수·매도 따로 나눔, LLM 잔량에 흔들림 곱함, 스프레드 그대로 / 2: 합친 거래량 패턴, 칸 수준 잔량, 스프레드 흔들림
#              3: 2 + 가격 질감 (칸 끝점은 LLM, 칸 안 1초 변화는 체결량·움직임·출렁임이 비슷한 실제 10초에서, 끝점 보정) + 잔량 경계 잇기


def apply(s, p, rng):
    """채점용 경로 p (writer.to_frame) 의 체결량·잔량 초 배분을 실제 패턴으로."""
    wins, tot, key = windows10(s.symbol)
    q = {k: np.array(v, float).copy() for k, v in p.items()}
    dmid = np.abs(np.diff(p["mid"]))
    prev_dev = None
    for a in range(0, 60, 10):
        sl = slice(a, a + 10)
        target = p["buy"][sl].sum() + p["sell"][sl].sum()
        if VERSION >= 3:
            seg = p["mid"][a:a + 11]
            want = np.array([np.log1p(target), seg[-1] - seg[0], seg.max() - seg.min()])
            sc = key.std(0) + 1e-9
            near = np.argsort((((key - want) / sc) ** 2).sum(1), kind="stable")[:K_NEAR]
        else:
            near = np.argsort(np.abs(np.log1p(tot) - np.log1p(target)), kind="stable")[:K_NEAR]
        b, se, dep, dm, sp, dmid_real = wins[near[rng.integers(len(near))]]
        order_real = np.lexsort((rng.random(10), dm))          # 실제 초를 |변화| 순 (같으면 무작위)
        order_llm = np.lexsort((rng.random(10), dmid[sl]))
        pair = np.empty(10, int)
        pair[order_llm] = order_real                              # LLM 초 i ← 같은 순위의 실제 초
        if VERSION == 1:
            for side, real in (("buy", b), ("sell", se)):
                total = p[side][sl].sum()
                w = real[pair]
                q[side][sl] = total * w / w.sum() if w.sum() > 0 else total / 10
            q["depth"][sl] = p["depth"][sl] * dep[pair] / np.median(dep)
        else:
            w = (b + se)[pair]
            w = w / w.sum() if w.sum() > 0 else np.full(10, 0.1)
            for side in ("buy", "sell"):
                q[side][sl] = p[side][sl].sum() * w
            dev_ = np.log(dep[pair] / np.median(dep))
            if VERSION >= 3:                                   # 실제 구간을 시간 순서 그대로 쓴다 (가격 질감과 같은 초)
                dev_ = np.log(dep / np.median(dep))
                if prev_dev is not None:                       # 경계에서 이어지게: 첫 초 편차를 앞 칸 마지막 편차로 옮김
                    dev_ = dev_ - dev_[0] + prev_dev
                prev_dev = dev_[-1]
            q["depth"][sl] = np.median(p["depth"][sl]) * np.exp(dev_)
            rel = (sp if VERSION >= 3 else sp[pair]) / sp.mean()
            q["spread"][sl] = np.maximum(1, np.round(p["spread"][sl].mean() * rel))
            if VERSION >= 3:
                w = (b + se) / (b + se).sum() if (b + se).sum() > 0 else np.full(10, 0.1)
                for side in ("buy", "sell"):
                    q[side][sl] = p[side][sl].sum() * w
                need = (q["mid"][a + 10] - q["mid"][a]) - dmid_real.sum()        # 끝점이 LLM 과 같도록 보정
                steps = dmid_real + need / 10
                steps = np.round(steps * 2) / 2
                steps[-1] += (q["mid"][a + 10] - q["mid"][a]) - steps.sum()
                q["mid"][a + 1:a + 11] = q["mid"][a] + np.cumsum(steps)
    q["imb"] = p["imb"]
    return q


def job(a):
    s, i, (sid, text, checks), path, kind = a
    u = H.ref(s.symbol)
    base = X.to_frame(s, path)[0]
    rows = []
    for j in range(1 if kind == "writer" else 2):
        rng = np.random.default_rng([C.SEED, 94, i, C.SYMBOLS.index(s.symbol), s.t0, j])
        p = base if kind == "writer" else apply(s, base, rng)
        row = {"kind": kind, "request": sid, "symbol": s.symbol, "t0": s.t0}
        for w in checks:
            row[w] = H.satisfied(p, checks[w], u, False)
        row["panel"] = np.mean([row[w] for w in checks])
        row.update(E.facts(p, u))
        row.update(Z.held(p))
        rows.append(row)
    return rows


def dev():
    reqs = X.requests()
    eps = {}
    for line in (X.OUT / "episodes_gpt.jsonl").read_text().splitlines():
        e = json.loads(line)
        eps[(e["request"], e["symbol"], e["t0"])] = e["path"]
    jobs = []
    for i, sc in enumerate(reqs):
        for sym in X.SYMS:
            for s in X.starts(sym):
                if eps.get((sc[0], sym, s.t0)):
                    jobs += [(s, i, sc, eps[(sc[0], sym, s.t0)], k) for k in ("writer", "writer_texture")]
    with ProcessPoolExecutor(48) as pool:
        d = pd.DataFrame([r for res in pool.map(job, jobs, chunksize=2) for r in res])
    steer = pd.read_csv(Z.OUT / "writer2_runs.csv")
    d = pd.concat([d, steer[steer.kind == "steer"].drop(columns=["real_rate", "rare"], errors="ignore")], ignore_index=True)
    real = pd.DataFrame([{"symbol": sym, **E.facts(p, H.ref(sym)), **Z.held(p)} for sym in X.SYMS for _, p in E.real_minutes(sym)])
    rare = pd.read_csv(X.OUT / "rarity.csv")
    d = d.merge(rare, on=["request", "symbol"])
    d["rare"] = d["real_rate"] <= rare["real_rate"].median()
    OUT.mkdir(parents=True, exist_ok=True)
    d.to_csv(OUT / "texture_dev_runs.csv", index=False)
    feats = E.FEATS + Z.HELD_FEATS
    summ = d.groupby("kind").agg(paths=("panel", "size"), panel=("panel", "mean"), **{f: (f, "mean") for f in feats})
    summ = summ.join(d[d.rare].groupby("kind")["panel"].mean().rename("panel_rare"))
    summ["auc_shown"] = Z.auc(d, real, E.FEATS)
    summ["auc_held"] = Z.auc(d, real, Z.HELD_FEATS)
    summ["auc_all"] = Z.auc(d, real, feats)
    summ = pd.concat([summ, real[list(feats)].mean().to_frame("real").T])
    summ.to_csv(OUT / "texture_dev_summary.csv")
    print(summ.round(3).to_string())


if __name__ == "__main__":
    {"dev": dev}[sys.argv[1]]()
