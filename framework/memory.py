"""Agent 메모리 — 지난 run 의 동결 unit 과 그 **검증(IS)** 결과를 생성·정제 Agent 에 넣는다.

Agent 호출은 매번 새 세션이라(`--ephemeral`) 지난 run 에서 무엇이 벌고 무엇이 잃었는지 모른다.
이 파일이 그 빈자리다. 기록만 한다 — 어떤 식이 어느 날 어떻게 됐는지. 무엇을 고를지는 Agent 몫이다.

**Final·OOS2 결과는 여기에 담지 않는다.** 구간을 이렇게 나눈다.

    Train       발굴(Discovery) + 정제(Refinement)      전략을 만들고 고른다
    Validation  검증                                     개발 판단에 쓸 수 있는 IS
    Test        Final (+ OOS2)                           독립 평가. 개발에 쓰면 평가가 아니게 된다

Test 결과가 다음 run 의 가설 생성·정제에 들어가면, 그 구간을 이후 전략의 독립 평가로 다시 쓸 수
없다. 그래서 프롬프트에 "보지 마라"고 적는 대신 **전달 데이터에서 뺀다** — 항목에 담지 않고,
옛 파일에 남아 있어도 Agent 입력을 만들 때 벗겨낸다(`for_agent`). 포함 여부와 정렬 순서도
Test 에 의존하지 않는다. 사람이 볼 Final·OOS2 산출물 파일은 그대로 남는다.

메모리 파일은 run 이 끝날 때마다 그 run 의 동결 unit 을 덧붙여 쌓인다. 기본 위치는 run 출력
디렉터리 옆 `agent_memory.json` (`--memory PATH` 로 바꾼다).
지난 run 을 처음 모을 때는 `python -m framework memory --experiment DIR ... --out PATH`.
"""
from __future__ import annotations

import fcntl
import json
from collections import defaultdict
from pathlib import Path
from typing import Any, Mapping

from . import catalog, canonical as K
from .config import read_json, sha256_json, write_json

SCHEMA = "agent_memory.v1"
FILE_NAME = "agent_memory.json"
MIN_UNITS_FOR_FEATURE_ROW = 3
PROVEN_ROWS = 20


def default_path(output: Path | str) -> Path:
    """run 출력 디렉터리 옆. Experiments/<run>/ 로 돌리면 Experiments/agent_memory.json."""
    return Path(output).resolve().parent / FILE_NAME

def header() -> str:
    """메모리 블록 머리말. 비용 숫자는 지금 시장의 값으로 채운다."""
    return f"""# Memory of earlier runs

Below are frozen units from earlier runs of this same pipeline on other dates, with what happened
on their **validation** dates. Held-out test results are deliberately not shown here and must not
be inferred. This is evidence about what moved the price after the fill and what did not.
Read it; do not copy from it. Write your own expression. If your idea repeats a structure that
lost, say in the rationale what is different. Fills are shown so you can judge thin samples
yourself; one positive unit is not proof. "net/fill" already subtracts the {catalog.FEE_BPS:g} bps
round trip, so its sign is what counts. The framework's spread floor is not shown in the
expressions; a spread condition that does appear was written by the author.
"""


def build_entries(experiment_dir: Path | str) -> list[dict[str, Any]]:
    """한 run 디렉터리에서 동결 unit 과 그 **검증** 결과를 메모리 항목으로 만든다.

    `06_final`·`07_oos2` 는 읽지 않는다. Test 결과는 메모리에 담지 않는다.
    """
    root = Path(experiment_dir)
    frozen_path = root / "04_frozen_strategies.json"
    if not frozen_path.is_file():
        return []
    units = (read_json(frozen_path).get("payload") or {}).get("units") or {}
    stage = lambda name: {  # noqa: E731
        unit_id: read_json(root / name / "units" / unit_id / "summary.json")
        for unit_id in units if (root / name / "units" / unit_id / "summary.json").is_file()}
    context = root / "00_research_context.json"
    market = (read_json(context).get("payload", {}).get("market") or {}) if context.is_file() else {}
    currency = market.get("currency") or ("KRW" if market.get("market_id") == "KRX" else None)
    return entries_from(root.name, units, stage("05_validation"), root=root, currency=currency)


def entries_from(run: str, frozen_units: Mapping[str, Any],
                 validation_units: Mapping[str, Any], *, root=None, currency=None) -> list[dict[str, Any]]:
    """run 이 끝날 때 손에 든 결과에 작업 이력만 연결한다.

    **Final·OOS2 는 받지 않는다.** 항목이 들어갈지 말지도 검증 결과만 본다 — 전에는 Final 이
    있어야 항목이 생겨서, 포함 여부 자체가 Test 에 달려 있었다.
    """
    entries = []
    parents = {(unit.get("refinement_lineage") or {}).get("parent_strategy_id")
               for unit in frozen_units.values()}
    for unit_id, unit in sorted(frozen_units.items()):
        validation = _metrics(validation_units.get(unit_id))
        if validation is None:
            continue
        strategy = unit.get("strategy") or {}
        discovery = _metrics(unit.get("discovery_summary"))
        dates = {d for stage in (discovery, validation) if stage for d in stage["dates"]}
        dates.update(map(str, (unit.get("refinement_judgment") or {}).get("dates") or []))
        validation_dates = sorted(set(validation.pop("dates")))
        entries.append({
            "run": str(run),
            "unit": str(unit_id),
            **({"validation_dates": validation_dates} if unit_id in parents or unit.get("refinement_lineage")
               or "net_pnl_krw" in validation else {}),
            **({"currency": currency} if currency and "net_pnl_krw" in validation else {}),
            "hypothesis": {
                "title": strategy.get("title"),
                "rationale": strategy.get("rationale"),
                # 프레임워크가 덧댄 문턱 claim(CS)은 저자의 가설이 아니라 뺀다.
                "claims": [str(c.get("text")) for c in strategy.get("claims") or []
                           if isinstance(c, Mapping) and c.get("claim_id") != "CS"],
            },
            **({"execution_context": {
                key: unit["execution_profile"][key] for key in ("profile_id", "profile_sha256")
                if key in unit["execution_profile"]}}
               if unit.get("execution_profile", {}).get("profile_sha256") else {}),
            **({"parent_unit": unit["refinement_lineage"]["parent_strategy_id"]}
               if (unit.get("refinement_lineage") or {}).get("parent_strategy_id") else {}),
            "entry_expression": strategy.get("entry_expression"),
            "parameters": dict(unit.get("parameters") or {}),
            "validation": validation,
            # 발굴·검증 두 구간 모두 net 합이 양수. Test 는 보지 않는다.
            "train_and_validation_positive": all(
                stage is not None and _total({"validation": stage}) > 0
                for stage in (discovery, validation)),
            # Agent 글에는 안 나간다. 이번 run 이 읽는 날을 거친 항목을 빼는 데만 쓴다.
            # Test 날짜는 넣지 않는다 — 넣으면 어떤 항목이 보일지가 Test 구간에 달린다.
            "dates": sorted(dates),
        })
    if root is not None and entries:
        from . import experience
        experience.attach(root, entries, frozen_units)
    return entries


def _metrics(summary: Any) -> dict[str, Any] | None:
    if not isinstance(summary, Mapping) or summary.get("state") != "BACKTEST_COMPLETE":
        return None
    metrics = summary.get("metrics") or {}
    portfolio = metrics.get("portfolio")
    if "portfolio" in metrics and K.objective_value(metrics) is None:
        return None
    alignment = summary.get("path_alignment") or {}
    items = {item.get("field"): item for item in alignment.get("items") or []
             if isinstance(item, Mapping)}
    bid_move = items.get("bid_move_bps") or {}
    return {
        "dates": [str(d) for d in summary.get("dates") or []],
        "attempts": metrics.get("scorable"),
        "fills": metrics.get("fills"),
        "net_bps_total": metrics.get("net_bps_total"),
        "net_bps_per_fill": metrics.get("net_bps_per_fill"),
        **({"net_pnl_krw": portfolio["net_pnl_krw"]} if portfolio is not None else {}),
        "bid_move_predicted": bid_move.get("predicted"),
        "bid_move_actual": bid_move.get("actual"),
        "alignment_hits": alignment.get("hit_count"),
        "alignment_total": alignment.get("measurable_count"),
    }


def load(path: Path | str) -> list[dict[str, Any]]:
    path = Path(path)
    if not path.is_file():
        return []
    return list(read_json(path).get("entries") or [])


def save(path: Path | str, entries: list[dict[str, Any]]) -> None:
    write_json(Path(path), {"schema": SCHEMA, "entries": list(entries)})


def update(path, entries):
    """동시에 완료된 다른 실행의 기록을 덮어쓰지 않도록 읽기부터 교체까지 잠근다."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_name(path.name + ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        combined = merge(load(path), entries)
        save(path, combined)
        return combined


def merge(existing: list[dict[str, Any]], new: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """같은 run/unit 은 새것으로 바꾼다. 순서는 run/unit 이름순."""
    by_key = {f"{e['run']}/{e['unit']}": e for e in existing}
    for entry in new:
        by_key[f"{entry['run']}/{entry['unit']}"] = entry
    return [by_key[key] for key in sorted(by_key)]


def fingerprint(entries: list[dict[str, Any]]) -> str:
    return sha256_json(entries)


def expression_text(node: Any) -> str:
    """식 트리를 한 줄 글로. Agent 가 읽는 용도라 정확한 재생보다 짧은 쪽을 택한다."""
    if isinstance(node, Mapping):
        op = node.get("op")
        if op == "primitive":
            return str(node.get("primitive_id"))
        if op == "compare":
            return (f"{expression_text(node.get('input'))} {node.get('comparator')} "
                    f"{expression_text(node.get('value'))}")
        if op in {"all", "any"}:
            joiner = " AND " if op == "all" else " OR "
            return "(" + joiner.join(expression_text(a) for a in node.get("args") or []) + ")"
        parts = [expression_text(value) if key == "input" else f"{key}={expression_text(value)}"
                 for key, value in node.items() if key != "op" and key not in QUIET_KEYS]
        return f"{op}({', '.join(parts)})"
    if isinstance(node, list):
        return "[" + ", ".join(expression_text(v) for v in node) + "]"
    if isinstance(node, str) and node.startswith(catalog.UNRESOLVED_PREFIX):
        return node.removeprefix(catalog.UNRESOLVED_PREFIX)
    return str(node)


GATE_FEATURE = "spread_to_round_trip_cost_ratio"
TICKS_GATE_FEATURE = "spread_ticks"
ACTIVITY_GATE_FEATURE = "trade_rate_session"
QUIET_KEYS = {"min_observations", "time_basis"}   # 글로 옮길 때 생략하는 기본값 칸


def _is_gate(node: Any, floor_ratio: float | None) -> bool:
    """프레임워크가 덧댄 문턱 비교만. 값이 UNRESOLVED:spread_floor 이거나, 정제 자식이 부모 계약에서
    보고 그 확정값을 숫자로 다시 쓴 것. Agent 가 자기 이름으로 건 스프레드 조건은 문턱이 아니다."""
    if not isinstance(node, Mapping) or node.get("op") != "compare":
        return False
    source = node.get("input")
    if not (isinstance(source, Mapping) and source.get("op") == "primitive"):
        return False
    value = node.get("value")
    if source.get("primitive_id") == ACTIVITY_GATE_FEATURE:
        return value == f"{catalog.UNRESOLVED_PREFIX}activity_floor"
    if source.get("primitive_id") == TICKS_GATE_FEATURE:
        return value == f"{catalog.UNRESOLVED_PREFIX}spread_floor_ticks"
    if source.get("primitive_id") != GATE_FEATURE:
        return False
    if value == f"{catalog.UNRESOLVED_PREFIX}spread_floor":
        return True
    return (floor_ratio is not None and isinstance(value, (int, float))
            and abs(float(value) - float(floor_ratio)) < 1e-3)


def _without_gate(expression: Any, floor_ratio: float | None = None) -> Any:
    """프레임워크가 덧댄 문턱을 어느 깊이에서든 뗀다. 정제 자식은 부모 계약에서 문턱을 보고 자기 식에
    숫자로 다시 쓰기도 해서, 최상위 한 겹만 떼면 남는다."""
    if isinstance(expression, Mapping) and expression.get("op") == "all":
        kept = [_without_gate(a, floor_ratio) for a in expression.get("args") or []
                if not _is_gate(a, floor_ratio)]
        if len(kept) == 1:
            return kept[0]
        return {**expression, "args": kept}
    return expression


def _core(entry: Mapping[str, Any]) -> Any:
    return _without_gate(entry.get("entry_expression"),
                         (entry.get("parameters") or {}).get("spread_floor"))


def _dates(entry: Mapping[str, Any]) -> set[str]:
    return set(entry.get("dates") or [])


def _features(expression: Any, out: set[str] | None = None) -> set[str]:
    out = set() if out is None else out
    if isinstance(expression, Mapping):
        if expression.get("op") == "primitive":
            out.add(str(expression.get("primitive_id")))
        for value in expression.values():
            _features(value, out)
    elif isinstance(expression, list):
        for value in expression:
            _features(value, out)
    return out


# 항목에서 Test 로부터 온 칸. Agent 입력을 만들 때 벗겨낸다. 옛 파일에는 아직 남아 있다.
TEST_KEYS = ("oos", "oos2", "final", "three_stage_positive")


def for_agent(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Agent 에게 보낼 항목만, Test 에서 온 칸을 뺀 채로.

    두 가지를 한다.
      · 옛 파일에 남아 있는 Test 칸(`oos` 등)을 벗긴다
      · 검증 결과가 없는 항목은 통째로 뺀다 — 옛 형식 항목은 성과가 Test 것뿐이라
        Train/Validation 과 분리할 수 없다. 분리 불가능한 요약은 전달하지 않는다

    파일은 건드리지 않는다. 차단은 여기, Agent 경계에서만 한다.
    """
    kept = []
    for entry in entries:
        validation = entry.get("validation")
        if not isinstance(validation, Mapping):
            continue
        kept.append({k: v for k, v in entry.items() if k not in TEST_KEYS})
    return kept


def _per_fill(entry: Mapping[str, Any]) -> float:
    if "net_pnl_krw" in entry["validation"]:
        return _total(entry) / max(1, int(entry["validation"].get("fills") or 0))
    return float(entry["validation"].get("net_bps_per_fill") or 0.0)


def _total(entry: Mapping[str, Any]) -> float:
    if "net_pnl_krw" in entry["validation"]:
        return float(entry["validation"]["net_pnl_krw"])
    return float(entry["validation"].get("net_bps_total") or 0.0)


def eligible_entries(entries: list[dict[str, Any]], *, exclude_dates=(), before=None):
    """검색과 프롬프트가 같은 날짜/평가 경계를 사용한다."""
    exclude = set(exclude_dates)
    return [e for e in for_agent(entries) if (e["validation"].get("fills") or 0) > 0
            and not (_dates(e) & exclude)
            and (before is None or (_dates(e) and max(_dates(e)) < str(before)))]


def prompt_section(entries: list[dict[str, Any]], *, exclude_dates: set[str] | frozenset[str] = frozenset(),
                   before: str | None = None, best: int = 8, worst: int = 8) -> str:
    """메모리를 Agent 가 읽을 글로. 계산만 하고 해석은 넣지 않는다. 항목이 없으면 빈 문자열.

    들어오는 항목은 먼저 `for_agent` 를 지난다 — Test 칸을 벗기고, 검증 결과가 없는 옛 형식
    항목은 뺀다. 그래서 Test 숫자만 달라진 두 메모리는 여기서 완전히 같은 글을 낸다.

    exclude_dates: 이번 run 이 읽는 날(발굴·검증·Final). 그 날을 하나라도 거친 항목은 뺀다 —
    안 그러면 Agent 가 자기 평가일에 무엇이 벌었는지 보고 가설을 쓴다. 파일에서는 안 지운다.
    before: 주면 모든 날짜가 이 날보다 앞선 항목만 남긴다 — 실거래라면 그 시점에 가질 수 있던
    정보만. rolling 실험과 등록 run 은 이번 run 첫날을 넣는다."""
    rows = eligible_entries(entries, exclude_dates=exclude_dates, before=before)
    if not rows:
        return ""
    money = [r for r in rows if "net_pnl_krw" in r["validation"]]
    legacy = [r for r in rows if "net_pnl_krw" not in r["validation"]]
    if money and legacy:
        # 서로 다른 단위의 순손익을 한 순위로 섞지 않는다.
        return ("원화 순손익 (KRW)\n" + prompt_section(money, best=best, worst=worst)
                + "\n\n기존 bps 결과 (원화 순위와 별도)\n"
                + prompt_section(legacy, best=best, worst=worst))
    positive = [r for r in rows if _per_fill(r) > 0]
    runs = sorted({r["run"] for r in rows})
    lines = [f"Units with validation fills: {len(rows)} from {len(runs)} runs. "
             f"Net per fill > 0 after cost: {len(positive)} ({len(positive) / len(rows):.0%})."]
    by_feature: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        for feature in sorted(_features(_core(row))):
            by_feature[feature].append(row)
    table = [(feature, len(used), sum(1 for r in used if _per_fill(r) > 0))
             for feature, used in by_feature.items() if len(used) >= MIN_UNITS_FOR_FEATURE_ROW]
    table.sort(key=lambda t: (-t[2] / t[1], -t[1]))
    if table:
        lines += ["", "Feature | units using it | share with validation net/fill > 0"]
        lines += [f"{feature} | {n} | {p / n:.0%}" for feature, n, p in table[:25]]
    by_move: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_move[str(row["validation"].get("bid_move_actual") or "?")].append(row)
    lines += ["", "Actual bid move after fill (validation) | units | share with net/fill > 0"]
    lines += [f"{move} | {len(used)} | {sum(1 for r in used if _per_fill(r) > 0) / len(used):.0%}"
              for move, used in sorted(by_move.items(), key=lambda kv: -len(kv[1]))]
    proven = sorted((r for r in rows if r.get("train_and_validation_positive")),
                    key=_total, reverse=True)
    lines += ["", f"Positive on both in-sample stages (discovery, validation): {len(proven)} units"
              + (f", top {min(PROVEN_ROWS, len(proven))} by validation net total:" if proven else ".")]
    lines += [_row(r) for r in proven[:PROVEN_ROWS]]
    # 순위는 net 합으로 — 체결 1건짜리 +100bp 가 맨 위에 오지 않게. 체결과 net/fill 은 행에 같이 보인다.
    ranked = sorted(rows, key=_total, reverse=True)
    lines += ["", f"Best {min(best, len(ranked))} by validation net total:"] + [_row(r) for r in ranked[:best]]
    lines += ["", f"Worst {min(worst, len(ranked))} by validation net total:"] + [_row(r) for r in ranked[::-1][:worst]]
    return "\n".join(lines)


def _row(entry: Mapping[str, Any]) -> str:
    validation = entry["validation"]
    currency = "KRW" if "net_pnl_krw" in validation else "bps"
    parameters = entry.get("parameters") or {}
    params = {k: v for k, v in parameters.items() if k not in ("spread_floor", "spread_floor_ticks", "activity_floor")}
    floor = parameters.get("spread_floor")
    floor_text = f"{float(floor) * float(catalog.FEE_BPS):.0f} bps" if floor is not None else "none"
    if parameters.get("spread_floor_ticks") is not None:
        floor_text += f", >={float(parameters['spread_floor_ticks']):g} ticks"
    if parameters.get("activity_floor") is not None:
        floor_text += f", activity>{float(parameters['activity_floor']):g}/min"
    unit = str(entry["unit"])
    lineage = f" (refined from {unit.split('__R')[0]})" if "__R" in unit else ""
    hyp = entry.get("hypothesis") or {}
    story = " ".join(str(hyp.get("rationale") or "").split())
    return (f"- {entry['run']}/{unit}{lineage} | {hyp.get('title')}: {story}"
            f" | validation fills {validation.get('fills')} net total {_total(entry):+.0f} {currency}"
            f" net/fill {_per_fill(entry):+.1f} {currency}"
            f" | spread floor {floor_text}"
            f" | bid_move predicted {validation.get('bid_move_predicted')} actual {validation.get('bid_move_actual')}"
            f" | prediction hits {validation.get('alignment_hits')}/{validation.get('alignment_total')}"
            f" | {expression_text(_core(entry))}"
            f" | params {json.dumps(params, ensure_ascii=False)}")


def prompt_block(memory_text: str) -> str:
    """프롬프트에 끼우는 완성 블록. 메모리가 비면 빈 문자열."""
    return header() + "\n" + memory_text + "\n\n" if memory_text else ""
