"""원시 시세에서 가설과 실행식까지 같은 관측 입력을 쓴다."""

from framework import catalog
from framework.agents import strategy
from framework.tests.test_free_research import hypothesis


def raw(field, level=None):
    return {"op": "raw", "field": field, **({"level": level} if level is not None else {})}


def test_raw_claim_expands_and_rejects_an_uncited_level():
    idea = hypothesis()
    claim = idea["claims"][0]
    claim["feature"] = claim["state"]["expression"]
    first, second = idea["variants"]
    first["representation"] = "COMPOSITE"
    first["entry_expression"]["input"] = claim["feature"]
    second["entry_expression"]["condition"] = first["entry_expression"]
    expanded, problems = strategy.expand_hypothesis(idea)
    assert not problems and len(expanded) == 2
    for item in expanded:
        assert not strategy.validate_strategy(item)[1]
    first["entry_expression"]["input"] = {**claim["feature"], "left": raw("bid_qty", 2)}
    assert any("raw:bid_qty[2]" in p for p in strategy.expand_hypothesis(idea)[1])


def test_raw_sources_include_both_sides_and_exclude_unused_metadata():
    depth = {"op": "level_aggregate", "side": "both", "field": "quantity", "levels": [2, 3],
             "reducer": "sum", "missing_policy": "zero", "note": raw("time_s")}
    names, problems = strategy._claim_features("C", depth)
    assert not problems and names == {f"raw:{s}_qty[{i}]" for s in ("bid", "ask") for i in (2, 3)}
    mixed = {"op": "add", "left": raw("buy_volume"),
             "right": {"op": "primitive", "primitive_id": "bid_queue_depth_at_l1"}}
    assert strategy._claim_features("C", mixed)[0] == {"raw:buy_volume", "bid_queue_depth_at_l1"}
    assert strategy._claim_features("C", raw("future_fill"))[1]
    assert strategy._claim_features("C", {**depth, "levels": [3, 2]})[1]
    assert strategy._claim_features("C", {**depth, "levels": [1, 11]})[1]
    assert set(catalog.agent_vocabulary()["raw_fields"]) == set(catalog.RAW_FIELD_TYPES)
