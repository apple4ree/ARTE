"""레드팀 지적에 대한 보조 분석 (탐색, 사전등록 밖). 등록된 판정은 바꾸지 않고, 원고에 민감도로 보고한다.

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.redteam_checks thirteen   (1·2·4번: ⑬ 같은 수 비교, 판별기 시드, 내용·분 판별, 작성자별 새로움)
    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.redteam_checks coupling   (3번: 결합 진단을 개발 날짜로 + 한 채널 밀기 대조군)
    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.redteam_checks usecase    (5번: 쓸모 예시 요청별)

1. 판별기는 방법마다 따로 학습되므로 생성 경로 수가 다르면 AUC 가 달라진다. 조종은 시작점마다 4개 (1,152) 였다 →
   시작점마다 1개 (j = 0, 288) 로 맞춘다. 판별기 학습 시드 0·1·2 로 편차를 본다.
2. 국소 판별은 조각 안 수준을 뺀다. 내용 판별 (10초 칸 6개 × 6통계, 로그회귀) 과 분 전체 판별 (seqdisc.oof) 도 보고한다.
3. 결합 진단을 개발 날짜만으로: 계획 = 개발 날짜 앞 3일, 판별기 실제 = 개발 날짜 뒤 2일 (NVDA·MSFT). 대조군: 빌리지 않고 같은 실제 1분 안에서
   한 채널만 2초 밀기 (결합만 깨짐, 조각은 그대로 실제).
4. ⑬ 새로움을 기준표 작성자별로, 경로 단위 얻음·잃음.
5. 쓸모 예시의 새 시나리오 미체결이 어느 요청에서 나왔나.
"""
from __future__ import annotations

import json
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd

from . import config as C
from . import heldout as H
from . import novel_render as NR
from . import renderer as R
from . import seqdisc as Q
from . import steer as S
from . import texture3 as T3
from . import windows as W
from . import writer as X
from . import writer_test as WT
from .grid import load

OUT = C.REPORT / "redteam"
PANEL = WT.PANEL


def content_auc(gen, gen_sym, real, real_sym, symbols):
    from sklearn.linear_model import LogisticRegression
    from sklearn.model_selection import StratifiedKFold, cross_val_predict
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    x = np.column_stack([np.nan_to_num(np.stack(list(real) + list(gen)))] +
                        [np.array([float(a == b) for a in list(real_sym) + list(gen_sym)]) for b in symbols])
    y = np.r_[np.zeros(len(real)), np.ones(len(gen))]
    clf = make_pipeline(StandardScaler(), LogisticRegression(max_iter=3000, class_weight="balanced"))
    pr = cross_val_predict(clf, x, y, cv=StratifiedKFold(5, shuffle=True, random_state=0), method="predict_proba")[:, 1]
    return Q.auc(pr[len(real):], pr[:len(real)])


def real_both(symbol, dates, step):
    u = H.ref(symbol)
    out = []
    for date in dates:
        g = load(symbol, date)
        for slot, (lo, hi) in enumerate(C.SLOTS):
            for t in range(W.second(lo) + C.PAST_S, W.second(hi) - 61, step):
                p = H.frame(W.Start(symbol, date, slot, t), {k: g[k][t + 1:t + 61] for k in W.KEYS})
                out.append((Q.seq(p, u), Q.content(p, u)))
    return out


def thirteen_job(a):
    kind, s, i, sc, plan, j = a
    if kind == "steer":
        p = H.frame(s, S.generate(s, plan, np.random.default_rng([C.SEED, 99, i, C.SYMBOLS.index(s.symbol), s.t0, j])))
    elif kind == "channel":
        from . import writer4 as W4
        p = W4.render(s, i, plan)[0]
    else:
        p = X.to_frame(s, plan)[0]
    u = H.ref(s.symbol)
    return kind, s.symbol, Q.seq(p, u), Q.content(p, u)


def thirteen():
    reqs = WT.requests()
    old = WT.raw()
    eps = {(e["request"], e["symbol"], e["t0"]): e["path"] for e in map(json.loads, (NR.OUT / "episodes.jsonl").read_text().splitlines())}
    jobs, items = [], []
    for i, sc in enumerate(reqs):
        for sym in C.SYMBOLS:
            st = old.get(f"steer|gpt|{sym}|{sc[0]}")
            for s in NR.starts(sym):
                path = eps.get((sc[0], sym, s.t0))
                if path:
                    jobs += [("raw", s, i, sc, path, 0), ("channel", s, i, sc, path, 0)]
                    items.append((s, X.to_frame(s, path)[0]))
                if st:
                    jobs += [("steer_all" if j else "steer_j0", s, i, sc, S.parse(st["response"])[0], j) for j in range(4)]
    jobs = [(("steer" if k.startswith("steer") else k), s, i, sc, p, j) + (k,) for k, s, i, sc, p, j in jobs]
    with ProcessPoolExecutor(48) as pool:
        res = list(pool.map(thirteen_job, [a[:6] for a in jobs], chunksize=4))
        reals = list(pool.map(real_both, C.SYMBOLS, [C.TEST] * len(C.SYMBOLS), [NR.REAL_STEP] * len(C.SYMBOLS)))
    tags = [a[6] for a in jobs]
    groups = {"raw": [], "channel": [], "steer_j0": [], "steer_4": []}
    for tag, (kind, sym, sq, ct) in zip(tags, res):
        if kind in ("raw", "channel"):
            groups[kind].append((sym, sq, ct))
        else:
            groups["steer_4"].append((sym, sq, ct))
            if tag == "steer_j0":
                groups["steer_j0"].append((sym, sq, ct))
    rendered = R.render_many(items, C.SEED)
    groups["renderer"] = [(s.symbol, Q.seq(q, H.ref(s.symbol)), Q.content(q, H.ref(s.symbol))) for (s, _), q in zip(items, rendered)]
    real = [x for r in reals for x, _ in r]
    real_c = [c for r in reals for _, c in r]
    real_sym = [sym for sym, r in zip(C.SYMBOLS, reals) for _ in r]
    rows = []
    base = C.SEED
    for kind, g in groups.items():
        syms, sq, ct = [x[0] for x in g], [x[1] for x in g], [x[2] for x in g]
        row = {"kind": kind, "n": len(g)}
        for sd in (0, 1, 2):
            C.SEED = base + sd
            row[f"local_seed{sd}"] = Q.auc(*Q.oof_local(sq, syms, real, real_sym, C.SYMBOLS))
        C.SEED = base
        row["minute"] = Q.auc(*Q.oof(sq, syms, real, real_sym, C.SYMBOLS))
        row["content"] = content_auc(ct, syms, real_c, real_sym, C.SYMBOLS)
        rows.append(row)
        print(row, flush=True)
    t = pd.DataFrame(rows)
    t["local_mean"] = t[[f"local_seed{s}" for s in (0, 1, 2)]].mean(1)
    t["local_sd"] = t[[f"local_seed{s}" for s in (0, 1, 2)]].std(1)
    OUT.mkdir(parents=True, exist_ok=True)
    t.to_csv(OUT / "thirteen_matched.csv", index=False)
    # 4. 작성자별 새로움, 경로 단위 얻음·잃음
    cell = pd.read_csv(NR.OUT / "novel_render_cells.csv")
    ab = cell[cell["absent"]]
    per = ab.pivot_table(index="writer", columns="kind", values="full", aggfunc="mean")
    per.to_csv(OUT / "thirteen_per_writer.csv")
    runs = pd.read_csv(NR.OUT / "novel_render_runs.csv")
    hist = pd.read_csv(NR.NT.HISTORY).set_index(["request", "symbol", "writer"])["real_full"]
    gain = lose = 0
    for w in PANEL:
        a_ = runs[runs.kind == "raw"].set_index(["request", "symbol", "t0"])[f"full_{w}"]
        b_ = runs[runs.kind == "renderer"].set_index(["request", "symbol", "t0"])[f"full_{w}"]
        m = [hist[(q, y, w)] == 0 for q, y, _ in a_.index]
        a_, b_ = a_[m], b_.loc[a_[m].index]
        gain += int(((b_ == 1) & (a_ == 0)).sum())
        lose += int(((b_ == 0) & (a_ == 1)).sum())
    pd.DataFrame([{"renderer_solves_raw_fails": gain, "raw_solves_renderer_fails": lose}]).to_csv(OUT / "thirteen_gain_loss.csv", index=False)
    print(per.round(3).to_string())
    print("gain", gain, "lose", lose)


def shifted(g, t0, keys, lag):
    """t0 다음 60초. keys 채널만 lag 초 뒤의 실제 값 (같은 실제 1분 근처, 빌리지 않음)."""
    x = {k: g[k][t0 + 1:t0 + 61] for k in W.KEYS}
    for k in keys:
        x[k] = g[k][t0 + 1 + lag:t0 + 61 + lag]
    return x


def coupling_job(a):
    sym, date, t0 = a
    g = load(sym, date)
    s = W.Start(sym, date, 0, t0)
    u = H.ref(sym)
    p = H.frame(s, {k: g[k][t0 + 1:t0 + 61] for k in W.KEYS})
    q = T3.apply8(s, p, np.random.default_rng(t0), exact=True)
    row = {"real": Q.seq(p, u), "channel": Q.seq(q, u), "joint": Q.seq(T3.apply_joint(s, p, np.random.default_rng(t0)), u)}
    for name, keys in (("price", ("bid_px", "ask_px")), ("volume", ("buy", "sell")), ("depth", ("bid_q", "ask_q"))):
        row[f"shift2_{name}"] = Q.seq(H.frame(s, shifted(g, t0, keys, 2)), u)
    r = {k: v.copy() for k, v in p.items()}
    r["imb"] = q["imb"]
    row["only_imb"] = Q.seq(r, u)
    return sym, row


def real_excluding(job):
    """개발 날짜 실제 1분 (60초 간격) 중 계획 1분과 겹치는 것 (같은 날 시작 시각 차이 < 63초) 을 뺀 것."""
    symbol, days, plans = job
    u = H.ref(symbol)
    out = []
    for date in days:
        g = load(symbol, date)
        taken = np.array([t0 for d, t0 in plans if d == date])
        for slot, (lo, hi) in enumerate(C.SLOTS):
            for t in range(W.second(lo) + C.PAST_S, W.second(hi) - 61, 60):
                if len(taken) and np.abs(taken - t).min() < 63:
                    continue
                out.append(Q.seq(H.frame(W.Start(symbol, date, slot, t), {k: g[k][t + 1:t + 61] for k in W.KEYS}), u))
    return out


def coupling():
    """판별기 실제 = 개발 날짜 5일 전부 (계획 1분과 겹치는 것만 뺌). 처음 판 (앞 3일 계획 대 뒤 2일 실제) 은 실제 대 실제가 0.887 로,
    날짜 차이를 배워 바닥이 너무 높았다 (coupling_dev_split.csv)."""
    syms = ("NVDA", "MSFT")
    plan_days = C.DEV
    jobs = [(sym, d, t0) for sym in syms for d in plan_days for lo, hi in C.SLOTS for t0 in range(W.second(lo) + 47, W.second(hi) - 63, 300)]
    items = [(W.Start(sym, d, 0, t0), R.frame_at(R.arrays(sym, d), t0)) for sym, d, t0 in jobs]
    rendered = R.render_many(items, C.SEED)
    with ProcessPoolExecutor(16) as pool:
        res = list(pool.map(coupling_job, jobs, chunksize=4))
        reals = list(pool.map(real_excluding, [(sym, C.DEV, [(d, t0) for y, d, t0 in jobs if y == sym]) for sym in syms]))
    real = [x for r in reals for x in r]
    rs = [s for s, r in zip(syms, reals) for _ in r]
    gs = [sym for sym, _ in res]
    for (sym, row), (s, _), q in zip(res, items, rendered):
        row["renderer"] = Q.seq(q, H.ref(s.symbol))
    out = []
    for kind in ("real", "shift2_price", "shift2_volume", "shift2_depth", "only_imb", "channel", "joint", "renderer"):
        out.append({"kind": kind, "n": len(res), "n_real": len(real), "auc_local": Q.auc(*Q.oof_local([r[kind] for _, r in res], gs, real, rs, syms))})
        print(out[-1], flush=True)
    OUT.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(out).to_csv(OUT / "coupling_dev.csv", index=False)


def usecase():
    d = pd.read_csv(C.REPORT / "usecase2" / "usecase2_rows.csv")
    reqs = {r[0]: r[1] for r in WT.requests()}
    nov = d[(d["kind"] == "gpt_renderer") & (d["novel"] == 1)]
    t = nov.groupby("request").agg(n=("unfilled", "size"), unfilled=("unfilled", "sum")).sort_values("unfilled", ascending=False)
    t["text"] = [reqs[q][:90] for q in t.index]
    OUT.mkdir(parents=True, exist_ok=True)
    t.to_csv(OUT / "usecase_by_request.csv")
    print(t.to_string())


if __name__ == "__main__":
    {"thirteen": thirteen, "coupling": coupling, "usecase": usecase}[sys.argv[1]]()
