"""열다섯 번째 등록 보조 분석 (탐색, 사전등록 밖). 레드팀 지적 대응. 등록된 판정은 바꾸지 않는다.

1. 부품 분리 (같은 가린 렌더러, 안내 2, 후보 64): path_r2 = writer4 경로 요약 9항목 전부를 조건으로, steer_r2 = 조종 경로 요약 9항목 전부를 조건으로.
   method 와의 차이가 "조건만 쓰기" 와 "LLM 조건" 의 몫이다.
2. 시작점 묶음: 576 경로가 시작점 24개에서 나오므로, 세 판별기를 시작점 묶음 5겹 (실제는 1분마다 묶음) 으로 다시 재고,
   AUC 차이를 요청·시작점 둘 다 재표집 (1,000번) 한다. 시작점마다 가까운 실제 1분 24개 (576) 를 묶은 바닥도 잰다.
3. 새 시나리오만의 시장다움: 부재 칸 하나 이상을 푼 경로만의 AUC (교차검증 밖 점수에서).
4. 새로움 나눔: 기준표 작성자별, 칸 단위 평균, 하나 이상 풀린 칸 비율, 요청 셋 (gemma812·805·709) 뺀 값, 셋 모두 기준 개수.
5. 쓸모 예시 (usecase2.measures) 를 열다섯 번째 경로로.

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.final_checks
"""
from __future__ import annotations

import json
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd
import torch
from sklearn.model_selection import StratifiedGroupKFold

from . import config as C
from . import constraint as K2
from . import final_test as FT
from . import heldout as H
from . import renderer as R
from . import renderer2 as R2
from . import seqdisc as Q
from . import steer as S
from . import usecase2 as U
from . import writer as X

OUT = C.REPORT / "final_checks"
PANEL = FT.PANEL
DROP3 = ("gemma812", "gemma805", "gemma709")


def oof_grouped(kind, gen, gen_grp, gen_sym, real, real_sym):
    """kind = local / minute / content. 생성은 시작점 묶음, 실제는 1분마다 묶음, 묶음 5겹. (생성 점수, 실제 점수)."""
    torch.set_num_threads(8)
    torch.use_deterministic_algorithms(True)
    syms = list(real_sym) + list(gen_sym)
    grp = np.r_[np.arange(len(real)), len(real) + np.asarray(gen_grp)]
    y = np.r_[np.zeros(len(real)), np.ones(len(gen))]
    if kind == "content":
        from sklearn.linear_model import LogisticRegression
        from sklearn.pipeline import make_pipeline
        from sklearn.preprocessing import StandardScaler
        x = np.column_stack([np.nan_to_num(np.stack(list(real) + list(gen)))] + [np.array([float(a == b) for a in syms]) for b in C.SYMBOLS])
        pr = np.zeros(len(y))
        for tr, te in StratifiedGroupKFold(5, shuffle=True, random_state=0).split(x, y, grp):
            clf = make_pipeline(StandardScaler(), LogisticRegression(max_iter=3000, class_weight="balanced")).fit(x[tr], y[tr])
            pr[te] = clf.predict_proba(x[te])[:, 1]
        return pr[len(real):], pr[:len(real)]
    items = list(real) + list(gen)
    if kind == "local":
        x = np.stack([w for it in items for w in Q.local(it)])
        g11, y11 = np.repeat(grp, 11), np.repeat(y, 11)
        s = np.array([[float(syms[i] == b) for b in C.SYMBOLS] for i in np.repeat(np.arange(len(items)), 11)], np.float32)
        pr = np.zeros(len(y11))
        for k, (tr, te) in enumerate(StratifiedGroupKFold(5, shuffle=True, random_state=0).split(x, y11, g11)):
            pr[te] = Q.fit_predict(x[tr], s[tr], y11[tr], x[te], s[te], C.SEED + k)
        per = pr.reshape(-1, 11).mean(1)
        return per[len(real):], per[:len(real)]
    x = np.stack(items)
    s = np.array([[float(a == b) for b in C.SYMBOLS] for a in syms], np.float32)
    pr = np.zeros(len(y))
    for k, (tr, te) in enumerate(StratifiedGroupKFold(5, shuffle=True, random_state=0).split(x, y, grp)):
        pr[te] = Q.fit_predict(x[tr], s[tr], y[tr], x[te], s[te], C.SEED + k)
    return pr[len(real):], pr[:len(real)]


def two_way(sa, ra, req_a, st_a, sb, rb, req_b, st_b, n=1000):
    """AUC a − b, 요청과 시작점을 따로 재표집 (생성 쪽만, 실제 점수 고정). 95% 구간과 양측 p."""
    reqs, sts = np.unique(np.r_[req_a, req_b]), np.unique(np.r_[st_a, st_b])
    rng = np.random.default_rng(C.SEED)
    base = Q.auc(sa, ra) - Q.auc(sb, rb)
    bs = []
    for _ in range(n):
        wr = pd.Series(rng.choice(reqs, len(reqs))).value_counts()
        ws = pd.Series(rng.choice(sts, len(sts))).value_counts()
        wa = wr.reindex(req_a).fillna(0).to_numpy() * ws.reindex(st_a).fillna(0).to_numpy()
        wb = wr.reindex(req_b).fillna(0).to_numpy() * ws.reindex(st_b).fillna(0).to_numpy()
        ia, ib = np.repeat(np.arange(len(sa)), wa.astype(int)), np.repeat(np.arange(len(sb)), wb.astype(int))
        if len(ia) == 0 or len(ib) == 0:
            continue
        bs.append(Q.auc(sa[ia], ra) - Q.auc(sb[ib], rb))
    bs = np.array(bs)
    return base, np.quantile(bs, 0.025), np.quantile(bs, 0.975), min(1.0, 2 * min(np.mean(bs >= 0), np.mean(bs <= 0)))


def main():
    reqs = FT.requests()
    starts_ = [s for sym in C.SYMBOLS for s in FT.starts(sym)]
    sid_of = {(s.symbol, s.date, s.t0): k for k, s in enumerate(starts_)}
    pairs = [(i, sc, s) for i, sc in enumerate(reqs) for s in starts_]
    have = FT.raw()
    K2.VERSION = 2
    cons = {(e["request"], e["symbol"], e["t0"]): e["response"] for e in map(json.loads, (K2.OUT / "constraints_final_gpt_v2.jsonl").read_text().splitlines())}
    w4 = {(e["request"], e["symbol"], e["t0"]): e["path"] for e in map(json.loads, (FT.OUT / "episodes_writer4.jsonl").read_text().splitlines())}
    counts = pd.read_csv(FT.OUT / "history_counts.csv").set_index(["request", "symbol", "writer"])["real_full"]
    _, sc9 = R2.load()
    paths = {}
    R2.GUIDE = 2.0
    paths["method"] = R2.render_many([(s,) + K2.parse(cons[(sc[0], s.symbol, s.t0)]) for i, sc, s in pairs], C.SEED)
    w4f = [X.to_frame(s, w4[(sc[0], s.symbol, s.t0)])[0] for i, sc, s in pairs]
    paths["w4_renderer"] = R.render_many([(s, p) for (i, sc, s), p in zip(pairs, w4f)], C.SEED)
    full = np.ones((6, R2.NP), bool)
    paths["path_r2"] = R2.render_many([(s, R2.plan9(p, H.ref(s.symbol)), full) for (i, sc, s), p in zip(pairs, w4f)], C.SEED)
    stf = []
    for i, sc, s in pairs:
        r = have[f"steer|gpt|{s.symbol}|{sc[0]}"]
        stf.append(H.frame(s, S.generate(s, S.parse(r["response"])[0], np.random.default_rng([C.SEED, 99, i, C.SYMBOLS.index(s.symbol), s.t0, 0]))))
    paths["steer"] = stf
    paths["steer_r2"] = R2.render_many([(s, R2.plan9(p, H.ref(s.symbol)), full) for (i, sc, s), p in zip(pairs, stf)], C.SEED)
    # 경로마다 채점
    rows = []
    for kind, ps in paths.items():
        for (i, sc, s), p in zip(pairs, ps):
            u = H.ref(s.symbol)
            sat = {w: H.satisfied(p, sc[2][w], u, False) for w in PANEL}
            ab = [w for w in PANEL if counts[(sc[0], s.symbol, w)] == 0]
            rows.append({"kind": kind, "request": sc[0], "symbol": s.symbol, "start": sid_of[(s.symbol, s.date, s.t0)], "panel": np.mean(list(sat.values())),
                         **{f"absent_{w}": float(w in ab) for w in PANEL}, **{f"full_{w}": float(sat[w] == 1) for w in PANEL},
                         "n_absent": len(ab), "met_absent": sum(sat[w] == 1 for w in ab), **U.measures(p, s.symbol)})
    d = pd.DataFrame(rows)
    d["novel_any"] = (d["met_absent"] >= 1).astype(float)
    # 4. 새로움 나눔
    nov = []
    for kind, g in d.groupby("kind"):
        r = {"kind": kind, "panel": g["panel"].mean()}
        for w in PANEL:
            r[f"novel_{w}"] = g.loc[g[f"absent_{w}"] == 1, f"full_{w}"].mean()
        r["novel_one"] = np.mean([r[f"novel_{w}"] for w in PANEL])
        long = pd.concat([g.assign(writer=w, ab=g[f"absent_{w}"], full=g[f"full_{w}"]) for w in PANEL])
        cell = long[long.ab == 1].groupby(["request", "symbol", "writer"])["full"].mean()
        r["novel_cell_mean"], r["cells_solved_any"], r["n_absent_cells"] = cell.mean(), (cell > 0).mean(), len(cell)
        g3 = g[~g["request"].isin(DROP3)]
        r["novel_one_drop3"] = np.mean([g3.loc[g3[f"absent_{w}"] == 1, f"full_{w}"].mean() for w in PANEL])
        three = g[g["n_absent"] == 3]
        r["three_solved"], r["three_n"] = int((three["met_absent"] == 3).sum()), len(three)
        top = g[g["novel_any"] == 1]["request"].value_counts()
        r["top3_share"] = top.head(3).sum() / max(top.sum(), 1)
        r["twap_q95"], r["unfilled"] = g["twap"].quantile(0.95), g["unfilled"].mean()
        nov.append(r)
    nov = pd.DataFrame(nov)
    # 실제: final_test.score 와 같은 뽑기
    with ProcessPoolExecutor(6) as pool:
        pools = dict(zip(C.SYMBOLS, pool.map(FT.real_pool, C.SYMBOLS)))
    taken = {}
    for s in starts_:
        taken.setdefault((s.symbol, s.date), []).append(s.t0)
    cand = [(sym, dd, t, sq, ct) for sym in C.SYMBOLS for dd, t, sq, ct in pools[sym] if not any(abs(t - t0) < 61 for t0 in taken.get((sym, dd), []))]
    pick = set(np.random.default_rng(C.SEED).choice(len(cand), len(pairs), replace=False).tolist())
    held = [c for k, c in enumerate(cand) if k in pick]
    rest = [c for k, c in enumerate(cand) if k not in pick]
    # 묶은 바닥: 시작점마다 가장 가까운 실제 1분 24개 (같은 종목·날짜, 120초 격자)
    clus, clus_grp = [], []
    for k, s in enumerate(starts_):
        near = sorted([c for c in rest if c[0] == s.symbol and c[1] == s.date], key=lambda c: abs(c[2] - s.t0))[:24]
        clus += near
        clus_grp += [k] * len(near)
    clus_ids = {(c[0], c[1], c[2]) for c in clus}
    rest2 = [c for c in rest if (c[0], c[1], c[2]) not in clus_ids]
    real = {"local": [c[3] for c in rest2], "minute": [c[3] for c in rest2], "content": [c[4] for c in rest2]}
    real_sym = [c[0] for c in rest2]
    aucs, scores = [], {}
    gen = {kind: ([Q.seq(p, H.ref(s.symbol)) for (i, sc, s), p in zip(pairs, ps)], [Q.content(p, H.ref(s.symbol)) for (i, sc, s), p in zip(pairs, ps)])
           for kind, ps in paths.items()}
    gen["real_random"] = ([c[3] for c in held], [c[4] for c in held])
    gen["real_clustered"] = ([c[3] for c in clus], [c[4] for c in clus])
    grp = {kind: [sid_of[(s.symbol, s.date, s.t0)] for i, sc, s in pairs] for kind in paths}
    grp["real_random"] = list(range(len(held)))
    grp["real_clustered"] = clus_grp
    sym = {kind: [s.symbol for i, sc, s in pairs] for kind in paths}
    sym["real_random"], sym["real_clustered"] = [c[0] for c in held], [c[0] for c in clus]
    for kind in gen:
        r = {"kind": kind, "n": len(gen[kind][0])}
        for m in ("local", "minute", "content"):
            g_ = gen[kind][0] if m != "content" else gen[kind][1]
            scores[(kind, m)] = oof_grouped(m, g_, grp[kind], sym[kind], real[m], real_sym)
            r[f"auc_{m}"] = Q.auc(*scores[(kind, m)])
            if kind in paths:
                sel = (d[d.kind == kind]["novel_any"] == 1).to_numpy()
                r[f"auc_{m}_novel"] = Q.auc(scores[(kind, m)][0][sel], scores[(kind, m)][1]) if sel.any() else np.nan
        r["n_novel"] = int(d[d.kind == kind]["novel_any"].sum()) if kind in paths else 0
        aucs.append(r)
        print(r, flush=True)
    aucs = pd.DataFrame(aucs)
    # 2. 요청·시작점 재표집으로 F2~F7 다시
    req = np.array([sc[0] for i, sc, s in pairs])
    stid = np.array(grp["method"])
    rows2 = []
    for base in ("w4_renderer", "steer", "path_r2", "steer_r2"):
        for m in ("local", "minute", "content"):
            est, lo, hi, p = two_way(*scores[("method", m)], req, stid, *scores[(base, m)], req, stid)
            rows2.append({"compare": f"method - {base}", "disc": m, "est": est, "lo": lo, "hi": hi, "p": p})
    OUT.mkdir(parents=True, exist_ok=True)
    d.to_csv(OUT / "final_checks_runs.csv", index=False)
    nov.to_csv(OUT / "final_checks_novelty.csv", index=False)
    aucs.to_csv(OUT / "final_checks_auc.csv", index=False)
    pd.DataFrame(rows2).to_csv(OUT / "final_checks_diff.csv", index=False)
    print(nov.round(3).to_string())
    print(pd.DataFrame(rows2).round(3).to_string())


if __name__ == "__main__":
    main()
