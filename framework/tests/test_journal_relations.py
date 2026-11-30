import json
from types import SimpleNamespace
import pytest
from framework.agents import journal, retrieval as R, runtime
from framework import memory
from framework.tests.test_retrieval import CATALOG, entry


def test_relations_and_exact_execution_filter_exclude_unknown_and_test():
    parent = entry('parent', pnl=-2)
    parent['execution_context'] = {'profile_id': 'p', 'profile_sha256': 'known'}
    child = entry('child', pnl=3)
    child['execution_context'] = dict(parent['execution_context'])
    child['parent_unit'] = 'parent'
    other = entry('other', pnl=-5)
    other['execution_context'] = {'profile_sha256': 'different'}
    index = R.ResearchIndex(R.access_manifest(CATALOG, [parent, child, other, entry('unknown')]))
    result = index.related_experiments(['book_imbalance'], execution_context=parent['execution_context'], outcome='nonpositive')
    assert [row['id'] for row in result['results']] == ['memory:run/parent']
    assert any(edge['relation'] == 'refined_from' for edge in index.relations('memory:run/child')['relations'])
    assert len(index.relations('feature:book_imbalance')['relations']) == 4
    with pytest.raises(ValueError):
        index.related_experiments(['book_imbalance'], execution_context={})
    with pytest.raises(ValueError):
        index.related_experiments(['unknown'])
    assert R.dispatch(index, 'get_research_relations', {'document_id': 'memory:run/parent'})['relations']


def test_memory_records_execution_and_explicit_lineage():
    from framework.tests.test_memory import summary
    profile = {'profile_id': 'p', 'profile_sha256': 'known'}
    frozen = {'strategy': {}, 'execution_profile': profile, 'refinement_lineage': {'parent_strategy_id': 'parent'},
              'discovery_summary': summary(1, 2, '20260101')}
    row = memory.entries_from('run', {'child': frozen}, {'child': summary(1, -1, '20260102')})[0]
    assert row['execution_context'] == profile and row['parent_unit'] == 'parent'


def test_journal_success_tools_failure_and_no_private_prompt(tmp_path):
    class Runner:
        last_tool_calls = ({'tool': 'search_research', 'document_ids': ['feature:book_imbalance']},)
        def run(self, **kwargs):
            return {'state': 'READY', 'rationale': 'Use the referenced definition', 'chain_of_thought': 'DO_NOT_RECORD'}
    with journal.scope(tmp_path):
        runtime.invoke(Runner(), role='test', prompt='PRIVATE_PROMPT', model='m', effort='low')
        with pytest.raises(RuntimeError):
            runtime.invoke(lambda prompt: (_ for _ in ()).throw(RuntimeError('failed')), role='failure', prompt='PRIVATE_PROMPT', model='m', effort='low')
    rows = [json.loads(line) for line in (tmp_path / 'trajectory.jsonl').read_text().splitlines()]
    assert [row['event'] for row in rows] == ['agent_started', 'tool_completed', 'agent_completed', 'agent_started', 'agent_failed']
    text = (tmp_path / 'work_log.md').read_text()
    assert 'Use the referenced definition' in text
    assert 'PRIVATE_PROMPT' not in text and 'DO_NOT_RECORD' not in text
    assert rows[0]['id'] == rows[2]['call_id']


def test_run_journal_survives_failure_and_repeated_attempts(tmp_path):
    @journal.record_run
    def action(output, fail=False):
        if fail:
            raise ValueError('failed')
        return {'state': 'DONE'}
    action(tmp_path)
    with pytest.raises(ValueError):
        action(tmp_path, True)
    rows = [json.loads(line) for line in (tmp_path / 'trajectory.jsonl').read_text().splitlines()]
    assert [r['event'] for r in rows] == ['run_started', 'run_completed', 'run_started', 'run_failed']
    assert rows[1]['attempt'] != rows[3]['attempt']


def test_relation_endpoints_can_be_followed_in_both_directions_with_pages():
    import copy
    catalog=copy.deepcopy(CATALOG)
    catalog['features'][0]['dependencies']=['bid_qty','ask_qty']
    row=entry('past')
    row['execution_context']={'profile_sha256':'known'}
    index=R.ResearchIndex(R.access_manifest(catalog,[row]))
    raw=index.relations('data:bid_qty')
    assert any(edge['source']=='feature:book_imbalance' for edge in raw['relations'])
    execution=index.relations('execution:known')
    assert execution['relations'][0]['source']=='memory:run/past'
    first=index.relations('feature:book_imbalance',limit=1,offset=0)
    second=index.relations('feature:book_imbalance',limit=1,offset=1)
    assert first['total']==3 and first['relations']!=second['relations']
    assert index.relations('feature:book_imbalance',direction='outgoing')['total']==2
    with pytest.raises(ValueError):
        index.relations('data:not_in_snapshot')


@pytest.mark.parametrize('tail',[b'{"id":"interrupted',b'{"id":"\xed\x95'])
def test_resumed_journal_survives_an_incomplete_last_line_and_database_loss(tmp_path,tail):
    from framework import research_graph as G
    with journal.scope(tmp_path):
        first=journal.record('before_crash')
    with (tmp_path/'trajectory.jsonl').open('ab') as handle:
        handle.write(tail)
    with journal.scope(tmp_path):
        after=journal.record('after_resume')
    # Derived DB can be recovered from the durable journal, including the first resumed event.
    (tmp_path/'research_graph.sqlite').rename(tmp_path/'database_before_rebuild.sqlite')
    recovery=G.rebuild(tmp_path)
    assert recovery['skipped_line_numbers']==[2]
    assert G.monitor(tmp_path)['unterminated_tail_events']==1
    graph=G.query(tmp_path)
    ids={node['data']['id'] for node in graph['nodes'] if node['kind']=='event'}
    assert first in ids and after in ids


def test_trajectory_search_returns_full_public_steps_and_no_evaluation_or_private_data(tmp_path,monkeypatch):
    from framework import research_graph as G
    with journal.scope(tmp_path):
        call=journal.record('agent_started',role='entry_refinement_loss_feedback',prompt='DO_NOT_EXPOSE')
        journal.record('tool_failed',call_id=call,tool='get_research_document',arguments={'document_id':'feature:missing'},error='unknown document')
        journal.record('tool_completed',call_id=call,tool='search_research',arguments={'query':'book imbalance'},document_ids=['feature:book_imbalance'])
        journal.record('agent_completed',call_id=call,decision_summary={'reason':'Recovered by searching','chain_of_thought':'DO_NOT_EXPOSE'})
        journal.record('evaluation_recorded',strategy_id='s',stage='06_final',metrics={'secret_profit':987654})
        unfinished=journal.record('agent_started',role='entry_refinement_loss_feedback')
    access=R.attach_trajectories(R.access_manifest(CATALOG),[tmp_path])
    monkeypatch.setattr(R.ResearchIndex,'_dense',lambda self:None)
    index=R.ResearchIndex(access)
    result=index.search('unknown document',kind='trajectory',rerank=False)
    assert len(result['results'])==1
    doc=index.get(result['results'][0]['id'])
    assert [s['tool'] for s in doc['definition']['steps']]==['get_research_document','search_research']
    assert len(doc['definition']['source']['sha256'])==64
    assert 'DO_NOT_EXPOSE' not in json.dumps(doc) and '987654' not in json.dumps(doc)
    assert unfinished not in doc['definition']['event_ids']
    assert R.dispatch(index,'get_research_document',{'document_id':doc['id']})==doc


def test_mcp_trajectory_search_is_not_mistaken_for_a_single_trajectory(tmp_path,monkeypatch,capsys):
    import io
    with journal.scope(tmp_path):
        call=journal.record('agent_started',role='entry_refinement_loss_feedback')
        journal.record('agent_completed',call_id=call,decision_summary={'reason':'recover tool error'})
    access=R.attach_trajectories(R.access_manifest(CATALOG),[tmp_path])
    requests=[{'id':1,'method':'tools/call','params':{'name':'search_research','arguments':{'query':'recover','kind':'trajectory'}}},
              {'id':2,'method':'tools/call','params':{'name':'get_research_document','arguments':{'document_id':access['trajectories'][0]['id']}}}]
    monkeypatch.setattr(R.ResearchIndex,'_dense',lambda self:None)
    monkeypatch.setattr(R.sys,'stdin',io.StringIO('\n'.join(json.dumps(r) for r in requests)+'\n'))
    log=tmp_path/'calls.jsonl';R.serve(access,call_log=log)
    replies=[json.loads(x)['result'] for x in capsys.readouterr().out.splitlines()]
    assert not any(r.get('isError') for r in replies)
    records=[json.loads(x) for x in log.read_text().splitlines()]
    assert 'trajectory' not in records[0] and 'trajectory' in records[1]


def test_trajectory_relations_reach_ordered_book_windows_and_survive_journal_replay(tmp_path,monkeypatch):
    from framework import research_graph as G
    from framework.agents import book_episodes as B
    from framework.tests.test_research_graph import fixture_book
    book_access, _=fixture_book(monkeypatch,tmp_path)
    episode=B.observe(book_access,book_access['episodes'][0]['episode_id'])
    old=tmp_path/'old'
    with journal.scope(old):
        for _ in range(2):
            call=journal.record('agent_started',role='entry_refinement_loss_feedback')
            journal.record('tool_completed',call_id=call,tool='get_book_episode',arguments={'episode_id':episode['episode_id']},book_episode=episode)
            journal.record('agent_completed',call_id=call)
    base=R.access_manifest(CATALOG)
    without=R.attach_trajectories(base,[old])
    assert 'book_episode' not in without['trajectories'][0]['definition']['steps'][0]
    access=R.attach_trajectories(base,[old],allowed_book_dates=[episode['date']])
    index=R.ResearchIndex(access)
    doc=access['trajectories'][0]
    call_id=next(e['target'] for e in index.relations(doc['id'])['relations'] if e['relation']=='describes')
    step=next(e['target'] for e in index.relations(call_id)['relations'] if e['relation']=='contains')
    book=next(e['target'] for e in index.relations(step)['relations'] if e['relation']=='observed')
    windows=[e['target'] for e in index.relations(book)['relations'] if e['relation']=='contains']
    assert len(windows)==4
    assert all(len(e['evidence_events'])==2 for e in index.relations(book)['relations'] if e['relation']=='contains')
    assert sum(index.get(w)['definition']['quotes'] for w in windows)==episode['descriptors']['observed_quotes']
    assert 'diagnostic_outcome' not in index.get(book)['definition']
    with pytest.raises(ValueError):index.get('raw_data:not_allowed')
    new=tmp_path/'new'
    with journal.scope(new):
        current=journal.record('agent_started',role='reuse')
        journal.record('tool_completed',call_id=current,tool='get_research_document',document_ids=[doc['id']],trajectory=doc['definition'])
        journal.record('agent_completed',call_id=current)
    graph=G.query(new);ids={n['id'] for n in graph['nodes']}
    assert set(windows)<=ids and all(e['source'] in ids and e['target'] in ids for e in graph['edges'])
    before=graph;G.rebuild(new);assert G.query(new)==before


def test_workflow_reuses_only_date_eligible_prior_run_trajectories(tmp_path,monkeypatch):
    from framework.workflows import free_research as F
    monkeypatch.setattr(F,'_catalog_for_agent',lambda:CATALOG)
    rows=[]
    for name,date in [('past','20260101'),('future','20270101'),('current','20260101'),('mixed','20260101')]:
        row=entry(name,date=date);row['run']=name;rows.append(row)
        with journal.scope(tmp_path/name):
            call=journal.record('agent_started',role='entry_refinement_loss_feedback')
            journal.record('agent_completed',call_id=call,decision_summary={'reason':name})
    mixed=entry('other',date='20270101');mixed['run']='mixed';rows.append(mixed)
    path=tmp_path/'memory.json';memory.save(path,rows)
    request=F.FreeResearchRequest(symbols=('001',),discovery_dates=('20260301',),validation_dates=('20260302',),
                                 final_dates=('20260303',),memory_path=path,memory_past_only=True)
    access=F._research_access(request,tmp_path/'current')
    assert [d['definition']['run'] for d in access['trajectories']]==['past']


def test_trajectory_analysis_counts_repeats_recovery_and_alternate_paths_separately(tmp_path):
    from framework import research_graph as G
    with journal.scope(tmp_path):
        for repeats in (3,1):
            call=journal.record('agent_started',role='entry_refinement_loss_feedback')
            for _ in range(repeats):
                journal.record('tool_failed',call_id=call,tool='find_book_episodes',arguments={'limit':10},error='limit must be 1..8')
            journal.record('tool_completed',call_id=call,tool='find_book_episodes',arguments={'limit':8})
            journal.record('agent_completed',call_id=call,decision_summary={'reason':'feature:vol_flow'})
        call=journal.record('agent_started',role='entry_refinement_loss_feedback')
        journal.record('tool_failed',call_id=call,tool='get_research_document',arguments={'document_id':'missing'},error='unknown')
        journal.record('tool_completed',call_id=call,tool='search_research',arguments={'query':'book imbalance'})
        journal.record('agent_completed',call_id=call)
    docs=G.trajectory_documents(tmp_path)
    analysis=G.trajectory_analysis(docs)
    assert analysis['totals']['error_steps']==5
    assert analysis['totals']['repeated_failed_requests']==2
    assert analysis['totals']['later_same_tool_successes']==4
    assert analysis['totals']['errors_without_later_same_tool_success']==1
    assert analysis['totals']['patterns']==2
    assert max(len(p['trajectory_ids']) for p in analysis['patterns'])==2
    assert analysis['cases'][0]['declared_ids_not_in_tool_results']==['feature:vol_flow']
    assert all(x['arguments_changed'] for x in analysis['cases'][0]['later_same_tool_successes'])
    assert G.monitor(tmp_path)['trajectory_analysis']['totals']==analysis['totals']


def test_repeated_error_analysis_keeps_the_unchanged_invalid_argument(tmp_path):
    from framework import research_graph as G
    with journal.scope(tmp_path):
        call=journal.record('agent_started',role='entry_refinement_loss_feedback')
        for arguments in ({'limit':10,'outcome':'positive'},{'limit':10}):
            journal.record('tool_failed',call_id=call,tool='find_book_episodes',arguments=arguments,error='invalid arguments')
        journal.record('agent_completed',call_id=call)
    result=G.trajectory_analysis(G.trajectory_documents(tmp_path))
    assert result['totals']['repeated_failed_requests']==0
    assert result['totals']['repeated_tool_errors']==1
    assert result['cases'][0]['repeated_error_groups'][0]['unchanged_arguments']=={'limit':10}


def conditional_access(include_analysis=True):
    from framework import research_graph as G
    steps=[{'tool':'find_book_episodes','arguments':{'limit':10},'error':'invalid limit'},
           {'tool':'find_book_episodes','arguments':{'limit':8}},
           {'tool':'get_book_episode','arguments':{'episode_id':'old_sparse'},'error':'시간 흐름을 비교할 호가가 2개 미만이다'},
           {'tool':'get_book_episode','arguments':{'episode_id':'old_good'}}]
    for i,step in enumerate(steps):step.update(position=i,event_id=f'event{i}',document_ids=[])
    doc={'id':'trajectory:past:call','kind':'trajectory','text':'past public tool procedure','definition':{
        'run':'past','call_id':'old_call','role':'feedback','status':'agent_completed','steps':steps,
        'decision_summary':{},'source':{'path':'past/trajectory.jsonl','sha256':'f'*64}}}
    doc['definition']['analysis']=G.trajectory_analysis([doc])['cases'][0]
    access=R.access_manifest(CATALOG);access['trajectories']=[doc]
    access['book_access']={'episodes':[{'episode_id':'sparse'},{'episode_id':'good'}],'tick_root':'not_read'}
    access['conditional_lookup']={'enabled':True,'include_analysis':include_analysis,'max_hint_characters':4000}
    return access


def test_conditional_lookup_is_structural_bounded_and_analysis_projection_keeps_cases(monkeypatch):
    monkeypatch.setattr(R,'_model',lambda *a:(_ for _ in ()).throw(AssertionError('must not load a model')))
    outputs=[]
    for include in (True,False):
        index=R.ResearchIndex(conditional_access(include));lookup=R.ConditionalLookup(index)
        event={'tool':'find_book_episodes','arguments':{'limit':10},'error':'invalid limit','error_type':'ValueError','document_ids':[]}
        assert lookup.observe(event)==(None,None)
        hint,log=lookup.observe(event);assert log['status']=='attached';outputs.append(hint)
        assert ('analysis' in hint['cases'][0])==include
        assert lookup.observe(event)[1]['status']=='budget_exhausted'
        original=index.get('trajectory:past:call');projected=R.project_response('get_research_document',original,include)
        assert ('analysis' in projected['definition'])==include
        assert 'analysis' in original['definition']
    assert [c['id'] for c in outputs[0]['cases']]==[c['id'] for c in outputs[1]['cases']]


def test_conditional_lookup_preserves_partial_results_and_fails_open(monkeypatch):
    index=R.ResearchIndex(conditional_access());lookup=R.ConditionalLookup(index)
    value={'results':[],'errors':[{'episode_id':'sparse','error':'not enough quotes'}],'total':0}
    record={'tool':'find_book_episodes','arguments':{},'partial_errors':value['errors'],'document_ids':[]}
    result=R.complete_tool(index,lookup,'find_book_episodes',{},value,record,started=R.time.monotonic())
    assert result['errors']==value['errors'] and result['results']==[]
    assert record['auto_lookup']['status']=='attached' and not record['document_ids']
    record={'partial_errors':value['errors'],'document_ids':[]}
    partial={'results':[{'id':'book_episode:good'}],'errors':value['errors']}
    assert R.complete_tool(index,R.ConditionalLookup(index),'find_book_episodes',{},partial,record,started=R.time.monotonic())==partial
    assert 'auto_lookup' not in record
    broken=R.ResearchIndex(conditional_access());broken.docs[-1]['definition']['steps']=None
    event={'tool':'get_book_episode','arguments':{'episode_id':'sparse'},'allowed_book_id':True,'error':'insufficient','error_type':'ValueError'}
    hint,log=R.ConditionalLookup(broken).observe(event)
    assert hint is None and log['status']=='failed'


def test_conditional_budget_size_and_missing_book_scope():
    access=conditional_access();access['conditional_lookup']['max_hint_characters']=10
    event={'tool':'get_book_episode','arguments':{'episode_id':'sparse'},'allowed_book_id':True,'error':'insufficient','error_type':'ValueError'}
    assert R.ConditionalLookup(R.ResearchIndex(access)).observe(event)[1]['status']=='payload_too_large'
    access['conditional_lookup']['soft_timeout_seconds']=0
    assert R.ConditionalLookup(R.ResearchIndex(access)).observe(event)[1]['status']=='budget_exhausted'
    assert R.ConditionalLookup(R.ResearchIndex(access)).observe({**event,'no_book_access':True})==(None,None)
    for error_type in ('TypeError', 'KeyError'):
        programming_error = {**event, 'error_type': error_type}
        assert R.ConditionalLookup.trigger(programming_error, 1) is None
        assert R.ConditionalLookup.trigger(programming_error, 2) == 'repeated_tool_error'
    assert R.ConditionalLookup.trigger({**event, 'error_type': 'RuntimeError'}, 2) is None


def test_mcp_conditional_context_arrives_with_original_error(tmp_path,monkeypatch,capsys):
    import io
    access=conditional_access()
    requests=[{'id':i,'method':'tools/call','params':{'name':'find_book_episodes','arguments':{'limit':10}}} for i in (1,2,3)]
    monkeypatch.setattr(R.sys,'stdin',io.StringIO('\n'.join(json.dumps(r) for r in requests)+'\n'))
    log=tmp_path/'calls.jsonl';R.serve(access,call_log=log)
    replies=[json.loads(line)['result'] for line in capsys.readouterr().out.splitlines()]
    assert all(r['isError'] for r in replies)
    assert len(replies[0]['content'])==1 and len(replies[1]['content'])==2 and len(replies[2]['content'])==1
    hint=json.loads(replies[1]['content'][1]['text'])['related_trajectories']
    assert hint['cases'][0]['id']=='trajectory:past:call'
    records=[json.loads(line) for line in log.read_text().splitlines()]
    assert records[1]['error']==records[0]['error']
    assert records[1]['auto_lookup']['document_ids']==['trajectory:past:call']
    assert 'document_ids' not in records[1] and len({r['mcp_instance_id'] for r in records})==1


def test_whole_run_scope_checks_entries_without_validation_and_run_specific_book_dates(tmp_path,monkeypatch):
    from framework.workflows import free_research as F
    from framework.agents import book_episodes as B
    from framework.tests.test_research_graph import fixture_book
    monkeypatch.setattr(F,'_catalog_for_agent',lambda:CATALOG)
    rows=[{**entry('past'),'run':'A'}]
    rows.append({'run':'A','unit':'legacy','dates':['20270101']})
    with journal.scope(tmp_path/'A'):
        call=journal.record('agent_started',role='feedback');journal.record('agent_completed',call_id=call)
    path=tmp_path/'memory.json';memory.save(path,rows)
    req=F.FreeResearchRequest(symbols=('001',),discovery_dates=('20260301',),validation_dates=('20260302',),
        final_dates=('20260303',),memory_path=path,memory_past_only=True,trajectory_lookup='conditional')
    result=F._research_access(req,tmp_path/'current')
    assert not result['trajectories'] and result['conditional_lookup']['enabled']
    book_access,_=fixture_book(monkeypatch,tmp_path);episode=B.observe(book_access,book_access['episodes'][0]['episode_id'])
    with journal.scope(tmp_path/'A'):
        call=journal.record('agent_started',role='feedback')
        journal.record('tool_completed',call_id=call,tool='get_book_episode',book_episode=episode)
        journal.record('agent_completed',call_id=call)
    own={**entry('u',date='20990101'),'run':'A'};other={**entry('v',date=episode['date']),'run':'B'}
    projected=R.attach_trajectories(R.access_manifest(CATALOG,[own,other]),[tmp_path/'A'])
    assert all('book_episode' not in s for d in projected['trajectories'] for s in d['definition']['steps'])
