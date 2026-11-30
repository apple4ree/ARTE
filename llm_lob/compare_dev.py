"""발굴 구간 비교: 조건 작성자 + 가린 계획 렌더러 대 ⑬ 방식 대 조종 대 실제 (같은 경로 수, 같은 판별기).

개발 날짜, NVDA·MSFT, Gemma 요청 24개 × 시작점 10개 = 240 경로씩.
- real: 개발 날짜 실제 1분 240개 (무작위, 판별기 실제 쪽에서 뺀다) → 같은 조건의 실제 대 실제 바닥
- steer: 이어붙이기 목표값 조종, 시작점마다 1개
- w4_renderer: writer4 경로 → 렌더러 (⑬ 방식)
- constraint_r2: 조건 작성자 → 가린 계획 렌더러
지표: 패널, 과거 부재 칸 완전 만족 (한 기준표 / 둘 이상 / 셋 모두), 국소 (시드 3개 평균)·1분 전체·내용 판별 AUC.

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.compare_dev
"""
from __future__ import annotations

import json
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd

from . import config as C
from . import constraint as K2
from . import heldout as H
from . import redteam_checks as RC
from . import renderer as R
from . import renderer2 as R2
from . import seqdisc as Q
from . import steer as S
from . import windows as W
from . import writer as X
from .grid import load

OUT = C.REPORT / "compare_dev"
WRITERS = ("gemma", "gpt", "claude")


def real_minutes(symbol):
    out = []
    for date in C.DEV:
        g = load(symbol, date)
        for slot, (lo, hi) in enumerate(C.SLOTS):
            for t in range(W.second(lo) + C.PAST_S, W.second(hi) - 61, 60):
                out.append((symbol, date, t, H.frame(W.Start(symbol, date, slot, t), {k: g[k][t + 1:t + 61] for k in W.KEYS})))
    return out


def row(kind, symbol, sid, checks, p, absent):
    u = H.ref(symbol)
    r = {"kind": kind, "symbol": symbol, "request": sid}
    if checks is not None:
        sat = {w: H.satisfied(p, checks[w], u, False) for w in WRITERS}
        r["panel"] = np.mean(list(sat.values()))
        ab = [w for w in WRITERS if absent[w]]
        r["n_absent"] = len(ab)
        for w in WRITERS:
            r[f"abs_{w}"] = float(absent[w])
            r[f"full_{w}"] = float(sat[w] == 1)
        r["met_absent"] = sum(sat[w] == 1 for w in ab)
    return r, Q.seq(p, u), Q.content(p, u)


def main(kinds=("real", "steer", "w4_renderer", "constraint_r2")):
    reqs = X.requests()
    ab = pd.read_csv(C.REPORT / "texture2" / "texture2_dev_runs.csv").query("kind == 'writer'").drop_duplicates(["request", "symbol"]) \
        .set_index(["request", "symbol"])
    absent = lambda sid, sym: {w: bool(ab.loc[(sid, sym), f"absent_{w}"]) for w in WRITERS}
    old = H.raw()
    w4 = {(e["request"], e["symbol"], e["t0"]): e["path"] for e in map(json.loads, (C.REPORT / "writer4" / "episodes_gpt.jsonl").read_text().splitlines())}
    cons = {(e["request"], e["symbol"], e["t0"]): e["response"] for e in map(json.loads, (K2.OUT / f"constraints_dev_gpt{'' if K2.VERSION == 1 else '_v' + str(K2.VERSION)}.jsonl").read_text().splitlines())}
    pairs = [(i, sc, s) for i, sc in enumerate(reqs) for sym in X.SYMS for s in X.starts(sym)]
    rows = []
    if "steer" in kinds:
        for i, sc, s in pairs:
            st = old.get(f"gpt|{s.symbol}|{sc[0]}|steer")
            if st is not None:
                p = H.frame(s, S.generate(s, S.parse(st["response"])[0], np.random.default_rng([C.SEED, 41, i, C.SYMBOLS.index(s.symbol), 41, s.t0, 0])))
                rows.append(row("steer", s.symbol, sc[0], sc[2], p, absent(sc[0], s.symbol)))
    if "w4_renderer" in kinds:
        items = [(s, X.to_frame(s, w4[(sc[0], s.symbol, s.t0)])[0]) for i, sc, s in pairs]
        for (i, sc, s), q in zip(pairs, R.render_many(items, C.SEED)):
            rows.append(row("w4_renderer", s.symbol, sc[0], sc[2], q, absent(sc[0], s.symbol)))
    if "constraint_r2" in kinds:
        items = [(s,) + K2.parse(cons[(sc[0], s.symbol, s.t0)]) for i, sc, s in pairs]
        for (i, sc, s), q in zip(pairs, R2.render_many(items, C.SEED)):
            rows.append(row("constraint_r2", s.symbol, sc[0], sc[2], q, absent(sc[0], s.symbol)))
    with ProcessPoolExecutor(2) as pool:
        reals = [x for r in pool.map(real_minutes, X.SYMS) for x in r]
    pick = set(np.random.default_rng(C.SEED).choice(len(reals), len(pairs), replace=False).tolist())
    if "real" in kinds:
        rows += [row("real", y, None, None, p, None) for k, (y, d, t, p) in enumerate(reals) if k in pick]
    rest = [(y, p) for k, (y, d, t, p) in enumerate(reals) if k not in pick]
    real = [Q.seq(p, H.ref(y)) for y, p in rest]
    real_c = [Q.content(p, H.ref(y)) for y, p in rest]
    real_sym = [y for y, _ in rest]
    d = pd.DataFrame([r for r, _, _ in rows])
    seqs, conts = [x for _, x, _ in rows], [c for _, _, c in rows]
    out = []
    base = C.SEED
    for kind in kinds:
        idx = np.flatnonzero(d["kind"].to_numpy() == kind)
        if not len(idx):
            continue
        g, sq, ct, sy = d.iloc[idx], [seqs[k] for k in idx], [conts[k] for k in idx], d["symbol"].to_numpy()[idx]
        r = {"kind": kind, "n": len(idx)}
        if kind != "real":
            r["panel"] = g["panel"].mean()
            r["novel_one"] = np.mean([g.loc[g[f"abs_{w}"] == 1, f"full_{w}"].mean() for w in WRITERS])
            two = g[g["n_absent"] >= 2]
            r["novel_two"] = (two["met_absent"] >= 2).mean()
            three = g[g["n_absent"] == 3]
            r["novel_three"] = (three["met_absent"] == 3).mean()
        loc = []
        for sd in (0, 1, 2):
            C.SEED = base + sd
            loc.append(Q.auc(*Q.oof_local(sq, sy, real, real_sym, X.SYMS)))
        C.SEED = base
        r["local"], r["local_sd"] = np.mean(loc), np.std(loc, ddof=1)
        r["minute"] = Q.auc(*Q.oof(sq, sy, real, real_sym, X.SYMS))
        r["content"] = RC.content_auc(ct, sy, real_c, real_sym, X.SYMS)
        out.append(r)
        print(r, flush=True)
    OUT.mkdir(parents=True, exist_ok=True)
    tag = "_".join(kinds) if len(sys.argv) > 1 else "all"
    pd.DataFrame(out).to_csv(OUT / f"compare_{tag}.csv", index=False)
    d.to_csv(OUT / f"compare_rows_{tag}.csv", index=False)


if __name__ == "__main__":
    main(tuple(sys.argv[1:]) or ("real", "steer", "w4_renderer", "constraint_r2"))
