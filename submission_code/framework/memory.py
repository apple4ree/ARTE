from __future__ import annotations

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
    
    return Path(output).resolve().parent / FILE_NAME

def header() -> str:
    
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
    
    root = Path(experiment_dir)
    frozen_path = root / "04_frozen_strategies.json"
    if not frozen_path.is_file():
        return []
    units = (read_json(frozen_path).get("payload") or {}).get("units") or {}
    stage = lambda name: {
        unit_id: read_json(root / name / "units" / unit_id / "summary.json")
        for unit_id in units if (root / name / "units" / unit_id / "summary.json").is_file()}
    return entries_from(root.name, units, stage("05_validation"))


def entries_from(run: str, frozen_units: Mapping[str, Any],
                 validation_units: Mapping[str, Any]) -> list[dict[str, Any]]:
    
    entries = []
    for unit_id, unit in sorted(frozen_units.items()):
        validation = _metrics(validation_units.get(unit_id))
        if validation is None:
            continue
        strategy = unit.get("strategy") or {}
        discovery = _metrics(unit.get("discovery_summary"))
        dates = {d for stage in (discovery, validation) if stage for d in stage["dates"]}
        validation.pop("dates")
        entries.append({
            "run": str(run),
            "unit": str(unit_id),
            "hypothesis": {
                "title": strategy.get("title"),
                "rationale": strategy.get("rationale"),

                "claims": [str(c.get("text")) for c in strategy.get("claims") or []
                           if isinstance(c, Mapping) and c.get("claim_id") != "CS"],
            },
            "entry_expression": strategy.get("entry_expression"),
            "parameters": dict(unit.get("parameters") or {}),
            "validation": validation,

            "train_and_validation_positive": all(
                stage is not None and _total({"validation": stage}) > 0
                for stage in (discovery, validation)),


            "dates": sorted(dates),
        })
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


def merge(existing: list[dict[str, Any]], new: list[dict[str, Any]]) -> list[dict[str, Any]]:
    
    by_key = {f"{e['run']}/{e['unit']}": e for e in existing}
    for entry in new:
        by_key[f"{entry['run']}/{entry['unit']}"] = entry
    return [by_key[key] for key in sorted(by_key)]


def fingerprint(entries: list[dict[str, Any]]) -> str:
    return sha256_json(entries)


def expression_text(node: Any) -> str:
    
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
QUIET_KEYS = {"min_observations", "time_basis"}


def _is_gate(node: Any, floor_ratio: float | None) -> bool:
    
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



TEST_KEYS = ("oos", "oos2", "final", "three_stage_positive")


def for_agent(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    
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


def prompt_section(entries: list[dict[str, Any]], *, exclude_dates: set[str] | frozenset[str] = frozenset(),
                   before: str | None = None, best: int = 8, worst: int = 8) -> str:
    
    exclude = set(exclude_dates)
    rows = [e for e in for_agent(entries) if (e["validation"].get("fills") or 0) > 0
            and not (_dates(e) & exclude)
            and (before is None or (_dates(e) and max(_dates(e)) < str(before)))]
    if not rows:
        return ""
    money = [r for r in rows if "net_pnl_krw" in r["validation"]]
    legacy = [r for r in rows if "net_pnl_krw" not in r["validation"]]
    if money and legacy:

        return ("net profit and loss in KRW (KRW)\n" + prompt_section(money, best=best, worst=worst)
                + "\n\n existing bps result (separate from KRW ranking)\n"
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
    
    return header() + "\n" + memory_text + "\n\n" if memory_text else ""
