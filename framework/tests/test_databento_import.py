import json

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
import pytest

from framework import databento_import as dbi


def frame(times, actions, sides):
    rows = []
    for i, (time, action, side) in enumerate(zip(times, actions, sides)):
        row = dict(ts_recv=pd.Timestamp(time).value, ts_event=pd.Timestamp(time).value - 100,
                   instrument_id=123, publisher_id=2, action=action, side=side,
                   price=123_456_700_000, size=7, flags=128, sequence=i, depth=0)
        for level in range(10):
            row.update({f'bid_px_{level:02}': 123_450_000_000 - level * 10_000_000,
                        f'ask_px_{level:02}': 123_460_000_000 + level * 10_000_000,
                        f'bid_sz_{level:02}': 100, f'ask_sz_{level:02}': 200})
        rows.append(row)
    return pd.DataFrame(rows).set_index('ts_recv')


def test_columns_types_precision_and_unknown_side():
    f = frame(['2026-09-14T13:30:00.000000123Z'] * 4, ['A', 'T', 'T', 'F'], ['B', 'A', 'N', 'B'])
    f.loc[:, 'bid_px_09'] = dbi.UNDEF_PRICE
    t = dbi.convert_frame(f, 'AAPL', 100)
    assert t.column_names[:len(dbi.KRX_COLUMNS)] == dbi.KRX_COLUMNS
    assert t['issue_code'].to_pylist() == ['AAPL'] * 4
    assert t['data_type'].to_pylist() == [12, 11, 11, 12]
    assert t['trading_volume'].to_pylist() == [0, 7, 7, 0]
    assert t['askbid_type'].to_pylist() == [0, 1, 0, 0]
    assert t['current_price'][1].as_py() == pytest.approx(123.4567)
    assert t['bid10_price'].null_count == 4
    assert t['total_bid_quantity'].null_count == 4  # Not a fabricated full-book total.
    assert t['transaction_power'].null_count == 4
    assert t['local_time'].to_pylist() == [93000000000] * 4
    assert t['ts_recv'][0].as_py() % 1000 == 123
    assert t['idx'].to_pylist() == [100, 101, 102, 103]


def test_dst_early_close_and_holiday():
    winter = dbi.session_info('20260105')
    summer = dbi.session_info('20260914')
    short = dbi.session_info('20261127')
    assert pd.Timestamp(winter['open_ns'], tz='UTC').hour == 14
    assert pd.Timestamp(summer['open_ns'], tz='UTC').hour == 13
    assert pd.Timestamp(short['close_ns'], tz='UTC').tz_convert(dbi.TZ).hour == 13
    with pytest.raises(ValueError, match='not a Nasdaq trading day'):
        dbi.session_info('20260703')


def test_framework_loader_uses_us_session_and_original_event_order(tmp_path):
    from framework import data
    times = ['2026-09-14T13:29:59Z', '2026-09-14T13:30:00.000000100Z',
             '2026-09-14T13:30:00.000000100Z', '2026-09-14T13:30:00.000000200Z',
             '2026-09-14T13:30:00.000000300Z', '2026-09-14T19:30:00Z',
             '2026-09-14T20:00:00Z']
    f = frame(times, ['A', 'A', 'T', 'F', 'A', 'A', 'A'], ['B', 'B', 'A', 'B', 'B', 'B', 'B'])
    t = dbi.convert_frame(f, 'AAPL', 0)
    t = t.replace_schema_metadata({dbi.META_KEY: dbi.SCHEMA.encode(),
        b'databento_us.session': json.dumps(dbi.session_info('20260914')).encode()})
    path = tmp_path / '20260914' / 'AAPL_XNAS_20260914.parquet'
    path.parent.mkdir()
    pq.write_table(t, path)
    arrays, loaded_path = data.load('AAPL', '20260914', tmp_path, cache_root=None)
    assert loaded_path == path
    assert arrays['bid_price'].shape == (3, 10)
    assert arrays['local_time'][-1] == 153000000000  # KRX's 15:20 cutoff must not apply.
    assert arrays['time_s'][1] > arrays['time_s'][0]
    assert arrays['sell_volume'].tolist() == [0, 7, 0]  # Never assigned to earlier quote with same clock.
    assert arrays['trade_volumes'].tolist() == [7]  # Fill event is not counted twice.
    assert arrays['trade_offsets'].tolist() == [0, 0, 1, 1]


def test_convert_raw_reuses_verified_output(tmp_path):
    # SDK-generated DBN file exercises decoding and streaming across chunk boundaries.
    import databento as db
    import databento_dbn as dbn
    from datetime import date
    from types import SimpleNamespace
    session = dbi.session_info('20260914')
    levels = [dbn.BidAskPair(bid_px=100_000_000_000-i*10_000_000,
                            ask_px=100_010_000_000+i*10_000_000,
                            bid_sz=10, ask_sz=20, bid_ct=1, ask_ct=1) for i in range(10)]
    records = [dbn.MBP10Msg(publisher_id=2, instrument_id=123, ts_event=session['open_ns']+i,
                           ts_recv=session['open_ns']+i, action=dbn.Action.TRADE if i == 1 else dbn.Action.ADD,
                           side=dbn.Side.ASK, price=100_000_000_000, size=2, depth=0,
                           flags=128, ts_in_delta=0, sequence=i, levels=levels) for i in range(3)]
    metadata = dbn.Metadata(dataset=dbi.DATASET, schema=dbn.Schema.MBP_10, start=session['open_ns'],
                            stype_in=dbn.SType.RAW_SYMBOL, stype_out=dbn.SType.INSTRUMENT_ID,
                            mappings=[SimpleNamespace(raw_symbol='AAPL', intervals=[SimpleNamespace(
                                start_date=date(2026,9,14), end_date=date(2026,9,15), symbol='123')])])
    raw = tmp_path / 'raw' / dbi.DATASET / 'mbp-10' / '20260914' / 'AAPL.dbn.zst'
    raw.parent.mkdir(parents=True)
    store = db.DBNStore.from_bytes(bytes(metadata) + b''.join(bytes(r) for r in records))
    store.to_file(raw, compression='zstd')
    manifest_path = tmp_path / 'manifests' / 'AAPL_20260914.json'
    dbi.write_json(manifest_path, {'raw_sha256': dbi.sha256(raw), 'raw_path': str(raw)})
    result = dbi.convert('AAPL', '20260914', tmp_path, chunk_size=1)
    assert result['rows'] == 3
    assert result['actions'] == {'A': 2, 'T': 1}
    assert dbi.convert('AAPL', '20260914', tmp_path) == result
    converted = pq.read_table(result['processed_path'])
    assert converted['idx'].to_pylist() == [0, 1, 2]


def test_download_refuses_additional_cost(tmp_path, monkeypatch):
    import databento as db
    class Metadata:
        def get_cost(self, **kwargs):
            return 1.0
    class Client:
        metadata = Metadata()
        @property
        def timeseries(self):
            raise AssertionError('Paid download must not start')
    monkeypatch.setenv('DATABENTO_API_KEY', 'test')
    monkeypatch.setattr(db, 'Historical', lambda *a: Client())
    with pytest.raises(RuntimeError, match='additional cost'):
        dbi.download('AAPL', '20260914', tmp_path)
