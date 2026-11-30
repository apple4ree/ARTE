"""쓸모 예시 (발굴 구간 탐색, 사전등록 밖): 60초 TWAP 매도를 시뮬레이터마다 돌려 실행 손실 분포를 비교한다.

매초 종목 단위 수량(창고 1호가 수량 중앙값) 1개를 그 초의 매수호가에 판다 (5단계를 위에서부터 먹는다, 자기 주문의 충격은 없음).
손실 = 시작 중간가 − 평균 체결가 (틱). 시작점은 감사 실험 B 의 테스트 시작점 20개 (NVDA·MSFT).
- real: 그 시작점의 실제 60초. 참고 분포로 테스트 칸 안 모든 60초 (30초 간격) 도 쓴다.
- write: 감사 실험 B 의 LLM 이 직접 쓴 60초 (모델마다 경로 3개).
- stitch: 목표값 생성기에 목표 없음 (= 조종 없는 이어붙이기), 경로 20개.
- stress: Claude 가 스트레스 요청을 목표값으로 바꾼 일정 (종목마다 호출 1번), 경로 20개.

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.usecase
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd

from . import call
from . import config as C
from . import control as K
from . import steer as S
from . import windows as W
from .grid import load, units
from .run import run_dir

STRESS = "A sell-off into a thin book: the price falls fast and the book gets thin."
LOG = C.DATA / "control" / "usecase_raw.jsonl"
OUT = C.REPORT / "usecase"


def shortfall(x, m0, unit):
    """x = 1~60초 행. 매초 unit 주를 매수호가 5단계에 판다."""
    paid = []
    for t in range(len(x["buy"])):
        left, got = unit, 0.0
        for px, q in zip(x["bid_px"][t], x["bid_q"][t]):
            take = min(left, q)
            got, left = got + take * px, left - take
            if left <= 0:
                break
        got += left * x["bid_px"][t][-1]                  # 5단계를 다 먹으면 마지막 가격에 나머지
        paid.append(got / unit)
    return m0 - np.mean(paid)


def schedule(symbol):
    call.SYSTEM = K.SYSTEM
    have = {}
    if LOG.exists():
        have = {json.loads(l)["key"]: json.loads(l) for l in LOG.read_text().splitlines()}
    key = f"claude|{symbol}|stress|steer"
    r = have.get(key) or call.generate(key, "claude", S.TEXT.format(symbol=symbol, text=STRESS, **K.ref(symbol)), LOG, S.SCHEMA)
    return S.parse(r["response"])[0]


def main():
    LOG.parent.mkdir(parents=True, exist_ok=True)
    unit = units()
    every = C.SYMBOLS
    C.SYMBOLS = ("NVDA", "MSFT")                 # 감사 실험 B 의 시작점은 두 종목 목록으로 뽑았다 (control 이 목록을 늘려 둠)
    starts = W.b_starts()
    C.SYMBOLS = every
    plans = {sym: schedule(sym) for sym in ("NVDA", "MSFT")}
    written = [json.loads(l) for l in (run_dir("b", "test") / "b_paths.jsonl").read_text().splitlines()]
    rows = []
    for s in starts:
        g = load(s.symbol, s.date)
        m0 = (g["bid_px"][s.t0, 0] + g["ask_px"][s.t0, 0]) / 2
        u = unit[s.symbol]
        real = {k: g[k][s.t0 + 1:s.t0 + 61] for k in W.KEYS}
        rows.append({"symbol": s.symbol, "sim": "real", "loss": shortfall(real, m0, u)})
        for w in (w for w in written if w["start"] == s.id):
            x = {k: np.array(v) for k, v in w["rows"].items()}
            rows.append({"symbol": s.symbol, "sim": f"write_{w['model']}", "loss": shortfall(x, m0, u)})
        for name, plan in (("stitch", [dict(S.EMPTY)] * K.ROUNDS), ("stress", plans[s.symbol])):
            for j in range(20):
                x = S.generate(s, plan, np.random.default_rng([C.SEED, 51, int(s.date), s.t0, j]))
                rows.append({"symbol": s.symbol, "sim": name, "loss": shortfall(x, m0, u)})
    # 참고: 테스트 칸 안 모든 60초 (30초 간격)
    for sym in ("NVDA", "MSFT"):
        for date in C.TEST:
            g = load(sym, date)
            for lo, hi in C.SLOTS:
                for t in range(W.second(lo), W.second(hi) - 61, 30):
                    m0 = (g["bid_px"][t, 0] + g["ask_px"][t, 0]) / 2
                    x = {k: g[k][t + 1:t + 61] for k in W.KEYS}
                    rows.append({"symbol": sym, "sim": "real_all", "loss": shortfall(x, m0, unit[sym])})
    r = pd.DataFrame(rows)
    OUT.mkdir(parents=True, exist_ok=True)
    r.to_csv(OUT / "usecase_runs.csv", index=False)
    q = lambda p: (lambda v: np.quantile(v, p))
    summ = r.groupby(["symbol", "sim"])["loss"].agg(n="size", mean="mean", sd="std", q95=q(0.95), q99=q(0.99))
    summ.to_csv(OUT / "usecase_summary.csv")
    print(json.dumps(plans, indent=None)[:600])
    print(summ.round(2).to_string())


if __name__ == "__main__":
    main()
