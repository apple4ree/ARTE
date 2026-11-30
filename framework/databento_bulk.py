"""Lossless MBP-10 Parquet collection; remove DBN only after record-byte comparison.

Storage: processed/YYYYMMDD/bulk/<batch-id>/<source-name>.parquet.
All original integer fields and DBN metadata are retained. KRX columns are
derived only when framework.data.load(symbol, date, root=ROOT/'processed') runs.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import re
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from .databento_import import ROOT, DATASET, credentials, sha256, write_json

SCHEMA = 'mbp10_lossless.v1'
MONTH = 'month_20260815_20260915.json'
DISK_RESERVE = 250 * 1024**3


def now():
    return datetime.now(timezone.utc).isoformat()


def record_table(a):
    """Preserve every structured DBN field, including fixed-width byte fields."""
    arrays = []
    for name in a.dtype.names:
        values = np.ascontiguousarray(a[name])
        if values.dtype.kind == 'S':
            arrays.append(pa.Array.from_buffers(pa.binary(values.dtype.itemsize), len(a),
                                                [None, pa.py_buffer(values)]))
        else:
            arrays.append(pa.array(values))
    return pa.Table.from_arrays(arrays, names=list(a.dtype.names))


def verify_records(path, dtype, expected_rows, expected_digest):
    digest = hashlib.sha256()
    rows = 0
    for batch in pq.ParquetFile(path).iter_batches(batch_size=250_000):
        a = np.zeros(batch.num_rows, dtype=dtype)
        if batch.schema.names != list(dtype.names):
            raise ValueError('Parquet fields do not match DBN fields')
        for name in dtype.names:
            values = batch.column(batch.schema.get_field_index(name))
            if values.null_count:
                raise ValueError(f'Unexpected nulls in original field {name}')
            a[name] = values.to_pylist() if dtype[name].kind == 'S' else values.to_numpy()
        digest.update(a.tobytes())
        rows += len(a)
    if rows != expected_rows or digest.hexdigest() != expected_digest:
        raise ValueError('Parquet record bytes differ from decoded DBN')


def convert_file(raw, dest, manifest_path, *, delete_raw=False, root=ROOT, chunk_size=250_000):
    import databento as db
    raw, dest, manifest_path = map(Path, (raw, dest, manifest_path))
    previous = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    if dest.exists() and previous.get('state') in ('VERIFIED_RAW_RETAINED', 'VERIFIED_RAW_DELETED'):
        if sha256(dest) != previous['parquet_sha256']:
            raise ValueError(f'Existing Parquet checksum mismatch: {dest}')
        result = previous
    else:
        if dest.exists():
            raise FileExistsError(f'Unverified existing Parquet: {dest}')
        raw_digest = sha256(raw)
        store = db.DBNStore.from_file(raw)
        if str(store.metadata.dataset) != DATASET or str(store.metadata.schema) != 'mbp-10':
            raise ValueError('Expected XNAS.ITCH MBP-10')
        metadata_bytes = bytes(store.metadata)
        metadata = {
            b'databento_us.lossless_schema': SCHEMA.encode(),
            b'dbn.metadata.base64': base64.b64encode(metadata_bytes),
            b'dbn.raw_sha256': raw_digest.encode(),
            b'databento_us.currency': b'USD',
        }
        dest.parent.mkdir(parents=True, exist_ok=True)
        partial = dest.with_suffix('.parquet.part')
        rows, first_recv, last_recv = 0, None, None
        digest = hashlib.sha256()
        writer = None
        dtype = None
        try:
            for a in store.to_ndarray(count=chunk_size):
                if not len(a):
                    continue
                if dtype is None:
                    dtype = a.dtype
                    if dtype.itemsize != sum(dtype[n].itemsize for n in dtype.names):
                        raise ValueError('DBN has unrepresented padding')
                    metadata[b'dbn.numpy_dtype'] = json.dumps(dtype.descr).encode()
                if a.dtype != dtype:
                    raise ValueError('DBN record schema changed')
                recv = a['ts_recv']
                if np.any(recv[1:] < recv[:-1]) or (last_recv is not None and int(recv[0]) < last_recv):
                    raise ValueError('DBN receive timestamps are not ordered')
                if first_recv is None:
                    first_recv = int(recv[0])
                last_recv = int(recv[-1])
                digest.update(a.tobytes())
                table = record_table(a).replace_schema_metadata(metadata)
                if writer is None:
                    writer = pq.ParquetWriter(partial, table.schema, compression='zstd', compression_level=3)
                writer.write_table(table)
                rows += len(a)
        finally:
            if writer is not None:
                writer.close()
        if not rows:
            empty = store.to_ndarray(schema='mbp-10').reshape(-1)
            if len(empty):
                raise ValueError('Unexpected records after empty DBN iteration')
            dtype = empty.dtype
            metadata[b'dbn.numpy_dtype'] = json.dumps(dtype.descr).encode()
            pq.write_table(record_table(empty).replace_schema_metadata(metadata), partial, compression='zstd')
        verify_records(partial, dtype, rows, digest.hexdigest())
        if (pq.read_schema(partial).metadata or {}).get(b'dbn.metadata.base64') != base64.b64encode(metadata_bytes):
            raise ValueError('DBN metadata mismatch')
        result = {
            'state': 'VERIFIED_RAW_RETAINED', 'schema': SCHEMA,
            'raw_path': str(raw), 'raw_bytes': raw.stat().st_size, 'raw_sha256': raw_digest,
            'parquet_path': str(dest), 'parquet_bytes': partial.stat().st_size,
            'parquet_sha256': sha256(partial), 'rows': rows,
            'record_bytes_sha256': digest.hexdigest(), 'record_size': dtype.itemsize,
            'field_count': len(dtype.names), 'dtype': [list(f) for f in dtype.descr],
            'first_ts_recv': first_recv, 'last_ts_recv': last_recv,
            'dbn_metadata_base64': base64.b64encode(metadata_bytes).decode(),
            'symbol_mappings': json.loads(json.dumps(store.metadata.mappings, default=str)),
            'verified_at': now(), 'converter_sha256': sha256(Path(__file__)),
            'databento_version': db.__version__,
        }
        # Write the verification identity first, so a restart after rename is resumable.
        write_json(manifest_path, result)
        partial.replace(dest)
    if delete_raw and raw.exists():
        if not raw.resolve().is_relative_to((root / 'raw').resolve()):
            raise ValueError('Refusing to remove a file outside databento_us/raw')
        if sha256(raw) != result['raw_sha256']:
            raise ValueError('Raw file changed since verification')
        raw.unlink()
        result.update(state='VERIFIED_RAW_DELETED', raw_deleted_at=now())
        write_json(manifest_path, result)
    return result


def natural_key(value):
    return tuple(int(p) if p.isdigit() else p for p in re.split(r'(\d+)', str(value)))


def load_symbol(symbol, date, root):
    """Filter a symbol before deriving the existing framework's KRX-shaped arrays."""
    from .databento_import import convert_frame, arrays_from_table
    directory = Path(root) / date / 'bulk'
    completion = directory / 'complete.json'
    if not completion.is_file():
        raise FileNotFoundError(f'Bulk collection for {date} has not completed yet')
    complete = json.loads(completion.read_text())
    session = complete['session']
    if session is None:
        raise ValueError(f'{date} is not a Nasdaq trading day')
    paths = [directory / complete['job_id'] / name for name in complete['files']]
    if not paths:
        raise FileNotFoundError(f'No completed bulk Parquet for {date}')
    tables = []
    offset = 0
    for path in paths:
        manifest = Path(root).parent / 'manifests' / 'files' / path.parent.name / (path.stem + '.json')
        info = json.loads(manifest.read_text())
        ids = {int(m['symbol']) for m in info['symbol_mappings'].get(symbol, [])
               if str(m['start_date']) <= f'{date[:4]}-{date[4:6]}-{date[6:]}' < str(m['end_date'])}
        if not ids:
            continue
        table = pq.read_table(path, filters=[('instrument_id', 'in', sorted(ids)),
                              ('ts_recv', '>=', session['open_ns']), ('ts_recv', '<', session['close_ns'])])
        if not len(table):
            continue
        frame = table.to_pandas()
        converted = convert_frame(frame, symbol, offset)
        offset += len(converted)
        tables.append(converted)
    if not tables:
        raise FileNotFoundError(f'No regular-session records for {symbol}/{date}')
    return arrays_from_table(pa.concat_tables(tables), session, directory)


def collect(root=ROOT, manifest_name=MONTH, status_name='bulk_status.json'):
    import databento as db
    import fcntl
    root = Path(root)
    lock = (root / 'manifests' / 'bulk.lock').open('w')
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    month_path = root / 'manifests' / manifest_name
    month = json.loads(month_path.read_text())
    job_id = month['job']['id']
    client = db.Historical(credentials(root))
    status_path = root / 'manifests' / status_name
    status = dict(job_id=job_id, state='WAITING_FOR_BATCH', started_at=now(), completed_files=0,
                  rows=0, parquet_bytes=0, raw_bytes_removed=0)
    def status_update(**values):
        status.update(values, updated_at=now())
        write_json(status_path, status)
        print(json.dumps(status), flush=True)
    try:
        while True:
            jobs = client.batch.list_jobs(since=month['job']['ts_received'])
            job = next((j for j in jobs if j['id'] == job_id), None)
            if job is None:
                raise RuntimeError('Submitted batch is no longer listed')
            status_update(state='WAITING_FOR_BATCH', batch_state=job['state'], batch_progress=job.get('progress'))
            if job['state'] == 'done':
                month['job'] = job
                write_json(month_path, month)
                break
            if job['state'] not in ('queued', 'processing', 'received'):
                raise RuntimeError(f'Unexpected batch state: {job["state"]}')
            time.sleep(60)
        files = client.batch.list_files(job_id)
        entries = sorted([f for f in files if f['filename'].endswith('.dbn.zst')],
                         key=lambda f: natural_key(f['filename']))
        if not entries:
            raise RuntimeError('Batch contains no DBN files')
        month['files'] = [{k: v for k, v in f.items() if k not in ('urls', 'url')} for f in entries]
        write_json(month_path, month)
        write_json(root / 'processed' / '.databento_bulk.json', {'schema': SCHEMA, 'job_id': job_id})
        day_files = {}
        for file_index, entry in enumerate(entries):
            name = entry['filename']
            if Path(name).name != name:
                raise ValueError('Unexpected nested batch filename')
            match = re.search(r'(?<!\d)(20\d{6})(?!\d)', name)
            if not match:
                raise ValueError(f'No date in batch filename: {name}')
            day = match.group(1)
            stem = name.removesuffix('.dbn.zst')
            dest = root / 'processed' / day / 'bulk' / job_id / f'{stem}.parquet'
            manifest_path = root / 'manifests' / 'files' / job_id / f'{stem}.json'
            raw = root / 'raw' / job_id / name
            if shutil.disk_usage(root).free < DISK_RESERVE:
                raise RuntimeError('Less than 250 GiB free; collection paused without deleting unverified files')
            previous = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
            if not dest.exists() or previous.get('state') not in ('VERIFIED_RAW_RETAINED', 'VERIFIED_RAW_DELETED'):
                status_update(state='DOWNLOADING', current_file=name, total_files=len(entries))
                for attempt in range(3):
                    try:
                        paths = client.batch.download(job_id, output_dir=root / 'raw', filename_to_download=name)
                        if raw not in paths:
                            raise RuntimeError('Download returned an unexpected path')
                        if raw.stat().st_size != int(entry['size']) or 'sha256:' + sha256(raw) != entry['hash']:
                            raise ValueError('Downloaded DBN differs from the provider checksum; raw retained')
                        break
                    except Exception:
                        if attempt == 2:
                            raise
                        time.sleep(30)
            status_update(state='CONVERTING_AND_VERIFYING', current_file=name, total_files=len(entries))
            result = convert_file(raw, dest, manifest_path, delete_raw=True, root=root)
            day_files.setdefault(day, []).append(dest.name)
            status['completed_files'] += 1
            status['rows'] += result['rows']
            status['parquet_bytes'] += result['parquet_bytes']
            status['raw_bytes_removed'] += result['raw_bytes']
            status_update(state='FILE_COMPLETE')
            next_name = entries[file_index + 1]['filename'] if file_index + 1 < len(entries) else ''
            if day not in next_name:
                from .databento_import import session_info
                try:
                    session = session_info(day)
                except ValueError:
                    session = None
                write_json(root / 'processed' / day / 'bulk' / 'complete.json',
                           {'job_id': job_id, 'files': day_files[day], 'session': session})
        expected = month['job'].get('record_count')
        if expected is not None and status['rows'] != int(expected):
            raise ValueError(f'Batch record total mismatch: {status["rows"]} != {expected}')
        month.update(state='COMPLETE', completed_at=now(), summary=status.copy())
        write_json(month_path, month)
        status_update(state='COMPLETE')
    except Exception as exc:
        status_update(state='FAILED', error=f'{type(exc).__name__}: {str(exc).replace(credentials(root), "[REDACTED]")}')
        raise SystemExit(1) from None


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    collect(parser.parse_args().root)
