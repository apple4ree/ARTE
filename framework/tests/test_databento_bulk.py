import json
from datetime import date
from types import SimpleNamespace

import numpy as np
import pyarrow.parquet as pq
import pytest

from framework import databento_bulk as bulk
from framework import databento_import as dbi


def make_raw(root):
    import databento as db
    import databento_dbn as dbn
    start = dbi.session_info('20260914')['open_ns']
    levels = [dbn.BidAskPair(bid_px=100_000_000_001-i*10_000_000,
                            ask_px=100_010_000_001+i*10_000_000,
                            bid_sz=10, ask_sz=20, bid_ct=i+1, ask_ct=i+2) for i in range(10)]
    records = [dbn.MBP10Msg(publisher_id=2, instrument_id=123, ts_event=start+i,
                           ts_recv=start+i, action=dbn.Action.TRADE if i == 1 else dbn.Action.ADD,
                           side=dbn.Side.ASK, price=100_000_000_001, size=2, depth=0,
                           flags=128, ts_in_delta=-7, sequence=i, levels=levels) for i in range(3)]
    metadata = dbn.Metadata(dataset=dbi.DATASET, schema=dbn.Schema.MBP_10, start=start,
                           stype_in=dbn.SType.RAW_SYMBOL, stype_out=dbn.SType.INSTRUMENT_ID,
                           mappings=[SimpleNamespace(raw_symbol='AAPL', intervals=[SimpleNamespace(
                               start_date=date(2026,9,14), end_date=date(2026,9,15), symbol='123')])])
    raw = root / 'raw' / 'sample.dbn.zst'
    raw.parent.mkdir(parents=True)
    db.DBNStore.from_bytes(bytes(metadata) + b''.join(bytes(r) for r in records)).to_file(raw, compression='zstd')
    return raw


def test_lossless_delete_and_framework_load(tmp_path):
    from framework import data
    raw = make_raw(tmp_path)
    dest = tmp_path/'processed/20260914/bulk/test/sample.parquet'
    manifest = tmp_path/'manifests/files/test/sample.json'
    result = bulk.convert_file(raw, dest, manifest, delete_raw=True, root=tmp_path, chunk_size=1)
    assert not raw.exists()
    assert result['rows'] == 3 and result['field_count'] == 74
    table = pq.read_table(dest)
    assert table['price'].to_pylist() == [100_000_000_001]*3
    assert table['bid_ct_09'].to_pylist() == [10]*3
    assert table['ts_in_delta'].to_pylist() == [-7]*3
    assert bulk.convert_file(raw, dest, manifest, delete_raw=True, root=tmp_path) == result
    dbi.write_json(tmp_path/'processed/.databento_bulk.json', {'schema':bulk.SCHEMA})
    dbi.write_json(tmp_path/'processed/20260914/bulk/complete.json',
                   {'job_id':'test','files':['sample.parquet'],'session':dbi.session_info('20260914')})
    arrays, _ = data.load('AAPL','20260914',tmp_path/'processed',cache_root=None)
    assert arrays['bid_price'].shape == (2,10)
    assert arrays['trade_volumes'].tolist() == [2]
    assert arrays['sell_volume'].tolist() == [0,2]


def test_failed_verification_retains_raw(tmp_path, monkeypatch):
    raw = make_raw(tmp_path)
    def fail(*args):
        raise ValueError('comparison failed')
    monkeypatch.setattr(bulk,'verify_records',fail)
    dest=tmp_path/'processed/sample.parquet'
    with pytest.raises(ValueError,match='comparison failed'):
        bulk.convert_file(raw,dest,tmp_path/'manifests/sample.json',delete_raw=True,root=tmp_path)
    assert raw.exists() and not dest.exists()


def test_corrupted_parquet_cannot_trigger_raw_removal(tmp_path):
    raw = make_raw(tmp_path)
    dest=tmp_path/'processed/sample.parquet'
    manifest=tmp_path/'manifests/sample.json'
    bulk.convert_file(raw,dest,manifest,root=tmp_path)
    with dest.open('ab') as stream:
        stream.write(b'corrupted')
    with pytest.raises(ValueError,match='checksum mismatch'):
        bulk.convert_file(raw,dest,manifest,delete_raw=True,root=tmp_path)
    assert raw.exists()


def test_empty_dbn_preserves_metadata(tmp_path):
    import databento as db
    raw=make_raw(tmp_path)
    metadata=db.DBNStore.from_file(raw).metadata
    empty=tmp_path/'raw/empty.dbn.zst'
    db.DBNStore.from_bytes(bytes(metadata)).to_file(empty,compression='zstd')
    dest=tmp_path/'processed/empty.parquet'
    result=bulk.convert_file(empty,dest,tmp_path/'manifests/empty.json',delete_raw=True,root=tmp_path)
    assert result['rows']==0 and result['field_count']==74
    assert not empty.exists() and pq.read_table(dest).num_rows==0


def test_batch_worker_download_convert_delete_and_complete(tmp_path,monkeypatch):
    import databento as db
    import shutil
    source=make_raw(tmp_path/'fixture')
    root=tmp_path/'collection'
    filename='xnas-itch-20260914.mbp-10.00000.dbn.zst'
    job={'id':'test','state':'done','record_count':3,'ts_received':'2026-09-15T00:00:00Z'}
    entry={'filename':filename,'size':source.stat().st_size,'hash':'sha256:'+dbi.sha256(source)}
    class Batch:
        def list_jobs(self,**kwargs): return [job]
        def list_files(self,*args): return [entry]
        def download(self,job_id,output_dir,filename_to_download):
            dest=output_dir/job_id/filename_to_download
            dest.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(source,dest)
            return [dest]
    monkeypatch.setattr(db,'Historical',lambda key: SimpleNamespace(batch=Batch()))
    monkeypatch.setattr(bulk,'credentials',lambda root:'test')
    monkeypatch.setattr(bulk,'DISK_RESERVE',0)
    dbi.write_json(root/'manifests'/bulk.MONTH,{'job':job,'request':{},'quoted_cost_usd':0})
    bulk.collect(root)
    status=json.loads((root/'manifests/bulk_status.json').read_text())
    assert status['state']=='COMPLETE' and status['rows']==3
    assert not (root/'raw/test'/filename).exists()
    from framework import data
    arrays,_=data.load('AAPL','20260914',root/'processed',cache_root=None)
    assert arrays['bid_price'].shape==(2,10)
