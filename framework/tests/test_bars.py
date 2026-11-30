"""틱을 분봉으로 접는다 — 봉 단위 비교군(LSTM·DQN·FaVOR 등)의 공통 입력.

이 파일이 지키는 것은 **인과성** 하나다. 봉을 보고 같은 봉 안에서 사면 미래를 보는 것이고,
그러면 그 비교군은 우리보다 좋게 나오는 게 당연해진다.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from framework import bars


def _arrays(*, ticks=600, seconds_per_tick=1.0, open_s=34200.0, levels=10):
    """분당 60틱짜리 10분치. 가격은 천천히 오른다."""
    time_s = open_s + np.arange(ticks, dtype=float) * seconds_per_tick
    mid = 100.0 + np.arange(ticks) * 0.001
    bid = np.repeat((mid - 0.01)[:, None], levels, axis=1)
    ask = np.repeat((mid + 0.01)[:, None], levels, axis=1)
    qty = np.full((ticks, levels), 100.0)
    return {"time_s": time_s, "bid_price": bid, "ask_price": ask,
            "bid_qty": qty, "ask_qty": qty * 3.0, "session_open_s": open_s}


def test_bars_align_to_the_session_open_not_to_midnight():
    """미국은 09:30 에 연다. 자정 기준으로 접으면 첫 봉이 30초짜리가 된다."""
    table = bars.minute_bars(_arrays())
    assert len(table) == 10
    assert table["start_s"].iloc[0] == 34200.0
    assert (table["ticks"] == 60).all()


def test_the_decision_tick_is_always_after_the_bar_that_produced_it():
    table = bars.minute_bars(_arrays())
    usable = table.loc[table["decision_tick"] >= 0]
    assert (usable["decision_tick"] > usable["last_tick"]).all()
    # 결정 틱은 정확히 다음 봉의 첫 틱이다
    assert list(usable["decision_tick"]) == list(table["first_tick"].iloc[1:])


def test_the_last_bar_cannot_be_acted_on():
    """마지막 봉 뒤에는 틱이 없다. 결정 틱을 주면 그 날 밖에서 사는 것이 된다."""
    table = bars.minute_bars(_arrays())
    assert table["decision_tick"].iloc[-1] == -1
    report = bars.causality_report(table)
    assert report["last_bar_has_no_decision"] and report["decision_after_bar"]
    assert report["usable_bars"] == report["bars"] - 1


def test_a_bar_only_sees_ticks_inside_itself():
    """봉의 고가·저가가 그 구간 틱에서만 나와야 한다."""
    arrays = _arrays()
    mid = (arrays["bid_price"][:, 0] + arrays["ask_price"][:, 0]) / 2.0
    table = bars.minute_bars(arrays)
    for _, row in table.iterrows():
        window = mid[int(row["first_tick"]): int(row["last_tick"]) + 1]
        assert row["high"] == window.max() and row["low"] == window.min()
        assert row["open"] == window[0] and row["close"] == window[-1]


def test_minutes_without_ticks_produce_no_row():
    """빈 분을 0 으로 채우면 '거래 없음'과 '가격 0'이 섞인다."""
    arrays = _arrays(ticks=120)
    arrays["time_s"] = np.r_[arrays["time_s"][:60], arrays["time_s"][:60] + 300.0]
    table = bars.minute_bars(arrays)
    assert list(table["bar"]) == [0, 5]          # 1~4분은 행이 없다
    assert len(table) == 2


def test_krx_default_open_is_used_when_the_loader_gives_no_hook():
    arrays = _arrays(open_s=32400.0)
    del arrays["session_open_s"]                  # 한국 로더는 훅을 주지 않는다
    table = bars.minute_bars(arrays)
    assert table["bar"].iloc[0] == 0 and table["start_s"].iloc[0] == 32400.0


def test_empty_input_does_not_raise():
    empty = {"time_s": np.array([]), "bid_price": np.zeros((0, 10)),
             "ask_price": np.zeros((0, 10)), "bid_qty": np.zeros((0, 10)),
             "ask_qty": np.zeros((0, 10))}
    assert bars.minute_bars(empty).empty
    assert bars.causality_report(pd.DataFrame())["bars"] == 0
