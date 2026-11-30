"""Download XNAS.ITCH MBP-10 and preserve KRX column names in daily Parquet.

Run with the dedicated databento_us/.venv Python. Existing KRX files are untouched.
The array loader needs only numpy/pandas/pyarrow, not the Databento SDK.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

ROOT = Path('/home/dgu/tick/databento_us')
DATASET = 'XNAS.ITCH'
SCHEMA = 'krx_columns_mbp10.v1'
META_KEY = b'databento_us.schema'
TZ = 'America/New_York'
UNDEF_PRICE = 2**63 - 1
KRX_COLUMNS = [
    'issue_code', 'data_type', 'idx', 'time', 'local_time', 'current_price',
    'change', 'percent_change', 'cumulative_trading_volume', 'cumulative_trading_amount',
    'trading_volume', 'askbid_type', 'ask1', 'bid1', 'transaction_power', 'volume_power',
    *[name for level in range(1, 11) for name in (
        f'ask{level}_price', f'bid{level}_price',
        f'ask{level}_quantity', f'bid{level}_quantity')],
    'total_ask_quantity', 'total_bid_quantity', 'expected_price', 'expected_volume',
]
FLOAT_COLUMNS = {'current_price', 'change', 'percent_change', 'cumulative_trading_amount',
                 'ask1', 'bid1', 'transaction_power', 'volume_power', 'expected_price',
                 *[f'{side}{level}_price' for side in ('ask', 'bid') for level in range(1, 11)]}
EXTRA_FIELDS = [('ts_recv', pa.uint64()), ('ts_event', pa.uint64()),
                ('instrument_id', pa.uint32()), ('publisher_id', pa.uint16()),
                ('source_action', pa.string()), ('source_side', pa.string()),
                ('source_flags', pa.uint8()), ('source_sequence', pa.uint32()),
                ('source_depth', pa.uint8())]
OUTPUT_SCHEMA = pa.schema([
    pa.field(c, pa.string() if c in ('issue_code', 'time') else
             pa.float64() if c in FLOAT_COLUMNS else pa.int64()) for c in KRX_COLUMNS
] + [pa.field(*f) for f in EXTRA_FIELDS])


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(8 * 1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding='utf-8')
    tmp.replace(path)


def validate_symbol_date(symbol: str, date: str) -> None:
    if not re.fullmatch(r'[A-Z0-9][A-Z0-9.\-]{0,31}', symbol):
        raise ValueError('Use one plain US symbol, e.g. AAPL, MSFT or BRK.B')
    if not re.fullmatch(r'\d{8}', date):
        raise ValueError('Date must be YYYYMMDD')
    datetime.strptime(date, '%Y%m%d')


def session_info(date: str) -> dict:
    import pandas_market_calendars as mcal
    day = pd.Timestamp(datetime.strptime(date, '%Y%m%d'))
    schedule = mcal.get_calendar('NASDAQ').schedule(start_date=day, end_date=day)
    if schedule.empty:
        raise ValueError(f'{date} is not a Nasdaq trading day')
    return {
        'timezone': TZ, 'date': date,
        'day_start_ns': int(day.tz_localize(TZ).value),
        'open_ns': int(schedule.iloc[0]['market_open'].value),
        'close_ns': int(schedule.iloc[0]['market_close'].value),
        'calendar': 'NASDAQ',
    }


def credentials(root: Path) -> str:
    key = os.environ.get('DATABENTO_API_KEY')
    if key:
        return key.strip()
    path = root / '.env'
    if path.exists():
        for line in path.read_text().splitlines():
            if line.startswith('DATABENTO_API_KEY='):
                key = line.split('=', 1)[1].strip().strip('\"\'')
                if key:
                    return key
    raise RuntimeError(f'DATABENTO_API_KEY missing; set it in {path}')


def download(symbol: str, date: str, root: Path = ROOT) -> Path:
    """One symbol/day, 04:00-20:00 New York. Refuse any nonzero quoted cost."""
    import databento as db
    validate_symbol_date(symbol, date)
    session_info(date)  # Refuse holidays before calling a metered endpoint.
    day = pd.Timestamp(datetime.strptime(date, '%Y%m%d')).tz_localize(TZ)
    request = dict(dataset=DATASET, schema='mbp-10', symbols=[symbol], stype_in='raw_symbol',
                   start=(day + pd.Timedelta(hours=4)).isoformat(),
                   end=(day + pd.Timedelta(hours=20)).isoformat())
    path = root / 'raw' / DATASET / 'mbp-10' / date / f'{symbol}.dbn.zst'
    manifest_path = root / 'manifests' / f'{symbol}_{date}.json'
    if path.exists():
        previous = json.loads(manifest_path.read_text())
        if previous['raw_sha256'] != sha256(path):
            raise RuntimeError('Existing raw file checksum mismatch')
        return path
    client = db.Historical(credentials(root))
    cost = float(client.metadata.get_cost(**request))
    if not np.isfinite(cost) or cost != 0:
        raise RuntimeError(f'Request is not included: estimated additional cost ${cost}')
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix('.zst.part')
    if partial.exists():
        raise FileExistsError(f'Incomplete download already exists: {partial}')
    print(f'Downloading {symbol}/{date}; quoted additional cost $0', flush=True)
    store = client.timeseries.get_range(**request, path=partial)
    if str(store.compression) != 'zstd':
        raise RuntimeError('Unexpected DBN compression; incomplete file retained')
    partial.rename(path)
    write_json(manifest_path, {
        'request': request, 'estimated_cost_usd': cost, 'raw_path': str(path),
        'raw_bytes': path.stat().st_size, 'raw_sha256': sha256(path),
        'downloaded_at': datetime.now(timezone.utc).isoformat(),
        'databento_version': db.__version__, 'state': 'RAW_DOWNLOADED',
    })
    return path


def convert_frame(frame: pd.DataFrame, symbol: str, offset: int) -> pa.Table:
    """One output row per source record; never manufacture a trade from a fill/cancel."""
    f = frame.reset_index() if 'ts_recv' not in frame.columns else frame.reset_index(drop=True)
    n = len(f)
    result = {name: [None] * n for name in KRX_COLUMNS}
    recv = f['ts_recv'].to_numpy(dtype=np.uint64)
    clock = pd.to_datetime(recv, unit='ns', utc=True).tz_convert(TZ)
    action = f['action'].map(lambda x: x.decode() if isinstance(x, bytes) else str(x))
    side = f['side'].map(lambda x: x.decode() if isinstance(x, bytes) else str(x))
    trade = action.eq('T').to_numpy()
    def price(col):
        raw = f[col].to_numpy(dtype=np.int64)
        return np.where(raw == UNDEF_PRICE, np.nan, raw.astype(np.float64) / 1e9)
    result.update({
        'issue_code': [symbol] * n, 'data_type': np.where(trade, 11, 12),
        'idx': np.arange(offset, offset + n, dtype=np.int64),
        'time': clock.strftime('%H:%M:%S').tolist(),
        'local_time': (np.asarray(clock.hour, dtype=np.int64) * 10_000_000_000
                       + np.asarray(clock.minute, dtype=np.int64) * 100_000_000
                       + np.asarray(clock.second, dtype=np.int64) * 1_000_000
                       + np.asarray(clock.microsecond, dtype=np.int64)),
        'current_price': np.where(trade, price('price'), np.nan),
        'trading_volume': np.where(trade, f['size'].to_numpy(dtype=np.int64), 0),
        'askbid_type': np.where(trade, side.map({'A': 1, 'B': 2}).fillna(0).to_numpy(dtype=np.int64), 0),
        'ask1': price('ask_px_00'), 'bid1': price('bid_px_00'),
        'ts_recv': recv, 'ts_event': f['ts_event'].to_numpy(dtype=np.uint64),
        'instrument_id': f['instrument_id'], 'publisher_id': f['publisher_id'],
        'source_action': action, 'source_side': side, 'source_flags': f['flags'],
        'source_sequence': f['sequence'], 'source_depth': f['depth'],
    })
    for level in range(1, 11):
        for book_side in ('ask', 'bid'):
            result[f'{book_side}{level}_price'] = price(f'{book_side}_px_{level-1:02}')
            result[f'{book_side}{level}_quantity'] = f[f'{book_side}_sz_{level-1:02}'].to_numpy(dtype=np.int64)
    return pa.Table.from_arrays([
        pa.array(result[field.name], type=field.type, from_pandas=True) for field in OUTPUT_SCHEMA
    ], schema=OUTPUT_SCHEMA)


def convert(symbol: str, date: str, root: Path = ROOT, chunk_size: int = 100_000) -> dict:
    import databento as db
    validate_symbol_date(symbol, date)
    raw = root / 'raw' / DATASET / 'mbp-10' / date / f'{symbol}.dbn.zst'
    dest = root / 'processed' / date / f'{symbol}_XNAS_{date}.parquet'
    manifest_path = root / 'manifests' / f'{symbol}_{date}.json'
    manifest = json.loads(manifest_path.read_text())
    if sha256(raw) != manifest['raw_sha256']:
        raise RuntimeError('Raw checksum mismatch')
    if dest.exists():
        if manifest.get('processed_sha256') == sha256(dest) and manifest.get('schema') == SCHEMA:
            return manifest
        raise FileExistsError(f'Existing output has a different identity: {dest}')
    session = session_info(date)
    meta = {META_KEY: SCHEMA.encode(), b'databento_us.session': json.dumps(session).encode(),
            b'databento_us.dataset': DATASET.encode(), b'databento_us.currency': b'USD',
            b'databento_us.symbol': symbol.encode(), b'databento_us.clock': b'ts_recv',
            b'databento_us.raw_sha256': manifest['raw_sha256'].encode()}
    dest.parent.mkdir(parents=True, exist_ok=True)
    partial = dest.with_suffix('.parquet.part')
    if partial.exists():
        raise FileExistsError(f'Incomplete conversion already exists: {partial}')
    store = db.DBNStore.from_file(raw)
    if str(store.metadata.dataset) != DATASET or str(store.metadata.schema) != 'mbp-10':
        raise ValueError('Expected XNAS.ITCH mbp-10 DBN metadata')
    rows = 0
    counts = Counter()
    previous_ts = None
    unknown_trades = 0
    regular_rows = 0
    with pq.ParquetWriter(partial, OUTPUT_SCHEMA.with_metadata(meta), compression='zstd') as writer:
        for f in store.to_df(price_type='fixed', pretty_ts=False, map_symbols=True, count=chunk_size):
            if set(f['symbol'].dropna()) != {symbol} or f['symbol'].isna().any():
                raise ValueError('Unexpected or unresolved symbol in source file')
            table = convert_frame(f, symbol, rows)
            recv = table['ts_recv'].to_numpy()
            if len(recv) and (np.any(recv[1:] < recv[:-1]) or
                              (previous_ts is not None and recv[0] < previous_ts)):
                raise ValueError('Receive timestamps are not monotonic')
            if len(recv):
                previous_ts = recv[-1]
                dates = pd.to_datetime(recv, unit='ns', utc=True).tz_convert(TZ).strftime('%Y%m%d')
                if not np.all(dates == date):
                    raise ValueError('Source contains another New York date')
            counts.update(table['source_action'].to_pylist())
            kinds = table['data_type'].to_numpy()
            unknown_trades += int(np.sum((kinds == 11) & (table['askbid_type'].to_numpy() == 0)))
            regular_rows += int(np.sum((recv >= session['open_ns']) & (recv < session['close_ns'])))
            writer.write_table(table)
            rows += len(table)
    if rows == 0:
        raise ValueError('No records; incomplete output retained')
    partial.rename(dest)
    manifest.update({
        'state': 'CONVERTED', 'schema': SCHEMA, 'processed_path': str(dest),
        'processed_bytes': dest.stat().st_size, 'processed_sha256': sha256(dest),
        'rows': rows, 'regular_session_rows': regular_rows, 'actions': dict(counts),
        'unknown_aggressor_trades': unknown_trades, 'session': session,
        'converted_at': datetime.now(timezone.utc).isoformat(),
        'converter_sha256': sha256(Path(__file__)),
        'semantics': {
            'data_type': 'T -> 11 (trade); all other records -> 12 (book observation)',
            'askbid_type': 'Trade A -> 1 seller, B -> 2 buyer, N -> 0 unknown; F is not a second trade',
            'clock': 'local_time = ts_recv in America/New_York, HHMMSSuuuuuu; exact ns retained',
            'prices': 'float64 USD, unadjusted; undefined prices are null, not zero',
            'issue_code': 'string ticker; instrument_id separately retained',
            'unavailable_columns': 'KRX-only indicators, cumulative and full-book totals are null',
            'row_order': 'original DBN order; idx breaks equal timestamp ties',
            'scope': 'Nasdaq venue only; regular-session filtering happens at load time',
        },
    })
    write_json(manifest_path, manifest)
    return manifest


def load_arrays(path: Path) -> tuple[dict[str, np.ndarray], Path]:
    """KRX-shaped arrays, US session and exact source order; no currency/fee conversion."""
    meta = pq.read_schema(path).metadata or {}
    if meta.get(META_KEY) != SCHEMA.encode():
        raise ValueError('Unsupported Databento Parquet schema')
    session = json.loads(meta[b'databento_us.session'])
    levels = [f'{side}{level}_{suffix}' for side in ('bid', 'ask')
              for suffix in ('price', 'quantity') for level in range(1, 11)]
    table = pq.read_table(path, columns=['data_type', 'idx', 'local_time', 'current_price',
        'trading_volume', 'askbid_type', 'ts_recv', 'source_flags', 'source_action', *levels],
        filters=[('ts_recv', '>=', session['open_ns']), ('ts_recv', '<', session['close_ns'])])
    return arrays_from_table(table, session, path)


def arrays_from_table(table: pa.Table, session: dict, path: Path):
    """Shared adapter for the original sample and lossless bulk Parquet."""
    col = lambda t, name, dtype=float: np.asarray(t[name].combine_chunks().to_numpy(zero_copy_only=False), dtype=dtype)
    flags = col(table, 'source_flags', np.uint8)
    quote_mask = ((col(table, 'data_type', int) == 12) & ((flags & 128) != 0)
                  & ((flags & 12) == 0) & ~np.isin(col(table, 'source_action', str), ['T', 'F']))
    quotes = table.filter(quote_mask)
    bid, ask = col(quotes, 'bid1_price'), col(quotes, 'ask1_price')
    quotes = quotes.filter(np.isfinite(bid) & np.isfinite(ask) & (bid > 0) & (ask > bid))
    if len(quotes) < 2:
        from .data import InsufficientQuoteData
        raise InsufficientQuoteData(f'Fewer than two usable US regular-session quotes: {path}')
    quote_idx = col(quotes, 'idx', np.int64)
    recv = col(quotes, 'ts_recv', np.int64)
    if np.any(quote_idx[1:] <= quote_idx[:-1]) or np.any(recv[1:] < recv[:-1]):
        raise ValueError('Nonmonotonic Databento rows')
    arrays = {f'{side}_{kind}': np.column_stack([
        col(quotes, f'{side}{level}_{suffix}') for level in range(1, 11)])
        for side in ('bid', 'ask') for kind, suffix in (('price', 'price'), ('qty', 'quantity'))}
    arrays['local_time'] = col(quotes, 'local_time', np.int64)
    arrays['time_s'] = (recv - session['day_start_ns']).astype(float) / 1e9
    # 장 여는 시각(자정 기준 초). 시계 feature 가 09:00 이 아니라 이 값을 뺀다
    arrays['session_open_s'] = float(session['open_ns'] - session['day_start_ns']) / 1e9
    trades = table.filter((col(table, 'data_type', int) == 11) & ((flags & 12) == 0))
    if len(trades):
        index = np.searchsorted(quote_idx, col(trades, 'idx', np.int64), side='left')
        side = col(trades, 'askbid_type', int)
        price, volume = col(trades, 'current_price'), col(trades, 'trading_volume')
        valid = ((index < len(quotes)) & np.isin(side, [1, 2]) & np.isfinite(price)
                 & (price > 0) & (volume > 0))
        index, side, price, volume = index[valid], side[valid], price[valid], volume[valid]
        arrays['trade_offsets'] = np.searchsorted(index, np.arange(len(quotes) + 1), side='left')
        arrays['trade_prices'], arrays['trade_volumes'], arrays['trade_sides'] = price, volume, side
        for name, code, extreme, reducer in [('buy', 2, -np.inf, np.maximum), ('sell', 1, np.inf, np.minimum)]:
            selected = side == code
            qty = np.zeros(len(quotes))
            px = np.full(len(quotes), extreme)
            np.add.at(qty, index[selected], volume[selected])
            reducer.at(px, index[selected], price[selected])
            arrays[f'{name}_volume'] = qty
            arrays['buy_max_price' if code == 2 else 'sell_min_price'] = np.where(np.isfinite(px), px, np.nan)
    return arrays, path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['download', 'convert', 'prepare'])
    parser.add_argument('--symbols', nargs='+', required=True)
    parser.add_argument('--date', required=True, help='New York trading date YYYYMMDD')
    parser.add_argument('--root', type=Path, default=ROOT)
    args = parser.parse_args()
    for folder in ('raw', 'processed', 'manifests'):
        (args.root / folder).mkdir(parents=True, exist_ok=True)
    key = None
    try:
        if args.command in ('download', 'prepare'):
            key = credentials(args.root)
        for symbol in args.symbols:
            if args.command in ('download', 'prepare'):
                print(download(symbol, args.date, args.root), flush=True)
            if args.command in ('convert', 'prepare'):
                m = convert(symbol, args.date, args.root)
                print(json.dumps({k: m[k] for k in ('state', 'processed_path', 'rows', 'processed_bytes')}), flush=True)
    except Exception as exc:
        message = str(exc).replace(key, '[REDACTED]') if key else str(exc)
        parser.exit(1, f'{type(exc).__name__}: {message}\n')


if __name__ == '__main__':
    main()
