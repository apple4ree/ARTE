import json
from types import SimpleNamespace

import pytest

from framework import databento_daily as daily
from framework.databento_import import write_json


def test_submit_skips_empty_days_and_does_not_duplicate(tmp_path,monkeypatch):
    import databento as db
    request=dict(dataset='XNAS.ITCH',schema='mbp-10',symbols='ALL_SYMBOLS',
                 start='2026-08-15T00:00:00Z',end='2026-08-18T00:00:00Z')
    write_json(tmp_path/'manifests'/daily.MONTH,{'request':request,'job':{'id':'old'}})
    submitted=[]
    class Batch:
        def list_jobs(self,**kwargs): return []
        def submit_job(self,**kwargs):
            submitted.append(kwargs)
            return {**kwargs,'id':'new','state':'queued','cost_usd':0,'ts_received':'2026-09-15T00:00:00Z'}
    metadata=SimpleNamespace(get_cost=lambda **kw:0,
                             get_record_count=lambda **kw:5 if kw['start'].startswith('2026-08-17') else 0)
    monkeypatch.setattr(db,'Historical',lambda key:SimpleNamespace(batch=Batch(),metadata=metadata))
    monkeypatch.setattr(daily,'credentials',lambda root:'test')
    daily.submit(tmp_path)
    daily.submit(tmp_path)
    plan=json.loads((tmp_path/'manifests'/daily.PLAN).read_text())
    assert len(submitted)==1 and plan['expected_rows']==5
    assert sum(e['state']=='EMPTY_NO_REQUEST' for e in plan['days'])==2


def test_ready_later_day_is_consumed_before_queued_earlier_day(tmp_path,monkeypatch):
    import databento as db
    days=[{'date':day,'expected_rows':3,'job':{'id':day}} for day in ('20260817','20260818')]
    plan={'state':'SUBMITTED','days':days,'expected_rows':6,'created_at':'2026-09-15T00:00:00Z'}
    write_json(tmp_path/'manifests'/daily.PLAN,plan)
    for e in days:
        write_json(tmp_path/'manifests/daily'/f'{e["date"]}.json',{'state':'SUBMITTED'})
    order=[]
    class Batch:
        def list_jobs(self,**kwargs):
            return [{'id':e['date'],'state':'done' if order or e['date']=='20260818' else 'queued'} for e in days]
    def collect(root,manifest_name,status_name):
        order.append(manifest_name.split('/')[-1].split('.')[0])
        write_json(root/'manifests'/manifest_name,{'state':'COMPLETE','summary':{
            'rows':3,'completed_files':1,'parquet_bytes':100,'raw_bytes_removed':80}})
    monkeypatch.setattr(db,'Historical',lambda key:SimpleNamespace(batch=Batch()))
    monkeypatch.setattr(daily,'credentials',lambda root:'test')
    monkeypatch.setattr(daily,'collect',collect)
    daily.run(tmp_path)
    status=json.loads((tmp_path/'manifests'/daily.STATUS).read_text())
    assert order==['20260818','20260817']
    assert status['state']=='COMPLETE' and status['rows']==6 and status['completed_day_count']==2
