"""Test(Final·OOS2) 결과가 Agent 메모리를 타고 다음 연구로 흘러가지 않는지 본다.

구간을 이렇게 나눈다 — Train(발굴·정제) + Validation 은 IS, Final(+OOS2) 은 Test.
Test 결과를 다음 전략 생성·수정·선택에 쓰면 그 구간을 이후 전략의 독립 평가로 다시 쓸 수 없다.

프롬프트에 "보지 마라"고 적는 것으로는 부족하다. 전달 데이터 자체에서 빠져야 하고,
**어떤 항목이 실리는지와 어떤 순서로 실리는지**도 Test 에 의존하면 안 된다.
"""
from __future__ import annotations

import copy

from framework import memory


def _summary(dates, *, net, fills, state="BACKTEST_COMPLETE"):
    return {"state": state, "dates": list(dates),
            "metrics": {"scorable": fills * 2, "fills": fills,
                        "net_bps_total": net, "net_bps_per_fill": net / max(fills, 1),
                        "portfolio": {"state": "COMPLETE", "accounting_identity_ok": True,
                                      "net_pnl_krw": net * 1000.0}}}


def _frozen(unit_id, *, discovery_net):
    return {"strategy": {"strategy_id": unit_id, "title": f"{unit_id} title",
                         "rationale": "why", "claims": [],
                         "entry_expression": {"op": "compare",
                                              "input": {"op": "primitive", "primitive_id": "book_imbalance"},
                                              "comparator": ">", "value": 0.2}},
            "parameters": {"q": 0.8},
            "discovery_summary": _summary(["20260101"], net=discovery_net, fills=40)}


def _world(validation_net):
    frozen = {"U1": _frozen("U1", discovery_net=10.0), "U2": _frozen("U2", discovery_net=20.0)}
    validation = {"U1": _summary(["20260201"], net=validation_net[0], fills=30),
                  "U2": _summary(["20260202"], net=validation_net[1], fills=30)}
    return frozen, validation


def test_entries_never_carry_test_results():
    frozen, validation = _world((5.0, -3.0))
    entries = memory.entries_from("run-a", frozen, validation)
    assert entries, "검증 결과가 있으면 항목이 생겨야 한다"
    for entry in entries:
        assert "validation" in entry
        for key in memory.TEST_KEYS:
            assert key not in entry, key
        # 날짜 집합에도 Test 날이 들어가면 안 된다 — 어떤 항목이 보일지가 Test 구간에 달린다
        assert set(entry["dates"]) == {"20260101"} | {validation[entry["unit"]]["dates"][0]}


def test_inclusion_no_longer_depends_on_final_existing():
    """전에는 Final 이 없으면 항목이 아예 안 생겼다. 이제 검증만 있으면 생긴다."""
    frozen, validation = _world((5.0, -3.0))
    assert len(memory.entries_from("run-a", frozen, validation)) == 2
    # 검증이 없는 unit 은 빠진다
    assert len(memory.entries_from("run-a", frozen, {"U1": validation["U1"]})) == 1


def test_agent_text_is_identical_when_only_test_numbers_change():
    """핵심 성질. Test 숫자만 바꾼 두 메모리는 Agent 에게 똑같이 보여야 한다."""
    frozen, validation = _world((5.0, -3.0))
    base = memory.entries_from("run-a", frozen, validation)

    good = copy.deepcopy(base)
    bad = copy.deepcopy(base)
    for entry, net in zip(good, (999.0, 888.0)):
        entry["oos"] = {"fills": 100, "net_bps_total": net, "net_pnl_krw": net * 1000,
                        "net_bps_per_fill": net, "bid_move_actual": "POSITIVE_OVER_COST"}
        entry["oos2"] = {"fills": 50, "net_bps_total": net}
        entry["three_stage_positive"] = True
    for entry, net in zip(bad, (-999.0, -888.0)):
        entry["oos"] = {"fills": 100, "net_bps_total": net, "net_pnl_krw": net * 1000,
                        "net_bps_per_fill": net, "bid_move_actual": "NEGATIVE"}
        entry["oos2"] = {"fills": 50, "net_bps_total": net}
        entry["three_stage_positive"] = False

    assert memory.prompt_section(good) == memory.prompt_section(bad)
    assert memory.prompt_section(good) == memory.prompt_section(base)


def test_validation_still_reaches_the_agent():
    """막아버린 게 아니라 Test 만 막은 것. 검증 숫자를 바꾸면 전달 내용이 바뀌어야 한다."""
    frozen, high = _world((50.0, -3.0))
    frozen2, low = _world((1.0, -3.0))
    assert memory.prompt_section(memory.entries_from("run-a", frozen, high)) \
        != memory.prompt_section(memory.entries_from("run-a", frozen2, low))


def test_ranking_follows_validation_not_test():
    frozen, validation = _world((5.0, 40.0))     # U2 가 검증에서 더 좋다
    entries = memory.entries_from("run-a", frozen, validation)
    for entry in entries:     # Test 는 정반대 순서를 가리키게 심는다
        entry["oos"] = {"fills": 100, "net_pnl_krw": (9e9 if entry["unit"] == "U1" else -9e9),
                        "net_bps_total": 0.0, "net_bps_per_fill": 0.0}
    text = memory.prompt_section(entries)
    best = text.split("Best ")[1]
    assert best.index("U2") < best.index("U1"), "검증 기준으로 정렬돼야 한다"


def test_legacy_entries_with_only_test_results_are_not_passed():
    """옛 형식 항목은 성과가 Test 것뿐이라 Train/Validation 과 분리할 수 없다 → 전달하지 않는다."""
    legacy = [{"run": "old", "unit": "U9", "dates": ["20250101"],
               "hypothesis": {"title": "t", "rationale": "r", "claims": []},
               "entry_expression": {"op": "primitive", "primitive_id": "book_imbalance"},
               "parameters": {},
               "oos": {"fills": 77, "net_pnl_krw": 12345.0, "net_bps_total": 12.0,
                       "net_bps_per_fill": 1.2, "bid_move_actual": "POSITIVE_OVER_COST"},
               "three_stage_positive": True}]
    assert memory.for_agent(legacy) == []
    text = memory.prompt_section(legacy)
    assert text == ""
    for needle in ("U9", "12345", "77"):
        assert needle not in text


def test_for_agent_strips_test_keys_without_touching_the_file(tmp_path):
    frozen, validation = _world((5.0, -3.0))
    entries = memory.entries_from("run-a", frozen, validation)
    entries[0]["oos"] = {"fills": 1, "net_pnl_krw": 1.0}
    path = tmp_path / "agent_memory.json"
    memory.save(path, entries)
    # 파일은 그대로 — 일괄 덮어쓰기 금지
    assert "oos" in memory.load(path)[0]
    # Agent 입력에서만 사라진다
    assert all("oos" not in e for e in memory.for_agent(memory.load(path)))


def test_build_entries_does_not_read_the_final_stage(tmp_path, monkeypatch):
    read = []
    real = memory.read_json

    def spy(path):
        read.append(str(path))
        return real(path)

    monkeypatch.setattr(memory, "read_json", spy)
    (tmp_path / "04_frozen_strategies.json").write_text("{}", encoding="utf-8")
    memory.build_entries(tmp_path)
    assert not any("06_final" in p or "07_oos2" in p for p in read), read


# ── Agent 의 직접 파일 접근 ────────────────────────────────────────────────────
# 메모리에서 Test 숫자를 빼도, Agent 가 06_final 경로를 알면 도구나 셸로 직접 읽을 수 있다.
# codex 는 --sandbox read-only 로 도는데 그건 "쓰기 금지"지 "읽기 금지"가 아니다.
# (이 컨테이너에서는 bwrap 이 막혀 Agent 셸 자체가 안 돌지만, 그건 환경 덕분이지 보장이 아니다.)
# 그래서 우리가 보장하는 것은 **Test 경로를 Agent 에게 알려주지 않는다** 이다.
import pytest

from framework.agents import loss_ledger, price_path
from framework.agents.runtime import LeakedTestArtifact, assert_no_test_artifact, invoke


def test_guard_passes_train_paths_and_blocks_test_paths():
    assert_no_test_artifact("/run/02_discovery/units/u/ledger.parquet", where="t")
    assert_no_test_artifact("/run/05_validation/batch/ledger.parquet", where="t")
    assert_no_test_artifact("06_final 이라는 낱말만 있고 경로가 아니다", where="t")
    for leak in ("/run/06_final/batch/ledger.parquet", "/run/07_oos2/units/u/summary.json"):
        with pytest.raises(LeakedTestArtifact):
            assert_no_test_artifact(leak, where="t")


def test_agent_boundary_refuses_a_prompt_that_names_a_test_artifact():
    calls = []
    runner = type("R", (), {"run": lambda self, **kw: calls.append(kw) or {"ok": True}})()
    # 발굴 경로가 들어간 프롬프트는 통과한다
    invoke(runner, role="r", prompt="see /run/02_discovery/x/ledger.parquet", model="m", effort="low")
    assert len(calls) == 1
    with pytest.raises(LeakedTestArtifact):
        invoke(runner, role="r", prompt="see /run/06_final/batch/ledger.parquet",
               model="m", effort="low")
    assert len(calls) == 1, "막혔으면 Agent 를 부르지 않아야 한다"


def test_agent_boundary_refuses_a_tool_context_that_names_a_test_artifact():
    runner = type("R", (), {"run": lambda self, **kw: {"ok": True}})()
    with pytest.raises(LeakedTestArtifact):
        invoke(runner, role="r", prompt="p", model="m", effort="low",
               tool_context={"loss_ledger": {"ledger": "/run/07_oos2/units/u/ledger.parquet"}})


@pytest.mark.parametrize("module", [loss_ledger, price_path])
def test_tool_access_manifests_refuse_test_artifacts(module, tmp_path):
    """도구가 읽는 접근권 파일에 Test 경로가 실리면 그 자리에서 거절한다."""
    module.write_access_manifest(tmp_path / "ok.json", {"cases": [], "root": "/run/02_discovery"})
    with pytest.raises(LeakedTestArtifact):
        module.write_access_manifest(tmp_path / "bad.json",
                                     {"cases": [], "root": "/run/06_final/batch"})
    assert not (tmp_path / "bad.json").exists(), "거절했으면 파일을 쓰지 않아야 한다"


def test_refinement_refuses_a_parent_ledger_from_the_test_stage(tmp_path):
    from framework.workflows import free_research as F

    good = tmp_path / "02_discovery" / "u" / "ledger.parquet"
    good.parent.mkdir(parents=True)
    good.write_bytes(b"")
    assert F._refinement_ledger_path({"ledger": str(good)}) == good
    # Test 단계 원장은 파일이 있든 없든 그 자리에서 거절된다
    bad = tmp_path / "06_final" / "batch" / "ledger.parquet"
    bad.parent.mkdir(parents=True)
    bad.write_bytes(b"")
    with pytest.raises(LeakedTestArtifact):
        F._refinement_ledger_path({"ledger": str(bad)})
