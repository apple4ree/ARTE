import copy

import numpy as np
import pandas as pd
import pytest

from framework import canonical as K, data, ledger, portfolio
from framework.config import read_json, write_json
from framework.contracts.artifacts import create_artifact, write_artifact
from framework.tests.test_free_research import strategy
from framework.workflows import free_research as F, oos2


def snapshots(path):
    rows = []
    for i in range(150):
        row = {"time": f"09:{i // 60:02}:{i % 60:02}.000000", "symbol": "000001"}
        for level in range(1, 11):
            row.update({f"bid{level}_price": 101 - level, f"ask{level}_price": 100 + level,
                        f"bid{level}_size": 10 if i % 2 == 0 else 2, f"ask{level}_size": 10})
        rows.append(row)
    rows.append({**rows[-1], "time": "15:23:00.000000"})
    path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).iloc[::-1].to_parquet(path, index=False)


def test_snapshot_signal_proxy_is_separate_from_queue_print_credit(tmp_path, monkeypatch):
    snapshots(tmp_path / "20260723/000001_orderbook.parquet")
    arrays, _ = data.load_snapshot("000001", "20260723", tmp_path)
    assert len(arrays["time_s"]) == 150
    assert np.all(np.diff(arrays["time_s"]) > 0)
    assert arrays["sell_volume"][1] == arrays["signal_sell_volume"][1] == 8
    profile = copy.deepcopy(K.CANONICAL)
    profile["input_format"] = "nas_snapshot"
    frozen = F._frozen_strategy(strategy(), {"imbalance_q": 0.3}, profile)
    jobs = []
    monkeypatch.setattr(portfolio, "build", lambda j, *a, **kw: jobs.extend(j) or {})
    K.run_backtest({"C": frozen["contract"]}, {"C": ["000001"]}, ["20260723"],
        tmp_path / "out.parquet", canonical=profile, root=tmp_path,
        parameter_table={"000001:20260723": {"imbalance_q": 0.3}})
    result = ledger._one_symbol_day_group([{**jobs[0], "_prepare_only": True}])["results"][0]
    assert "arrays" in result, result
    assert not result["arrays"]["sell_volume"].any()
    assert result["arrays"]["signal_sell_volume"].sum() > 0
    assert np.isinf(result["arrays"]["sell_min_price"]).all()


@pytest.mark.parametrize("workers", [1, 2])
def test_snapshot_cache_reuse_preserves_orders_and_equity(tmp_path, workers):
    portfolio._INPUT_CACHE.clear()
    snapshots(tmp_path / "20260723/000001_orderbook.parquet")
    profile = {**K.CANONICAL, "input_format": "nas_snapshot"}
    frozen = F._frozen_strategy(strategy(), {"imbalance_q": 0.3}, profile)
    def run(name):
        return K.run_backtest({c: frozen["contract"] for c in ("C", "D")},
            {c: ["000001"] for c in ("C", "D")}, ["20260723"], tmp_path / name / "ledger.parquet",
            canonical=profile, root=tmp_path, workers=workers,
            parameter_table={"000001:20260723": {"imbalance_q": 0.3}})
    cold, warm = run("cold"), run("warm")
    assert not cold["errors"] and not warm["errors"]
    assert not cold["missing"] and not warm["missing"]
    assert warm["runtime"]["input_cache_hits"] == 1
    assert cold["by_partition"] == warm["by_partition"]
    for c in ("C", "D"):
        for name in ("ledger", "orders", "equity"):
            pd.testing.assert_frame_equal(pd.read_parquet(cold["portfolio"][c]["artifacts"][name]),
                pd.read_parquet(warm["portfolio"][c]["artifacts"][name]), check_exact=True)
    portfolio._INPUT_CACHE.clear()


def test_oos2_keeps_original_frozen_strategies_and_records_input_difference(tmp_path):
    source, raw, nas = tmp_path / "run", tmp_path / "raw", tmp_path / "nas"
    snapshots(nas / "20260723/000001_orderbook.parquet")
    listing = raw / "20260424/stock_batch_20260424.parquet"
    listing.parent.mkdir(parents=True)
    pd.DataFrame({"issue_code": ["000001", "000002"], "asset_type": ["ST", "EF"]}).to_parquet(listing)
    write_json(source / "00_research_context.json", {"payload": {"final_dates": ["20260424"]}})
    units = {"S": F._frozen_strategy(strategy(), {"imbalance_q": 0.3})}
    original = copy.deepcopy(units)
    write_artifact(source / "04_frozen_strategies.json", create_artifact("frozen_strategy_set", {"units": units}, parents={}))
    artifact = oos2.run(source, ["20260723"], nas, raw, workers=1)
    assert artifact["payload"]["state"] == "OOS2_COMPLETE"
    assert len(artifact["payload"]["units"]) == 1
    assert read_json(source / "04_frozen_strategies.json")["payload"]["units"] == original
    evaluated = read_json(source / "07_oos2/frozen_strategies.json")["units"]["S"]
    assert evaluated["strategy"] == original["S"]["strategy"]
    assert evaluated["parameters"] == original["S"]["parameters"]
    assert evaluated["execution_profile"]["portfolio"] == K.CANONICAL["portfolio"]
    assert evaluated["execution_profile"]["input_format"] == "nas_snapshot"
    assert evaluated["symbols_by_date"] == {"20260723": ["000001"]}


def test_all_stock_universe_records_missing_and_untradable_inputs(tmp_path):
    from framework.modules.common_stock_cache import research_universe
    day = tmp_path / "20260421"
    day.mkdir()
    pd.DataFrame({"issue_code": ["000001", "000002", "000003", "000004"],
                  "asset_type": ["ST", "ST", "ST", "EF"]}).to_parquet(day / "stock_batch_20260421.parquet")
    frame = pd.DataFrame({"local_time": [90000000000, 90001000000, 90001000000],
                          "data_type": [12, 12, 11], "bid1_price": [100, 100, 0], "ask1_price": [101, 101, 0]})
    frame.to_parquet(day / "000001_stock.parquet")
    frame.iloc[:1].to_parquet(day / "000003_stock.parquet")
    result = research_universe(["20260421"], tmp_path, tmp_path / "universe.json", workers=1)
    assert result == {"20260421": ("000001",)}
    excluded = read_json(tmp_path / "universe.json")["coverage"][0]["excluded"]
    assert excluded == [{"symbol": "000002", "reason": "MISSING_FILE"},
                        {"symbol": "000003", "reason": "INSUFFICIENT_QUOTES"}]


def test_state_exit_expression_is_validated_and_prepared_with_the_entry_thresholds(tmp_path, monkeypatch):
    raw = {**strategy(), "state_exit_expression": {
        "op": "compare", "input": {"op": "primitive", "primitive_id": "book_imbalance"},
        "comparator": "<", "value": "UNRESOLVED:exit_q"}}
    assert F.validate_strategy(raw)[1]                     # exit_q 를 선언하지 않았다
    raw["parameters"] = list(raw["parameters"]) + [{"name": "exit_q", "kind": "rolling_quantile", "values": [0.3]}]
    checked, problems = F.validate_strategy(raw)
    assert not problems and checked["state_exit_expression"]["value"] == "UNRESOLVED:exit_q"
    snapshots(tmp_path / "20260723/000001_orderbook.parquet")
    profile = copy.deepcopy(K.CANONICAL)
    profile["input_format"] = "nas_snapshot"
    values = {"imbalance_q": 0.3, "exit_q": 0.3}
    frozen = F._frozen_strategy(checked, values, profile)
    assert "state_exit" in frozen["contract"]["entry_program"]
    jobs = []
    monkeypatch.setattr(portfolio, "build", lambda j, *a, **kw: jobs.extend(j) or {})
    K.run_backtest({"C": frozen["contract"]}, {"C": ["000001"]}, ["20260723"],
        tmp_path / "out.parquet", canonical=profile, root=tmp_path,
        parameter_table={"000001:20260723": values})
    result = ledger._one_symbol_day_group([{**jobs[0], "_prepare_only": True}])["results"][0]
    assert result["state_exit"].dtype == bool and len(result["state_exit"]) == len(result["signal"])
    assert result["state_exit"].any() and not (result["state_exit"] & result["signal"]).all()


def test_state_exit_position_terms_are_checked_and_prepared_as_a_program(tmp_path, monkeypatch):
    flow = {"op": "compare", "input": {"op": "primitive", "primitive_id": "book_imbalance"},
            "comparator": "<", "value": 0.0}
    gain = {"op": "position", "field": "return_pct", "comparator": ">=", "value": "UNRESOLVED:gain"}
    raw = {**strategy(), "state_exit_expression": {"op": "all", "args": [flow, gain]}}
    raw["parameters"] = list(raw["parameters"]) + [{"name": "gain", "kind": "literal", "values": [0.5, 1.0]}]
    checked, problems = F.validate_strategy(raw)
    assert not problems, problems
    bad = copy.deepcopy(raw)
    bad["parameters"][-1]["kind"] = "rolling_quantile"
    bad["parameters"][-1]["values"] = [0.5]
    assert F.validate_strategy(bad)[1]                                  # 분위 문턱은 못 쓴다
    nested = {**raw, "state_exit_expression": {"op": "persistence", "window": 3, "min_true": 2,
                                               "time_basis": "tick", "condition": gain}}
    assert F.validate_strategy(nested)[1]                               # all/any 밖은 안 된다
    snapshots(tmp_path / "20260723/000001_orderbook.parquet")
    profile = copy.deepcopy(K.CANONICAL)
    profile["input_format"] = "nas_snapshot"
    values = {"imbalance_q": 0.3, "gain": 0.5}
    frozen = F._frozen_strategy(checked, values, profile)
    assert frozen["contract"]["entry_program"]["state_exit"]["args"][1]["value"] == 0.5
    jobs = []
    monkeypatch.setattr(portfolio, "build", lambda j, *a, **kw: jobs.extend(j) or {})
    K.run_backtest({"C": frozen["contract"]}, {"C": ["000001"]}, ["20260723"],
        tmp_path / "out.parquet", canonical=profile, root=tmp_path,
        parameter_table={"000001:20260723": {"imbalance_q": 0.3}})
    result = ledger._one_symbol_day_group([{**jobs[0], "_prepare_only": True}])["results"][0]
    program = result["state_exit_program"]
    assert program["op"] == "all" and program["args"][1] == {"position": "return_pct", "comparator": ">=", "value": 0.5}
    assert np.array_equal(result["state_exit"], program["args"][0]["market"])
