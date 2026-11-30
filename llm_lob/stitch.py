"""후속 연구 탐색 (발굴 구간, 사전등록 밖): 조절 가능한 생성기 E 두 번째 — 실제 구간 이어붙이기.

지금 상태(현재 호가 + 과거 30초 움직임)와 비슷한 창고 순간 K 개를 찾고(검색 기준선과 같은 특징),
그중 하나를 골라 그 순간의 실제 다음 10초를 지금 가격에 맞춰 붙인다. 길게 만들 때는 10초마다 되풀이.
손잡이 = 고르는 확률의 기울이기: 후보마다 다음 10초의 매도 압력·잔량·체결량을 후보 안에서 표준화한 z 로 두고
확률 ∝ exp(Σ k·z). k = 0 이면 균등 (= kNN). 만든 것은 늘 실제 시장의 한 조각이다.

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.stitch
"""
from __future__ import annotations

import json
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd

from . import config as C
from . import windows as W
from .baselines import follow
from .grid import load
from .qr import dev_starts
from .score import crps

K = 50
TILTS = ("sell", "depth", "volume")


def seg_stats(symbol, picks):
    """후보 (날짜, 초) 마다 다음 10초의 매도 압력 · 평균 상위 5단계 잔량 · 체결량."""
    out = []
    for (date, t), _ in picks:
        g = load(symbol, date)
        sl = slice(t + 1, t + 1 + C.FUTURE_S)
        buy, sell = g["buy"][sl].sum(), g["sell"][sl].sum()
        out.append([(sell - buy) / (sell + buy + 1), (g["bid_q"][sl].sum(1) + g["ask_q"][sl].sum(1)).mean(), buy + sell])
    return np.array(out)


def generate(s, rounds, knobs, rng):
    """시작점 s 에서 rounds × 10초. knobs 가 목록이면 10초 칸마다 다른 손잡이. 돌려주는 값: 이어붙인 행들 (W.KEYS)."""
    hist = W.window(W.past(s), W.current(s))
    out = []
    for i in range(rounds):
        k = knobs[i] if isinstance(knobs, list) else knobs
        picks = W.nearest(s.symbol, s.slot, W.features(hist, True), True, K, C.PAST_S)
        st = seg_stats(s.symbol, picks)
        z = (st - st.mean(0)) / (st.std(0) + 1e-9)
        logit = sum(k.get(name, 0) * z[:, j] for j, name in enumerate(TILTS))
        p = np.exp(logit - np.max(logit))
        new = follow(s.symbol, hist, [picks[rng.choice(len(picks), p=p / p.sum())]])[0]
        out.append(new)
        hist = {k: np.concatenate([hist[k], new[k]])[-(C.PAST_S + 1):] for k in W.KEYS}
    return {k: np.concatenate([o[k] for o in out]) for k in W.KEYS}


def run_start(job):
    s, knobs, paths = job
    rng = np.random.default_rng([C.SEED, int(s.date), s.t0, 7])
    g = load(s.symbol, s.date)
    now = (g["bid_px"][s.t0, 0] + g["ask_px"][s.t0, 0]) / 2
    y = (g["bid_px"][s.t0 + 10, 0] + g["ask_px"][s.t0 + 10, 0]) / 2 - now
    moves, spreads, depths = [], [], []
    for _ in range(paths):
        r = generate(s, 1, knobs, rng)
        moves.append((r["bid_px"][-1, 0] + r["ask_px"][-1, 0]) / 2 - now)
        spreads.append(r["ask_px"][-1, 0] - r["bid_px"][-1, 0])
        depths.append(r["bid_q"][-1].sum() + r["ask_q"][-1].sum())
    return {"symbol": s.symbol, "knobs": json.dumps(knobs), "real": y, "sim_mean": np.mean(moves),
            "sim_abs": np.mean(np.abs(moves)), "crps_stitch": crps(np.array(moves), y), "crps_hold": abs(y),
            "sim_spread": np.mean(spreads), "real_spread": g["ask_px"][s.t0 + 10, 0] - g["bid_px"][s.t0 + 10, 0],
            "sim_depth": np.mean(depths), "real_depth": g["bid_q"][s.t0 + 10].sum() + g["ask_q"][s.t0 + 10].sum()}


def main():
    jobs = [(s, {}, 20) for sym in C.SYMBOLS for s in dev_starts(sym, 200)]
    for knob in ({"sell": 1}, {"sell": 2}, {"sell": -1}, {"depth": 1}, {"depth": -1}, {"volume": 1}, {"volume": -1}):
        jobs += [(s, knob, 20) for sym in C.SYMBOLS for s in dev_starts(sym, 100)]
    with ProcessPoolExecutor(32) as pool:
        r = pd.DataFrame(list(pool.map(run_start, jobs, chunksize=4)))
    out = C.REPORT / "events"
    r.to_csv(out / "stitch_runs.csv", index=False)
    base = r[r["knobs"] == "{}"]
    real = base.groupby("symbol").agg(real_abs=("real", lambda v: v.abs().mean()), real_spread=("real_spread", "mean"),
                                      real_depth=("real_depth", "median"))
    summ = r.groupby(["symbol", "knobs"]).agg(n=("real", "size"), sim_mean_move=("sim_mean", "mean"), sim_abs=("sim_abs", "mean"),
                                              sim_spread=("sim_spread", "mean"), sim_depth=("sim_depth", "median"),
                                              crps_stitch=("crps_stitch", "mean"), crps_hold=("crps_hold", "mean"))
    summ = summ.join(real, on="symbol")
    summ["move_ratio"] = summ["sim_abs"] / summ["real_abs"]
    summ.to_csv(out / "stitch_summary.csv")
    print(summ[["n", "sim_mean_move", "move_ratio", "sim_spread", "real_spread", "sim_depth", "real_depth", "crps_stitch", "crps_hold"]]
          .round(2).to_string())


if __name__ == "__main__":
    main()
