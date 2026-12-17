"""원시 시세에서 가설과 실행식까지 같은 관측 입력을 쓴다."""

import pytest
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


def test_scaled_mid_and_weighted_price_keep_units():
    bid, ask = raw("bid_price", 1), raw("ask_price", 1)
    total = {"op": "add", "left": bid, "right": ask}
    mid = {"op": "divide", "left": total, "right": {"op": "literal", "value": 2}}
    price = catalog.FEATURES["mid_price"].type_info
    assert catalog.infer_expression_type(mid) == price
    amount = {"op": "multiply", "left": bid, "right": raw("buy_volume")}
    weighted = {"op": "divide", "left": amount, "right": raw("buy_volume")}
    assert catalog.infer_expression_type(weighted) == price
    assert catalog.infer_expression_type({**mid, "right": raw("buy_volume")}).dimension == "price_per_quantity"
    for op in ("compare_values", "add", "subtract"):
        with pytest.raises(catalog.ExpressionError, match="차원"):
            catalog.validate_expression({"op": op, "left": mid, "right": raw("bid_qty", 1),
                                         "comparator": ">"})


def test_agent_can_reuse_a_definition_without_mutating_the_catalog():
    vocabulary = catalog.agent_vocabulary(policy=catalog.agent_causal_policy())
    mid = next(row["definition"] for row in vocabulary["features"] if row["name"] == "mid_price")
    assert not strategy._claim_features("C", mid)[1]
    assert strategy._claim_features("C", mid["right"])[1]
    mid["right"]["value"] = 3
    assert catalog.FEATURES["mid_price"].definition["right"]["value"] == 2
