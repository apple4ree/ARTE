from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from framework import canonical as K, fill, ledger
from framework.portfolio import CashAccount, Replay


def test_summary_curve_reuses_one_block_and_preserves_drawdown():
    from framework.execution.portfolio import EquityCurve
    curve = EquityCurve(retain=False, initial=120.)
    block = curve.buffer("day1")
    block[:, 4] = 100.
    block[-1, 4] = 200.
    curve.advance(len(block))
    curve.write("day1", 1, 0, 0, 0, 80.)
    curve.write("day2", 2, 0, 0, 0, 150.)
    assert len(curve.blocks) == 1 and len(curve) == len(block) + 2
    assert curve.max_drawdown() == pytest.approx(0.6)
    curve.write("day2", 3, 0, 0, 0, 50.)
    assert curve.max_drawdown() == pytest.approx(0.75)


def test_ledger_link_is_safe_on_rerun_and_supports_copy(tmp_path, monkeypatch):
    from framework.execution import portfolio
    source, output = tmp_path / "unit.parquet", tmp_path / "ledger.parquet"
    portfolio._write_ledger(pd.DataFrame({"x": [1]}), source)
    portfolio.publish_ledger(source, output)
    assert output.samefile(source)
    portfolio._write_ledger(pd.DataFrame({"x": [2]}), source)
    assert pd.read_parquet(output).x.tolist() == [1]
    def unsupported(*args):
        raise OSError()
    monkeypatch.setattr(portfolio.os, "link", unsupported)
    portfolio.publish_ledger(source, output)
    assert pd.read_parquet(output).x.tolist() == [2]


def book(times=(0, 1, 2, 3), bid=100, ask=101, depth=1000, sell=0, buy=0):
    n = len(times)
    return {"time_s": np.asarray(times, float), "local_time": np.arange(n, dtype=np.int64),
        "bid_price": np.tile([bid, bid - 1, bid - 2], (n, 1)).astype(float),
        "ask_price": np.tile([ask, ask + 1, ask + 2], (n, 1)).astype(float),
        "bid_qty": np.tile([depth, 0, 0], (n, 1)).astype(float),
        "ask_qty": np.tile([depth, 0, 0], (n, 1)).astype(float),
        "sell_volume": np.full(n, sell, float), "sell_min_price": np.full(n, bid, float),
        "buy_volume": np.full(n, buy, float), "buy_max_price": np.full(n, ask, float)}


def prepared(arrays, signal, **changes):
    job = {"limit_entry": True, "limit_exit": True, "entry_max_rest_seconds": 2,
        "entry_max_rest_ticks": 100, "cancel_when_entry_signal_false": False,
        "horizon_seconds": 10, "stop_gross_bps": None, "trailing_drawdown_gross_bps": None}
    job.update(changes)
    signal = np.asarray(signal, bool)
    return {"arrays": arrays, "signal": signal, "entry_condition": signal,
            "job": job, "blocked": 0, "features": {}}


def test_cash_reservation_partial_spend_and_release():
    a = CashAccount(1000)
    assert a.reserve(1, 600)
    assert not a.reserve(2, 500)
    a.spend(1, 200)
    assert a.cash == 800 and a.reserved == 400 and a.available == 400
    assert a.release(1) == 400
    assert a.available == 800
    assert a.reserve(2, 500)
    with pytest.raises(ValueError):
        a.spend(2, 501)


def test_cash_rejections_are_counted_without_rows_or_positions():
    r = Replay('C', {'initial_cash_krw': 1, 'notional_krw': 1000})
    r.day('20260318', {'A': prepared(book(times=tuple(range(20))), np.ones(20, bool))})
    assert len(r.rows) == len(r.orders) == 0
    assert r.skipped_insufficient_cash == {('A', '20260318'): 20}
    assert r.position_revision == 0
    s = r.summary(['20260318'])
    assert s['net_pnl_krw'] == 0 and s['skipped_insufficient_cash'] == 20


def test_date_specific_members_do_not_request_absent_symbol_days(monkeypatch, tmp_path):
    from framework import portfolio
    from framework.tests.test_free_research import strategy
    from framework.workflows import free_research as F
    captured = []
    def capture(jobs, *args, **kwargs):
        captured.extend(jobs)
        return {}
    monkeypatch.setattr(portfolio, "build", capture)
    frozen = F._frozen_strategy(strategy(), {"imbalance_q": 0.3}, symbols_by_date={
        "20260421": ["A"], "20260422": ["B"]})
    members = F._replay_members(frozen, ["A", "B"], ["20260421", "20260422"])
    K.run_backtest({"C": frozen["contract"]}, {"C": members}, ["20260421", "20260422"], tmp_path / "ledger.parquet")
    assert {(j["symbol"], j["date"]) for j in captured} == {("A", "20260421"), ("B", "20260422")}


def test_partial_queue_does_not_erase_filled_quantity_on_timeout():
    a = book(depth=10, sell=20)
    order = fill.LimitOrder.post(a, 0, fill.BUY, 100, max_seconds=2)
    assert order.advance(a, 1) == 10
    assert order.remaining == 90 and order.status == "OPEN"
    assert order.advance(a, 2) == 20
    assert order.remaining == 70 and order.status == fill.TIMEOUT
    assert order.advance(a, 3) == 0


@pytest.mark.parametrize("side", [fill.BUY, fill.SELL])
@pytest.mark.parametrize("exact_trades", [False, True])
def test_return_to_best_does_not_count_previous_trades_twice(side, exact_trades):
    a = book(times=(0, 1, 2, 3, 4), depth=100)
    prefix, trade = ("bid", "sell") if side == fill.BUY else ("ask", "buy")
    price = a[f"{prefix}_price"][0, 0]
    a[f"{prefix}_price"][:, 0] = [price, price - side, price, price, price]
    a[f"{prefix}_qty"][:, 0] = [100, 10, 40, 40, 40]
    a[f"{trade}_volume"][:] = [0, 60, 0, 0, 60]
    if exact_trades:
        a.update(trade_offsets=np.array([0, 0, 1, 1, 1, 2], dtype=np.int64),
                 trade_prices=np.array([price, price]), trade_volumes=np.array([60., 60.]),
                 trade_sides=np.full(2, 1 if side == fill.BUY else 2, dtype=np.int64))
    order = fill.LimitOrder.post(a, 0, side, 20)
    assert order.advance(a, 1) == 0
    assert order.ahead == 40
    assert order.advance(a, 2) == order.advance(a, 3) == 0
    assert order.ahead == 40 and order.remaining == 20
    assert order.advance(a, 4) == 20
    kernel = fill.entry_fills if side == fill.BUY else fill.exit_fills
    status, _, tick = kernel(a, np.array([0]), order_qty=20)
    assert status[0] == fill.FILLED and tick[0] == 4


def test_latency_waits_for_arrival_on_both_entry_and_exit():
    a = book(times=(0, .05, .1, .15, .2, .3, .4), depth=10)
    a['sell_volume'][:] = [0, 1000, 1000, 11, 9, 0, 0]
    a['buy_volume'][:] = [0, 0, 0, 0, 0, 1000, 20]
    r = Replay('C', {'initial_cash_krw': 10000, 'notional_krw': 1000, 'order_latency_ms': 100})
    r.day('20260423', {'A': prepared(a, [1, 0, 0, 0, 0, 0, 0], exit_posted_at_entry=True)})
    row = r.rows[0]
    assert row['entry_arrival_tick'] == 2 and row['fill_tick'] == 3
    assert row['executed_quantity'] == row['sold_quantity'] == 10
    assert row['exit_tick'] == 6 and row['status'] == 'FILLED'
    assert row['entry_arrival_time'] - row['entry_send_time'] == pytest.approx(.1, abs=1e-6)
    assert r.summary(['20260423'])['accounting_identity_ok']


def test_delayed_market_orders_use_arrival_prices_and_sent_quantity():
    a = book(times=(0, .05, .1, .2, .3, .4), depth=100)
    a['ask_price'][2:, 0] = 105
    a['bid_price'][4:, 0] = 90
    r = Replay('C', {'initial_cash_krw': 10000, 'notional_krw': 1000, 'order_latency_ms': 100})
    r.day('20260423', {'A': prepared(a, [1, 0, 0, 0, 0, 0], limit_entry=False, horizon_seconds=.05)})
    row = r.rows[0]
    assert row['order_qty'] == row['executed_quantity'] == 9
    assert row['entry_price'] == 105 and row['exit_price'] == 90
    assert row['fill_tick'] == 2 and row['exit_tick'] == 4
    assert r.summary(['20260423'])['accounting_identity_ok']


def test_delayed_cancel_allows_partial_fill_before_cancel_arrives():
    a = book(times=(0, .1, .15, .2, .25, .3), depth=10)
    a['sell_volume'][3] = 11
    p = prepared(a, [1, 0, 0, 0, 0, 0], cancel_when_entry_signal_false=True)
    p['entry_condition'] = np.array([1, 1, 0, 0, 0, 0], bool)
    r = Replay('C', {'initial_cash_krw': 10000, 'notional_krw': 1000, 'order_latency_ms': 100})
    r.day('20260423', {'A': p})
    row = r.rows[0]
    assert row['executed_quantity'] == 1 and row['fill_tick'] == 3
    assert row['entry_order_terminal_status'] == fill.SIGNAL_LOST
    cancel = next(e for e in r.orders if e['event'] == fill.SIGNAL_LOST)
    assert cancel['time'] - row['entry_send_time'] == pytest.approx(.25, abs=1e-6)
    assert r.account.reserved == 0


def test_delayed_limit_keeps_sent_price_and_crosses_only_within_limit():
    a = book(times=(0, .1, .2), depth=100)
    a['bid_price'][1:] = [98, 97, 96]
    a['ask_price'][1:] = [99, 100, 101]
    a['ask_qty'][1:] = [4, 5, 100]
    r = Replay('C', {'initial_cash_krw': 10000, 'notional_krw': 1000, 'order_latency_ms': 100})
    r.day('20260423', {'A': prepared(a, [1, 0, 0])})
    row = r.rows[0]
    assert row['entry_limit_price'] == 100 and row['order_qty'] == 10
    assert row['executed_quantity'] == 9 and row['fill_tick'] == 1
    buys = [e for e in r.orders if e['event'] == 'BUY_FILL']
    assert [(e['quantity'], e['price']) for e in buys] == [(4, 99), (5, 100)]


def test_limit_exit_keeps_sent_price_when_book_moves_during_latency():
    a = book(times=(0, .1, .2, .25, .4), depth=10)
    a['ask_price'][2:, 0] = 102
    a['buy_volume'][3] = 9
    a['buy_max_price'][3] = 101
    r = Replay('C', {'initial_cash_krw': 10000, 'notional_krw': 1000, 'order_latency_ms': 100})
    r.day('20260423', {'A': prepared(a, [1, 0, 0, 0, 0], limit_entry=False, exit_posted_at_entry=True)})
    assert r.rows[0]['exit_price'] == 101 and r.rows[0]['exit_tick'] == 3


def test_old_limit_can_fill_while_reprice_is_in_flight():
    a = book(times=(0, .1, .2, .25, .3, .4), depth=10)
    a['ask_price'][3:, 0] = 102
    a['buy_volume'][4] = 19
    a['buy_max_price'][4] = 101
    r = Replay('C', {'initial_cash_krw': 10000, 'notional_krw': 1000, 'order_latency_ms': 100})
    r.day('20260423', {'A': prepared(a, [1, 0, 0, 0, 0, 0], limit_entry=False, exit_posted_at_entry=True)})
    sends = [e for e in r.orders if e['event'] == 'SEND_POST_EXIT']
    assert [e['price'] for e in sends] == [101, 102]
    assert r.rows[0]['exit_price'] == 101 and r.rows[0]['exit_tick'] == 4
    assert not any(e['event'] == 'REPRICE_CANCEL' for e in r.orders)
    assert r.summary(['20260423'])['accounting_identity_ok']


def test_data_end_leaves_in_flight_exit_censored_instead_of_filling_it():
    r = Replay('C', {'initial_cash_krw': 10000, 'notional_krw': 1000, 'order_latency_ms': 100})
    r.day('20260423', {'A': prepared(book(times=(0, .1)), [1, 0], limit_entry=False)})
    summary = r.summary(['20260423'])
    assert summary['state'] == 'INCOMPLETE'
    assert r.rows[0]['status'] == 'CENSORED'
    assert r.rows[0]['executed_quantity'] == 9 and r.rows[0]['sold_quantity'] == 0
    assert r.account.reserved == 0


def test_zero_latency_preserves_existing_replay():
    p = prepared(book(sell=2000, buy=2000), [1, 0, 0, 0], exit_posted_at_entry=True)
    settings = {'initial_cash_krw': 10000, 'notional_krw': 1000}
    old, zero = Replay('C', settings), Replay('C', {**settings, 'order_latency_ms': 0})
    old.day('20260423', {'A': dict(p)})
    zero.day('20260423', {'A': dict(p)})
    pd.testing.assert_frame_equal(pd.DataFrame(old.rows), pd.DataFrame(zero.rows))
    pd.testing.assert_frame_equal(pd.DataFrame(old.orders), pd.DataFrame(zero.orders))


def test_end_of_data_does_not_execute_an_in_flight_entry():
    r = Replay('C', {'initial_cash_krw': 10000, 'notional_krw': 1000, 'order_latency_ms': 100})
    r.day('20260423', {'A': prepared(book(times=(0, .05), sell=10000), [1, 0])})
    assert r.rows[0]['entry_arrival_time'] is None
    assert r.rows[0]['executed_quantity'] == 0
    assert r.rows[0]['entry_order_terminal_status'] == 'END_OF_DATA_BEFORE_ARRIVAL'
    assert r.summary(['20260423'])['accounting_identity_ok']


@pytest.mark.parametrize('latency', [-1, float('nan'), float('inf')])
def test_invalid_order_latency_is_rejected(latency):
    with pytest.raises(ValueError, match='order_latency_ms'):
        Replay('C', {'order_latency_ms': latency})


def test_market_order_walks_levels_and_cannot_reuse_snapshot_volume():
    available = np.array([2.0, 3.0, 0.0])
    executions, remaining = fill.market_fills([100, 99, 98], available, 8)
    assert executions == [(2, 100), (3, 99)] and remaining == 3
    assert available.tolist() == [0, 0, 0]
    assert fill.market_fills([100, 99, 98], available, 3) == ([], 3)
    bought, _ = fill.market_fills([100, 110], np.array([1.0, 10.0]), 10, max_notional=320)
    assert bought == [(1, 100), (2, 110)]


@pytest.mark.parametrize("side", [fill.BUY, fill.SELL])
def test_fractional_queue_credit_only_produces_whole_share_fills(side):
    a = book(times=(0, 1, 2, 3, 4), depth=10)
    prefix = "bid" if side == fill.BUY else "ask"
    a[f"{prefix}_qty"][:, 0] = [10, 9, 8, 7, 6]
    order = fill.LimitOrder.post(a, 0, side, 3, qfrac=0,
                                unexplained=0.5, max_seconds=10)
    assert [order.advance(a, i) for i in range(1, 5)] == [0, 1, 0, 1]
    assert order.remaining == 1 and order.status == fill.END_OF_DATA


def test_market_fill_rounds_down_each_level_and_keeps_unspent_budget():
    available = np.array([1.0, 10.0])
    bought, remaining = fill.market_fills([100, 110], available, 3, max_notional=319)
    assert bought == [(1, 100), (1, 110)] and remaining == 1
    assert available.tolist() == [0, 9]
    assert fill.market_fills([100], np.array([0.5]), 1) == ([], 1)


def test_fractional_order_and_fill_quantities_are_rejected():
    with pytest.raises(ValueError):
        fill.LimitOrder.post(book(), 0, fill.BUY, 1.5)
    with pytest.raises(ValueError):
        fill.market_fills([100], np.array([10.0]), 1.5)
    r = Replay("C", {})
    for execute in (r.buy, r.sell):
        with pytest.raises(ValueError):
            execute("A", 0.5, 100)


@pytest.mark.parametrize("fraction", [None, 0.1])
@pytest.mark.parametrize("price,quantity", [(5000, 200), (826000, 1), (1000001, 0)])
def test_fixed_and_compound_orders_use_whole_shares(price, quantity, fraction):
    r = Replay("C", {"initial_cash_krw": 10_000_000, "notional_krw": 1_000_000,
                     "equity_fraction": fraction})
    a = book(times=(0, 1, 2), bid=price, ask=price + 1, sell=2000)
    r.day("20260318", {"A": prepared(a, [1, 0, 0])})
    row = r.rows[0]
    assert row["order_qty"] == row["executed_quantity"] == row["sold_quantity"] == quantity
    assert row["entry_value_krw"] == quantity * price
    assert all(isinstance(e["quantity"], int) for e in r.orders)
    s = r.summary(["20260318"])
    assert s["accounting_identity_ok"] and not s["assumptions"]["fractional_shares"]
    assert s["skipped_below_one_share"] == (quantity == 0)
    if quantity:
        reservation = next(e for e in r.orders if e["event"] == "RESERVE")
        assert reservation["reserved_krw"] == pytest.approx(quantity * price * 1.0023)
    else:
        assert not any(e["event"] in ("RESERVE", "POST_ENTRY", "BUY_FILL") for e in r.orders)
        assert s["ending_cash_krw"] == 10_000_000


def test_limit_order_only_reserves_whole_share_value():
    r = Replay("C", {"initial_cash_krw": 900_000, "notional_krw": 1_000_000})
    a = book(times=(0, 1, 2), bid=826_000, ask=827_000, sell=2000)
    r.day("20260318", {"A": prepared(a, [1, 0, 0])})
    assert r.rows[0]["executed_quantity"] == 1
    assert r.summary(["20260318"])["skipped_insufficient_cash"] == 0


def test_reserved_cash_blocks_other_symbol_until_expiry_even_without_quotes():
    r = Replay("C", {"initial_cash_krw": 1000, "notional_krw": 600, "fee_bps": 0})
    a = prepared(book(times=(0, 5)), [1, 0], entry_max_rest_seconds=2)
    b = prepared(book(times=(1, 3, 4)), [1, 1, 0])
    r.day("20260318", {"A": a, "B": b})
    s = r.summary(["20260318"])
    assert s["skipped_insufficient_cash"] == 1 and len(r.rows) == 2
    assert r.rows[1]["symbol"] == "B" and r.rows[1]["entry_time"] % 86400 == 3
    assert s["net_pnl_krw"] == 0 and r.account.reserved == 0
    assert any(e["event"] == fill.TIMEOUT and e["time"] % 86400 == 2 for e in r.orders)


def test_partial_entry_timeout_keeps_position_and_charges_only_filled_cost():
    r = Replay("C", {"initial_cash_krw": 10000, "notional_krw": 1000})
    a = book(times=(0, 1, 2, 3), depth=10, sell=13)
    a["sell_volume"][2:] = 0
    r.day("20260318", {"A": prepared(a, [1, 0, 0, 0])})
    s = r.summary(["20260318"])
    row = r.rows[0]
    assert row["executed_quantity"] == row["sold_quantity"] == 3
    assert row["cost_krw"] == pytest.approx(300 * 23 / 10000)
    assert row["status"] == "FILLED" and row["partial_entry"]
    assert s["net_pnl_krw"] == pytest.approx(-0.69)
    assert r.account.reserved == 0


def test_market_exit_uses_depth_vwap_and_reports_unliquidated_remainder():
    r = Replay("C", {"initial_cash_krw": 10000, "notional_krw": 1000, "fee_bps": 0})
    a = book(times=(0, 1, 2), depth=10, sell=30)
    a["bid_qty"][2] = [2, 3, 0]
    r.day("20260318", {"A": prepared(a, [1, 0, 0])})
    s = r.summary(["20260318"])
    row = r.rows[0]
    assert row["executed_quantity"] == 10 and row["sold_quantity"] == 5
    assert row["exit_value_krw"] == 497
    assert s["open_positions"] == {"A": 5}
    assert s["state"] == "INCOMPLETE" and s["objective"]["value"] is None
    assert s["ending_equity_krw"] == 9997


def test_fixed_and_compound_sizes_follow_actual_profit_across_days():
    reports = []
    for fraction in (None, 0.1):
        r = Replay("C", {"initial_cash_krw": 1000, "notional_krw": 100, "equity_fraction": fraction, "fee_bps": 0})
        for date in ("20260318", "20260319"):
            a = book(times=(0, 1, 2), depth=10, sell=20)
            a["bid_price"][2] = [110, 109, 108]
            a["ask_price"][2] = [111, 112, 113]
            r.day(date, {"A": prepared(a, [1, 0, 0])})
        reports.append((r, r.summary(["20260318", "20260319"])))
    assert [x["notional_krw"] for x in reports[0][0].rows] == [100, 100]
    assert [x["notional_krw"] for x in reports[1][0].rows] == [100, 101]
    assert reports[0][1]["net_pnl_krw"] == pytest.approx(20)
    assert [x["order_qty"] for x in reports[1][0].rows] == [1, 1]
    assert reports[1][1]["net_pnl_krw"] == pytest.approx(20)


def test_market_buy_respects_budget_at_worse_prices():
    r = Replay("C", {"initial_cash_krw": 1000, "notional_krw": 320, "fee_bps": 0})
    a = book(times=(0, 1), bid=99, ask=100)
    a["ask_price"][0] = [100, 110, 120]
    a["ask_qty"][0] = [1, 10, 10]
    r.day("20260318", {"A": prepared(a, [1, 0], limit_entry=False)})
    s = r.summary(["20260318"])
    assert r.rows[0]["entry_value_krw"] == 320
    assert r.rows[0]["executed_quantity"] == 3
    assert s["net_pnl_krw"] == -23
    assert r.account.reserved == 0


def test_signal_cancellation_keeps_partial_fills_and_returns_unused_cash():
    r = Replay("C", {"initial_cash_krw": 2000, "notional_krw": 1000, "fee_bps": 0})
    a = book(depth=10, sell=13)
    a["sell_volume"][2:] = 0
    r.day("20260318", {"A": prepared(a, [1, 0, 0, 0], cancel_when_entry_signal_false=True)})
    assert r.rows[0]["executed_quantity"] == r.rows[0]["sold_quantity"] == 3
    cancellation = next(e for e in r.orders if e["event"] == fill.SIGNAL_LOST)
    assert cancellation["reserved_krw"] == 0 and cancellation["available_krw"] == 1700
    assert r.summary(["20260318"])["state"] == "COMPLETE"


def test_trailing_limit_sell_partially_fills_before_timeout():
    r = Replay("C", {"initial_cash_krw": 10000, "notional_krw": 1000, "fee_bps": 0})
    a = book(times=(0, 1, 2, 3, 4, 5), depth=10, sell=20)
    a["ask_price"][1] = [110, 111, 112]
    a["ask_price"][2:] = [109, 110, 111]
    a["buy_max_price"][3] = 109
    a["buy_volume"][3] = 13
    r.day("20260318", {"A": prepared(a, [1, 0, 0, 0, 0, 0],
        trailing_drawdown_gross_bps=-30, exit_limit_rest_seconds=2)})
    sells = [e for e in r.orders if e["event"] == "SELL_FILL"]
    assert [(e["quantity"], e["price"]) for e in sells] == [(3, 109), (7, 100)]
    assert r.rows[0]["exit_reason"] == "exit_limit_timeout"
    assert r.summary(["20260318"])["net_pnl_krw"] == 27


def test_market_remainder_carries_and_is_sold_once_on_next_date():
    r = Replay("C", {"initial_cash_krw": 10000, "notional_krw": 1000, "fee_bps": 0})
    a = book(times=(0, 1, 2), depth=10, sell=30)
    a["bid_qty"][2] = [2, 0, 0]
    r.day("20260318", {"A": prepared(a, [1, 0, 0])})
    assert r.open_qty(r.positions["A"]) == 8
    r.day("20260319", {"A": prepared(book(times=(0, 1), bid=110, ask=111), [0, 0])})
    s = r.summary(["20260318", "20260319"])
    assert s["state"] == "COMPLETE" and s["net_pnl_krw"] == 80
    assert r.rows[0]["sold_quantity"] == 10
    assert r.rows[0]["exit_date"] == "20260319"
    assert np.diff([p["time"] for p in r.curve]).min() >= 0


def test_intraday_drawdown_includes_idle_day_and_short_window_hides_sharpe():
    """쉬는 날도 일별 수익과 장중 낙폭에 들어간다. 다만 이틀로는 Sharpe 를 내지 않는다.

    전에는 일별 수익 2개로 표준편차를 내고 sqrt(252) 를 곱해 sqrt(126) 을 냈다. 자유도 1 이라
    "이틀 다 비슷하게 벌었다"가 큰 Sharpe 로 찍힌다. 짧은 구간에서는 값을 감춘다.
    """
    r = Replay("C", {"initial_cash_krw": 1000, "notional_krw": 100, "fee_bps": 0})
    a = book(times=(0, 1, 2, 3), depth=10, sell=20)
    a["bid_price"][2] = [80, 79, 78]
    a["bid_price"][3] = [110, 109, 108]
    r.day("20260318", {"A": prepared(a, [1, 0, 0, 0])})
    r.day("20260319", {})
    s = r.summary(["20260318", "20260319"])
    assert s["max_drawdown"] == pytest.approx(0.02)
    assert [d["return"] for d in s["daily_returns"]] == pytest.approx([0.01, 0])
    assert s["sharpe"] is None
    assert s["sharpe_observations"] == 2
    assert s["sharpe_unavailable_reason"] == "fewer_than_20_days"


def test_sharpe_appears_once_the_window_is_long_enough():
    from framework.portfolio import SHARPE_MIN_OBSERVATIONS, _sharpe

    short = _sharpe(np.full(SHARPE_MIN_OBSERVATIONS - 1, 0.01) + np.arange(SHARPE_MIN_OBSERVATIONS - 1) * 1e-4)
    assert short["sharpe"] is None
    long = _sharpe(np.full(SHARPE_MIN_OBSERVATIONS, 0.01) + np.arange(SHARPE_MIN_OBSERVATIONS) * 1e-4)
    assert long["sharpe"] is not None and long["sharpe_unavailable_reason"] is None


def test_canonical_portfolio_pipeline_separates_contracts_and_records_actual_metrics(monkeypatch, tmp_path):
    from framework import contract
    from framework.modules.backtest import _contract_manifest
    from framework.tests.test_canonical import book as full_book
    a = full_book(5, bid_qty=10, sell_volume=13)
    a["sell_volume"][2:] = 0
    monkeypatch.setattr(ledger.tickdata, "load", lambda *_a, **_kw: (a, "fixture"))
    monkeypatch.setattr(contract, "entry_signal", lambda *_a, **_kw: np.array([1, 0, 0, 0, 0], bool))
    template = {"entry_program": {"signal": {"op": "compare", "input": {
        "op": "primitive", "primitive_id": "book_imbalance"}, "comparator": ">", "value": 0}, "warmup_ticks": 0}}
    path = tmp_path / "ledger.parquet"
    profile = K.portfolio_profile(initial_cash_krw=1500, notional_krw=1000, order_latency_ms=0)
    manifest = K.run_backtest({"C": template, "D": template}, {"C": ["A", "B"], "D": ["A"]},
        ["20260318"], path, canonical=profile, workers=1, root=tmp_path)
    assert not manifest["errors"] and not manifest["missing"]
    frame = pd.read_parquet(path)
    ledger.verify_invariants(frame, manifest)
    assert manifest["portfolio"]["C"]["skipped_insufficient_cash"] == 1
    assert manifest["portfolio"]["D"]["skipped_insufficient_cash"] == 0
    for name in ("C", "D"):
        unit = frame.loc[frame["contract_id"].eq(name)]
        report = K.metric_report(unit, _contract_manifest(manifest, unit, name))
        assert report["portfolio"]["net_pnl_krw"] == pytest.approx(-0.69)
        assert K.objective_value(report) == pytest.approx(-0.69)
        assert Path(report["portfolio"]["artifacts"]["orders"]).is_file()
        assert "account" not in report and "compound" not in report
        assert K.spread_accounting_audit(unit, manifest, profile)["ok"]


def test_missing_data_never_becomes_zero_profit_candidate(monkeypatch, tmp_path):
    def missing(*_a, **_kw):
        raise FileNotFoundError("missing fixture")
    monkeypatch.setattr(ledger.tickdata, "load", missing)
    path = tmp_path / "ledger.parquet"
    manifest = K.run_backtest({"C": {}}, {"C": ["A"]}, ["20260318"], path,
        canonical=K.portfolio_profile(), root=tmp_path, workers=1)
    report = K.metric_report(pd.read_parquet(path), manifest)
    assert report["portfolio"]["state"] == "INCOMPLETE"
    assert report["portfolio"]["incomplete_reasons"] == ["종목·날짜 입력 누락 1/1"]
    assert K.objective_value(report) is None


def test_promoted_default_writes_portfolio_manifest(tmp_path):
    output = tmp_path / "ledger.parquet"
    manifest = K.run_backtest({}, {}, [], output, workers=1)
    assert output.is_file()
    assert manifest["portfolio_settings"]["fractional_shares"] is False
    assert manifest["canonical_backtest_profile_id"] == K.PROFILE_ID


def test_selection_prefers_actual_money_and_excludes_incomplete_portfolio():
    from framework import profit_target
    from framework.workflows.free_research import _objective
    scored = []
    for bps, pnl, complete in [(1000, 10, True), (-10, 100, True), (10000, 9999, False)]:
        metrics = {"fills": 2, "mean_gross_bps_per_fill": bps / 2 + 23, "total_net_bps": bps,
            "portfolio": {"state": "COMPLETE" if complete else "INCOMPLETE",
                          "accounting_identity_ok": complete, "net_pnl_krw": pnl, "fills": 2}}
        assert _objective({"state": "BACKTEST_COMPLETE", "metrics": metrics}) == (pnl if complete else None)
        scored.append(metrics)
    # bps 가 가장 낮은 후보가 원화로는 가장 높다. 점수는 원화를 따른다.
    assert max(scored[:2], key=lambda m: _objective(
        {"state": "BACKTEST_COMPLETE", "metrics": m})) is scored[1]
    assert profit_target.evaluate(scored[1])["success"]
    # 계좌 지표가 없는 결과는 bps 로 대체하지 않고 선택에서 뺀다.
    assert _objective({"state": "BACKTEST_COMPLETE",
                       "metrics": {"fills": 2, "total_net_bps": 99999,
                                   "gross_bps_total": 100045,
                                   "mean_gross_bps_per_fill": 50022.5}}) is None


@pytest.mark.parametrize("mode", [None, "fixed", "compound"])
def test_research_optimizes_money_and_freezes_same_profile_for_later_stages(tmp_path, mode):
    import dataclasses
    import json
    from framework.config import read_json
    from framework.tests.test_free_research import hypothesis, request
    from framework.workflows import free_research as F
    source = tmp_path / "strategies.json"
    source.write_text(json.dumps({"strategies": [hypothesis()]}))
    calls = []
    def replay(frozen, symbols, dates, output, workers, root):
        calls.append((tuple(dates), frozen))
        q = frozen["parameters"]["imbalance_q"]
        return {"state": "BACKTEST_COMPLETE", "metrics": {"net_bps_total": q * 100,
            "portfolio": {"state": "COMPLETE", "accounting_identity_ok": True,
                          "net_pnl_krw": (1 - q) * 100, "fills": 1}}}
    result = F.run(dataclasses.replace(request(source), portfolio_mode=mode), tmp_path / "run",
                   replay=replay, root=tmp_path)
    assert result["state"] == "FINAL_COMPLETE"
    assert calls[-1][1]["parameters"]["imbalance_q"] == 0.3
    assert calls[-4][1] == calls[-2][1]
    for dates, frozen in calls:
        p = frozen["execution_profile"]
        assert p["portfolio"]["initial_cash_krw"] == 10_000_000
        assert p["portfolio"]["equity_fraction"] == (0.1 if mode == "compound" else None)
        assert p["objective"]["metric"] == "net_pnl_krw"
    context = read_json(tmp_path / "run" / "00_research_context.json")
    assert context["payload"]["optimizer"]["objective"] == "DISCOVERY_NET_PNL_KRW"


@pytest.mark.parametrize("batch, save_equity, combined", [
    (True, True, True), (True, False, True), (False, False, True), (True, False, False)])
def test_variant_replay_keeps_portfolio_and_refinement_columns(monkeypatch, tmp_path, batch, save_equity, combined):
    from framework import contract
    from framework import diagnose
    from framework.tests.test_canonical import book as full_book
    from framework.tests.test_free_research import strategy
    from framework.workflows import free_research as F
    a = full_book(150, bid_qty=10, sell_volume=13)
    signal = np.zeros(150, bool)
    signal[100] = True
    monkeypatch.setattr(ledger.tickdata, "load", lambda *_a, **_kw: (a, "fixture"))
    monkeypatch.setattr(contract, "entry_signal", lambda *_a, **_kw: signal.copy())
    def unused_exit_ticks(*args, **kwargs):
        raise AssertionError('계좌 준비 단계에서 쓰지 않는 청산 위치를 계산했다')
    monkeypatch.setattr(ledger, 'horizon_exit_ticks', unused_exit_ticks)
    profile = K.portfolio_profile(initial_cash_krw=1500, notional_krw=1000, order_latency_ms=0)
    frozen = {str(q): F._frozen_strategy(strategy(), {"imbalance_q": q}, profile) for q in (0.3, 0.8)}
    reads = []
    original_read = pd.read_parquet
    def read(path, *args, **kwargs):
        reads.append(Path(path))
        return original_read(path, *args, **kwargs)
    monkeypatch.setattr(pd, 'read_parquet', read)
    if batch:
        summaries = F.replay_variant_batch(frozen, ["A"], ["20260318"], tmp_path, 1, tmp_path,
                                           save_equity=save_equity, save_combined_ledger=combined)
        assert (tmp_path / "ledger.parquet").exists() == combined
    else:
        summaries = {key: F.replay_variant(value, ["A"], ["20260318"], tmp_path / key, 1, tmp_path,
                                           save_equity=save_equity) for key, value in frozen.items()}
    assert not [path for path in reads if path.name == 'ledger.parquet']
    for summary in summaries.values():
        assert summary["state"] == "BACKTEST_COMPLETE"
        assert summary["execution_profile_id"] == profile["profile_id"]
        assert summary["metrics"]["portfolio"]["initial_cash_krw"] == 1500
        assert summary["metrics"]["portfolio"]["fills"] == 1
        artifacts = summary["metrics"]["portfolio"]["artifacts"]
        assert ("equity" in artifacts) == save_equity
        assert Path(artifacts["orders"]).with_name("equity.parquet").is_file() == save_equity
        assert Path(artifacts["orders"]).is_file() and Path(artifacts["ledger"]).is_file()
        assert F._objective(summary) == pytest.approx(-2.3)
        frame = pd.read_parquet(summary["ledger"])
        assert "book_imbalance" in diagnose._loss_ledger_frame(frame)
    if not combined:
        first, second = summaries.values()
        first["metrics"]["portfolio"]["net_pnl_krw_without_top3"] = 20.
        second["metrics"]["portfolio"]["net_pnl_krw_without_top3"] = 10.
        F._prune_batch_ledgers([first, second])
        assert Path(first["ledger"]).is_file()
        assert not Path(second["ledger"]).exists()


@pytest.mark.parametrize("workers", [1, 2])
def test_shared_parallel_inputs_preserve_sequential_orders_and_equity(monkeypatch, tmp_path, workers):
    from framework import portfolio
    from framework.tests.test_canonical import book as full_book
    from framework.tests.test_free_research import strategy
    from framework.workflows import free_research as F
    portfolio._INPUT_CACHE.clear()
    calls = []
    def load(symbol, date, *_a, **_kw):
        calls.append((symbol, date))
        a = full_book(150, bid_qty=10, sell_volume=30)
        a["time_s"] *= 10
        a["bid_qty"][:] = (10 + np.arange(150) % 11)[:, None]
        return a, tmp_path / date / f"{symbol}_fixture.parquet"
    monkeypatch.setattr(ledger.tickdata, "load", load)
    profile = K.portfolio_profile(initial_cash_krw=1500, notional_krw=1000)
    contracts = {str(q): F._frozen_strategy(strategy(), {"imbalance_q": q}, profile)["contract"] for q in (0.3, 0.8)}
    dates, symbols = ["20260318", "20260319"], ["A", "B"]
    for date in dates:
        (tmp_path / date).mkdir()
        for symbol in symbols:
            (tmp_path / date / f"{symbol}_fixture.parquet").touch()
    params = {f"{q}:{symbol}:{date}": {"imbalance_q": float(q)}
              for q in contracts for symbol in symbols for date in dates}
    jobs = []
    real_build = portfolio.build
    def capture(items, *_a, **_kw):
        jobs.extend(items)
        return {}
    monkeypatch.setattr(portfolio, "build", capture)
    K.run_backtest(contracts, {q: symbols for q in contracts}, dates, tmp_path / "capture.parquet",
                   canonical=profile, parameter_table=params, workers=1, root=tmp_path)
    monkeypatch.setattr(portfolio, "build", real_build)
    expected = {}
    for q in contracts:
        replay = Replay(q, profile["portfolio"])
        for date in dates:
            prepared = {}
            for job in jobs:
                if job["contract_id"] == q and job["date"] == date:
                    result = ledger._one_partition({**job, "_prepare_only": True})
                    assert not result.get("error")
                    prepared[job["symbol"]] = {**result, "job": job, "blocked": 0}
            replay.day(date, prepared)
        expected[q] = (replay.summary(dates), pd.DataFrame(replay.rows),
                       pd.DataFrame(replay.orders), pd.DataFrame(replay.curve))
    calls.clear()
    manifest = K.run_backtest(contracts, {q: symbols for q in contracts}, dates, tmp_path / "actual.parquet",
        canonical=profile, parameter_table=params, workers=workers, root=tmp_path)
    assert not manifest["errors"] and not manifest["missing"]
    assert manifest["runtime"]["symbol_day_groups"] == 4
    assert manifest["runtime"]["raw_loads_avoided"] == 4
    if workers == 1:
        assert len(calls) == 4  # Two contracts share each symbol/date load.
    actual = pd.read_parquet(tmp_path / "actual.parquet")
    ledger.verify_invariants(actual, manifest)
    for q, (summary, rows, orders, equity) in expected.items():
        measured = dict(manifest["portfolio"][q])
        artifacts = measured.pop("artifacts")
        assert measured == summary
        for reference, name in [(rows, "ledger"), (orders, "orders"), (equity, "equity")]:
            pd.testing.assert_frame_equal(pd.read_parquet(artifacts[name]), reference,
                                          check_dtype=False, check_exact=True)
    from framework import contract
    def must_reuse(*args, **kwargs):
        raise AssertionError('동일한 q의 직전 tick 기준을 다시 계산했다')
    monkeypatch.setattr(contract, 'prior_tick_quantile_grid', must_reuse)
    frames = []
    warm = K.run_backtest(contracts, {q: symbols for q in contracts}, dates, tmp_path / "warm" / "ledger.parquet",
        canonical=profile, parameter_table=params, workers=workers, root=tmp_path, frame_sink=frames.append)
    assert warm["runtime"]["input_cache_hits"] == 4
    assert not warm['errors'] and len(frames) == 1
    import pyarrow as pa
    # Parquet encodes both None and NaN as null; compare using that same encoding.
    stored = pa.Table.from_pandas(frames[0], preserve_index=False).to_pandas()
    pd.testing.assert_frame_equal(stored, pd.read_parquet(tmp_path / 'warm' / 'ledger.parquet'))
    for q in contracts:
        for name in ("ledger", "orders", "equity"):
            pd.testing.assert_frame_equal(
                pd.read_parquet(warm["portfolio"][q]["artifacts"][name]),
                pd.read_parquet(manifest["portfolio"][q]["artifacts"][name]), check_exact=True)
    portfolio._INPUT_CACHE.clear()


def test_compiled_idle_quotes_keep_duplicate_times_and_full_equity_curve():
    r = Replay("C", {"initial_cash_krw": 1000, "notional_krw": 100, "fee_bps": 0})
    a = prepared(book(times=(0, 0, 2)), [0, 0, 0])
    b = prepared(book(times=(0, 1, 2)), [0, 0, 0])
    r.day("20260318", {"B": b, "A": a})
    curve = pd.DataFrame(r.curve)
    assert (curve['time'] % 86400).tolist() == [0, 0, 0, 1, 2, 2]
    assert curve['equity_krw'].tolist() == [1000] * 6
    pd.testing.assert_frame_equal(curve, r.curve.frame())
    assert r.summary(['20260318'])['max_drawdown'] == 0


def test_compiled_idle_quotes_mark_held_position_between_its_quotes():
    r = Replay("C", {"initial_cash_krw": 1000, "notional_krw": 150, "fee_bps": 0})
    a = book(times=(0, 2, 4), bid=100, ask=101)
    a['bid_price'][2] = [110, 109, 108]
    r.day('20260318', {'A': prepared(a, [1, 0, 0], limit_entry=False),
                       'B': prepared(book(times=(1, 3)), [0, 0])})
    curve = pd.DataFrame(r.curve)
    for t in [1, 3]:
        assert curve.loc[curve['time'] % 86400 == t, 'equity_krw'].iloc[0] == 999
    assert r.rows[0]['exit_tick'] == 2


def test_portfolio_input_cache_reuses_features_but_invalidates_changed_source(monkeypatch, tmp_path):
    from framework import portfolio, contract
    from framework.tests.test_canonical import book as full_book
    portfolio._INPUT_CACHE.clear()
    source = tmp_path / 'source.parquet'
    source.write_bytes(b'first')
    calls = []
    def load(symbol, date, *_args):
        calls.append(symbol)
        return full_book(5, bid_qty=10, sell_volume=30), source
    monkeypatch.setattr(ledger.tickdata, 'find_parquet', lambda *_a: source)
    monkeypatch.setattr(ledger.tickdata, 'load', load)
    monkeypatch.setattr(contract, 'entry_signal', lambda *_a, **_kw: np.array([1, 0, 0, 0, 0], bool))
    template = {'entry_program': {'signal': {'op': 'compare', 'input': {
        'op': 'primitive', 'primitive_id': 'book_imbalance'}, 'comparator': '>', 'value': 0}, 'warmup_ticks': 0}}
    def run(name):
        return K.run_backtest({'C': template}, {'C': ['A']}, ['20260318'], tmp_path / name / 'ledger.parquet',
                              canonical=K.portfolio_profile(), workers=1, root=tmp_path)
    first = run('first')
    second = run('second')
    assert first['runtime']['input_cache_hits'] == 0
    assert second['runtime']['input_cache_hits'] == 1
    assert calls == ['A']
    assert first['portfolio']['C']['net_pnl_krw'] == second['portfolio']['C']['net_pnl_krw']
    source.write_bytes(b'changed source')
    assert run('changed')['runtime']['input_cache_hits'] == 0
    assert calls == ['A', 'A']
    monkeypatch.setattr(portfolio, '_INPUT_CACHE_MAX_BYTES', 0)
    uncached = run('disabled')
    assert uncached['runtime']['input_cache_hits'] == 0
    assert uncached['runtime']['input_cache_entries'] == 0
    assert uncached['portfolio']['C']['net_pnl_krw'] == first['portfolio']['C']['net_pnl_krw']
    portfolio._INPUT_CACHE.clear()


def test_partition_counts_match_full_ledger_filter():
    from collections import Counter
    from framework.portfolio import _partition_status_counts
    rows = [(symbol, date, status) for symbol in ('A', 'B') for date in ('20260318', '20260319')
            for status in ('FILLED', 'FILLED', 'UNFILLED', 'CENSORED', 'OTHER')]
    frame = pd.DataFrame(rows, columns=['symbol', 'date', 'status'])
    counts = _partition_status_counts(frame)
    for (symbol, date), actual in counts.items():
        assert actual == Counter(frame.loc[frame.symbol.eq(symbol) & frame.date.eq(date), 'status'])
    assert _partition_status_counts(frame.iloc[:0]) == {}


def test_input_cache_counts_retained_buffers_once():
    from framework.portfolio import _input_nbytes
    base = np.empty(1000)
    assert _input_nbytes({'arrays': {'a': base[:10], 'b': base[20:30]},
                          'features': {'alias': base[:10]}}) == base.nbytes


def test_input_cache_retains_more_than_256_symbol_days(monkeypatch, tmp_path):
    from framework import portfolio, contract
    from framework.tests.test_canonical import book as full_book
    portfolio._INPUT_CACHE.clear()
    date = '20260318'
    folder = tmp_path / date
    folder.mkdir()
    symbols = [f'{i:06}' for i in range(257)]
    for symbol in symbols:
        (folder / f'{symbol}_fixture.parquet').touch()
    monkeypatch.setattr(ledger.tickdata, 'load', lambda symbol, *_a: (
        full_book(5, bid_qty=10, sell_volume=30), folder / f'{symbol}_fixture.parquet'))
    monkeypatch.setattr(contract, 'entry_signal', lambda *_a, **_kw: np.zeros(5, bool))
    monkeypatch.setattr(portfolio, '_INPUT_CACHE_MAX_BYTES', 64 * 1024**2)
    def run(name):
        return K.run_backtest({'C': {}}, {'C': symbols}, [date], tmp_path / name / 'ledger.parquet',
                              canonical=K.portfolio_profile(), workers=1, root=tmp_path)
    cold, warm = run('cold'), run('warm')
    assert not cold['errors'] and not warm['errors']
    assert cold['runtime']['input_cache_hits'] == 0
    assert warm['runtime']['input_cache_hits'] == 257
    assert warm['runtime']['input_cache_bytes'] <= warm['runtime']['input_cache_limit_bytes']
    assert cold['by_partition'] == warm['by_partition']
    # A smaller byte budget evicts inputs without changing the resulting ledger.
    monkeypatch.setattr(portfolio, '_INPUT_CACHE_MAX_BYTES', warm['runtime']['input_cache_bytes'] // 2)
    bounded = run('bounded')
    assert 0 < bounded['runtime']['input_cache_entries'] < 257
    assert bounded['runtime']['input_cache_bytes'] <= bounded['runtime']['input_cache_limit_bytes']
    assert bounded['by_partition'] == cold['by_partition']
    portfolio._INPUT_CACHE.clear()


def test_ask1_exit_posts_at_buy_end_and_holds_its_price():
    r = Replay("C", {"initial_cash_krw": 10000, "notional_krw": 1000, "fee_bps": 0})
    a = book(times=(0, 1, 2, 3, 4, 5), depth=10, sell=20)
    a["ask_price"][2:] = [103, 104, 105]          # ASK1 이 올라가도 게시가는 101 그대로
    a["buy_max_price"][3] = 101
    a["buy_volume"][3] = 23                        # 앞 잔량 10 + 내 10주
    r.day("20260318", {"A": prepared(a, [1, 0, 0, 0, 0, 0],
        exit_posted_at_entry=True, exit_reprice_on_best_ask_change=False)})
    t0 = r.orders[0]["time"]
    posts = [e for e in r.orders if e["event"] == "POST_EXIT"]
    assert [(e["time"] - t0, e["price"], e["quantity"]) for e in posts] == [(1.0, 101.0, 10)]
    assert not [e for e in r.orders if e["event"] == "REPRICE_CANCEL"]
    sells = [e for e in r.orders if e["event"] == "SELL_FILL"]
    assert [(e["time"] - t0, e["quantity"], e["price"]) for e in sells] == [(3.0, 10, 101.0)]
    assert r.rows[0]["exit_reason"] == "ask1_at_fill_queue"
    assert r.summary(["20260318"])["net_pnl_krw"] == 10


def test_without_the_flag_no_exit_is_posted_at_buy_end():
    r = Replay("C", {"initial_cash_krw": 10000, "notional_krw": 1000, "fee_bps": 0})
    a = book(times=(0, 1, 2, 3, 4, 5), depth=10, sell=20)
    r.day("20260318", {"A": prepared(a, [1, 0, 0, 0, 0, 0])})
    assert not [e for e in r.orders if e["event"] == "POST_EXIT"]


@pytest.mark.parametrize("side", [fill.BUY, fill.SELL])
def test_price_specific_volume_preserves_queue_and_partial_fills(side):
    a = book(times=(0, 1, 2, 3), depth=100, sell=101, buy=101)
    price = 100 if side == fill.BUY else 101
    wrong_price = price - side * 10
    a.update(trade_offsets=np.array([0, 0, 2, 3, 4]),
             trade_prices=np.array([wrong_price, price, price, price], float),
             trade_volumes=np.array([100, 1, 104, 5], float),
             trade_sides=np.full(4, 1 if side == fill.BUY else 2))
    order = fill.LimitOrder.post(a, 0, side, 10, unexplained=0, max_seconds=10)
    assert order.advance(a, 1) == 0
    assert order.ahead == 99 and order.remaining == 10
    assert order.advance(a, 2) == 5
    assert order.ahead == 0 and order.remaining == 5
    assert order.advance(a, 3) == 5
    assert order.status == fill.FILLED
    replay = fill.entry_fills if side == fill.BUY else fill.exit_fills
    statuses, _, ticks = replay(a, np.array([0]), order_qty=10,
                                unexplained_fill_fraction=0, max_seconds=10)
    assert statuses.tolist() == [fill.FILLED]
    assert ticks.tolist() == [3]
    if side == fill.SELL:
        result = fill.repriced_trailing_exit(a, 0, hard_stop_price=90,
            order_qty=10, unexplained_fill_fraction=0, max_seconds=10)
        assert result[:3] == (fill.FILLED, 3, 3)


def test_target_exit_posts_above_ask1_on_the_price_grid_and_fills_on_buys_through():
    r = Replay("C", {"initial_cash_krw": 10000, "notional_krw": 1000, "fee_bps": 0})
    a = book(times=(0, 1, 2, 3, 4, 5), depth=10, sell=20)     # 눈금 1원, 진입 100
    a["buy_max_price"][3] = 102
    a["buy_volume"][3] = 10
    r.day("20260318", {"A": prepared(a, [1, 0, 0, 0, 0, 0],
        exit_posted_at_entry=True, exit_reprice_on_best_ask_change=False, exit_target_gross_bps=150)})
    posts = [e for e in r.orders if e["event"] == "POST_EXIT"]
    assert [(e["price"], e["quantity"]) for e in posts] == [(102.0, 10)]   # 100 × 1.015 = 101.5 → 눈금 올림 102
    sells = [e for e in r.orders if e["event"] == "SELL_FILL"]
    assert [(e["quantity"], e["price"]) for e in sells] == [(10, 102.0)]
    assert r.rows[0]["exit_reason"] == "target_limit_queue"
    assert r.summary(["20260318"])["net_pnl_krw"] == 20


def test_target_exit_is_not_filled_by_buys_below_the_target():
    r = Replay("C", {"initial_cash_krw": 10000, "notional_krw": 1000, "fee_bps": 0})
    a = book(times=(0, 1, 2, 3, 4, 5), depth=10, sell=20)
    a["buy_max_price"][3] = 101
    a["buy_volume"][3] = 50
    r.day("20260318", {"A": prepared(a, [1, 0, 0, 0, 0, 0],
        exit_posted_at_entry=True, exit_reprice_on_best_ask_change=False, exit_target_gross_bps=150)})
    assert not [e for e in r.orders if e["event"] == "SELL_FILL" and e["price"] == 102.0]


def test_batch_replay_accepts_candidates_that_differ_only_in_exit(monkeypatch, tmp_path):
    from framework import contract, exits
    # 칸 축·ASK1_FIXED 의 동작을 본다. 한국 기본은 2026-10-27 부터 % 축(0.5% 이상)·TRAILING·TARGET 이다
    monkeypatch.setattr(exits, "trailing_axis", lambda: exits.TRAILING_AXIS_TICK)
    monkeypatch.setattr(exits, "upper_kinds", lambda: exits.UPPER_KINDS)
    from framework.tests.test_canonical import book as full_book
    from framework.tests.test_free_research import strategy
    from framework.workflows import free_research as F
    a = full_book(150, bid_qty=10, sell_volume=13)
    signal = np.zeros(150, bool)
    signal[100] = True
    monkeypatch.setattr(ledger.tickdata, "load", lambda *_a, **_kw: (a, "fixture"))
    monkeypatch.setattr(contract, "entry_signal", lambda *_a, **_kw: signal.copy())
    base = K.portfolio_profile(initial_cash_krw=1500, notional_krw=1000)
    ask1 = exits.apply_exit_choice(base, exits.exit_choice("ASK1_FIXED", price_stop_spread=3, time_stop_seconds=900))
    frozen = {"trail": F._frozen_strategy(strategy(), {"imbalance_q": 0.3}, base),
              "ask1": F._frozen_strategy(strategy(), {"imbalance_q": 0.3}, ask1)}
    summaries = F.replay_variant_batch(frozen, ["A"], ["20260318"], tmp_path, 1, tmp_path)
    assert all(s["state"] == "BACKTEST_COMPLETE" for s in summaries.values())
    assert summaries["trail"]["execution_profile_id"] == base["profile_id"]
    assert summaries["ask1"]["execution_profile_id"] == ask1["profile_id"]
    frame = pd.read_parquet(summaries["ask1"]["ledger"])
    reasons = frame.groupby("contract_id")["exit_reason"].first().to_dict()
    # 고정 데이터엔 매수 체결이 없어 ask1 게시가 만료로 끝난다. 그래도 두 계약의 청산 경로는 갈린다.
    assert reasons[summaries["ask1"]["ledger_contract_id"]] in {"ask1_at_fill_queue", "exit_limit_timeout"}
    assert reasons[summaries["trail"]["ledger_contract_id"]] not in {"ask1_at_fill_queue", "exit_limit_timeout"}


def _two_signals(rate_a, rate_b, signal_a, signal_b, n=6):
    a, b = book(times=tuple(range(n)), depth=10, sell=0), book(times=tuple(range(n)), depth=10, sell=0)
    pa, pb = prepared(a, signal_a), prepared(b, signal_b)
    pa["features"] = {"trade_rate_session": np.full(n, rate_a)}
    pb["features"] = {"trade_rate_session": np.full(n, rate_b)}
    for p in (pa, pb):   # 강도 feature 를 계약에 적는다. 기본값이 바뀌어도 규칙만 본다
        p["job"]["contract"] = {"entry_program": {"priority_features": ["trade_rate_session"]}}
    return {"A": pa, "B": pb}


def test_signal_that_cannot_buy_one_share_does_not_replace_a_resting_order():
    r = Replay("C", {"initial_cash_krw": 10000, "notional_krw": 1000, "fee_bps": 0, "max_open_orders": 1})
    p = _two_signals(10.0, 300.0, [1, 0, 0, 0, 0, 0], [0, 1, 0, 0, 0, 0])
    for key in ("bid_price", "ask_price", "sell_min_price", "buy_max_price"):
        p["B"]["arrays"][key] = p["B"]["arrays"][key] * 20   # B 는 2,000원이라 1,000원으로 한 주도 못 산다
    r.day("20260318", p)
    events = [(e["symbol"], e["event"]) for e in r.orders if e["event"] in ("POST_ENTRY", "REPLACED_BY_STRONGER")]
    assert events == [("A", "POST_ENTRY")]
    rows = {row["symbol"]: row for row in r.rows}
    assert rows["B"]["entry_order_terminal_status"] == "REJECTED_BELOW_ONE_SHARE"
    assert rows["A"]["entry_order_terminal_status"] != "REPLACED_BY_STRONGER"


def test_slot_cap_posts_the_stronger_same_tick_signal_first_and_rejects_the_rest():
    r = Replay("C", {"initial_cash_krw": 10000, "notional_krw": 1000, "fee_bps": 0, "max_open_orders": 1})
    r.day("20260318", _two_signals(10.0, 300.0, [1, 0, 0, 0, 0, 0], [1, 0, 0, 0, 0, 0]))
    posted = [e["symbol"] for e in r.orders if e["event"] == "POST_ENTRY"]
    assert posted == ["B"]                                    # 활동량 300 > 10
    # 자리가 없어 아무 일도 못 한 시도는 행을 만들지 않는다. 숫자로만 센다
    assert "A" not in {row["symbol"] for row in r.rows}
    assert r.skipped_slots_full == {("A", "20260318"): 1}
    assert r.summary(["20260318"])["skipped_slots_full"] == 1


def test_stronger_later_signal_replaces_the_weaker_resting_order():
    r = Replay("C", {"initial_cash_krw": 10000, "notional_krw": 1000, "fee_bps": 0, "max_open_orders": 1})
    r.day("20260318", _two_signals(10.0, 300.0, [1, 0, 0, 0, 0, 0], [0, 1, 0, 0, 0, 0]))
    events = [(e["symbol"], e["event"]) for e in r.orders if e["event"] in ("POST_ENTRY", "REPLACED_BY_STRONGER")]
    assert events == [("A", "POST_ENTRY"), ("A", "REPLACED_BY_STRONGER"), ("B", "POST_ENTRY")]
    rows = {row["symbol"]: row for row in r.rows}
    assert rows["A"]["entry_order_terminal_status"] == "REPLACED_BY_STRONGER"
    assert rows["B"]["entry_order_terminal_status"] != "REJECTED_SLOTS_FULL"   # 자리를 넘겨받아 게시됐다
    assert r.skipped_slots_full == {}                         # 교체됐으므로 놓친 신호가 아니다


def test_weaker_later_signal_is_rejected_and_filled_positions_are_never_replaced():
    r = Replay("C", {"initial_cash_krw": 10000, "notional_krw": 1000, "fee_bps": 0, "max_open_orders": 1})
    r.day("20260318", _two_signals(300.0, 10.0, [1, 0, 0, 0, 0, 0], [0, 1, 0, 0, 0, 0]))
    assert "B" not in {row["symbol"] for row in r.rows}
    assert r.skipped_slots_full == {("B", "20260318"): 1}
    # 체결된 포지션은 더 강한 신호가 와도 안 빠진다
    r2 = Replay("C", {"initial_cash_krw": 10000, "notional_krw": 1000, "fee_bps": 0, "max_open_orders": 1})
    p = _two_signals(10.0, 300.0, [1, 0, 0, 0, 0, 0], [0, 0, 1, 0, 0, 0])
    p["A"]["arrays"]["sell_volume"][:] = 20                   # A 는 바로 체결된다
    r2.day("20260318", p)
    rows2 = {row["symbol"]: row for row in r2.rows}
    assert rows2["A"]["executed_quantity"] == 10
    assert "B" not in rows2 and r2.skipped_slots_full == {("B", "20260318"): 1}


def test_without_slot_cap_every_signal_is_posted_first_come():
    r = Replay("C", {"initial_cash_krw": 10000, "notional_krw": 1000, "fee_bps": 0})
    r.day("20260318", _two_signals(10.0, 300.0, [1, 0, 0, 0, 0, 0], [1, 0, 0, 0, 0, 0]))
    assert sorted(e["symbol"] for e in r.orders if e["event"] == "POST_ENTRY") == ["A", "B"]
    assert all(row["priority_score"] is None for row in r.rows)


def _stop_then_falling_ask():
    a = book(times=tuple(range(8)), depth=10, sell=20)      # BID1 100 에 사서 1틱째 10주 체결
    a["bid_price"][2:] = [98, 97, 96]                         # 2틱째 −200bp → 손절선 −120 아래
    a["ask_price"][2:] = [99, 100, 101]
    a["ask_price"][3:] = [98.5, 99.5, 100.5]                  # 3틱째 ASK1 이 내려간다
    return a


def test_ask1_follow_lower_exit_reposts_to_the_falling_ask1_and_sells_there():
    r = Replay("C", {"initial_cash_krw": 10000, "notional_krw": 1000, "fee_bps": 0})
    a = _stop_then_falling_ask()
    a["buy_max_price"][5] = 98.5
    a["buy_volume"][5] = 30                                   # 앞 잔량 10 + 내 10주
    r.day("20260318", {"A": prepared(a, [1, 0, 0, 0, 0, 0, 0, 0],
        stop_gross_bps=-120, exit_lower_follow_seconds=300)})
    t0 = r.orders[0]["time"]
    assert [(e["time"] - t0, e["price"]) for e in r.orders if e["event"] == "POST_EXIT"] == [(2.0, 99.0), (3.0, 98.5)]
    assert [(e["time"] - t0, e["quantity"], e["price"]) for e in r.orders if e["event"] == "SELL_FILL"] == [(5.0, 10, 98.5)]
    assert r.rows[0]["exit_reason"] == "stop_ask1_follow"


def test_ask1_follow_lower_exit_falls_back_to_market_and_default_stays_market():
    r = Replay("C", {"initial_cash_krw": 10000, "notional_krw": 1000, "fee_bps": 0})
    r.day("20260318", {"A": prepared(_stop_then_falling_ask(), [1, 0, 0, 0, 0, 0, 0, 0],
        stop_gross_bps=-120, exit_lower_follow_seconds=2)})
    t0 = r.orders[0]["time"]
    assert [(e["time"] - t0, e["quantity"], e["price"]) for e in r.orders if e["event"] == "SELL_FILL"] == [(4.0, 10, 98.0)]
    assert r.rows[0]["exit_reason"] == "stop_follow_timeout_bid_depth"
    d = Replay("C", {"initial_cash_krw": 10000, "notional_krw": 1000, "fee_bps": 0})
    d.day("20260318", {"A": prepared(_stop_then_falling_ask(), [1, 0, 0, 0, 0, 0, 0, 0], stop_gross_bps=-120)})
    assert [(e["time"] - t0, e["quantity"], e["price"]) for e in d.orders if e["event"] == "SELL_FILL"] == [(2.0, 10, 98.0)]
    assert d.rows[0]["exit_reason"] == "stop_bid_depth"
    assert not [e for e in d.orders if e["event"] == "POST_EXIT"]


def test_tick_trailing_fires_after_n_ticks_below_the_peak_ask1():
    # 호가 한 칸 1원. BID1 100 에 사서 ASK1 이 104 까지 올랐다가 102 (최고점에서 2칸 아래) 로.
    for ticks, posted in ((2, True), (3, False)):
        r = Replay("C", {"initial_cash_krw": 10000, "notional_krw": 1000, "fee_bps": 0})
        a = book(times=tuple(range(6)), depth=10, sell=20)
        a["ask_price"][2] = [104, 105, 106]
        a["ask_price"][3:] = [102, 103, 104]
        r.day("20260318", {"A": prepared(a, [1, 0, 0, 0, 0, 0], exit_trailing_ticks=ticks, exit_limit_rest_seconds=60)})
        posts = [e["price"] for e in r.orders if e["event"] == "POST_EXIT"]
        assert (posts[:1] == [102.0]) is posted, (ticks, posts)


def test_spread_multiple_stop_uses_the_entry_spread_and_a_two_tick_floor():
    # 진입 순간 BID1 100 · ASK1 101 → 스프레드 100bp. 1배면 100bp 지만 최소 2틱(1원×2 = 200bp)이 이긴다.
    def run(bid):
        r = Replay("C", {"initial_cash_krw": 10000, "notional_krw": 1000, "fee_bps": 0})
        a = book(times=tuple(range(5)), depth=10, sell=20)
        a["bid_price"][2:] = [bid, bid - 1, bid - 2]
        r.day("20260318", {"A": prepared(a, [1, 0, 0, 0, 0],
            exit_stop_spread_multiple=1.0, exit_stop_min_ticks=2)})
        return r.rows[0]["exit_reason"]
    assert run(99.0) == "session_end_bid_depth"      # −100bp: 2틱 바닥 안
    assert run(97.9) == "stop_bid_depth"             # −210bp: 바닥 밖


def test_ask1_follow_has_an_emergency_stop_at_twice_the_stop_width():
    r = Replay("C", {"initial_cash_krw": 10000, "notional_krw": 1000, "fee_bps": 0})
    a = _stop_then_falling_ask()                      # 2틱째 BID1 98 (−200bp) → 손절, 따라가기 시작
    a["bid_price"][4:] = [97.5, 96.5, 95.5]            # 4틱째 −250bp → 비상선 −240 아래
    r.day("20260318", {"A": prepared(a, [1, 0, 0, 0, 0, 0, 0, 0],
        stop_gross_bps=-120, exit_lower_follow_seconds=300, exit_follow_emergency_multiple=2)})
    t0 = r.orders[0]["time"]
    assert [(e["time"] - t0, e["quantity"], e["price"]) for e in r.orders if e["event"] == "SELL_FILL"] == [(4.0, 10, 97.5)]
    assert r.rows[0]["exit_reason"] == "stop_follow_emergency_bid_depth"


def test_close_guard_blocks_new_entries_after_the_cutoff():
    guard = {"entry_cutoff_s": 3.0, "flatten_start_s": 6.0, "flatten_market_s": 7.0}
    settings = {"initial_cash_krw": 10000, "notional_krw": 1000, "fee_bps": 0, "close_guard": guard}
    late = Replay("C", settings)
    late.day("20260318", {"A": prepared(book(times=tuple(range(8))), [0, 0, 0, 0, 1, 0, 0, 0])})
    assert not [e for e in late.orders if e["event"] == "POST_ENTRY"]          # 진입 마감(3초) 뒤 신호
    early = Replay("C", settings)
    early.day("20260318", {"A": prepared(book(times=tuple(range(8))), [0, 1, 0, 0, 0, 0, 0, 0])})
    assert [e["event"] for e in early.orders if e["event"] == "POST_ENTRY"] == ["POST_ENTRY"]
    with pytest.raises(ValueError):
        Replay("C", {**settings, "close_guard": {"entry_cutoff_s": 5.0, "flatten_start_s": 4.0, "flatten_market_s": 7.0}})


def test_close_guard_flattens_held_positions_before_the_last_tick():
    guard = {"entry_cutoff_s": 3.0, "flatten_start_s": 5.0, "flatten_market_s": 7.0}
    r = Replay("C", {"initial_cash_krw": 10000, "notional_krw": 1000, "fee_bps": 0, "close_guard": guard})
    r.day("20260318", {"A": prepared(book(times=tuple(range(10)), depth=10, sell=20), [1] + [0] * 9, horizon_seconds=100)})
    row = r.rows[0]
    assert row["status"] == "FILLED" and row["exit_reason"] == "session_flatten_bid_depth"
    assert row["exit_time"] % 86400 == 5.0


def test_close_guard_caps_follow_at_the_market_flatten_time():
    guard = {"entry_cutoff_s": 3.0, "flatten_start_s": 5.0, "flatten_market_s": 8.0}
    r = Replay("C", {"initial_cash_krw": 10000, "notional_krw": 1000, "fee_bps": 0, "close_guard": guard})
    r.day("20260318", {"A": prepared(book(times=tuple(range(12)), depth=10, sell=20), [1] + [0] * 11,
                                     horizon_seconds=100, exit_lower_follow_seconds=300)})
    row = r.rows[0]
    assert row["status"] == "FILLED" and row["exit_reason"].startswith("session_flatten")
    assert row["exit_time"] % 86400 <= 8.0          # 300초 따라가기도 시장가 정리 시각(8초)을 넘기지 않는다


def composite(arrays, *members):
    """조합 전략 칸. `portfolio._put` 이 만드는 것과 같은 모양."""
    signal = np.zeros(len(arrays["time_s"]), bool)
    for m in members:
        signal = signal | m["signal"]
    return {"arrays": arrays, "signal": signal, "members": list(members), "blocked": 0}


@pytest.mark.parametrize('latency', [0, 100])
def test_composite_with_one_member_matches_plain_replay(latency):
    a = book(times=tuple(range(30)), sell=5000, buy=5000)
    sig = np.zeros(30, bool)
    sig[[0, 12]] = True
    settings = {'notional_krw': 1000, 'order_latency_ms': latency}
    plain, combo = Replay('C', settings), Replay('C', settings)
    plain.day('20260318', {'A': prepared(a, sig, cancel_when_entry_signal_false=True)})
    combo.day('20260318', {'A': composite(a, prepared(a, sig, member_id='X', cancel_when_entry_signal_false=True))})
    assert plain.rows and plain.rows[0]['status'] == 'FILLED'
    assert plain.summary(['20260318'])['net_pnl_krw'] == combo.summary(['20260318'])['net_pnl_krw']
    assert [{k: v for k, v in row.items() if k != 'member_id'} for row in combo.rows] == plain.rows
    assert {row['member_id'] for row in combo.rows} == {'X'}


def test_composite_position_follows_the_firing_member_exit():
    a = book(times=tuple(range(40)), sell=5000)
    x = prepared(a, np.r_[False, np.ones(39, bool)], member_id='X', horizon_seconds=5)
    y = prepared(a, np.r_[True, np.zeros(39, bool)], member_id='Y', horizon_seconds=20)
    r = Replay('C', {'notional_krw': 1000})
    r.day('20260318', {'A': composite(a, x, y)})
    first = r.rows[0]
    assert first['member_id'] == 'Y' and first['status'] == 'FILLED'
    assert first['exit_time'] - first['fill_time'] >= 20 - 1


def test_put_merges_members_inside_their_windows():
    from framework.portfolio import _put
    a = book(times=(0, 10, 20, 30))
    out = {}
    _put(out, {'symbol': 'A', 'member_id': 'X', 'entry_windows': [(0, 15)]}, {'arrays': a, 'signal': np.ones(4, bool)})
    _put(out, {'symbol': 'A', 'member_id': 'Y', 'entry_windows': [(25, 40)]}, {'arrays': a, 'signal': np.ones(4, bool)})
    assert out['A']['signal'].tolist() == [True, True, False, True]
    assert [m['signal'].tolist() for m in out['A']['members']] == [[True, True, False, False], [False, False, False, True]]


def test_composite_jobs_run_under_the_composite_name(monkeypatch, tmp_path):
    from framework import portfolio
    from framework.tests.test_free_research import strategy
    from framework.workflows import free_research as F
    captured = []
    monkeypatch.setattr(portfolio, "build", lambda jobs, *args, **kwargs: captured.extend(jobs) or {})
    contract = F._frozen_strategy(strategy(), {"imbalance_q": 0.3})["contract"]
    K.run_backtest({"X": contract, "Y": contract, "Z": contract}, {"X": ["A"], "Y": ["A"], "Z": ["A"]},
                   ["20260421"], tmp_path / "ledger.parquet",
                   exit_overrides={"Y": {"horizon_seconds": 20.0}},
                   composites={"S": {"X": {"windows": [(32400, 36000)]}, "Y": {}}})
    assert [(j["contract_id"], j["member_id"], j["entry_windows"], j["horizon_seconds"]) for j in captured] == [
        ("S", "X", [(32400.0, 36000.0)], 900.0), ("S", "Y", [], 20.0)]


def test_state_exit_sells_on_the_first_true_tick_after_the_fill_even_while_the_kernel_skips():
    # 1틱째 체결. 추적(3칸)이 있어 보유 중 호가는 커널이 건너뛴다 — 상태 청산식이 참인 틱은 넘겨야 한다
    def run(state_exit):
        r = Replay("C", {"initial_cash_krw": 10000, "notional_krw": 1000, "fee_bps": 0})
        p = prepared(book(times=tuple(range(8)), depth=10, sell=20), [1, 0, 0, 0, 0, 0, 0, 0],
                     exit_trailing_ticks=3, exit_limit_rest_seconds=60)
        if state_exit is not None:
            p["state_exit"] = np.asarray(state_exit, bool)
        r.day("20260318", {"A": p})
        sells = [e["time"] - r.orders[0]["time"] for e in r.orders if e["event"] == "SELL_FILL"]
        return r.rows[0]["exit_reason"], sells
    assert run([0, 0, 0, 0, 1, 1, 0, 0]) == ("state_exit_bid_depth", [4.0])
    assert run([0, 1, 0, 0, 0, 0, 0, 0])[0] == "session_end_bid_depth"   # 체결 틱에서는 안 본다
    assert run(None)[0] == "session_end_bid_depth"


def test_entry_price_catalog_posts_the_buy_limit_at_the_chosen_tick():
    # BID1 100 · ASK1 101 (한 칸 1원). 두 칸 스프레드는 ASK1 을 102 로 벌린다
    def posted(choice, ask=101):
        r = Replay("C", {"initial_cash_krw": 10000, "notional_krw": 1000, "fee_bps": 0})
        a = book(times=(0, 1, 2, 3), ask=ask)
        p = prepared(a, [1, 0, 0, 0])
        p["job"]["contract"] = {"entry_program": {"entry_price": choice}}
        r.day("20260318", {"A": p})
        return next(e["price"] for e in r.orders if e["event"] in ("POST_ENTRY", "RESERVE")), r
    assert posted(None)[0] == posted("BID1")[0] == 100.0
    assert posted("BID1-1")[0] == 99.0 and posted("BID1-2")[0] == 98.0
    assert posted("BID1+1")[0] == 100.0            # 스프레드가 한 칸이면 안쪽 자리가 없다
    assert posted("BID1+1", ask=102)[0] == 101.0
    price, r = posted("ASK1")
    assert price == 101.0
    assert [(e["quantity"], e["price"]) for e in r.orders if e["event"] == "BUY_FILL"][:1] == [(9, 101.0)]



def test_state_exit_position_terms_use_the_fill_price_and_the_time_since_the_fill():
    from framework import contract
    # 1틱째 BID1 100 에 체결. BID1 은 3틱째 101(+1%), ASK1 은 늘 BID1+1
    def run(program):
        r = Replay("C", {"initial_cash_krw": 10000, "notional_krw": 1000, "fee_bps": 0})
        a = book(times=tuple(range(8)), depth=10, sell=20)
        a["bid_price"][3:] = [101, 100, 99]
        a["ask_price"][3:] = [102, 103, 104]
        p = prepared(a, [1, 0, 0, 0, 0, 0, 0, 0], exit_trailing_ticks=5, exit_limit_rest_seconds=60)
        p["state_exit_program"] = program
        p["state_exit"] = contract.state_exit_upper(program, 8)
        r.day("20260318", {"A": p})
        sells = [e["time"] - r.orders[0]["time"] for e in r.orders if e["event"] == "SELL_FILL"]
        return r.rows[0]["exit_reason"], sells
    flow = {"market": np.array([0, 0, 1, 1, 1, 1, 1, 1], bool)}
    gain = {"position": "return_pct", "comparator": ">=", "value": 1.0}
    assert run({"op": "all", "args": [flow, gain]}) == ("state_exit_bid_depth", [3.0])
    held = {"position": "holding_seconds", "comparator": ">=", "value": 4.0}
    assert run({"op": "all", "args": [held]}) == ("state_exit_bid_depth", [5.0])
    never = {"position": "return_pct", "comparator": ">=", "value": 5.0}
    assert run({"op": "any", "args": [never]})[0] == "session_end_bid_depth"


def test_stop_distance_has_a_half_percent_floor():
    # BID1 1000 · ASK1 1001 (한 칸 0.1%). 스프레드 3배 = 0.3%, 2칸 = 0.2% 보다 최소 거리 0.5% 가 이긴다
    def reason(low):
        r = Replay("C", {"initial_cash_krw": 100_000, "notional_krw": 10_000, "fee_bps": 0})
        a = book(times=tuple(range(6)), bid=1000, ask=1001, depth=10, sell=20)
        a["bid_price"][2:] = [low, low - 1, low - 2]
        a["ask_price"][2:] = [low + 1, low + 2, low + 3]
        r.day("20260318", {"A": prepared(a, [1, 0, 0, 0, 0, 0], exit_stop_spread_multiple=3.0,
                                         exit_stop_min_ticks=2, exit_stop_min_bps=50.0)})
        return r.rows[0]["exit_reason"]
    assert reason(996) == "session_end_bid_depth"     # −0.4%: 최소 거리 안
    assert reason(994) == "stop_bid_depth"            # −0.6%: 최소 거리 밖


def test_a_few_missing_symbol_days_do_not_void_the_whole_account(monkeypatch, tmp_path):
    from framework import contract
    from framework.tests.test_canonical import book as full_book
    a = full_book(20, bid_qty=10, sell_volume=13)
    def load(symbol, *_a, **_kw):
        if symbol == "S00":
            raise FileNotFoundError("빠진 종목-일 하나")
        return a, "fixture"
    monkeypatch.setattr(ledger.tickdata, "load", load)
    monkeypatch.setattr(contract, "entry_signal", lambda *_a, **_kw: np.zeros(20, bool))
    symbols = [f"S{i:02d}" for i in range(40)]
    manifest = K.run_backtest({"C": {}}, {"C": symbols}, ["20260318"], tmp_path / "ledger.parquet",
                              canonical=K.portfolio_profile(), root=tmp_path, workers=1)
    assert len(manifest["missing"]) == 1                       # 빠진 것은 그대로 기록된다
    assert manifest["portfolio"]["C"]["state"] == "COMPLETE"    # 1/40 = 2.5% 라 계좌는 끝까지 센다
