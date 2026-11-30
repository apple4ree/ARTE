"""사전등록 밖의 탐색 분석 (확증 아님). 논문에 쓰는 보조 숫자가 모두 여기서 나온다.

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.explore

ChatReport/15_llm_lob/test_{해시}/explore_*.csv 로 쓴다.
- explore_periods: 구간별·종목별 10초 |Δ중간가| (칸 안 10초 간격 전체 vs 뽑힌 시작점), 스프레드 중앙값(틱)
- explore_volsplit: 시작 시점에 알 수 있는 과거 30초 변동성으로 시작점을 종목별 중앙값에서 둘로 나눠, 쓰기 A1 − 균등 고르기 (10초 CRPS)
- explore_estimator: 쓰기·kNN-5 를 fair CRPS(무작위 표본으로 본 분포) 와 정확 CRPS(그 5개 집합) 로 각각 채점한 값
- explore_dev_ratios: 개발 실행별 쓰기 A1 움직임 비율. effort 는 실행 기록의 spec 에서 읽는다
- explore_cost: kNN 검색 시간, 모델별 입력 토큰
- explore_ext_weights: 확장 실행의 상황 고르기 가중치. 퍼짐(정규화 엔트로피)·최대 가중치·가중 |움직임|·
  실제에 가장 가까운 후보에 준 가중치(균등 = 0.1)·가중치와 |움직임| 상관·균등 대비 CRPS 차이와 그 분해
  (정확도 항 Σ(w−u)|x−y| + 퍼짐 항 −½(w'Dw − u'Du)), 퍼짐이 균등보다 커진 시작점 비율
"""
from __future__ import annotations

import time
import warnings

import numpy as np
import pandas as pd

from . import config as C
from . import prompt as P
from . import windows as W
from .baselines import candidates, retrieval, retrieval_rollout
from .grid import load, units
from .repair import repair
from .run import records, run_dir
from .score import boot, crps, crps_mix, feats, past_vol, score_a

TEST_TAG = "0c061d804279b58d"
# 개발 실행: 지시 문장은 실행 해시로 구분한다 (prompt.py 가 해시에 들어간다)
DEV_RUNS = {"1c0878744a5a773a": "forecast", "0371d12823ca90e1": "sample", "5ee746da52e9eb54": "sample"}


def periods():
    rows = []
    for split, dates in C.SPLITS.items():
        for s in C.SYMBOLS:
            moves, spreads = [], []
            for d in dates:
                g = load(s, d)
                mid = (g["bid_px"][:, 0] + g["ask_px"][:, 0]) / 2
                for lo, hi in C.SLOTS:
                    t = np.arange(W.second(lo), W.second(hi) - C.FUTURE_S, 10)
                    moves.append(np.abs(mid[t + 10] - mid[t]))
                    spreads.append(g["ask_px"][t, 0] - g["bid_px"][t, 0])
            row = {"split": split, "symbol": s, "abs_dmid10_all": np.concatenate(moves).mean(),
                   "median_spread_ticks": np.median(np.concatenate(spreads))}
            if split != "library":
                at = [abs(feats(W.future(x))["mid"][9] - feats(W.current(x))["mid"][0]) for x in W.starts(split) if x.symbol == s]
                row["abs_dmid10_starts"], row["n_starts"] = np.mean(at), len(at)
            rows.append(row)
    return pd.DataFrame(rows)


def writer_losses(tag, cond="A1"):
    """시작점마다 쓰기 경로 10초 Δ중간가 표본."""
    starts, unit, out = {s.id: s for s in W.starts("test")}, units(), {}
    for (_, _, m, c, sid, k), r in records(run_dir("a", "test", tag) / "raw.jsonl").items():
        if c != cond:
            continue
        s = starts[sid]
        ref = int(W.current(s)["bid_px"][0, 0])
        rows, _ = repair(P.parse(r["response"])[0], P.encode(W.current(s), ref, unit[s.symbol]))
        out.setdefault((m, sid), []).append(feats(P.decode(rows, ref, unit[s.symbol]))["mid"][9])
    return out


def volsplit_and_estimator():
    gen = writer_losses(TEST_TAG)
    rows = []
    for s in W.starts("test"):
        now = feats(W.current(s))["mid"][0]
        y = feats(W.future(s))["mid"][9] - now
        x = np.array([feats(c)["mid"][9] for c in candidates(s)]) - now
        k5 = np.array([feats(c)["mid"][9] for c in retrieval(s)]) - now
        r = {"sid": s.id, "day": s.date, "symbol": s.symbol, "past_vol": past_vol(W.window(W.past(s), W.current(s))),
             "uniform_exact": crps_mix(np.full(C.K_CANDIDATES, 1 / C.K_CANDIDATES), x, y),
             "knn5_exact": crps(k5, y, False), "knn5_fair": crps(k5, y, True)}
        for m in C.MODELS:
            g = np.array(gen[m, s.id]) - now
            r[f"{m}_fair"], r[f"{m}_set5"] = crps(g, y, True), crps(g, y, False)
        rows.append(r)
    d = pd.DataFrame(rows)
    d["high_vol"] = d.groupby("symbol")["past_vol"].transform(lambda v: v > v.median())
    split = []
    for half, g in d.groupby("high_vol"):
        for m in C.MODELS:
            mean, lo, hi = boot(g[f"{m}_fair"] - g["uniform_exact"], g["day"])
            split.append({"half": "high past vol" if half else "low past vol", "model": m, "n": len(g),
                          "writeA1_minus_uniform": mean, "lo": lo, "hi": hi})
    est = [{"method": f"{m} write A1", "fair": d[f"{m}_fair"].mean(), "exact_set": d[f"{m}_set5"].mean()} for m in C.MODELS]
    est.append({"method": "retrieval kNN-5", "fair": d["knn5_fair"].mean(), "exact_set": d["knn5_exact"].mean()})
    return pd.DataFrame(split), pd.DataFrame(est)


def dev_ratios():
    rows = []
    for tag, wording in DEV_RUNS.items():
        recs = records(run_dir("a", "dev", tag) / "raw.jsonl")
        effort = {r["model"]: r["spec"]["effort"] for r in recs.values()}
        sc = score_a("dev", units(), tag)["a_scale"]
        for m in C.MODELS:
            r = sc[sc["method"] == f"{m}/A1"].iloc[0]
            rows.append({"run": tag, "wording": wording, "effort": effort[m], "model": m,
                         "ratio": r["ratio"], "lo": r["lo"], "hi": r["hi"]})
    return pd.DataFrame(rows)


def cost():
    ss = W.starts("test")
    retrieval(ss[0])
    t = time.perf_counter()
    for s in ss:
        retrieval(s)
    step = (time.perf_counter() - t) / len(ss)
    t = time.perf_counter()
    for s in ss[:20]:
        retrieval_rollout(s, 0)
    minute = (time.perf_counter() - t) / 20
    c = pd.read_csv(C.REPORT / f"test_{TEST_TAG}" / "cost.csv")
    tok = c[c["exp"] == "a"].set_index("model")["in_tok"]
    return pd.DataFrame([{"knn_ms_per_10s_step": step * 1000, "knn_ms_per_sim_minute": minute * 1000,
                          "gpt_in_tok": tok["gpt"], "claude_in_tok": tok["claude"], "gap": tok["gpt"] - tok["claude"]}])


def ext_weights():
    from .baselines import shown_order
    from .extend import EXP_C, sid, starts
    ss, rows = {sid(s): s for s in starts()}, []
    for (_, _, m, key, _), r in records(run_dir(EXP_C, "test", TEST_TAG) / "raw.jsonl").items():
        s = ss[key]
        p, _ = P.parse_select(r["response"], C.K_CANDIDATES)
        w = np.full(C.K_CANDIDATES, 1 / C.K_CANDIDATES)
        if p is not None:
            w[shown_order(s)] = p
        now = feats(W.current(s))["mid"][0]
        y = feats(W.future(s))["mid"][9] - now
        x = np.array([feats(c)["mid"][9] for c in candidates(s)]) - now
        best = np.abs(x - y) == np.abs(x - y).min()
        nz, u, dist = w[w > 0], np.full(C.K_CANDIDATES, 1 / C.K_CANDIDATES), np.abs(x[:, None] - x[None, :])
        spread = -0.5 * (w @ dist @ w - u @ dist @ u)
        rows.append({"model": m, "entropy": -(nz * np.log(nz)).sum() / np.log(C.K_CANDIDATES), "w_max": w.max(),
                     "abs_move_weighted": (w * np.abs(x)).sum(), "abs_move_uniform": np.abs(x).mean(),
                     "w_on_closest": w[best].mean(),
                     "corr_w_absmove": np.corrcoef(w, np.abs(x))[0, 1] if w.std() > 0 and np.abs(x).std() > 0 else np.nan,
                     "context_minus_uniform": crps_mix(w, x, y) - crps_mix(u, x, y),
                     "accuracy_term": ((w - u) * np.abs(x - y)).sum(), "spread_term": spread, "spread_up": float(spread < 0)})
    return pd.DataFrame(rows).groupby("model").mean().reset_index()


def main():
    warnings.filterwarnings("ignore")
    d = C.REPORT / f"test_{TEST_TAG}"
    split, est = volsplit_and_estimator()
    for name, df in (("periods", periods()), ("volsplit", split), ("estimator", est),
                     ("dev_ratios", dev_ratios()), ("cost", cost()), ("ext_weights", ext_weights())):
        df.to_csv(d / f"explore_{name}.csv", index=False)
        print(name)
        print(df.round(3).to_string(index=False))


if __name__ == "__main__":
    main()
