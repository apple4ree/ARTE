"""채널별 질감 + 초별 매수·매도 나눔 (발굴 구간 탐색). texture2.py 는 열두 번째 등록 동결 파일이라 고치지 않는다.

열두 번째 등록에서 모든 질감은 초마다 매수·매도를 칸 총량 비율로 나눠, 연속 체결 초에서 우세 쪽이 바뀌지 않았다
(side_flip 0, 실제 0.44). 여기서는 체결 구간의 초별 매수 비율도 빌린다: 초 i 의 매수 비율 = sigmoid(logit(실제 비율 i) + c),
c 는 칸의 매수 총량이 LLM 것과 같아지도록 이분법으로 푼다. 난수를 더 쓰지 않으므로 나머지 채널은 v10 과 같다.
평가는 원 시계열 판별기 (seqdisc) 를 주로, 실제 = 개발 날짜 실제 1분 (창고가 아닌 날).

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.texture3 dev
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
from . import seqdisc as Q
from . import steer as S
from . import texture as T
from . import texture2 as T2
from . import writer as X
from . import windows as W
from . import writer3 as W3
from .grid import load

OUT = C.REPORT / "texture3"


def split(v, f, buy_total):
    """초별 체결량 v 를 매수·매도로: 매수 비율 sigmoid(logit(f) + c), 칸 매수 총량 = buy_total."""
    if v.sum() <= 0:
        return np.zeros(10), np.zeros(10)
    target = np.clip(buy_total / v.sum(), 0, 1)
    z = np.log(np.clip(f, 0.02, 0.98) / (1 - np.clip(f, 0.02, 0.98)))
    lo, hi = -30.0, 30.0
    for _ in range(60):
        c = (lo + hi) / 2
        if (v * (1 / (1 + np.exp(-(z + c))))).sum() / v.sum() < target:
            lo = c
        else:
            hi = c
    g = 1 / (1 + np.exp(-(z + (lo + hi) / 2)))
    buy = v * g
    buy *= buy_total / buy.sum() if buy.sum() > 0 else 0
    return buy, v - buy


@lru_cache(maxsize=None)
def imb_windows(symbol):
    """texture2.windows10 과 같은 순서의 실제 10초 잔량 불균형 (5단계)."""
    out = []
    for date in C.LIBRARY:
        g = load(symbol, date)
        bq, aq = g["bid_q"].sum(1), g["ask_q"].sum(1)
        imb = (bq - aq) / np.maximum(bq + aq, 1e-9)
        for lo, hi in C.SLOTS:
            for t in range(W.second(lo), W.second(hi) - 11, 10):
                out.append(imb[t + 1:t + 11])
    return np.array(out)


def whole(x):
    """음 아닌 실수 → 정수, 합은 round(합) (큰 나머지 순으로 1씩)."""
    fl = np.floor(x)
    extra = int(round(x.sum() - fl.sum()))
    if extra > 0:
        fl[np.argsort(-(x - fl), kind="stable")[:extra]] += 1
    return fl


def apply8(s, p, rng, exact=False):
    """texture2.apply7(vol_key=(0,), couple=True) 와 같고, 매수·매도를 초별로 나누며, 잔량 불균형에도 질감을 입힌다
    (잔량과 같은 실제 구간의 불균형 흔들림을 LLM 칸 평균에 더함, [-1, 1] 로 자름).
    exact: 매수·매도를 실제 구간의 초별 매수·매도 그대로 따로 비율 조정 (한쪽만 체결된 초가 그대로 남음),
    체결량은 칸 총량을 지키며 정수로, 잔량도 정수로. 난수 순서는 같다."""
    imbs = imb_windows(s.symbol)
    wins, key = T2.windows6(s.symbol)
    q = {k: np.array(v, float).copy() for k, v in p.items()}
    prev_dev = None
    for a in range(0, 60, 10):
        sl = slice(a, a + 10)
        seg = p["mid"][a:a + 11]
        vol = p["buy"][sl] + p["sell"][sl]
        b, se, _, _, m_vol = wins[T2.near_pick(key[:, [0]], np.array([np.log1p(vol.sum())]), rng)]
        k = T2.near_pick(key[:, [1, 2, 4]], np.array([seg[-1] - seg[0], seg.max() - seg.min(), np.mean(np.diff(seg) != 0)]), rng)
        _, _, dep, sp, m = wins[k]
        q["imb"][sl] = np.clip(p["imb"][sl].mean() + imbs[k] - imbs[k].mean(), -1, 1)
        steps = np.diff(m)
        need = (seg[-1] - seg[0]) - steps.sum()
        moving = np.flatnonzero(steps != 0)
        at = moving if len(moving) else np.array([9])
        add = np.round(need / len(at) * 2) / 2
        steps[at] += add
        steps[at[-1]] += need - add * len(at)
        q["mid"][a + 1:a + 11] = q["mid"][a] + np.cumsum(steps)
        own = np.abs(np.diff(m_vol))
        theirs = np.lexsort((rng.random(10), own))            # apply7 과 같은 난수 순서 (대입문 오른쪽이 먼저)
        ours = np.lexsort((rng.random(10), np.abs(steps)))
        v, f = np.empty(10), np.empty(10)
        v[ours] = (b + se)[theirs]
        f[ours] = np.where(b + se > 0, b / np.maximum(b + se, 1e-9), 0.5)[theirs]
        v = vol.sum() * v / v.sum() if v.sum() > 0 else np.full(10, vol.sum() / 10)
        if exact:
            for side, real in (("buy", b), ("sell", se)):
                r = np.empty(10)
                r[ours] = real[theirs]
                total = p[side][sl].sum()
                r = r * total / r.sum() if r.sum() > 0 else np.where(np.arange(10) == np.argmax(v), total, 0.0)
                q[side][sl] = whole(r)
        else:
            q["buy"][sl], q["sell"][sl] = split(v, f, p["buy"][sl].sum())
        dev_ = np.log(dep / np.median(dep))
        if prev_dev is not None:
            dev_ = dev_ - dev_[0] + prev_dev
        prev_dev = dev_[-1]
        q["depth"][sl] = np.median(p["depth"][sl]) * np.exp(dev_)
        q["spread"][sl] = np.maximum(1, np.round(p["spread"][sl].mean() * sp / sp.mean()))
    if exact:
        q["depth"] = np.maximum(1, np.round(q["depth"]))
    return q


def job(a):
    kind, s, i, (sid, text, checks), path, j = a
    u = H.ref(s.symbol)
    rng = np.random.default_rng([C.SEED, 96, i, C.SYMBOLS.index(s.symbol), s.t0, j])
    if kind == "steer":
        p = H.frame(s, S.generate(s, path, rng))
    elif kind == "writer4_joint":
        rng = np.random.default_rng([C.SEED, 97, i, C.SYMBOLS.index(s.symbol), s.t0])
        p = apply_joint(s, X.to_frame(s, path)[0], rng, seam=True)
    elif kind in ("loop", "loop_side", "loop_whole", "writer4"):
        rng = np.random.default_rng([C.SEED, 97, i, C.SYMBOLS.index(s.symbol), s.t0])
        base = X.to_frame(s, path)[0]
        p = T2.apply7(s, base, rng, vol_key=(0,), couple=True) if kind == "loop" else apply8(s, base, rng, exact=kind != "loop_side")
    else:
        p = X.to_frame(s, path)[0]
        if kind == "texture":
            p = T.apply(s, p, rng)
        elif kind == "channel":
            p = T2.apply7(s, p, rng, vol_key=(0,), couple=True)
        elif kind == "channel_side":
            p = apply8(s, p, rng)
        elif kind == "channel_whole":
            p = apply8(s, p, rng, exact=True)
        elif kind == "joint":
            p = apply_joint(s, p, rng, seam=True)
    row = {"kind": kind, "request": sid, "symbol": s.symbol, "t0": s.t0, "j": j}
    for w in checks:
        row[f"full_{w}"] = float(H.satisfied(p, checks[w], u, False) == 1)
    row["panel"] = np.mean([H.satisfied(p, checks[w], u, False) for w in checks])
    return row, Q.seq(p, u), Q.content(p, u)


def real_both(symbol, dates):
    """실제 1분: (원 시계열, 내용) 쌍."""
    from . import windows as W_
    u = H.ref(symbol)
    out = []
    for date in dates:
        g = load(symbol, date)
        for slot, (lo, hi) in enumerate(C.SLOTS):
            for t in range(W_.second(lo) + C.PAST_S, W_.second(hi) - 61, 60):
                p = H.frame(W_.Start(symbol, date, slot, t), {k: g[k][t + 1:t + 61] for k in W_.KEYS})
                out.append((Q.seq(p, u), Q.content(p, u)))
    return out


def content_auc(gen, gen_sym, real, real_sym):
    """내용 판별기: 로그회귀, 섞은 5겹 교차검증 밖 AUC."""
    from sklearn.linear_model import LogisticRegression
    from sklearn.model_selection import StratifiedKFold, cross_val_predict
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    x = np.column_stack([np.nan_to_num(np.stack(list(real) + list(gen)))] +
                        [np.array([float(a == b) for a in list(real_sym) + list(gen_sym)]) for b in X.SYMS])
    y = np.r_[np.zeros(len(real)), np.ones(len(gen))]
    clf = make_pipeline(StandardScaler(), LogisticRegression(max_iter=3000, class_weight="balanced"))
    pr = cross_val_predict(clf, x, y, cv=StratifiedKFold(5, shuffle=True, random_state=0), method="predict_proba")[:, 1]
    return Q.auc(pr[len(real):], pr[:len(real)])


def dev():
    from .novel_test import held3
    reqs = X.requests()
    eps = {(e["request"], e["symbol"], e["t0"]): e["path"] for e in map(json.loads, (X.OUT / "episodes_gpt.jsonl").read_text().splitlines())}
    loop = {(e["request"], e["symbol"], e["t0"]): e["path"]
            for e in map(json.loads, (C.REPORT / "writer3" / "episodes_gpt_v10.jsonl").read_text().splitlines())}
    f4 = C.REPORT / "writer4" / "episodes_gpt.jsonl"
    w4 = {(e["request"], e["symbol"], e["t0"]): e["path"] for e in map(json.loads, f4.read_text().splitlines())} if f4.exists() else {}
    old = H.raw()
    jobs = []
    for i, sc in enumerate(reqs):
        for sym in X.SYMS:
            st = old.get(f"gpt|{sym}|{sc[0]}|steer")
            for s in X.starts(sym):
                if eps.get((sc[0], sym, s.t0)):
                    path = eps[(sc[0], sym, s.t0)]
                    jobs.append(("writer", s, i, sc, path, 0))
                    jobs += [(k, s, i, sc, path, j) for k in ("channel_whole", "joint") for j in range(2)]
                if loop.get((sc[0], sym, s.t0)):
                    jobs.append(("loop_whole", s, i, sc, loop[(sc[0], sym, s.t0)], 0))
                if w4.get((sc[0], sym, s.t0)):
                    jobs += [(k, s, i, sc, w4[(sc[0], sym, s.t0)], 0) for k in ("writer4", "writer4_joint")]
                if st is not None:
                    jobs += [("steer", s, i, sc, S.parse(st["response"])[0], j) for j in range(2)]
    from .novelty import history_counts
    with ProcessPoolExecutor(48) as pool:
        res = list(pool.map(job, jobs, chunksize=4))
        hist = list(pool.map(history_counts, [(sym, reqs) for sym in X.SYMS]))
        reals = list(pool.map(real_both, X.SYMS, [C.DEV] * len(X.SYMS)))
        lib = list(pool.map(real_both, X.SYMS, [C.LIBRARY] * len(X.SYMS)))
    d = pd.DataFrame([r for r, _, _ in res])
    seqs = [x for _, x, _ in res]
    cont = [c for _, _, c in res]
    real = [x for r in reals for x, _ in r]
    real_c = [c for r in reals for _, c in r]
    real_sym = [sym for sym, r in zip(X.SYMS, reals) for _ in r]
    # 실제 대 실제 바닥: 창고 날짜 실제 1분 (무작위 480개) 을 "생성" 으로
    pick = np.random.default_rng(0).choice(sum(len(r) for r in lib), 480, replace=False)
    lx = [x for r in lib for x, _ in r]
    lc = [c for r in lib for _, c in r]
    ls = [sym for sym, r in zip(X.SYMS, lib) for _ in r]
    d = pd.concat([d, pd.DataFrame({"kind": "real_library", "symbol": [ls[k] for k in pick]})], ignore_index=True)
    seqs += [lx[k] for k in pick]
    cont += [lc[k] for k in pick]
    counts = {(sym, sid, w): c for sym, _, o in hist for (sid, w), c in o.items()}
    writers = ("gemma", "gpt", "claude")
    g = d[d.kind != "real_library"]
    absent = {w: np.array([counts[(y, q, w)] == 0 for y, q in zip(g["symbol"], g["request"])]) for w in writers}
    strict = absent["gemma"] & absent["gpt"] & absent["claude"]
    out = d.groupby("kind")[["panel"]].mean()
    for kind in out.index.drop("real_library"):
        m = (g["kind"] == kind).to_numpy()
        out.loc[kind, "novel_one"] = np.mean([g.loc[m & absent[w], f"full_{w}"].mean() for w in writers])
        out.loc[kind, "novel_strict"] = g.loc[m & strict, [f"full_{w}" for w in writers]].prod(1).mean()
    for kind in out.index:
        idx = np.flatnonzero(d["kind"].to_numpy() == kind)
        sg, sr = Q.oof([seqs[k] for k in idx], d["symbol"].to_numpy()[idx], real, real_sym, X.SYMS)
        out.loc[kind, "auc_seq"] = Q.auc(sg, sr)
        out.loc[kind, "auc_local"] = Q.auc(*Q.oof_local([seqs[k] for k in idx], d["symbol"].to_numpy()[idx], real, real_sym, X.SYMS))
        out.loc[kind, "auc_content"] = content_auc([cont[k] for k in idx], d["symbol"].to_numpy()[idx], real_c, real_sym)
    flip = lambda x: held3({"mid": np.r_[0, np.cumsum(x[:, 0])], "spread": x[:, 1], "depth": np.exp(x[:, 2]), "imb": x[:, 5],
                            "buy": np.expm1(x[:, 3]), "sell": np.expm1(x[:, 4])})["side_flip"]
    out["side_flip"] = pd.Series({k: np.median([flip(seqs[i]) for i in np.flatnonzero(d["kind"].to_numpy() == k)]) for k in out.index})
    out.loc["real", "side_flip"] = np.median([flip(x) for x in real])
    def cv(x, which):
        v = np.abs(x[:, 0]) if which == "price" else np.expm1(x[:, 3]) + np.expm1(x[:, 4])
        b = v.reshape(6, 10).sum(1)
        return b.std() / (b.mean() + 1e-9)
    for which in ("price", "volume"):
        out[f"cv_{which}"] = pd.Series({k: np.median([cv(seqs[i], which) for i in np.flatnonzero(d["kind"].to_numpy() == k)]) for k in out.index.drop("real")})
        out.loc["real", f"cv_{which}"] = np.median([cv(x, which) for x in real])
    OUT.mkdir(parents=True, exist_ok=True)
    out.to_csv(OUT / "texture3_dev_summary.csv")
    print(out.round(3).to_string())



@lru_cache(maxsize=None)
def joint_windows(symbol):
    """창고 실제 10초: 모든 채널을 한 구간에서 (매수, 매도, 잔량, 스프레드, 중간가 11개, 불균형). 열쇠 = (log 체결량, 순움직임, 출렁임, 가격 바뀐 초 비율)."""
    wins, _ = T2.windows6(symbol)
    imbs = imb_windows(symbol)
    key = np.array([[np.log1p(b.sum() + s.sum()), m[-1] - m[0], m.max() - m.min(), np.mean(np.diff(m) != 0)] for b, s, _, _, m in wins])
    return wins, imbs, key


def apply_joint(s, p, rng, correct=True, seam=False, levels=True):
    """칸마다 실제 10초 하나에서 모든 채널을 함께 빌리고 (초 단위 채널 사이 결합 유지), 수준만 계획에 맞춘다:
    잔량 × (계획 중앙값 / 구간 중앙값), 매수·매도 × (계획 총량 / 구간 총량) 정수화, 스프레드 + (계획 평균 − 구간 평균) 반올림,
    불균형 + (계획 평균 − 구간 평균), 가격은 구간 1초 변화 (correct: 끝점 보정을 이미 움직이는 초에).
    seam: 계획에 가까운 K 개 중 무작위 대신, 첫 초 (잔량·스프레드·불균형·체결 유무) 가 앞 칸 마지막 초를 가장 자연스럽게 잇는 것."""
    wins, imbs, key = joint_windows(s.symbol)
    q = {k: np.array(v, float).copy() for k, v in p.items()}
    for a in range(0, 60, 10):
        sl = slice(a, a + 10)
        seg = p["mid"][a:a + 11]
        vol = p["buy"][sl] + p["sell"][sl]
        want = np.array([np.log1p(vol.sum()), seg[-1] - seg[0], seg.max() - seg.min(), np.mean(np.diff(seg) != 0)])
        if seam and a > 0:
            sc = key.std(0) + 1e-9
            near = np.argsort((((key - want) / sc) ** 2).sum(1), kind="stable")[:T2.K_NEAR]
            prev = np.array([np.log(q["depth"][a - 1]), q["spread"][a - 1], q["imb"][a - 1]])
            lvl = np.median(p["depth"][sl])
            first = np.array([[np.log(wins[c][2][0] * lvl / np.median(wins[c][2])),
                               wins[c][3][0] + np.round(p["spread"][sl].mean() - wins[c][3].mean()),
                               imbs[c][0] + p["imb"][sl].mean() - imbs[c].mean()] for c in near])
            gap = (np.abs(first - prev) / np.array([0.1, 1.0, 0.1])).sum(1) + rng.random(len(near)) * 1e-6
            k = near[np.argmin(gap)]
            rng.integers(T2.K_NEAR)                      # 난수 순서를 seam=False 와 맞춤
        else:
            k = T2.near_pick(key, want, rng)
        b, se, dep, sp, m = wins[k]
        steps = np.diff(m).astype(float)
        if correct:
            need = (q["mid"][a] + seg[-1] - seg[0]) - (q["mid"][a] + steps.sum())
            moving = np.flatnonzero(steps != 0)
            at = moving if len(moving) else np.array([9])
            add = np.round(need / len(at) * 2) / 2
            steps[at] += add
            steps[at[-1]] += need - add * len(at)
        q["mid"][a + 1:a + 11] = q["mid"][a] + np.cumsum(steps)
        for side, real in (("buy", b), ("sell", se)):
            total = p[side][sl].sum()
            q[side][sl] = whole(real * total / real.sum()) if real.sum() > 0 else whole(np.where(np.arange(10) == 9, total, 0.0))
        q["depth"][sl] = np.maximum(1, np.round(dep * np.median(p["depth"][sl]) / np.median(dep)))
        q["spread"][sl] = np.maximum(1, sp + np.round(p["spread"][sl].mean() - sp.mean()))
        q["imb"][sl] = np.clip(imbs[k] + p["imb"][sl].mean() - imbs[k].mean(), -1, 1)
        if not levels:                                   # 진단용: 빌린 구간을 수준 맞춤 없이 그대로
            q["buy"][sl], q["sell"][sl], q["depth"][sl], q["spread"][sl], q["imb"][sl] = b, se, dep, sp, imbs[k]
    return q


if __name__ == "__main__":
    {"dev": dev}[sys.argv[1]]()
