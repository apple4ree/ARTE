"""Agent 메모리 — 지난 run 의 동결 unit 과 **검증(IS)** 결과를 두 Agent 프롬프트에 넣는다.

Final 요약 파일은 픽스처에 일부러 남겨 두고, 그 숫자를 검증과 아주 다르게(999·-99) 심었다.
아래 단언들이 검증 숫자를 확인하므로, Test 가 새면 바로 깨진다.
"""
from __future__ import annotations

import json

from framework import memory as M
from framework.agents import refinement as RA
from framework.tests.test_free_research import hypothesis, money_portfolio
from framework.workflows import free_research as F

GATE = {"op": "compare", "input": {"op": "primitive", "primitive_id": "spread_to_round_trip_cost_ratio"},
        "comparator": ">", "value": "UNRESOLVED:spread_floor"}
CORE = {"op": "compare", "input": {"op": "primitive", "primitive_id": "book_imbalance"},
        "comparator": ">", "value": "UNRESOLVED:q"}


def summary(fills, per_fill, date, actual="NEGATIVE"):
    return {"state": "BACKTEST_COMPLETE", "dates": [date],
            "metrics": {"scorable": 100, "fills": fills, "net_bps_total": fills * per_fill,
                        "net_bps_per_fill": per_fill},
            "path_alignment": {"items": [{"field": "bid_move_bps", "predicted": "POSITIVE_UNDER_COST",
                                          "actual": actual, "hit": False}],
                               "hit_count": 1, "measurable_count": 6}}


def _write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj), encoding="utf-8")


def experiment(tmp_path):
    root = tmp_path / "run_x"
    unit = {"strategy": {"title": "t", "rationale": "r", "representation": "LEVEL",
                         "entry_expression": {"op": "all", "args": [CORE, GATE]},
                         "claims": [{"claim_id": "C1", "text": "c", "feature": "book_imbalance"}],
                         "path_prediction": {"bid_move_bps": "POSITIVE_UNDER_COST"}},
            "parameters": {"q": 0.7, "spread_floor": 2.6087},
            "discovery_summary": summary(5, 10.0, "20260410")}
    child = {**unit, "parameters": {"q": 0.9, "spread_floor": 2.6087}}
    _write(root / "04_frozen_strategies.json",
           {"payload": {"units": {"KS001__D1": unit, "KS001__D1__R01__AD01": child, "KS009__D1": unit}}})
    _write(root / "05_validation/units/KS001__D1/summary.json",
           summary(20, 4.5, "20260413", "POSITIVE_UNDER_COST"))
    _write(root / "05_validation/units/KS001__D1__R01__AD01/summary.json", summary(9, -2.0, "20260413"))
    # Final 은 남겨 두되 숫자를 검증과 크게 다르게 둔다. 새면 아래 단언이 깨진다
    _write(root / "06_final/units/KS001__D1/summary.json", summary(999, 99.0, "20260414", "POSITIVE_OVER_COST"))
    _write(root / "06_final/units/KS001__D1__R01__AD01/summary.json", summary(888, -99.0, "20260414"))
    # KS009 는 검증이 없다 → 메모리에 안 들어간다
    return root


def test_build_entries_reads_frozen_units_with_validation(tmp_path):
    entries = M.build_entries(experiment(tmp_path))
    assert [e["unit"] for e in entries] == ["KS001__D1", "KS001__D1__R01__AD01"]
    parent, child = entries
    assert set(parent) == {"run", "unit", "hypothesis", "entry_expression", "parameters",
                           "validation", "train_and_validation_positive", "dates"}
    assert parent["hypothesis"] == {"title": "t", "rationale": "r", "claims": ["c"]}
    assert parent["validation"]["fills"] == 20 and "dates" not in parent["validation"]
    # Final 날짜(20260414)는 안 들어간다. 들어가면 어떤 항목이 보일지가 Test 구간에 달린다
    assert parent["dates"] == ["20260410", "20260413"]                 # 필터용, 글에는 안 나간다
    assert child["validation"]["bid_move_actual"] == "NEGATIVE"
    assert parent["train_and_validation_positive"] is True
    assert child["train_and_validation_positive"] is False


def test_memory_uses_krw_and_keeps_legacy_bps_ranking_separate(tmp_path):
    entries = M.build_entries(experiment(tmp_path))
    positive = summary(2, -100, "20260414")
    positive["metrics"]["portfolio"] = money_portfolio(500)
    negative = summary(2, 100, "20260414")
    negative["metrics"]["portfolio"] = money_portfolio(-50)
    units = {"MONEY": {"discovery_summary": positive}, "LOSS": {"discovery_summary": negative}}
    money = M.entries_from("money_run", units, {"MONEY": positive, "LOSS": negative})
    by_id = {e["unit"]: e for e in money}
    assert by_id["MONEY"]["train_and_validation_positive"]
    assert not by_id["LOSS"]["train_and_validation_positive"]
    assert M._total(by_id["MONEY"]) == 500
    assert M._per_fill(by_id["MONEY"]) == 250
    text = M.prompt_section(entries + money)
    krw, bps = text.split("기존 bps 결과 (원화 순위와 별도)")
    assert "money_run/MONEY" in krw and "net total +500 KRW" in krw
    assert "run_x/KS001" not in krw and "run_x/KS001" in bps
    negative["metrics"]["portfolio"]["state"] = "INCOMPLETE"
    assert M._metrics(negative) is None


def test_prompt_section_lists_units_without_the_gate_and_merge_replaces(tmp_path):
    entries = M.build_entries(experiment(tmp_path))
    text = M.prompt_section(entries)
    assert "Units with validation fills: 2 from 1 runs" in text
    assert ("run_x/KS001__D1 | t: r | validation fills 20 net total +90 bps net/fill +4.5 bps"
            " | spread floor 60 bps") in text
    # Final 숫자(999·99)는 어디에도 나오면 안 된다
    assert "(refined from KS001__D1)" in text and "20260414" not in text
    assert "999" not in text and "+99" not in text
    assert "book_imbalance > q" in text and "spread_to_round_trip_cost_ratio" not in text
    assert "NEGATIVE | 1 | 0%" in text
    proven = text[text.index("Positive on both in-sample stages"):text.index("Best ")]
    assert "1 units" in proven and "run_x/KS001__D1 |" in proven and "R01" not in proven
    assert M.prompt_section([]) == ""
    merged = M.merge(entries, [{**entries[0], "title": "new"}])
    assert len(merged) == 2 and merged[0]["title"] == "new"


def test_both_agent_prompts_carry_the_memory_only_when_given():
    plain = F.generation_prompt(3, 9)
    assert "prior\nresults" in plain and "# Memory of earlier runs" not in plain
    with_memory = F.generation_prompt(3, 9, "Units with OOS fills: 1 from 1 runs")
    assert "# Memory of earlier runs" in with_memory and "prior\nresults" not in with_memory
    assert with_memory.index("# Memory of earlier runs") < with_memory.index("# Claims and variants")
    refine = RA.hypothesis_prompt({}, {}, catalog_context={}, config=RA.RefinementAgentConfig(),
                                  memory_text="Units with OOS fills: 1 from 1 runs")
    assert refine.index("# Memory of earlier runs") < refine.index("# Injected Catalog")
    assert "# Memory of earlier runs" not in RA.hypothesis_prompt(
        {}, {}, catalog_context={}, config=RA.RefinementAgentConfig())


def test_run_appends_its_own_units_to_the_memory(tmp_path):
    source = tmp_path / "strategies.json"
    source.write_text(json.dumps({"strategies": [hypothesis()]}), encoding="utf-8")

    def fake_replay(frozen, symbols, dates, output, workers, root):
        return {"state": "BACKTEST_COMPLETE", "dates": list(dates),
                "metrics": {"net_bps_total": 2.0, "scorable": 1, "fills": 2, "net_bps_per_fill": 1.0,
                            "portfolio": money_portfolio(200.0)}}

    request = F.FreeResearchRequest(
        spread_floor_bps=(), spread_floor_ticks=(), symbols=("001",), discovery_dates=("20260316",),
        validation_dates=("20260317",), final_dates=("20260318",),
        strategy_source=source, workers=1, refinement_rounds=0)
    F.run(request, tmp_path / "run", replay=fake_replay, root=tmp_path)
    entries = M.load(tmp_path / "agent_memory.json")     # 경로를 안 줘도 출력 옆에 쌓인다
    assert {e["run"] for e in entries} == {"run"} and len(entries) == 2
    assert all(e["train_and_validation_positive"] for e in entries)
    assert all(e["dates"] == ["20260316", "20260317"] for e in entries)   # Final 날은 안 들어간다
    context = json.loads((tmp_path / "run" / "00_research_context.json").read_text())
    assert context["payload"]["memory"]["entries"] == 0     # 시작할 때는 비어 있었다


def test_prompt_excludes_units_that_touched_this_runs_dates(tmp_path):
    entries = M.build_entries(experiment(tmp_path))
    assert "run_x/KS001__D1" in M.prompt_section(entries)
    # 검증일 20260413 을 이번 run 이 읽으면 그 unit 은 글에서 빠진다. 파일에는 남는다.
    assert M.prompt_section(entries, exclude_dates={"20260413"}) == "" or \
        "run_x/KS001__D1 |" not in M.prompt_section(entries, exclude_dates={"20260413"})
    assert len(entries) == 2


def test_only_the_frameworks_floor_is_stripped_not_the_authors_spread_condition():
    ratio = {"op": "primitive", "primitive_id": "spread_to_round_trip_cost_ratio"}
    own = {"op": "compare", "input": ratio, "comparator": ">", "value": "UNRESOLVED:wide_spread_q"}
    copied = {"op": "compare", "input": ratio, "comparator": ">", "value": 2.6087}   # 부모 확정값을 숫자로
    expr = {"op": "all", "args": [CORE, own, copied, GATE]}
    text = M.expression_text(M._without_gate(expr, 2.6087))
    assert "wide_spread_q" in text and "2.6087" not in text and "spread_floor" not in text
    # 확정값을 모르면(문턱 없던 run) 숫자 비교는 저자의 것으로 본다
    assert "2.6087" in M.expression_text(M._without_gate(expr, None))


def test_past_only_keeps_entries_dated_strictly_before_this_run(tmp_path):
    entries = M.build_entries(experiment(tmp_path))          # 날짜 20260410·13 (Final 날은 제외)
    assert "run_x/KS001__D1 |" in M.prompt_section(entries, before="20260415")
    assert "run_x/KS001__D1 |" in M.prompt_section(entries, before="20260414")
    assert M.prompt_section(entries, before="20260413") == ""    # 검증일이 같으면 미래로 본다
    assert M.prompt_section(entries, before="20260401") == ""


def test_request_past_only_uses_the_runs_first_date(tmp_path):
    memory_path = tmp_path / "memory.json"
    M.save(memory_path, M.build_entries(experiment(tmp_path)))
    base = dict(spread_floor_bps=(), spread_floor_ticks=(), symbols=("001",), discovery_dates=("20260416",),
                validation_dates=("20260417",), final_dates=("20260420",), memory_path=str(memory_path))
    access = F._research_access(F.FreeResearchRequest(**base), tmp_path / "run", {})
    assert ("run_x", "KS001__D1") in {(row["run"], row["unit"]) for row in access["entries"]}
    request = F.FreeResearchRequest(**{**base, "discovery_dates": ("20260412",)}, memory_past_only=True)
    assert F._research_access(request, tmp_path / "run", {})["entries"] == []      # 첫날 0412 보다 앞선 항목이 없다
    assert F._memory_identity(request, tmp_path / "run")["past_only"] is True
