"""채점. 원본 응답을 다시 읽어 보정·대체를 똑같이 재현하고, 실제 미래와 비교한다. 미래는 여기서만 연다.

    .venv/bin/python -m llm_lob.score --split dev

주 지표: 10초 뒤 중간가 변화(틱)의 fair CRPS.
  K≥2: mean|xk−y| − Σ_{k≠l}|xk−xl| / (2K(K−1)).  K=1(상태 유지): |x−y|. 음수가 나와도 자르지 않는다.
이득 (방법 M = gpt, claude, retrieval):  G추가 = L(A0) − L(A1),  G교체 = L(A2) − L(A1).  양수면 실제 과거가 낫다.
확증 비교 4개 = 두 LLM × (G추가, G교체), 10초 중간가. 날짜 묶음 부호 뒤집기 검정 + Holm. 나머지는 보조.
신뢰구간: 거래일 묶음 재표집 2,000번 (같은 날 두 종목·모든 조건·반복을 함께).
분포 거리: 종목별 Wasserstein 을 구해 종목 평균.
보조: H3 방향 회귀(5초 Δ중간가 ~ 현재 불균형 + 입력 과거 30초 추세 + 종목), H6 움직임 크기 비율(10초 |Δ| 생성/실제),
H7 변동성 반응(10초 |Δ| ~ 입력 과거 30초 변동성 + 종목), 교체 반응(D ~ X), 날짜 하나 빼기. 실제 기준값은 창고 전체 회귀.
위험 지표: 경로별 10초 |Δ중간가| 95% 분위수의 생성/실제 비율 (a_scale 의 q95_ratio).
고르기(a_select): 같은 후보 K개에 LLM 확률 vs 균등 확률. 후보 혼합의 정확한 CRPS = Σw|x−y| − ½ΣΣww'|x−x'|.
  S1 고르기 − 쓰기 A1, S2 고르기 − 균등 고르기 (LLM 판단의 기여), 참고로 고르기 − 검색 A1.
"""
from __future__ import annotations

import argparse
import itertools
import json

import numpy as np
import pandas as pd
from scipy.stats import wasserstein_distance

from . import config as C
from . import prompt as P
from . import windows as W
from .baselines import candidates, persistence, retrieval, retrieval_rollout, shown_order
from .grid import load, units
from .repair import repair
from .run import records, run_dir

H_A, H_B = (1, 5, 10), (10, 20, 30, 40, 50, 60)
SELECT_DRAWS = 200   # 고르기·균등의 분포 표·크기 비율용 표본 수 (CRPS 비교는 정확 계산)
RESP_H = 5      # H3 방향 회귀의 시간 길이. 창고에서 불균형 기울기가 1·5초엔 잡히고 10초엔 안 잡혀서 5초.
DIST = ("spread", "imb", "depth")
FAMILIES = tuple(C.MODELS) + ("retrieval",)


def feats(rows):
    bq, aq = np.asarray(rows["bid_q"]).sum(-1), np.asarray(rows["ask_q"]).sum(-1)
    bp, ap = np.asarray(rows["bid_px"])[:, 0], np.asarray(rows["ask_px"])[:, 0]
    return {"mid": (bp + ap) / 2, "spread": ap - bp, "imb": (bq - aq) / (bq + aq), "depth": bq + aq}


def raw_feats(seconds, ref, unit):
    """원본 그대로(고치지 않고). 첫 단계를 그 쪽 1호가로 본다. 계산 못 하면 NaN."""
    out = {k: np.full(C.FUTURE_S, np.nan) for k in ("mid",) + DIST}
    for i, s in enumerate((seconds or [])[:C.FUTURE_S]):
        if s["bid"] and s["ask"]:
            bq, aq = sum(q for _, q in s["bid"]) * unit, sum(q for _, q in s["ask"]) * unit
            b, a = s["bid"][0][0] + ref, s["ask"][0][0] + ref
            out["mid"][i], out["spread"][i], out["depth"][i] = (b + a) / 2, a - b, bq + aq
            out["imb"][i] = (bq - aq) / (bq + aq) if bq + aq else np.nan
    return out


def crps(x, y, fair=True):
    """fair=True: 무작위 표본(LLM 생성)으로 보고 분포의 CRPS 를 편향 없이 추정 (1/(2K(K−1))).
    fair=False: 정해진 집합(검색 기준선)을 균등 분포로 보고 그 분포의 정확한 CRPS (1/(2K²))."""
    x = np.asarray(x, float)
    k = len(x)
    if k == 1:
        return abs(x[0] - y)
    return np.abs(x - y).mean() - np.abs(x[:, None] - x[None, :]).sum() / (2 * k * (k - 1 if fair else k))


def day(sid):
    return sid.split("_")[1]


def boot(values, days, n=2000):
    """평균과 거래일 묶음 재표집 95% 구간."""
    v, d = np.asarray(values, float), np.asarray(days)
    keep = ~np.isnan(v)
    v, d = v[keep], d[keep]
    if not len(v):
        return np.nan, np.nan, np.nan
    names = np.unique(d)
    sums = np.array([v[d == c].sum() for c in names])
    counts = np.array([(d == c).sum() for c in names])
    pick = np.random.default_rng(C.SEED).integers(len(names), size=(n, len(names)))
    return v.mean(), *np.quantile(sums[pick].sum(1) / counts[pick].sum(1), [0.025, 0.975])


def signflip_p(values, days):
    """날짜 평균에 부호 뒤집기 (날짜 10개면 1,024가지 전부). 양측."""
    v, d = np.asarray(values, float), np.asarray(days)
    keep = ~np.isnan(v)
    v, d = v[keep], d[keep]
    if not len(v):
        return np.nan
    means = np.array([v[d == c].mean() for c in np.unique(d)])
    obs = abs(means.mean())
    flips = np.array(list(itertools.product((1, -1), repeat=len(means))))
    return float((np.abs((flips * means).mean(1)) >= obs - 1e-12).mean())


def holm(p):
    p = np.asarray(p)
    order = np.argsort(p)
    adj = np.empty_like(p)
    running = 0.0
    for rank, i in enumerate(order):
        running = max(running, (len(p) - rank) * p[i])
        adj[i] = min(running, 1.0)
    return adj


def ols(y, X):
    return np.linalg.lstsq(X, y, rcond=None)[0]


def boot_coef(df, ycol, xcols, n=2000):
    """종목 고정효과 + xcols 회귀. 계수와 날짜 재표집 95% 구간."""
    def fit(d):
        X = np.column_stack([d[xcols].to_numpy(float)] + [(d["symbol"] == s).to_numpy(float) for s in C.SYMBOLS])
        return ols(d[ycol].to_numpy(float), X)[:len(xcols)]
    est = fit(df)
    days = df["day"].unique()
    rng = np.random.default_rng(C.SEED)
    draws = np.array([fit(pd.concat([df[df["day"] == x] for x in rng.choice(days, len(days))])) for _ in range(n)])
    lo, hi = np.quantile(draws, [0.025, 0.975], axis=0)
    return {c: (est[i], lo[i], hi[i]) for i, c in enumerate(xcols)}


def wasserstein_by_symbol(gen, real):
    """gen, real: symbol 열과 DIST 열이 있는 표. 종목별 거리의 평균."""
    return {v: np.mean([wasserstein_distance(gen[gen["symbol"] == s][v], real[real["symbol"] == s][v])
                        for s in C.SYMBOLS if (gen["symbol"] == s).any()]) for v in DIST}


def past_move(w):
    m = feats(w)["mid"]
    return m[-1] - m[0]


def past_vol(w):
    """1초 중간가 변화 절댓값의 합 (창고 특징 motion_features 의 두 번째와 같은 정의)."""
    return np.abs(np.diff(feats(w)["mid"])).sum()


def boot_ratio(num, den, days, n=2000):
    """sum(num)/sum(den) 와 거래일 재표집 95% 구간."""
    num, den, d = np.asarray(num, float), np.asarray(den, float), np.asarray(days)
    names = np.unique(d)
    sn = np.array([num[d == c].sum() for c in names])
    sd = np.array([den[d == c].sum() for c in names])
    pick = np.random.default_rng(C.SEED).integers(len(names), size=(n, len(names)))
    return num.sum() / den.sum(), *np.quantile(sn[pick].sum(1) / sd[pick].sum(1), [0.025, 0.975])


def is_draws(method):
    """무작위 표본인가. 검색 기준선(가까운 순 집합)만 아니다. 고르기·균등은 표본을 SELECT_DRAWS 개 뽑아 거의 정확하다."""
    return not method.startswith("retrieval")


def score_paths(paths, real, now_mid, horizons, fair=True):
    f = [feats(p) for p in paths]
    out = {}
    for h in horizons:
        out["mid", h] = crps([g["mid"][h - 1] - now_mid for g in f], real["mid"][h - 1] - now_mid, fair)
        out["imb", h] = crps([g["imb"][h - 1] for g in f], real["imb"][h - 1], fair)
        out["mae_mid", h] = abs(np.median([g["mid"][h - 1] for g in f]) - real["mid"][h - 1])
    return out


def score_a(split, unit, tag):
    d = run_dir("a", split, tag)
    starts = {s.id: s for s in W.starts(split)}
    gen, status, raw, valid = {}, [], [], []
    for (_, _, model, cond, sid, k), r in sorted(records(d / "raw.jsonl").items()):
        s = starts[sid]
        ref = int(W.current(s)["bid_px"][0, 0])
        now = P.encode(W.current(s), ref, unit[s.symbol])
        seconds, error = P.parse(r["response"])
        rows, st = repair(seconds, now)
        decoded = P.decode(rows, ref, unit[s.symbol])
        gen.setdefault((f"{model}/{cond}", sid), []).append(decoded)
        valid.append({"method": f"{model}/{cond}", "parse_ok": error is None, **{t: st.count(t) / len(st) for t in ("ok", "fixed", "fallback")}})
        rf, ff = raw_feats(seconds, ref, unit[s.symbol]), feats(decoded)
        for h in H_A:
            status.append({"method": f"{model}/{cond}", "sid": sid, "h": h, "status": st[h - 1]})
            if st[h - 1] != "fallback":
                raw.append({"method": f"{model}/{cond}", "symbol": s.symbol, "h": h, "fixed": st[h - 1] == "fixed",
                            **{f"raw_{v}": rf[v][h - 1] for v in DIST}, **{v: ff[v][h - 1] for v in DIST}})
    for sid, s in starts.items():
        gen["persistence", sid] = persistence(s)
        for cond in ("A0", "A1", "A2"):
            gen[f"retrieval/{cond}", sid] = retrieval(s, cond)

    real = {sid: feats(W.future(s)) for sid, s in starts.items()}
    now_mid = {sid: feats(W.current(s))["mid"][0] for sid, s in starts.items()}
    select, select_valid = score_select(split, tag, starts, real, now_mid, gen)
    status = pd.DataFrame(status)
    fallback_any = status.groupby(["method", "sid", "h"])["status"].apply(lambda x: (x == "fallback").any())

    per = pd.DataFrame([{"method": m, "sid": sid, "day": day(sid), "var": v, "h": h, "loss": val,
                         "has_fallback": bool(fallback_any.get((m, sid, h), False))}
                        for (m, sid), paths in gen.items()
                        for (v, h), val in score_paths(paths, real[sid], now_mid[sid], H_A, is_draws(m)).items()])

    scores = []
    for (m, v, h), g in per.groupby(["method", "var", "h"]):
        mean, lo, hi = boot(g["loss"], g["day"])
        clean = g[~g["has_fallback"]]
        scores.append({"method": m, "var": v, "h": h, "mean": mean, "lo": lo, "hi": hi, "n": len(g),
                       "mean_no_fallback": clean["loss"].mean(), "n_no_fallback": len(clean)})

    loss = per.set_index(["method", "sid", "var", "h"])["loss"]
    gains = []
    for fam in FAMILIES:
        for name, other in (("G_add", "A0"), ("G_swap", "A2")):
            for (v, h), g in per[per["method"] == f"{fam}/A1"].groupby(["var", "h"]):
                o = np.array([loss.get((f"{fam}/{other}", sid, v, h), np.nan) for sid in g["sid"]])
                diff = o - g["loss"].to_numpy()
                mean, lo, hi = boot(diff, g["day"])
                row = {"method": fam, "gain": name, "var": v, "h": h, "mean": mean, "lo": lo, "hi": hi, "n": int((~np.isnan(diff)).sum())}
                if v == "mid" and h == 10:
                    row["p_signflip"] = signflip_p(diff, g["day"])
                    loo = [np.nanmean(diff[g["day"].to_numpy() != x]) for x in g["day"].unique()]
                    row["leave_one_day_min"], row["leave_one_day_max"] = min(loo), max(loo)
                gains.append(row)
    gains = pd.DataFrame(gains)
    confirm = (gains["method"].isin(C.MODELS)) & (gains["var"] == "mid") & (gains["h"] == 10)
    gains.loc[confirm, "p_holm"] = holm(gains.loc[confirm, "p_signflip"].to_numpy())
    gains["confirmatory"] = confirm

    vs_retrieval = []                    # H2: LLM 이득 − 검색 이득 (같은 시작점)
    for model in C.MODELS:
        for name, other in (("G_add", "A0"), ("G_swap", "A2")):
            for h in H_A:
                sids = list(starts)
                g_m = np.array([loss.get((f"{model}/{other}", s, "mid", h), np.nan) - loss.get((f"{model}/A1", s, "mid", h), np.nan) for s in sids])
                g_r = np.array([loss.get((f"retrieval/{other}", s, "mid", h), np.nan) - loss.get((f"retrieval/A1", s, "mid", h), np.nan) for s in sids])
                mean, lo, hi = boot(g_m - g_r, [day(s) for s in sids])
                vs_retrieval.append({"model": model, "gain": name, "var": "mid", "h": h, "llm_minus_retrieval": mean, "lo": lo, "hi": hi})

    # 반응 분석. 방향 = 시작점마다 표본 평균 Δ중간가, 크기 = 경로별 |Δ중간가| 의 평균.
    # H3 방향: RESP_H초 Δ중간가 ~ 현재 불균형 I + 입력 과거 30초 추세 T + 종목.
    # H6 크기: 10초 |Δ중간가| 의 생성/실제 비율.  H7 변동성: 10초 |Δ중간가| ~ 입력 과거 30초 변동성 V + 종목.
    rec = []
    for sid, s in starts.items():
        w1, w2 = W.window(W.past(s), W.current(s)), W.window(W.swap_past(s)[0], W.current(s))
        rec.append({"sid": sid, "symbol": s.symbol, "day": day(sid), "I": feats(W.current(s))["imb"][0],
                    "T_A1": past_move(w1), "T_A2": past_move(w2), "V_A1": past_vol(w1), "V_A2": past_vol(w2),
                    "dir_real": real[sid]["mid"][RESP_H - 1] - now_mid[sid], "abs_real": abs(real[sid]["mid"][9] - now_mid[sid])})
    base = pd.DataFrame(rec).set_index("sid")
    for (m, sid), paths in gen.items():
        moves = np.array([feats(p)["mid"] for p in paths]) - now_mid[sid]
        base.loc[sid, f"dir_{m}"] = moves[:, RESP_H - 1].mean()
        base.loc[sid, f"abs_{m}"] = np.abs(moves[:, 9]).mean()
    base = base.reset_index()

    response = []
    for kind, y, x, conds in (("direction", "dir", ("I", "T"), ("A1", "A2")), ("volatility", "abs", ("V",), ("A1", "A2"))):
        fits = [("real", f"{y}_real", "A1")] + [(f"{fam}/{c}", f"{y}_{fam}/{c}", c) for fam in FAMILIES for c in conds]
        for name, ycol, c in fits:
            if ycol in base and base[ycol].notna().all():
                d = base.rename(columns={f"T_{c}": "T", f"V_{c}": "V"})
                for coef, (est, lo, hi) in boot_coef(d, ycol, list(x)).items():
                    response.append({"kind": kind, "fit": name, "coef": coef, "est": est, "lo": lo, "hi": hi, "n": len(base)})
    for kind, coef, (est, lo, hi) in library_regression():
        response.append({"kind": kind, "fit": "real_library", "coef": coef, "est": est, "lo": lo, "hi": hi, "n": np.nan})

    swap_response = []
    for fam in FAMILIES:
        for kind, y, x in (("direction", "dir", "T"), ("volatility", "abs", "V")):
            if f"{y}_{fam}/A2" in base and f"{y}_{fam}/A1" in base:
                dd = base.assign(D=base[f"{y}_{fam}/A2"] - base[f"{y}_{fam}/A1"], X=base[f"{x}_A2"] - base[f"{x}_A1"]).dropna(subset=["D"])
                est, lo, hi = boot_coef(dd, "D", ["X"])["X"]
                swap_response.append({"kind": kind, "method": fam, "slope_D_on_X": est, "lo": lo, "hi": hi,
                                      "corr": np.corrcoef(dd["D"], dd["X"])[0, 1], "n": len(dd)})

    scale = []
    for col in [c for c in base if c.startswith("abs_") and c != "abs_real"]:
        d = base.dropna(subset=[col])
        row = {"method": col[4:], **dict(zip(("ratio", "lo", "hi"), boot_ratio(d[col], d["abs_real"], d["day"])))}
        for sym in C.SYMBOLS:
            ds = d[d["symbol"] == sym]
            row[f"gen_{sym}"], row[f"real_{sym}"] = ds[col].mean(), ds["abs_real"].mean()
        # 위험 지표: 경로별 10초 |Δ중간가| 의 95% 분위수, 생성/실제 (종목별 비율의 평균)
        m = col[4:]
        row["q95_ratio"] = np.mean([
            np.quantile([abs(feats(p)["mid"][9] - now_mid[sid]) for (mm, sid), ps in gen.items() if mm == m
                         and starts[sid].symbol == sym for p in ps], 0.95)
            / np.quantile([abs(real[sid]["mid"][9] - now_mid[sid]) for sid in starts if starts[sid].symbol == sym], 0.95)
            for sym in C.SYMBOLS])
        scale.append(row)

    rows = []
    for (m, sid), paths in gen.items():
        for p in paths:
            f = feats(p)
            rows += [{"method": m, "symbol": starts[sid].symbol, "h": h, **{v: f[v][h - 1] for v in DIST}} for h in H_A]
    dist = pd.DataFrame(rows)
    real_df = pd.DataFrame([{"symbol": starts[sid].symbol, "h": h, **{v: real[sid][v][h - 1] for v in DIST}} for sid in starts for h in H_A])
    wd = [{"method": m, "h": h, **wasserstein_by_symbol(g, real_df[real_df["h"] == h])} for (m, h), g in dist.groupby(["method", "h"])]

    raw = pd.DataFrame(raw)
    rvf = []
    for (m, h), g in raw.groupby(["method", "h"]):
        r = real_df[real_df["h"] == h]
        fixed = wasserstein_by_symbol(g, r)
        ok = g[["symbol"] + [f"raw_{v}" for v in DIST]].dropna().rename(columns={f"raw_{v}": v for v in DIST})
        rawd = wasserstein_by_symbol(ok, r)
        rvf.append({"method": m, "h": h, "n_seconds": len(g), "fixed_share": g["fixed"].mean(),
                    **{f"{v}_raw": rawd[v] for v in DIST}, **{f"{v}_fixed": fixed[v] for v in DIST}})

    validity = pd.DataFrame(valid).groupby("method").agg(responses=("parse_ok", "size"), parse_ok=("parse_ok", "mean"),
                                                         ok=("ok", "mean"), fixed=("fixed", "mean"), fallback=("fallback", "mean")).reset_index()
    return {"a_validity": validity, "a_scores": pd.DataFrame(scores), "a_gains": gains,
            "a_llm_vs_retrieval": pd.DataFrame(vs_retrieval), "a_scale": pd.DataFrame(scale),
            "a_select": select, "a_select_validity": select_valid,
            "a_response": pd.DataFrame(response), "a_swap_response": pd.DataFrame(swap_response),
            "a_wasserstein": pd.DataFrame(wd), "a_raw_vs_fixed": pd.DataFrame(rvf)}


def crps_mix(w, x, y):
    """후보 x 에 확률 w 를 준 이산 분포의 정확한 CRPS: Σ w|x−y| − ½ ΣΣ w w |x−x'|."""
    w, x = np.asarray(w, float), np.asarray(x, float)
    return (w * np.abs(x - y)).sum() - 0.5 * (w[:, None] * w[None, :] * np.abs(x[:, None] - x[None, :])).sum()


def score_select(split, tag, starts, real, now_mid, gen):
    """고르기 두 가지 (s = 결과 고르기 → "{model}/select", c = 상황 고르기 → "{model}/context").
    LLM 확률(보여준 순서 → 가까운 순으로 되돌림) 과 균등 확률을 같은 후보 K 개의 실제 후속 10초에 적용.
    CRPS 는 표본 없이 정확히 계산한다. 다른 표용 표본은 SELECT_DRAWS 개를 시드로 뽑는다.
    응답을 못 읽으면 균등으로 대체하고 기록한다."""
    weights, valid = {}, []
    for exp, label in (("s", "select"), ("c", "context")):
        for (_, _, model, sid, _), r in sorted(records(run_dir(exp, split, tag) / "raw.jsonl").items()):
            p, error = P.parse_select(r["response"], C.K_CANDIDATES)
            w = np.full(C.K_CANDIDATES, 1 / C.K_CANDIDATES)
            if p is not None:
                w[shown_order(starts[sid])] = p
            weights[f"{model}/{label}", sid] = w
            valid.append({"method": f"{model}/{label}", "parse_ok": error is None, "eff_n": 1 / (w ** 2).sum(),
                          "max_w": w.max(), "w_on_nearest": w[0]})
    if not weights:
        return pd.DataFrame(), pd.DataFrame()
    methods = sorted({m for m, _ in weights})
    rows = []
    for sid, s in starts.items():
        cands = candidates(s)
        x10 = np.array([feats(c)["mid"][9] for c in cands]) - now_mid[sid]
        y10 = real[sid]["mid"][9] - now_mid[sid]
        u = np.full(C.K_CANDIDATES, 1 / C.K_CANDIDATES)
        row = {"sid": sid, "day": day(sid), "uniform": crps_mix(u, x10, y10)}
        rng = np.random.default_rng([C.SEED, 11, C.SYMBOLS.index(s.symbol), int(s.date), s.slot])
        gen["uniform", sid] = [cands[i] for i in rng.choice(C.K_CANDIDATES, SELECT_DRAWS, p=u)]
        for m in methods:
            if (m, sid) in weights:
                row[m] = crps_mix(weights[m, sid], x10, y10)
                gen[m, sid] = [cands[i] for i in rng.choice(C.K_CANDIDATES, SELECT_DRAWS, p=weights[m, sid])]
        rows.append(row)
    per = pd.DataFrame(rows)

    def written(method):
        return per["sid"].map(lambda sid: score_paths(gen[method, sid], real[sid], now_mid[sid], (10,), is_draws(method))["mid", 10]
                              if (method, sid) in gen else np.nan)
    out = []
    for m in methods:
        model = m.split("/")[0]
        for name, other in (("− uniform", per["uniform"]), ("− writer A1", written(f"{model}/A1")),
                            ("− retrieval A1", written("retrieval/A1"))):
            diff = per[m] - other
            mean, lo, hi = boot(diff, per["day"])
            out.append({"method": m, "compare": name, "var": "mid", "h": 10, "mean_diff": mean, "lo": lo, "hi": hi,
                        "p_signflip": signflip_p(diff, per["day"]), "crps": per[m].mean(), "n": int(diff.notna().sum())})
    return pd.DataFrame(out), pd.DataFrame(valid).groupby("method").mean(numeric_only=True).reset_index()


def library_regression(step=10):
    """실제 시장 기준값: 창고 전체에서 같은 회귀 (10초마다 한 표본, 칸 안에서만). [(kind, coef, (est, lo, hi))]"""
    rows = []
    for symbol in C.SYMBOLS:
        for date in C.LIBRARY:
            g = load(symbol, date)
            mid = (g["bid_px"][:, 0] + g["ask_px"][:, 0]) / 2
            for lo, hi in C.SLOTS:
                t = np.arange(W.second(lo), W.second(hi) - C.FUTURE_S, step)
                rows.append(pd.DataFrame({"symbol": symbol, "day": date, "I": W.state_features(g, t)[:, 1],
                                          "T": mid[t] - mid[t - C.PAST_S], "V": W.motion_features(g, t)[:, 1],
                                          "dir": mid[t + RESP_H] - mid[t], "abs": np.abs(mid[t + 10] - mid[t])}))
    df = pd.concat(rows)
    out = [("direction", c, v) for c, v in boot_coef(df, "dir", ["I", "T"], n=200).items()]
    return out + [("volatility", "V", boot_coef(df, "abs", ["V"], n=200)["V"])]


def score_b(split, tag):
    f = run_dir("b", split, tag) / "b_paths.jsonl"
    if not f.exists():
        return {}
    starts = {s.id: s for s in W.starts(split)}
    n = C.FUTURE_S * C.B_ROUNDS
    paths, status = {}, []
    for r in map(json.loads, f.read_text().splitlines()):
        paths.setdefault((r["model"], r["start"]), []).append({k: np.array(v) for k, v in r["rows"].items()})
        for rnd in range(C.B_ROUNDS):
            block = r["status"][rnd * C.FUTURE_S:(rnd + 1) * C.FUTURE_S]
            status.append({"model": r["model"], "round": rnd + 1, **{t: block.count(t) / len(block) for t in ("ok", "fixed", "fallback")}})
    sids = sorted({sid for _, sid in paths})
    for sid in sids:
        paths["persistence", sid] = persistence(starts[sid], n)
        paths["retrieval", sid] = [retrieval_rollout(starts[sid], p) for p in range(C.B_PATHS)]
    real = {sid: feats(W.rows(starts[sid].symbol, starts[sid].date, starts[sid].t0 + 1, starts[sid].t0 + 1 + n)) for sid in sids}
    now_mid = {sid: feats(W.current(starts[sid]))["mid"][0] for sid in sids}

    per = pd.DataFrame([{"method": m, "sid": sid, "day": day(sid), "var": v, "h": h, "loss": val}
                        for (m, sid), ps in paths.items() for (v, h), val in score_paths(ps, real[sid], now_mid[sid], H_B, is_draws(m)).items()])
    scores = [{"method": m, "var": v, "h": h, **dict(zip(("mean", "lo", "hi"), boot(g["loss"], g["day"]))), "n": len(g)}
              for (m, v, h), g in per.groupby(["method", "var", "h"])]
    gen = pd.DataFrame([{"method": m, "symbol": starts[sid].symbol, "h": h, **{v: feats(p)[v][h - 1] for v in DIST}}
                        for (m, sid), ps in paths.items() for p in ps for h in H_B])
    real_df = pd.DataFrame([{"symbol": starts[sid].symbol, "h": h, **{v: real[sid][v][h - 1] for v in DIST}} for sid in sids for h in H_B])
    wd = [{"method": m, "h": h, **wasserstein_by_symbol(g, real_df[real_df["h"] == h])} for (m, h), g in gen.groupby(["method", "h"])]
    return {"b_scores": pd.DataFrame(scores), "b_wasserstein": pd.DataFrame(wd),
            "b_status": pd.DataFrame(status).groupby(["model", "round"]).mean().reset_index()}


def cost(split, tag):
    rows = []
    for exp in ("a", "b"):
        for r in records(run_dir(exp, split, tag) / "raw.jsonl").values():
            m = r["meta"] or {}
            u = m.get("usage") or {}
            if r["spec"]["provider"] == "codex":
                u = u.get("last", u)
                tin, tout, think = u.get("input_tokens"), u.get("output_tokens"), u.get("reasoning_output_tokens")
            else:
                tin = sum(u.get(k, 0) for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
                tout, think = u.get("output_tokens"), (u.get("output_tokens_details") or {}).get("thinking_tokens")
            rows.append({"exp": exp, "model": r["model"], "seconds": r["seconds"], "input_tokens": tin, "output_tokens": tout,
                         "thinking_tokens": think, "usd_api_equiv": m.get("total_cost_usd"), "retries": len(r["errors"])})
    if not rows:
        return {}
    out = pd.DataFrame(rows).groupby(["exp", "model"]).agg(
        calls=("seconds", "size"), sec_mean=("seconds", "mean"), sec_p90=("seconds", lambda x: x.quantile(.9)),
        in_tok=("input_tokens", "mean"), out_tok=("output_tokens", "mean"), think_tok=("thinking_tokens", "mean"),
        usd_per_call=("usd_api_equiv", "mean"), retries=("retries", "sum")).reset_index()
    per_min = 60 // C.FUTURE_S
    out["usd_per_sim_min"] = out["usd_per_call"] * per_min
    out["sec_per_sim_min"] = out["sec_mean"] * per_min
    return {"cost": out}


def confirm(out):
    """사전등록의 확증 판정 (ChatReport/07_executable_spec/llm_lob_oos_20261016/preregistration.md).
    F1: 쓰기 A1 움직임 크기 비율의 95% 상한 < 0.5. F2~F4: 10초 중간가 검정 8개, 부호 뒤집기 p 에 Holm (α 0.05)."""
    rows = []
    sc = out["a_scale"].set_index("method")
    for m in C.MODELS:
        r = sc.loc[f"{m}/A1"]
        rows.append({"id": f"F1 {m}", "what": "writer A1 move ratio", "est": r["ratio"], "lo": r["lo"], "hi": r["hi"],
                     "p": np.nan, "verdict": "supported" if r["hi"] < 0.5 else "not supported"})
    g = out["a_gains"]
    for name, gain in (("F2 G_add", "G_add"), ("F2 G_swap", "G_swap")):
        for m in C.MODELS:
            r = g[(g["method"] == m) & (g["gain"] == gain) & (g["var"] == "mid") & (g["h"] == 10)].iloc[0]
            rows.append({"id": f"{name} {m}", "what": f"{gain} = L(A0 or A2) − L(A1)", "est": r["mean"], "lo": r["lo"],
                         "hi": r["hi"], "p": r["p_signflip"]})
    sel = out["a_select"]
    for name, cmp in (("F3", "− writer A1"), ("F4", "− uniform")):
        for m in C.MODELS:
            r = sel[(sel["method"] == f"{m}/context") & (sel["compare"] == cmp)].iloc[0]
            rows.append({"id": f"{name} {m}", "what": f"context {cmp}", "est": r["mean_diff"], "lo": r["lo"], "hi": r["hi"],
                         "p": r["p_signflip"]})
    df = pd.DataFrame(rows)
    tests = df["p"].notna()
    df.loc[tests, "p_holm"] = holm(df.loc[tests, "p"].to_numpy())
    df.loc[tests, "verdict"] = np.where(df.loc[tests, "p_holm"] < 0.05,
                                        np.where(df.loc[tests, "est"] > 0, "detected (+)", "detected (−)"), "not detected")
    return df


def environment(split, tag):
    return "\n".join([
        "## 실험 환경", "",
        "| 항목 | 값 |", "|---|---|",
        "| 시장 | XNAS (NASDAQ 호가, Databento) |",
        f"| 종목 | {', '.join(C.SYMBOLS)} ({len(C.SYMBOLS)}종목) |",
        f"| 창고 (교체 과거·검색) | {' '.join(C.LIBRARY)} |",
        f"| 개발 | {' '.join(C.DEV)} |",
        f"| 테스트 | {' '.join(C.TEST)} |",
        f"| 이 보고서 구간 | {split} · 시작점 {len(W.starts(split))}개 |",
        f"| 세션 | 정규장 {C.SESSION[0]}~{C.SESSION[1]} {C.TZ} · 칸 {', '.join(a + '~' + b for a, b in C.SLOTS)} |",
        f"| 과제 | 과거 {C.PAST_S}초(1초 간격) + 현재 → 미래 {C.FUTURE_S}초 · 호가 {C.LEVELS}단계 |",
        f"| 수량 단위 | {units()} (창고 1호가 수량 중앙값, 주) |",
        f"| 모델 | {json.dumps(C.MODELS)} |",
        f"| 반복 | A: {C.SAMPLES_A}회 · B: {C.B_PATHS}경로 × {C.B_ROUNDS}라운드 |",
        f"| 실행 해시 (config.py + prompt.py) | `{tag}` |", ""])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", choices=("dev", "test"), required=True)
    parser.add_argument("--tag", default=None, help="채점할 실행 해시 (기본: 지금 config.py + prompt.py)")
    args = parser.parse_args()
    tag = args.tag or C.config_hash()
    out = {**score_a(args.split, units(), tag), **score_b(args.split, tag), **cost(args.split, tag)}
    out = {"a_confirm": confirm(out), **out}
    d = C.REPORT / f"{args.split}_{tag}"
    d.mkdir(parents=True, exist_ok=True)
    md = ["<!-- llm_lob/score.py 가 생성한다. 손으로 고치지 않는다 -->", environment(args.split, tag)]
    for name, df in out.items():
        df.to_csv(d / f"{name}.csv", index=False)
        md += [f"## {name}", "", df.to_markdown(index=False, floatfmt=".4f"), ""]
    (d / f"llm_lob_{args.split}.md").write_text("\n".join(md))
    print(d)


if __name__ == "__main__":
    main()
