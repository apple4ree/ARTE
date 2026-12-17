"""고정 청산 장부 기반 진입 보완의 직접 계약 검사."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from framework import canonical as K, ledger, outcome, profit_target as PT
from framework.config import write_json
from framework.agents import refinement as refinement_agent
from framework.contracts.artifacts import create_artifact, write_artifact
from framework import diagnose
from framework.modules import discovery_loss


def test_raw_diagnostic_path_is_not_changed_by_actual_exit():
    """고정 exit가 일찍 팔아도 진입 보완은 30초 원시 BID1 경로를 본다."""
    n = 40
    data = {
        "time_s": np.arange(n, dtype=float),
        "bid_price": np.tile(np.linspace(100.0, 98.0, n)[:, None], (1, 10)),
        "ask_price": np.tile(np.linspace(101.0, 99.0, n)[:, None], (1, 10)),
    }
    # 실제 exit는 첫 틱의 높은 가격으로, raw 30초 경로 끝은 손실로 만든다.
    value = outcome.path_outcome(data, 0, entry_price=100.0, exit_price=101.0, exit_tick=1)
    assert value is not None
    assert value["cohort"] == outcome.NET_RECOVERY
    assert value["diagnostic_cohort"] == outcome.PERSISTENT_ADVERSE


def test_loss_ledger_agent_freezes_feedback_before_generating_from_catalog():
    expression = {
        "op": "compare",
        "input": {"op": "rolling_zscore",
                  "input": {"op": "primitive", "primitive_id": "vol_flow"},
                  "window": 37, "min_observations": 15, "time_basis": "tick"},
        "comparator": "<=", "value": -0.4,
    }

    class FakeRunner:
        def __init__(self):
            self.roles = []
            self.prompts = []

        def run(self, **kwargs):
            self.roles.append(kwargs["role"])
            self.prompts.append(kwargs["prompt"])
            if kwargs["role"] == "entry_refinement_loss_feedback":
                return {"state": "FEEDBACK_READY", "observation": "손실에서 매도 흐름이 컸다",
                        "loss_mechanism": "매도 압력이 이어졌다", "rival_explanation": "거래 감소",
                        "prediction": "총 순이익이 개선된다", "evidence_features": ["vol_flow"]}
            return {"state": "PROPOSED", "proposals": [{
                "hypothesis": "매도 흐름이 약할 때만 진입한다", "mechanism": "역선택을 줄인다",
                "rival_explanation": "거래 감소", "path_prediction": {"bid_move_bps": "POSITIVE_UNDER_COST",
                                    "fill_slippage_bps": "NEUTRAL",
                                    "fill_rate": "LOW",
                                    "fill_spread_selection": "SAME",
                                    "fill_opportunity_selection": "MORE",
                                    "loss_kind": "ROSE_THEN_LOST"},
                "evidence_features": ["vol_flow"],
                "entry_expression": expression,
            }]}

    catalog_context = {"features": [{"name": "vol_flow"}], "operators": []}
    runner = FakeRunner()
    result = refinement_agent.run(
        {"scope": "raw BID1 path", "entry_feature_contrasts": []},
        current_contract={"entry_expression": expression}, catalog_context=catalog_context,
        runner=runner)
    assert result["state"] == "READY"
    assert result["payload"]["proposals"][0]["entry_expression"] == expression
    assert runner.roles == ["entry_refinement_loss_feedback",
                            "entry_refinement_feedback_hypothesis"]
    assert all("# Injected Catalog" in prompt and '"vol_flow"' in prompt
               for prompt in runner.prompts)


def test_discovery_loss_uses_the_search_selected_q_refinement_branch(tmp_path):
    selected_path = tmp_path / "05_parameter_search" / "units" / "H1" / "selected_parameter.json"
    branch_path = (tmp_path / "04_entry_refinement" / "units" / "H1" / "branches" /
                   "q_0.70" / "entry_refinement.json")
    write_json(selected_path, {"status": "SEARCH_SELECTED", "selected_q": 0.70})
    write_json(branch_path, {"rounds": [{"round": 1}], "entry_guards": [{"feature": "ofi"}]})
    selected, branch_id = discovery_loss._selected_refinement_branch(
        tmp_path, "H1", {"branch_records": {"q_0.70": {"state": "ENTRY_REFINEMENT_COMPLETE"}}})

    assert branch_id == "q_0.70"
    assert selected["entry_guards"] == [{"feature": "ofi"}]






def test_loss_ledger_profile_includes_post_entry_feature_changes(monkeypatch, tmp_path):
    n = 40
    arrays = {
        "time_s": np.arange(n, dtype=float),
        "bid_price": np.tile(np.linspace(100.0, 101.0, n)[:, None], (1, 10)),
        "ask_price": np.tile(np.linspace(101.0, 102.0, n)[:, None], (1, 10)),
        "bid_qty": np.tile(np.arange(1, n + 1, dtype=float)[:, None], (1, 10)),
        "ask_qty": np.tile(np.arange(n, 0, -1, dtype=float)[:, None], (1, 10)),
    }
    monkeypatch.setattr(diagnose.tickdata, "load", lambda *args, **kwargs: (arrays, tmp_path / "x.parquet"))
    frame = pd.DataFrame({
        "status": [ledger.FILLED, ledger.FILLED],
        "cohort": [outcome.PERSISTENT_ADVERSE, outcome.NET_RECOVERY],
        "symbol": ["001", "001"], "date": ["20260317", "20260317"],
        "entry_tick": [1, 3], "fill_tick": [1, 3],
        "max_favorable_gross_bps": [2.0, 10.0], "max_adverse_gross_bps": [-20.0, -2.0],
        "early_max_net_bps": [-4.0, 3.0], "book_imbalance": [-0.5, 0.5],
    })
    profile = diagnose._loss_ledger_profile(
        frame, [{"candidate_id": "book", "expression": {"feature": "book_imbalance"}}],
        accepted_guards=(), primary_override=None,
        spec={"semantic_invariants": {"canonical_feature": "book_imbalance"}}, root=tmp_path)
    changes = profile["post_entry_feature_changes"]
    assert changes["paths_used"]
    assert any(item["feature"] == "book_imbalance" for item in changes["changes"])




def test_loss_ledger_profile_contrasts_skip_condition_forbidden_features(tmp_path):
    frame = pd.DataFrame({
        "status": [ledger.FILLED, ledger.FILLED, ledger.UNFILLED],
        "cohort": [outcome.PERSISTENT_ADVERSE, outcome.NET_RECOVERY, "UNKNOWN"],
        "symbol": ["001"] * 3, "date": ["20260317"] * 3, "entry_tick": [1, 2, 3], "fill_tick": [1, 2, 3],
        "net_bps": [-5.0, 8.0, 0.0],
        "book_imbalance": [-0.5, 0.5, 0.1], "ask_1": [51350.0, 70300.0, 60000.0],
        "spread_bps": [10.0, 12.0, 11.0],
    })
    profile = diagnose._loss_ledger_profile(frame, (), accepted_guards=(), primary_override=None,
                                              spec={"hypothesis_id": "H", "semantic_invariants": {}},
                                              root=tmp_path)
    names = {row["feature"] for row in profile["entry_feature_contrasts"]}
    assert "book_imbalance" in names
    assert "ask_1" not in names and "spread_bps" not in names


def test_threshold_policy_notes_no_longer_forbid_zscore():
    from framework import catalog
    notes = [f["threshold_policy"].get("note") or ""
             for f in catalog.agent_vocabulary(policy=catalog.agent_causal_policy())["features"]]
    assert not any("rolling z" in n for n in notes)


def test_post_entry_groups_trades_reuses_paths_and_invalidates_source(monkeypatch, tmp_path):
    sources = {s: tmp_path / f'{s}.parquet' for s in ('A', 'B')}
    for source in sources.values():
        source.write_bytes(b'original')
    loads, computes = [], []
    def load(symbol, date, root):
        loads.append((symbol, date))
        return {'time_s': np.arange(50, dtype=float)}, sources[symbol]
    def compute(features, book):
        computes.append(tuple(sorted(features)))
        return {feature: np.arange(50, dtype=float) ** 2 for feature in features}
    monkeypatch.setattr(diagnose.tickdata, 'load', load)
    monkeypatch.setattr(diagnose.catalog, 'compute_features', compute)
    monkeypatch.setattr(diagnose.catalog, 'Book', lambda arrays: arrays)
    diagnose._POST_ENTRY_CACHE.clear()
    frame = pd.DataFrame({'status': [ledger.FILLED, ledger.UNFILLED, ledger.FILLED, ledger.FILLED],
                          'symbol': ['A', 'B', 'B', 'A'], 'date': ['20260421'] * 4,
                          'fill_tick': [1, 2, 3, 4]})
    a = diagnose._post_entry_feature_changes(frame, {'book_imbalance'}, tmp_path)
    assert len(loads) == len(computes) == 2
    expected = np.mean([31.0**2 - 1.0, 33.0**2 - 9.0, 34.0**2 - 16.0])
    assert a == {'paths_used': 3, 'changes': [
        {'feature': 'book_imbalance', 'mean_change': expected, 'observations': 3}]}
    b = diagnose._post_entry_feature_changes(frame[frame.status.eq(ledger.FILLED)],
                                               {'book_imbalance'}, tmp_path)
    assert a == b and len(loads) == 2
    b['changes'].clear()
    assert diagnose._post_entry_feature_changes(frame, {'book_imbalance'}, tmp_path) == a
    sources['A'].write_bytes(b'changed source size')
    assert diagnose._post_entry_feature_changes(frame, {'book_imbalance'}, tmp_path) == a
    assert len(loads) == 4
    diagnose._post_entry_feature_changes(frame, {'microprice_velocity'}, tmp_path)
    assert len(loads) == 6
    diagnose._post_entry_feature_changes(frame.assign(fill_tick=[2, 2, 3, 4]),
                                           {'book_imbalance'}, tmp_path)
    assert len(loads) == 8
    assert len(diagnose._POST_ENTRY_CACHE) <= 2


def test_feedback_prompt_ranks_the_loss_ledger_before_the_rules():
    profile = {
        "decision_summary": {"rows": 3, "filled": 3, "loss_or_flat_filled": 2, "profitable_filled": 1, "unfilled": 0},
        "diagnostic_cohort_counts": {"PERSISTENT_ADVERSE": 2, "NET_RECOVERY": 1},
        "entry_feature_contrasts": [
            {"feature": "vol_flow", "nonpositive_median": 100.0, "profitable_median": 110.0,
             "nonpositive_observations": 2, "profitable_observations": 1},
            {"feature": "book_imbalance", "nonpositive_median": -0.2, "profitable_median": 0.3,
             "nonpositive_observations": 2, "profitable_observations": 1},
            {"feature": "ofi_cks_1", "nonpositive_median": None, "profitable_median": 1.0},
        ],
        "post_entry_feature_changes": {"paths_used": 3, "changes": []},
        "path_observation": {"bid_move_bps": "NEUTRAL", "fill_rate": None},
    }
    prompt = refinement_agent.feedback_prompt(
        profile, {"entry_expression": {}}, catalog_context={"features": [], "operators": []})
    digest = prompt.split("# Rules")[0]
    assert digest.index("# Loss-ledger digest") < len(digest)
    assert digest.index(" 1. book_imbalance") < digest.index(" 2. vol_flow")
    assert "gap 1.00" in digest and "fill_rate=not measurable" in digest
    assert "ofi_cks_1" not in digest
    assert "# Loss-ledger profile" not in prompt


def test_decision_summary_uses_closed_monetary_rows_and_preserves_unknowns():
    frame = pd.DataFrame({
        "status": [ledger.FILLED] * 4 + [ledger.UNFILLED] * 3 + [ledger.CENSORED, "UNKNOWN", ledger.FILLED],
        "net_pnl_krw": [30., -10., 0., 20., 0., 0., 0., 999., 999., np.nan],
        "net_bps": [3., -1., 0., 2., np.nan, np.nan, np.nan, np.nan, np.nan, np.nan],
        "executed_quantity": [1, 1, 1, 1, 0, 0, 0, 1, 0, 1],
        "order_qty": [2, 1, 1, 1, 1, 1, 1, 2, 1, 1],
        "entry_order_terminal_status": ["filled"] * 4 + ["cancelled_timeout", "end_of_data", "OPEN",
            "cancelled_timeout", None, "filled"],
    })
    result = diagnose._decision_summary(frame)
    assert (result["rows"], result["filled"], result["unfilled"], result["censored"], result["unknown_status"]) == (10, 5, 3, 1, 1)
    assert result["entry_filled_orders"] == 6 and result["partial_entries"] == 2
    assert result["closed_rows"] == 7 and result["completion_unknown_rows"] == 3
    pnl = result["pnl"]
    assert (pnl["rows"], pnl["filled_rows"], pnl["unfilled_rows"], pnl["missing_closed_rows"]) == (6, 4, 2, 1)
    assert (pnl["loss_rows"], pnl["flat_rows"], pnl["profit_rows"]) == (1, 3, 2)
    assert pnl["total"] == 40 and pnl["mean_per_filled_row"] == 10 and pnl["mean_per_unfilled_row"] == 0
    assert pnl["mean_per_row"] == pytest.approx(pnl["filled_share"] * 10)
    assert frame.loc[7, "net_pnl_krw"] == 999 and pd.isna(frame.loc[9, "net_pnl_krw"])
    nullable = frame.astype({key: "Float64" for key in ("net_pnl_krw", "net_bps", "executed_quantity", "order_qty")})
    assert diagnose._decision_summary(nullable) == result
    nullable.loc[0, "executed_quantity"] = pd.NA
    assert diagnose._decision_summary(nullable)["partial_entries"] is None
    unknown = diagnose._decision_summary(frame.drop(columns=["net_pnl_krw", "executed_quantity"]))
    assert unknown["entry_filled_orders"] is None
    assert unknown["pnl"]["total"] is None and unknown["pnl"]["mean_per_row"] is None


@pytest.mark.parametrize("population,rows,excluded", [("ALL_DECISIONS", 3, 0), ("FILLED_ONLY", 1, 2)])
def test_refinement_scope_reaches_feedback_and_preserves_prefilter_counts(tmp_path, monkeypatch, population, rows, excluded):
    from framework.workflows import free_research as F
    path = tmp_path / "ledger.parquet"
    pd.DataFrame({
        "contract_id": ["A", "A", "A", "B"], "symbol": ["001"] * 4, "date": ["20260317"] * 4,
        "status": [ledger.FILLED, ledger.UNFILLED, ledger.CENSORED, ledger.FILLED],
        "cohort": ["UNKNOWN"] * 4, "entry_tick": [1] * 4,
        "net_pnl_krw": [10., 0., np.nan, 1000.], "net_bps": [1., np.nan, np.nan, 100.],
        "executed_quantity": [1, 0, 1, 1], "order_qty": [1, 1, 2, 1],
        "entry_order_terminal_status": ["filled", "cancelled_timeout", "cancelled_timeout", "filled"],
    }).to_parquet(path)
    monkeypatch.setattr(diagnose, "_post_entry_feature_changes", lambda *a: {"changes": []})
    frozen = {"strategy": {"strategy_id": "A", "entry_expression": {}},
        "execution_profile": {"profile_id": "P", "profile_sha256": "hash"},
        "discovery_summary": {"ledger": str(path), "ledger_contract_id": "A", "metrics": {"portfolio": {
            "state": "INCOMPLETE", "accounting_identity_ok": False,
            "skipped_slots_full": 7, "skipped_insufficient_cash": 9}}}}
    cache = {}
    if population == "FILLED_ONLY":
        F._refinement_loss_profile(frozen, "ALL_DECISIONS", root=tmp_path, cache=cache)
        monkeypatch.setattr(F, "sha256_file", lambda path: pytest.fail("duplicate digest"))
    profile, source = F._refinement_loss_profile(frozen, population, root=tmp_path, cache=cache)
    assert source["rows"] == rows and profile["decision_summary"]["rows"] == rows
    assert profile["ledger_summary"]["rows"] == 3
    assert profile["ledger_summary"]["unfilled"] == 1 and profile["ledger_summary"]["censored"] == 1
    assert profile["ledger_summary"]["pnl"]["total"] == 10
    scope = profile["observation_scope"]
    assert scope["population"] == population and scope["excluded_rows"] == excluded
    assert scope["account_state"] == "INCOMPLETE" and scope["ledger_contract_id"] == "A"
    assert scope["ledger_dates"] == ["20260317"] and scope["execution_profile_sha256"] == "hash"
    assert scope["skipped_slots_full"] == 7 and scope["skipped_insufficient_cash"] == 9
    prompt = refinement_agent.feedback_prompt(profile, {}, catalog_context={})
    assert ("Ledger before population filter: rows=3" in prompt) == (excluded > 0)
    assert f"Selected ledger rows: rows={rows}" in prompt
    assert "INCOMPLETE" in prompt and "Historical PnL summaries are not future forecasts" in prompt
    assert "not confirmation that the strategy is valid" in prompt
    assert "Use the explicit ledger-before-filter counts" in prompt
    if population == "FILLED_ONLY":
        assert "UNFILLED and CENSORED rows were filtered out" in prompt


def test_missing_monetary_pnl_is_not_replaced_by_bps(tmp_path, monkeypatch):
    monkeypatch.setattr(diagnose, "_post_entry_feature_changes", lambda *a: {"changes": []})
    frame = pd.DataFrame({"status": [ledger.FILLED] * 5, "net_bps": [1., 2., 3., 4., 5.],
        "book_imbalance": [-.5, -.2, 0., .2, .5]})
    profile = diagnose._loss_ledger_profile(frame, (), accepted_guards=(), primary_override=None,
        spec={}, root=tmp_path)
    assert profile["feature_quantile_bins"] == [] and profile["exit_reason_breakdown"] == []
    assert profile["decision_summary"]["pnl"]["rows"] == 0
    assert profile["decision_summary"]["pnl"]["total"] is None
    assert "bps are not monetary PnL" in refinement_agent.ledger_digest(profile)


def test_loss_ledger_profile_adds_bins_exits_and_standardized_difference(tmp_path):
    n = 20
    frame = pd.DataFrame({
        "status": [ledger.FILLED] * n,
        "cohort": [outcome.PERSISTENT_ADVERSE] * n,
        "symbol": ["001"] * n, "date": ["20260317"] * n,
        "entry_tick": range(n), "fill_tick": range(n),
        "net_bps": [-10.0] * 10 + [10.0] * 10,
        "net_pnl_krw": [-1000.0] * 10 + [1000.0] * 10,
        "exit_reason": ["stop_bid_depth"] * 8 + ["trailing_ask_queue"] * 12,
        "book_imbalance": np.linspace(-1.0, 1.0, n),   # 낮으면 손실, 높으면 수익
    })
    profile = diagnose._loss_ledger_profile(frame, (), accepted_guards=(), primary_override=None,
                                              spec={"hypothesis_id": "H", "semantic_invariants": {}},
                                              root=tmp_path)
    contrast = next(c for c in profile["entry_feature_contrasts"] if c["feature"] == "book_imbalance")
    assert contrast["standardized_difference"] > 1.0 and contrast["profitable_std"] > 0
    bins = next(b for b in profile["feature_quantile_bins"] if b["feature"] == "book_imbalance")["bins"]
    assert [b["fills"] for b in bins] == [4, 4, 4, 4, 4]
    assert bins[0]["net_pnl_krw"] < 0 < bins[-1]["net_pnl_krw"] and bins[-1]["win_share"] == 1.0
    exits = {e["exit_reason"]: e for e in profile["exit_reason_breakdown"]}
    assert exits["stop_bid_depth"]["loss_share"] == 0.8 and exits["stop_bid_depth"]["win_share"] == 0.0


def test_feedback_prompt_digest_shows_bins_exits_and_previous_round():
    profile = {
        "entry_feature_contrasts": [
            {"feature": "book_imbalance", "nonpositive_median": -0.2, "profitable_median": 0.3,
             "nonpositive_observations": 8, "profitable_observations": 4, "standardized_difference": 1.5},
        ],
        "feature_quantile_bins": [{"feature": "book_imbalance", "bins": [
            {"bin": i, "fills": 2, "net_pnl_krw": (i - 3) * 1000.0, "win_share": 0.5} for i in range(1, 6)]}],
        "exit_reason_breakdown": [{"exit_reason": "stop_bid_depth", "fills": 3, "net_pnl_krw": -3000.0,
                                   "loss_share": 0.75, "win_share": 0.0}],
        "parent_overlap": {"parent_fills": 10, "child_fills": 5,
                           "kept": {"fills": 4, "net_pnl_krw": 400.0},
                           "dropped": {"fills": 6, "net_pnl_krw": -6000.0},
                           "new": {"fills": 1, "net_pnl_krw": 50.0}},
    }
    prompt = refinement_agent.feedback_prompt(
        profile, {"entry_expression": {}}, catalog_context={"features": [], "operators": []})
    digest = prompt.split("# Rules")[0]
    assert " 1. book_imbalance" in digest and "spread 4,000 KRW   monotone +1.0" in digest
    assert "b1 2/-2,000/50%" in digest and "b5 2/+2,000/50%" in digest
    assert "stop_bid_depth" in digest and "75% of all loss" in digest
    assert "dropped 6 parent fills" in digest and "-1,000 per fill" in digest


def test_parent_overlap_matches_fills_by_symbol_date_entry_tick(tmp_path):
    from framework.workflows import free_research as F

    def ledger_file(name, rows):
        path = tmp_path / name
        pd.DataFrame(rows, columns=["contract_id", "symbol", "date", "entry_tick", "status", "net_pnl_krw"]
                     ).to_parquet(path)
        return {"discovery_summary": {"ledger": str(path), "ledger_contract_id": "C"}}

    parent = ledger_file("parent.parquet", [
        ("C", "001", "20260317", 1, ledger.FILLED, -500.0),
        ("C", "001", "20260317", 2, ledger.FILLED, 300.0),
        ("C", "001", "20260317", 3, ledger.FILLED, -900.0),
        ("C", "001", "20260317", 4, ledger.UNFILLED, 0.0),
        ("X", "001", "20260317", 9, ledger.FILLED, 1.0),
    ])
    child = ledger_file("child.parquet", [
        ("C", "001", "20260317", 2, ledger.FILLED, 340.0),
        ("C", "001", "20260317", 7, ledger.FILLED, 40.0),
    ])
    overlap = F._parent_overlap(parent, child)
    assert overlap["parent_fills"] == 3 and overlap["child_fills"] == 2
    assert overlap["kept"] == {"fills": 1, "net_pnl_krw": 300.0}
    assert overlap["kept_child"]["net_pnl_krw"] == 340.0 and overlap["kept_delta"] == 40
    assert "change +40 KRW" in refinement_agent.ledger_digest({"parent_overlap": overlap})
    assert overlap["dropped"] == {"fills": 2, "net_pnl_krw": -1400.0}
    assert overlap["new"] == {"fills": 1, "net_pnl_krw": 40.0}


def test_hypothesis_validation_accepts_declared_parameters_and_enforces_the_grid_cap():
    catalog_context = {"features": [{"name": "vol_flow"}, {"name": "book_imbalance"}], "operators": []}
    contract = {"entry_expression": {"op": "compare", "input": {"op": "primitive", "primitive_id": "book_imbalance"},
                                     "comparator": ">", "value": "UNRESOLVED:imbalance_q"},
                "parameter_grids": {"imbalance_q": [0.5, 0.7], "spread_floor": [1.0, 1.3, 1.7, 2.0]}}
    config = refinement_agent.RefinementAgentConfig(max_proposals=3, grid_cap=24)

    def proposal(expression, parameters):
        return {"state": "PROPOSED", "proposals": [{
            "hypothesis": "h", "mechanism": "m", "rival_explanation": "r",
            "path_prediction": {"bid_move_bps": "POSITIVE_UNDER_COST", "fill_slippage_bps": "NEUTRAL",
                                "fill_rate": "LOW", "fill_spread_selection": "SAME",
                                "fill_opportunity_selection": "MORE", "loss_kind": "ROSE_THEN_LOST"},
            "evidence_features": ["vol_flow"], "entry_expression": expression, "parameters": parameters}]}

    def compare(feature, name):
        return {"op": "compare", "input": {"op": "primitive", "primitive_id": feature},
                "comparator": ">", "value": f"UNRESOLVED:{name}"}

    both = {"op": "all", "args": [compare("vol_flow", "vol_q"), compare("book_imbalance", "imbalance_q")]}
    ok = refinement_agent.validate_hypotheses(
        proposal(both, [{"name": "vol_q", "kind": "rolling_quantile", "values": [0.6, 0.8, 0.9]}]),
        catalog_context=catalog_context, current_contract=contract, config=config)
    assert ok["ok"], ok["problems"]            # 3 × 2 × 4(spread_floor) = 24 ≤ 24
    shared = proposal(both, [{"name": "vol_q", "kind": "rolling_quantile", "values": [0.6]}])
    child = shared["proposals"][0]
    child["state_exit_expression"] = {**compare("vol_flow", "vol_q"), "comparator": "<="}
    result = refinement_agent.validate_hypotheses(shared, catalog_context=catalog_context,
                                                  current_contract=contract, config=config)
    assert any("상·하위" in p for p in result["problems"])
    child["state_exit_expression"]["value"] = "UNRESOLVED:exit_q"
    child["parameters"].append({"name": "exit_q", "kind": "rolling_quantile", "values": [0.7]})
    assert refinement_agent.validate_hypotheses(shared, catalog_context=catalog_context,
                                                current_contract=contract, config=config)["ok"]
    too_big = refinement_agent.validate_hypotheses(
        proposal(both, [{"name": "vol_q", "kind": "rolling_quantile", "values": [0.5, 0.6, 0.8, 0.9]}]),
        catalog_context=catalog_context, current_contract=contract, config=config)
    assert any("상한" in x for x in too_big["problems"])   # 4 × 2 × 4 = 32
    undeclared = refinement_agent.validate_hypotheses(
        proposal(both, []), catalog_context=catalog_context, current_contract=contract, config=config)
    assert any("선언되지 않은" in x for x in undeclared["problems"])
    unused = refinement_agent.validate_hypotheses(
        proposal(compare("book_imbalance", "imbalance_q"),
                 [{"name": "vol_q", "kind": "rolling_quantile", "values": [0.6]}]),
        catalog_context=catalog_context, current_contract=contract, config=config)
    assert any("쓰지 않는" in x for x in unused["problems"])
    # 부모 격자에 있는 이름(문턱)은 식에 없어도 물려받은 것으로 친다
    floor_only = refinement_agent.validate_hypotheses(
        proposal({"op": "all", "args": [compare("vol_flow", "vol_q"), compare("book_imbalance", "spread_floor")]},
                 [{"name": "vol_q", "kind": "rolling_quantile", "values": [0.6]}]),
        catalog_context=catalog_context, current_contract=contract, config=config)
    assert floor_only["ok"], floor_only["problems"]
    bad_quantile = refinement_agent.validate_hypotheses(
        proposal(both, [{"name": "vol_q", "kind": "rolling_quantile", "values": [1.5]}]),
        catalog_context=catalog_context, current_contract=contract, config=config)
    assert any("0 이상 1 미만" in x for x in bad_quantile["problems"])


def test_next_round_parent_uses_validation_net_when_judged():
    """자식 판정은 검증 net 으로 한다. 발굴에서만 이기는 자식이 올라오지 않게."""
    from framework.workflows import free_research as F

    def unit(sid, discovery_net, validation_net, fills=1000):
        def summary(net):
            return {"state": "BACKTEST_COMPLETE", "metrics": {
                "fills": fills, "portfolio": {"state": "COMPLETE", "accounting_identity_ok": True,
                                              "net_pnl_krw": net}}}
        frozen = {"strategy": {"strategy_id": sid}, "discovery_summary": summary(discovery_net)}
        if validation_net is not None:
            frozen["refinement_judgment_summary"] = summary(validation_net)
        return frozen

    # 발굴은 A 가 이기지만 검증은 B 가 이긴다 → B 가 다음 라운드로 간다
    a, b = unit("A", 100.0, 10.0), unit("B", 50.0, 90.0)
    assert F._next_round_parents([a, b], 1)[0]["strategy"]["strategy_id"] == "B"
    # 판정 재생이 없으면 발굴 점수로 대체하지 않는다
    a2, b2 = unit("A", 100.0, None), unit("B", 50.0, None)
    assert F._next_round_parents([a2, b2], 1) == []
    assert F._next_round_parents([a2, b2], 2) == []
    # 실제 0점은 유효하며 음수 점수보다 높다
    negative, zero = unit("negative", 100.0, -100.0), unit("zero", 50.0, 0.0)
    assert F._refinement_net(zero) == 0.0
    assert F._next_round_parents([negative, zero], 1)[0] is zero
    for invalid in ({}, {"state": "BACKTEST_COMPLETE", "metrics": {"portfolio": {
            "state": "INCOMPLETE", "accounting_identity_ok": True, "net_pnl_krw": 999.0}}},
            {"state": "BACKTEST_COMPLETE", "metrics": {"portfolio": {
            "state": "COMPLETE", "accounting_identity_ok": True, "net_pnl_krw": 999.0,
            "net_pnl_krw_without_top3": None}}}):
        missing = unit("missing", 999.0, None)
        missing["refinement_judgment_summary"] = invalid
        assert F._refinement_net(missing) is None
        assert F._next_round_parents([negative, missing], 1)[0] is negative
        assert F._next_round_parents([missing, zero, negative], 3) == [zero, negative]
    # 발굴 체결이 바닥 미만인 자식은 검증 net 이 높아도 제외된다
    weak = unit("C", 10.0, 999.0, fills=F.REFINEMENT_MIN_FILLS - 1)
    assert F._next_round_parents([a, b, weak], 1)[0]["strategy"]["strategy_id"] == "B"


def test_judge_candidates_excludes_when_validation_dates_are_empty():
    from framework.workflows import free_research as F

    frozen = [{"strategy": {"strategy_id": "A"}, "discovery_summary": {}}]
    request = F.FreeResearchRequest(symbols=("AAA",), discovery_dates=("20260817",),
                                    validation_dates=(), final_dates=("20260831",))
    got = F._judge_candidates(frozen, request, ("AAA",), F.replay_variant, Path("/tmp"), Path("/tmp"))
    assert "refinement_judgment_summary" not in got[0]
    assert F._refinement_net(got[0]) is None
    assert got[0]["refinement_judgment"]["state"] == "JUDGMENT_ERROR"


def test_failed_judgment_cannot_reuse_discovery_or_stale_judgment(tmp_path):
    from framework.workflows import free_research as F
    summary = {"state": "BACKTEST_COMPLETE", "metrics": {"fills": 40, "portfolio": {
        "state": "COMPLETE", "accounting_identity_ok": True, "net_pnl_krw": 500.0}}}
    frozen = {"strategy": {"strategy_id": "A"}, "discovery_summary": summary,
              "refinement_judgment_summary": summary}
    request = F.FreeResearchRequest(symbols=("001",), discovery_dates=("20260301",),
        validation_dates=("20260310",), final_dates=("20260320",))
    def replay(*args):
        raise OSError("judgment failed")
    got = F._judge_candidates([frozen], request, ("001",), replay, tmp_path, tmp_path)
    assert "refinement_judgment_summary" not in got[0]
    assert frozen["refinement_judgment_summary"] == summary
    assert got[0]["refinement_judgment"] == {"state": "JUDGMENT_ERROR", "basis": "validation",
        "dates": ["20260310"], "errors": ["OSError('judgment failed')"]}
    assert F._refinement_net(got[0]) is None
    assert F._next_round_parents(got, 1) == []
    assert F._next_round_parents(got, 2) == []


def test_child_can_design_its_exit_from_the_catalog():
    """자식 제안의 exit 는 카탈로그 값이어야 하고, 격자의 같은 칸과 같은 선택이 된다."""
    from framework import exits
    good = {"upper": "TRAILING", "trailing_ticks": 2, "trailing_rest_seconds": 60, "price_stop_spread": 5.0,
            "time_stop_seconds": 180, "lower_execution": "MARKET"}
    assert refinement_agent.exit_problem(good) is None
    choice = refinement_agent.exit_choice(good)
    assert exits.exit_choice_id(choice) in {exits.exit_choice_id(c) for c in exits.exit_grid()}
    assert refinement_agent.exit_problem({**good, "time_stop_seconds": 7}) is not None      # 격자 밖
    assert refinement_agent.exit_problem({"upper": "TRAILING"}) is not None
    long_hold = {"upper": "TARGET", "target_pct": 1.0, "price_stop_spread": None, "time_stop_seconds": 3600}
    assert refinement_agent.exit_problem(long_hold) is None


def test_beam_carries_the_top_children_and_judgment_dates_keep_validation_clean(tmp_path):
    from dataclasses import replace
    from framework.workflows import free_research as F
    from framework.tests.test_free_research import request

    def unit(sid, net, fills=1000):
        s = {"state": "BACKTEST_COMPLETE", "metrics": {"fills": fills, "portfolio": {
            "state": "COMPLETE", "accounting_identity_ok": True, "net_pnl_krw": net}}}
        return {"strategy": {"strategy_id": sid}, "discovery_summary": s, "refinement_judgment_summary": s}

    kids = [unit("A", 10.0), unit("B", 30.0), unit("C", 20.0)]
    assert [f["strategy"]["strategy_id"] for f in F._next_round_parents(kids, 2)] == ["B", "C"]
    assert [f["strategy"]["strategy_id"] for f in F._next_round_parents(kids, 1)] == ["B"]
    seen = []
    base = request(None)
    judged_request = replace(base, refinement_judgment_dates=("20260310",))

    def replay(frozen, symbols, dates, output, workers, root):
        seen.append(tuple(dates))
        return {"state": "BACKTEST_COMPLETE", "metrics": {"portfolio": {"net_pnl_krw": 1.0}}}

    out = F._judge_candidates([unit("A", 1.0)], judged_request, ("001",), replay, tmp_path, tmp_path)
    assert seen == [("20260310",)] and out[0]["refinement_judgment"]["basis"] == "judgment"
    with pytest.raises(ValueError):   # 판정 날은 Validation 과 겹칠 수 없다
        F._validate_dates(replace(base, refinement_judgment_dates=tuple(base.validation_dates[:1])))
