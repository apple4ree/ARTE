"""쓸모 예시 2 (탐색, 사전등록 밖): 새 시나리오가 과거에 없던 집행 결과를 보여 주나.

렌더러 경로에는 5단계 호가가 없어 (중간가·스프레드·잔량 합·불균형·체결량), 그 채널로 두 가지를 잰다.
- TWAP 매도: 매초 1단위 (종목 1호가 수량 중앙값) 를 매수호가 (중간가 − 스프레드/2) 에 판다. 손실 = 시작 중간가 − 평균 체결가,
  종목 보통 10초 움직임으로 나눔.
- 수동 매도: t=0 에 매도호가에 1단위를 걸고, 매수 체결량 누적이 1단위에 닿는 초 (60초 안에 안 닿으면 미체결).
비교: 테스트 날짜 실제 1분 (60초 간격) 분포 대 열세 번째 등록 경로 (steer, gpt_channel, gpt_renderer). 과거 부재 칸을 완전 만족한
렌더러 경로 (새 시나리오) 가 실제 1%~99% 밖으로 나가는 비율을 본다.

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.usecase2
"""
from __future__ import annotations

import json
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd

from . import config as C
from . import heldout as H
from . import novel_render as NR
from . import novel_test as NT
from . import renderer as R
from . import steer as S
from . import windows as W
from . import writer as X
from . import writer4 as W4
from . import writer_test as WT
from .grid import units

OUT = C.REPORT / "usecase2"


def measures(p, symbol):
    u, unit = H.ref(symbol), units()[symbol]
    bid = p["mid"][1:] - p["spread"] / 2
    twap = (p["mid"][0] - bid.mean()) / u["move"]
    filled = np.flatnonzero(np.cumsum(p["buy"]) >= unit)
    return {"twap": twap, "fill_s": float(filled[0] + 1) if len(filled) else np.nan, "unfilled": float(len(filled) == 0)}


def real_rows(symbol):
    out = []
    for date in C.TEST:
        a = R.arrays(symbol, date)
        for lo, hi in C.SLOTS:
            for t0 in range(W.second(lo) + C.PAST_S, W.second(hi) - 61, 60):
                out.append({"kind": "real", "symbol": symbol, **measures(R.frame_at(a, t0), symbol)})
    return out


def main():
    reqs = {sc[0]: (i, sc) for i, sc in enumerate(WT.requests())}
    old = WT.raw()
    eps = [json.loads(l) for l in (NR.OUT / "episodes.jsonl").read_text().splitlines()]
    st = {(sym, s.t0): s for sym in C.SYMBOLS for s in NR.starts(sym)}
    counts = pd.read_csv(NT.HISTORY).set_index(["request", "symbol", "writer"])["real_full"]
    rows, items, meta = [], [], []
    for e in eps:
        s = st[(e["symbol"], e["t0"])]
        i, sc = reqs[e["request"]]
        p = X.to_frame(s, e["path"])[0]
        items.append((s, p))
        meta.append((s, sc))
        rows.append({"kind": "gpt_channel", "symbol": s.symbol, "request": sc[0], "novel": novel(W4.render(s, i, e["path"])[0], s, sc, counts),
                     **measures(W4.render(s, i, e["path"])[0], s.symbol)})
        r = old.get(f"steer|gpt|{s.symbol}|{sc[0]}")
        if r:
            for j in range(4):
                q = H.frame(s, S.generate(s, S.parse(r["response"])[0], np.random.default_rng([C.SEED, 99, i, C.SYMBOLS.index(s.symbol), s.t0, j])))
                rows.append({"kind": "steer", "symbol": s.symbol, "request": sc[0], "novel": novel(q, s, sc, counts), **measures(q, s.symbol)})
    for (s, sc), q in zip(meta, R.render_many(items, C.SEED)):
        rows.append({"kind": "gpt_renderer", "symbol": s.symbol, "request": sc[0], "novel": novel(q, s, sc, counts), **measures(q, s.symbol)})
    with ProcessPoolExecutor(6) as pool:
        real = [r for rs in pool.map(real_rows, C.SYMBOLS) for r in rs]
    d = pd.DataFrame(rows + real)
    band = d[d.kind == "real"].groupby("symbol")["twap"].quantile([0.01, 0.99]).unstack()
    d["outside"] = [(t < band.loc[y, 0.01]) or (t > band.loc[y, 0.99]) for y, t in zip(d["symbol"], d["twap"])]
    summ = d.groupby("kind").agg(n=("twap", "size"), twap_q05=("twap", lambda x: x.quantile(0.05)), twap_q50=("twap", "median"),
                                 twap_q95=("twap", lambda x: x.quantile(0.95)), outside=("outside", "mean"), unfilled=("unfilled", "mean"),
                                 fill_med=("fill_s", "median"))
    nov = d[d["novel"] == 1].groupby("kind").agg(n=("twap", "size"), outside=("outside", "mean"), unfilled=("unfilled", "mean"))
    OUT.mkdir(parents=True, exist_ok=True)
    d.to_csv(OUT / "usecase2_rows.csv", index=False)
    summ.to_csv(OUT / "usecase2_summary.csv")
    nov.to_csv(OUT / "usecase2_novel.csv")
    print(summ.round(3).to_string())
    print("paths that fully satisfy at least one checklist in a cell absent from history:")
    print(nov.round(3).to_string())


def novel(p, s, sc, counts):
    """이 경로가 과거 부재 칸의 기준표 하나라도 완전히 만족하면 1."""
    u = H.ref(s.symbol)
    return float(any(counts[(sc[0], s.symbol, w)] == 0 and H.satisfied(p, sc[2][w], u, False) == 1 for w in WT.PANEL))


if __name__ == "__main__":
    main()
