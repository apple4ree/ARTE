"""종목별 왕복 수수료가 손익에 반영되는지 본다.

미국 수수료는 주당 정액이라 같은 $10만을 거래해도 종목마다 비용이 12배 다르다
(실측 ASML 0.0035% ~ BMNR 0.041%). 계좌 단위 단일 비율로 매기면 저가 종목의 비용을 낮게,
고가 종목의 비용을 높게 본다. 그 차이가 부호를 가르므로 종목별로 매겨야 한다.
"""
from __future__ import annotations

import numpy as np

from framework.portfolio import Replay
from .test_portfolio import book, prepared

BASE = {"initial_cash_krw": 100000, "notional_krw": 1000, "fee_bps": 10.0}


def _run(settings, symbols=("A", "B")):
    r = Replay("C", settings)
    day = {}
    for s in symbols:
        a = book(times=(0, 1, 2, 3), depth=10, sell=30, buy=30)
        day[s] = prepared(a, [1, 0, 0, 0], horizon_seconds=1)
    r.day("20260318", day)
    return r


def test_single_fee_is_used_when_no_table_is_given():
    r = _run(dict(BASE))
    rows = {x["symbol"]: x for x in r.rows if x["executed_quantity"] > 0}
    assert rows
    for row in rows.values():
        assert abs(row["cost_krw"] - row["entry_value_krw"] * 0.001) < 1e-9


def test_table_overrides_the_single_fee_per_symbol():
    r = _run({**BASE, "fee_bps_by_symbol": {"A": 1.0, "B": 40.0}})
    rows = {x["symbol"]: x for x in r.rows if x["executed_quantity"] > 0}
    assert set(rows) == {"A", "B"}
    assert abs(rows["A"]["cost_krw"] - rows["A"]["entry_value_krw"] * 0.0001) < 1e-9
    assert abs(rows["B"]["cost_krw"] - rows["B"]["entry_value_krw"] * 0.0040) < 1e-9
    # 같은 가격·같은 수량인데 비용이 40배라 손익도 갈린다
    assert rows["B"]["cost_krw"] > rows["A"]["cost_krw"] * 39


def test_symbol_not_in_the_table_falls_back_to_the_single_fee():
    r = _run({**BASE, "fee_bps_by_symbol": {"A": 1.0}})
    rows = {x["symbol"]: x for x in r.rows if x["executed_quantity"] > 0}
    assert abs(rows["B"]["cost_krw"] - rows["B"]["entry_value_krw"] * 0.001) < 1e-9


def test_net_bps_uses_the_symbol_fee():
    r = _run({**BASE, "fee_bps_by_symbol": {"A": 1.0, "B": 40.0}})
    closed = {x["symbol"]: x for x in r.rows if x["net_bps"] is not None}
    assert set(closed) == {"A", "B"}
    gap = (closed["A"]["gross_bps"] - closed["A"]["net_bps"],
           closed["B"]["gross_bps"] - closed["B"]["net_bps"])
    assert abs(gap[0] - 1.0) < 1e-6 and abs(gap[1] - 40.0) < 1e-6


def test_cash_reservation_uses_the_symbol_fee():
    """비싼 종목은 같은 금액을 사려고 더 많은 현금을 묶어야 한다."""
    cheap = _run({**BASE, "fee_bps_by_symbol": {"A": 1.0}}, symbols=("A",))
    dear = _run({**BASE, "fee_bps_by_symbol": {"A": 400.0}}, symbols=("A",))
    a, b = cheap.rows[0], dear.rows[0]
    assert a["executed_quantity"] == b["executed_quantity"]      # 수량은 같다
    assert b["cost_krw"] > a["cost_krw"] * 399
