import pytest

from framework.config import write_json
from framework.evaluation.results import display, lookup


def test_final_accounts_separate_from_run_state(tmp_path):
    write_json(tmp_path / "status.json", {"state": "OOS2_RUNNING", "updated_at": "2026-10-02"})
    write_json(tmp_path / "research_run.json",
               {"payload": {"state": "FINAL_COMPLETE", "created_at": "2026-10-01"}})
    batch = tmp_path / "06_final/batch"
    write_json(batch / "ledger_manifest.json", {"missing": [
        {"contract_id": "other", "reason": "other gap"}, {"contract_id": "b", "reason": "missing tick"}]})
    complete = {"state": "COMPLETE", "net_pnl_krw": 30, "accounting_identity_ok": True}
    units = {"a": {"metrics": {"portfolio": complete}},
             "b": {"ledger": str(batch / "ledger.parquet"), "ledger_contract_id": "b",
                   "metrics": {"portfolio": {"state": "INCOMPLETE", "net_pnl_krw": 100}}},
             "c": {"state": "BACKTEST_ERROR", "errors": ["fixture"]},
             "d": {"state": "BACKTEST_COMPLETE", "metrics": {"net_bps_total": 200}}}
    write_json(tmp_path / "06_final/final_artifact.json", {"payload": {"units": units}})
    result = lookup(tmp_path, "b")
    assert result["state"] == "OOS2_RUNNING"
    assert result["final_accounts"] == {"total": 4, "COMPLETE": 1, "INCOMPLETE": 1, "ERROR": 1, "UNKNOWN": 1}
    assert result["ranking"] == [{"strategy": "a", "net_pnl_krw": 30}]
    assert "입력 누락 1건  missing tick" in display(result)
    with pytest.raises(ValueError, match="전략을 찾을 수 없어"):
        lookup(tmp_path, "missing")


def test_absent_final_is_distinct_from_empty_final(tmp_path):
    write_json(tmp_path / "status.json", {"state": "ERROR", "error": "interrupted"})
    assert lookup(tmp_path)["final_accounts"] is None
    write_json(tmp_path / "05_final/final_artifact.json", {"payload": {"units": {}}})
    assert lookup(tmp_path)["final_accounts"]["total"] == 0
