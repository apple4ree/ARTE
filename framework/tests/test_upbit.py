import json
import subprocess
import sys

import numpy as np
import pandas as pd
import pytest

from framework import data, upbit


def quotes():
    times = pd.date_range("2026-11-15 00:00:00", periods=65, freq="s", tz="Asia/Seoul")
    df = pd.DataFrame({"market": "KRW-BTC", "collected_at": times.astype(str),
                       "timestamp": [int(t.timestamp() * 1000) - 20 for t in times]})
    for i in range(1, 11):
        df[f"bid_price_{i}"] = 1_000_000 - i * 1000
        df[f"ask_price_{i}"] = 1_000_000 + i * 1000
        df[f"bid_size_{i}"] = 0.8
        df[f"ask_size_{i}"] = 0.1
    return df


def test_upbit_kst_midnight_delay_and_gaps(tmp_path):
    path = tmp_path / "sample.parquet"
    df = quotes()
    df.loc[2, "timestamp"] -= 6000
    df = df.drop(index=range(10, 18))
    pd.concat([df.iloc[::-1], df.iloc[:1]]).to_parquet(path)
    result = upbit.import_quotes([path], ["KRW-BTC"], tmp_path)
    assert result["excluded"] == 2
    arrays, _ = data.load("KRW-BTC", "20261115", tmp_path, cache_root=None)
    assert arrays["time_s"][:3].tolist() == [0, 1, 3]
    assert arrays["local_time"][-1] == 104000000
    assert arrays["quote_segment"][-1] == 1
    assert "buy_volume" not in arrays and "trade_offsets" not in arrays
    assert arrays["ask_qty"][0, 0] == pytest.approx(.1)
    with pytest.raises(ValueError, match="한 형식"):
        upbit.import_quotes([path, tmp_path / "sample.csv"], ["KRW-BTC"], tmp_path)


def test_fractional_sweep():
    arrays = {"ask_price": [[10000, 11000]], "ask_qty": [[.5, 1]],
              "bid_price": [[9000, 8000]], "bid_qty": [[.25, 1]]}
    assert upbit.sweep(arrays, 0, 0, 10500) == pytest.approx((10500, 8250, 1))
    with pytest.raises(ValueError, match="잔량 부족"):
        upbit.sweep(arrays, 0, 0, 20000)


def test_upbit_replay_next_quote_and_reuse(tmp_path):
    path, output = tmp_path / "sample.csv", tmp_path / "run"
    df = quotes()
    df.loc[1, "bid_size_1"] = 0.01
    df.drop(index=range(35, 41)).to_csv(path, index=False)
    cmd = [sys.executable, "-m", "framework.upbit"]
    subprocess.run([*cmd, "--input", str(path), "--output", str(output)], check=True)
    frame = pd.read_parquet(output / "ledger.parquet")
    filled = frame[frame.status == "FILLED"]
    assert list(filled.signal_tick) == [0]
    assert list(filled.fill_tick) == [1] and list(filled.exit_tick) == [31]
    assert filled.book_imbalance.iloc[0] > .5
    assert np.isclose(filled.net_bps.iloc[0], (999 / 1001 - 1) * 1e4 - 10)
    assert "CENSORED" in frame.status.values
    summary = json.loads((output / "summary.json").read_text())
    assert summary["market"]["market_id"] == "UPBIT_KRW"
    assert summary["market"]["observation_profile_id"] is None
    assert summary["net_pnl_krw"] == pytest.approx(filled.net_pnl_krw.sum())
    signal = tmp_path / "signal.json"
    signal.write_text(json.dumps({"op": "compare", "comparator": ">", "value": .99,
                                  "input": {"op": "primitive", "primitive_id": "book_imbalance"}}))
    other = tmp_path / "other"
    subprocess.run([*cmd, "--prepared", str(output), "--signal", str(signal), "--output", str(other)], check=True)
    assert json.loads((other / "summary.json").read_text())["fills"] == 0
