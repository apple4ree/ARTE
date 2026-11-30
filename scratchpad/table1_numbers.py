"""Table 1 (tab:main_results) 의 숫자를 산출물에서 뽑는다. 새 비교군이 들어오면 다시 돌린다.

    .venv/bin/python scratchpad/table1_numbers.py

Daily Sharpe = 일별 수익의 평균 ÷ 표준편차. **연율화하지 않는다** — 구간이 5일이라
×sqrt(252) 를 곱하면 28~75 가 나오고 그 크기는 경제적으로 믿을 수 없다. 분 단위 계좌
평가액으로 관측을 1,950 개까지 늘려도 값이 같고(38.4, Newey-West 36.7, 분 자기상관 +0.008)
추정 오차 문제가 아니다 — 5일이 고르게 좋아서 일변동성이 0.5% 인 것이 원인이다.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parent.parent
EXP = REPO / "framework/Experiments/databento_us_split_20260918"
T1 = REPO / "framework/Experiments/table1_20261001T090728Z"
ARTE_RUN, ARTE_UNIT = "research_20261002T034143Z", "KS001__D1"   # 주문 $10만, 비교군과 같은 크기


def daily(portfolio):
    return np.array([d["return"] for d in portfolio["daily_returns"]])


def row(label, portfolio):
    r = daily(portfolio)
    sd = r.std(ddof=1)
    return {"방법": label, "Return (%)": round(r.sum() * 0 + portfolio["total_return"] * 100, 2),
            "MDD (%)": round(portfolio["max_drawdown"] * 100, 2),
            "Daily Sharpe": round(float(r.mean() / sd), 2) if sd > 0 else None,
            "일수": len(r)}


def main():
    rows = []
    fin = json.loads((EXP / ARTE_RUN / "06_final/final_artifact.json").read_text())["payload"]["units"]
    for m in ("ofi", "book"):
        rows.append(row(m, json.loads((T1 / m / "result.json").read_text())["account"]))
    q = T1 / "learned_queue"
    for p in sorted(q.iterdir()):
        f = p / "account/result.json"
        if p.is_dir() and f.exists():
            a = json.loads(f.read_text())
            rows.append(row(p.name, a.get("account") or a))
    for label, rel in (("dqn (재학습)", "retrain/dqn/account/result.json"),
                       ("ddpg (재학습)", "retrain/ddpg/account/result.json"),
                       ("favor", "favor/account/result.json"),
                       ("random search", "random_search/result.json"),
                       ("random search (발굴픽 RS011)",
                        "random_search_discovery_pick_RS011/result.json"),
                       ("gp", "gp/result.json")):
        f = T1 / rel
        if f.exists():
            a = json.loads(f.read_text())
            rows.append(row(label, a.get("account") or a))
    rows.append(row(f"ARTE ({ARTE_UNIT})", fin[ARTE_UNIT]["metrics"]["portfolio"]))
    width = max(len(r["방법"]) for r in rows) + 2
    print(f"{'방법':<{width}}{'Return (%)':>11}{'MDD (%)':>9}{'Daily Sharpe':>14}{'일수':>5}")
    for r in rows:
        print(f"{r['방법']:<{width}}{r['Return (%)']:>11.2f}{r['MDD (%)']:>9.2f}"
              f"{r['Daily Sharpe']:>14.2f}{r['일수']:>5}")
    print("\n연율화하면: " + " · ".join(
        f"{r['방법']} {r['Daily Sharpe'] * np.sqrt(252):.0f}" for r in rows if r["Daily Sharpe"]))


if __name__ == "__main__":
    main()
