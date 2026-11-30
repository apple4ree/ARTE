"""FaVOR 의 선택된 조합을 우리 계좌 엔진이 읽는 점수표로 바꾼다.

    .venv/bin/python scratchpad/favor_scores.py

FaVOR 의 신호는 연속값이 아니라 **불리언**이다 — 조합에 든 수식마다 그 종목의 학습구간
분위 임계를 넘었는지 보고 전부 AND 한다(stage4.py `_apply_signal`). 그래서 점수는 1.0 /
비신호는 NaN 으로 둔다. NaN 은 `table1_scores.decision_times` 가 걸러내므로 신호가 없는
종목-분에는 주문이 나가지 않는다.

조합 선택은 **검증(FaVOR 가 insample 이라 부르는 Optuna 구간)** 의 calmar 로 한다 —
FaVOR 자신의 목적함수이고, Test 를 보지 않는다.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parent.parent
RUN = REPO / "baseline/vendor/FaVOR/favor/runs/table1_a10"
MAP = REPO / "baseline/data/a10/qlib_favor/pseudo_day_map.csv"
OUT = REPO / "framework/Experiments/table1_20261001T090728Z/favor/scores"
TRAIN = ("2001-05-22", "2008-06-23")
VALID = ("2008-06-24", "2015-12-14")
TEST = ("2015-12-15", "2023-04-24")


def calmar(block):
    r = (block or {}).get("return") or {}
    ann, mdd = r.get("annualized_return"), r.get("max_drawdown")
    if ann is None or not mdd:
        return None
    return ann / abs(mdd)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    summary = json.loads((RUN / "specs/stage4_summary.json").read_text())
    stage2 = json.loads((RUN / "specs/stage2_summary.json").read_text())

    # 조합이 가장 많고 수식이 전부 통과한 마지막 outer 를 쓴다.
    outer = sorted(k for k in summary if summary[k].get("all_combinations"))[-1]
    iteration = int(outer.split("_")[-1])
    combos = summary[outer]["all_combinations"]
    scored = [(calmar(c.get("insample")), c) for c in combos]
    scored = [(v, c) for v, c in scored if v is not None]
    best_value, best = max(scored, key=lambda item: item[0])
    print(f"{outer} · 조합 {len(combos)}개 중 검증 calmar 최대 = {best_value:.4f}")
    print(" 수식:", best["formula_names"], "· 임계 분위:", best["optimal_thresholds"])

    polarity = {r["formula_name"]: (r.get("partition_metadata") or {}).get("polarity")
                or json.loads(json.dumps(r)).get("polarity", "higher_is_more_true")
                for r in stage2[outer]["results"]}
    for r in stage2[outer]["results"]:                      # polarity 는 중첩돼 있을 수 있다
        text = json.dumps(r)
        if '"polarity"' in text:
            polarity[r["formula_name"]] = text.split('"polarity"')[1].split('"')[1]

    panel = pd.read_parquet(RUN / f"data/price_with_formulas_iter_{iteration}.parquet")
    # 패널은 20010522, 가짜날짜 지도는 2001-05-22 형식이다. 하나로 맞춘다.
    panel["timestamp"] = pd.to_datetime(panel["timestamp"].astype(str)).dt.strftime("%Y-%m-%d")
    train = panel[panel.timestamp.between(*TRAIN)]
    print(f" 패널 {len(panel):,}행 · 학습 {len(train):,}행 · 종목 {panel.ticker.nunique()}")

    signal = pd.Series(True, index=panel.index)
    for name in best["formula_names"]:
        q = best["optimal_thresholds"][name]
        low = str(polarity.get(name, "higher_is_more_true")).lower() in (
            "lower_is_more_true", "lower", "inverse")
        # 임계는 그 종목의 **학습구간** 분위다. 검증·Test 를 보지 않는다.
        level = (1 - q) if low else q
        thr = train.groupby("ticker")[name].quantile(level)
        got = panel["ticker"].map(thr)
        cond = panel[name].le(got) if low else panel[name].ge(got)
        signal &= cond.fillna(False)
        print(f"   {name}: 분위 {q} · polarity {'low' if low else 'high'} · 통과 {cond.mean():.1%}")

    panel["score"] = np.where(signal, 1.0, np.nan)
    stamp = pd.read_csv(MAP)
    stamp["pseudo_date"] = pd.to_datetime(stamp["pseudo_date"].astype(str)).dt.strftime("%Y-%m-%d")
    frame = panel.merge(stamp, left_on="timestamp", right_on="pseudo_date", how="inner")
    frame = frame.rename(columns={"ticker": "instrument"})[["datetime", "instrument", "score", "timestamp"]]
    frame["datetime"] = pd.to_datetime(frame["datetime"])

    for split, (lo, hi), name in ((VALID, VALID, "scores_valid"), (TEST, TEST, "scores_test")):
        part = frame[frame.timestamp.between(lo, hi)].drop(columns="timestamp")
        part = part.set_index(["datetime", "instrument"]).sort_index()
        part.to_parquet(OUT / f"{name}.parquet")
        live = int(part.score.notna().sum())
        print(f" {name}: {len(part):,}행 · 신호 {live:,} ({live/len(part):.1%}) · "
              f"{part.index.get_level_values(0).min()} ~ {part.index.get_level_values(0).max()}")

    (OUT / "provenance.json").write_text(json.dumps({
        "outer": outer, "selection": "highest Validation (Optuna window) calmar; Test not inspected",
        "calmar": best_value, "formulas": best["formula_names"],
        "thresholds": best["optimal_thresholds"],
        "polarity": {k: polarity.get(k) for k in best["formula_names"]},
        "threshold_basis": f"per-ticker quantile on the training window {TRAIN[0]}~{TRAIN[1]}",
        "signal": "boolean AND of all formulas; score=1.0 where true, NaN otherwise",
        "panel": f"data/price_with_formulas_iter_{iteration}.parquet",
    }, ensure_ascii=False, indent=1))
    print(" 기록:", (OUT / "provenance.json").relative_to(REPO))


if __name__ == "__main__":
    main()
