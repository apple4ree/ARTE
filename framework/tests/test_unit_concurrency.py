"""unit(부모·정제 자식) 을 겹쳐 돌려도 결과가 같아야 한다.

병렬화는 **시도 횟수 N 을 바꾸지 않는다** — 같은 칸을 더 빨리 도는 것뿐이다. 그래서 결과가
달라지면 병렬화가 아니라 버그다. 이 파일이 그것을 고정한다.

프로세스로 나누는 이유는 `portfolio._PREPARED` 가 모듈 전역이어서다. 같은 프로세스에서 unit
둘을 동시에 돌리면 서로의 준비 입력을 덮어쓴다.
"""
from __future__ import annotations

import multiprocessing as mp

import pytest

from framework.workflows import free_research as F


def test_serial_is_the_default():
    """아무것도 주지 않으면 지금까지처럼 하나씩 돈다."""
    request = F.FreeResearchRequest(symbols=("A",), discovery_dates=("1",),
                                    validation_dates=("2",), final_dates=("3",))
    assert request.unit_concurrency == 1
    assert F._unit_concurrency(request, F.replay_variant) == 1


def test_a_custom_replay_falls_back_to_serial():
    """가짜 replay 는 프로세스 경계를 못 넘는다. 조용히 틀리는 것보다 느린 쪽이 낫다."""
    request = F.FreeResearchRequest(symbols=("A",), discovery_dates=("1",),
                                    validation_dates=("2",), final_dates=("3",),
                                    unit_concurrency=4)
    assert F._unit_concurrency(request, F.replay_variant) == 4
    assert F._unit_concurrency(request, lambda *a, **k: {}) == 1


def _double(value):
    return value * 2


def test_run_units_keeps_the_requested_order():
    """결과 순서가 제출 순서와 같아야 한다 — 산출물 기록이 순서에 의존한다."""
    from functools import partial

    specs = [(f"u{i}", partial(_double, i)) for i in range(6)]
    serial = F._run_units(specs, concurrency=1)
    assert list(serial) == [f"u{i}" for i in range(6)]
    if "fork" in mp.get_all_start_methods():
        parallel = F._run_units(specs, concurrency=3)
        assert parallel == serial, (parallel, serial)


def test_announce_fires_once_per_unit():
    from functools import partial

    seen = []
    F._run_units([(f"u{i}", partial(_double, i)) for i in range(4)], concurrency=1,
                 announce=lambda name, index, total: seen.append((name, index, total)))
    assert seen == [("u0", 0, 4), ("u1", 1, 4), ("u2", 2, 4), ("u3", 3, 4)]


def test_parallel_refuses_when_fork_is_unavailable(monkeypatch):
    from functools import partial

    monkeypatch.setattr(mp, "get_all_start_methods", lambda: ["spawn"])
    with pytest.raises(RuntimeError, match="fork"):
        F._run_units([("a", partial(_double, 1)), ("b", partial(_double, 2))], concurrency=2)


def test_discovery_and_refinement_both_use_the_same_helper():
    """한쪽만 병렬이면 일정 추정이 어긋난다. 두 루프가 같은 헬퍼를 쓰는지 본다."""
    import inspect

    source = inspect.getsource(F.run)
    assert source.count("_run_units(") >= 1
    refine = inspect.getsource(F._run_refinement)
    assert "_run_units(" in refine
