"""열여섯 번째 사전등록: 렌더러를 키우면 (창고 + 개발 10일 학습) 시장다움 차이가 줄어드나. LLM 호출 없음.

열다섯 번째 등록의 조건 (constraints_final_gpt_v2.jsonl) 과 시작점을 그대로 쓰고 렌더러만 바꾼다. 판별기는 처음부터 시작점 묶음 5겹이고,
AUC 차이는 요청·시작점 둘 다 재표집한다 (final_checks 와 같은 함수, 열다섯 번째 등록 레드팀 지적 대응).
조건:
- method_v3: 조건 → renderer3 (SIZE, 안내 2, 후보 64, 시드 0)
- method: 조건 → renderer2 (열다섯 번째 등록 그대로)
- steer: 열다섯 번째 등록 조종 (시작점마다 1개)
- steer_v3 (보고만): 조종 경로 요약 9항목 전부 → renderer3
- real: 테스트 날짜 실제 1분 576개 (열다섯 번째 등록과 같은 뽑기), 판별기 실제 쪽에서 뺀다

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.render_test
"""
from __future__ import annotations

import json
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd

from . import config as C
from . import constraint as K2
from . import control as KC
from . import final_checks as FC
from . import final_test as FT
from . import heldout as H
from . import renderer2 as R2
from . import renderer3 as R3
from . import seqdisc as Q
from . import steer as S

OUT = C.REPORT / "render_test"
PANEL = FT.PANEL
SIZE = "big"
MARGIN = 0.05


def main():
    reqs = FT.requests()
    starts_ = [s for sym in C.SYMBOLS for s in FT.starts(sym)]
    sid_of = {(s.symbol, s.date, s.t0): k for k, s in enumerate(starts_)}
    pairs = [(i, sc, s) for i, sc in enumerate(reqs) for s in starts_]
    have = FT.raw()
    K2.VERSION = 2
    cons = {(e["request"], e["symbol"], e["t0"]): e["response"] for e in map(json.loads, (K2.OUT / "constraints_final_gpt_v2.jsonl").read_text().splitlines())}
    counts = pd.read_csv(FT.OUT / "history_counts.csv").set_index(["request", "symbol", "writer"])["real_full"]
    items = [(s,) + K2.parse(cons[(sc[0], s.symbol, s.t0)]) for i, sc, s in pairs]
    R2.GUIDE = 2.0
    paths = {"method": R2.render_many(items, C.SEED), "method_v3": R3.render_many(items, C.SEED, SIZE)}
    stf = []
    for i, sc, s in pairs:
        r = have[f"steer|gpt|{s.symbol}|{sc[0]}"]
        stf.append(H.frame(s, S.generate(s, S.parse(r["response"])[0], np.random.default_rng([C.SEED, 99, i, C.SYMBOLS.index(s.symbol), s.t0, 0]))))
    paths["steer"] = stf
    full = np.ones((6, R2.NP), bool)
    paths["steer_v3"] = R3.render_many([(s, R2.plan9(p, H.ref(s.symbol)), full) for (i, sc, s), p in zip(pairs, stf)], C.SEED, SIZE)
    rows = []
    for kind, ps in paths.items():
        for (i, sc, s), p in zip(pairs, ps):
            u = H.ref(s.symbol)
            sat = {w: H.satisfied(p, sc[2][w], u, False) for w in PANEL}
            ab = [w for w in PANEL if counts[(sc[0], s.symbol, w)] == 0]
            rows.append({"kind": kind, "request": sc[0], "symbol": s.symbol, "start": sid_of[(s.symbol, s.date, s.t0)],
                         "panel": np.mean(list(sat.values())), **{f"absent_{w}": float(w in ab) for w in PANEL},
                         **{f"full_{w}": float(sat[w] == 1) for w in PANEL}, "n_absent": len(ab), "met_absent": sum(sat[w] == 1 for w in ab)})
    d = pd.DataFrame(rows)
    with ProcessPoolExecutor(6) as pool:
        pools = dict(zip(C.SYMBOLS, pool.map(FT.real_pool, C.SYMBOLS)))
    taken = {}
    for s in starts_:
        taken.setdefault((s.symbol, s.date), []).append(s.t0)
    cand = [(sym, dd, t, sq, ct) for sym in C.SYMBOLS for dd, t, sq, ct in pools[sym] if not any(abs(t - t0) < 61 for t0 in taken.get((sym, dd), []))]
    pick = set(np.random.default_rng(C.SEED).choice(len(cand), len(pairs), replace=False).tolist())
    held = [c for k, c in enumerate(cand) if k in pick]
    rest = [c for k, c in enumerate(cand) if k not in pick]
    real = {"local": [c[3] for c in rest], "minute": [c[3] for c in rest], "content": [c[4] for c in rest]}
    real_sym = [c[0] for c in rest]
    gen = {k: ([Q.seq(p, H.ref(s.symbol)) for (i, sc, s), p in zip(pairs, ps)], [Q.content(p, H.ref(s.symbol)) for (i, sc, s), p in zip(pairs, ps)])
           for k, ps in paths.items()}
    gen["real"] = ([c[3] for c in held], [c[4] for c in held])
    grp = {k: [sid_of[(s.symbol, s.date, s.t0)] for i, sc, s in pairs] for k in paths}
    grp["real"] = list(range(len(held)))
    sym = {k: [s.symbol for i, sc, s in pairs] for k in paths}
    sym["real"] = [c[0] for c in held]
    scores, summ = {}, []
    for kind in ("real", "steer", "method", "method_v3", "steer_v3"):
        r = {"kind": kind, "n": len(gen[kind][0])}
        for m in ("local", "minute", "content"):
            scores[(kind, m)] = FC.oof_grouped(m, gen[kind][0] if m != "content" else gen[kind][1], grp[kind], sym[kind], real[m], real_sym)
            r[f"auc_{m}"] = Q.auc(*scores[(kind, m)])
        if kind != "real":
            g = d[d.kind == kind]
            r["panel"] = g["panel"].mean()
            r["novel_one"] = np.mean([g.loc[g[f"absent_{w}"] == 1, f"full_{w}"].mean() for w in PANEL])
        summ.append(r)
        print(r, flush=True)
    req = np.array([sc[0] for i, sc, s in pairs])
    st = np.array(grp["method"])
    rows2 = []
    for k, (base, m) in enumerate([(b, m) for b in ("method", "steer") for m in ("local", "minute", "content")]):
        est, lo, hi, p = FC.two_way(*scores[("method_v3", m)], req, st, *scores[(base, m)], req, st)
        rows2.append({"test": f"G{k + 1}", "compare": f"method_v3 - {base}", "disc": m, "est": est, "lo": lo, "hi": hi, "p": p})
    t = pd.DataFrame(rows2)
    order = np.argsort(t["p"].to_numpy())
    holm, run = np.empty(len(t)), 0.0
    for k, idx in enumerate(order):
        run = max(run, min(1.0, (len(t) - k) * t["p"].iloc[idx]))
        holm[idx] = run
    t["holm"] = holm
    t["verdict"] = ["검출 (" + ("+" if e > 0 else "−") + ")" if h < 0.05 else "검출 못 함" for e, h in zip(t["est"], t["holm"])]
    long = d.melt(id_vars=["kind", "request", "symbol", "start"], value_vars=[f"full_{w}" for w in PANEL], var_name="writer", value_name="full")
    long["writer"] = long["writer"].str.replace("full_", "")
    long["absent"] = d.melt(id_vars=["kind"], value_vars=[f"absent_{w}" for w in PANEL])["value"].to_numpy()
    cell = long[long.absent == 1].groupby(["kind", "request", "symbol", "writer"])["full"].mean().reset_index()
    w = cell.pivot_table(index=["request", "symbol", "writer"], columns="kind", values="full")
    diff = (w["method_v3"] - w["method"]).rename("d").dropna().reset_index()
    est, lo, hi = KC.boot(diff["d"], diff["request"])
    t = pd.concat([t, pd.DataFrame([{"test": "G7", "compare": "method_v3 - method", "disc": "novel", "est": est, "lo": lo, "hi": hi,
                                     "p": np.nan, "holm": np.nan, "verdict": "비열등" if lo > -MARGIN else "비열등 못 보임"}])], ignore_index=True)
    OUT.mkdir(parents=True, exist_ok=True)
    d.to_csv(OUT / "render_runs.csv", index=False)
    pd.DataFrame(summ).to_csv(OUT / "render_summary.csv", index=False)
    t.to_csv(OUT / "render_confirm.csv", index=False)
    print(pd.DataFrame(summ).round(3).to_string())
    print(t.round(4).to_string())


if __name__ == "__main__":
    main()
