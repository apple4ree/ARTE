"""청산 카탈로그의 추적 축이 시장에 따라 바뀌는지 본다.

한국은 호가 단위가 가격대별 계단이라 한 칸이 가격의 0.033~0.61%(중앙 0.126%)에 머물고,
그 크기가 단기 변동과 비슷해 "몇 칸" 이 의미 있는 눈금이 된다. 미국은 $0.01 고정이라 한 칸이
0.0005%(ASML) ~ 0.055%(BMNR) 로 100배 벌어져, 1~4칸이 고가주에서 사자마자 팔게 만든다
(실측: 2칸이면 NVDA 보유 1.9초·순이익 −$54,934). 그래서 축을 시장이 고른다.
"""
from __future__ import annotations

import json

import pytest

from framework import exits


def _spec(tmp_path, **extra):
    spec = {"schema": "framework_market.v1", "market_id": "TEST", "fee_bps": 1.0, **extra}
    path = tmp_path / "m.json"
    path.write_text(json.dumps(spec), encoding="utf-8")
    return path


def _use(monkeypatch, path):
    from framework import market
    monkeypatch.setenv(market.ENV, str(path))
    monkeypatch.setattr(market, "_applied", {})


def test_default_axis_is_percent_from_half_a_percent():
    """spec 에 없으면 한국 동작: % 축 0.5% 이상, 상한은 TRAILING·TARGET, 손절 최소 거리 0.5% (2026-10-27)."""
    assert exits.trailing_axis() == exits.TRAILING_AXIS_PCT
    assert exits.trailing_values() == exits.KRX_TRAILING_PCT and min(exits.trailing_values()) >= 0.5
    assert exits.upper_kinds() == (exits.UPPER_TRAILING, exits.UPPER_TARGET)
    assert exits.exit_min_distance_pct() == 0.5


def test_grid_size_follows_the_axis_vocabulary(monkeypatch):
    """칸 수는 그 축의 격자 크기에 비례한다.

    전에는 두 축이 둘 다 4칸이어서 "축을 바꿔도 칸 수가 같다"로 적어 뒀다. % 축은 9/29 탐색이
    최솟값 0.1 을 골라서 아래로 0.075·0.05 를 열었고 더 이상 4칸이 아니다. 예산은 spec 이
    `exit_trailing_pct` 로 부분집합을 골라 맞춘다.
    """
    ticks = len(exits.exit_grid())
    monkeypatch.setattr(exits, "trailing_axis", lambda: exits.TRAILING_AXIS_PCT)
    monkeypatch.setattr(exits, "trailing_values", lambda: exits.TRAILING_PCT)
    assert len(exits.exit_grid()) > ticks
    monkeypatch.setattr(exits, "trailing_values", lambda: exits.TRAILING_PCT[:len(exits.TRAILING_TICKS)])
    assert len(exits.exit_grid()) == ticks


def test_spec_narrows_the_trailing_axes(tmp_path, monkeypatch):
    """spec 이 추적 폭·대기·보유 상한의 부분집합을 고른다. 격자 밖 값은 거절한다."""
    _use(monkeypatch, _spec(tmp_path, trailing_axis="pct", exit_upper_kinds=["TRAILING"],
                            exit_price_stop_multiples=[None], exit_lower_executions=["ASK1_FOLLOW"],
                            exit_trailing_pct=[0.05, 0.1], exit_trailing_rest_seconds=[900],
                            exit_trailing_time_stop_seconds=[900]))
    assert exits.trailing_values() == (0.05, 0.1)
    assert exits.trailing_rest_values() == (900.0,)
    assert exits.trailing_time_stop_values() == (900.0,)
    assert len(exits.exit_grid()) == 2

    bad = tmp_path / "bad"
    bad.mkdir()
    _use(monkeypatch, _spec(bad, trailing_axis="pct", exit_trailing_pct=[0.123]))
    with pytest.raises(ValueError, match="exit_trailing_pct"):
        exits.trailing_values()


def test_percent_axis_fills_the_bp_field_not_the_tick_field(monkeypatch):
    monkeypatch.setattr(exits, "trailing_axis", lambda: exits.TRAILING_AXIS_PCT)
    monkeypatch.setattr(exits, "trailing_values", lambda: exits.TRAILING_PCT)
    choice = exits.exit_choice(exits.UPPER_TRAILING, trailing_ticks=0.2, trailing_rest_seconds=900.0,
                              price_stop_spread=None, time_stop_seconds=900.0,
                              lower_execution=exits.LOWER_MARKET)
    fields = exits.profile_exit_fields(choice)
    assert fields["trailing_drawdown_gross_bps"] == -20.0     # 0.2% = 20bp
    assert fields["trailing_drawdown_ticks"] is None
    assert "0.2PCT" in exits.exit_choice_id(choice)


def test_tick_axis_still_fills_the_tick_field(monkeypatch):
    # 칸 축·ASK1_FIXED 의 동작을 본다. 한국 기본은 2026-10-27 부터 % 축(0.5% 이상)·TRAILING·TARGET 이다
    monkeypatch.setattr(exits, "trailing_axis", lambda: exits.TRAILING_AXIS_TICK)
    monkeypatch.setattr(exits, "upper_kinds", lambda: exits.UPPER_KINDS)
    choice = exits.exit_choice(exits.UPPER_TRAILING, trailing_ticks=2, trailing_rest_seconds=900.0,
                              price_stop_spread=None, time_stop_seconds=900.0,
                              lower_execution=exits.LOWER_MARKET)
    fields = exits.profile_exit_fields(choice)
    assert fields["trailing_drawdown_ticks"] == 2.0
    assert fields["trailing_drawdown_gross_bps"] is None
    assert "2T" in exits.exit_choice_id(choice)


def test_a_value_outside_the_axis_grid_is_refused(monkeypatch):
    monkeypatch.setattr(exits, "trailing_axis", lambda: exits.TRAILING_AXIS_PCT)
    monkeypatch.setattr(exits, "trailing_values", lambda: exits.TRAILING_PCT)
    with pytest.raises(ValueError):
        exits.exit_choice(exits.UPPER_TRAILING, trailing_ticks=2.5, trailing_rest_seconds=900.0,
                          price_stop_spread=None, time_stop_seconds=900.0,
                          lower_execution=exits.LOWER_MARKET)


def test_percent_grid_brackets_the_current_default():
    """현재 미국 기본값 0.2% 가 격자 안에 있고, 양쪽으로 열려 있어야 한다."""
    assert 0.2 in exits.TRAILING_PCT
    assert min(exits.TRAILING_PCT) < 0.2 < max(exits.TRAILING_PCT)
