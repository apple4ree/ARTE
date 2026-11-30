"""잔떨림 질감 (발굴 구간 탐색). texture.py (v3) 는 열·열한 번째 등록 동결 파일이라 고치지 않는다.

v3 는 칸 안 가격을 실제 구간의 1초 변화로 통째로 바꿔, 작성자가 쓴 칸 안 모양 ("20초에 급락 뒤 묶임") 이 깨졌다
(과거 부재 칸 완전 만족 18% → 1%). 여기서는 LLM 가격 경로를 그대로 두고 실제 구간의 잔떨림만 얹는다:
- 칸마다 창고 실제 10초 구간 중 (체결 총량, 순움직임, 출렁임, 가격이 바뀐 초 비율) 이 가장 비슷한 K 개에서 하나를 고른다.
- 가격: 실제 구간 중간가에서 시작·끝을 잇는 직선을 뺀 나머지 (칸 끝은 0) 를 LLM 칸에 더하고 반 틱에 맞춘다.
  가격이 바뀐 초 비율도 맞춰 골랐으므로, 잠잠한 칸에는 잠잠한 구간의 작은 잔떨림만 붙는다.
- 체결량·잔량·스프레드: v3 와 같다 (합친 거래량 패턴, 칸 수준 × 실제 흔들림 (경계 잇기), 평균 스프레드 × 실제 흔들림).

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.texture2 dev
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
from . import windows as W
from . import writer as X
from . import writer2 as Z
from . import writer_eval as E
from .grid import load

K_NEAR = 50
M_KEEP = 16
KEEP_STATS = ("range", "changes", "tradesec", "depth", "spread", "drawdown", "runup", "lowtime", "hightime")
KEEP_SPANS = ((0, 60), (0, 20), (20, 40), (40, 60), (0, 30), (30, 60))
OUT = C.REPORT / "texture2"


@lru_cache(maxsize=None)
def windows10(symbol):
    """창고 칸 안 겹치지 않는 실제 10초: (매수, 매도, 잔량, 스프레드, 중간가 11개) 와 맞추기 열쇠."""
    out = []
    for date in C.LIBRARY:
        g = load(symbol, date)
        mid = (g["bid_px"][:, 0] + g["ask_px"][:, 0]) / 2
        dep = g["bid_q"].sum(1) + g["ask_q"].sum(1)
        for lo, hi in C.SLOTS:
            for t in range(W.second(lo), W.second(hi) - 11, 10):
                sl = slice(t + 1, t + 11)
                out.append((g["buy"][sl], g["sell"][sl], dep[sl], (g["ask_px"][sl, 0] - g["bid_px"][sl, 0]).astype(float), mid[t:t + 11]))
    key = np.array([[np.log1p(b.sum() + s.sum()), m[-1] - m[0], m.max() - m.min(), np.mean(np.diff(m) != 0)] for b, s, _, _, m in out])
    return out, key


def apply(s, p, rng):
    wins, key = windows10(s.symbol)
    sc = key.std(0) + 1e-9
    q = {k: np.array(v, float).copy() for k, v in p.items()}
    prev_dev = None
    for a in range(0, 60, 10):
        sl = slice(a, a + 10)
        seg = p["mid"][a:a + 11]
        want = np.array([np.log1p(p["buy"][sl].sum() + p["sell"][sl].sum()), seg[-1] - seg[0], seg.max() - seg.min(),
                         np.mean(np.diff(seg) != 0)])
        near = np.argsort((((key - want) / sc) ** 2).sum(1), kind="stable")[:K_NEAR]
        b, se, dep, sp, m = wins[near[rng.integers(len(near))]]
        # 가격: 실제 잔떨림 (시작·끝을 잇는 직선을 뺀 나머지) 을 LLM 칸에
        resid = m - (m[0] + (m[-1] - m[0]) * np.arange(11) / 10)
        q["mid"][a + 1:a + 10] = np.round((p["mid"][a + 1:a + 10] + resid[1:10]) * 2) / 2
        # 체결량·잔량·스프레드: v3 와 같다
        w = (b + se) / (b + se).sum() if (b + se).sum() > 0 else np.full(10, 0.1)
        for side in ("buy", "sell"):
            q[side][sl] = p[side][sl].sum() * w
        dev_ = np.log(dep / np.median(dep))
        if prev_dev is not None:
            dev_ = dev_ - dev_[0] + prev_dev
        prev_dev = dev_[-1]
        q["depth"][sl] = np.median(p["depth"][sl]) * np.exp(dev_)
        q["spread"][sl] = np.maximum(1, np.round(p["spread"][sl].mean() * sp / sp.mean()))
    q["imb"] = p["imb"]
    return q


@lru_cache(maxsize=None)
def keep_scale(symbol):
    """실제 1분에서 (통계, 구간) 마다 표준편차. 지킴 거리의 단위."""
    u = H.ref(symbol)
    v = np.array([[H.stat(p, n, a, b, u) for n in KEEP_STATS for a, b in KEEP_SPANS] for _, p in E.real_minutes(symbol)])
    return v.std(0) + 1e-9


def keep(s, p, rng, how=None):
    """질감 후보 M_KEEP 개 중, 작성자 경로의 분 단위 통계 (KEEP_STATS × KEEP_SPANS) 를 가장 덜 바꾼 것."""
    u = H.ref(s.symbol)
    sc = keep_scale(s.symbol)
    want = np.array([H.stat(p, n, a, b, u) for n in KEEP_STATS for a, b in KEEP_SPANS])
    best, best_d = None, np.inf
    for _ in range(M_KEEP):
        q = (how or apply)(s, p, rng)
        d = np.abs((np.array([H.stat(q, n, a, b, u) for n in KEEP_STATS for a, b in KEEP_SPANS]) - want) / sc).sum()
        if d < best_d:
            best, best_d = q, d
    return best


@lru_cache(maxsize=None)
def windows6(symbol):
    """v6 열쇠: (체결 총량, 순움직임, 출렁임, 체결 있는 초 비율, 가격 바뀐 초 비율)."""
    out, _ = windows10(symbol)
    key = np.array([[np.log1p(b.sum() + s.sum()), m[-1] - m[0], m.max() - m.min(), np.mean((b + s) > 0), np.mean(np.diff(m) != 0)]
                    for b, s, _, _, m in out])
    return out, key


def apply6(s, p, rng):
    """조종 가능한 질감: v3 처럼 칸 안을 실제 10초로 바꾸되, 작성자가 쓴 체결 있는 초 수·가격 바뀐 초 수까지 맞춰 고른다.
    끝점 보정은 이미 가격이 바뀌는 초에만 얹어 (없으면 마지막 초) 묶인 칸에 움직임을 새로 만들지 않는다."""
    wins, key = windows6(s.symbol)
    sc = key.std(0) + 1e-9
    q = {k: np.array(v, float).copy() for k, v in p.items()}
    prev_dev = None
    for a in range(0, 60, 10):
        sl = slice(a, a + 10)
        seg = p["mid"][a:a + 11]
        vol = p["buy"][sl] + p["sell"][sl]
        want = np.array([np.log1p(vol.sum()), seg[-1] - seg[0], seg.max() - seg.min(), np.mean(vol > 0), np.mean(np.diff(seg) != 0)])
        near = np.argsort((((key - want) / sc) ** 2).sum(1), kind="stable")[:K_NEAR]
        b, se, dep, sp, m = wins[near[rng.integers(len(near))]]
        w = (b + se) / (b + se).sum() if (b + se).sum() > 0 else np.full(10, 0.1)
        for side in ("buy", "sell"):
            q[side][sl] = p[side][sl].sum() * w
        dev_ = np.log(dep / np.median(dep))
        if prev_dev is not None:
            dev_ = dev_ - dev_[0] + prev_dev
        prev_dev = dev_[-1]
        q["depth"][sl] = np.median(p["depth"][sl]) * np.exp(dev_)
        q["spread"][sl] = np.maximum(1, np.round(p["spread"][sl].mean() * sp / sp.mean()))
        steps = np.diff(m)
        need = (seg[-1] - seg[0]) - steps.sum()
        moving = np.flatnonzero(steps != 0)
        at = moving if len(moving) else np.array([9])
        add = np.round(need / len(at) * 2) / 2
        steps[at] += add
        steps[at[-1]] += need - add * len(at)
        q["mid"][a + 1:a + 11] = q["mid"][a] + np.cumsum(steps)
    q["imb"] = p["imb"]
    return q


def near_pick(key, want, rng):
    sc = key.std(0) + 1e-9
    return np.argsort((((key - want) / sc) ** 2).sum(1), kind="stable")[rng.integers(K_NEAR)]


def apply7(s, p, rng, vol_key=(0, 3), couple=False):
    # vol_key: 체결 구간을 고를 열쇠 열 (0 총량, 1 순움직임, 2 출렁임, 3 체결 있는 초 비율, 4 가격 바뀐 초 비율)
    """채널별 질감: 과거에 없는 조합 (가격 묶임 + 거래 활발) 은 통째로 빌릴 실제 10초가 없다. 그래서 칸마다
    가격·스프레드·잔량 질감은 (순움직임, 출렁임, 가격 바뀐 초 비율) 이 비슷한 실제 10초에서,
    체결량 질감은 (체결 총량, 체결 있는 초 비율) 이 비슷한 다른 실제 10초에서 따로 빌린다. 조각은 실제, 조합만 새롭다."""
    wins, key = windows6(s.symbol)
    q = {k: np.array(v, float).copy() for k, v in p.items()}
    prev_dev = None
    for a in range(0, 60, 10):
        sl = slice(a, a + 10)
        seg = p["mid"][a:a + 11]
        vol = p["buy"][sl] + p["sell"][sl]
        want_all = np.array([np.log1p(vol.sum()), seg[-1] - seg[0], seg.max() - seg.min(), np.mean(vol > 0), np.mean(np.diff(seg) != 0)])
        b, se, _, _, m_vol = wins[near_pick(key[:, list(vol_key)], want_all[list(vol_key)], rng)]
        _, _, dep, sp, m = wins[near_pick(key[:, [1, 2, 4]], np.array([seg[-1] - seg[0], seg.max() - seg.min(), np.mean(np.diff(seg) != 0)]), rng)]
        steps = np.diff(m)
        need = (seg[-1] - seg[0]) - steps.sum()
        moving = np.flatnonzero(steps != 0)
        at = moving if len(moving) else np.array([9])
        add = np.round(need / len(at) * 2) / 2
        steps[at] += add
        steps[at[-1]] += need - add * len(at)
        q["mid"][a + 1:a + 11] = q["mid"][a] + np.cumsum(steps)
        v = b + se
        if couple:                                   # 체결 구간 자신의 |가격 변화| 순위를 우리 가격 질감의 순위에 짝지어, 실제 결합 세기를 그대로 옮긴다
            own = np.abs(np.diff(m_vol))
            v = np.empty(10)
            v[np.lexsort((rng.random(10), np.abs(steps)))] = (b + se)[np.lexsort((rng.random(10), own))]
        w = v / v.sum() if v.sum() > 0 else np.full(10, 0.1)
        for side in ("buy", "sell"):
            q[side][sl] = p[side][sl].sum() * w
        dev_ = np.log(dep / np.median(dep))
        if prev_dev is not None:
            dev_ = dev_ - dev_[0] + prev_dev
        prev_dev = dev_[-1]
        q["depth"][sl] = np.median(p["depth"][sl]) * np.exp(dev_)
        q["spread"][sl] = np.maximum(1, np.round(p["spread"][sl].mean() * sp / sp.mean()))
    q["imb"] = p["imb"]
    return q


def job(a):
    s, i, (sid, text, checks), path, kind = a
    u = H.ref(s.symbol)
    base = X.to_frame(s, path)[0]
    rows = []
    for j in range(1 if kind in ("writer", "writer3", "writer3_v10") else 2):
        rng = np.random.default_rng([C.SEED, 96, i, C.SYMBOLS.index(s.symbol), s.t0, j])
        if kind == "writer":
            p = base
        elif kind.startswith("writer3"):
            from . import writer3 as W3
            W3.TEX = "v10" if kind == "writer3_v10" else "v3"
            p = W3.render(s, i, path)[0]
        elif kind == "texture_v3":
            from . import texture as T
            p = T.apply(s, base, rng)
        elif kind == "texture_v7":
            p = apply7(s, base, rng)
        elif kind == "texture_v8":
            p = apply7(s, base, rng, vol_key=(0,))
        elif kind == "texture_v9":
            p = apply7(s, base, rng, vol_key=(0, 4), couple=True)
        elif kind == "texture_v11":
            p = keep(s, base, rng, lambda s_, p_, r_: apply7(s_, p_, r_, vol_key=(0,), couple=True))
        elif kind == "texture_v10":
            p = apply7(s, base, rng, vol_key=(0,), couple=True)
        elif kind == "texture_v6":
            p = apply6(s, base, rng)
        elif kind == "texture_v4":
            p = apply(s, base, rng)
        else:
            p = keep(s, base, rng)
        row = {"kind": kind, "request": sid, "symbol": s.symbol, "t0": s.t0, "j": j}
        for w in checks:
            row[w] = H.satisfied(p, checks[w], u, False)
            row[f"full_{w}"] = float(row[w] == 1)
        row["panel"] = np.mean([row[w] for w in checks])
        from .texture_test import held2
        row.update(E.facts(p, u))
        row.update(Z.held(p))
        row.update(held2(p))
        rows.append(row)
    return rows


def dev():
    from .novelty import history_counts
    from .texture_test import HELD2, held2
    reqs = X.requests()
    eps = {}
    for line in (X.OUT / "episodes_gpt.jsonl").read_text().splitlines():
        e = json.loads(line)
        eps[(e["request"], e["symbol"], e["t0"])] = e["path"]
    jobs = [(s, i, sc, eps[(sc[0], sym, s.t0)], k) for i, sc in enumerate(reqs) for sym in X.SYMS for s in X.starts(sym)
            if eps.get((sc[0], sym, s.t0)) for k in ("writer", "texture_v3", "texture_v10", "texture_v11")]
    for kind, name in (("writer3", "episodes_gpt.jsonl"), ("writer3_v10", "episodes_gpt_v10.jsonl")):
        f3 = C.REPORT / "writer3" / name
        if f3.exists():
            e3 = {(e["request"], e["symbol"], e["t0"]): e["path"] for e in map(json.loads, f3.read_text().splitlines())}
            jobs += [(s, i, sc, e3[(sc[0], sym, s.t0)], kind) for i, sc in enumerate(reqs) for sym in X.SYMS for s in X.starts(sym)
                     if e3.get((sc[0], sym, s.t0))]
    with ProcessPoolExecutor(48) as pool:
        d = pd.DataFrame([r for res in pool.map(job, jobs, chunksize=2) for r in res])
        hist = list(pool.map(history_counts, [(sym, reqs) for sym in X.SYMS]))
    counts = {(sym, sid, w): c for sym, _, out in hist for (sid, w), c in out.items()}
    writers = ("gemma", "gpt", "claude")
    for w in writers:
        d[f"absent_{w}"] = [counts[(y, q, w)] == 0 for y, q in zip(d["symbol"], d["request"])]
    d["strict"] = d[[f"absent_{w}" for w in writers]].all(1)
    real = pd.DataFrame([{"symbol": sym, **E.facts(p, H.ref(sym)), **Z.held(p), **held2(p)} for sym in X.SYMS for _, p in E.real_minutes(sym)])
    out = []
    for kind, g in d.groupby("kind"):
        one = np.mean([g.loc[g[f"absent_{w}"], f"full_{w}"].mean() for w in writers])
        strict = (g.loc[g["strict"], [f"full_{w}" for w in writers]].prod(1)).mean()
        out.append({"kind": kind, "panel": g["panel"].mean(), "novel_one": one, "novel_strict": strict})
    t = pd.DataFrame(out).set_index("kind")
    t["auc_feats"] = Z.auc(d, real, E.FEATS)
    t["auc_held"] = Z.auc(d, real, Z.HELD_FEATS)
    t["auc_held2"] = Z.auc(d, real, HELD2)
    OUT.mkdir(parents=True, exist_ok=True)
    d.to_csv(OUT / "texture2_dev_runs.csv", index=False)
    t.to_csv(OUT / "texture2_dev_summary.csv")
    print("strict pairs", int(d[d.kind == "writer"]["strict"].sum()), "of", len(d[d.kind == "writer"]))
    print(t.round(3).to_string())


if __name__ == "__main__":
    {"dev": dev}[sys.argv[1]]()
