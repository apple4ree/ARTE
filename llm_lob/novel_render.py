"""열세 번째 사전등록: 학습형 렌더러는 과거에 없던 시나리오를 지키면서 더 시장답게 그리나 (테스트 구간, GPT).

열두 번째 등록 뒤 발굴 구간에서: 초 단위 채널 사이 결합이 판별기가 읽는 것이고, 과거에서 채널별로 빌리면 결합이 깨지며
(국소 판별 ~1.0), 함께 빌리면 새로움을 잃었다 (3~6%). 창고 날짜로 학습한 렌더러 (renderer.py, 큰 모델, 안내 없음) 는
writer4 계획을 그려 새로움 18.7% (원래 경로 19.6%) 와 국소 판별 0.928 (채널별 질감 0.997, 조종 0.887) 을 보였다.

요청·기준표 = 아홉 번째 등록 requests_test6.json. 과거 부재 = 열한 번째 등록 history_counts.csv.
시작점 = 6종목 × 테스트 날짜 2개 (새 시드 [0, 2036, 종목 번호]). 작성자 = writer4 (GPT). 조건:
- raw       writer4 경로 그대로 (1)
- channel   writer4 가 check 에서 본 질감 (texture3.apply8 exact, writer4.render, 1)
- renderer  writer4 계획 → 학습형 렌더러 (renderer.render_many, 시드 0, 1)
- steer     아홉 번째 등록 GPT 목표값 + steer.generate (4)
국소 판별 = seqdisc.oof_local, 실제 = 테스트 날짜 실제 1분 (6종목, 정규장 칸, 120초 간격).

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.novel_render llm --workers 16
    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.novel_render score
"""
from __future__ import annotations

import argparse
import json
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor

import numpy as np
import pandas as pd

from . import call
from . import config as C
from . import control as K
from . import heldout as H
from . import novel_test as NT
from . import renderer as R
from . import seqdisc as Q
from . import steer as S
from . import windows as W
from . import writer as X
from . import writer4 as W4
from . import writer_test as WT

LOG = C.DATA / "novel_render" / "raw.jsonl"
OUT = C.REPORT / "novel_render"
PANEL = WT.PANEL
MARGIN = 0.05
REAL_STEP = 120


def starts(symbol):
    rng = np.random.default_rng([C.SEED, 2036, C.SYMBOLS.index(symbol)])
    out = []
    for _ in range(2):
        date, slot = C.TEST[rng.integers(len(C.TEST))], int(rng.integers(len(C.SLOTS)))
        lo, hi = W.second(C.SLOTS[slot][0]), W.second(C.SLOTS[slot][1]) - 61
        out.append(W.Start(symbol, date, slot, int(rng.integers(lo + C.PAST_S, hi))))
    return out


def llm(workers):
    reqs = WT.requests()
    have = {}
    if LOG.exists():
        for line in LOG.read_text().splitlines():
            r = json.loads(line)
            if r["response"] is not None:
                have[r["key"]] = r
    LOG.parent.mkdir(parents=True, exist_ok=True)
    call.SYSTEM = X.SYSTEM
    W4.LOG = LOG
    for sym in C.SYMBOLS:
        W4.real_uneven(sym)

    def one(job):
        s, i, (sid, text, _) = job
        path, steps = W4.episode(s, i, text, "gpt", have)
        print(sid, s.symbol, s.t0, steps, "rows", len(path or []), flush=True)
        return {"request": sid, "symbol": s.symbol, "date": s.date, "t0": s.t0, "i": i, "steps": steps, "path": path}

    with ThreadPoolExecutor(workers) as pool:
        res = list(pool.map(one, [(s, i, sc) for i, sc in enumerate(reqs) for sym in C.SYMBOLS for s in starts(sym)]))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "episodes.jsonl").write_text("".join(json.dumps(r) + "\n" for r in res))


def row_of(kind, s, sid, checks, p, j):
    u = H.ref(s.symbol)
    row = {"kind": kind, "request": sid, "symbol": s.symbol, "t0": s.t0, "j": j}
    for w in PANEL:
        row[w] = H.satisfied(p, checks[w], u, False)
        row[f"full_{w}"] = float(row[w] == 1)
    row["panel"] = np.mean([row[w] for w in PANEL])
    return row, Q.seq(p, u)


def cpu_job(a):
    kind, s, i, (sid, text, checks), plan, j = a
    if kind == "steer":
        p = H.frame(s, S.generate(s, plan, np.random.default_rng([C.SEED, 99, i, C.SYMBOLS.index(s.symbol), s.t0, j])))
    elif kind == "channel":
        p = W4.render(s, i, plan)[0]
    else:
        p = X.to_frame(s, plan)[0]
    return row_of(kind, s, sid, checks, p, j)


def real_job(symbol):
    return Q.real_seqs(symbol, C.TEST, REAL_STEP)


def confirm(cell, d, o):
    """Z1 국소 AUC renderer − channel, Z4 국소 AUC renderer − steer: novel_test.auc_diff (요청 묶음 재표집, 양측).
    Z2 부재 칸 완전 만족 renderer − steer: 요청 평균 부호 뒤집기 양측. Holm 3개, α = 0.05.
    Z3 부재 칸 완전 만족 renderer − raw: 요청 묶음 재표집 95% 하한 > −MARGIN 이면 "비열등" (Holm 밖)."""
    rows = []
    for name, a, b in (("Z1", "renderer", "channel"), ("Z4", "renderer", "steer")):
        est, lo, hi, p = NT.auc_diff(d, o, a, b)
        rows.append({"test": name, "est": est, "lo": lo, "hi": hi, "p": p})
    ab = cell[cell["absent"]]
    w = ab.pivot_table(index=["request", "symbol", "writer"], columns="kind", values="full")
    diff = (w["renderer"] - w["steer"]).rename("d").dropna().reset_index()
    est, lo, hi = K.boot(diff["d"], diff["request"])
    rows.append({"test": "Z2", "est": est, "lo": lo, "hi": hi, "p": K.signflip(diff.groupby("request")["d"].mean())})
    t = pd.DataFrame(rows).set_index("test").loc[["Z1", "Z2", "Z4"]].reset_index()
    order = np.argsort(t["p"].to_numpy())
    holm, run = np.empty(len(t)), 0.0
    for k, idx in enumerate(order):
        run = max(run, min(1.0, (len(t) - k) * t["p"].iloc[idx]))
        holm[idx] = run
    t["holm"] = holm
    t["verdict"] = ["검출 (" + ("+" if e > 0 else "−") + ")" if h < 0.05 else "검출 못 함" for e, h in zip(t["est"], t["holm"])]
    diff = (w["renderer"] - w["raw"]).rename("d").dropna().reset_index()
    est, lo, hi = K.boot(diff["d"], diff["request"])
    z3 = pd.DataFrame([{"test": "Z3", "est": est, "lo": lo, "hi": hi, "p": np.nan, "holm": np.nan,
                        "verdict": "비열등" if lo > -MARGIN else "비열등 못 보임"}])
    return pd.concat([t, z3], ignore_index=True)


def score():
    reqs = WT.requests()
    old = WT.raw()
    eps = {(e["request"], e["symbol"], e["t0"]): e["path"] for e in map(json.loads, (OUT / "episodes.jsonl").read_text().splitlines())}
    jobs, ritems, rmeta = [], [], []
    for i, sc in enumerate(reqs):
        for sym in C.SYMBOLS:
            st = old.get(f"steer|gpt|{sym}|{sc[0]}")
            for s in starts(sym):
                path = eps.get((sc[0], sym, s.t0))
                if path:
                    jobs += [("raw", s, i, sc, path, 0), ("channel", s, i, sc, path, 0)]
                    ritems.append((s, X.to_frame(s, path)[0]))
                    rmeta.append((s, sc))
                if st:
                    jobs += [("steer", s, i, sc, S.parse(st["response"])[0], j) for j in range(4)]
    rendered = R.render_many(ritems, C.SEED)
    res = [row_of("renderer", s, sc[0], sc[2], p, 0) for (s, sc), p in zip(rmeta, rendered)]
    with ProcessPoolExecutor(48) as pool:
        res += list(pool.map(cpu_job, jobs, chunksize=4))
        reals = list(pool.map(real_job, C.SYMBOLS))
    d = pd.DataFrame([r for r, _ in res])
    seqs = [x for _, x in res]
    real = [x for r in reals for x in r]
    real_sym = [sym for sym, r in zip(C.SYMBOLS, reals) for _ in r]
    counts = pd.read_csv(NT.HISTORY)
    long = d.melt(id_vars=["kind", "request", "symbol", "t0", "j"], value_vars=[f"full_{w}" for w in PANEL], var_name="writer", value_name="full")
    long["writer"] = long["writer"].str.replace("full_", "")
    cell = long.groupby(["kind", "request", "symbol", "writer"])["full"].mean().reset_index().merge(counts, on=["request", "symbol", "writer"])
    cell["absent"] = cell["real_full"] == 0
    strict = cell[cell.kind == "raw"].groupby(["request", "symbol"])["absent"].all()
    strict = set(strict[strict].index)
    d["all3"] = d[[f"full_{w}" for w in PANEL]].prod(1)
    o = {}
    summ = cell[cell.absent].groupby("kind")["full"].mean().rename("novel_one").to_frame()
    summ["novel_strict"] = d[[(r, s) in strict for r, s in zip(d.request, d.symbol)]].groupby("kind")["all3"].mean()
    summ["panel"] = d.groupby("kind")["panel"].mean()
    for kind in summ.index:
        idx = np.flatnonzero(d["kind"].to_numpy() == kind)
        o[kind] = Q.oof_local([seqs[k] for k in idx], d["symbol"].to_numpy()[idx], real, real_sym, C.SYMBOLS)
        summ.loc[kind, "auc_local"] = Q.auc(*o[kind])
    for k in ("raw", "renderer", "channel"):
        ab = cell[(cell.kind == k) & cell.absent]
        est, lo, hi = K.boot(ab["full"], ab["request"])
        summ.loc[k, "novel_lo"], summ.loc[k, "novel_hi"] = lo, hi
    OUT.mkdir(parents=True, exist_ok=True)
    d.to_csv(OUT / "novel_render_runs.csv", index=False)
    cell.to_csv(OUT / "novel_render_cells.csv", index=False)
    summ.to_csv(OUT / "novel_render_summary.csv")
    print("absent cells", int(cell[cell.kind == "raw"]["absent"].sum()), "strict pairs", len(strict))
    print(summ.round(3).to_string())
    t = confirm(cell, d, o)
    t.to_csv(OUT / "novel_render_confirm.csv", index=False)
    print(t.round(4).to_string())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("what", choices=("llm", "score"))
    parser.add_argument("--workers", type=int, default=16)
    a = parser.parse_args()
    llm(a.workers) if a.what == "llm" else score()
