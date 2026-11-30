"""공용 현금, 종목당 1주, 평가손익과 일별 수익률의 회계 예제."""

import numpy as np
import pandas as pd
import pytest

from framework import account, canonical


def trade(symbol="A", date="20260420", start=0, end=2, entry=100, gross=0, net=0):
    return {"contract_id": "C", "symbol": symbol, "date": date, "status": "FILLED",
            "fill_tick": start, "exit_tick": end, "entry_price": entry,
            "gross_bps": gross, "net_bps": net}


def test_compound_sizes_next_entry_from_updated_equity(monkeypatch):
    quotes(monkeypatch, {"A": [100, 110, 110, 110, 110]})
    frame = pd.DataFrame([trade(end=1, gross=1000, net=1000),
                          trade(start=2, end=4, entry=110)])
    report, trades, curve = account.replay(frame, ["20260420"], initial_cash_krw=1000, equity_fraction=0.1)
    assert trades["notional_krw"].tolist() == pytest.approx([100, 101])
    assert trades["executed_quantity"].tolist() == pytest.approx([1, 101 / 110])
    assert report["ending_equity_krw"] == pytest.approx(1010)
    assert curve.iloc[-1]["equity_krw"] == pytest.approx(1010)


def test_compound_sizes_using_open_position_marks_without_future_quotes(monkeypatch):
    quotes(monkeypatch, {"A": [100, 50, 1000, 100], "B": [200, 200, 200, 200]})
    frame = pd.DataFrame([trade(end=3), trade("B", start=2, end=3, entry=200)])
    report, trades, _ = account.replay(frame, ["20260420"], initial_cash_krw=1000, equity_fraction=0.1)
    # A의 t=1 평가손실 -50을 반영. B 진입과 같은 시각 t=2의 나중 호가는 쓰지 않음.
    assert trades.iloc[1]["equity_before_entry_krw"] == 950
    assert trades.iloc[1]["notional_krw"] == 95
    assert report["max_drawdown"] >= 0.05 - 1e-12


def test_compound_costs_and_shared_cash_reject_full_order(monkeypatch):
    paths = {str(i).zfill(2): [100, 100, 100] for i in range(11)}
    quotes(monkeypatch, paths)
    frame = pd.DataFrame([trade(symbol, net=-23) for symbol in paths])
    report, trades, _ = account.replay(frame, ["20260420"], initial_cash_krw=1000, equity_fraction=0.1)
    assert report["fills"] == 9
    assert report["skipped_insufficient_cash"] == 2
    assert report["ending_equity_krw"] == pytest.approx(1000 * (1 - 0.1 * 23 / 10000) ** 9)
    assert trades["account_net_pnl_krw"].sum() == pytest.approx(report["net_pnl_krw"])
    with pytest.raises(ValueError, match="비율"):
        account.replay(frame, ["20260420"], equity_fraction=1.1)


def test_compound_carries_profit_across_days_and_writes_separate_artifacts(monkeypatch, tmp_path):
    quotes(monkeypatch, {"A": [100, 110, 110]})
    frame = pd.DataFrame([trade(gross=1000, net=1000),
                          trade(date="20260422", gross=1000, net=1000)])
    report, trades, _ = account.replay(frame, ["20260420", "20260421", "20260422"],
                                      initial_cash_krw=1000, equity_fraction=0.1)
    assert report["ending_equity_krw"] == pytest.approx(1020.1)
    assert trades["notional_krw"].tolist() == pytest.approx([100, 101])
    assert [d["return"] for d in report["daily_returns"]] == pytest.approx([0.01, 0, 0.01])
    saved = account.write_report(frame, report["dates"], tmp_path, equity_fraction=0.1)
    assert saved["schema"] == "backtest_compound.v1"
    assert (tmp_path / "compound_trades.parquet").exists()
    assert (tmp_path / "compound_equity.parquet").exists()
    assert (tmp_path / "compound_summary.json").exists()


def test_fixed_amount_carries_cash_but_does_not_resize_after_profit(monkeypatch, tmp_path):
    quotes(monkeypatch, {"A": [100, 110, 110]})
    frame = pd.DataFrame([trade(gross=1000, net=1000),
                          trade(date="20260422", gross=1000, net=1000)])
    dates = ["20260420", "20260421", "20260422"]
    report, trades, curve = account.replay(frame, dates, initial_cash_krw=1000, notional_krw=100)
    assert trades["notional_krw"].tolist() == [100, 100]
    assert report["ending_equity_krw"] == pytest.approx(1020)
    assert [d["return"] for d in report["daily_returns"]] == pytest.approx([0.01, 0, 10 / 1010])
    assert curve.iloc[-1]["equity_krw"] == pytest.approx(1020)
    saved = account.write_report(frame, dates, tmp_path, notional_krw=100)
    assert saved["schema"] == "backtest_amount_cash.v1"
    assert (tmp_path / "amount_trades.parquet").exists()
    assert (tmp_path / "amount_equity.parquet").exists()
    assert (tmp_path / "amount_summary.json").exists()


def test_fixed_amount_requires_cash_for_costs_and_uses_released_cash(monkeypatch):
    paths = {str(i).zfill(2): [100, 100, 100, 100] for i in range(11)}
    quotes(monkeypatch, paths)
    frame = pd.DataFrame([trade(symbol, end=1, net=-23) for symbol in paths]
                         + [trade("10", start=2, end=3, net=-23)])
    report, trades, _ = account.replay(frame, ["20260420"], initial_cash_krw=1000, notional_krw=100)
    assert report["fills"] == 10
    assert report["skipped_insufficient_cash"] == 2
    assert report["max_concurrent_positions"] == 9
    assert report["net_pnl_krw"] == pytest.approx(-2.3)
    assert trades.iloc[-1]["account_status"] == "FILLED"
    assert trades["notional_krw"].tolist() == [100] * 12
    assert trades["account_net_pnl_krw"].sum() == pytest.approx(report["net_pnl_krw"])


def test_fixed_amount_fractional_shares_intraday_drawdown_and_invalid_settings(monkeypatch):
    quotes(monkeypatch, {"A": [300, 150, 300]})
    frame = pd.DataFrame([trade(entry=300)])
    report, trades, _ = account.replay(frame, ["20260420"], initial_cash_krw=1000, notional_krw=100)
    assert trades.iloc[0]["executed_quantity"] == pytest.approx(1 / 3)
    assert report["max_drawdown"] == pytest.approx(0.05)
    assert report["net_pnl_krw"] == 0
    with pytest.raises(ValueError, match="동시에"):
        account.replay(frame, ["20260420"], equity_fraction=0.1, notional_krw=100)
    with pytest.raises(ValueError, match="양수"):
        account.replay(frame, ["20260420"], notional_krw=0)


def quotes(monkeypatch, paths):
    def load(symbol, date, **_kwargs):
        values = paths.get((symbol, date), paths.get(symbol))
        return {"local_time": np.arange(len(values)) * 1_000_000 + 90_000_000_000,
                "bid_price": np.asarray(values, dtype=float)[:, None]}, None
    monkeypatch.setattr(account.data, "load", load)


def test_default_account_buys_one_share_per_symbol_and_marks_open_losses(monkeypatch):
    quotes(monkeypatch, {"A": [100, 50, 100], "B": [200, 200, 200]})
    summary, trades, curve = account.replay(pd.DataFrame([
        trade(), trade("B", entry=200)]), ["20260420"])
    assert summary["initial_cash_krw"] == 10_000_000
    assert summary["max_concurrent_positions"] == 2
    assert trades["executed_quantity"].tolist() == [1, 1]
    assert summary["net_pnl_krw"] == 0
    assert curve["equity_krw"].min() == 9_999_950
    assert summary["max_drawdown"] == pytest.approx(50 / 10_000_000)
    assert summary["sharpe"] is None


def test_cash_is_shared_and_exit_cash_is_available_for_later_entries(monkeypatch):
    quotes(monkeypatch, {"A": [800, 800, 800], "B": [300, 300, 300]})
    frame = pd.DataFrame([trade("B", entry=300), trade(entry=800, end=1),
                          trade("B", entry=300, start=1)])
    summary, trades, _ = account.replay(frame, ["20260420"], initial_cash_krw=1000)
    assert summary["fills"] == 2
    assert summary["skipped_insufficient_cash"] == 1
    assert summary["max_concurrent_positions"] == 1
    assert summary["ending_equity_krw"] == 1000
    rejected = trades.loc[trades["account_status"].eq("SKIPPED_INSUFFICIENT_CASH")].iloc[0]
    assert rejected["symbol"] == "B"
    assert rejected["source_row"] == 0
    assert rejected["executed_quantity"] == 0


def test_cost_is_deducted_once_and_included_in_cash_requirement(monkeypatch):
    quotes(monkeypatch, {"A": [100, 105, 110]})
    frame = pd.DataFrame([trade(gross=1000, net=977)])
    summary, trades, _ = account.replay(frame, ["20260420"], initial_cash_krw=1000)
    assert summary["net_pnl_krw"] == pytest.approx(9.77)
    assert trades.iloc[0]["cost_krw"] == pytest.approx(0.23)
    assert summary["max_drawdown"] == pytest.approx(0.23 / 1000)
    summary, _, _ = account.replay(frame, ["20260420"], initial_cash_krw=100)
    assert summary["skipped_insufficient_cash"] == 1
    assert summary["ending_equity_krw"] == 100


def test_daily_sharpe_includes_no_trade_dates_and_carries_account_balance(monkeypatch):
    quotes(monkeypatch, {"A": [100, 105, 110]})
    dates = ["20260420", "20260421", "20260422"]
    frame = pd.DataFrame([trade(gross=1000, net=1000),
                          trade(date=dates[-1], gross=-500, net=-500)])
    summary, _, _ = account.replay(frame, dates, initial_cash_krw=1000)
    expected = np.asarray([10 / 1000, 0, -5 / 1010])
    assert summary["ending_equity_krw"] == 1005
    assert [v["return"] for v in summary["daily_returns"]] == pytest.approx(expected)
    assert summary["sharpe"] == pytest.approx(expected.mean() / expected.std(ddof=1) * np.sqrt(252))


def test_one_share_limit_applies_per_symbol(monkeypatch):
    quotes(monkeypatch, {"A": [100, 100, 100], "B": [100, 100, 100]})
    summary, _, _ = account.replay(pd.DataFrame([trade(), trade(start=1), trade("B")]),
                                  ["20260420"])
    assert summary["fills"] == 2
    assert summary["skipped_position_limit"] == 1
    assert summary["max_concurrent_positions"] == 2


def test_same_time_round_trip_does_not_create_cash_before_buy(monkeypatch):
    quotes(monkeypatch, {"A": [200, 200, 200]})
    summary, _, _ = account.replay(pd.DataFrame([trade(entry=200, end=0)]),
                                  ["20260420"], initial_cash_krw=100)
    assert summary["fills"] == 0
    assert summary["ending_equity_krw"] == 100


def test_empty_account_and_metric_report_artifacts(tmp_path):
    frame = pd.DataFrame()
    report = canonical.metric_report(frame, {}, account_output=tmp_path,
                                     dates=["20260420", "20260421"])
    assert report["account"]["ending_equity_krw"] == 10_000_000
    assert report["account"]["max_drawdown"] == 0
    assert report["account"]["sharpe_unavailable_reason"] == "zero_variance"
    assert (tmp_path / "account_summary.json").is_file()
    assert len(pd.read_parquet(tmp_path / "account_equity.parquet")) == 4
    assert pd.read_parquet(tmp_path / "account_trades.parquet").empty


def test_contracts_and_date_ranges_cannot_be_silently_mixed():
    frame = pd.DataFrame([trade(), {**trade(), "contract_id": "D"}])
    with pytest.raises(ValueError, match="계약 하나"):
        account.replay(frame, ["20260420"])
    with pytest.raises(ValueError, match="평가 날짜 밖"):
        account.replay(frame.iloc[:1], ["20260421"])
