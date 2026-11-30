import numpy as np
import pandas as pd
import pytest

from framework import amount


def test_equal_amount_removes_share_price_weight_and_cost_is_not_charged_twice():
    frame = pd.DataFrame([
        {"contract_id": "C", "date": "20260316", "status": "FILLED", "entry_price": 1000, "net_bps": 1000},
        {"contract_id": "C", "date": "20260317", "status": "FILLED", "entry_price": 100000, "net_bps": -100},
        {"contract_id": "C", "date": "20260317", "status": "UNFILLED", "net_bps": 9999},
    ])
    report = amount.measure(frame, ["20260316", "20260317", "20260318"])
    assert report["net_pnl_krw"] == 90000
    assert report["fills"] == 2
    assert report["mean_net_pnl_krw"] == report["median_net_pnl_krw"] == 45000
    assert report["win_rate"] == 0.5
    assert report["profit_factor"] == 10
    assert report["daily_max_drawdown_krw"] == 10000
    assert [row["net_pnl_krw"] for row in report["daily_pnl"]] == [100000, -10000, 0]
    expected = np.array([100000, -10000, 0])
    assert report["daily_pnl_sharpe"] == pytest.approx(expected.mean() / expected.std(ddof=1) * np.sqrt(252))
    scaled = amount.measure(frame, report["dates"], notional_krw=100000)
    assert scaled["net_pnl_krw"] == report["net_pnl_krw"] / 10
    assert scaled["daily_pnl_sharpe"] == pytest.approx(report["daily_pnl_sharpe"])


def test_empty_and_short_stages_do_not_invent_ratios():
    report = amount.measure(pd.DataFrame(), ["20260316"])
    assert report["net_pnl_krw"] == report["daily_max_drawdown_krw"] == 0
    assert report["win_rate"] is report["mean_net_return"] is report["profit_factor"] is None
    assert report["sharpe_unavailable_reason"] == "fewer_than_two_days"
    assert amount.measure(pd.DataFrame(), ["20260316", "20260317"])["sharpe_unavailable_reason"] == "zero_variance"
    with pytest.raises(ValueError):
        amount.measure(pd.DataFrame(), [], notional_krw=0)


def test_invalid_ledger_does_not_silently_drop_pnl():
    frame = pd.DataFrame([{"contract_id": "C", "date": "20260316", "status": "FILLED", "net_bps": np.nan}])
    with pytest.raises(ValueError, match="순수익"):
        amount.measure(frame, ["20260316"])
    frame["net_bps"] = 1
    with pytest.raises(ValueError, match="날짜"):
        amount.measure(frame, ["20260317"])
