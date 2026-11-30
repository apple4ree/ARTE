"""봉 단위 외부 모델(LSTM·DQN·FaVOR 등) 신호를 정본 계좌 엔진으로 집행한다.

정본(`workflows/free_research`·`catalog`)은 건드리지 않는다. 계좌 엔진만 재사용한다.
이 파일이 지키는 것은 둘 — **인과성**(봉을 보고 같은 봉에서 사지 않는다)과
**집행 동일성**(비교군도 우리 가설과 똑같은 체결·청산을 쓴다).
"""
from __future__ import annotations

import numpy as np
import pytest

from framework import bars, canonical as K, external_signal as X
from framework.tests.test_bars import _arrays as _bar_arrays


def _arrays(**kwargs):
    """계좌 엔진은 체결량 배열도 읽는다. 봉 픽스처에 그것만 더한다."""
    arrays = _bar_arrays(**kwargs)
    ticks = len(arrays["time_s"])
    arrays["buy_volume"] = np.full(ticks, 50.0)
    arrays["sell_volume"] = np.full(ticks, 50.0)
    arrays["buy_max_price"] = arrays["ask_price"][:, 0].copy()
    arrays["sell_min_price"] = arrays["bid_price"][:, 0].copy()
    return arrays


def test_a_bar_decision_fires_on_the_next_bars_first_tick():
    arrays = _arrays()                      # 60틱짜리 봉 10개
    table = bars.minute_bars(arrays)
    signal = X.signal_from_bars(arrays, table, np.ones(len(table), bool))
    fired = np.flatnonzero(signal)
    # 봉 0을 보고 봉 1의 첫 틱(60)에서 산다. 마지막 봉은 뒤에 틱이 없어 버린다
    assert list(fired) == list(range(60, 600, 60))
    assert len(fired) == len(table) - 1


def test_a_decision_never_fires_inside_the_bar_that_produced_it():
    arrays = _arrays()
    table = bars.minute_bars(arrays)
    for i in range(len(table)):
        enter = np.zeros(len(table), bool)
        enter[i] = True
        fired = np.flatnonzero(X.signal_from_bars(arrays, table, enter))
        if table["decision_tick"].iloc[i] < 0:
            assert len(fired) == 0, "마지막 봉은 행동할 수 없다"
            continue
        assert len(fired) == 1
        assert fired[0] > table["last_tick"].iloc[i], "같은 봉 안에서 사면 미래를 본다"


def test_one_decision_makes_at_most_one_entry_opportunity():
    """신호를 다음 봉 내내 켜 두면 봉 하나에 여러 번 진입한다 — 원래 방법과 달라진다."""
    arrays = _arrays()
    table = bars.minute_bars(arrays)
    signal = X.signal_from_bars(arrays, table, np.ones(len(table), bool))
    assert signal.sum() == len(table) - 1


def test_signal_length_must_match_the_tick_count():
    arrays = _arrays()
    table = bars.minute_bars(arrays)
    with pytest.raises(ValueError, match="봉 수"):
        X.signal_from_bars(arrays, table, np.ones(len(table) + 1, bool))


def test_execution_rules_come_from_the_canonical_profile_not_from_here():
    """비교군이 우리 가설과 다른 체결 규칙으로 돌면 비교가 방법의 비교가 아니게 된다."""
    profile = K.trailing900_exit_profile(max_open_orders=10, close_guard=K.CLOSE_GUARD)
    job = X._job(profile)
    assert job["limit_entry"] and job["limit_exit"]
    assert job["trailing_drawdown_gross_bps"] == profile["exit"]["trailing_drawdown_gross_bps"]
    assert job["horizon_seconds"] == profile["exit"]["max_holding_seconds"]
    assert job["stop_gross_bps"] == profile["exit"]["stop_gross_bps"]


def test_replay_runs_the_account_engine_and_refuses_a_mismatched_signal():
    profile = K.trailing900_exit_profile(max_open_orders=10, close_guard=None)
    arrays = _arrays(ticks=300)
    table = bars.minute_bars(arrays)
    signal = X.signal_from_bars(arrays, table, np.ones(len(table), bool))
    out = X.replay({"20260318": {"A": (arrays, signal)}}, profile)
    assert out["portfolio"]["state"] in {"COMPLETE", "INCOMPLETE"}
    assert out["dates"] == ["20260318"]
    with pytest.raises(ValueError, match="신호 길이"):
        X.replay({"20260318": {"A": (arrays, signal[:-1])}}, profile)


def test_the_module_does_not_import_the_research_pipeline():
    """정본 파이프라인을 import 로 끌어들이지 않는다 — 비교군 사정이 거기 새지 않게.

    산문이 아니라 실제 import 문만 본다.
    """
    import ast
    import pathlib

    tree = ast.parse(pathlib.Path(X.__file__).read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.update(f"{node.module or ''}.{a.name}" for a in node.names)
    assert not any("free_research" in name or "catalog" in name for name in imported), imported
    # 계좌 엔진과 봉 집계기만 쓴다
    assert {n for n in imported if n.startswith(".")} <= {".portfolio.Replay", ".bars"}
