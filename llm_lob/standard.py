"""이 분야 표준 방법과의 비교 (발굴 구간 탐색, 개발 시작점 198개 = agent.big_starts).

새로 더하는 표준 기준선 (LLM 없음, CPU 만):
- qr        큐 반응형 모형 (Huang–Lehalle–Rosenbaum 꼴, qr.py 의 창고 보정 그대로)
- zi        무작위 주문 (zero-intelligence): 같은 보정에서 사건 비율이 대기 물량에 반응하지 않게 (구간별 비율의 평균)
- rw        변동성 맞춘 무작위 걸음: 과거 30초 1초 중간가 변화의 분산으로 10초를 정규 걸음, 반 틱에 맞춤. 호가 모양은 그대로 옮김
- boot      조건 없는 과거 표본: 같은 칸의 창고 순간을 무작위로 골라 다음 10초를 지금 매수 1호가에 맞춰 옮김
이미 있는 것과 함께 채점한다: kNN-5, kNN-50q (LLM 없음), 에이전트 knnq (GPT·Claude, agent big 결과).
지표: fair CRPS (모든 경로), exact CRPS (앞 5개), 움직임 비율, LOB-Bench 식 분포 거리 (모은 경로와 실제 미래의
Wasserstein-1 / 실제 표준편차: 10초 중간가 변화, 10초 평균 스프레드, 10초 잔량 중앙값, 1초 |중간가 변화|).

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.standard
"""
from __future__ import annotations

import copy
import json
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache

import numpy as np
import pandas as pd
from scipy.stats import wasserstein_distance

from . import agent as A
from . import config as C
from . import prompt as P
from . import qr as Q
from . import windows as W
from .baselines import follow, retrieval
from .grid import load, units
from .score import crps

N_SIM = 20
OUT = C.REPORT / "standard"


@lru_cache(maxsize=None)
def zi_model(symbol):
    """큐 반응형 보정에서 대기 물량 구간별 비율을 평균 하나로 (사건 비율이 큐에 반응하지 않음)."""
    m = copy.deepcopy(Q.model(symbol))
    m["rate"] = {k: [float(np.mean(v))] * len(v) for k, v in m["rate"].items()}
    return m


def qr_paths(s, m, rng):
    out = []
    for _ in range(N_SIM):
        states, _ = Q.simulate(m, Q.start_book(s.symbol, s.date, s.t0), C.FUTURE_S, {}, rng)
        out.append({"bid_px": np.array([st["bid"][0] for st in states], float), "bid_q": np.array([st["bid"][1] for st in states]),
                    "ask_px": np.array([st["ask"][0] for st in states], float), "ask_q": np.array([st["ask"][1] for st in states])})
    return out


def rw_paths(s, rng):
    past = W.window(W.past(s), W.current(s))
    mid = (past["bid_px"][:, 0] + past["ask_px"][:, 0]) / 2
    sd = max(np.std(np.diff(mid)), 0.25)
    now = W.current(s)
    out = []
    for _ in range(N_SIM):
        steps = np.round(rng.normal(0, sd, C.FUTURE_S) * 2) / 2
        shift = np.cumsum(steps)[:, None]
        out.append({"bid_px": now["bid_px"][0] + shift, "ask_px": now["ask_px"][0] + shift,
                    "bid_q": np.repeat(now["bid_q"], C.FUTURE_S, 0), "ask_q": np.repeat(now["ask_q"], C.FUTURE_S, 0)})
    return out


def boot_paths(s, rng):
    keys, _, _, _ = W.library(s.symbol, s.slot, True)
    hist = W.window(W.past(s), W.current(s))
    picks = [(keys[i], 0.0) for i in rng.integers(len(keys), size=N_SIM)]
    return follow(s.symbol, hist, picks)


def stats(paths, m0):
    """경로 목록 → 10초 중간가 변화, 10초 평균 스프레드, 10초 잔량 중앙값, 1초 |중간가 변화| 모음."""
    mv, sp, dp, d1 = [], [], [], []
    for p in paths:
        mid = (np.asarray(p["bid_px"])[:, 0] + np.asarray(p["ask_px"])[:, 0]) / 2
        mv.append(mid[-1] - m0)
        sp.append(np.mean(np.asarray(p["ask_px"])[:, 0] - np.asarray(p["bid_px"])[:, 0]))
        dp.append(np.median(np.asarray(p["bid_q"]).sum(1) + np.asarray(p["ask_q"]).sum(1)))
        d1.extend(np.abs(np.diff(np.concatenate([[m0], mid]))))
    return np.array(mv), np.array(sp), np.array(dp), np.array(d1)


def agent_paths():
    """에이전트 knnq 최종 경로 (모델 단위 → 원래 단위)."""
    out = {}
    for line in (C.REPORT / "agent" / "big" / "episodes_knnq.jsonl").read_text().splitlines():
        e = json.loads(line)
        out[(e["model"], e["sid"])] = e["paths"]
    return out


def job(s):
    sid = A.sid_of(s, True)
    g = load(s.symbol, s.date)
    unit, ref = units()[s.symbol], int(g["bid_px"][s.t0, 0])
    m0 = (g["bid_px"][s.t0, 0] + g["ask_px"][s.t0, 0]) / 2
    real = W.future(s)
    rng = np.random.default_rng([C.SEED, 71, int(s.date), s.t0])
    fut50 = A.knn_futures(s)
    mv50 = np.array([(f["bid_px"][9, 0] + f["ask_px"][9, 0]) / 2 for f in fut50]) - m0
    order = np.argsort(mv50, kind="stable")
    sets = {"qr": qr_paths(s, Q.model(s.symbol), rng), "zi": qr_paths(s, zi_model(s.symbol), rng),
            "rw": rw_paths(s, rng), "boot": boot_paths(s, rng), "kNN-5": retrieval(s),
            "kNN-50q": [fut50[order[int(round(p * (len(fut50) - 1)))]] for p in (0.1, 0.3, 0.5, 0.7, 0.9)]}
    ag = AGENT
    for model in ("gpt", "claude"):
        paths = ag.get((model, sid))
        got = A.read_paths(paths, s) if paths else []
        if got:
            sets[f"agent_{model}"] = [P.decode(r, ref, unit) for r, _ in got]
    rs = stats([real], m0)
    rows = []
    for name, paths in sets.items():
        mv, sp, dp, d1 = stats(paths, m0)
        y = rs[0][0]
        rows.append({"method": name, "sid": sid, "symbol": s.symbol, "real": y, "gen_abs": np.abs(mv).mean(),
                     "fair": crps(mv, y, True), "exact": crps(mv[:5], y, False),
                     "mv": mv.tolist(), "sp": sp.tolist(), "dp": (dp / unit).tolist(), "d1": d1.tolist(),
                     "r_sp": float(rs[1][0]), "r_dp": float(rs[2][0] / unit), "r_d1": rs[3].tolist()})
    return rows


AGENT = {}


def main():
    global AGENT
    AGENT = agent_paths()
    starts = A.big_starts()
    with ProcessPoolExecutor(48) as pool:
        rows = [r for res in pool.map(job, starts, chunksize=2) for r in res]
    d = pd.DataFrame(rows)
    OUT.mkdir(parents=True, exist_ok=True)
    common = set.intersection(*[set(g.sid) for _, g in d.groupby("method")])
    d = d[d.sid.isin(common)]
    real = d.drop_duplicates("sid")
    r_mv, r_sp, r_dp = real["real"].to_numpy(), real["r_sp"].to_numpy(), real["r_dp"].to_numpy()
    r_d1 = np.concatenate(real["r_d1"].to_list())
    out = []
    for name, g in d.groupby("method"):
        cat = lambda col: np.concatenate(g[col].to_list())
        w = lambda a, b: wasserstein_distance(a, b) / np.std(b)
        out.append({"method": name, "starts": len(g), "move_ratio": g.gen_abs.sum() / np.abs(g.real).sum(),
                    "fair": g.fair.mean(), "exact": g.exact.mean(),
                    "W_move": w(cat("mv"), r_mv), "W_spread": w(cat("sp"), r_sp), "W_depth": w(cat("dp"), r_dp), "W_1s": w(cat("d1"), r_d1)})
    t = pd.DataFrame(out).set_index("method").sort_values("exact")
    t.to_csv(OUT / "standard_summary.csv")
    d.drop(columns=["mv", "sp", "dp", "d1", "r_d1"]).to_csv(OUT / "standard_runs.csv", index=False)
    print(f"common starts {len(common)}")
    print(t.round(3).to_string())
    rng = np.random.default_rng(0)
    for base in ("qr", "kNN-50q", "kNN-5"):
        b = d[d.method == base].set_index("sid")
        for m in ("agent_gpt", "agent_claude"):
            x = d[d.method == m].set_index("sid")
            for col in ("fair", "exact"):
                diff = (x[col] - b.loc[x.index, col]).to_numpy()
                bs = [rng.choice(diff, len(diff)).mean() for _ in range(4000)]
                print(f"{m} - {base} {col}: {diff.mean():+.2f} [{np.percentile(bs, 2.5):+.2f}, {np.percentile(bs, 97.5):+.2f}]")


if __name__ == "__main__":
    main()
