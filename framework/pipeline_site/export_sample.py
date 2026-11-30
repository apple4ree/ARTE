"""Export one bounded real-data replay using the canonical loader and features.

Run from the repository: python framework/pipeline_site/export_sample.py
Only writes this site's dist/data; never changes source ticks or framework caches.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from framework import catalog, data
from framework.config import TICK_ROOT


def main():
    symbol, date = "005930", "20260330"
    arrays, source = data.load(symbol, date, TICK_ROOT, cache_root=None)
    raw = pq.read_table(source)
    kinds = raw["data_type"].to_numpy()
    times = raw["local_time"].to_numpy()
    in_session = (times >= data.SESSION_START) & (times < data.SESSION_END)
    bid, ask = raw["bid1_price"].to_numpy(), raw["ask1_price"].to_numpy()
    valid = np.isfinite(bid) & np.isfinite(ask) & (bid > 0) & (ask > bid)
    first = int(np.searchsorted(arrays["time_s"], 10 * 3600))
    indices = np.arange(first, min(first + 180, len(arrays["time_s"])))
    names = ("book_imbalance", "spread_bps", "ofi", "bid_depth_total_10", "ask_depth_total_10")
    names = tuple(name for name in names if name in catalog.FEATURES)
    values = catalog.compute_features(names, catalog.Book(arrays))
    out = Path(__file__).parent / "dist" / "data"
    out.mkdir(parents=True, exist_ok=True)
    sample_arrays = {name: arrays[name][indices] for name in (
        "bid_price", "ask_price", "bid_qty", "ask_qty", "local_time", "time_s", "buy_volume", "sell_volume")}
    np.savez_compressed(out / "book-sample.npz", **sample_arrays)
    feature_table = pa.table({"symbol": [symbol] * len(indices), "date": [date] * len(indices),
                             "local_time": arrays["local_time"][indices],
                             **{name: val[indices] for name, val in values.items()}})
    pq.write_table(feature_table, out / "features-sample.parquet", compression="zstd")
    frames = []
    for i in indices:
        offset, end = int(arrays["trade_offsets"][i]), int(arrays["trade_offsets"][i + 1])
        stamp = str(int(arrays["local_time"][i])).zfill(12)
        frames.append({
            "tick": int(i), "local_time": int(stamp),
            "clock": f"{stamp[:2]}:{stamp[2:4]}:{stamp[4:6]}.{stamp[6:]}",
            "time_s": float(arrays["time_s"][i]),
            **{name: arrays[name][i].tolist() for name in ("bid_price", "ask_price", "bid_qty", "ask_qty")},
            "buy_volume": float(arrays["buy_volume"][i]), "sell_volume": float(arrays["sell_volume"][i]),
            "trades": [{"price": float(arrays["trade_prices"][j]),
                        "volume": float(arrays["trade_volumes"][j]),
                        "side": int(arrays["trade_sides"][j])} for j in range(offset, end)],
            "features": {name: float(val[i]) if np.isfinite(val[i]) else None for name, val in values.items()},
        })
    selected = (times > arrays["local_time"][max(0, first - 1)]) & (times <= frames[-1]["local_time"])
    columns = ["data_type", "local_time", "current_price", "trading_volume", "askbid_type",
               "bid1_price", "ask1_price", "bid1_quantity", "ask1_quantity"]
    events = raw.select(columns).filter(pa.array(selected)).to_pylist()
    events.sort(key=lambda row: row["local_time"])
    rejected = raw.select(columns).filter(pa.array((kinds == 12) & ~in_session)).slice(0, 1).to_pylist()
    artifacts = []
    for filename in ("book-sample.npz", "features-sample.parquet"):
        content = (out / filename).read_bytes()
        artifacts.append({"name": filename, "bytes": len(content), "sha256": hashlib.sha256(content).hexdigest(),
                          "rows": len(indices)})
    metadata = {
        "symbol": symbol, "name": "삼성전자", "date": date, "timezone": "Asia/Seoul",
        "source_file": source.name, "source_bytes": source.stat().st_size,
        "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "source_rows": raw.num_rows, "source_columns": raw.num_columns,
        "quote_rows": int(np.sum(kinds == 12)), "trade_rows": int(np.sum(kinds == 11)),
        "session_quote_rows": int(np.sum((kinds == 12) & in_session)),
        "out_of_session_quotes": int(np.sum((kinds == 12) & ~in_session)),
        "invalid_session_quotes": int(np.sum((kinds == 12) & in_session & ~valid)),
        "valid_quote_rows": len(arrays["time_s"]), "sample_quotes": len(frames), "sample_events": len(events),
        "sample_seconds": frames[-1]["time_s"] - frames[0]["time_s"],
        "catalog_hash": catalog.catalog_hash(), "cache_schema": data.CACHE_SCHEMA,
        "features": [{"name": name, "definition_id": catalog.FEATURES[name].definition_id,
                      "unit": catalog.FEATURES[name].unit,
                      "description": catalog.FEATURES[name].observable_description} for name in values],
        "artifacts": artifacts,
        "mode": "historical_replay", "artifact_scope": "180-quote presentation sample",
    }
    (out / "sample.json").write_text(json.dumps({"meta": metadata, "frames": frames, "events": events,
                                                "rejected_example": rejected}, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    (out / "manifest.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"frames": len(frames), "events": len(events), "features": list(values),
                      "seconds": metadata["sample_seconds"], "artifacts": artifacts}, ensure_ascii=False))


if __name__ == "__main__":
    main()
