"""열두 번째 사전등록: 채널별 질감과 질감 검사 작성자, 테스트 구간 (GPT).

열한 번째 등록에서 질감 (texture.py) 은 시장다움을 주지만 과거에 없던 시나리오 완전 만족을 잃었다 (0.18 → 0.014).
발굴 구간에서 원인은 "과거에 없는 조합은 통째로 빌릴 실제 10초가 없다" 였고, 채널별로 따로 빌리는 질감
(texture2.apply7, 체결 구간은 총량으로만 고르고 그 구간 자신의 |가격 변화| 순위로 짝) 이 둘을 함께 지켰다.
이 등록은 새 시작점에서 그것을 확인한다.

요청·기준표 = 아홉 번째 등록 requests_test6.json (Gemma·Qwen·Claude). 과거 부재 = 열한 번째 등록 history_counts.csv.
시작점 = 6종목 × 테스트 날짜 2개 (새 시드 [0, 2035, 종목 번호]). 조건:
- writer        에이전트 작성자 (writer.episode, 경로 1개)
- texture       writer 경로 + 열 번째 등록 질감 (texture.apply, 4개)
- channel       writer 경로 + 채널별 질감 (texture2.apply7(vol_key=(0,), couple=True), 4개)
- channel_keep  writer 경로 + 채널별 질감 16개 중 분 통계를 가장 덜 바꾼 것 (texture2.keep, 4개, 보고만)
- loop          질감 검사 작성자 (writer3, check 와 제출물에 채널별 질감, 경로 1개)
- steer         이어붙이기 목표값 조종 (아홉 번째 등록 GPT 목표값 응답 재사용, 4개)
판별기 실제 = 테스트 날짜 실제 1분 (정규장 칸, 60초 간격). 주 특징 = HELD3 (이 등록에서 처음 쓰는 6개).

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.novel_test llm --workers 16
    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.novel_test score
"""
from __future__ import annotations

import argparse
import json
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import StratifiedKFold, cross_val_predict
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from . import call
from . import config as C
from . import control as K
from . import heldout as H
from . import steer as S
from . import texture as T
from . import texture2 as T2
from . import windows as W
from . import writer as X
from . import writer2 as Z
from . import writer3 as W3
from . import writer_eval as E
from . import writer_test as WT
from .grid import load
from .texture_test import HELD2, held2

LOG = C.DATA / "novel_test" / "raw.jsonl"
OUT = C.REPORT / "novel_test"
HISTORY = C.REPORT / "novelty" / "history_counts.csv"
PANEL = WT.PANEL
N_RENDER = 4
HELD3 = ("depth_lag1", "side_flip", "spread_run", "zero5", "imb_lead", "vol_lead")


def starts(symbol):
    rng = np.random.default_rng([C.SEED, 2035, C.SYMBOLS.index(symbol)])
    out = []
    for _ in range(2):
        date, slot = C.TEST[rng.integers(len(C.TEST))], int(rng.integers(len(C.SLOTS)))
        lo, hi = W.second(C.SLOTS[slot][0]), W.second(C.SLOTS[slot][1]) - 61
        out.append(W.Start(symbol, date, slot, int(rng.integers(lo + C.PAST_S, hi))))
    return out


def held3(p):
    """이 등록에서 처음 쓰는 시장다움 특징."""
    d = np.diff(p["mid"])
    vol = p["buy"] + p["sell"]
    c = lambda a, b: float(np.corrcoef(a, b)[0, 1]) if np.std(a) > 0 and np.std(b) > 0 else 0.0
    dl = np.diff(np.log(np.maximum(p["depth"], 1e-9)))
    both = (vol[:-1] > 0) & (vol[1:] > 0)
    side = p["buy"] > p["sell"]
    runs, n = [], 1
    for a, b in zip(p["spread"][:-1], p["spread"][1:]):
        if a == b:
            n += 1
        else:
            runs.append(n)
            n = 1
    runs.append(n)
    return {"depth_lag1": c(dl[:-1], dl[1:]),
            "side_flip": float(np.mean(side[:-1][both] != side[1:][both])) if both.any() else 0.0,
            "spread_run": float(np.mean(runs)),
            "zero5": float(np.mean(p["mid"][5::5] - p["mid"][:-5:5] == 0)),
            "imb_lead": c(p["imb"][:-1], d[1:]), "vol_lead": c(vol[:-1], np.abs(d[1:]))}


def raw():
    out = {}
    if LOG.exists():
        for line in LOG.read_text().splitlines():
            r = json.loads(line)
            if r["response"] is not None:
                out[r["key"]] = r
    return out


def llm(workers):
    """GPT: 시작점마다 작성자 (writer) 와 질감 검사 작성자 (loop)."""
    reqs = WT.requests()
    have = raw()
    LOG.parent.mkdir(parents=True, exist_ok=True)
    call.SYSTEM = X.SYSTEM
    X.LOG = LOG
    W3.LOG = LOG
    W3.TEX = "v10"

    def one(job):
        kind, s, i, (sid, text, _) = job
        path, steps = (X.episode if kind == "writer" else W3.episode)(s, i, text, "gpt", have)
        print(kind, sid, s.symbol, s.t0, steps, "rows", len(path or []), flush=True)
        return {"kind": kind, "request": sid, "symbol": s.symbol, "date": s.date, "t0": s.t0, "steps": steps, "path": path}

    jobs = [(k, s, i, sc) for i, sc in enumerate(reqs) for sym in C.SYMBOLS for s in starts(sym) for k in ("writer", "loop")]
    with ThreadPoolExecutor(workers) as pool:
        res = list(pool.map(one, jobs))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "episodes.jsonl").write_text("".join(json.dumps(r) + "\n" for r in res))


def features(p, u):
    return {**E.facts(p, u), **Z.held(p), **held2(p), **held3(p)}


def score_job(a):
    kind, s, i, (sid, text, checks), plan, j = a
    u = H.ref(s.symbol)
    rng = np.random.default_rng([C.SEED, 98, i, C.SYMBOLS.index(s.symbol), s.t0, j])
    if kind == "steer":
        p = H.frame(s, S.generate(s, plan, rng))
    elif kind == "loop":
        W3.TEX = "v10"
        p = W3.render(s, i, plan)[0]
    else:
        p = X.to_frame(s, plan)[0]
        if kind == "texture":
            p = T.apply(s, p, rng)
        elif kind == "channel":
            p = T2.apply7(s, p, rng, vol_key=(0,), couple=True)
        elif kind == "channel_keep":
            p = T2.keep(s, p, rng, lambda s_, p_, r_: T2.apply7(s_, p_, r_, vol_key=(0,), couple=True))
    row = {"kind": kind, "request": sid, "symbol": s.symbol, "t0": s.t0, "j": j}
    for w in PANEL:
        row[w] = H.satisfied(p, checks[w], u, False)
        row[f"full_{w}"] = float(row[w] == 1)
    row["panel"] = np.mean([row[w] for w in PANEL])
    row.update(features(p, u))
    return row


def real_job(a):
    symbol, dates = a
    u = H.ref(symbol)
    out = []
    for date in dates:
        g = load(symbol, date)
        for slot, (lo, hi) in enumerate(C.SLOTS):
            for t in range(W.second(lo) + C.PAST_S, W.second(hi) - 61, 60):
                s = W.Start(symbol, date, slot, t)
                out.append({"symbol": symbol, **features(H.frame(s, {k: g[k][t + 1:t + 61] for k in W.KEYS}), u)})
    return out


def oof(d, real, feats):
    """방법마다 판별기 (실제 1분 대 그 방법) 의 섞은 5겹 교차검증 밖 점수: (방법 점수, 실제 점수)."""
    out = {}
    for kind, g in d.groupby("kind"):
        x = pd.concat([real.assign(y=0), g.assign(y=1)], ignore_index=True)
        Xf = np.column_stack([x[list(feats)].fillna(0).to_numpy()] + [(x["symbol"] == sym).to_numpy(float) for sym in C.SYMBOLS])
        clf = make_pipeline(StandardScaler(), LogisticRegression(max_iter=3000, class_weight="balanced"))
        pr = cross_val_predict(clf, Xf, x["y"].to_numpy(), cv=StratifiedKFold(5, shuffle=True, random_state=0), method="predict_proba")[:, 1]
        out[kind] = (pr[len(real):], pr[:len(real)])
    return out


def auc(sg, sr):
    return roc_auc_score(np.r_[np.zeros(len(sr)), np.ones(len(sg))], np.r_[sr, sg])


def auc_diff(d, o, a, b):
    """AUC a − b, 요청 묶음 재표집 (OOF 점수 고정) 2,000번. 양측 p = 2 × min(재표집 차이 ≥ 0 비율, ≤ 0 비율)."""
    (sa, ra), (sb, rb) = o[a], o[b]
    ga, gb = d[d.kind == a]["request"].to_numpy(), d[d.kind == b]["request"].to_numpy()
    reqs = np.unique(ga)
    rng = np.random.default_rng(C.SEED)
    bs = []
    for _ in range(2000):
        pick = rng.choice(reqs, len(reqs))
        ia = np.concatenate([np.flatnonzero(ga == r) for r in pick])
        ib = np.concatenate([np.flatnonzero(gb == r) for r in pick])
        bs.append(auc(sa[ia], ra) - auc(sb[ib], rb))
    bs = np.array(bs)
    return auc(sa, ra) - auc(sb, rb), np.quantile(bs, 0.025), np.quantile(bs, 0.975), min(1.0, 2 * min(np.mean(bs >= 0), np.mean(bs <= 0)))


def confirm(cell, d, o):
    """Y1 부재 칸 완전 만족 channel − texture, Y3 부재 칸 완전 만족 loop − steer, Y4 전체 칸 패널 loop − writer:
    칸 차이를 요청 평균으로 모아 부호 뒤집기 양측. Y2 HELD3 판별기 AUC writer − channel: auc_diff. Holm 4개, α = 0.05."""
    rows = []
    ab = cell[cell["absent"]]
    for name, a, b, src, col in (("Y1", "channel", "texture", ab, "full"), ("Y3", "loop", "steer", ab, "full"),
                                 ("Y4", "loop", "writer", cell, "panel")):
        w = src.pivot_table(index=["request", "symbol", "writer"], columns="kind", values=col)
        diff = (w[a] - w[b]).rename("d").dropna().reset_index()
        est, lo, hi = K.boot(diff["d"], diff["request"])
        rows.append({"test": name, "est": est, "lo": lo, "hi": hi, "p": K.signflip(diff.groupby("request")["d"].mean())})
    est, lo, hi, p = auc_diff(d, o, "writer", "channel")
    rows.append({"test": "Y2", "est": est, "lo": lo, "hi": hi, "p": p})
    t = pd.DataFrame(rows).set_index("test").loc[["Y1", "Y2", "Y3", "Y4"]].reset_index()
    order = np.argsort(t["p"].to_numpy())
    holm = np.empty(len(t))
    run = 0.0
    for k, idx in enumerate(order):
        run = max(run, min(1.0, (len(t) - k) * t["p"].iloc[idx]))
        holm[idx] = run
    t["holm"] = holm
    t["verdict"] = ["검출 (" + ("+" if e > 0 else "−") + ")" if h < 0.05 else "검출 못 함" for e, h in zip(t["est"], t["holm"])]
    return t


def score():
    reqs = WT.requests()
    old = WT.raw()
    eps = {}
    for line in (OUT / "episodes.jsonl").read_text().splitlines():
        e = json.loads(line)
        eps[(e["kind"], e["request"], e["symbol"], e["t0"])] = e["path"]
    jobs = []
    for i, sc in enumerate(reqs):
        for sym in C.SYMBOLS:
            st = old.get(f"steer|gpt|{sym}|{sc[0]}")
            for s in starts(sym):
                path = eps.get(("writer", sc[0], sym, s.t0))
                if path:
                    jobs.append(("writer", s, i, sc, path, 0))
                    jobs += [(k, s, i, sc, path, j) for k in ("texture", "channel", "channel_keep") for j in range(N_RENDER)]
                if eps.get(("loop", sc[0], sym, s.t0)):
                    jobs.append(("loop", s, i, sc, eps[("loop", sc[0], sym, s.t0)], 0))
                if st:
                    jobs += [("steer", s, i, sc, S.parse(st["response"])[0], j) for j in range(N_RENDER)]
    with ProcessPoolExecutor(48) as pool:
        d = pd.DataFrame(list(pool.map(score_job, jobs, chunksize=4)))
        real = pd.DataFrame([r for rs in pool.map(real_job, [(sym, C.TEST) for sym in C.SYMBOLS]) for r in rs])
        lib = pd.DataFrame([r for rs in pool.map(real_job, [(sym, C.LIBRARY) for sym in C.SYMBOLS]) for r in rs])
    counts = pd.read_csv(HISTORY)
    long = d.melt(id_vars=["kind", "request", "symbol", "t0", "j"], value_vars=[f"full_{w}" for w in PANEL], var_name="writer", value_name="full")
    long["writer"] = long["writer"].str.replace("full_", "")
    cell = long.groupby(["kind", "request", "symbol", "writer"])["full"].mean().reset_index()
    pan = d.groupby(["kind", "request", "symbol"])["panel"].mean().reset_index()
    cell = cell.merge(pan, on=["kind", "request", "symbol"]).merge(counts, on=["request", "symbol", "writer"])
    cell["absent"] = cell["real_full"] == 0
    # 엄격: 세 기준표 모두 부재인 (요청, 종목) 에서 세 기준표를 모두 만족한 경로 비율
    strict_pairs = cell[cell.kind == "writer"].groupby(["request", "symbol"])["absent"].all()
    strict_pairs = set(strict_pairs[strict_pairs].index)
    d["all3"] = d[[f"full_{w}" for w in PANEL]].prod(1)
    st = d[[(r, s) in strict_pairs for r, s in zip(d.request, d.symbol)]]
    o = oof(d, real, HELD3)
    summ = cell[cell.absent].groupby("kind")["full"].mean().rename("novel_one").to_frame()
    summ["novel_strict"] = st.groupby("kind")["all3"].mean()
    summ["panel"] = d.groupby("kind")["panel"].mean()
    summ["auc_held3"] = pd.Series({k: auc(*o[k]) for k in o})
    for name, feats, rl in (("auc_all_test", E.FEATS + Z.HELD_FEATS + HELD2, real), ("auc_held3_library", HELD3, lib)):
        oo = oof(d, rl, feats)
        summ[name] = pd.Series({k: auc(*oo[k]) for k in oo})
    for k in ("writer", "channel", "loop"):
        ab = cell[(cell.kind == k) & cell.absent]
        est, lo, hi = K.boot(ab["full"], ab["request"])
        summ.loc[k, "novel_lo"], summ.loc[k, "novel_hi"] = lo, hi
    OUT.mkdir(parents=True, exist_ok=True)
    d.to_csv(OUT / "novel_test_runs.csv", index=False)
    cell.to_csv(OUT / "novel_test_cells.csv", index=False)
    summ.to_csv(OUT / "novel_test_summary.csv")
    print("absent cells", int(cell[cell.kind == "writer"]["absent"].sum()), "strict pairs", len(strict_pairs))
    print(summ.round(3).to_string())
    t = confirm(cell, d, o)
    t.to_csv(OUT / "novel_test_confirm.csv", index=False)
    print(t.round(4).to_string())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("what", choices=("llm", "score"))
    parser.add_argument("--workers", type=int, default=16)
    a = parser.parse_args()
    llm(a.workers) if a.what == "llm" else score()
