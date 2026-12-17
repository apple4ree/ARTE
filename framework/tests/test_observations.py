"""원시 시세에서 가설과 실행식까지 같은 관측 입력을 쓴다."""

import numpy as np
import pytest

from framework import catalog, contract
from framework.agents import strategy
from framework.tests.test_catalog import arrays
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


def test_event_observations_use_only_data_available_at_each_tick():
    data = arrays(n=6)
    data["time_s"] = np.array([0, .25, .5, .5, 1., 1.25])
    data["buy_volume"] = np.array([3., 9., 2., 7., 1., 4.])
    rt = contract.ExpressionRuntime(data)
    volume = raw("buy_volume")
    before = {"op": "lag", "input": volume, "lag": 1, "time_basis": "tick"}
    event = {"op": "compare", "input": volume, "value": 6, "comparator": ">"}
    anchor = {"op": "value_when", "condition": event, "input": before}
    np.testing.assert_allclose(rt.evaluate(anchor), [np.nan, 3, 3, 2, 2, 2])
    assert catalog.representation_matches("PRE_ANCHOR_CHANGE", anchor)
    assert not catalog.representation_matches("LEVEL", anchor)
    clock = {**before, "time_basis": "clock", "lag": .5}
    np.testing.assert_allclose(rt.evaluate(clock), [np.nan, np.nan, 3, 3, 7, 7])
    np.testing.assert_allclose(rt.evaluate({**clock, "op": "difference"}), [np.nan, np.nan, -1, 4, -6, -3])
    selected = {"op": "where", "condition": event, "left": before, "right": volume}
    np.testing.assert_allclose(rt.evaluate(selected), [3, 3, 2, 2, 1, 4])
    for bad in (0, -1):
        for op in ("lag", "difference"):
            with pytest.raises(catalog.ExpressionError):
                rt.evaluate({**before, "op": op, "lag": bad})


def test_sqrt_preserves_squared_price_and_masks_negative_values():
    rt = contract.ExpressionRuntime(arrays(n=6))
    bid = raw("bid_price", 1)
    square = {"op": "multiply", "left": bid, "right": bid}
    root = {"op": "sqrt", "input": square}
    assert catalog.infer_expression_type(root) == catalog.infer_expression_type(bid)
    np.testing.assert_allclose(rt.evaluate(root), rt.evaluate(bid))
    assert np.isnan(rt.evaluate({**root, "input": {"op": "negate", "input": bid}})).all()


def test_median_uses_individual_trades_including_multiple_and_empty_ticks():
    data = arrays(n=5)
    data.update(trade_offsets=np.array([0, 0, 2, 2, 3, 5]),
                trade_volumes=np.array([10., 40., 20., 200., 12.]))
    rt = contract.ExpressionRuntime(data)
    median = {"op": "rolling_median", "field": "trade_volumes", "time_basis": "trade", "window": 2}
    assert strategy._claim_features("C", median) == (frozenset({"trade:trade_volumes"}), [])
    np.testing.assert_allclose(rt.evaluate(median), [np.nan, 25, 25, 30, 106])
    with pytest.raises(catalog.ExpressionError):
        rt.evaluate({**median, "min_observations": 3})
    with pytest.raises(catalog.ExpressionError):
        rt.evaluate({**median, "field": "future_fill"})
    with pytest.raises(ValueError, match="trade_offsets"):
        contract.ExpressionRuntime({**data, "trade_offsets": np.array([0, 3, 2, 2, 3, 5])}).evaluate(median)


@pytest.mark.parametrize("columns", ["both", "ratio", "mixed"])
def test_similar_decisions_count_the_same_depth_information_once(tmp_path, columns):
    import pandas as pd

    from framework.agents.ledger_tools import Ledger
    from framework.config import sha256_file

    frame = pd.DataFrame({"symbol": ["001"] * 3, "date": ["20260316"] * 3, "entry_tick": range(3),
                          "status": ["FILLED"] * 3, "net_pnl_krw": [10., 0., -10.],
                          "spread_ticks": [1, 1, 2], "mid_return_20t_bps": [1, 1, 2],
                          "book_imbalance": [-.5, .5, 0.], "queue_imbalance_best": [.25, .75, .5]})
    if columns == "ratio":
        del frame["book_imbalance"]
    elif columns == "mixed":
        frame.loc[0, "book_imbalance"] = np.nan
        frame.loc[1, "queue_imbalance_best"] = np.nan
    path = tmp_path / "decisions.parquet"
    frame.to_parquet(path)
    ledger = Ledger({"current": {"ledger": str(path), "ledger_sha256": sha256_file(path)},
                     "population": "ALL_DECISIONS", "dates": ["20260316"]}, [])
    response = ledger.find_similar_decisions(ledger.prefix + "0")
    assert set(response["features"]) == {"spread_ticks", "book_imbalance", "mid_return_20t_bps"}
    assert len(response["results"]) == 2
    assert response["results"][0]["entry_tick"] == 1
    assert response["results"][0]["distance"] == pytest.approx(2 / 9)
    assert response["reference"]["queue_imbalance_best"] == .25
    if columns == "ratio":
        assert "book_imbalance" not in response["reference"]
