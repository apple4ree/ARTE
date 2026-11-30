"""열 번째 사전등록: 작성자 + 질감 (texture.py VERSION 3) 을 아홉 번째 등록의 테스트 경로에. LLM 호출 없음.

경로: 아홉 번째 등록 writer_test 의 작성자 경로 288개 (GPT, 6종목 × 시작점 2 × 요청 24). 조건:
- writer   작성자 그대로 (경로 1개)
- texture  작성자 경로에 texture.apply (경로 4개, 시드 [0, 95, 요청, 종목, t0, 경로])
- steer    이어붙이기 목표값 조종 (writer_test 와 같은 시드 [0, 92, ...], 경로 4개)
패널 = Gemma · Qwen · Claude 기준표 (아홉 번째 등록과 같음), 희귀도 = writer_test 의 rarity.csv.
새 시장다움 특징 HELD2 (이 등록 전에는 어떤 판별기에도 쓰지 않았다):
  zero_run (체결 없는 초가 이어지는 평균 길이), vol_cluster (1초 |중간가 변화| lag-1 자기상관),
  spchg_move (|스프레드 변화| 와 |중간가 변화| 상관), vol_spread (초당 거래량과 스프레드 상관),
  half_tick (0 아닌 1초 중간가 변화 중 반 틱 홀수배 비율), depth_move (|log 잔량 변화| 와 |중간가 변화| 상관).
판별기: HELD2 + 종목 더미, 표준화 + 로지스틱 (balanced), 창고 실제 1분 대 방법, 섞은 5겹 (random_state 0) 교차검증 밖 점수로 AUC.

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.texture_test
"""
from __future__ import annotations

import json
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import StratifiedKFold, cross_val_predict
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from . import config as C
from . import control as K
from . import heldout as H
from . import steer as S
from . import texture as T
from . import writer as X
from . import writer_eval as E
from . import writer_test as WT

OUT = C.REPORT / "texture_test"
HELD2 = ("zero_run", "vol_cluster", "spchg_move", "vol_spread", "half_tick", "depth_move")


def held2(p):
    d = np.diff(p["mid"])
    vol = p["buy"] + p["sell"]
    c = lambda a, b: float(np.corrcoef(a, b)[0, 1]) if np.std(a) > 0 and np.std(b) > 0 else 0.0
    runs, n = [], 0
    for v in vol:
        if v == 0:
            n += 1
        elif n:
            runs.append(n)
            n = 0
    if n:
        runs.append(n)
    nz = d[d != 0]
    return {"zero_run": float(np.mean(runs)) if runs else 0.0, "vol_cluster": c(np.abs(d[:-1]), np.abs(d[1:])),
            "spchg_move": c(np.abs(np.diff(p["spread"])), np.abs(d[1:])), "vol_spread": c(vol, p["spread"]),
            "half_tick": float(np.mean((np.abs(nz) * 2) % 2 == 1)) if len(nz) else 0.0,
            "depth_move": c(np.abs(np.diff(np.log(np.maximum(p["depth"], 1e-9)))), np.abs(d[1:]))}


def job(a):
    kind, s, i, (sid, text, checks), plan = a
    u = H.ref(s.symbol)
    rows = []
    for j in range(1 if kind == "writer" else 4):
        if kind == "writer":
            p = X.to_frame(s, plan)[0]
        elif kind == "texture":
            p = T.apply(s, X.to_frame(s, plan)[0], np.random.default_rng([C.SEED, 95, i, C.SYMBOLS.index(s.symbol), s.t0, j]))
        else:
            p = H.frame(s, S.generate(s, plan, np.random.default_rng([C.SEED, 92, i, C.SYMBOLS.index(s.symbol), s.t0, j])))
        row = {"kind": kind, "request": sid, "symbol": s.symbol, "t0": s.t0}
        for w in checks:
            row[w] = H.satisfied(p, checks[w], u, False)
        row["panel"] = np.mean([row[w] for w in checks])
        row.update(held2(p))
        rows.append(row)
    return rows


def oof(d, real):
    out = {}
    for kind, g in d.groupby("kind"):
        x = pd.concat([real.assign(y=0), g.assign(y=1)], ignore_index=True)
        Xf = np.column_stack([x[list(HELD2)].fillna(0).to_numpy()] + [(x["symbol"] == sym).to_numpy(float) for sym in C.SYMBOLS])
        clf = make_pipeline(StandardScaler(), LogisticRegression(max_iter=3000, class_weight="balanced"))
        pr = cross_val_predict(clf, Xf, x["y"].to_numpy(), cv=StratifiedKFold(5, shuffle=True, random_state=0), method="predict_proba")[:, 1]
        out[kind] = (pr[len(real):], pr[:len(real)], g["request"].to_numpy())
    return out


def auc(sg, sr):
    return roc_auc_score(np.r_[np.zeros(len(sr)), np.ones(len(sg))], np.r_[sr, sg])


def confirm(d, o):
    """X1 질감 − 조종 (희귀 칸), X2 질감 − 조종 (전체): 요청 평균 부호 뒤집기 양측.
    X3 AUC 질감 − 조종, X4 AUC 질감 − 작성자 (HELD2): OOF 점수 고정, 요청 묶음 재표집 2,000번, p = 2 × min(≥0, ≤0). Holm 4개."""
    cell = d.groupby(["kind", "request", "symbol"]).agg(panel=("panel", "mean"), rare=("rare", "first")).reset_index()
    w = cell.pivot_table(index=["request", "symbol"], columns="kind", values="panel")
    rare = cell.drop_duplicates(["request", "symbol"]).set_index(["request", "symbol"])["rare"]
    rows = []
    for name, use_rare in (("X1", True), ("X2", False)):
        diff = (w["texture"] - w["steer"]).rename("d").reset_index()
        if use_rare:
            diff = diff[rare.loc[list(zip(diff.request, diff.symbol))].to_numpy()]
        est, lo, hi = K.boot(diff["d"], diff["request"])
        rows.append({"test": name, "est": est, "lo": lo, "hi": hi, "p": K.signflip(diff.groupby("request")["d"].mean())})
    reqs = d["request"].unique()
    rng = np.random.default_rng(C.SEED)
    for name, base in (("X3", "steer"), ("X4", "writer")):
        ga, ra, qa = o["texture"]
        gb, rb, qb = o[base]
        obs = auc(ga, ra) - auc(gb, rb)
        bs = []
        for _ in range(2000):
            pick = rng.choice(reqs, len(reqs))
            ia = np.concatenate([np.flatnonzero(qa == r) for r in pick])
            ib = np.concatenate([np.flatnonzero(qb == r) for r in pick])
            bs.append(auc(ga[ia], ra) - auc(gb[ib], rb))
        bs = np.array(bs)
        rows.append({"test": name, "est": obs, "lo": np.quantile(bs, 0.025), "hi": np.quantile(bs, 0.975),
                     "p": min(1.0, 2 * min(np.mean(bs >= 0), np.mean(bs <= 0)))})
    t = pd.DataFrame(rows)
    t["p_holm"] = K.holm(t["p"].to_numpy())
    t["verdict"] = np.where(t["p_holm"] < 0.05, np.where(t["est"] > 0, "검출 (+)", "검출 (-)"), "검출 못 함")
    return t


def main():
    reqs = WT.requests()
    have = WT.raw()
    eps = {}
    for line in (WT.OUT / "episodes_writer.jsonl").read_text().splitlines():
        e = json.loads(line)
        eps[(e["request"], e["symbol"], e["t0"])] = e["path"]
    jobs = []
    for i, sc in enumerate(reqs):
        for sym in C.SYMBOLS:
            st = have.get(f"steer|gpt|{sym}|{sc[0]}")
            for s in WT.starts(sym):
                path = eps.get((sc[0], sym, s.t0))
                if path:
                    jobs += [("writer", s, i, sc, path), ("texture", s, i, sc, path)]
                if st:
                    jobs.append(("steer", s, i, sc, S.parse(st["response"])[0]))
    with ProcessPoolExecutor(48) as pool:
        d = pd.DataFrame([r for res in pool.map(job, jobs, chunksize=2) for r in res])
    real = pd.DataFrame([{"symbol": sym, **held2(p)} for sym in C.SYMBOLS for _, p in E.real_minutes(sym)])
    rare = pd.read_csv(WT.OUT / "rarity.csv")
    d = d.merge(rare, on=["request", "symbol"])
    d["rare"] = d["real_rate"] <= rare["real_rate"].median()
    OUT.mkdir(parents=True, exist_ok=True)
    d.to_csv(OUT / "texture_test_runs.csv", index=False)
    o = oof(d, real)
    summ = d.groupby("kind").agg(paths=("panel", "size"), panel=("panel", "mean"), **{f: (f, "mean") for f in HELD2})
    summ = summ.join(d[d.rare].groupby("kind")["panel"].mean().rename("panel_rare"))
    summ["auc_held2"] = pd.Series({k: auc(g, r) for k, (g, r, _) in o.items()})
    summ = pd.concat([summ, real[list(HELD2)].mean().to_frame("real").T])
    summ.to_csv(OUT / "texture_test_summary.csv")
    print(summ.round(3).to_string())
    t = confirm(d, o)
    t.to_csv(OUT / "texture_test_confirm.csv", index=False)
    print(t.round(4).to_string())


if __name__ == "__main__":
    main()
