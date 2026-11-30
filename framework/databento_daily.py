"""Daily batch requests for the previously authorized month; consume ready days first."""
import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from .databento_import import ROOT, credentials, write_json
from .databento_bulk import collect, now, MONTH

PLAN = 'daily_20260815_20260915.json'
STATUS = 'daily_status.json'


def submit(root=ROOT):
    import databento as db
    path = root/'manifests'/PLAN
    old = json.loads((root/'manifests'/MONTH).read_text())
    client = db.Historical(credentials(root))
    if not path.exists():
        request = old['request']
        start = datetime.fromisoformat(request['start'].replace('Z','+00:00'))
        end = datetime.fromisoformat(request['end'].replace('Z','+00:00'))
        days = []
        while start < end:
            stop = min(start + timedelta(days=1), end)
            days.append({**request, 'start':start.isoformat(), 'end':stop.isoformat()})
            start = stop
        def check(request):
            c = db.Historical(credentials(root))
            cost = float(c.metadata.get_cost(**request))
            if cost != 0:
                raise ValueError(f'Nonzero additional cost for {request["start"]}: ${cost}')
            count = int(c.metadata.get_record_count(**request))
            return {'date':request['start'][:10].replace('-',''), 'request':request,
                    'quoted_cost_usd':cost, 'expected_rows':count,
                    'state':'PLANNED' if count else 'EMPTY_NO_REQUEST'}
        with ThreadPoolExecutor(max_workers=4) as pool:
            entries = list(pool.map(check, days))
        plan = {'state':'SUBMITTING','created_at':now(),'original_request':request,
                'superseded_job_id':old['job']['id'],'days':entries,
                'expected_rows':sum(e['expected_rows'] for e in entries)}
        write_json(path, plan)
    plan = json.loads(path.read_text())
    # Adopt a matching request on restart rather than submitting it twice.
    existing = client.batch.list_jobs(since=plan['created_at'])
    def same(job, req):
        return (all(job.get(k)==req[k] for k in ('dataset','schema','symbols'))
                and job['start'][:19]==req['start'][:19]
                and job['end'][:19]==req['end'][:19]
                and job.get('limit') is None and job.get('encoding')=='dbn')
    for entry in plan['days']:
        if entry['state']=='EMPTY_NO_REQUEST' or entry.get('job'):
            continue
        matches = [j for j in existing if same(j,entry['request'])]
        if len(matches)>1:
            raise ValueError(f'Multiple matching daily jobs: {entry["date"]}')
        if matches:
            job=matches[0]
        else:
            cost=float(client.metadata.get_cost(**entry['request']))
            if cost != 0:
                raise ValueError(f'Additional daily cost changed to ${cost}; not submitted')
            entry['state']='SUBMITTING'
            write_json(path,plan)
            job=client.batch.submit_job(**entry['request'],encoding='dbn',compression='zstd',
                                       split_duration='day',split_size=10_000_000_000)
        entry.update(state='SUBMITTED',job=job)
        write_json(root/'manifests/daily'/f'{entry["date"]}.json',
                   {'state':'SUBMITTED','job':job,'request':entry['request'],
                    'quoted_cost_usd':entry['quoted_cost_usd'],'expected_rows':entry['expected_rows']})
        write_json(path,plan)
        print(json.dumps({'date':entry['date'],'id':job['id'],'state':job['state'],
                          'cost_usd':job.get('cost_usd'),'expected_rows':entry['expected_rows']}),flush=True)
    plan.update(state='SUBMITTED',submitted_at=now())
    write_json(path,plan)
    old.update(state='SUPERSEDED_BY_DAILY_BATCHES',daily_plan=str(path),
               remote_download_disabled=True,provider_cancellation='Not available in portal or installed official SDK')
    write_json(root/'manifests'/MONTH,old)
    print('Daily jobs submitted:',sum(bool(e.get('job')) for e in plan['days']),flush=True)


def run(root=ROOT):
    import databento as db
    import fcntl
    lock=(root/'manifests/daily.lock').open('w')
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    client=db.Historical(credentials(root))
    plan=json.loads((root/'manifests'/PLAN).read_text())
    if plan['state'] not in ('SUBMITTED','COMPLETE'):
        raise ValueError('Finish submitting daily requests before starting the collector')
    entries=[e for e in plan['days'] if e.get('job')]
    status={'state':'WAITING_FOR_DAILY_BATCHES','started_at':now(),'total_days':len(entries)}
    def update(**values):
        status.update(values,updated_at=now())
        write_json(root/'manifests'/STATUS,status)
        print(json.dumps(status),flush=True)
    try:
        while True:
            completed=[]
            summaries=[]
            for e in entries:
                m=json.loads((root/'manifests/daily'/f'{e["date"]}.json').read_text())
                if m.get('state')=='COMPLETE':
                    if m['summary']['rows']!=e['expected_rows']:
                        raise ValueError(f'Daily count mismatch: {e["date"]}')
                    completed.append(e['date']); summaries.append(m['summary'])
            totals={k:sum(s.get(k,0) for s in summaries) for k in
                    ('rows','completed_files','parquet_bytes','raw_bytes_removed')}
            update(completed_days=completed,completed_day_count=len(completed),**totals)
            if len(completed)==len(entries):
                if totals['rows']!=plan['expected_rows']:
                    raise ValueError('Full period record total mismatch')
                plan.update(state='COMPLETE',completed_at=now(),summary=status.copy())
                write_json(root/'manifests'/PLAN,plan)
                update(state='COMPLETE',current_day=None)
                return
            jobs={j['id']:j for j in client.batch.list_jobs(since=plan['created_at'])}
            pending=[e for e in entries if e['date'] not in completed]
            batch_states={e['date']:{'state':jobs.get(e['job']['id'],{}).get('state','unknown'),
                                     'progress':jobs.get(e['job']['id'],{}).get('progress')}
                          for e in pending}
            ready=next((e for e in pending if batch_states[e['date']]['state']=='done'),None)
            if ready:
                day=ready['date']
                update(state='COLLECTING_DAY',current_day=day,batch_states=batch_states,
                       current_status_path=str(root/'manifests/daily'/f'{day}_status.json'))
                collect(root,manifest_name=f'daily/{day}.json',status_name=f'daily/{day}_status.json')
            else:
                update(state='WAITING_FOR_DAILY_BATCHES',current_day=None,batch_states=batch_states)
                time.sleep(60)
    except (Exception,SystemExit) as exc:
        update(state='FAILED',error=f'{type(exc).__name__}: {str(exc).replace(credentials(root),"[REDACTED]")}')
        raise SystemExit(1) from None


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('command',choices=['submit','run'])
    args=p.parse_args()
    try:
        (submit if args.command=='submit' else run)()
    except Exception as exc:
        print(f'{type(exc).__name__}: {str(exc).replace(credentials(ROOT),"[REDACTED]")}',flush=True)
        raise SystemExit(1) from None
