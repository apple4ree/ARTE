"""실행 간 검색에 쓰는 작은 가상 실험 두 개."""
import json

from framework import experience, memory
from framework.agents import journal, retrieval
from framework.config import write_json
from framework.tests.test_free_research import money_portfolio
from framework.tests.test_memory import summary, CORE
from framework.workflows import free_research as F


def make_run(root, parent_net, child_net, date, consulted=()):
    def result(net, day):
        row = summary(10, 1, day)
        row["metrics"]["portfolio"] = money_portfolio(net)
        return row

    units = {}
    role = "entry_refinement_feedback_hypothesis"
    with journal.scope(root):
        call = journal.record("agent_started", role=role)
        journal.record("agent_completed", role=role, call_id=call, invocation={
            "model": "requested", "response_model": "model-a", "elapsed_seconds": 3,
            "usage": {"totals": {"total_tokens": 123}},
            "tool_calls": [{"tool": "search_research", "document_ids": list(consulted)},
                           {"tool": "get_research_document", "error": "missing"}]})
        observation = F._record_refinement({
            "retrieval": {"results": [{"kind": "memory", "id": item} for item in consulted]},
            "agent_invocations": [{"call_id": call, "role": role}],
            "feedback": {"observation": "reversal", "loss_mechanism": "late fills"}},
            [{"rival_explanation": "smaller sample", "change_prediction": {"fills": "DOWN"}}] * 2,
            branch_id="branch", round_index=1, parent_id="KS001", ledger_access={
                "population": "FILLS_ONLY", "dates": ["20260316"],
                "current": {"ledger_sha256": "a", "ledger_contract_id": "contract"}})
        for rank, key in enumerate(("KS001", "C1", "C2")):
            strategy = {"strategy_id": key, "title": "imbalance", "entry_expression": CORE}
            units[key] = {"strategy": strategy, "discovery_summary": result(10, "20260316")}
            if rank:
                units[key]["refinement_lineage"] = {"parent_strategy_id": "KS001"}
                journal.record("strategy_recorded", strategy_id=key, strategy=strategy,
                               parent_strategy_id="KS001", observation_id=observation,
                               proposal_rank=rank, changes={"entry_price": {"before": 1, "after": 2}})
            write_json(root / "05_validation/units" / key / "summary.json",
                       result(child_net if rank else parent_net, date))
        journal.record("evaluation_recorded", strategy_id="C1", stage="06_final",
                       metrics={"private_result": 998877})
    write_json(root / "00_research_context.json", {"payload": {"market": {"market_id": "KRX"}}})
    write_json(root / "04_frozen_strategies.json", {"payload": {"units": units}})
    return root


def test_history_after_archive(tmp_path, monkeypatch):
    a = make_run(tmp_path / "A", -10000, -3000, "20260317")
    b = make_run(tmp_path / "B", 10000, 7000, "20260318", ["memory:A/C1", "memory:secret/C1"])
    path = tmp_path / memory.FILE_NAME
    first = memory.build_entries(a)
    (a / "research_graph.sqlite").rename(a / "archived.sqlite")
    assert first == memory.build_entries(a)
    memory.update(path, first)
    memory.update(path, first + memory.build_entries(b))
    a.rename(tmp_path / "archive-a")
    b.rename(tmp_path / "archive-b")
    access = retrieval.access_manifest({}, memory.load(path))
    assert "998877" not in json.dumps(access) and "memory:secret" not in json.dumps(access)
    index = retrieval.ResearchIndex(access)
    report = retrieval.dispatch(index, "find_experiences", {
        "feature_names": ["book_imbalance"], "tool": "search_research", "model": "model-a",
        "role": "entry_refinement_feedback_hypothesis",
        "strategy": "C1", "changed_field": "entry_price", "limit": 1})
    assert len(report["results"]) == 1 and report["total"] == 2
    stats = report["summary"]
    assert stats["positive"] == stats["negative"] == stats["improved"] == stats["worsened"] == 1
    assert stats["alignment_hits"] == 2 and stats["alignment_total"] == 12
    assert report["results"][0]["parent_comparison"]["delta"] == 7000
    assert experience.search(access["entries"], comparison="worsened", outcome="positive",
                             offset=1)["results"][0]["id"] == "memory:B/C2"
    assert not experience.search(access["entries"], comparison="improved", outcome="positive")["results"]
    stats = experience.search(access["entries"], model="model-a")["summary"]
    assert stats["matched"] == 4 and stats["calls"] == 2 and stats["tokens"] == 246
    assert stats["retrieved_memories"] == stats["consulted_memories"] == 1
    assert stats["tool_calls"] == 4 and stats["tool_errors"] == 2 and stats["seconds"] == 6
    item = index.get("memory:B/C1")["definition"]["experience"]
    assert item["observation"] == "reversal" and item["rival"] == "smaller sample"
    assert item["retrieved_memory_ids"] == ["memory:A/C1"]
    assert any(edge["relation"] == "retrieved_for_refinement"
               for edge in index.relations("memory:A/C1", direction="incoming")["relations"])
    cid = "call:" + item["calls"][0]["id"]
    assert index.get(cid)["definition"]["model"] == "model-a"
    assert {edge["target"] for edge in index.relations(cid, direction="outgoing")["relations"]} == {
        "model:model-a", "tool:search_research", "tool:get_research_document", "memory:A/C1"}
    monkeypatch.setattr(index, "_dense", lambda: None)
    assert index.search("reversal", kind="memory", rerank=False)["results"][0]["id"].endswith(("/C1", "/C2"))


def test_history_boundaries(tmp_path):
    rows = memory.build_entries(make_run(tmp_path / "A", 1, 3, "20260317"))
    assert not retrieval.access_manifest({}, rows, before="20260317")["entries"]
    assert not retrieval.access_manifest({}, rows, exclude_dates={"20260316"})["entries"]
    child, sibling, parent = rows
    assert child["unit"] == "C1"
    for change in ({"currency": "USD"}, {"currency": None}, {"validation_dates": ["20260318"]},
                   {"run": "B"}, {"validation": {"net_bps_total": 1}}):
        report = experience.search([child, {**parent, **change}], strategy="C1")
        assert report["summary"]["incomparable"] == 1
    sibling["dates"] = ["20260320"]
    access = retrieval.access_manifest({}, rows, before="20260320")
    assert len(access["entries"]) == 2 and "experience" not in access["entries"][0]
    assert child["experience"]["calls"]
    memory.save(tmp_path / memory.FILE_NAME, rows)
    request = F.FreeResearchRequest(symbols=("001",), discovery_dates=("20260321",),
        validation_dates=("20260322",), final_dates=("20260323",), memory_past_only=True)
    same_name = F._research_access(request, tmp_path / "A", {})["entries"]
    assert len(same_name) == 3 and all("experience" not in row for row in same_name)
    access = F._research_access(request, tmp_path / "next", {})
    assert len(access["entries"]) == 3
    cid = child["experience"]["calls"][0]["id"]
    assert retrieval.ResearchIndex(access).get("call:" + cid)["definition"]["model"] == "model-a"
