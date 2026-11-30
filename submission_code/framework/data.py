from __future__ import annotations

import glob
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

from . import market as _market
import pyarrow.compute as pc
import pyarrow.parquet as pq

from .config import BACKTEST_CACHE_ROOT, TICK_ROOT, read_json, write_json


N_LEVELS = 10
QUOTE_ROW = 12
TRADE_ROW = 11
SESSION_START = 90000000000
SESSION_END = 152000000000
CACHE_SCHEMA = "backtest_tick_array_cache.v3_trade_prices"
_REQUIRED_ARRAY_KEYS = (
    "bid_price", "ask_price", "bid_qty", "ask_qty", "local_time", "time_s",
)


SELL_INITIATED = 1
BUY_INITIATED = 2


class InsufficientQuoteData(ValueError):
    pass


@lru_cache(maxsize=64)
def _parquet_directory(directory: str, identity: tuple) -> dict[str, list[Path]]:

    by_symbol = {}
    for name in glob.glob(str(Path(directory) / "*_*.parquet")):
        path = Path(name)
        by_symbol.setdefault(path.name.split("_", 1)[0], []).append(path)
    return by_symbol


def find_parquet(symbol: str, date: str, root: Path = TICK_ROOT) -> Path:
    
    pattern = str(Path(root) / date / f"{symbol}_*.parquet")
    directory = Path(root) / date
    try:
        stat = directory.stat()
    except FileNotFoundError:
        raise FileNotFoundError(f"parquet none: symbol={symbol} date={date} ({pattern})") from None
    if "_" in symbol or glob.has_magic(symbol):
        matches = glob.glob(pattern)
    else:
        matches = [directory / path.name for path in _parquet_directory(str(directory.absolute()), (
            stat.st_dev, stat.st_ino, stat.st_mtime_ns, stat.st_ctime_ns)).get(symbol, [])]
    if not matches:
        raise FileNotFoundError(f"parquet none: symbol={symbol} date={date} ({pattern})")
    if len(matches) > 1:
        raise RuntimeError(f"parquet more than one: {symbol}/{date}: {matches}")
    return Path(matches[0])


def load_snapshot(symbol: str, date: str, root: Path) -> tuple[dict[str, np.ndarray], Path]:
    
    import pandas as pd
    path = find_parquet(symbol, date, root)
    table = pq.read_table(path)
    clock = pd.to_datetime(table["time"].to_numpy(), format="%H:%M:%S.%f")
    seconds = np.asarray(clock.hour * 3600 + clock.minute * 60 + clock.second + clock.microsecond / 1e6)
    bid, ask = _column(table, "bid1_price", float), _column(table, "ask1_price", float)
    start, end = packed_time_to_seconds(np.array([SESSION_START, SESSION_END]))
    ix = np.flatnonzero((seconds >= start) & (seconds < end) & np.isfinite(bid)
                        & np.isfinite(ask) & (bid > 0) & (ask > bid))
    ix = ix[np.argsort(seconds[ix], kind="stable")]
    if len(ix) < 2:
        raise InsufficientQuoteData(f"valid snapshots 2 fewer than: {symbol}/{date}")
    arrays = {f"{side}_{kind}": np.column_stack([
        _column(table, f"{side}{level}_{suffix}", float)[ix] for level in range(1, N_LEVELS + 1)])
        for side in ("bid", "ask") for kind, suffix in (("price", "price"), ("qty", "size"))}
    arrays["time_s"] = seconds[ix]
    fee = _market.fee_bps_for(symbol)
    if fee is not None:
        arrays["fee_bps"] = float(fee)
    t = clock[ix]
    arrays["local_time"] = np.asarray(t.hour, dtype=np.int64) * 10_000_000_000 + np.asarray(
        t.minute, dtype=np.int64) * 100_000_000 + np.asarray(t.second, dtype=np.int64) * 1_000_000 + np.asarray(t.microsecond, dtype=np.int64)
    for side, book_side in (("buy", "ask"), ("sell", "bid")):
        price, qty = arrays[f"{book_side}_price"][:, 0], arrays[f"{book_side}_qty"][:, 0]
        volume = np.zeros(len(ix))
        volume[1:] = np.where(price[1:] == price[:-1], np.maximum(qty[:-1] - qty[1:], 0), 0)
        arrays[f"{side}_volume"] = volume
        arrays[f"signal_{side}_volume"] = volume
    arrays["buy_max_price"], arrays["sell_min_price"] = arrays["ask_price"][:, 0], arrays["bid_price"][:, 0]
    return arrays, path


def _column(table: Any, name: str, dtype: Any) -> np.ndarray:
    return np.asarray(table[name].combine_chunks().to_numpy(zero_copy_only=False), dtype=dtype)


def packed_time_to_seconds(values: np.ndarray) -> np.ndarray:
    
    packed = np.asarray(values, dtype=np.int64)
    hours = packed // 10_000_000_000
    minutes = (packed // 100_000_000) % 100
    seconds = (packed // 1_000_000) % 100
    micros = packed % 1_000_000
    return (hours * 3600 + minutes * 60 + seconds).astype(float) + micros.astype(float) / 1.0e6


def load(symbol: str, date: str, root: Path = TICK_ROOT, *,
         cache_root: Path | None = BACKTEST_CACHE_ROOT) -> tuple[dict[str, np.ndarray], Path]:
    
    arrays, path = _load_with_cache(symbol, date, root, cache_root=cache_root)
    fee = _market.fee_bps_for(symbol)
    if fee is not None and "fee_bps" not in arrays:
        arrays["fee_bps"] = float(fee)
    return arrays, path


def _load_with_cache(symbol: str, date: str, root: Path = TICK_ROOT, *,
                     cache_root: Path | None = BACKTEST_CACHE_ROOT) -> tuple[dict[str, np.ndarray], Path]:
    
    if (Path(root) / ".databento_bulk.json").is_file():
        from .databento_bulk import load_symbol
        return load_symbol(symbol, date, Path(root))



    if cache_root is not None:
        _arrays_path, metadata_path = _cache_paths(symbol, date, Path(cache_root))
        if metadata_path.is_file():
            try:
                cached_source = Path(str((read_json(metadata_path).get("source") or {}).get("path") or ""))
                if (cached_source.is_file()
                        and cached_source.parent.resolve() == (Path(root) / str(date)).resolve()
                        and cached_source.name.startswith(f"{symbol}_")):
                    cached = _read_cache(cached_source, symbol, date, cache_root)
                    if cached is not None:
                        return cached, cached_source
            except (OSError, ValueError, TypeError):
                pass
    path = find_parquet(symbol, date, root)
    cached = _read_cache(path, symbol, date, cache_root)
    if cached is not None:
        return cached, path
    return _load_parquet(path, symbol, date)


def symbol_key(symbol) -> str:
    
    text = str(symbol)
    return text.zfill(6) if text.isdigit() else text


def materialize_cache(symbol: str, date: str, *, root: Path = TICK_ROOT,
                      cache_root: Path = BACKTEST_CACHE_ROOT) -> dict[str, Any]:
    
    path = find_parquet(symbol, date, root)
    cached = _read_cache(path, symbol, date, cache_root)
    if cached is not None:
        return {"cache_state": "REUSED", "symbol": symbol_key(symbol), "date": str(date),
                "source": _source_identity(path), "array_count": len(cached)}
    arrays, _ = _load_parquet(path, symbol, date)
    _write_cache(path, symbol, date, arrays, cache_root)
    return {"cache_state": "CREATED", "symbol": symbol_key(symbol), "date": str(date),
            "source": _source_identity(path), "array_count": len(arrays)}


def _load_parquet(path: Path, symbol: str, date: str) -> tuple[dict[str, np.ndarray], Path]:
    

    metadata = pq.read_schema(path).metadata or {}
    if b"databento_us.schema" in metadata:
        from .databento_import import load_arrays
        return load_arrays(path)
    levels = [c for level in range(1, N_LEVELS + 1)
              for c in (f"bid{level}_price", f"ask{level}_price",
                        f"bid{level}_quantity", f"ask{level}_quantity")]
    table = pq.read_table(path, columns=[
        "data_type", "local_time", "current_price", "trading_volume", "askbid_type", *levels])
    table = table.filter(pc.and_(
        pc.greater_equal(table["local_time"], SESSION_START),
        pc.less(table["local_time"], SESSION_END)))

    quotes = table.filter(pc.equal(table["data_type"], QUOTE_ROW))
    quotes = quotes.take(pc.sort_indices(quotes, sort_keys=[("local_time", "ascending")]))
    bid1 = _column(quotes, "bid1_price", float)
    ask1 = _column(quotes, "ask1_price", float)

    quotes = quotes.filter(np.isfinite(bid1) & np.isfinite(ask1) & (bid1 > 0) & (ask1 > bid1))
    if len(quotes) < 2:
        raise InsufficientQuoteData(f"valid quotes 2 fewer ticks: symbol={symbol} date={date}")

    def stack(prefix: str, suffix: str) -> np.ndarray:
        return np.column_stack([_column(quotes, f"{prefix}{level}_{suffix}", float)
                                for level in range(1, N_LEVELS + 1)])

    local_time = _column(quotes, "local_time", np.int64)
    out: dict[str, np.ndarray] = {
        "bid_price": stack("bid", "price"),
        "ask_price": stack("ask", "price"),
        "bid_qty": stack("bid", "quantity"),
        "ask_qty": stack("ask", "quantity"),
        "local_time": local_time,
        "time_s": packed_time_to_seconds(local_time),
    }

    trades = table.filter(pc.equal(table["data_type"], TRADE_ROW))
    if len(trades):
        times = _column(trades, "local_time", np.int64)
        index = np.searchsorted(local_time, times, side="left")
        keep = (index >= 0) & (index < len(local_time))
        index = index[keep]
        volume = _column(trades, "trading_volume", float)[keep]
        price = _column(trades, "current_price", float)[keep]
        side = _column(trades, "askbid_type", int)[keep]

        n = len(local_time)
        buy_volume = np.zeros(n)
        sell_volume = np.zeros(n)
        buy_max = np.full(n, -np.inf)
        sell_min = np.full(n, np.inf)
        is_sell = (side == SELL_INITIATED) & (price > 0.0)
        is_buy = (side == BUY_INITIATED) & (price > 0.0)
        np.add.at(sell_volume, index[is_sell], volume[is_sell])
        np.minimum.at(sell_min, index[is_sell], price[is_sell])
        np.add.at(buy_volume, index[is_buy], volume[is_buy])
        np.maximum.at(buy_max, index[is_buy], price[is_buy])
        out["buy_volume"] = buy_volume
        valid = is_sell | is_buy
        order = np.argsort(index[valid], kind="stable")
        trade_index = index[valid][order]
        out["trade_offsets"] = np.searchsorted(trade_index, np.arange(n + 1), side="left")
        out["trade_prices"] = price[valid][order]
        out["trade_volumes"] = volume[valid][order]
        out["trade_sides"] = side[valid][order]
        out["sell_volume"] = sell_volume
        out["buy_max_price"] = np.where(np.isfinite(buy_max), buy_max, np.nan)
        out["sell_min_price"] = np.where(np.isfinite(sell_min), sell_min, np.nan)
    return out, path


def _cache_paths(symbol: str, date: str, root: Path) -> tuple[Path, Path]:
    base = Path(root) / str(date) / symbol_key(symbol)
    return base.with_suffix(".npz"), base.with_suffix(".json")


def _source_identity(path: Path) -> dict[str, Any]:
    stat = Path(path).stat()
    return {"path": str(Path(path).resolve()), "bytes": int(stat.st_size),
            "mtime_ns": int(stat.st_mtime_ns)}


def source_identity(path: Path) -> dict[str, Any]:
    
    path = Path(path)
    if not path.is_file():
        return {"path": str(path), "missing": True}
    return _source_identity(path)


def _read_cache(source: Path, symbol: str, date: str,
                cache_root: Path | None) -> dict[str, np.ndarray] | None:
    if cache_root is None:
        return None
    arrays_path, metadata_path = _cache_paths(symbol, date, Path(cache_root))
    if not arrays_path.is_file() or not metadata_path.is_file():
        return None
    try:
        metadata = read_json(metadata_path)
        if (metadata.get("schema") != CACHE_SCHEMA
                or metadata.get("source") != _source_identity(source)):
            return None
        with np.load(arrays_path, allow_pickle=False) as stored:
            arrays = {name: np.asarray(stored[name]) for name in stored.files}
        if (set(metadata.get("array_keys") or []) != set(arrays)
                or not all(name in arrays for name in _REQUIRED_ARRAY_KEYS)):
            return None
        return arrays
    except (OSError, ValueError, KeyError):
        return None


def cached_source(symbol: str, date: str, *,
                  cache_root: Path | None = BACKTEST_CACHE_ROOT) -> dict[str, Any] | None:
    
    if cache_root is None:
        return None
    arrays_path, metadata_path = _cache_paths(symbol, date, Path(cache_root))
    if not arrays_path.is_file() or not metadata_path.is_file():
        return None
    try:
        metadata = read_json(metadata_path)
        source = Path(str((metadata.get("source") or {}).get("path") or ""))
        if not source.is_file() or metadata.get("schema") != CACHE_SCHEMA:
            return None
        identity = _source_identity(source)
        if metadata.get("source") != identity:
            return None
        keys = set(metadata.get("array_keys") or [])
        if not all(name in keys for name in _REQUIRED_ARRAY_KEYS):
            return None
        return identity
    except (OSError, ValueError, TypeError):
        return None


def _write_cache(source: Path, symbol: str, date: str, arrays: dict[str, np.ndarray],
                 cache_root: Path) -> None:
    arrays_path, metadata_path = _cache_paths(symbol, date, Path(cache_root))
    arrays_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = arrays_path.with_name(arrays_path.name + ".tmp")
    with temporary.open("wb") as stream:
        np.savez_compressed(stream, **{name: np.asarray(value) for name, value in arrays.items()})
    temporary.replace(arrays_path)
    write_json(metadata_path, {
        "schema": CACHE_SCHEMA,
        "symbol": symbol_key(symbol),
        "date": str(date),
        "source": _source_identity(source),
        "array_keys": sorted(arrays),
    })


def available_dates(root: Path = TICK_ROOT) -> list[str]:
    
    root = Path(root)
    if not root.exists():
        return []
    return sorted(p.name for p in root.iterdir() if p.is_dir() and p.name.isdigit())


def prior_valid_day(symbol: str, date: str, among: list[str], root: Path = TICK_ROOT) -> str | None:
    
    earlier = sorted(d for d in among if d < date)
    for candidate in reversed(earlier):
        try:
            find_parquet(symbol, candidate, root)
        except FileNotFoundError:
            continue
        return candidate
    return None
