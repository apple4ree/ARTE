"""검색 경계, 실제 도구 왕복, 중단 후 재개를 확인한다. 백테스트를 실행하지 않는다."""
import copy
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from framework.agents import retrieval as R, refinement as RA, runtime
from framework.agents.models import HttpAgentRunner, ModelSpec
from framework.workflows import free_research as F


CATALOG = {"features": [
    {"name": "book_imbalance", "family": "depth", "observable_description": "bid ask imbalance",
     "observed": {"min": -1, "max": 1}, "threshold_policy": {"allowed": ["rolling_quantile"]}},
    {"name": "vol_flow", "family": "flow", "observable_description": "buy sell volume flow"}],
    "operators": [{"op": "rolling_mean", "doc": "rolling average"}]}


def entry(unit, date="20260101", title="book imbalance", pnl=1):
    return {"run": "run", "unit": unit, "dates": [date], "hypothesis": {"title": title},
            "entry_expression": {"op": "primitive", "primitive_id": "book_imbalance"},
            "parameters": {}, "validation": {"fills": 2, "net_bps_total": pnl},
            "final": {"net_bps_total": 999999}}


def test_memory_is_filtered_before_index_and_outcome_cannot_change_ranking(monkeypatch):
    monkeypatch.setattr(R.ResearchIndex, "_dense", lambda self: None)
    rows = [entry("past"), entry("overlap", "20260301"), entry("future", "20270101")]
    access = R.access_manifest(CATALOG, rows, exclude_dates={"20260301"}, before="20260601")
    assert [r["unit"] for r in access["entries"]] == ["past"]
    assert "final" not in access["entries"][0]
    docs = R.documents(access)
    assert "999999" not in json.dumps(docs)
    first = R.ResearchIndex(access).search("book imbalance", kind="memory", rerank=False)
    changed = copy.deepcopy(access)
    changed["entries"][0]["validation"]["net_bps_total"] = -123456
    second = R.ResearchIndex(changed).search("book imbalance", kind="memory", rerank=False)
    assert [(r["id"], r["fusion_score"]) for r in first["results"]] == [(r["id"], r["fusion_score"]) for r in second["results"]]
    with pytest.raises(ValueError, match="접근권"):
        R.ResearchIndex(access).get("memory:run/future")


def test_exact_lookup_preserves_full_definition_and_compact_keeps_all_names():
    index = R.ResearchIndex(R.access_manifest(CATALOG))
    row = index.get("feature:book_imbalance")
    assert row["definition"]["threshold_policy"] == CATALOG["features"][0]["threshold_policy"]
    compact = R.compact_catalog(CATALOG)
    assert [r["name"] for r in compact["features"]] == [r["name"] for r in CATALOG["features"]]
    assert "threshold_policy" not in compact["features"][0]
    assert compact["operators"] == CATALOG["operators"]


def test_model_failure_is_explicit_and_lexical_search_still_works(monkeypatch):
    def unavailable(*args):
        raise OSError("model not prepared")
    monkeypatch.setattr(R, "_model", unavailable)
    result = R.ResearchIndex(R.access_manifest(CATALOG)).search("book_imbalance")
    assert result["mode"] == "bm25" and result["reranker"] == "unavailable"
    assert result["results"][0]["id"] == "feature:book_imbalance"
    assert len(result["warnings"]) == 2


def test_qdrant_dense_retrieval_reranking_and_kind_filter(monkeypatch, tmp_path):
    class FakeModel:
        revision = "test"
        def encode(self, texts, **kwargs):
            def vector(text):
                return [1., 0.] if "imbalance" in text or "불균형" in text else [0., 1.]
            return np.asarray(vector(texts) if isinstance(texts, str) else [vector(t) for t in texts], dtype=np.float32)
        def predict(self, pairs, **kwargs):
            return np.asarray([10. if "imbalance" in doc else -10. for query, doc in pairs])
    monkeypatch.setattr(R, "_model", lambda *args: FakeModel())
    monkeypatch.setenv("FRAMEWORK_RETRIEVAL_CACHE", str(tmp_path))
    result = R.ResearchIndex(R.access_manifest(CATALOG, [entry("past")])).search("불균형", kind="feature", limit=2)
    assert result["mode"] == "hybrid" and result["reranker"] == "cross_encoder"
    assert result["results"][0]["id"] == "feature:book_imbalance"
    assert all(r["kind"] == "feature" for r in result["results"])
    assert not result["warnings"]


def test_mcp_process_round_trip_and_unknown_document(tmp_path):
    path, log = tmp_path / "access.json", tmp_path / "calls.jsonl"
    R.write_access_manifest(path, R.access_manifest(CATALOG))
    requests = [
        {"id": 1, "method": "initialize"}, {"id": 2, "method": "tools/list"},
        {"id": 3, "method": "tools/call", "params": {"name": "get_research_document", "arguments": {"document_id": "feature:book_imbalance"}}},
        {"id": 4, "method": "tools/call", "params": {"name": "get_research_document", "arguments": {"document_id": "memory:secret"}}}]
    proc = subprocess.run([sys.executable, R.__file__, "--access-manifest", str(path), "--call-log", str(log)],
                          input="\n".join(json.dumps(r) for r in requests) + "\n", text=True, capture_output=True, timeout=30)
    assert proc.returncode == 0, proc.stderr
    replies = [json.loads(line) for line in proc.stdout.splitlines()]
    assert replies[2]["result"]["structuredContent"]["id"] == "feature:book_imbalance"
    assert replies[3]["result"]["isError"]
    records = [json.loads(line) for line in log.read_text().splitlines()]
    assert records[0]["document_ids"] == ["feature:book_imbalance"] and "error" in records[1]


def test_discovery_ledger_tools_respect_branch_and_matching_keys(tmp_path):
    from framework.config import sha256_file
    from framework.agents import book_episodes

    frame = pd.DataFrame({
        "contract_id": ["A"] * 6 + ["B"], "date": ["20260316"] * 5 + ["20260317", "20260316"],
        "symbol": ["001"] * 7, "entry_tick": range(7),
        "status": ["FILLED", "UNFILLED", "FILLED", "FILLED", "CENSORED", "FILLED", "FILLED"],
        "book_imbalance": [0.1, 0.11, 0.8, 0.9, 0.7, 0.1, 0.1],
        "pattern_match": [True, False, True, None, False, True, True],
        "net_pnl_krw": [-20, 0, 10, None, 999, 999, 999],
        "net_bps": [-1, None, 1, 2, None, 10, 10],
    })

    def source(name, rows):
        path = tmp_path / (name + ".parquet")
        rows.to_parquet(path)
        return dict(ledger=str(path), ledger_sha256=sha256_file(path), ledger_contract_id="A", strategy_id=name)

    access = R.access_manifest(CATALOG)
    with pytest.raises(ValueError):
        R.dispatch(R.ResearchIndex(access), "list_ledger_rows", {})
    current = source("current", frame)
    access["ledger_access"] = dict(current=current, population="ALL_DECISIONS",
                                   dates=["20260316"], currency="KRW")
    access["book_access"] = book_episodes.access(frame.iloc[:5], strategy_id="current",
        ledger_path=current["ledger"], tick_root=tmp_path, allowed_dates=["20260316"])
    assert "compare_strategy_fills" not in {t["name"] for t in R.available_tools(access)}
    previous = frame.iloc[[0, 1, 3]].copy()
    previous["status"] = "FILLED"
    previous["net_pnl_krw"] = [-40, 8, 30]
    access["ledger_access"]["previous"] = source("previous", previous)
    index = R.ResearchIndex(access)
    grouped = R.dispatch(index, "group_ledger_rows", {"group_by": "symbol"})["results"][0]
    assert grouped["rows"] == 5 and grouped["known_fills"] == 2 and grouped["filled_net"] == -10
    matches = R.dispatch(index, "group_ledger_rows", {"group_by": "pattern_match"})["results"]
    assert {r["key"]: r["rows"] for r in matches} == {"True": 2, "False": 2, None: 1}
    def feedback(prompt):
        assert matches[0]["id"] in prompt
        return dict(state="NO_CHANGE", observation="원형 대조", loss_mechanism="미확인",
                    prediction="보류", rival_explanation="표본 부족", evidence_ids=[matches[0]["id"]])

    result = RA.run({"pattern_alignment": {"pattern_id": "R2P6", "decisions": {"total": 5}}},
                    current_contract={}, catalog_context=CATALOG, runner=feedback,
                    tool_context={"research": access})
    invocation = result["agent_invocations"][0]
    assert invocation["tool_calls"][0]["automatic"] is True
    assert invocation["evidence_ids"] == [matches[0]["id"]]
    loss = R.dispatch(index, "list_ledger_rows", {"outcome": "loss"})["results"][0]
    match = R.dispatch(index, "find_similar_decisions", {"reference_id": loss["id"], "limit": 1})
    miss = match["results"][0]
    assert miss["status"] == "UNFILLED" and miss["net_pnl_krw"] is None and miss["episode_id"]
    pairs = R.dispatch(index, "compare_strategy_fills", {})["results"]
    by_tick = {r["entry_tick"]: r for r in pairs}
    assert by_tick[0]["delta"] == 20 and by_tick[3]["delta"] is None
    assert by_tick[1]["change"] == "dropped" and by_tick[2]["change"] == "new"
    assert len(pairs) == 4
    with pytest.raises(ValueError):
        R.dispatch(index, "list_ledger_rows", {"limit": 21})
    access["ledger_access"]["population"] = "FILLED_ONLY"
    restricted = R.ResearchIndex(access)
    assert R.dispatch(restricted, "list_ledger_rows", {})["total"] == 3
    with pytest.raises(ValueError):
        R.dispatch(restricted, "find_similar_decisions", {"reference_id": loss["id"]})
    current["ledger_sha256"] = "changed"
    with pytest.raises(ValueError, match="장부"):
        R.dispatch(R.ResearchIndex(access), "list_ledger_rows", {})


def test_http_function_call_executes_definition_lookup_and_records_usage(monkeypatch):
    requests = []
    def post(url, **kwargs):
        requests.append(copy.deepcopy(kwargs["json"]))
        message = ({"role": "assistant", "content": None, "tool_calls": [{"id": "call_1", "type": "function",
                    "function": {"name": "get_research_document", "arguments": '{"document_id":"feature:book_imbalance"}'}}]}
                   if len(requests) == 1 else {"role": "assistant", "content": '{"state":"READY"}'})
        return SimpleNamespace(status_code=200, json=lambda: {"model": "actual-model", "choices": [{"message": message}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}})
    monkeypatch.setattr("requests.post", post)
    runner = HttpAgentRunner(ModelSpec("test", "test", "small", "http", "alias", "http://localhost/v1"))
    result, invocation = runtime.invoke(runner, role="test", prompt="lookup", model="alias", effort="low",
                                        tool_context={"research": R.access_manifest(CATALOG)})
    assert result == {"state": "READY"}
    assert requests[1]["messages"][-1]["role"] == "tool"
    assert "threshold_policy" in requests[1]["messages"][-1]["content"]
    assert invocation.usage["totals"]["total_tokens"] == 30
    assert invocation.response_model == "actual-model"
    assert invocation.tool_calls[0]["document_ids"] == ["feature:book_imbalance"]


def test_graph_resumes_after_feedback_without_repeating_completed_calls(tmp_path):
    class Runner:
        def __init__(self):
            self.roles = []
            self.fail = True
        def run(self, **kwargs):
            self.roles.append(kwargs["role"])
            if kwargs["role"] == "entry_refinement_loss_feedback":
                return {"state": RA.FEEDBACK_READY, "observation": "selling persisted", "loss_mechanism": "flow",
                        "rival_explanation": "activity", "prediction": "less adverse", "evidence_features": ["vol_flow"]}
            if self.fail:
                raise runtime.AgentCallError("interrupted", code="TIMEOUT", model="test", effort="low")
            return {"state": RA.NO_CHANGE, "reason": "no justified change", "proposals": []}
    runner = Runner()
    kwargs = dict(current_contract={}, catalog_context=CATALOG, runner=runner, checkpoint_path=tmp_path / "graph.sqlite")
    with pytest.raises(runtime.AgentCallError):
        RA.run({}, **kwargs)
    assert runner.roles == ["entry_refinement_loss_feedback", "entry_refinement_feedback_hypothesis"]
    runner.fail = False
    result = RA.run({}, **kwargs)
    assert runner.roles.count("entry_refinement_loss_feedback") == 1
    assert result["workflow"]["engine"] == "langgraph"
    count = len(runner.roles)
    again = RA.run({}, **kwargs)
    assert len(runner.roles) == count and again == result
    assert (tmp_path / "graph.errors.jsonl").exists()


def test_generation_attaches_snapshot_and_rejects_changed_memory(tmp_path):
    captured = []
    class Runner:
        def run(self, **kwargs):
            captured.append(kwargs)
            return {"strategies": []}
    path = tmp_path / "memory.json"
    from framework import memory
    memory.save(path, [entry("past")])
    request = F.FreeResearchRequest(symbols=("001",), discovery_dates=("20260301",),
                                   validation_dates=("20260302",), final_dates=("20260303",), memory_path=path)
    output = tmp_path / "run"
    output.mkdir()
    F._load_or_generate(request, output, Runner())
    assert captured[0]["tool_context"]["research"]["entries"][0]["unit"] == "past"
    assert "search_research" in captured[0]["prompt"]
    saved = (output / "research_access.json").read_bytes()
    memory.save(path, [entry("changed")])
    with pytest.raises(ValueError, match="identity"):
        F._load_or_generate(request, output, Runner())
    assert (output / "research_access.json").read_bytes() == saved


def test_codex_usage_is_separate_from_model_output(monkeypatch, tmp_path):
    monkeypatch.setattr(runtime.shutil, "which", lambda name: "/bin/codex")
    def run(args, **kwargs):
        Path(args[args.index("-o") + 1]).write_text('{"ok":true}')
        assert "--json" in args
        events = [
            {"type": "item.completed", "item": {"type": "reasoning", "text": "private"}},
            {"type": "item.completed", "item": {"type": "command_execution", "command": "secret", "aggregated_output": "secret"}},
            {"type": "item.completed", "item": {"type": "mcp_tool_call", "server": "discovery_research", "tool": "get_book_episode", "result": "large"}},
            {"type": "turn.completed", "usage": {"input_tokens": 11, "output_tokens": 3}},
        ]
        return SimpleNamespace(returncode=0, stdout='\n'.join(json.dumps(e) for e in events), stderr="")
    monkeypatch.setattr(runtime.subprocess, "run", run)
    result, invocation = runtime.invoke(None, role="test", prompt="p", model="m", effort="low")
    assert result == {"ok": True}
    assert invocation.usage == {"input_tokens": 11, "output_tokens": 3}
    assert invocation.prompt_characters == 1 and invocation.elapsed_seconds >= 0
    assert invocation.execution_actions == ({"type": "command_execution"},
        {"type": "mcp_tool_call", "server": "discovery_research", "tool": "get_book_episode"})


def test_exact_observable_definition_cannot_be_displaced_by_reranker(monkeypatch):
    catalog={'features':[
        {'name':'bid_1','observable_description':'최우선 매수호가'},
        {'name':'ask_1','observable_description':'최우선 매도호가'}], 'operators':[]}
    monkeypatch.setattr(R.ResearchIndex,'_dense',lambda self:None)
    class WrongReranker:
        def predict(self,pairs,**kwargs):
            return np.asarray([100. if 'ask_1' in text else -100. for query,text in pairs])
    monkeypatch.setattr(R,'_model',lambda *args:WrongReranker())
    result=R.ResearchIndex(R.access_manifest(catalog)).search('최우선 매수호가',kind='feature')
    assert result['results'][0]['id']=='feature:bid_1'


def test_embedding_chunks_keep_the_tail_inside_the_model_token_budget():
    from tokenizers import Tokenizer, models, pre_tokenizers
    tokenizer = Tokenizer(models.WordLevel({'[UNK]': 0, **{f'w{i}': i+1 for i in range(300)}}, unk_token='[UNK]'))
    tokenizer.pre_tokenizer = pre_tokenizers.Whitespace()
    model = object.__new__(R.TextModel)
    model.chunk_tokenizer = tokenizer
    text = ' '.join(f'w{i}' for i in range(300))
    chunks = model.chunks(text)
    assert len(chunks) > 1
    assert all(len(tokenizer.encode(chunk).ids) <= 126 for chunk in chunks)
    assert set(text.split()) == {word for chunk in chunks for word in chunk.split()}


def test_chunk_hits_return_unique_whole_memory_documents(monkeypatch, tmp_path):
    class Model:
        revision = 'chunk-test'
        def chunks(self, text):
            return text.split('|')
        def encode(self, texts, **kwargs):
            def vector(text):
                return [1., 0.] if 'tail' in text else [0., 1.]
            return np.asarray(vector(texts) if isinstance(texts, str) else [vector(t) for t in texts], dtype=np.float32)
    monkeypatch.setattr(R, '_model', lambda *args: Model())
    monkeypatch.setenv('FRAMEWORK_RETRIEVAL_CACHE', str(tmp_path))
    row = entry('whole')
    row['hypothesis']['rationale'] = 'head|tail|tail'
    index = R.ResearchIndex(R.access_manifest(CATALOG, [row]))
    result = index.search('tail', kind='memory', rerank=False)
    assert [x['id'] for x in result['results']] == ['memory:run/whole']
    assert result['results'][0]['definition']['hypothesis'] == row['hypothesis']
    assert 'tail' in result['results'][0]['matched_chunk']


def test_price_aliases_are_exact_and_do_not_match_depth_queries(monkeypatch):
    catalog={'features':[
        {'name':'ask_1','observable_description':'최우선 매도호가','aliases':['best ask','매도 1호가']},
        {'name':'ask_depth','observable_description':'매도 잔량'}], 'operators':[]}
    monkeypatch.setattr(R.ResearchIndex,'_dense',lambda self:None)
    index=R.ResearchIndex(R.access_manifest(catalog))
    for query in ('현재 매도 1호가 가격','best ask price'):
        assert index.search(query,rerank=False)['results'][0]['id']=='feature:ask_1'
    assert R._lookup_text('best ask depth') not in {R._lookup_text(x) for x in catalog['features'][0]['aliases']}
    assert R._lookup_text('가격') and R._lookup_text('현재 가격')


def test_http_trajectory_search_returns_results_without_single_document_logging(monkeypatch,tmp_path):
    from framework.agents import journal
    with journal.scope(tmp_path):
        call=journal.record('agent_started',role='entry_refinement_loss_feedback')
        journal.record('agent_completed',call_id=call,decision_summary={'reason':'recover tool error'})
    access=R.attach_trajectories(R.access_manifest(CATALOG),[tmp_path])
    requests=[]
    def post(url,**kwargs):
        requests.append(copy.deepcopy(kwargs['json']))
        message=({'role':'assistant','tool_calls':[{'id':'c1','type':'function','function':{
            'name':'search_research','arguments':json.dumps({'query':'recover','kind':'trajectory'})}}]}
            if len(requests)==1 else {'role':'assistant','content':'{"state":"READY"}'})
        return SimpleNamespace(status_code=200,json=lambda:{'choices':[{'message':message}]})
    monkeypatch.setattr('requests.post',post)
    monkeypatch.setattr(R.ResearchIndex,'_dense',lambda self:None)
    runner=HttpAgentRunner(ModelSpec('test','test','small','http','alias','http://localhost/v1'))
    result,invocation=runtime.invoke(runner,role='test',prompt='lookup',model='alias',effort='low',tool_context={'research':access})
    assert result=={'state':'READY'} and 'error' not in invocation.tool_calls[0]
    assert json.loads(requests[1]['messages'][-1]['content'])['results'][0]['kind']=='trajectory'


def test_search_trace_does_not_promote_expected_ids_or_change_search(monkeypatch):
    monkeypatch.setattr(R.ResearchIndex,'_dense',lambda self:None)
    index=R.ResearchIndex(R.access_manifest(CATALOG))
    normal=index.search('imbalance',kind='feature',rerank=False)
    trace=index.search_trace('imbalance',kind='feature',expected_ids=['feature:vol_flow','memory:secret'],rerank=False,limit=5)
    assert trace['result']['results']==normal['results']
    assert trace['expected'][1]['first_loss_stage']=='out_of_snapshot'
    assert trace['expected'][0]['final_rank'] is None
    with pytest.raises(TypeError):R.dispatch(index,'search_research',{'query':'x','expected_ids':['feature:vol_flow']})


def test_native_numbers_do_not_change_depth_into_time():
    assert R.tokens('상위 다섯 호가')==R.tokens('상위 5호가')
    assert '5' in R.tokens('다섯 틱')
    assert R.tokens('한글 평균')==['한글','평균']


@pytest.mark.parametrize('include_analysis',[True,False])
def test_http_conditional_io_error_preserves_error_and_attaches_context(monkeypatch,include_analysis):
    from framework.tests.test_journal_relations import conditional_access
    from framework.agents import book_episodes as B
    requests=[]
    def post(url,**kwargs):
        requests.append(copy.deepcopy(kwargs['json']))
        message=({'role':'assistant','tool_calls':[{'id':'c1','type':'function','function':{
            'name':'get_book_episode','arguments':json.dumps({'episode_id':'book_episode:sparse'})}}]}
            if len(requests)==1 else {'role':'assistant','content':'{"state":"READY"}'})
        return SimpleNamespace(status_code=200,json=lambda:{'choices':[{'message':message}]})
    monkeypatch.setattr('requests.post',post)
    monkeypatch.setattr(B,'observe',lambda *a,**kw:(_ for _ in ()).throw(FileNotFoundError('missing allowed source')))
    runner=HttpAgentRunner(ModelSpec('test','test','small','http','alias','http://localhost/v1'))
    result,inv=runtime.invoke(runner,role='test',prompt='lookup',model='alias',effort='low',
                              tool_context={'research':conditional_access(include_analysis)})
    payload=json.loads(requests[1]['messages'][-1]['content'])
    assert payload['error']=='missing allowed source'
    assert payload['related_trajectories']['cases'][0]['id']=='trajectory:past:call'
    assert ('analysis' in payload['related_trajectories']['cases'][0])==include_analysis
    assert inv.tool_calls[0]['error_type']=='FileNotFoundError'
    assert inv.tool_calls[0]['auto_lookup']['status']=='attached'
    assert inv.tool_calls[0]['full_trajectory_ids']==[]
