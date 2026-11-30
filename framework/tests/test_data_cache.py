from __future__ import annotations

import numpy as np
import pytest

from framework import data


def test_parquet_directory_is_reused_and_refreshes_membership(tmp_path, monkeypatch):
    folder = tmp_path / "20260407"
    folder.mkdir()
    first = folder / "001_first.parquet"
    second = folder / "002_first.parquet"
    first.touch()
    second.touch()
    scans = []
    original = data.glob.glob
    def scan(pattern):
        scans.append(pattern)
        return original(pattern)
    monkeypatch.setattr(data.glob, "glob", scan)
    assert data.find_parquet("001", "20260407", tmp_path) == first
    assert data.find_parquet("002", "20260407", tmp_path) == second
    assert len(scans) == 1
    duplicate = folder / "001_duplicate.parquet"
    duplicate.touch()
    with pytest.raises(RuntimeError, match="둘 이상"):
        data.find_parquet("001", "20260407", tmp_path)
    first.unlink()
    assert data.find_parquet("001", "20260407", tmp_path) == duplicate
    duplicate.unlink()
    with pytest.raises(FileNotFoundError):
        data.find_parquet("001", "20260407", tmp_path)
    renamed = folder / "003_first.parquet"
    second.rename(renamed)
    assert data.find_parquet("003", "20260407", tmp_path) == renamed
    with pytest.raises(FileNotFoundError):
        data.find_parquet("002", "20260407", tmp_path)


def test_parquet_directory_cache_keeps_roots_separate(tmp_path):
    for name in ("a", "b"):
        source = tmp_path / name / "20260407" / "001_first.parquet"
        source.parent.mkdir(parents=True)
        source.touch()
        assert data.find_parquet("001", "20260407", tmp_path / name) == source


def test_closing_auction_quotes_and_trades_are_excluded(tmp_path):
    import pandas as pd
    records = []
    for t in (151959000000, 151959500000, 152000000000, 152001000000, 152900000000):
        for kind in (11, 12):
            row = {"data_type": kind, "local_time": t, "current_price": 100,
                   "trading_volume": 100, "askbid_type": 1}
            for level in range(1, 11):
                row.update({f"bid{level}_price": 101 - level, f"ask{level}_price": 100 + level,
                            f"bid{level}_quantity": 10, f"ask{level}_quantity": 10})
            records.append(row)
    source = tmp_path / "quotes.parquet"
    pd.DataFrame(records).to_parquet(source, index=False)
    arrays, _ = data._load_parquet(source, "001", "20260407")
    assert arrays["local_time"].tolist() == [151959000000, 151959500000]
    assert arrays["sell_volume"].tolist() == [100, 100]
    assert arrays["time_s"].max() < 15 * 3600 + 20 * 60


def test_old_session_cache_cannot_restore_auction_quotes(tmp_path, monkeypatch):
    import json
    source = tmp_path / "001_20260407.parquet"
    source.write_bytes(b"unchanged source")
    cache_root = tmp_path / "cache"
    data._write_cache(source, "001", "20260407", _arrays(99), cache_root)
    _, metadata_path = data._cache_paths("001", "20260407", cache_root)
    metadata = json.loads(metadata_path.read_text())
    metadata["schema"] = "backtest_tick_array_cache.v1"
    metadata_path.write_text(json.dumps(metadata))
    monkeypatch.setattr(data, "find_parquet", lambda *_a: source)
    monkeypatch.setattr(data, "_load_parquet", lambda *_a: (_arrays(1), source))
    assert data.cached_source("001", "20260407", cache_root=cache_root) is None
    arrays, _ = data.load("001", "20260407", tmp_path, cache_root=cache_root)
    assert arrays["bid_price"][0, 0] == 1


def _arrays(value: float = 1.0) -> dict[str, np.ndarray]:
    return {
        "bid_price": np.full((3, 10), value),
        "ask_price": np.full((3, 10), value + 1.0),
        "bid_qty": np.full((3, 10), 2.0),
        "ask_qty": np.full((3, 10), 3.0),
        "local_time": np.array([90000000000, 90001000000, 90002000000]),
        "time_s": np.array([0.0, 1.0, 2.0]),
        "buy_volume": np.array([0.0, 2.0, 0.0]),
    }


def test_backtest_cache_is_used_only_when_its_source_matches(tmp_path, monkeypatch):
    source = tmp_path / "001_20260407.parquet"
    source.write_bytes(b"raw-v1")
    cache_root = tmp_path / "cache"
    monkeypatch.setattr(data, "find_parquet", lambda symbol, date, root: source)
    monkeypatch.setattr(data, "_load_parquet", lambda path, symbol, date: (_arrays(), path))

    created = data.materialize_cache("001", "20260407", root=tmp_path,
                                     cache_root=cache_root)
    assert created["cache_state"] == "CREATED"

    def cache_must_be_used(path, symbol, date):
        raise AssertionError("valid cache를 두고 원본 parquet을 읽었다")

    monkeypatch.setattr(data, "_load_parquet", cache_must_be_used)
    arrays, path = data.load("001", "20260407", tmp_path, cache_root=cache_root)
    assert path == source
    assert arrays["bid_price"].shape == (3, 10)
    assert arrays["buy_volume"].tolist() == [0.0, 2.0, 0.0]

    source.write_bytes(b"raw-v2-is-different")
    replacement = _arrays(9.0)
    monkeypatch.setattr(data, "_load_parquet", lambda path, symbol, date: (replacement, path))
    arrays, _ = data.load("001", "20260407", tmp_path, cache_root=cache_root)
    assert arrays["bid_price"][0, 0] == 9.0


def test_backtest_cache_uses_its_saved_source_path_before_directory_glob(tmp_path, monkeypatch):
    source = tmp_path / "20260407" / "001_20260407.parquet"
    source.parent.mkdir()
    source.write_bytes(b"raw-v1")
    cache_root = tmp_path / "cache"
    monkeypatch.setattr(data, "find_parquet", lambda symbol, date, root: source)
    monkeypatch.setattr(data, "_load_parquet", lambda path, symbol, date: (_arrays(), path))
    data.materialize_cache("001", "20260407", root=tmp_path, cache_root=cache_root)

    monkeypatch.setattr(data, "find_parquet", lambda *_args: (_ for _ in ()).throw(
        AssertionError("유효한 array cache인데 directory glob을 했다")))
    arrays, path = data.load("001", "20260407", tmp_path, cache_root=cache_root)

    assert path == source
    assert arrays["time_s"].tolist() == [0.0, 1.0, 2.0]


def test_cache_does_not_substitute_a_different_requested_data_root(tmp_path, monkeypatch):
    sources = []
    for name in ("source_a", "source_b"):
        source = tmp_path / name / "20260407" / "001_test.parquet"
        source.parent.mkdir(parents=True)
        source.write_bytes(name.encode())
        sources.append(source)
    cache_root = tmp_path / "cache"
    data._write_cache(sources[0], "001", "20260407", _arrays(100), cache_root)
    monkeypatch.setattr(data, "_load_parquet", lambda path, *_a: (_arrays(200), path))
    arrays, source = data.load("001", "20260407", tmp_path / "source_b", cache_root=cache_root)
    assert source == sources[1]
    assert arrays["bid_price"][0, 0] == 200


def test_loader_and_cache_preserve_individual_trade_prices(tmp_path):
    import pandas as pd
    records = []
    for kind, t, price, volume, side in (
        (data.QUOTE_ROW, 100000000000, 1000, 0, 1),
        (data.TRADE_ROW, 100000100000, 1010, 100, 1),
        (data.TRADE_ROW, 100000200000, 1000, 1, 1),
        (data.TRADE_ROW, 100000300000, 999, 3, 2),
        (data.QUOTE_ROW, 100001000000, 1000, 0, 1)):
        row = dict(data_type=kind, local_time=t, current_price=price,
                   trading_volume=volume, askbid_type=side)
        for level in range(1, 11):
            row.update({f"bid{level}_price": 1001-level, f"ask{level}_price": 1000+level,
                        f"bid{level}_quantity": 100, f"ask{level}_quantity": 100})
        records.append(row)
    source = tmp_path / "trades.parquet"
    pd.DataFrame(records).to_parquet(source, index=False)
    arrays, _ = data._load_parquet(source, "001", "20260407")
    assert arrays['trade_offsets'].tolist() == [0, 0, 3]
    assert arrays['trade_prices'].tolist() == [1010, 1000, 999]
    assert arrays['trade_volumes'].tolist() == [100, 1, 3]
    assert arrays['trade_sides'].tolist() == [1, 1, 2]
    from framework import fill
    order = fill.LimitOrder.post(arrays, 0, fill.BUY, 10, unexplained=0)
    assert order.advance(arrays, 1) == 0
    assert order.ahead == 99
    data._write_cache(source, "001", "20260407", arrays, tmp_path / "cache")
    cached = data._read_cache(source, "001", "20260407", tmp_path / "cache")
    for key in ('trade_offsets', 'trade_prices', 'trade_volumes', 'trade_sides'):
        np.testing.assert_array_equal(cached[key], arrays[key])
