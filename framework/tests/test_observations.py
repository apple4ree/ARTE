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


def test_agent_observation_rounds_use_feedback_and_replay_without_agent(tmp_path, monkeypatch):
    from framework import market_discovery as md
    from framework.workflows.free_research import FreeResearchRequest

    data = arrays(500)
    data["buy_volume"] = np.arange(500)
    data["sell_volume"] = np.arange(500)[::-1]
    loads, prompts = [], []

    def load(symbol, date, root):
        loads.append((symbol, date))
        return data, root

    def propose(prompt):
        prompts.append(prompt)
        return {"signal": raw("buy_volume"), "context": raw("sell_volume"),
                "step_ticks": 10 * len(prompts), "reason": "비교 간격을 늘린다"}

    monkeypatch.setattr(md.data, "load", load)
    request = FreeResearchRequest(("000001",), ("20260316",), ("20260317",), ("20260318",),
                                  observation_rounds=2)
    members = {"20260316": {"000001"}}
    report = md.explore(members, tmp_path, request, propose, tmp_path)
    assert loads == [("000001", "20260316")] * 2
    first, second = report["rounds"]
    assert first["patterns"][0]["occurrences"] == 22
    assert second["patterns"][0]["occurrences"] == 11
    assert "R1P1" in prompts[1] and "20260317" not in prompts[1] and "20260318" not in prompts[1]
    assert md.explore(members, tmp_path, request, propose, tmp_path) == report
    assert len(prompts) == 2
    with pytest.raises(ValueError, match="요청이 변경"):
        md.explore({"20260316": {"000002"}}, tmp_path, request, propose, tmp_path)


def test_plan_rejects_unknown_inputs_duplicate_and_future_lookups():
    from framework import market_discovery as md

    plan = dict(signal=raw("buy_volume"), context=raw("sell_volume"), step_ticks=20, reason="변화")
    with pytest.raises(ValueError, match="이전 관측"):
        md._plan(plan, [{"plan": plan}])
    for expr in (raw("net_pnl_krw"), {"op": "literal", "value": 0},
                 {"op": "lag", "input": plan["signal"], "lag": -1, "time_basis": "tick"},
                 {"op": "rolling_mean", "input": plan["signal"], "window": -1, "time_basis": "clock"}):
        with pytest.raises(ValueError):
            md._plan({**plan, "context": expr}, [])


def test_pattern_match_uses_both_steps_at_decision_even_below_zero():
    from framework import alpha_schema, market_discovery as md
    import pandas as pd

    pattern = dict(pattern_id="R2P6", signal=raw("buy_volume"), context=raw("sell_volume"),
                   step_ticks=2, changes={"signal": [1, 1], "context": [-1, 1]})
    data = arrays(n=30)
    data["buy_volume"] = np.arange(30, dtype=float)
    data["sell_volume"] = np.arange(30, dtype=float) - 40
    data["sell_volume"][22] = -25
    data["sell_volume"][26] = np.nan
    signal = np.ones(30, dtype=bool)
    matches = md.pattern_matches(contract.ExpressionRuntime(data), pattern, signal)
    assert matches[[3, 24, 25, 26]].tolist() == [-1, 1, 0, -1]
    frame = pd.DataFrame({"pattern_match": [True, False, None],
                          "status": ["FILLED", "UNFILLED", "FILLED"]})
    result = alpha_schema.pattern_alignment(frame, {"observed_pattern": pattern})
    assert result["fills"] == dict(total=2, matched=1, different=0, unknown=1)
    assert result["decisions"]["different"] == 1
    assert alpha_schema.pattern_alignment(frame, {}) is None


def test_schema_requires_existing_pattern_and_actual_signal():
    from framework import alpha_schema

    fields = dict(event="잔량 증가", context="스프레드 축소", qualities=["두 구간 지속"],
                  direction="상승 가능성", output="진입 후보", pattern_id="R1P1")
    rows = alpha_schema._schemas({"schemas": [fields]}, {"R1P1"}, 1)
    with pytest.raises(ValueError, match="pattern_id"):
        alpha_schema._schemas({"schemas": [fields]}, {"R2P1"}, 1)
    with pytest.raises(ValueError, match="qualities"):
        alpha_schema._schemas({"schemas": [{**fields, "qualities": []}]}, {"R1P1"}, 1)
    report = {"rounds": [{"plan": {"signal": raw("buy_volume")}, "patterns": [{"pattern_id": "R1P1"}]}]}
    idea = hypothesis()
    with pytest.raises(ValueError, match="schema_id"):
        alpha_schema.bind(idea, rows[0], report)
    idea["schema_id"] = rows[0]["schema_id"]
    idea["variants"][0]["entry_expression"]["note"] = raw("buy_volume")
    with pytest.raises(ValueError, match="observed_signal"):
        alpha_schema.bind(idea, rows[0], report)


def test_schema_connects_pattern_variants_and_graph_rebuild(tmp_path, monkeypatch):
    from dataclasses import replace
    from framework import market_discovery as md, research_graph as graph
    from framework.config import read_json
    from framework.tests.test_free_research import request, money_portfolio
    from framework.workflows import free_research as workflow

    data = arrays(n=500)
    monkeypatch.setattr(md.data, "load", lambda *args: (data, tmp_path))
    signal = {"op": "primitive", "primitive_id": "book_imbalance"}

    class Runner:
        def run(self, role, prompt, **kwargs):
            if role == "market_observation_design":
                return dict(signal=signal, context=raw("buy_volume"), step_ticks=3, reason="호가 비교")
            if role == "alpha_schema_generation":
                assert "R1P1" in prompt and "20260317" not in prompt
                return {"schemas": [dict(event="잔량 증가", context="매수 흐름", qualities=["두 구간"],
                                         direction="상승 예상", output="매수 후보", pattern_id="R1P1")]}
            assert role == "knowledge_strategy_generation"
            idea = hypothesis()
            idea["schema_id"] = read_json(tmp_path / "alpha_schema.json")["schemas"][0]["schema_id"]
            assert idea["schema_id"] in prompt
            idea["variants"][0]["entry_expression"]["input"] = {"op": "observed_signal"}
            return {"strategies": [idea]}

    def replay(*args):
        return {"state": "BACKTEST_COMPLETE", "metrics": {"portfolio": money_portfolio(10)}}

    configured = replace(request(None), strategy_count=1, observation_rounds=1)
    workflow.run(configured, tmp_path, runner=Runner(), replay=replay, root=tmp_path)
    matches = graph.search_schemas(tmp_path, "매수 흐름")
    assert len(matches) == 1 and matches[0]["strategies"] == ["KS001__D1", "KS001__D2"]
    trace = graph.strategy_trace(tmp_path, "KS001__D1")
    assert trace["alpha_schema"]["schema_id"] == matches[0]["schema_id"]
    assert trace["market_pattern"]["pattern_id"] == "R1P1"
    assert trace["market_observation"]["plan"]["signal"] == signal
    assert trace["evaluations"]
    restored = tmp_path / "restored"
    restored.mkdir()
    (restored / "trajectory.jsonl").write_bytes((tmp_path / "trajectory.jsonl").read_bytes())
    graph.rebuild(restored)
    assert graph.search_schemas(restored, "R1P1") == matches
