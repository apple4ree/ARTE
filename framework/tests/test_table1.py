from framework.workflows import table1
import pytest


@pytest.mark.parametrize("name,metadata", [("lstm", "result.json"), ("alphaqcm", "best.json")])
def test_pretrained_scores_are_reused_without_launching_training(tmp_path, monkeypatch, name, metadata):
    import pandas as pd
    from framework.config import write_json
    from framework.workflows import table1_queue as Q
    method = tmp_path / name
    scores = method / f"training/runs/{name}/a10/s0"
    scores.mkdir(parents=True)
    for split in ("valid", "test"):
        pd.DataFrame({"score": [0.1]}).to_parquet(scores / f"scores_{split}.parquet")
    write_json(scores / metadata, {"model": name})
    write_json(method / "training_status.json", {"state": "COMPLETE"})
    monkeypatch.setattr(Q.subprocess, "Popen", lambda *a, **k: pytest.fail("Duplicate training"))
    assert Q.train(name, tmp_path, "/unused/python", {}, gpu=0) == scores
    (scores / "scores_test.parquet").unlink()
    with pytest.raises(FileNotFoundError):
        Q.train(name, tmp_path, "/unused/python", {}, gpu=0)


def test_gpu_training_failure_keeps_gpu_assignment_and_failure_state(tmp_path, monkeypatch):
    from framework.config import read_json
    from framework.workflows import table1_queue as Q
    seen = []

    class FailedProcess:
        pid = 123

        def __init__(self, command, **kwargs):
            seen.append(kwargs["env"]["CUDA_VISIBLE_DEVICES"])

        def wait(self):
            return 9

    monkeypatch.setattr(Q.subprocess, "Popen", FailedProcess)
    with pytest.raises(Q.subprocess.CalledProcessError):
        Q.train("patchtst", tmp_path, "/unused/python", {}, gpu=1)
    assert seen == ["1"]
    record = read_json(tmp_path / "patchtst/training_status.json")
    assert record["state"] == "FAILED" and record["gpu"] == 1


def summary(pnl, state="COMPLETE"):
    return {"state": "BACKTEST_COMPLETE", "metrics": {"portfolio": {
        "state": state, "accounting_identity_ok": state == "COMPLETE",
        "net_pnl_krw": pnl, "open_positions": {}, "fills": 1}}}


def test_validation_selection_ignores_incomplete_and_breaks_ties():
    units = {"bad": {}, "b": {}, "a": {}}
    scores = {"bad": summary(100, "INCOMPLETE"), "b": summary(-5), "a": summary(-5)}
    assert table1.select_validation(units, scores) == "a"
    with pytest.raises(ValueError, match="No complete"):
        table1.select_validation({"bad": {}}, scores)


def test_rule_uses_account_engine_and_records_selection_before_test(tmp_path, monkeypatch):
    from framework import canonical
    from framework.config import read_json
    context = {
        "symbols": ["001"], "symbols_by_date": None,
        "discovery_dates": ["20260316"], "validation_dates": ["20260317"],
        "final_dates": ["20260318"], "market": {"data_root": str(tmp_path)},
        "optimizer": {"execution_profile": canonical.trailing900_exit_profile(),
                      "trials_per_strategy": 24, "seed": 1729, "spread_floor_bps": []},
    }
    calls = []
    frozen = {"strategy": {"strategy_id": "BL_OFI"}, "parameters": {"ofi_q": .85}}

    def optimize(strategy, *args):
        assert strategy["path_prediction"] is None
        calls.append("train")
        return {"state": "DISCOVERY_COMPLETE"}, frozen

    def search(*args):
        calls.append("exit")
        return {}, frozen

    def replay(units, symbols, dates, output, workers, root):
        assert units == {"BL_OFI": frozen}
        if dates == ("20260318",):
            assert read_json(tmp_path / "run/selection.json")["frozen_strategy"] == frozen
        calls.append(dates[0])
        result = summary(10)
        result["metrics"]["portfolio"].update(total_return=.01, max_drawdown=.02,
                                               sharpe=None, sharpe_unavailable_reason="fewer_than_20_days")
        return {"BL_OFI": result}

    monkeypatch.setattr(table1.F, "_optimize_strategy", optimize)
    monkeypatch.setattr(table1.F, "_search_exit", search)
    monkeypatch.setattr(table1.F, "replay_variant_batch", replay)
    table1.run_rule("ofi", context, tmp_path / "run", 1)
    assert calls == ["train", "exit", "20260317", "20260318"]
    result = read_json(tmp_path / "run/result.json")
    assert result["return_pct"] == 1 and result["mdd_pct"] == 2
    assert result["sharpe"] is None


def test_minute_scores_are_ranked_at_one_time_and_execute_after_bar_close():
    import numpy as np
    import pandas as pd
    from framework.workflows.table1_scores import decision_times, signal_at_next_minute
    scores = pd.DataFrame({
        "datetime": pd.to_datetime(["2026-08-24 09:30"] * 3 + ["2026-08-24 09:31"]),
        "instrument": ["B", "A", "C", "C"], "score": [1., 1., np.nan, 99.],
    }).set_index(["datetime", "instrument"])
    selected = decision_times(scores, 1)
    assert selected["instrument"].tolist() == ["A"]
    flags = signal_at_next_minute({"time_s": np.array([34259., 34260., 34261.])}, selected["datetime"])
    assert flags.tolist() == [False, True, False]


def test_score_adapter_writes_account_artifacts_with_canonical_exit(tmp_path, monkeypatch):
    import pandas as pd
    from framework import canonical
    from framework.tests.test_external_signal import _arrays
    from framework.workflows import table1_scores as S
    arrays = _arrays(ticks=300)
    score_file = tmp_path / "scores_valid.parquet"
    pd.DataFrame({"datetime": pd.to_datetime(["2026-08-24 09:30"]),
                  "instrument": ["A"], "score": [1.]}).set_index(
                      ["datetime", "instrument"]).to_parquet(score_file)
    profile = canonical.trailing900_exit_profile(close_guard=None)
    context = {"symbols": ["A"], "validation_dates": ["20260824"],
               "optimizer": {"execution_profile": profile}, "market": {"data_root": str(tmp_path)}}
    monkeypatch.setattr(S.data, "load", lambda *a, **kw: (arrays, tmp_path))
    result = S.evaluate(score_file, context, tmp_path / "validation", (1,))
    assert result["1"]["metrics"]["portfolio"]["dates"] == ["20260824"]
    assert (tmp_path / "validation/top1/trades.parquet").exists()
