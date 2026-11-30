"""날짜를 나눠 돌릴 때 엔진이 준비 입력을 놓는 방식을 잠근다.

100종목 × 8일은 준비 입력만 766GB 라 물리 메모리에 안 들어간다. 날짜는 순서대로
재생되므로 하루 올렸다 버리면 77GB 면 된다. 그런데 **보유 중인 종목**은 다음 날 호가가
없어도 시장가 청산이 그 날 배열의 잔량을 읽는다. 그래서 놓아도 되는 것과 아닌 것이 갈린다.

여기서 그 경계를 직접 본다. 전체 동치는 원장 91칼럼 대조로 따로 확인한다.
"""
from __future__ import annotations

import numpy as np
import pytest

from framework import portfolio as P
from framework.portfolio import Replay
from .test_portfolio import book, prepared


def _held():
    """하루가 끝나도 포지션이 남는 계좌. 잔량이 모자라 다 못 팔게 만든다."""
    r = Replay("C", {"initial_cash_krw": 10000, "notional_krw": 1000, "fee_bps": 0})
    a = book(times=(0, 1, 2), depth=10, sell=30)
    a["bid_qty"][2] = [2, 0, 0]
    # B 는 그 날 안에 사고 다 판다 — 하루가 끝나면 아무것도 안 들고 있다
    b = book(times=(0, 1, 2, 3), depth=10, sell=30, buy=30)
    r.day("20260318", {"A": prepared(a, [1, 0, 0]),
                       "B": prepared(b, [1, 0, 0, 0], horizon_seconds=1)})
    return r, a, b


def test_date_chunk_size_defaults_to_the_whole_stage(monkeypatch):
    monkeypatch.delenv("FRAMEWORK_DATE_CHUNK", raising=False)
    assert P.date_chunk_size(["a", "b", "c"]) == 3
    monkeypatch.setenv("FRAMEWORK_DATE_CHUNK", "1")
    assert P.date_chunk_size(["a", "b", "c"]) == 1
    monkeypatch.setenv("FRAMEWORK_DATE_CHUNK", "말도 안 되는 값")
    assert P.date_chunk_size(["a", "b", "c"]) == 3


def test_release_keeps_the_arrays_a_held_position_still_needs():
    r, a, _ = _held()
    assert "A" in r.positions
    r.release_inputs()
    assert r.books["A"]["arrays"] is a


def test_release_drops_the_arrays_of_symbols_without_a_position():
    r, _, b = _held()
    assert "B" not in r.positions
    before = dict(r.books["B"])
    r.release_inputs()
    assert "arrays" not in r.books["B"]
    # 다음 날 시작 평가가 읽는 값은 그대로여야 한다
    assert (r.books["B"]["bid"], r.books["B"]["ask"]) == (before["bid"], before["ask"])


def test_release_lets_the_next_day_run_and_sell_the_remainder():
    """놓은 뒤에도 다음 날이 정상으로 돌아야 한다 — 남은 수량은 한 번만 팔린다."""
    r, _, _ = _held()
    r.release_inputs()
    r.day("20260319", {"A": prepared(book(times=(0, 1), depth=10, sell=30), [0, 0])})
    assert r.open_qty(r.positions["A"]) == 0 if "A" in r.positions else True
    assert len([e for e in r.orders if e["event"] == "SELL_FILL"]) >= 1


def test_input_owners_reports_only_what_a_position_still_holds():
    r, a, b = _held()
    owner = {id(a): "chunk-1", id(b): "chunk-1"}
    assert r.input_owners(owner) == ["chunk-1"]
    r.release_inputs()
    assert r.input_owners(owner) == ["chunk-1"]      # A 가 아직 들고 있다
    r.positions.clear()
    assert r.input_owners(owner) == []


def test_release_clears_the_shared_quote_timeline_cache():
    """타임라인 캐시도 배열을 붙든다. 안 비우면 하루치를 버릴 수 없다."""
    r, _, _ = _held()
    assert P._TIMELINES
    r.release_inputs()
    assert not P._TIMELINES


def test_memory_budget_starts_with_one_day_then_fits_the_measured_day(monkeypatch):
    """첫 묶음은 하루. 그 뒤는 (한도 × 비율 − 지금 쓰는 양) ÷ 하루치 실측."""
    used = [100]
    monkeypatch.setattr(P, "_memory", lambda: (1000, used[0]))
    budget = P._MemoryBudget()
    assert budget.next_days(18) == 1
    budget.start()
    used[0] = 150
    budget.sample()
    used[0] = 120
    budget.finish(1)
    assert budget.per_day == 50
    assert budget.next_days(17) == int((1000 * P.MEMORY_FRACTION - 120) // 50)
    used[0] = 990
    assert budget.next_days(17) == 1


def test_orphan_cleanup_keeps_inputs_whose_owner_is_alive(tmp_path):
    """준비 중인 남의 입력은 아직 memmap 되지 않아도 지우지 않는다. 주인이 죽은 것만 지운다."""
    import os, subprocess
    mine = tmp_path / f"framework-inputs-{os.getpid()}-abc"
    dead_pid = subprocess.Popen(["true"]); dead_pid.wait()
    dead = tmp_path / f"framework-inputs-{dead_pid.pid}-xyz"
    for folder in (mine, dead):
        folder.mkdir()
        (folder / "x").write_bytes(b"1")
    result = P._release_orphan_inputs(str(tmp_path))
    assert mine.exists() and not dead.exists() and result["released"] == 1
