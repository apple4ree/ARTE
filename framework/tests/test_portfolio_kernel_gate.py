"""커널 청산 게이트를 켜고 끈 결과가 같은지 본다.

게이트는 "이 호가에서는 아무 일도 못 일어난다" 를 커널이 증명하면 Python 판정을 건너뛴다.
틀려도 예외가 나지 않고 **원장만 조용히 달라진다** — 실측으로 두 번 그랬다. 같은 종목에
두 번째로 들어갈 때 이전 포지션의 최고 ASK1 이 남아 있었고, 커널이 건너뛴 호가에서 Python
장부가 낡아 `mark()` 가 옛 시세를 봤다. 그래서 같은 입력에 같은 출력인지를 직접 잠근다.

`FRAMEWORK_KERNEL_GATE=0` 은 게이트 이전 경로다. 두 경로가 같아야 한다.
"""
from __future__ import annotations

import numpy as np

from framework.portfolio import Replay
from .test_portfolio import book, prepared

SETTINGS = {"initial_cash_krw": 10000, "notional_krw": 1000, "fee_bps": 0}


def _day(monkeypatch, gate: str, prepared_by_symbol):
    monkeypatch.setenv("FRAMEWORK_KERNEL_GATE", gate)
    r = Replay("C", dict(SETTINGS))
    r.day("20260318", prepared_by_symbol)
    return r


def _same(monkeypatch, prepared_by_symbol):
    off = _day(monkeypatch, "0", prepared_by_symbol())
    on = _day(monkeypatch, "1", prepared_by_symbol())
    assert off.orders == on.orders
    assert off.rows == on.rows
    assert off.summary(["20260318"]) == on.summary(["20260318"])
    return on


def _rising_then_falling(signal, **changes):
    a = book(times=tuple(range(16)), depth=10, sell=50, buy=50)
    a["ask_price"][:] = np.c_[np.r_[np.full(8, 101.0), np.full(8, 108.0)],
                              np.zeros(16), np.zeros(16)] + np.array([0, 1, 2])
    a["bid_price"][:] = a["ask_price"] - 1.0
    a["sell_min_price"][:] = a["bid_price"][:, 0]
    a["buy_max_price"][:] = a["ask_price"][:, 0]
    return prepared(a, signal, **changes)


def test_trailing_hold_gives_the_same_ledger(monkeypatch):
    """보유만 하는 구간이 길 때 — 게이트가 실제로 건너뛰는 상황."""
    on = _same(monkeypatch, lambda: {"A": _rising_then_falling(
        [1] + [0] * 15, trailing_drawdown_gross_bps=-30, horizon_seconds=12)})
    assert [e["event"] for e in on.orders].count("BUY_FILL") == 1


def test_the_kernel_peak_always_matches_the_current_position(monkeypatch):
    """등급과 무관하게 커널의 최고 ASK1 은 **지금** 포지션의 값이어야 한다.

    커널이 올린 값을 나중에 `state["peak"]` 으로 되돌리기 때문에, 배열에 이전 포지션의
    최고가가 남아 있으면 그것이 새 포지션으로 넘어간다. 그러면 "20bp 하락" 이 진입하자마자
    성립해 즉시 청산된다 (실측: 보유 중앙 48.3초 → 1.1초, 체결 233 → 2,994).

    증상은 같은 종목에 두 번 들어갈 때만 드러나서 재현이 까다롭다. 그래서 증상 대신
    깨진 불변식을 직접 잠근다.
    """
    seen = []
    original = Replay._fill_gate

    def spy(self, symbols, symbol_ids, gate, peak, *rest):
        original(self, symbols, symbol_ids, gate, peak, *rest)
        for symbol, state in self.positions.items():
            sid = symbol_ids.get(symbol)
            if sid is not None:
                seen.append((symbol, float(peak[sid]), float(state.get("peak", 0.0))))

    monkeypatch.setattr(Replay, "_fill_gate", spy)
    _day(monkeypatch, "1", {"A": _rising_then_falling(
        [1, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0],
        trailing_drawdown_gross_bps=-30, horizon_seconds=4)})
    assert seen
    assert [row for row in seen if row[1] != row[2]] == []


def test_second_entry_in_the_same_symbol_gives_the_same_ledger(monkeypatch):
    """같은 종목 재진입 — 첫 포지션이 높은 값에서 최고를 찍고 빠진 뒤 낮은 값에서 다시 들어간다."""
    def build():
        a = book(times=tuple(range(16)), depth=10, sell=50, buy=50)
        level = np.r_[np.full(6, 120.0), np.full(10, 101.0)]
        a["ask_price"][:] = level[:, None] + np.array([0.0, 1.0, 2.0])
        a["bid_price"][:] = a["ask_price"] - 1.0
        a["sell_min_price"][:] = a["bid_price"][:, 0]
        a["buy_max_price"][:] = a["ask_price"][:, 0]
        return {"A": prepared(a, [1, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0],
                              trailing_drawdown_gross_bps=-30, horizon_seconds=4)}
    on = _same(monkeypatch, build)
    assert [e["event"] for e in on.orders].count("BUY_FILL") == 2


def test_two_symbols_competing_for_one_slot_give_the_same_ledger(monkeypatch):
    """자리 다툼이 있을 때 — 한쪽을 건너뛰면 다른 쪽 우선순위가 달라질 수 있는 자리."""
    def build():
        return {"A": _rising_then_falling([1] + [0] * 15,
                                          trailing_drawdown_gross_bps=-30, horizon_seconds=12),
                "B": _rising_then_falling([0, 0, 1] + [0] * 13,
                                          trailing_drawdown_gross_bps=-30, horizon_seconds=12)}
    _same(monkeypatch, build)


def test_stop_loss_while_holding_gives_the_same_ledger(monkeypatch):
    """손절선도 커널이 재는 값이다. 게이트가 그 호가를 건너뛰면 손절을 놓친다."""
    def build():
        a = book(times=tuple(range(12)), depth=10, sell=50, buy=50)
        a["bid_price"][6:] = [80, 79, 78]
        a["ask_price"][6:] = [81, 82, 83]
        a["sell_min_price"][:] = a["bid_price"][:, 0]
        a["buy_max_price"][:] = a["ask_price"][:, 0]
        return {"A": prepared(a, [1] + [0] * 11, stop_gross_bps=-100,
                              trailing_drawdown_gross_bps=-500, horizon_seconds=20)}
    on = _same(monkeypatch, build)
    assert on.rows[0]["exit_reason"]
