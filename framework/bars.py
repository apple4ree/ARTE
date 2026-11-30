"""틱을 분봉으로 접는다. 봉 단위로 도는 비교군(LSTM·DQN·FaVOR 등)의 공통 입력.

**왜 필요한가.** 이 연구의 비교 대상은 봉 데이터로 도는 방법들이다. 그런데 그들을 원래 시간
단위(일봉)로 돌리면 우리 구간에서 표본이 안 나온다 — 발굴 8일이면 종목당 관측 8개라 LSTM 의
lookback 창 하나도 못 채우고, 평가 4일이면 종목당 거래 4번이다.

같은 원본 틱을 1분봉으로 접으면 학습 74,880개 · 평가 37,440개(24종목 기준)가 되어 그 방법들이
실제로 학습·평가될 수 있다. **데이터도 기간도 종목도 같고 시간 단위만 다르다.**

**인과성.** 봉 하나는 그 구간 안의 틱만으로 만든다. 그리고 그 봉을 보고 내리는 결정은 **다음 봉의
첫 틱**에서만 집행할 수 있다 — `decision_tick` 이 그 자리다. 같은 봉 안에서 결정하고 집행하면
미래를 보는 것이다.

**집행은 우리 엔진.** 봉 모델이 내는 것은 "지금 사라" 신호뿐이고, 실제 체결은 다른 가설과 똑같이
BID1 지정가 + 정본 청산으로 한다. 그래야 차이가 방법에서 오지 체결 가정에서 오지 않는다
(FINSABER 가 FinMem·FinAgent 를 통제 하네스에서 다시 돌렸더니 유의한 알파가 사라졌다).

    from framework import bars
    table = bars.minute_bars(arrays)      # data.load 가 준 배열
"""
from __future__ import annotations

from typing import Any, Mapping

import numpy as np
import pandas as pd

from .catalog import SESSION_OPEN_SECONDS

BAR_SECONDS = 60


def _session_open(arrays: Mapping[str, Any]) -> float:
    """장 여는 시각(자정 기준 초). 로더가 주면 그것을, 없으면 한국장 09:00."""
    return float(arrays.get("session_open_s", SESSION_OPEN_SECONDS))


def minute_bars(arrays: Mapping[str, Any], *, seconds: int = BAR_SECONDS) -> pd.DataFrame:
    """한 종목-일의 틱을 봉으로 접는다.

    봉마다 남기는 것
      · 시각·틱 범위 — `first_tick`..`last_tick` 은 그 봉을 만든 틱, `decision_tick` 은 그것을
        보고 살 수 있는 가장 이른 틱(다음 봉의 첫 틱). 마지막 봉은 `decision_tick` 이 없다
      · 가격 OHLC (중간가) 와 수익률
      · 미시구조 요약 — 스프레드·호가 잔량 불균형·체결량. 봉 모델이 쓸 최소한만 둔다

    틱이 하나도 없는 분은 행을 만들지 않는다. 비어 있는 봉을 0 으로 채우면 "거래가 없었다"와
    "가격이 0 이다"를 섞는다 — 필요하면 쓰는 쪽이 재색인한다.
    """
    time_s = np.asarray(arrays["time_s"], dtype=float)
    if len(time_s) == 0:
        return pd.DataFrame(columns=["bar", "start_s", "first_tick", "last_tick", "decision_tick"])
    bid = np.asarray(arrays["bid_price"], dtype=float)[:, 0]
    ask = np.asarray(arrays["ask_price"], dtype=float)[:, 0]
    mid = (bid + ask) / 2.0
    bid_qty = np.asarray(arrays["bid_qty"], dtype=float)[:, 0]
    ask_qty = np.asarray(arrays["ask_qty"], dtype=float)[:, 0]

    index = np.floor((time_s - _session_open(arrays)) / float(seconds)).astype(np.int64)
    order = np.arange(len(time_s))
    frame = pd.DataFrame({
        "bar": index, "tick": order, "time_s": time_s, "mid": mid,
        "spread_bps": np.divide((ask - bid) * 1e4, mid, out=np.full(len(mid), np.nan), where=mid > 0),
        "book_imbalance": np.divide(bid_qty - ask_qty, bid_qty + ask_qty,
                                    out=np.full(len(mid), np.nan), where=(bid_qty + ask_qty) > 0),
    })
    frame = frame.loc[np.isfinite(frame["mid"]) & (frame["mid"] > 0)]
    if frame.empty:
        return pd.DataFrame(columns=["bar", "start_s", "first_tick", "last_tick", "decision_tick"])
    grouped = frame.groupby("bar", sort=True)
    table = pd.DataFrame({
        "bar": grouped["bar"].first().to_numpy(),
        "start_s": grouped["time_s"].first().to_numpy(),
        "end_s": grouped["time_s"].last().to_numpy(),
        "first_tick": grouped["tick"].first().to_numpy(),
        "last_tick": grouped["tick"].last().to_numpy(),
        "ticks": grouped.size().to_numpy(),
        "open": grouped["mid"].first().to_numpy(),
        "high": grouped["mid"].max().to_numpy(),
        "low": grouped["mid"].min().to_numpy(),
        "close": grouped["mid"].last().to_numpy(),
        "mean_spread_bps": grouped["spread_bps"].mean().to_numpy(),
        "mean_book_imbalance": grouped["book_imbalance"].mean().to_numpy(),
    })
    table["traded_volume"] = _bar_volume(arrays, frame, grouped)
    # 이 봉을 보고 살 수 있는 가장 이른 틱 = 다음 봉의 첫 틱. 같은 봉 안에서 집행하면 미래를 본다
    table["decision_tick"] = np.r_[table["first_tick"].to_numpy()[1:], -1]
    table["return_bps"] = np.r_[np.nan, np.diff(table["close"]) / table["close"][:-1] * 1e4]
    return table.reset_index(drop=True)


def _bar_volume(arrays: Mapping[str, Any], frame: pd.DataFrame, grouped) -> np.ndarray:
    """봉 안에서 실제로 오간 수량. 체결 배열이 없으면 0 으로 둔다."""
    volumes = arrays.get("trade_volumes")
    offsets = arrays.get("trade_offsets")
    if volumes is None or offsets is None or not len(np.asarray(volumes)):
        return np.zeros(len(grouped), dtype=float)
    volumes = np.asarray(volumes, dtype=float)
    offsets = np.asarray(offsets, dtype=np.int64)
    # 체결 하나가 어느 호가 구간에 속하는지 → 그 틱의 봉 번호
    quote_of_trade = np.clip(np.searchsorted(offsets, np.arange(len(volumes)), side="right") - 1,
                             0, len(arrays["time_s"]) - 1)
    bar_of_tick = pd.Series(frame["bar"].to_numpy(), index=frame["tick"].to_numpy())
    bars_hit = bar_of_tick.reindex(quote_of_trade).to_numpy()
    good = np.isfinite(bars_hit)
    totals = pd.Series(volumes[good]).groupby(bars_hit[good]).sum()
    return totals.reindex(grouped["bar"].first().to_numpy()).fillna(0.0).to_numpy()


def causality_report(table: pd.DataFrame) -> dict[str, Any]:
    """봉이 미래를 보지 않는지 확인할 수 있는 수. 테스트와 산출물 기록에 쓴다."""
    if table.empty:
        return {"bars": 0, "decision_after_bar": True, "last_bar_has_no_decision": True}
    usable = table.loc[table["decision_tick"] >= 0]
    return {
        "bars": int(len(table)),
        "usable_bars": int(len(usable)),
        # 결정 틱은 언제나 그 봉의 마지막 틱보다 뒤여야 한다
        "decision_after_bar": bool((usable["decision_tick"] > usable["last_tick"]).all()),
        "last_bar_has_no_decision": bool(table["decision_tick"].iloc[-1] == -1),
        "median_ticks_per_bar": float(table["ticks"].median()),
    }
