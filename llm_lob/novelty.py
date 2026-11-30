"""열한 번째 사전등록 (분석 전용, LLM 호출 없음): 과거에 없던 시나리오를 실제로 만들었나.

과거 = 우리가 가진 모든 날짜 (NVDA·MSFT 20일, 새 종목 15일) 의 정규장 전체, 5초 간격 1분 창 (종목당 약 9만 개).
칸 = (요청, 종목, 기준표 작성자). 아홉 번째 등록 요청 24개 × 6종목 × 작성자 3 (Gemma·Qwen·Claude).
- 과거 부재 칸: 그 기준표의 모든 항목을 만족하는 실제 1분 창이 0개.
- 완전 만족: 생성 경로가 그 기준표의 모든 항목을 만족.
방법 = 아홉·열 번째 등록 테스트 경로: writer (1개), texture (4개, 시드 95), steer (4개, 시드 92).
새로움 거리: 경로를 10초 칸 6개 × (움직임·출렁임·스프레드·잔량·체결량·매도 비율) 36차원으로 (종목 보통 값 단위, 실제 창의 표준편차로
나눔), 같은 종목 실제 창(10초 간격)까지의 최근접 거리. 기준 = 실제 테스트 1분이 다른 실제 창(같은 날 ±60초 제외)까지의 최근접 거리.

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.novelty
"""
from __future__ import annotations

import json
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache

import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view as sw
from sklearn.neighbors import NearestNeighbors

from . import config as C
from . import control as K
from . import heldout as H
from . import steer as S
from . import texture as T
from . import writer as X
from . import writer_test as WT
from .grid import load

STEP = 5
OUT = C.REPORT / "novelty"
SESSION = 23_400


def dates(symbol):
    return [d for d in C.LIBRARY + C.DEV + C.TEST if (C.DATA / "grid" / f"{symbol}_{d}.npz").exists()]


@lru_cache(maxsize=None)
def arrays(symbol, date):
    g = load(symbol, date)
    bid, ask = g["bid_q"].sum(1), g["ask_q"].sum(1)
    return {"mid": (g["bid_px"][:, 0] + g["ask_px"][:, 0]) / 2, "spread": (g["ask_px"][:, 0] - g["bid_px"][:, 0]).astype(float),
            "depth": bid + ask, "imb": (bid - ask) / (bid + ask), "buy": g["buy"], "sell": g["sell"]}


def starts_all():
    return np.arange(0, SESSION - 61, STEP)


def item_vector(arr, t, item, u):
    """실제 창들(시작 t 배열)의 항목 만족 여부 (bool 배열). heldout.stat 과 같은 정의 (구간 (a, b], 초 1 = t+1)."""
    n, a, b, op, x = item
    mid = arr["mid"]
    if n in ("move", "absmove"):
        v = (mid[t + b] - mid[t + a]) / u["move"]
        v = np.abs(v) if n == "absmove" else v
    elif n in ("range", "drawdown", "runup", "lowtime", "hightime", "changes"):
        w = sw(mid, b - a + 1)[t + a]                       # 초 a..b 의 중간가
        if n == "range":
            v = (w.max(1) - w.min(1)) / u["move"]
        elif n == "drawdown":
            v = (np.maximum.accumulate(w, 1) - w).max(1) / u["move"]
        elif n == "runup":
            v = (w - np.minimum.accumulate(w, 1)).max(1) / u["move"]
        elif n == "lowtime":
            v = a + w.argmin(1)
        elif n == "hightime":
            v = a + w.argmax(1)
        else:
            v = (np.diff(w, axis=1) != 0).mean(1) / u["changes"]
    else:
        def win(key):
            return sw(arr[key], b - a)[t + a + 1]           # 초 a+1..b
        if n == "spread":
            v = win("spread").mean(1) / u["spread"]
        elif n == "depth":
            v = np.median(win("depth"), 1) / u["depth"]
        elif n == "imbalance":
            v = win("imb").mean(1)
        elif n == "tradesec":
            v = ((win("buy") + win("sell")) > 0).mean(1) / u["tradesec"]
        else:
            buy, sell = win("buy").sum(1), win("sell").sum(1)
            if n == "vol":
                v = (buy + sell) / (u["vol"] * (b - a) / 10)
            else:                                           # sellshare
                v = np.where(buy + sell > 0, sell / np.maximum(buy + sell, 1e-9), 0.5)
    return v <= x if op == "<=" else v >= x


def history_counts(job):
    """한 종목: 칸 (요청, 작성자) 마다 모든 항목을 만족하는 실제 창 수."""
    symbol, reqs = job
    u = H.ref(symbol)
    t = starts_all()
    out = {(sid, w): 0 for sid, _, checks in reqs for w in checks}
    n_windows = 0
    for d in dates(symbol):
        arr = arrays(symbol, d)
        n_windows += len(t)
        for sid, _, checks in reqs:
            for w, check in checks.items():
                ok = np.ones(len(t), bool)
                for item in check:
                    ok &= item_vector(arr, t, item, u)
                    if not ok.any():
                        break
                out[(sid, w)] += int(ok.sum())
    return symbol, n_windows, out


def seg_features(mid, spread, depth, buy, sell, u):
    """경로 (mid 61, 나머지 60) → 36차원."""
    f = []
    for a in range(0, 60, 10):
        m = mid[a:a + 11]
        bv, sv = buy[a:a + 10].sum(), sell[a:a + 10].sum()
        f += [(m[-1] - m[0]) / u["move"], (m.max() - m.min()) / u["move"], spread[a:a + 10].mean() / u["spread"],
              np.median(depth[a:a + 10]) / u["depth"], (bv + sv) / u["vol"], sv / (bv + sv) if bv + sv > 0 else 0.5]
    return np.array(f)


@lru_cache(maxsize=None)
def real_features(symbol):
    """같은 종목 실제 창 (10초 간격) 의 36차원과 (날짜, 시작)."""
    u = H.ref(symbol)
    feats, keys = [], []
    for d in dates(symbol):
        arr = arrays(symbol, d)
        for t in range(0, SESSION - 61, 10):
            feats.append(seg_features(arr["mid"][t:t + 61], arr["spread"][t + 1:t + 61], arr["depth"][t + 1:t + 61],
                                      arr["buy"][t + 1:t + 61], arr["sell"][t + 1:t + 61], u))
            keys.append((d, t))
    return np.array(feats), keys


def path_job(a):
    """생성 경로 하나: 작성자별 완전 만족, 36차원."""
    kind, s, i, (sid, _, checks), plan, j = a
    u = H.ref(s.symbol)
    if kind == "writer":
        p = X.to_frame(s, plan)[0]
    elif kind == "texture":
        p = T.apply(s, X.to_frame(s, plan)[0], np.random.default_rng([C.SEED, 95, i, C.SYMBOLS.index(s.symbol), s.t0, j]))
    else:
        p = H.frame(s, S.generate(s, plan, np.random.default_rng([C.SEED, 92, i, C.SYMBOLS.index(s.symbol), s.t0, j])))
    row = {"kind": kind, "request": sid, "symbol": s.symbol, "t0": s.t0, "j": j}
    for w, check in checks.items():
        row[f"full_{w}"] = float(H.satisfied(p, check, u, False) == 1)
    feat = seg_features(p["mid"], p["spread"], p["depth"], p["buy"], p["sell"], u)
    return row, feat


def nn_distance(job):
    """종목 하나: 생성 경로 특징과 실제 테스트 1분의 최근접 실제 창 거리 (실제 창 표준편차로 나눈 공간)."""
    symbol, feats, real_test = job
    R, keys = real_features(symbol)
    sd = R.std(0) + 1e-9
    nn = NearestNeighbors(n_neighbors=1).fit(R / sd)
    gen = nn.kneighbors(np.asarray(feats) / sd)[0][:, 0] if len(feats) else np.array([])
    # 기준: 실제 테스트 1분 (생성 시작점과 같은 시작) 의 최근접, 같은 날 ±60초 창은 제외
    nn20 = NearestNeighbors(n_neighbors=20).fit(R / sd)
    base = []
    for d, t in real_test:
        arr = arrays(symbol, d)
        q = seg_features(arr["mid"][t:t + 61], arr["spread"][t + 1:t + 61], arr["depth"][t + 1:t + 61],
                         arr["buy"][t + 1:t + 61], arr["sell"][t + 1:t + 61], H.ref(symbol)) / sd
        dist, idx = nn20.kneighbors(q[None, :])
        for dd, ii in zip(dist[0], idx[0]):
            kd, kt = keys[ii]
            if not (kd == d and abs(kt - t) <= 60):
                base.append(dd)
                break
    return symbol, gen, np.array(base)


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
                    jobs.append(("writer", s, i, sc, path, 0))
                    jobs += [("texture", s, i, sc, path, j) for j in range(4)]
                if st:
                    jobs += [("steer", s, i, sc, S.parse(st["response"])[0], j) for j in range(4)]
    with ProcessPoolExecutor(48) as pool:
        hist = list(pool.map(history_counts, [(sym, reqs) for sym in C.SYMBOLS]))
        res = list(pool.map(path_job, jobs, chunksize=4))
        d = pd.DataFrame([r for r, _ in res])
        feats = [f for _, f in res]
        real_test = {sym: sorted({(s.date, s.t0) for s in WT.starts(sym)}) for sym in C.SYMBOLS}
        nn = list(pool.map(nn_distance, [(sym, [feats[k] for k in np.flatnonzero(d["symbol"].to_numpy() == sym)], real_test[sym])
                                         for sym in C.SYMBOLS]))
    counts = pd.DataFrame([{"symbol": sym, "request": sid, "writer": w, "real_full": c, "windows": n}
                           for sym, n, out in hist for (sid, w), c in out.items()])
    for sym, gen, base in nn:
        d.loc[d["symbol"] == sym, "nn_dist"] = gen
        d.loc[d["symbol"] == sym, "nn_base_median"] = np.median(base)
    OUT.mkdir(parents=True, exist_ok=True)
    counts.to_csv(OUT / "history_counts.csv", index=False)
    d.to_csv(OUT / "novelty_runs.csv", index=False)
    # 칸 단위로 펼침: (방법, 요청, 종목, 작성자) 완전 만족률
    long = d.melt(id_vars=["kind", "request", "symbol", "t0", "j"], value_vars=[f"full_{w}" for w in WT.PANEL], var_name="writer", value_name="full")
    long["writer"] = long["writer"].str.replace("full_", "")
    cell = long.groupby(["kind", "request", "symbol", "writer"])["full"].mean().reset_index().merge(counts, on=["request", "symbol", "writer"])
    cell["absent"] = cell["real_full"] == 0
    cell.to_csv(OUT / "novelty_cells.csv", index=False)
    summ = cell.groupby(["kind", "absent"])["full"].agg(["size", "mean"]).unstack()
    print("absent cells:", int(counts.eq(0)["real_full"].sum()), "of", len(counts), "| requests with any absent cell:",
          counts[counts.real_full == 0]["request"].nunique())
    print(summ.round(3).to_string())
    print(d.groupby("kind")[["nn_dist"]].median().join(d.groupby("kind")["nn_base_median"].median()).round(3).to_string())
    t = confirm(cell, d)
    t.to_csv(OUT / "novelty_confirm.csv", index=False)
    print(t.round(4).to_string())


def confirm(cell, d):
    """N1: 과거 부재 칸에서 작성자 완전 만족률 (요청 묶음 재표집 95% 하한 > 0 → 지지).
    N2: 부재 칸에서 작성자 − 조종, N3: 부재 칸에서 질감 − 조종 (요청 평균 부호 뒤집기 양측, Holm 2개).
    N4 (보고만): 새로움 거리 중앙값 / 실제 기준 중앙값."""
    ab = cell[cell["absent"]]
    w = ab.pivot_table(index=["request", "symbol", "writer"], columns="kind", values="full").reset_index()
    rows = []
    est, lo, hi = K.boot(w["writer"], w["request"])
    rows.append({"test": "N1", "est": est, "lo": lo, "hi": hi, "p": np.nan, "verdict": "지지" if lo > 0 else "지지 못 함"})
    tt = []
    for name, a in (("N2", "writer"), ("N3", "texture")):
        diff = (w[a] - w["steer"])
        est, lo, hi = K.boot(diff, w["request"])
        tt.append({"test": name, "est": est, "lo": lo, "hi": hi, "p": K.signflip(diff.groupby(w["request"]).mean())})
    tt = pd.DataFrame(tt)
    tt["p_holm"] = K.holm(tt["p"].to_numpy())
    tt["verdict"] = np.where(tt["p_holm"] < 0.05, np.where(tt["est"] > 0, "검출 (+)", "검출 (-)"), "검출 못 함")
    for kind in ("writer", "texture", "steer"):
        g = d[d["kind"] == kind]
        rows.append({"test": f"N4_{kind}", "est": float(np.median(g["nn_dist"]) / np.median(g["nn_base_median"])),
                     "lo": np.nan, "hi": np.nan, "p": np.nan, "verdict": "보고만"})
    return pd.concat([pd.DataFrame(rows[:1]), tt, pd.DataFrame(rows[1:])], ignore_index=True)


if __name__ == "__main__":
    main()
