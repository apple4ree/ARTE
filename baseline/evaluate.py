"""비교 방법들의 점수를 같은 잣대로 잰다. 방법마다 자기 지표를 따로 내면 서로 비교할 수 없어서다.

입력: runs/<method>/<universe>/<run>/scores_<split>.parquet (index = datetime·instrument, 열 score)
      data/<universe>/bars_1min.parquet

잰 것
  · IC / RankIC: 매 분 종목들 사이에서 점수와 앞으로 20분 수익(close[t+20]/close[t]-1)의 상관. 평균·표준편차·ICIR
  · 롱 전용 상위 k: 20분마다 점수 상위 k 종목을 같은 비중으로 산다. 결정은 봉 t 종가 뒤라 진입은
    t+1 봉 시가, 청산은 20분 뒤 시가. 왕복 비용 --cost-bps 를 거래마다 한 번 뺀다
  · 같은 구간 SPY 를 같은 창으로 들고 있었을 때와 비교 (초과수익)
  · 이것은 비교 방법들끼리 보는 간이 잣대다. 우리 틱 엔진(BID1 지정가·큐·추적 청산) 집행은 따로 한다

    python baseline/evaluate.py            # runs/ 아래 전부
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
HORIZON = 20


def load_bars(universe: str) -> pd.DataFrame:
    bars = pd.read_parquet(HERE / "data" / universe / "bars_1min.parquet",
                           columns=["datetime", "instrument", "open", "close"])
    bars["date"] = bars["datetime"].dt.date
    bars = bars.sort_values(["instrument", "datetime"])
    by = bars.groupby(["instrument", "date"])
    # 같은 날 안에서만 앞으로 본다. 밤을 건너는 수익은 섞지 않는다
    bars["fwd"] = by["close"].shift(-HORIZON) / bars["close"] - 1.0
    bars["entry"] = by["open"].shift(-1)
    bars["exit"] = by["open"].shift(-1 - HORIZON)
    return bars.set_index(["datetime", "instrument"])


def evaluate(scores: pd.DataFrame, bars: pd.DataFrame, k: int, cost_bps: float) -> dict:
    frame = scores.join(bars, how="inner")
    frame = frame[np.isfinite(frame["score"])]
    stocks = frame[frame.index.get_level_values("instrument") != "SPY"]
    g = stocks.dropna(subset=["fwd"]).groupby(level="datetime")
    ic = g.apply(lambda d: d["score"].corr(d["fwd"]) if len(d) > 2 else np.nan).dropna()
    ric = g.apply(lambda d: d["score"].rank().corr(d["fwd"].rank()) if len(d) > 2 else np.nan).dropna()
    times = sorted(stocks.index.get_level_values("datetime").unique())
    starts = [t for i, t in enumerate(times) if i % HORIZON == 0]
    rows = []
    for t in starts:
        now = stocks.xs(t, level="datetime").dropna(subset=["entry", "exit"])
        if len(now) < k:
            continue
        top = now.nlargest(k, "score")
        gross = float((top["exit"] / top["entry"] - 1.0).mean())
        spy = bars.loc[(t, "SPY")] if (t, "SPY") in bars.index else None
        bench = float(spy["exit"] / spy["entry"] - 1.0) if spy is not None and np.isfinite(spy["exit"]) else np.nan
        rows.append({"datetime": t, "gross": gross, "net": gross - cost_bps / 1e4, "spy": bench})
    book = pd.DataFrame(rows)
    out = {"ic_mean": float(ic.mean()), "ic_std": float(ic.std()), "icir": float(ic.mean() / ic.std()),
           "rank_ic_mean": float(ric.mean()), "rank_icir": float(ric.mean() / ric.std()), "ic_minutes": int(len(ic))}
    if len(book):
        net = book["net"].to_numpy()
        excess = (book["net"] - book["spy"]).dropna().to_numpy()
        equity = np.cumprod(np.r_[1.0, 1.0 + net])
        spy_total = float(np.prod(1.0 + book["spy"].dropna().to_numpy()) - 1.0)
        # 연율 Sharpe: 20분 창 수익으로 재고 (하루 창 수 × 252) 의 제곱근을 곱한다. 5일이면 표준오차가 약 7 이다
        per_day = len(book) / book["datetime"].dt.date.nunique()
        out.update({"mdd_pct": float((equity / np.maximum.accumulate(equity) - 1.0).min() * 100),
                    "pnl_usd_1m": float((equity[-1] - 1.0) * 1_000_000),
                    "ret_pct": float((equity[-1] - 1.0) * 100), "spy_ret_pct": spy_total * 100,
                    "excess_pct": float((equity[-1] - 1.0 - spy_total) * 100),
                    "sharpe_ann": float(net.mean() / net.std(ddof=1) * np.sqrt(per_day * 252)) if len(net) > 1 else np.nan})
        out.update({"topk": k, "windows": int(len(book)), "cost_bps": cost_bps,
                    "net_sum_pct": float(net.sum() * 100), "gross_sum_pct": float(book["gross"].sum() * 100),
                    "spy_sum_pct": float(book["spy"].sum() * 100), "excess_sum_pct": float(excess.sum() * 100),
                    "win_rate": float((net > 0).mean()), "net_mean_bps": float(net.mean() * 1e4),
                    "net_t": float(net.mean() / (net.std(ddof=1) / np.sqrt(len(net)))) if len(net) > 1 else np.nan})
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", default="test")
    parser.add_argument("--cost-bps", type=float, default=5.0, help="왕복. FaVOR 의 S&P 설정(매도 0.05%)과 같다")
    args = parser.parse_args()
    bars_cache, rows = {}, []
    for path in sorted((HERE / "runs").glob(f"*/*/*/scores_{args.split}.parquet")):
        method, universe, run = path.parts[-4], path.parts[-3], path.parts[-2]
        if universe not in bars_cache:
            bars_cache[universe] = load_bars(universe)
        k = 10 if universe == "b" else 3
        result = evaluate(pd.read_parquet(path), bars_cache[universe], k, args.cost_bps)
        (path.parent / f"eval_{args.split}.json").write_text(json.dumps(result, indent=1))
        rows.append({"method": method, "universe": universe, "run": run, **result})
    table = pd.DataFrame(rows)
    if table.empty:
        print("점수 파일이 없다")
        return
    out = HERE / "runs" / f"summary_{args.split}.csv"
    table.to_csv(out, index=False)
    cols = ["method", "universe", "run", "ic_mean", "icir", "rank_ic_mean", "net_sum_pct", "spy_sum_pct",
            "excess_sum_pct", "win_rate", "net_t"]
    print(table[[c for c in cols if c in table]].round(4).to_string(index=False))
    print(f"→ {out}")


if __name__ == "__main__":
    main()
