"""Validation 이후 시스템 연결의 작은 계약 검사."""

from __future__ import annotations

import pytest
import pandas as pd

from framework import profit_target as PT
from framework.contracts.artifacts import create_artifact, write_artifact
from framework.modules import backtest


def schedule() -> ResearchSchedule:
    return ResearchSchedule(
        validation_dates=("20260323",),
        search_fit_dates=("20260330",),
        search_confirm_dates=("20260401",),
        backtest_dates=("20260407",),
        terminal_oos_dates=("20260420",),
    )




def test_profit_target_uses_the_fill_conditional_gross_hurdle():
    result = PT.evaluate({"fills": 2, "gross_bps_total": 50.0, "net_bps_total": 4.0})
    assert result["accounting_identity_ok"] is True
    assert result["mean_gross_bps_per_fill"] == 25.0
    assert result["eligibility_condition_passed"] is True
    assert result["primary_condition_passed"] is True
    assert result["success"] is True










def test_backtest_module_keeps_missing_lock_as_a_non_execution(tmp_path):
    result = backtest.run({"lock": None}, symbols=("001",), dates=("20260407",),
                          output=tmp_path / "backtest", root=tmp_path,
                          stage="FINAL_BACKTEST")
    assert result == {"state": "NO_PARAMETER_LOCK", "reason": "확인된 parameter lock이 없다"}


def test_batch_backtest_splits_a_shared_ledger_back_into_contract_artifacts(tmp_path, monkeypatch):
    calls = []
    calibration_grids = []

    def fake_run_backtest(contracts, members, dates, output, **kwargs):
        calls.append((dict(contracts), dict(members), tuple(dates), kwargs["workers"]))
        rows = []
        parts = []
        for contract_id in contracts:
            rows.append({"contract_id": contract_id, "symbol": "001", "date": dates[0],
                         "entry_tick": 1, "exit_tick": -1, "episode_index": 0,
                         "status": "UNFILLED", "net_bps": 0.0, "gross_bps": 0.0})
            parts.append({"contract_id": contract_id, "symbol": "001", "date": dates[0],
                          "raw_signal_ticks": 1, "signal_episodes": 1,
                          "blocked_signal_ticks": 0, "decisions": 1, "filled": 0,
                          "censored": 0, "unfilled": 1})
        pd.DataFrame(rows).to_parquet(output, index=False)
        return {
            "contracts": sorted(contracts), "rows": len(rows), "partitions": len(parts),
            "by_partition": parts, "totals": {
                "raw_signal_ticks": len(parts), "signal_episodes": len(parts),
                "blocked_signal_ticks": 0, "decisions": len(parts), "filled": 0,
                "censored": 0, "unfilled": len(parts)},
            "entry_execution": "limit_bid1_hold_through", "missing": [], "errors": [],
            "legacy_programs": {}, "runtime": {"raw_loads_avoided": 1},
        }

    monkeypatch.setattr(backtest.K, "run_backtest", fake_run_backtest)
    monkeypatch.setattr(backtest, "execution_workers", lambda: 2)
    monkeypatch.setattr(backtest.K, "check_contract", lambda *_args, **_kwargs: {"ok": True, "problems": []})
    monkeypatch.setattr(backtest.S, "calibration_table",
                        lambda _symbols, _dates, config, _root: (
                            calibration_grids.append(config.grid) or pd.DataFrame()))
    monkeypatch.setattr(backtest.S, "parameter_values_for_table",
                        lambda *_args, **_kwargs: {"001:20260407": {"q_book_imbalance": 0.5}})
    monkeypatch.setattr(backtest.S, "trading_calendar", lambda *_args, **_kwargs: ("20260406",))

    def search_result(hypothesis_id, value):
        return {
            "lock": {"status": "PARAMETER_LOCKED", "parameter": "q_book_imbalance",
                     "value": value, "parameters": {"q_book_imbalance": value}},
            "parameterized_template": {"hypothesis_id": hypothesis_id,
                                       "profit_target": PT.canonical_target()},
            "amended_specification": {"profit_target": PT.canonical_target(),
                                      "search_boundary": {"allowed_parameters": [{
                "name": "q_book_imbalance", "feature": "book_imbalance",
                "threshold_source": {"kind": "prior_valid_day_symbol_quantile"}}]}},
        }

    results = backtest.run_batch(
        {"H1": search_result("H1", 0.5), "H2": search_result("H2", 0.6)}, symbols=("001",),
        dates=("20260407",), output=tmp_path / "validation", root=tmp_path,
        stage="VALIDATION_BACKTEST")

    assert len(calls) == 1
    assert calls[0][3] == 2
    assert calibration_grids == []  # rolling q는 V9 실행 중에만 푼다
    assert set(calls[0][0]) == {"H1", "H2"}
    assert set(results) == {"H1", "H2"}
    for hypothesis_id in ("H1", "H2"):
        assert (tmp_path / "validation" / "units" / hypothesis_id / "ledger.parquet").is_file()
        assert results[hypothesis_id]["metrics"]["scorable"] == 1




















