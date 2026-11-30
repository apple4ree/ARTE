"""시장 전체 시계열 (`framework.market_wide`) — 인과성과 feature 읽기."""

from __future__ import annotations

import numpy as np
import pandas as pd

from framework import catalog, market_wide


def _day(path, seconds, mid, trade_side=2):
    """초마다 호가 한 줄, 짝수 초마다 체결 한 줄인 종목-일 원본."""
    rows = []
    for s, m in zip(seconds, mid):
        clock = 9 * 3600 + int(s)
        t = (clock // 3600 * 10000 + clock // 60 % 60 * 100 + clock % 60) * 10**6
        rows.append({"data_type": 12, "local_time": t, "bid1_price": m - 5, "ask1_price": m + 5,
                     "current_price": 0, "trading_volume": 0, "askbid_type": 0})
        if s % 2 == 0:
            rows.append({"data_type": 11, "local_time": t + 1, "bid1_price": 0, "ask1_price": 0,
                         "current_price": m, "trading_volume": 10, "askbid_type": trade_side})
    pd.DataFrame(rows).to_parquet(path, index=False)


def _folder(root, date, bump_after=None):
    folder = root / date
    folder.mkdir(parents=True)
    seconds = np.arange(0, 1500)
    for i, code in enumerate(("000010", "000020", "000030", "069500", "229200")):
        mid = 10_000.0 + i * 100 + np.where(seconds % 50 < 25, seconds % 50, 50 - seconds % 50) * 10.0
        if bump_after is not None:
            mid = np.where(seconds >= bump_after, mid + 2_000.0, mid)
        _day(folder / f"{code}_{date}.parquet", seconds, mid, trade_side=2 if i % 2 else 1)


def test_timeline_values_before_a_second_ignore_data_after_it(tmp_path, monkeypatch):
    import framework.modules.common_stock_cache as stocks
    monkeypatch.setattr(stocks, "stock_batch_symbols", lambda date, root: ("000010", "000020", "000030"))
    _folder(tmp_path / "a", "20260102")
    _folder(tmp_path / "b", "20260102", bump_after=1000)
    base = market_wide.build("20260102", tmp_path / "a")
    tampered = market_wide.build("20260102", tmp_path / "b")
    assert int(base["symbols"]) == 3
    for name in ("up_share_300s", "signed_flow_60s", "kospi200_mid", "kosdaq150_mid"):
        assert np.array_equal(base[name][:1000], tampered[name][:1000], equal_nan=True), name
        assert not np.array_equal(base[name][1000:1400], tampered[name][1000:1400], equal_nan=True) or name == "signed_flow_60s"
    rows = 1000 // market_wide.QUANTILE_STEP
    assert np.array_equal(base["return_300s_quantiles"][:rows], tampered["return_300s_quantiles"][:rows], equal_nan=True)


def test_market_features_read_the_second_at_or_before_each_tick(monkeypatch):
    line = {"kospi200_mid": np.linspace(100.0, 200.0, market_wide.SECONDS),
            "kosdaq150_mid": np.full(market_wide.SECONDS, 50.0),
            "up_share_300s": np.linspace(0.0, 1.0, market_wide.SECONDS),
            "signed_flow_60s": np.zeros(market_wide.SECONDS),
            "return_300s_quantiles": np.tile(np.linspace(-100.0, 100.0, 101), (market_wide.SECONDS // 10 + 1, 1))}
    monkeypatch.setattr(market_wide, "timeline", lambda date, *a, **k: line)
    n = 3
    times = 9 * 3600 + np.array([400.2, 400.9, 1000.5])
    data = {"bid_price": np.full((n, 1), 99.0), "ask_price": np.full((n, 1), 101.0), "bid_qty": np.ones((n, 1)),
            "ask_qty": np.ones((n, 1)), "time_s": times, "local_time": np.arange(n, dtype=np.int64),
            "session_date": 20260102.0, "market_kosdaq": 0.0}
    book = catalog.Book(data)
    breadth = catalog.FEATURES["market_up_share_300s"].compute(book)
    assert np.allclose(breadth, line["up_share_300s"][[400, 400, 1000]])
    ret = catalog.FEATURES["own_index_return_60s_bps"].compute(book)
    k = line["kospi200_mid"]
    assert np.isclose(ret[2], (k[1000] / k[940] - 1) * 1e4)
    flat = catalog.FEATURES["own_index_return_300s_bps"].compute(catalog.Book({**data, "market_kosdaq": 1.0}))
    assert np.allclose(flat, 0.0)
