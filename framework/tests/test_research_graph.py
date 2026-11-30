import json
from pathlib import Path
import numpy as np
import pandas as pd
import pytest
from framework import research_graph as G
from framework.agents import journal, book_episodes as B, retrieval as R
from framework.tests.test_retrieval import CATALOG


def test_graph_links_outputs_retrieval_features_evaluations_and_rebuild(tmp_path):
    with journal.scope(tmp_path):
        call = journal.record('agent_started', role='generation')
        journal.record('tool_completed', call_id=call, tool='get_research_document', arguments={}, document_ids=['feature:book_imbalance'])
        journal.record('agent_completed', call_id=call, invocation={'elapsed_seconds': 2})
        journal.record('strategy_recorded', strategy_id='S', strategy={'strategy_id':'S','title':'original'}, features=['book_imbalance'], call_ids=[call])
        journal.record('evaluation_recorded', strategy_id='S', stage='06_final', state='DONE', metrics={'pnl':1}, summary_path='06_final/S/summary.json')
    before = G.query(tmp_path)
    relations = {edge['relation'] for edge in before['edges']}
    assert {'retrieved','produced','uses_feature','evaluated_by'} <= relations
    strategy = next(n for n in before['nodes'] if n['kind']=='strategy')
    assert strategy['data']['title']=='original'
    assert all(edge['evidence_event'] for edge in before['edges'])
    G.rebuild(tmp_path)
    assert G.query(tmp_path)==before
    assert G.monitor(tmp_path)['unfinished_call_ids']==[]
    assert (tmp_path/'research_graph.json').exists()


def test_graph_monitor_reports_incomplete_without_claiming_liveness(tmp_path):
    with journal.scope(tmp_path):
        call = journal.record('agent_started',role='test')
        for _ in range(2):
            journal.record('tool_completed',call_id=call,tool='search',arguments={'q':'x'})
    result = G.monitor(tmp_path)
    assert result['unfinished_call_ids']==[call]
    assert result['repeated_tool_requests']==1
    assert 'not proof' in result['boundary']


def test_run_failure_exports_graph(tmp_path):
    @journal.record_run
    def task(output):
        raise ValueError('interrupted')
    with pytest.raises(ValueError):
        task(tmp_path)
    assert (tmp_path/'research_graph.json').is_file()
    assert G.monitor(tmp_path)['event_counts']['run_failed']==1


def fixture_book(monkeypatch,tmp_path):
    source=tmp_path/'source.parquet'
    source.write_bytes(b'source-identity')
    n=101
    arrays={'time_s': np.arange(n,dtype=float),
            'bid_price':np.full((n,10),100.), 'ask_price':np.full((n,10),101.),
            'bid_qty':np.tile(np.arange(1,n+1)[:,None],(1,10)).astype(float),
            'ask_qty':np.ones((n,10)), 'buy_volume':np.ones(n)}
    monkeypatch.setattr(B.tickdata,'load',lambda *args:(arrays,source))
    frame=pd.DataFrame([{'symbol':'001','date':'20260101','entry_tick':50,'status':'FILLED','net_bps':-1},
                        {'symbol':'001','date':'20260102','entry_tick':75,'status':'FILLED','net_bps':10}])
    access=B.access(frame,strategy_id='S',ledger_path=tmp_path/'02_discovery/ledger.parquet',tick_root=tmp_path,allowed_dates=['20260101'])
    return access,arrays


def test_episode_temporal_bounds_full_depth_missing_volume_and_allowed_dates(monkeypatch,tmp_path):
    access,arrays=fixture_book(monkeypatch,tmp_path)
    assert len(access['episodes'])==1
    value=B.observe(access,access['episodes'][0]['episode_id'])
    assert value['source']['start_tick']==20 and value['source']['end_tick']==50
    assert max(p['tick'] for p in value['points'])==50
    assert len(value['points'][0]['bid_qty_5'])==5
    assert sum(w['quotes'] for w in value['windows'])==31
    assert 'sell_volume' not in value['descriptors']
    # Changing the future must not change pre-decision evidence.
    arrays['bid_qty'][51:]=999999
    assert B.observe(access,access['episodes'][0]['episode_id'])==value
    assert B.find(access,imbalance_direction='increasing',outcome='nonpositive')['total']==1
    with pytest.raises(ValueError):
        B.observe(access,'not_allowed')


def test_episode_graph_and_shared_mcp_http_dispatch(monkeypatch,tmp_path):
    access,_=fixture_book(monkeypatch,tmp_path)
    manifest=R.access_manifest(CATALOG)
    manifest['book_access']=access
    index=R.ResearchIndex(manifest)
    found=R.dispatch(index,'find_book_episodes',{'outcome':'nonpositive'})
    episode=R.dispatch(index,'get_book_episode',{'episode_id':found['results'][0]['episode_id']})
    with journal.scope(tmp_path):
        call=journal.record('agent_started',role='refinement')
        journal.record('tool_completed',call_id=call,tool='get_book_episode',book_episode=episode)
    graph=G.query(tmp_path)
    assert len([n for n in graph['nodes'] if n['kind']=='book_window'])==4
    assert len([e for e in graph['edges'] if e['relation']=='precedes'])==3
    assert any(e['relation']=='observed' for e in graph['edges'])


def test_episode_rejects_missing_or_negative_depth(monkeypatch,tmp_path):
    access,arrays=fixture_book(monkeypatch,tmp_path)
    arrays['bid_qty'][25,0]=np.nan
    with pytest.raises(ValueError,match='잔량'):
        B.observe(access,access['episodes'][0]['episode_id'])
    arrays['bid_qty'][25,0]=-1
    with pytest.raises(ValueError,match='잔량'):
        B.observe(access,access['episodes'][0]['episode_id'])


def test_episode_selection_deduplicates_and_obeys_limit(tmp_path):
    row={'symbol':'001','date':'20260101','entry_tick':50,'status':'FILLED','net_bps':-1}
    frame=pd.DataFrame([row,row,{**row,'entry_tick':60,'net_bps':1}])
    access=B.access(frame,strategy_id='S',ledger_path=tmp_path/'ledger.parquet',tick_root=tmp_path,allowed_dates=['20260101'],limit=1)
    assert len(access['episodes'])==1
    assert len({r['episode_id'] for r in access['episodes']})==len(access['episodes'])
    access=B.access(frame,strategy_id='S',ledger_path=tmp_path/'ledger.parquet',tick_root=tmp_path,allowed_dates=['20260101'])
    assert len({r['episode_id'] for r in access['episodes']})==len(access['episodes'])


def test_evaluation_relative_path_connects_the_same_saved_artifact(tmp_path):
    path=tmp_path/'05_validation/units/S/summary.json'
    path.parent.mkdir(parents=True)
    path.write_text('{}')
    with journal.scope(tmp_path):
        journal.artifact_saved(path)
        journal.record('evaluation_recorded',strategy_id='S',stage='05_validation',summary_path='05_validation/units/S/summary.json')
    graph=G.query(tmp_path)
    referenced={e['target'] for e in graph['edges'] if e['relation']=='backed_by'}
    saved={e['target'] for e in graph['edges'] if e['relation']=='has_artifact'}
    assert referenced==saved
    assert len([n for n in graph['nodes'] if n['kind']=='artifact'])==1
    assert next(n for n in graph['nodes'] if n['kind']=='artifact')['data'].get('reference_only') is False


def test_concurrent_journal_keeps_every_event_and_graph_reference(tmp_path):
    import subprocess
    import sys
    code='''import sys
from pathlib import Path
from framework.agents import journal
with journal.scope(Path(sys.argv[1])):
    for i in range(12):
        journal.record('concurrency_probe',worker=sys.argv[2],sequence=i)
'''
    processes=[subprocess.Popen([sys.executable,'-c',code,str(tmp_path),str(i)],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True) for i in range(4)]
    for proc in processes:
        out,err=proc.communicate(timeout=30)
        assert proc.returncode==0,(out,err)
    events=[json.loads(line) for line in (tmp_path/'trajectory.jsonl').read_text().splitlines()]
    assert len(events)==48 and len({row['id'] for row in events})==48
    graph=G.query(tmp_path)
    assert len([n for n in graph['nodes'] if n['kind']=='event'])==48
    before=graph
    G.rebuild(tmp_path)
    assert G.query(tmp_path)==before


def test_graph_ingest_is_idempotent_during_concurrent_replay(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    G.connect(tmp_path).close()
    event={'id':'same-event','at':'2026-01-01T00:00:00Z','event':'stage','state':'TEST'}
    barrier=Barrier(12)
    def replay(_):
        barrier.wait(timeout=10)
        G.ingest(tmp_path,event)
    with ThreadPoolExecutor(max_workers=12) as pool:
        list(pool.map(replay,range(12)))
    graph=G.query(tmp_path)
    assert len([n for n in graph['nodes'] if n['kind']=='event'])==1


def test_failed_ingest_rolls_back_deduplication_claim(tmp_path):
    event={'id':'retry-event','at':'2026-01-01T00:00:00Z','event':'evaluation_recorded','strategy_id':'S'}
    with pytest.raises(KeyError):
        G.ingest(tmp_path,event)
    assert G.query(tmp_path)['nodes']==[]
    G.ingest(tmp_path,{**event,'stage':'05_validation'})
    assert any(n['kind']=='evaluation' for n in G.query(tmp_path)['nodes'])


def test_live_graph_query_is_one_consistent_snapshot(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    G.connect(tmp_path).close()
    started=Event()
    def writer():
        started.set()
        for i in range(150):
            G.ingest(tmp_path,{'id':f'live-{i}','event':'stage','at':'2026-01-01','state':'TEST'})
    with ThreadPoolExecutor(max_workers=1) as pool:
        future=pool.submit(writer)
        started.wait(timeout=10)
        for _ in range(200):
            graph=G.query(tmp_path)
            ids={node['id'] for node in graph['nodes']}
            missing=[edge for edge in graph['edges'] if edge['source'] not in ids or edge['target'] not in ids]
            assert not missing, {'nodes':len(ids),'edges':len(graph['edges']),'dangling':missing[:3]}
        future.result(timeout=30)


def test_book_search_invalid_limit_explains_the_parameter_and_valid_range(monkeypatch,tmp_path):
    access,_=fixture_book(monkeypatch,tmp_path)
    with pytest.raises(ValueError,match=r'limit.*1.*8.*10'):
        B.find(access,limit=10)


def test_partial_book_query_errors_are_preserved_in_tool_log(monkeypatch,tmp_path,capsys):
    import io
    access,_=fixture_book(monkeypatch,tmp_path)
    access['episodes'].append({**access['episodes'][0],'episode_id':'insufficient','anchor_tick':0})
    manifest=R.access_manifest(CATALOG)
    manifest['book_access']=access
    request={'id':1,'method':'tools/call','params':{'name':'find_book_episodes','arguments':{'limit':5}}}
    monkeypatch.setattr(R.sys,'stdin',io.StringIO(json.dumps(request)+'\n'))
    log=tmp_path/'tool_calls.jsonl'
    R.serve(manifest,call_log=log)
    response=json.loads(capsys.readouterr().out)['result']['structuredContent']
    assert len(response['results'])==1 and len(response['errors'])==1
    record=json.loads(log.read_text())
    assert record['partial_errors']==response['errors']


def test_book_search_public_id_is_accepted_by_detail_lookup(monkeypatch,tmp_path):
    access,_=fixture_book(monkeypatch,tmp_path)
    found=B.find(access)['results'][0]
    observed=B.observe(access,found['id'])
    assert observed['episode_id']==found['episode_id']
    assert observed['id']==found['id']
    assert observed==B.observe(access,found['episode_id'])
    with pytest.raises(ValueError):
        B.observe(access,'book_episode:not_allowed')


def test_book_similarity_uses_observed_shapes_not_outcome_or_missing_windows(monkeypatch):
    def observed(identity, imbalance, spread, pnl):
        return {'episode_id':identity,'symbol':'s','date':'20260101','lookback_seconds':30.,
            'diagnostic_outcome':{'net_bps':pnl},'descriptors':{'imbalance_change':imbalance[-1]-imbalance[0]},
            'windows':[{'quotes':1,'mean_depth_imbalance_5':a,'mean_spread_bps':b} for a,b in zip(imbalance,spread)]}
    rows={'reference':observed('reference',[0,.1,.2,.3],[2,2.2,2.4,2.6],100),
          'far':observed('far',[0,-.1,-.2,-.3],[2,2,2,2],999),
          'near':observed('near',[.4,.5,.6,.7],[4,4.4,4.8,5.2],-999),
          'missing':observed('missing',[0,0,0,0],[2,2,2,2],5)}
    for window in rows['missing']['windows']:window['quotes']=0
    monkeypatch.setattr(B,'observe',lambda access,identity:rows[identity.removeprefix('book_episode:')])
    access={'episodes':[rows[k] for k in ('far','near','reference','missing')]}
    result=B.find(access,reference_episode_id='book_episode:reference')
    assert [r['episode_id'] for r in result['results']]==['near','far']
    assert result['results'][0]['similarity']['distance']==pytest.approx(0,abs=1e-10)
    assert len(result['errors'])==1 and result['errors'][0]['episode_id']=='missing'
    before=[r['similarity']['distance'] for r in result['results']]
    rows['near']['diagnostic_outcome']['net_bps']=999999
    assert [r['similarity']['distance'] for r in B.find(access,reference_episode_id='reference')['results']]==before
