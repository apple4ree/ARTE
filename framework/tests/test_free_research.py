"""The only research path searches entry conditions under one fixed execution profile."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pytest

from framework import canonical as K
from framework import contract
from framework.__main__ import parser
from framework.config import read_json
from framework import exits
from framework.workflows import free_research as F
from framework.workflows import free_research_campaign as C


PREDICTION = {
    "bid_move_bps": "POSITIVE_UNDER_COST", "fill_slippage_bps": "NEUTRAL",
    "fill_rate": "LOW", "fill_spread_selection": "SAME",
    "fill_opportunity_selection": "MORE", "loss_kind": "ROSE_THEN_LOST",
}


def money_portfolio(net):
    return {"state": "COMPLETE", "accounting_identity_ok": True,
            "net_pnl_krw": net, "fills": 1}


def hypothesis(values=(0.3, 0.8), variants=2):
    """Agent 응답 모양. 가설 하나가 variant 마다 전략 하나로 펼쳐진다."""
    level = {
        "variant_id": "D1", "representation": "LEVEL", "claim_ids": ["C1"],
        "entry_expression": {
            "op": "compare",
            "input": {"op": "primitive", "primitive_id": "book_imbalance"},
            "comparator": ">",
            "value": "UNRESOLVED:imbalance_q",
            "claim_ids": ["C1"],
        },
        "parameters": [{"name": "imbalance_q", "kind": "rolling_quantile",
                        "values": list(values)}],
    }
    persistence = {
        "variant_id": "D2", "representation": "PERSISTENCE", "claim_ids": ["C1"],
        "entry_expression": {
            "op": "persistence", "window": 10, "min_true": 6, "time_basis": "tick",
            "condition": level["entry_expression"],
        },
        "parameters": list(level["parameters"]),
    }
    return {
        "strategy_id": "KS001",
        "title": "imbalance continuation",
        "rationale": "own-knowledge proposal",
        "claims": [{"claim_id": "C1", "text": "displayed bid imbalance is unusually high",
                    "feature": "book_imbalance",
                    "state": {"expression": {"op": "subtract",
                                             "left": {"op": "raw", "field": "bid_qty", "level": 1},
                                             "right": {"op": "raw", "field": "ask_qty", "level": 1}},
                              "direction": "high"}}],
        "path_prediction": dict(PREDICTION),
        "variants": [level] if variants == 1 else [level, persistence],
    }


def strategy(values=(0.3, 0.8)):
    """펼쳐진 전략 하나. `validate_strategy` 를 직접 부르는 테스트용."""
    expanded, problems = F.expand_hypothesis(hypothesis(values))
    assert not problems, problems
    return expanded[0]


def test_hypothesis_exit_is_shared_by_variants_and_checked_against_the_catalog():
    raw = {**hypothesis(), "exit": {"upper": "TARGET", "target_pct": 5.0, "price_stop_spread": None,
                                    "time_stop_seconds": 23400}}
    expanded, problems = F.expand_hypothesis(raw)
    assert not problems and all(item["exit"] == raw["exit"] for item in expanded)
    checked, problems = F.validate_strategy(expanded[0])
    assert not problems and checked["exit"] == raw["exit"]
    assert F.expand_hypothesis({**raw, "exit": {**raw["exit"], "target_pct": 7.0}})[1]
    assert "exit" not in F.validate_strategy(strategy())[0]


def test_entry_price_is_checked_and_frozen_into_the_contract():
    expanded, problems = F.expand_hypothesis({**hypothesis(), "entry_price": "BID1-1"})
    assert not problems and all(item["entry_price"] == "BID1-1" for item in expanded)
    checked, problems = F.validate_strategy(expanded[0])
    assert not problems
    assert F._contract(checked, {"imbalance_q": 0.3})["entry_program"]["entry_price"] == "BID1-1"
    assert F.expand_hypothesis({**hypothesis(), "entry_price": "BID3"})[1]
    assert "entry_price" not in F._contract(F.validate_strategy(strategy())[0], {"imbalance_q": 0.3})["entry_program"]


def four_variant_hypothesis():
    import copy
    raw = hypothesis()
    condition = copy.deepcopy(raw["variants"][0]["entry_expression"])
    difference = copy.deepcopy(raw["variants"][0])
    difference.update(variant_id="D3", representation="PRE_ANCHOR_CHANGE")
    difference["entry_expression"]["input"] = {
        "op": "difference", "input": condition["input"], "lag": 5, "time_basis": "tick"}
    sequence = copy.deepcopy(raw["variants"][0])
    sequence.update(variant_id="D4", representation="SEQUENCE", entry_expression={
        "op": "sequence", "setup": condition, "trigger": condition,
        "min_lag": 1, "max_lag": 10, "time_basis": "tick"})
    raw["variants"].extend([difference, sequence])
    return raw


def test_exact_four_variants_are_requested_and_validated(tmp_path):
    from dataclasses import replace
    raw = four_variant_hypothesis()
    expanded, problems = F.expand_hypothesis(raw, expected_count=4)
    assert not problems and len(expanded) == 4
    assert F.expand_hypothesis(raw)[1]  # 기본 2~3개 정책은 유지.
    assert F.expand_hypothesis(hypothesis(), expected_count=4)[1]
    assert "Write exactly 4 variants per hypothesis" in F.generation_prompt(4, variants_per_hypothesis=4)
    source = tmp_path / "strategies.json"
    source.write_text(json.dumps({"strategies": [raw]}))
    by_date = {d: ("001",) for d in ("20260316", "20260317", "20260318")}
    calls = []
    def replay(frozen, symbols, dates, output, workers, root):
        calls.append(frozen)
        assert frozen["symbols_by_date"] == {d: list(v) for d, v in by_date.items()}
        return {"state": "BACKTEST_COMPLETE", "metrics": {"portfolio": money_portfolio(10)}}
    result = F.run(replace(request(source), strategy_count=1, variants_per_hypothesis=4,
                           symbols_by_date=by_date), tmp_path / "run", replay=replay, root=tmp_path)
    assert result["state"] == "FINAL_COMPLETE"
    assert len({f["strategy"]["strategy_id"] for f in calls}) == 4
    assert len(read_json(tmp_path / "run/04_frozen_strategies.json")["payload"]["units"]) == 4


def request(source):
    return F.FreeResearchRequest(
        spread_floor_bps=(), spread_floor_ticks=(),   # 문턱은 이 테스트의 대상이 아니다
        symbols=("001",), discovery_dates=("20260316",),
        validation_dates=("20260317",), final_dates=("20260318",),
        strategy_source=source, workers=1, refinement_rounds=0,
        exit_search=False)   # 청산 탐색은 이 테스트의 대상이 아니다


def test_default_cli_and_python_request_select_integer_money_objective():
    args = parser().parse_args(["research", "--output", "unused", "--symbol", "005930",
                               "--discovery-date", "20260421", "--validation-date", "20260422",
                               "--final-date", "20260423"])
    assert args.portfolio_mode == "fixed"
    assert args.exit_profile == "trailing1pct" and args.max_open_orders == 10 and args.close_guard is True   # 청산(2026-10-27 부터 추적 1%)·자리 상한·마감 규칙 기본값
    profile = F._request_profile(request(None))
    assert args.order_latency_ms == 100
    assert profile == K.trailing_pct_exit_profile(max_open_orders=10, close_guard=K.CLOSE_GUARD, order_latency_ms=100)
    assert K.CANONICAL == K.profile()
    assert profile["portfolio"]["initial_cash_krw"] == 10_000_000
    assert profile["portfolio"]["notional_krw"] == 1_000_000
    assert not profile["portfolio"]["fractional_shares"]
    assert profile["objective"]["metric"] == "net_pnl_krw"


def test_research_cannot_use_bps_when_portfolio_metrics_are_missing():
    assert F._objective({"state": "BACKTEST_COMPLETE", "metrics": {"net_bps_total": 99999}}) is None
    assert F._objective({"state": "BACKTEST_COMPLETE", "metrics": {
        "net_bps_total": 99999, "portfolio": money_portfolio(-100)}}) == -100


@pytest.mark.parametrize("mode", ["fixed", "compound"])
def test_resume_preserves_discovery_execution_profile(tmp_path, mode):
    from dataclasses import replace
    from framework.workflows import resume_research as R

    source = tmp_path / "strategies.json"
    source.write_text(json.dumps({"strategies": [hypothesis()]}), encoding="utf-8")
    original = replace(request(source), portfolio_mode=mode, final_dates=("20260319",),
                       refinement_judgment_dates=("20260318",), refinement_beam=2, refinement_beam_rounds=3)
    output = tmp_path / "run"

    def fake_replay(frozen, symbols, dates, output, workers, root):
        return {"state": "BACKTEST_COMPLETE", "metrics": {
            "portfolio": money_portfolio(10), "scorable": 1}}

    result = F.run(original, output, replay=fake_replay, root=tmp_path)
    assert result["state"] == "FINAL_COMPLETE"
    context = read_json(output / "00_research_context.json")
    recovered = R.request_from(context, workers=2)
    assert recovered.portfolio_mode == mode
    assert recovered.refinement_judgment_dates == original.refinement_judgment_dates
    assert (recovered.refinement_beam, recovered.refinement_beam_rounds) == (2, 3)
    assert recovered.save_discovery_equity is False
    legacy_context = json.loads(json.dumps(context))
    del legacy_context["payload"]["optimizer"]["save_discovery_equity"]
    assert R.request_from(legacy_context, workers=2).save_discovery_equity is True
    assert F._request_profile(recovered) == F._request_profile(original)
    parents = R.discovery_parents(
        read_json(output / "01_knowledge_strategies.json"),
        read_json(output / "02_discovery/discovery_artifact.json"),
        F._request_profile(recovered))
    frozen = read_json(output / "04_frozen_strategies.json")["payload"]["units"]
    assert len(parents) == 2
    assert parents == frozen


def test_campaign_counts_krw_profit_instead_of_positive_bps(tmp_path):
    from framework.config import write_json
    root = tmp_path / "runs/run_001"
    units = {
        "A": {"metrics": {"net_bps_total": 100, "portfolio": money_portfolio(-10)}},
        "B": {"metrics": {"net_bps_total": -100, "portfolio": money_portfolio(20)}},
        "C": {"metrics": {"net_bps_total": 900}},
        "D": {"metrics": {"net_bps_total": 200, "portfolio": {
            **money_portfolio(500), "state": "INCOMPLETE"}}},
        "E": {"state": "BACKTEST_ERROR", "metrics": {"portfolio": money_portfolio(999)}},
    }
    for unit in units.values():
        unit.setdefault("state", "BACKTEST_COMPLETE")
    for stage in ("05_validation/validation_artifact.json", "06_final/final_artifact.json"):
        write_json(root / stage, {"payload": {"units": units}})
    write_json(root / "03_refinement/refinement_artifact.json", {"payload": {"units": units}})
    report = C.aggregate(tmp_path, 1)
    assert report["primary_metric"] == "net_pnl_krw"
    assert report["final_positive_net_candidates"] == 1
    assert C._metrics(units["A"])["net_pnl_krw"] == -10
    assert C._metrics(units["E"])["objective_value"] is None


def test_live_refinement_export_keeps_only_requested_successes(tmp_path):
    import os
    from framework.config import write_json
    from framework.workflows import resume_research as R

    summary = {"state": "BACKTEST_COMPLETE", "metrics": {
        "portfolio": money_portfolio(10), "scorable": 1}}
    good = {"variant_id": "v1", "discovery_summary": summary}
    paths = []
    for name, state in (("good", "COMPLETE"), ("bad", "FAIL")):
        path = tmp_path / "03_refinement" / name / "optuna_study.json"
        summary_path = path.parent / "summary.json"
        write_json(summary_path, summary)
        write_json(path, {"trial_budget": 1, "trials": [{"state": state,
            "variant_id": "v1", "summary_path": str(summary_path)}]})
        paths.append(str(path.relative_to(tmp_path)))
    write_json(tmp_path / "refinement_limit_pause.json", {
        "pid": os.getpid(), "requested_limit": 2, "completed_studies": paths})

    def _run_refinement(output, parents, refined_units, runtime,
                        context_id, strategy_set_id, discovery_id):
        return R.capture_live_refinement(output, limit=2)

    frozen = _run_refinement(tmp_path, {"parent": good},
        {"good": good, "outside_limit": good}, {}, "ctx", "knowledge", "discovery")
    assert set(frozen["payload"]["units"]) == {"parent", "good"}
    artifact = read_json(tmp_path / "03_refinement/refinement_artifact.json")
    assert artifact["payload"]["excluded_failed_candidates"] == ["bad"]
    assert artifact["payload"]["processed_candidate_count"] == 2
    assert artifact["payload"]["state"] == "REFINEMENT_STOPPED_USER_LIMIT"
    assert read_json(tmp_path / "live_refinement_export.json")["frozen_artifact_id"] == frozen["artifact_id"]


def test_live_refinement_export_requires_original_frame(tmp_path):
    from framework.workflows import resume_research as R
    with pytest.raises(ValueError, match="original live Refinement frame"):
        R.capture_live_refinement(tmp_path)


def test_resume_runs_validation_final_then_oos2(tmp_path, monkeypatch):
    from framework.workflows import resume_research as R, oos2
    from framework.contracts.artifacts import create_artifact
    source = tmp_path / "strategies.json"
    source.write_text(json.dumps({"strategies": [hypothesis()]}))
    output = tmp_path / "run"
    summary = {"state": "BACKTEST_COMPLETE", "metrics": {
        "portfolio": money_portfolio(10), "scorable": 1}}
    F.run(request(source), output, replay=lambda *a: summary, root=tmp_path)
    for relative in ("research_run.json", "05_validation/validation_artifact.json",
                     "06_final/final_artifact.json"):
        (output / relative).unlink()
    calls = []
    def batch(units, symbols, dates, *args):
        calls.append(tuple(dates))
        return {key: summary for key in units}
    def extra(out, dates, root, classification_root, **kwargs):
        calls.append(tuple(dates))
        assert (out / "06_final/final_artifact.json").exists()
        return create_artifact("oos2_replay_set", {"state": "OOS2_COMPLETE", "units": {}})
    monkeypatch.setattr(F, "replay_variant_batch", batch)
    monkeypatch.setattr(oos2, "run", extra)
    nas = tmp_path / "nas"
    (nas / "20260801").mkdir(parents=True)
    context = read_json(output / "00_research_context.json")["payload"]
    runtime = context["runtime_identity"]
    monkeypatch.setattr(F, "runtime_identity", lambda: {**runtime, "framework_code_sha256": "updated"})
    with pytest.raises(ValueError, match="Original runtime mismatch"):
        R.resume(output, 2, inspect_only=True)
    frozen = read_json(output / "04_frozen_strategies.json")
    from framework.config import write_json
    write_json(output / "live_refinement_export.json", {
        "runtime_identity": runtime, "frozen_artifact_id": frozen["artifact_id"]})
    R.resume(output, 2, allow_framework_update=True,
             oos2_start="20260801", oos2_end="20260801", oos2_root=nas)
    assert calls == [tuple(context["validation_dates"]), tuple(context["final_dates"]), ("20260801",)]
    assert read_json(output / "resume_status.json")["state"] == "OOS2_COMPLETE"
    counts = read_json(output / "resume_status.json")["final_accounts"]
    assert counts["COMPLETE"] == counts["total"] > 0
    assert counts == read_json(output / "research_run.json")["payload"]["final_accounts"]


def test_strategy_accepts_multidimensional_temporal_catalog_expression():
    raw = strategy()
    raw["entry_expression"] = {
        "op": "all",
        "args": [
            raw["entry_expression"],
            {"op": "persistence", "window": 5, "min_true": 3, "time_basis": "tick",
             "condition": {"op": "compare",
                           "input": {"op": "primitive", "primitive_id": "signed_aggr_flow_20"},
                           "comparator": ">", "value": "UNRESOLVED:flow_q"}},
        ],
    }
    raw["parameters"].append(
        {"name": "flow_q", "kind": "rolling_quantile", "values": [0.4, 0.7]})

    checked, problems = F.validate_strategy(raw)

    assert problems == []
    assert checked is not None
    assert {item["name"] for item in checked["parameters"]} == {"imbalance_q", "flow_q"}


def test_only_non_executable_or_future_unsafe_shapes_are_rejected():
    raw = strategy()
    raw["entry_expression"]["input"]["primitive_id"] = "future_best_ask"

    checked, problems = F.validate_strategy(raw)

    assert checked is None
    assert any("Catalog" in problem or "DSL" in problem for problem in problems)


def test_dates_must_be_disjoint():
    with pytest.raises(ValueError, match="겹친다"):
        F._validate_dates(F.FreeResearchRequest(
            symbols=("001",), discovery_dates=("20260316",),
            validation_dates=("20260316",), final_dates=("20260318",)))


def test_dates_must_be_chronological():
    with pytest.raises(ValueError, match="앞서야"):
        F._validate_dates(F.FreeResearchRequest(
            symbols=("001",), discovery_dates=("20260318",),
            validation_dates=("20260317",), final_dates=("20260319",)))


def test_dates_must_use_yyyymmdd():
    with pytest.raises(ValueError, match="YYYYMMDD"):
        F._validate_dates(F.FreeResearchRequest(
            symbols=("001",), discovery_dates=("2026-03-16",),
            validation_dates=("20260317",), final_dates=("20260318",)))


@pytest.mark.parametrize("dates", [("bad-date",), ("20260230",), ("2026031",),
    ("20260228",), ("20260321",), ("20260305", "20260321")])
def test_judgment_dates_require_valid_format_and_chronological_range(dates):
    with pytest.raises(ValueError):
        F._validate_dates(F.FreeResearchRequest(symbols=("001",),
            discovery_dates=("20260301",), validation_dates=("20260310",),
            final_dates=("20260320",), refinement_judgment_dates=dates))


@pytest.mark.parametrize("dates", [("20260305",), ("20260315",)])
def test_judgment_dates_between_discovery_and_final_are_allowed(dates):
    F._validate_dates(F.FreeResearchRequest(symbols=("001",),
        discovery_dates=("20260301",), validation_dates=("20260310",),
        final_dates=("20260320",), refinement_judgment_dates=dates))


def test_refinement_rounds_are_bounded_to_ten():
    configured = F.FreeResearchRequest(
        symbols=("001",), discovery_dates=("20260316",),
        validation_dates=("20260317",), final_dates=("20260318",),
        refinement_rounds=11)

    with pytest.raises(ValueError, match="0..10"):
        F._validate_refinement(configured)


def test_cli_exposes_supported_commands():
    subparsers = next(action for action in parser()._actions
                      if isinstance(action, argparse._SubParsersAction))

    assert set(subparsers.choices) == {"research", "result", "common-stock-cache", "memory", "experience", "compose"}
    with pytest.raises(SystemExit):
        parser().parse_args(["pre-validation"])


def test_execution_grid_is_rejected_because_canonical_execution_is_fixed():
    raw = strategy()
    raw["execution_grid"] = {"exit_model": ["BID1_MARKET"]}

    checked, problems = F.validate_strategy(raw)

    assert checked is None
    assert any("execution_grid" in problem for problem in problems)


def test_raw_inputs_and_structural_entry_parameters_are_searchable():
    raw = strategy()
    raw["entry_expression"] = {
        "op": "compare",
        "input": {
            "op": "rolling_mean",
            "input": {"op": "raw", "field": "bid_qty", "level": "UNRESOLVED:level"},
            "window": "UNRESOLVED:window",
            "time_basis": "tick",
        },
        "comparator": ">",
        "value": "UNRESOLVED:quantity_q",
    }
    raw["parameters"] = [
        {"name": "level", "kind": "literal", "values": [1, 10]},
        {"name": "window", "kind": "literal", "values": [5, 20]},
        {"name": "quantity_q", "kind": "rolling_quantile", "values": [0.5, 0.9]},
    ]

    checked, problems = F.validate_strategy(raw)

    assert problems == []
    assert checked is not None
    assert F._grid_size(checked) == 8
    first_parameters = {"level": 1, "window": 5, "quantity_q": 0.5}
    signal = F._contract(checked, first_parameters)["entry_program"]["signal"]
    assert signal["input"]["input"]["level"] == 1


def test_fractional_clock_lag_is_a_searchable_entry_parameter():
    raw = strategy()
    raw["entry_expression"]["input"] = {
        "op": "difference",
        "input": {"op": "raw", "field": "bid_price", "level": 1},
        "lag": "UNRESOLVED:clock_lag",
        "time_basis": "clock",
    }
    raw["parameters"].append(
        {"name": "clock_lag", "kind": "literal", "values": [0.25, 1.5]})

    checked, problems = F.validate_strategy(raw)

    assert problems == []
    assert checked is not None


def test_invalid_rolling_window_is_rejected_before_backtest():
    raw = strategy()
    raw["entry_expression"]["input"] = {
        "op": "rolling_mean",
        "input": {"op": "raw", "field": "bid_qty", "level": 1},
        "window": "UNRESOLVED:window",
        "time_basis": "tick",
    }
    raw["parameters"].append(
        {"name": "window", "kind": "literal", "values": [0]})

    checked, problems = F.validate_strategy(raw)

    assert checked is None
    assert any("window는 1 이상" in problem for problem in problems)


def test_canonical_passes_strategy_entry_rest_to_ledger(tmp_path, monkeypatch):
    captured = {}

    def fake_build_ledger(**kwargs):
        captured.update(kwargs)
        return {"errors": []}

    monkeypatch.setattr(K.ledger, "build_ledger", fake_build_ledger)
    profile = dict(K.CANONICAL)
    profile["entry"] = {**profile["entry"], "max_rest_seconds": 3.0, "max_rest_ticks": 17}

    template = {"entry_program": {"signal": {
        "op": "compare", "input": {"op": "primitive", "primitive_id": "book_imbalance"},
        "comparator": ">", "value": 0.0,
    }}}
    manifest = K.run_backtest(
        {"KS001": template}, {"KS001": ()}, (), tmp_path / "ledger.parquet",
        canonical=profile,
    )

    assert captured["entry_max_rest_seconds"] == 3.0
    assert captured["entry_max_rest_ticks"] == 17
    assert manifest["contract_sha256"]["KS001"] == contract.contract_hash(template)
    assert len(manifest["contracts_sha256"]) == 64


def test_discovery_freezes_best_net_and_validation_cannot_change_final(tmp_path):
    source = tmp_path / "strategies.json"
    source.write_text(json.dumps({"strategies": [hypothesis()]}), encoding="utf-8")
    calls = []

    def fake_replay(frozen, symbols, dates, output, workers, root):
        calls.append({"q": frozen["parameters"]["imbalance_q"],
                      "dates": tuple(dates), "frozen": frozen})
        q = float(frozen["parameters"]["imbalance_q"])
        if tuple(dates) == ("20260316",):
            net = q * 100.0
        elif tuple(dates) == ("20260317",):
            net = -999.0
        else:
            net = 7.0
        return {"state": "BACKTEST_COMPLETE",
                "metrics": {"net_bps_total": -net, "scorable": 2, "portfolio": money_portfolio(net)}}

    result = F.run(request(source), tmp_path / "run", replay=fake_replay, root=tmp_path)

    assert result["state"] == "FINAL_COMPLETE"
    refinement = read_json(tmp_path / "run" / "03_refinement" / "refinement_artifact.json")
    assert refinement["payload"]["state"] == "REFINEMENT_SKIPPED"
    frozen = read_json(tmp_path / "run" / "04_frozen_strategies.json")
    assert frozen["payload"]["units"]["KS001__D1"]["parameters"]["imbalance_q"] == 0.8
    # variant 2개 × 격자 2칸 = 발굴 4회, 그 뒤 검증·최종이 variant마다 한 번씩.
    assert [call["dates"] for call in calls] == [
        ("20260316",), ("20260316",), ("20260316",), ("20260316",),
        ("20260317",), ("20260317",), ("20260318",), ("20260318",)]
    assert calls[-2]["frozen"]["strategy"]["strategy_id"] == "KS001__D1"
    assert calls[-4]["frozen"] == calls[-2]["frozen"]
    final = read_json(tmp_path / "run" / "06_final" / "final_artifact.json")
    assert final["payload"]["validation_used_for_selection"] is False
    context = read_json(tmp_path / "run" / "00_research_context.json")
    assert context["payload"]["constraints"] == [
        "DECISION_TIME_CAUSAL_INPUTS_ONLY",
        "ACTUAL_BID_ASK_AND_EXPLICIT_23BPS",
        "DISJOINT_DISCOVERY_VALIDATION_FINAL_DATES",
        "REFINEMENT_FEEDBACK_USES_DISCOVERY_ONLY",
        "REFINEMENT_PARENT_SELECTION_USES_VALIDATION",
        "FULL_STRATEGY_FROZEN_BEFORE_FINAL",
        "LONG_ONLY",
        "CANONICAL_ENTRY_AND_DISCOVERY_SELECTED_EXIT",
    ]
    assert context["payload"]["search_space"] == "ENTRY_CONDITION_AND_ITS_PARAMETERS_ONLY"
    assert context["payload"]["optimizer"] == {
        "name": "OPTUNA",
        "save_discovery_equity": False,
        "trials_per_strategy": 50,
        "spread_floor_bps": [], "spread_floor_quantiles": [], "spread_floor_ticks": [],
        "activity_floor_per_minute": [],
        "processes": 4,
        "seed": 1729,
        "objective": "DISCOVERY_NET_PNL_KRW",
        "execution_profile": K.trailing_pct_exit_profile(max_open_orders=10, close_guard=K.CLOSE_GUARD, order_latency_ms=100),
        "exit_search": {"enabled": False},
    }
    assert len(context["payload"]["runtime_identity"]["framework_code_sha256"]) == 64
    assert context["payload"]["runtime_identity"]["dependencies"]["optuna"]
    discovery = read_json(tmp_path / "run" / "02_discovery" / "discovery_artifact.json")
    unit = discovery["payload"]["units"]["KS001__D1"]
    assert unit["optimizer"] == "OPTUNA"
    assert unit["sampler"] == "GridSampler"
    assert unit["completed_trials"] == 2
    assert (tmp_path / "run" / "02_discovery" / "units" / "KS001__D1" /
            "optuna_journal.log").exists()


def test_discovery_never_freezes_a_failed_replay_over_a_negative_complete_one(tmp_path):
    source = tmp_path / "strategies.json"
    source.write_text(json.dumps({"strategies": [hypothesis()]}), encoding="utf-8")

    def fake_replay(frozen, symbols, dates, output, workers, root):
        q = float(frozen["parameters"]["imbalance_q"])
        if tuple(dates) == ("20260316",) and q == 0.8:
            return {"state": "BACKTEST_ERROR", "errors": ["broken"]}
        return {"state": "BACKTEST_COMPLETE",
                "metrics": {"net_bps_total": -10.0, "scorable": 1, "portfolio": money_portfolio(-10.0)}}

    F.run(request(source), tmp_path / "run", replay=fake_replay, root=tmp_path)

    frozen = read_json(tmp_path / "run" / "04_frozen_strategies.json")
    assert frozen["payload"]["units"]["KS001__D1"]["parameters"]["imbalance_q"] == 0.3


def test_optuna_enumerates_the_whole_grid_and_rejects_one_over_the_cap(tmp_path):
    def fake_replay(frozen, symbols, dates, output, workers, root):
        calls.append(tuple(dates))
        return {"state": "BACKTEST_COMPLETE", "metrics": {
            "net_bps_total": float(frozen["parameters"]["imbalance_q"]), "scorable": 1,
            "portfolio": money_portfolio(float(frozen["parameters"]["imbalance_q"])),
        }}

    def configured(source):
        return F.FreeResearchRequest(
            spread_floor_bps=(), spread_floor_ticks=(),   # 문턱은 이 테스트의 대상이 아니다
            symbols=("001",), discovery_dates=("20260316",),
            validation_dates=("20260317",), final_dates=("20260318",),
            strategy_source=source, workers=1, trials_per_strategy=3,
            optuna_processes=2, optuna_seed=11, refinement_rounds=0,
            exit_search=False)   # 청산 탐색은 이 테스트의 대상이 아니다

    calls = []
    over = tmp_path / "over.json"
    over.write_text(json.dumps({"strategies": [hypothesis(tuple(i / 10 for i in range(9)))]}),
                    encoding="utf-8")
    F.run(configured(over), tmp_path / "over_run", replay=fake_replay, root=tmp_path)
    rejected = read_json(tmp_path / "over_run" / "01_knowledge_strategies.json")
    payload = rejected["payload"]
    assert payload["state"] == "NO_EXECUTABLE_STRATEGY"
    assert any("격자가 9칸" in problem
               for item in payload["rejected"] for problem in item["problems"])
    assert calls == []

    source = tmp_path / "strategies.json"
    source.write_text(json.dumps({"strategies": [hypothesis((0.3, 0.6, 0.9))]}),
                      encoding="utf-8")
    output = tmp_path / "run"
    F.run(configured(source), output, replay=fake_replay, root=tmp_path)

    snapshot = read_json(output / "02_discovery" / "units" / "KS001__D1" /
                         "optuna_study.json")
    assert snapshot["sampler"] == "GridSampler"
    assert snapshot["trial_budget"] == 3
    assert len(snapshot["trials"]) == 3
    # 전수라서 격자의 세 점이 정확히 한 번씩 나온다.
    assert sorted(trial["parameters"]["imbalance_q"]
                  for trial in snapshot["trials"]) == [0.3, 0.6, 0.9]
    # variant 2개가 같은 격자 3칸을 각각 전수로 돈다.
    assert len([dates for dates in calls if dates == ("20260316",)]) == 6

    calls.clear()
    F.run(configured(source), output, replay=fake_replay, root=tmp_path)
    assert ("20260316",) not in calls


def test_optuna_refuses_resume_with_a_different_discovery_scope(tmp_path):
    source = tmp_path / "strategies.json"
    source.write_text(json.dumps({"strategies": [hypothesis()]}), encoding="utf-8")

    def fake_replay(frozen, symbols, dates, output, workers, root):
        return {"state": "BACKTEST_COMPLETE", "metrics": {
            "net_bps_total": 1.0, "scorable": 1, "portfolio": money_portfolio(1.0),
        }}

    output = tmp_path / "run"
    F.run(request(source), output, replay=fake_replay, root=tmp_path)
    changed = F.FreeResearchRequest(
        spread_floor_bps=(), spread_floor_ticks=(),   # 문턱은 이 테스트의 대상이 아니다
        symbols=("002",), discovery_dates=("20260316",),
        validation_dates=("20260317",), final_dates=("20260318",),
        strategy_source=source, workers=1, refinement_rounds=0)

    with pytest.raises(ValueError, match="discovery_scope_sha256"):
        F.run(changed, output, replay=fake_replay, root=tmp_path)


@pytest.mark.parametrize("rounds,beam", [(1, 1), (2, 1), (2, 2)])
def test_refinement_uses_discovery_reoptimizes_and_freezes_before_validation(
        tmp_path, monkeypatch, rounds, beam):
    source = tmp_path / "strategies.json"
    source.write_text(json.dumps({"strategies": [hypothesis()]}), encoding="utf-8")
    calls = []

    def fake_replay(frozen, symbols, dates, output, workers, root):
        if "__R" in frozen["strategy"]["strategy_id"] and tuple(dates) == ("20260316",):
            assert read_json(output.parent.parent / "strategy.json") == frozen["strategy"]
        if "__R02" in frozen["strategy"]["strategy_id"] and tuple(dates) == ("20260316",):
            first = tmp_path / "run/03_refinement/rounds/01"
            assert not list(first.glob("*/*/judgment/*/orders.parquet"))
            for snapshot in first.glob("*/*/candidates/*/frozen_strategy.json"):
                portfolio = read_json(snapshot)["discovery_summary"]["metrics"]["portfolio"]
                assert Path(portfolio["artifacts"]["orders"]).is_file()
        calls.append({
            "strategy_id": frozen["strategy"]["strategy_id"],
            "dates": tuple(dates),
            "frozen": frozen,
        })
        q = float(frozen["parameters"]["imbalance_q"])
        output.mkdir(parents=True, exist_ok=True)
        orders = output / "orders.parquet"
        orders.write_bytes(b"orders")
        return {"state": "BACKTEST_COMPLETE", "dates": list(dates), "metrics": {
            "net_bps_total": -q * 100.0,
            "portfolio": {**money_portfolio(q * 100.0), "artifacts": {"orders": str(orders)}},
            "scorable": 50, "fills": 50,
        }}

    monkeypatch.setattr(
        F,
        "_refinement_loss_profile",
        lambda frozen, population, root, cache=None: (
            {"decision_summary": {"rows": 10}, "population": population},
            {"population": population, "ledger": "fake.parquet",
             "ledger_sha256": "a" * 64, "rows": 10},
        ),
    )

    def fake_refinement_agent(*args, **kwargs):
        response = {
            "state": "READY",
            "feedback": {"state": "FEEDBACK_READY"},
            "payload": {"state": "PROPOSED", "proposals": [{
                "hypothesis": "negative imbalance reversal",
                "mechanism": "loss-side imbalance reversal",
                "rival_explanation": "fewer decisions",
                "change_prediction": {"fills": "SAME", "fill_rate": "DOWN"},
                "path_prediction": {
                    "bid_move_bps": "POSITIVE_UNDER_COST", "fill_slippage_bps": "NEUTRAL",
                    "fill_rate": "LOW", "fill_spread_selection": "SAME",
                    "fill_opportunity_selection": "MORE", "loss_kind": "ROSE_THEN_LOST"},
                "evidence_features": ["book_imbalance"],
                "entry_expression": {
                    "op": "compare",
                    "input": {"op": "primitive", "primitive_id": "book_imbalance"},
                    "comparator": "<",
                    "value": "UNRESOLVED:imbalance_q",
                },
            }]},
            "validation": {"feedback": {"ok": True}, "hypotheses": {"ok": True}},
            "agent_invocations": [],
            "config": {"max_proposals": beam},
        }
        if beam == 2:
            proposals = response["payload"]["proposals"]
            proposals.append({**proposals[0], "entry_expression": {
                **proposals[0]["entry_expression"], "comparator": "<="}})
        return response

    monkeypatch.setattr(F.refinement_agent, "run", fake_refinement_agent)
    configured = F.FreeResearchRequest(
        symbols=("001",), discovery_dates=("20260316",),
        validation_dates=("20260317",), final_dates=("20260318",),
        strategy_source=source, workers=1, refinement_rounds=rounds,
        refinement_max_proposals=beam, refinement_beam=beam,
        spread_floor_bps=(), spread_floor_ticks=(),   # 문턱은 이 테스트의 대상이 아니다
    )

    result = F.run(configured, tmp_path / "run", replay=fake_replay, root=tmp_path)

    assert result["state"] == "FINAL_COMPLETE"
    refinement = read_json(
        tmp_path / "run" / "03_refinement" / "refinement_artifact.json")
    assert refinement["kind"] == "refined_strategy_set"
    assert refinement["payload"]["state"] == "REFINEMENT_COMPLETE"
    # variant 2개가 각각 두 population으로 갈라져 자식 4개가 된다.
    expected_count = 4 * beam + (rounds - 1) * 4 * beam ** 2
    assert refinement["payload"]["refined_candidate_count"] == expected_count
    assert refinement["payload"]["parent_retained_count"] == 2
    history = F.agent_memory.load(tmp_path / "agent_memory.json")
    assert history == F.agent_memory.build_entries(tmp_path / "run")
    refined = [item for item in history if item.get("parent_unit")]
    assert len(refined) == expected_count
    assert all(item["experience"]["rival"] == "fewer decisions" for item in refined)
    assert all(item["validation_dates"] == ["20260317"] for item in history)
    saved = list((tmp_path / "run/03_refinement").rglob("frozen_strategy.json"))
    assert len(saved) == expected_count
    for path in saved:
        value = read_json(path)
        assert value == refinement["payload"]["units"][value["strategy"]["strategy_id"]]
        opt = read_json(path.parent / "optimization.json")["optimization"]
        for trial in opt["candidates"]:
            orders = Path(trial["summary"]["metrics"]["portfolio"]["artifacts"]["orders"])
            assert orders.exists() == (trial["variant_id"] == value["variant_id"])
    events = [json.loads(line) for line in (tmp_path / "run/trajectory.jsonl").read_text().splitlines()]
    cleanups = [e for e in events if e["event"] == "refinement_round_cleanup"]
    assert [e["round"] for e in cleanups] == list(range(1, rounds + 1))
    for cleanup in cleanups:
        assert cleanup["removed_files"] > 0
        assert cleanup["removed_bytes"] == len(b"orders") * cleanup["removed_files"]
    assert not list((tmp_path / "run/03_refinement").glob("rounds/*/*/*/judgment/*/orders.parquet"))
    assert list((tmp_path / "run/06_final").rglob("orders.parquet"))
    parents = {"KS001__D1", "KS001__D2"}
    children = {f"{parent}{suffix}__R{r:02d}__{population}{rank:02d}" for parent in parents
                for r in range(1, rounds + 1) for population in ("AD", "FO")
                for rank in range(1, beam + 1)
                for suffix in (["__B01_01", "__B01_02"] if r == 2 and beam == 2 else [""])}
    if rounds == 2:
        results = list((tmp_path / "run/03_refinement/rounds/02").rglob("agent_result.json"))
        assert len({read_json(path)["parent_strategy_id"] for path in results}) == 4 * beam
        from framework import research_graph as graph
        edges = graph.query(tmp_path / "run")["edges"]
        descendants = [e["source"] for e in edges if e["relation"] == "refined_from"]
        assert len(descendants) == len(set(descendants)) == expected_count
        trace = graph.strategy_trace(tmp_path / "run", sorted(children)[0])
        assert trace["refinements"][0]["hypothesis"]["change_prediction"]["fills"] == "SAME"
        assert "entry_expression" in trace["refinements"][0]["changes"]
        for stage in ("03_refinement", "05_validation", "06_final"):
            scores = trace["change_prediction_summary"][stage]
            assert scores["hits"] == scores["measurable"] == scores["unmeasurable"] == 1
    assert set(refinement["payload"]["units"]) == parents | children
    frozen = read_json(tmp_path / "run" / "04_frozen_strategies.json")
    assert frozen["parents"]["refined_strategy_set"] == refinement["artifact_id"]
    assert frozen["payload"]["frozen_before_validation"] is (rounds == 1)
    assert frozen["payload"]["frozen_before_final"] is True
    assert refinement["payload"]["validation_used_during_refinement"] is (rounds > 1)
    assert not any(b["judgment"] for b in refinement["payload"]["rounds"][-1]["branches"])
    assert len([c for c in calls if c["dates"] == ("20260317",)]) == len(parents | children)
    validation_ids = {
        call["strategy_id"] for call in calls if call["dates"] == ("20260317",)}
    final_ids = {
        call["strategy_id"] for call in calls if call["dates"] == ("20260318",)}
    assert validation_ids == final_ids == set(refinement["payload"]["units"])
    assert all(call["dates"] == ("20260316",) for call in calls[:12])
    final = read_json(tmp_path / "run" / "06_final" / "final_artifact.json")
    assert final["payload"]["validation_used_for_selection"] is False


def test_cli_accepts_optuna_settings():
    args = parser().parse_args([
        "research", "--output", "run", "--symbol", "005930",
        "--discovery-date", "20260828", "--validation-date", "20260829",
        "--final-date", "20260831", "--trials-per-strategy", "12",
        "--optuna-processes", "3", "--optuna-seed", "77",
        "--refinement-rounds", "2", "--refinement-max-proposals", "4",
        "--refinement-population", "FILLED_ONLY",
    ])

    assert args.trials_per_strategy == 12
    assert args.optuna_processes == 3
    assert args.optuna_seed == 77
    assert args.refinement_rounds == 2
    assert args.refinement_max_proposals == 4
    assert args.refinement_population == ["FILLED_ONLY"]


@pytest.mark.parametrize("repair_succeeds", [True, False])
def test_bad_operator_is_repaired_or_skipped_without_losing_valid_hypotheses(tmp_path, repair_succeeds):
    import copy
    from dataclasses import replace
    good = hypothesis()
    bad = copy.deepcopy(good)
    bad["strategy_id"] = "KS002"
    bad["variants"][0]["entry_expression"]["input"]["op"] = "unknown_operator"
    repaired = copy.deepcopy(good)
    repaired["strategy_id"] = "KS002"
    roles = []
    class FakeRunner:
        def run(self, **kwargs):
            roles.append(kwargs["role"])
            if kwargs["role"] == "knowledge_strategy_generation":
                return {"strategies": [good, bad]}
            assert "unknown_operator" in kwargs["prompt"]
            return {"strategies": [repaired if repair_succeeds else bad]}
    calls = []
    def replay(frozen, symbols, dates, output, workers, root):
        calls.append(frozen["strategy"]["strategy_id"])
        return {"state": "BACKTEST_COMPLETE", "metrics": {"portfolio": money_portfolio(10)}}
    result = F.run(replace(request(None), strategy_count=2, variants_per_hypothesis=2),
                   tmp_path, runner=FakeRunner(), replay=replay, root=tmp_path)
    assert result["state"] == "FINAL_COMPLETE"
    saved = read_json(tmp_path / "01_knowledge_strategies.json")["payload"]
    assert len(saved["strategies"]) == (4 if repair_succeeds else 2)
    assert len(saved["rejected"]) == (0 if repair_succeeds else 1)
    assert roles.count("knowledge_strategy_repair") == (1 if repair_succeeds else 2)
    assert {k for k in calls if k.startswith("KS001")} == {"KS001__D1", "KS001__D2"}
    assert list(tmp_path.glob("strategy_agent_repair_*.json"))


def test_generation_is_asked_again_once_when_the_strategies_list_is_missing(tmp_path):
    from dataclasses import replace
    answers = [hypothesis(), {"strategies": [hypothesis()]}]   # 처음엔 전략 하나만 해독된 응답
    class FakeRunner:
        def run(self, **kwargs):
            return answers.pop(0) if kwargs["role"] == "knowledge_strategy_generation" else {"strategies": []}
    def replay(frozen, symbols, dates, output, workers, root):
        return {"state": "BACKTEST_COMPLETE", "metrics": {"portfolio": money_portfolio(10)}}
    result = F.run(replace(request(None), strategy_count=1, variants_per_hypothesis=2),
                   tmp_path, runner=FakeRunner(), replay=replay, root=tmp_path)
    assert result["state"] == "FINAL_COMPLETE" and not answers


def test_market_discovery_only_scans_discovery_members_and_reaches_agent(tmp_path, monkeypatch):
    from dataclasses import replace
    import numpy as np
    from framework import market_discovery as md

    loaded, prompts = [], []
    def load(symbol, date, root):
        loaded.append((symbol, date))
        ticks = np.arange(500)
        return {"bid_price": np.tile([100, 99], (500, 1)), "ask_price": np.tile([101, 102], (500, 1)),
                "bid_qty": np.column_stack((ticks + 1, ticks)), "ask_qty": np.ones((500, 2)),
                "time_s": ticks.astype(float), "local_time": ticks,
                "buy_volume": np.zeros(500), "sell_volume": np.zeros(500)}, root
    monkeypatch.setattr(md.data, "load", load)
    class Runner:
        def run(self, **kwargs):
            if kwargs["role"] == "knowledge_strategy_generation":
                prompts.append(kwargs["prompt"])
                return {"strategies": [hypothesis()]}
            return {"strategies": []}
    def replay(*args):
        return {"state": "BACKTEST_COMPLETE", "metrics": {"portfolio": money_portfolio(10)}}
    configured = replace(request(None), strategy_count=1, market_discovery=True,
                         symbols=("001", "002"), discovery_symbols=("001",),
                         symbols_by_date={"20260316": ("000001", "000002"), "20260317": ("000002",),
                                          "20260318": ("000002",)})
    F.run(configured, tmp_path, runner=Runner(), replay=replay, root=tmp_path)
    report = read_json(tmp_path / "market_discovery.json")
    assert loaded == [("000001", "20260316")]
    assert report["patterns"] and json.dumps(report, sort_keys=True) in prompts[0]
    assert "signed_aggr_flow_20" not in report["feature_symbol_days"]
    row = report["patterns"][0]
    assert row["changes"]["book_imbalance"] == [1, 1]
    assert row["occurrences"] == row["observed_windows"] == 11
    assert row["examples"][0]["anchor_tick"] == 60


def test_market_discovery_paths_ignore_later_ticks_and_missing_samples():
    import numpy as np
    from framework import market_discovery as md
    values = np.arange(200, dtype=float)
    anchors, codes = md._paths(values, 20)
    values[61:] = np.nan
    assert anchors[0] == 60
    assert md._paths(values, 20)[1].tolist() == [codes[0], -1, -1, -1]


def test_saved_agent_response_is_bound_to_the_generation_request(tmp_path):
    class FakeRunner:
        def run(self, **kwargs):
            return {"strategies": [hypothesis()]}

    configured = F.FreeResearchRequest(
        symbols=("001",), discovery_dates=("20260316",),
        validation_dates=("20260317",), final_dates=("20260318",),
        strategy_count=1)
    F._load_or_generate(configured, tmp_path, FakeRunner())
    changed = F.FreeResearchRequest(
        symbols=("001",), discovery_dates=("20260316",),
        validation_dates=("20260317",), final_dates=("20260318",),
        strategy_count=2)

    with pytest.raises(ValueError, match="prompt/model identity"):
        F._load_or_generate(changed, tmp_path, FakeRunner())


def test_campaign_reads_the_canonical_fills_metric():
    measured = C._metrics({"state": "BACKTEST_COMPLETE", "metrics": {
        "scorable": 9, "fills": 4, "fill_rate": 4 / 9,
    }})

    assert measured["decisions"] == 9
    assert measured["fills"] == 4


def test_spread_floor_gate_wraps_every_variant_and_children_keep_it():
    grid = (25.0, 30.0)
    variants, problems = F.expand_hypothesis(hypothesis())
    assert not problems and len(variants) == 2
    gated = [F.with_spread_floor(v, grid) for v in variants]
    for g in gated:
        ok, p2 = F.validate_strategy(g)
        assert ok, p2
        # 원식이 all 로 감싸이고 문턱 조건이 붙는다
        assert g["entry_expression"]["op"] == "all"
        assert "spread_floor" in F._placeholder_names(g["entry_expression"])
        names = [x["name"] for x in g["parameters"]]
        assert names[-1] == "spread_floor"
        assert g["parameters"][-1]["values"] == F.spread_floor_grid(grid)
        # 게이트는 프레임워크 claim 으로 계보에 남고, 게이트 노드도 그 claim 을 선언한다
        assert any(c["claim_id"] == "CS" for c in g["claims"])
        assert g["entry_expression"]["args"][1]["claim_ids"] == ["CS"]
    # 표현 검사는 감싸기 전에 끝났으므로 PERSISTENCE 변형도 살아 있다
    assert {g["representation"] for g in gated} == {"LEVEL", "PERSISTENCE"}
    # 두 번 감싸지 않는다
    again = F.with_spread_floor(gated[0], grid)
    assert again["entry_expression"] == gated[0]["entry_expression"]
    assert [x["name"] for x in again["parameters"]].count("spread_floor") == 1

    # 정제 자식: 제안이 문턱을 빼도 부모가 갖고 있으면 다시 붙는다
    parent = {"strategy": gated[0]}
    proposal = {"hypothesis": "child", "mechanism": "m",
                "entry_expression": {"op": "compare",
                                     "input": {"op": "primitive", "primitive_id": "book_imbalance"},
                                     "comparator": ">", "value": "UNRESOLVED:imbalance_q"},
                "path_prediction": dict(PREDICTION)}
    child, p3 = F._refined_strategy(parent, proposal, "KS001__D1__R01__FO01")
    assert child, p3
    assert "spread_floor" in F._placeholder_names(child["entry_expression"])
    assert {x["name"] for x in child["parameters"]} == {"imbalance_q", "spread_floor"}


def test_sum_of_zscores_takes_a_literal_but_a_ratio_does_not():
    def P(n):
        return {"op": "primitive", "primitive_id": n}

    def Z(n):
        return {"op": "rolling_zscore", "input": P(n), "window": 100, "min_observations": 100,
                "time_basis": "tick"}
    pred = dict(PREDICTION)
    def check(target):
        raw = {"strategy_id": "X", "title": "t", "rationale": "r",
               "entry_expression": {"op": "compare", "input": target, "comparator": ">",
                                    "value": "UNRESOLVED:p"},
               "parameters": [{"name": "p", "kind": "literal", "values": [0.0, 0.5]}],
               "path_prediction": pred}
        ok, _ = F.validate_strategy(raw)
        return bool(ok)
    assert check({"op": "add", "left": Z("vol_flow"), "right": Z("book_imbalance")})
    assert check({"op": "absolute", "input": {"op": "subtract", "left": Z("vol_flow"), "right": Z("book_imbalance")}})
    assert not check({"op": "ratio", "numerator": P("bid_depth_total_5"), "denominator": P("ask_depth_total_5"),
                      "zero_policy": "nan"})


def test_generation_prompt_uses_only_v2_prediction_vocabulary():
    prompt = F.generation_prompt(2, 9)
    assert "entry_spread" not in prompt and "TYPICAL" not in prompt
    for field in F.PA.FIELDS:
        assert field in prompt


def test_run_rejects_a_date_directory_made_of_synthesized_files(tmp_path):
    (tmp_path / "20260318").mkdir()
    (tmp_path / "20260318" / "001_synthesized_20260318.parquet").write_bytes(b"")
    source = tmp_path / "strategies.json"
    source.write_text(json.dumps({"strategies": [hypothesis()]}), encoding="utf-8")
    with pytest.raises(ValueError, match="합성 데이터"):
        F.run(request(source), tmp_path / "run", replay=lambda *a, **k: {"state": "BACKTEST_COMPLETE",
              "metrics": {"net_bps_total": 1.0, "scorable": 1}}, root=tmp_path)


def test_one_rolling_quantile_name_binds_to_one_input_only():
    def P(n):
        return {"op": "primitive", "primitive_id": n}

    def raw(kind):
        return {"strategy_id": "X", "title": "t", "rationale": "r",
                "entry_expression": {"op": "all", "args": [
                    {"op": "compare", "input": P("book_imbalance"), "comparator": ">", "value": "UNRESOLVED:q"},
                    {"op": "compare", "input": P("signed_aggr_flow_20"), "comparator": ">", "value": "UNRESOLVED:q"}]},
                "parameters": [{"name": "q", "kind": kind, "values": [0.7, 0.9] if kind == "rolling_quantile" else [0.1, 0.2]}],
                "path_prediction": dict(PREDICTION)}
    ok, problems = F.validate_strategy(raw("rolling_quantile"))
    assert ok is None and any("서로 다른 입력" in p for p in problems)
    ok, _ = F.validate_strategy(raw("literal"))     # 같은 숫자는 어디에 붙어도 같은 뜻
    assert ok


def test_exit_profile_switch_selects_the_ask1_profile():
    from dataclasses import replace
    from framework import canonical as K
    args = parser().parse_args(["research", "--output", "unused", "--symbol", "005930",
                               "--discovery-date", "20260421", "--validation-date", "20260422",
                               "--final-date", "20260423", "--exit-profile", "ask1"])
    assert args.exit_profile == "ask1"
    assert F._request_profile(request(None))["profile_id"] == K.TRAILING_PCT_EXIT_PROFILE_ID   # 기본값 (2026-10-27)
    assert F._request_profile(replace(request(None), exit_profile="trailing"))["profile_id"] == K.PROFILE_ID
    ask1 = F._request_profile(replace(request(None), exit_profile="ask1"))
    assert ask1["profile_id"] == K.ASK1_EXIT_PROFILE_ID
    assert ask1["exit"]["posted_at_entry"] is True
    with pytest.raises(ValueError):
        F._request_profile(replace(request(None), exit_profile="x"))


def test_each_cited_claim_is_tagged_on_a_boolean_node():
    import copy
    ok, problems = F.expand_hypothesis(hypothesis())
    assert ok and not problems
    # 태그를 빼면 자기 선언이 없다
    raw = hypothesis()
    del raw["variants"][0]["entry_expression"]["claim_ids"]
    _, problems = F.expand_hypothesis(raw)
    assert any("claim_ids를 달지 않았다" in p for p in problems)
    # 인용 안 한 claim 을 달면 안 된다
    raw = hypothesis()
    raw["variants"][0]["entry_expression"]["claim_ids"] = ["C1", "C9"]
    _, problems = F.expand_hypothesis(raw)
    assert any("인용하지 않은 claim" in p for p in problems)
    # 숫자 노드에는 못 단다
    raw = hypothesis()
    expr = raw["variants"][0]["entry_expression"]
    expr["input"]["claim_ids"] = ["C1"]
    _, problems = F.expand_hypothesis(raw)
    assert any("불리언 노드가 아닌" in p for p in problems)
    # 태그는 계약에 그대로 남아 재구성 검사가 읽을 수 있다
    expanded, _ = F.expand_hypothesis(hypothesis())
    signal = F._contract(expanded[0], {"imbalance_q": 0.3})["entry_program"]["signal"]
    assert signal["claim_ids"] == ["C1"]
    assert "claim_ids" in json.dumps(F.generation_prompt(2, 9))


def test_claim_state_is_required_raw_only_and_directed():
    import copy
    ok, problems = F.expand_hypothesis(hypothesis())
    assert ok and not problems
    raw = hypothesis(); del raw["claims"][0]["state"]
    assert any("state가 없거나" in p for p in F.expand_hypothesis(raw)[1])
    raw = hypothesis(); raw["claims"][0]["state"]["direction"] = "up"
    assert any("direction" in p for p in F.expand_hypothesis(raw)[1])
    raw = hypothesis()
    raw["claims"][0]["state"]["expression"] = {"op": "primitive", "primitive_id": "book_imbalance"}
    assert any("raw 입력만" in p for p in F.expand_hypothesis(raw)[1])
    assert "state" in json.dumps(F.generation_prompt(2, 9))


def test_contract_carries_declared_nodes_and_states_into_the_replay_program():
    variants, _ = F.expand_hypothesis(hypothesis())
    gated = F.with_spread_floor(variants[0], (25.0, 30.0))
    program = F._contract(gated, {"imbalance_q": 0.3, "spread_floor": 1.0})["entry_program"]
    declared = program["declared"]
    assert [n["claim_ids"] for n in declared["claim_nodes"]] == [["C1"], ["CS"]]
    assert declared["claim_nodes"][1]["value"] == 1.0          # 게이트 literal 은 묶인다
    assert set(declared["states"]) == {"C1", "CS"}
    assert declared["states"]["CS"]["direction"] == "high"
    # 선언 노드의 rolling 임계는 신호식과 같은 이름이라 같은 컷으로 묶인다
    assert F.contract._threshold_targets(program)[1]["value"] == "UNRESOLVED:imbalance_q"


def test_refined_child_inherits_parent_declaration_at_frozen_values():
    variants, _ = F.expand_hypothesis(hypothesis())
    parent_strategy = F.with_spread_floor(variants[0], (25.0, 30.0))
    parent = {"strategy": parent_strategy, "parameters": {"imbalance_q": 0.8, "spread_floor": 1.3043}}
    proposal = {"hypothesis": "child", "mechanism": "m",
                "entry_expression": {"op": "compare",
                                     "input": {"op": "primitive", "primitive_id": "book_imbalance"},
                                     "comparator": ">", "value": "UNRESOLVED:imbalance_q"},
                "path_prediction": dict(PREDICTION)}
    child, problems = F._refined_strategy(parent, proposal, "KS001__D1__R01__FO01")
    assert child, problems
    nodes = child["parent_claim_nodes"]
    assert [n["claim_ids"] for n in nodes] == [["C1"], ["CS"]]
    assert nodes[0]["value"] == "UNRESOLVED:parent__imbalance_q"
    by_name = {p["name"]: p for p in child["parameters"]}
    assert by_name["parent__imbalance_q"] == {"name": "parent__imbalance_q", "kind": "rolling_quantile", "values": [0.8]}
    assert by_name["parent__spread_floor"]["values"] == [1.3043]
    assert child["claims"] == parent_strategy["claims"]
    program = F._contract(child, {"imbalance_q": 0.3, "spread_floor": 1.0,
                                  "parent__imbalance_q": 0.8, "parent__spread_floor": 1.3043})["entry_program"]
    assert program["declared"]["claim_nodes"][1]["value"] == 1.3043
    assert "parent__imbalance_q" in F._placeholder_names(program["declared"]["claim_nodes"][0])


def test_child_keeps_declaration_of_frozen_parameterless_parent():
    variants, _ = F.expand_hypothesis(hypothesis())
    expr = {"op": "compare", "input": {"op": "primitive", "primitive_id": "book_imbalance"},
            "comparator": ">", "value": 0, "claim_ids": ["C1"]}
    parent = {"strategy": {**variants[0], "entry_expression": expr, "parameters": [],
                           "schema_id": "AS-test", "observed_pattern": {"pattern_id": "R2P6"}},
              "parameters": {}}
    proposal = {"hypothesis": "child", "mechanism": "m", "path_prediction": dict(PREDICTION),
                "entry_expression": {**expr, "comparator": "<"}}
    child, problems = F._refined_strategy(parent, proposal, "KS001__D1__R01__AD01")
    assert child, problems
    assert child["schema_id"] == "AS-test"
    assert child["observed_pattern"] == parent["strategy"]["observed_pattern"]
    assert child["parent_claim_nodes"] == [expr]


def test_refined_child_declares_new_parameters_within_the_refinement_grid_cap():
    variants, problems = F.expand_hypothesis(hypothesis())
    assert not problems
    parent = {"strategy": F.with_spread_floor(variants[0], (25.0, 30.0))}
    new_threshold = {"op": "compare", "input": {"op": "primitive", "primitive_id": "vol_flow"},
                     "comparator": ">", "value": "UNRESOLVED:vol_q"}
    proposal = {"hypothesis": "child", "mechanism": "m", "path_prediction": dict(PREDICTION),
                "entry_expression": new_threshold,
                "parameters": [{"name": "vol_q", "kind": "rolling_quantile", "values": [0.6, 0.8, 0.9]}]}
    child, p = F._refined_strategy(parent, proposal, "KS001__D1__R01__FO01", grid_cap=200)
    assert child, p
    grids = {x["name"]: x["values"] for x in child["parameters"]}
    assert grids["vol_q"] == [0.6, 0.8, 0.9] and "spread_floor" in grids
    # 격자 = vol_q 3 × spread_floor 2 = 6. 상한 5 면 거부
    rejected, p2 = F._refined_strategy(parent, proposal, "KS001__D1__R01__FO02", grid_cap=5)
    assert rejected is None and any("정제 상한" in x for x in p2)
    # 선언 없는 새 이름은 여전히 거부
    undeclared, p3 = F._refined_strategy(parent, {**proposal, "parameters": []}, "KS001__D1__R01__FO03")
    assert undeclared is None and any("선언되지 않은" in x for x in p3)


def test_next_round_parent_needs_minimum_discovery_fills():
    def frozen(sid, fills, net):
        summary = {"state": "BACKTEST_COMPLETE", "metrics": {"fills": fills, "scorable": 1000,
            "portfolio": {"state": "COMPLETE", "accounting_identity_ok": True, "net_pnl_krw": net}}}
        return {"strategy": {"strategy_id": sid}, "discovery_summary": summary,
                "refinement_judgment_summary": summary}
    empty = frozen("A", 0, 0.0)
    losing = frozen("B", 100, -500.0)
    assert F._next_round_parents([empty, losing], 1)[0] is losing
    assert F._next_round_parents([empty, frozen("C", F.REFINEMENT_MIN_FILLS - 1, 10.0)], 1) == []
    assert F._next_round_parents([losing, frozen("D", 200, -100.0)], 1)[0]["strategy"]["strategy_id"] == "D"


def test_hypothesis_priority_is_validated_and_reaches_the_contract():
    import copy
    raw = hypothesis()
    variants, problems = F.expand_hypothesis(raw)
    assert not problems
    program = F._contract(variants[0], {"imbalance_q": 0.3})["entry_program"]
    assert program["priority_features"] == ["deep_depth_imbalance_6_10"]    # 기본값
    raw = hypothesis(); raw["priority"] = ["book_imbalance", "trade_rate_session"]
    variants, problems = F.expand_hypothesis(raw)
    assert not problems and variants[0]["priority"] == ["book_imbalance", "trade_rate_session"]
    strategy, problems = F.validate_strategy(variants[0])
    assert not problems and strategy["priority"] == ["book_imbalance", "trade_rate_session"]
    assert F._contract(strategy, {"imbalance_q": 0.3})["entry_program"]["priority_features"] == ["book_imbalance", "trade_rate_session"]
    for bad in (["mid_price"], ["no_such_feature"], [], ["a", "b", "c"], "book_imbalance"):
        raw = hypothesis(); raw["priority"] = bad
        assert F.expand_hypothesis(raw)[1], bad
    assert "priority" in F.generation_prompt(2, 9)


def test_activity_floor_gate_wraps_every_variant_and_children_keep_it():
    from framework import catalog
    variants, _ = F.expand_hypothesis(hypothesis())
    gated = [F.with_activity_floor(F.with_spread_floor_ticks(F.with_spread_floor(v, (30.0, 45.0)), (3.0, 4.0)),
                                   (50.0, 65.0, 80.0)) for v in variants]
    for g in gated:
        args = g["entry_expression"]["args"]
        assert args[-1]["input"]["primitive_id"] == "trade_rate_session"
        assert args[-1]["value"] == "UNRESOLVED:activity_floor" and args[-1]["claim_ids"] == ["CA"]
        assert args[-3]["input"]["primitive_id"] == "spread_to_round_trip_cost_ratio"   # 평평하게 덧붙는다
        assert args[-2]["input"]["primitive_id"] == "spread_ticks" and args[-2]["comparator"] == ">="
        assert args[-2]["value"] == "UNRESOLVED:spread_floor_ticks" and args[-2]["claim_ids"] == ["CT"]
        assert {p["name"]: p["values"] for p in g["parameters"]}["activity_floor"] == [50.0, 65.0, 80.0]
        assert "CA" in g["claim_ids"] and any(c["claim_id"] == "CA" for c in g["claims"])
        strategy, problems = F.validate_strategy(g)
        assert strategy and not problems, problems
        assert F._grid_size(strategy) == len(hypothesis()["variants"][0]["parameters"][0]["values"]) * 2 * 2 * 3
    # 정제 자식은 Agent 가 문턱을 빼도 다시 붙는다
    parent = {"strategy": gated[0], "parameters": {"imbalance_q": 0.8, "spread_floor": 1.3043, "spread_floor_ticks": 4.0, "activity_floor": 65.0}}
    proposal = {"hypothesis": "child", "mechanism": "m",
                "entry_expression": {"op": "compare", "input": {"op": "primitive", "primitive_id": "book_imbalance"},
                                     "comparator": ">", "value": "UNRESOLVED:imbalance_q"},
                "path_prediction": dict(PREDICTION)}
    child, problems = F._refined_strategy(parent, proposal, "KS001__D1__R01__FO01")
    assert child, problems
    names = [n["input"]["primitive_id"] for n in child["entry_expression"]["args"] if n.get("op") == "compare"]
    assert {"trade_rate_session", "spread_ticks", "spread_to_round_trip_cost_ratio"} <= set(names)
    args = parser().parse_args(["research", "--output", "x", "--symbol", "005930", "--discovery-date", "20260421",
                               "--validation-date", "20260422", "--final-date", "20260423",
                               "--activity-floor-per-minute", "50,65,80"])
    assert args.activity_floor_per_minute == "50,65,80"
    assert args.spread_floor_bps == "" and args.spread_floor_ticks == ""   # 스프레드 문턱은 기본 끔 (2026-10-25)
    assert args.exit_search is True
    assert parser().parse_args(["research", "--output", "x", "--symbol", "005930", "--discovery-date", "20260421",
                                "--validation-date", "20260422", "--final-date", "20260423",
                                "--no-exit-search"]).exit_search is False


def test_exit_search_picks_the_best_catalog_exit_and_later_stages_use_it(tmp_path):
    from dataclasses import replace
    source = tmp_path / "strategies.json"
    source.write_text(json.dumps({"strategies": [hypothesis()]}))
    target = "TARGET2PCT__S3X__T180__F300"
    seen = []

    def replay(frozen, symbols, dates, output, workers, root):
        choice = frozen["execution_profile"]["exit"].get("exit_catalog_choice")
        seen.append((tuple(dates), choice))
        return {"state": "BACKTEST_COMPLETE",
                "metrics": {"fills": 1, "portfolio": money_portfolio(50 if choice == target else 10)}}

    result = F.run(replace(request(source), exit_search=True), tmp_path / "run", replay=replay, root=tmp_path)
    assert result["state"] == "FINAL_COMPLETE"
    units = read_json(tmp_path / "run/04_frozen_strategies.json")["payload"]["units"]
    assert units and all(u["execution_profile"]["exit"]["exit_catalog_choice"] == target for u in units.values())
    assert all(u["exit_search"]["cells"] == len(exits.exit_grid()) + 1 for u in units.values())
    # 탐색은 발굴 날에만, 검증·Final 은 고른 청산으로만 돈다
    assert {choice for dates, choice in seen if dates != ("20260316",)} == {target}
    assert read_json(tmp_path / "run/00_research_context.json")["payload"]["optimizer"]["exit_search"]["enabled"]


def test_exit_search_keeps_the_current_exit_when_nothing_beats_it(tmp_path):
    frozen = {"strategy": {"strategy_id": "S"}, "execution_profile": F._request_profile(request(None)),
              "parameters": {}}
    replay = lambda *a, **k: {"state": "BACKTEST_COMPLETE", "metrics": {"portfolio": money_portfolio(0)}}
    unit, searched = F._search_exit(frozen, request(None), ("001",), tmp_path, replay, tmp_path)
    assert unit["selected_exit"] == F.EXIT_SEARCH_BASE and searched["execution_profile"] == frozen["execution_profile"]


def test_refined_children_search_under_the_parents_exit(tmp_path):
    profile = exits.apply_exit_choice(F._request_profile(request(None)), exits.exit_grid()[0])
    seen = []

    def replay(frozen, symbols, dates, output, workers, root):
        seen.append(frozen["execution_profile"]["profile_sha256"])
        return {"state": "BACKTEST_COMPLETE", "metrics": {"portfolio": money_portfolio(1)}}

    unit, frozen = F._optimize_strategy(strategy(), request(None), ("001",), tmp_path, replay, tmp_path,
                                        {"framework_code_sha256": "x"}, execution_profile=profile)
    assert frozen["execution_profile"] == profile and set(seen) == {profile["profile_sha256"]}


def test_refined_child_drops_copies_of_the_parents_frozen_gates():
    variants, _ = F.expand_hypothesis(hypothesis())
    parent_strategy = F.with_spread_floor_ticks(F.with_spread_floor(variants[0], (30.0, 60.0)), (3.0, 4.0))
    parent = {"strategy": parent_strategy,
              "parameters": {"imbalance_q": 0.8, "spread_floor": 2.6087, "spread_floor_ticks": 4.0}}
    ratio = {"op": "primitive", "primitive_id": "spread_to_round_trip_cost_ratio"}
    ticks = {"op": "primitive", "primitive_id": "spread_ticks"}
    proposal = {"hypothesis": "child", "mechanism": "m", "path_prediction": dict(PREDICTION),
                "entry_expression": {"op": "all", "args": [
                    {"op": "compare", "input": {"op": "primitive", "primitive_id": "book_imbalance"},
                     "comparator": "<", "value": "UNRESOLVED:imbalance_q"},
                    {"op": "compare", "input": ratio, "comparator": ">", "value": 2.6087},   # 부모 확정값을 숫자로
                    {"op": "compare", "input": ticks, "comparator": ">=", "value": 4.0},
                    {"op": "compare", "input": ratio, "comparator": ">", "value": 1.5}]}}      # 저자의 다른 숫자
    child, problems = F._refined_strategy(parent, proposal, "KS001__D1__R01__FO01")
    assert child, problems
    text = json.dumps(child["entry_expression"])
    assert "2.6087" not in text and '"value": 4.0' not in text and '"value": 1.5' in text
    assert "UNRESOLVED:spread_floor" in text and "UNRESOLVED:spread_floor_ticks" in text
    only_copies = {**proposal, "entry_expression": {"op": "all", "args": proposal["entry_expression"]["args"][1:3]}}
    rejected, problems = F._refined_strategy(parent, only_copies, "KS001__D1__R01__FO02")
    assert rejected is None and any("복사본뿐" in x for x in problems)


@pytest.mark.parametrize("batch", [True, False])
def test_replay_stage_preserves_per_strategy_results(tmp_path, monkeypatch, batch):
    units = {"A": {"strategy": {"strategy_id": "A"}},
             "B": {"strategy": {"strategy_id": "B"}}}
    expected = {"A": {"state": "BACKTEST_COMPLETE", "metrics": {"fills": 7}},
                "B": {"state": "BACKTEST_ERROR", "errors": ["missing quotes"]}}
    calls = []

    def batch_replay(frozen, symbols, dates, output, workers, root):
        calls.append((tuple(frozen), tuple(symbols), tuple(dates), output.name))
        return expected

    def single_replay(frozen, symbols, dates, output, workers, root):
        key = frozen["strategy"]["strategy_id"]
        calls.append((key, tuple(symbols), tuple(dates), output.name))
        return expected[key]

    monkeypatch.setattr(F, "replay_variant_batch", batch_replay)
    result = F.replay_stage(units, ("AAA",), ("20260901",), tmp_path / "stage", 2,
                            tmp_path, replay=F.replay_variant if batch else single_replay,
                            batch_name="resume_batch")
    assert result == expected
    assert len(calls) == (1 if batch else 2)
    if batch:
        assert calls == [(("A", "B"), ("AAA",), ("20260901",), "resume_batch")]
    for key, value in expected.items():
        assert read_json(tmp_path / "stage" / "units" / key / "summary.json") == value


def test_validation_cache_requires_matching_unit_and_retained_files(tmp_path):
    calls = []
    def replay(unit, symbols, dates, output, workers, root):
        calls.append(unit)
        return {"state": "BACKTEST_COMPLETE", "metrics": {"fills": 1}}
    unit = {"strategy": {"strategy_id": "A"}, "parameters": {"q": 1}}
    symbols, dates = ("AAA",), ("20260316",)
    path = tmp_path / "orders.parquet"
    path.touch()
    cached = {"state": "BACKTEST_COMPLETE", "metrics": {"portfolio": {"artifacts": {"orders": str(path)}}}}
    cache = {F._validation_key(unit, symbols, dates, tmp_path): cached}
    def run(value, stage="05_validation"):
        return F.replay_stage({"A": value}, symbols, dates, tmp_path / stage, 1, tmp_path,
                              replay=replay, validation_cache=cache)["A"]
    assert run(unit) == cached and not calls
    changed = {**unit, "parameters": {"q": 2}}
    run(changed)
    run(unit, "06_final")
    path.unlink()
    run(unit)
    assert calls == [changed, unit, unit]


def test_batch_manifest_index_scans_once_and_keeps_contract_boundaries():
    import copy
    import pandas as pd
    from framework.modules.backtest import _contract_manifest, _manifest_index

    class CountedRows(list):
        scans = 0

        def __iter__(self):
            self.scans += 1
            return super().__iter__()

    parts = CountedRows([
        {"contract_id": "A", "filled": 2, "decisions": 3},
        {"contract_id": "B", "filled": 4, "decisions": 4},
        {"contract_id": "A", "filled": 1, "decisions": 2},
    ])
    missing = CountedRows([{"contract_id": "C", "symbol": "MISSING"}])
    errors = CountedRows([{"contract_id": "B", "error": "invalid quotes"}])
    manifest = {"contracts": ["A", "B", "C"], "by_partition": parts,
                "missing": missing, "errors": errors,
                "portfolio": {"A": {"net_pnl_krw": 12}},
                "declared": {"A": {"matches": 3}, "B": {"matches": 4}},
                "legacy_programs": {"A": {"name": "legacy"}},
                "runtime": {"workers": 2}}
    index = _manifest_index(manifest)
    reports = {key: _contract_manifest(manifest, pd.DataFrame({"x": range(3)}), key,
                                      index=index) for key in manifest["contracts"]}
    assert (parts.scans, missing.scans, errors.scans) == (1, 1, 1)
    assert reports["A"]["totals"]["filled"] == 3
    assert reports["A"]["totals"]["decisions"] == 5
    assert [p["filled"] for p in reports["A"]["by_partition"]] == [2, 1]
    assert reports["A"]["errors"] == reports["A"]["missing"] == []
    assert reports["A"]["declared"] == {"A": {"matches": 3}}
    assert reports["A"]["legacy_programs"] == {"A": {"name": "legacy"}}
    assert reports["B"]["errors"] == [{"contract_id": "B", "error": "invalid quotes"}]
    assert reports["B"]["portfolio"] == {}
    assert reports["C"]["partitions"] == 0
    assert reports["C"]["missing"] == [{"contract_id": "C", "symbol": "MISSING"}]
    assert reports["A"]["runtime"] == {"workers": 2, "batch_contracts": 3, "contract_id": "A"}
    for key in manifest["contracts"]:
        assert reports[key] == _contract_manifest(copy.deepcopy(manifest), pd.DataFrame({"x": range(3)}), key)
    reports["A"]["by_partition"][0]["filled"] = 999
    assert parts[0]["filled"] == 2


def test_batch_ledger_keeps_only_the_rows_of_its_best_cell(tmp_path):
    """배치 원장에는 고르는 점수 1등 칸의 행만 남는다. 점수 없는 칸뿐이면 원장을 지운다."""
    import pyarrow as pa
    import pyarrow.parquet as pq
    path = tmp_path / "ledger.parquet"
    pq.write_table(pa.table({"contract_id": ["A", "A", "B", "C"], "net_pnl_krw": [1.0, 2.0, 3.0, 4.0]}), path)

    def summary(cid, score):
        return {"state": "BACKTEST_COMPLETE", "ledger": str(path), "ledger_contract_id": cid,
                "metrics": {"portfolio": {"state": "COMPLETE", "accounting_identity_ok": True,
                                          "net_pnl_krw": 0.0, "net_pnl_krw_without_top3": score}}}
    from framework.config import sha256_json
    folders = {cid: tmp_path / "portfolio" / sha256_json(cid)[:16] for cid in "ABC"}
    for folder in folders.values():
        folder.mkdir(parents=True)
        for name in ("ledger", "orders", "equity"):
            pq.write_table(pa.table({"x": [1]}), folder / f"{name}.parquet")
        (folder / "summary.json").write_text("{}")
    F._prune_batch_ledgers([summary("A", 5.0), summary("B", 9.0), summary("C", 9.0)])
    assert pq.read_table(path).column("contract_id").to_pylist() == ["B"]
    # 칸별 계좌 재생 파일도 1등 칸(B) 것만 남고, 요약은 모든 칸에 남는다
    assert {cid: len(list(f.glob("*.parquet"))) for cid, f in folders.items()} == {"A": 0, "B": 3, "C": 0}
    assert all((f / "summary.json").exists() for f in folders.values())
    F._prune_batch_ledgers([summary("B", None)])
    assert not path.exists() and not list(folders["B"].glob("*.parquet"))


def test_round_cleanup_protects_shared_files_and_stays_inside_round(tmp_path):
    root = tmp_path / "rounds/01"
    root.mkdir(parents=True)
    shared, loser, summary = (root / name for name in ("ledger.parquet", "orders.parquet", "summary.json"))
    outside = tmp_path / "equity.parquet"
    for path in (shared, loser, summary, outside):
        path.write_bytes(b"example")
    alias = root / "equity.parquet"
    alias.symlink_to(outside)
    files = {shared, loser, summary, alias, outside}
    assert F._prune_round_ledgers(root, files, {shared}) == {"removed_files": 1, "removed_bytes": 7}
    assert not loser.exists() and all(p.is_file() for p in files - {loser})
    assert F._prune_round_ledgers(root, files, {shared}) == {"removed_files": 0, "removed_bytes": 0}
