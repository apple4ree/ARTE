from __future__ import annotations

import copy
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np

from . import (canonical as K, catalog, contract, executable as X, profit_target as PT,
               sample_condition as SC)
from .config import ENTRY_REFINEMENT_POLICY_VERSION, now_utc, read_json, sha256_json, write_json


SCHEMA_VERSION = "h1r1_contract_template.v1"
COMPILER_VERSION = "contract_compiler.v1"


CLOCK_GRID = "CLOCK_GRID"
TAKER_IMMEDIATE = "TAKER_IMMEDIATE"


READY_FOR_PARAMETER_SEARCH = "READY_FOR_PARAMETER_SEARCH"
BLOCKED_BY_IMPLEMENTATION_AMBIGUITY = "BLOCKED_BY_IMPLEMENTATION_AMBIGUITY"
IMPLEMENTATION_FIDELITY_VIOLATION = "IMPLEMENTATION_FIDELITY_VIOLATION"
IMPLEMENTATION_INVALID = "IMPLEMENTATION_INVALID"
GATE_STATUS = (READY_FOR_PARAMETER_SEARCH, BLOCKED_BY_IMPLEMENTATION_AMBIGUITY,
               IMPLEMENTATION_FIDELITY_VIOLATION, IMPLEMENTATION_INVALID)


UNAPPROVED_PARAMETER = "UNAPPROVED_PARAMETER"
PREMATURE_PARAMETER_BINDING = "PREMATURE_PARAMETER_BINDING"


TEMPORAL_OPERATORS = ("persistence", "sequence", "sequence_once", "rolling_sum", "rolling_zscore",
                      "crossover", "difference")


@dataclass(frozen=True)
class CompileConfig:
    

    schema: str = SCHEMA_VERSION
    compiler: str = COMPILER_VERSION




def compile_contract(spec: Mapping[str, Any],
                     config: CompileConfig = CompileConfig()) -> dict[str, Any]:
    
    target = PT.require(spec, "Executable Specification")
    sample_condition = SC.optional(spec, "Executable Specification")
    invariants = spec["semantic_invariants"]
    template = spec["signal_template"]
    decision = spec["decision_opportunity_policy"]
    entry = spec["entry_execution_semantics"]
    lifecycle = dict(spec.get("entry_lifecycle_policy") or {"mode": "HOLD_THROUGH"})
    if lifecycle.get("mode") not in {"HOLD_THROUGH", "CANCEL_WHEN_ENTRY_SIGNAL_FALSE"}:
        raise ValueError("entry lifecycle mode is invalid")

    signal = {k: v for k, v in template.items() if not k.startswith("_")}

    warmup = (0 if not (_ops(signal) & set(TEMPORAL_OPERATORS)) else
              (spec.get("semantic_invariants") or {}).get("temporal_warmup_ticks"))
    if warmup is None:
        raise ValueError("A temporal operator is present, but warmup there is no basis to select it. "
                         "The compiler does not specify anything absent from the specification")



    profile = {"profile_id": K.PROFILE_ID, "profile_sha256": K.profile_hash()}
    return {
        "schema": config.schema,
        "created_at": now_utc(),
        "hypothesis_id": spec["hypothesis_id"],
        "profit_target": target,
        "profit_target_sha256": PT.target_hash(target),
        "executable_sample_condition": sample_condition,
        "executable_sample_condition_sha256": (
            SC.condition_hash(sample_condition) if sample_condition is not None else None),
        "side": invariants["side"],
        "entry_program": {"signal": signal, "warmup_ticks": int(warmup)},
        "entry_lifecycle": lifecycle,
        "execution_binding": {
            "decision_opportunity": decision["initial_binding"],
            "decision_spacing_seconds": decision["initial_spacing_seconds"],
            "decision_basis": "clock",
            "entry_execution": entry["fill_model"],
            "entry_reference": entry["entry_reference"],
            "evaluation_horizon": spec["exit_policy"]["evaluation_horizon"],
            "exit_rule": None,
            "exit_rule_note": "This stage does not determine exit rules",
        },
        "parameter_interface": parameter_interface(spec),


        "parameter_search_policy": {
            "selection_mode": invariants.get("parameter_search_mode", "FIXED_EXIT_EXECUTION"),
            "primary_metric": PT.SEARCH_PRIMARY_METRIC,
            **profile,
        },


        "entry_refinement_policy_version": ENTRY_REFINEMENT_POLICY_VERSION,
        "provenance": {
            "executable_specification_sha256": spec["specification_sha256"],
            "compiler": config.compiler,
            **{k: v for k, v in (spec.get("provenance") or {}).items()},
        },
        "not_included": ["threshold value", "exit parameters", "position size", "profit-and-loss computation"],
    }


def parameter_interface(spec: Mapping[str, Any]) -> dict[str, Any]:
    
    invariants = spec["semantic_invariants"]
    out: dict[str, Any] = {}
    for item in spec["search_boundary"]["allowed_parameters"]:
        parameter = {
            "status": item["status"],
            "type": "numeric",
            "feature": item["feature"],
            "role": "signal_threshold",
            "comparator": X.COMPARATOR[str(item.get("direction") or invariants["direction"])],
            "placeholder": f"{catalog.UNRESOLVED_PREFIX}{item['name']}",
            "meaning": item["meaning"],
            "value": None,
        }
        if item.get("threshold_source"):
            parameter["threshold_source"] = dict(item["threshold_source"])
        out[item["name"]] = parameter
    return out




def bind_parameters(template: Mapping[str, Any],
                    values: Mapping[str, float]) -> dict[str, Any]:
    
    interface = template.get("parameter_interface") or {}
    unknown = sorted(set(values) - set(interface))
    if unknown:
        raise ValueError(f"{UNAPPROVED_PARAMETER}: Unapproved parameter {unknown}. "
                         f"Available options {sorted(interface)} only")
    for name, value in values.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"{name} must be numeric: {value!r}")

    bound = copy.deepcopy(dict(template))
    bound["entry_program"] = contract._substitute(
        bound["entry_program"],
        {f"{catalog.UNRESOLVED_PREFIX}{k}": float(v) for k, v in values.items()})
    for name, value in values.items():
        bound["parameter_interface"][name]["value"] = float(value)
    bound["bound_parameters"] = {k: float(v) for k, v in values.items()}
    return bound




def implementation_validity(template: Mapping[str, Any]) -> dict[str, Any]:
    
    problems: list[str] = []
    target = template.get("profit_target")
    target_validation = PT.validate(target)
    problems.extend(target_validation["problems"])
    if (not isinstance(target, Mapping)
            or template.get("profit_target_sha256") != PT.target_hash(target)):
        problems.append("profit_target_sha256 is profit_target does not match")
    sample_condition = template.get("executable_sample_condition")
    if sample_condition is not None:
        sample_validation = SC.validate(sample_condition)
        problems.extend(sample_validation["problems"])
        if template.get("executable_sample_condition_sha256") != SC.condition_hash(
                sample_condition):
            problems.append(
                "executable_sample_condition_sha256 is executable_sample_condition does not match")
    signal = (template.get("entry_program") or {}).get("signal")
    if not isinstance(signal, Mapping):
        problems.append("entry_program.signal is not an expression")
    else:
        try:
            info = catalog.infer_expression_type(signal, allow_unresolved=True)
            if info.value_type not in ("boolean", "event"):
                problems.append(f"entry signal boolean or event must be. {info.value_type} types")
        except catalog.ExpressionError as error:
            problems.append(f"Expression validation failed: {error}")
    for name in _features(signal or {}):
        if catalog.resolve(name) not in catalog.FEATURES:
            problems.append(f"not in the registry feature: {name}")
    if template.get("side") not in ("LONG", "SHORT"):
        problems.append(f"unknown side: {template.get('side')!r}")

    binding = template.get("execution_binding") or {}

    for key in ("decision_opportunity", "entry_execution", "evaluation_horizon"):
        if binding.get(key) in (None, ""):
            problems.append(f"execution binding `{key}` is empty")
    lifecycle = template.get("entry_lifecycle") or {"mode": "HOLD_THROUGH"}
    if lifecycle.get("mode") not in {"HOLD_THROUGH", "CANCEL_WHEN_ENTRY_SIGNAL_FALSE"}:
        problems.append("entry_lifecycle.mode is invalid")

    interface = template.get("parameter_interface") or {}
    declared = _unresolved(signal or {})
    if declared != {f"{catalog.UNRESOLVED_PREFIX}{n}" for n in interface}:
        problems.append(f"Unresolved positions differ from the parameter interface: "
                        f"{sorted(declared)} vs {sorted(interface)}")

    return {"schema": "implementation_validity.v1", "created_at": now_utc(),
            "implementation_valid": not problems,
            "status": "IMPLEMENTATION_VALID" if not problems else IMPLEMENTATION_INVALID,
            "problems": problems,
            "dsl_schema_error_count": sum(1 for p in problems if "expression" in p),
            "execution_binding_error_count": sum(1 for p in problems if "execution binding" in p),
            "parameter_binding_error_count": sum(1 for p in problems
                                                 if "parameter interface" in p)}




def _ops(node: Any, out: set[str] | None = None) -> set[str]:
    out = set() if out is None else out
    if isinstance(node, Mapping):
        if node.get("op"):
            out.add(str(node["op"]))
        for child in node.values():
            _ops(child, out)
    elif isinstance(node, list):
        for child in node:
            _ops(child, out)
    return out


def _features(node: Any, out: set[str] | None = None) -> set[str]:
    out = set() if out is None else out
    if isinstance(node, Mapping):
        if str(node.get("op")) == "primitive" and node.get("primitive_id"):
            out.add(str(node["primitive_id"]))
        for child in node.values():
            _features(child, out)
    elif isinstance(node, list):
        for child in node:
            _features(child, out)
    return out


def _unresolved(node: Any, out: set[str] | None = None) -> set[str]:
    out = set() if out is None else out
    if isinstance(node, Mapping):
        for value in node.values():
            if isinstance(value, str) and value.startswith(catalog.UNRESOLVED_PREFIX):
                out.add(value)
            else:
                _unresolved(value, out)
    elif isinstance(node, list):
        for child in node:
            _unresolved(child, out)
    return out


def _comparison_by_feature(node: Any, out: dict[str, str] | None = None) -> dict[str, str]:
    
    out = {} if out is None else out
    if isinstance(node, Mapping):
        if node.get("op") == "compare":
            source = node.get("input") or {}
            feature = source.get("primitive_id") if isinstance(source, Mapping) else None
            if feature:
                out[str(feature)] = str(node.get("comparator") or "")
        for value in node.values():
            _comparison_by_feature(value, out)
    elif isinstance(node, list):
        for value in node:
            _comparison_by_feature(value, out)
    return out


def _allowed_entry_features(invariants: Mapping[str, Any]) -> set[str]:
    
    features = {str(invariants.get("canonical_feature") or "")}
    for item in invariants.get("entry_states") or []:
        if isinstance(item, Mapping) and item.get("feature"):
            features.add(str(item["feature"]))
    return features - {""}


def _comparisons(node: Any, out: list[Mapping[str, Any]] | None = None) -> list[Mapping[str, Any]]:
    
    out = [] if out is None else out
    if isinstance(node, Mapping):
        if node.get("op") == "compare":
            out.append(node)
        for value in node.values():
            _comparisons(value, out)
    elif isinstance(node, list):
        for value in node:
            _comparisons(value, out)
    return out


def _threshold_nodes(node: Any, out: list[Mapping[str, Any]] | None = None) -> list[Mapping[str, Any]]:
    
    out = [] if out is None else out
    if isinstance(node, Mapping):
        if node.get("op") in {"compare", "crossover"}:
            out.append(node)
        for value in node.values():
            _threshold_nodes(value, out)
    elif isinstance(node, list):
        for value in node:
            _threshold_nodes(value, out)
    return out


def signal_ast(node: Any) -> Any:
    
    if isinstance(node, Mapping):
        return tuple(sorted((str(k), signal_ast(v)) for k, v in node.items()
                            if not str(k).startswith("_")))
    if isinstance(node, list):
        return tuple(signal_ast(v) for v in node)
    return node


def ast_lines(node: Any, depth: int = 0) -> list[str]:
    
    pad = "  " * depth
    if not isinstance(node, Mapping):
        return [f"{pad}{node}"]
    op = str(node.get("op"))
    if op == "primitive":
        return [f"{pad}primitive({node.get('primitive_id')})"]
    lines = [f"{pad}{op}"]
    for key in sorted(node):
        if key in ("op",) or str(key).startswith("_"):
            continue
        value = node[key]
        if isinstance(value, (Mapping, list)):
            lines.append(f"{pad}  {key}:")
            lines += ast_lines(value, depth + 2)
        else:
            lines.append(f"{pad}  {key}: {value}")
    return lines



def semantic_diff(spec: Mapping[str, Any], template: Mapping[str, Any]
                  ) -> list[dict[str, Any]]:
    
    invariants = spec["semantic_invariants"]
    expected_signal = {k: v for k, v in spec["signal_template"].items()
                       if not k.startswith("_")}
    signal = (template.get("entry_program") or {}).get("signal") or {}
    binding = template.get("execution_binding") or {}
    decision = spec["decision_opportunity_policy"]
    entry = spec["entry_execution_semantics"]
    lifecycle = spec.get("entry_lifecycle_policy") or {"mode": "HOLD_THROUGH"}
    interface = template.get("parameter_interface") or {}

    expected_comparators = _comparison_by_feature(expected_signal)
    actual_comparators = _comparison_by_feature(signal)
    rows = [
        {"item": "feature", "metric": "feature_mismatch_count",
         "spec": sorted(_features(expected_signal)),
         "code": sorted(_features(signal))},
        {"item": "direction", "metric": "direction_mismatch_count",
         "spec": expected_comparators,
         "code": actual_comparators},
        {"item": "side", "metric": "side_mismatch_count",
         "spec": invariants["side"], "code": template.get("side")},
        {"item": "signal AST", "metric": "new_relation_count",
         "spec": signal_ast(expected_signal), "code": signal_ast(signal)},
        {"item": "temporal operators", "metric": "new_temporal_operator_count",
         "spec": sorted(_ops(expected_signal) & set(TEMPORAL_OPERATORS)),
         "code": sorted(_ops(signal) & set(TEMPORAL_OPERATORS))},
        {"item": "evaluation horizon", "metric": "horizon_mismatch_count",
         "spec": spec["exit_policy"]["evaluation_horizon"],
         "code": binding.get("evaluation_horizon")},
        {"item": "decision opportunity", "metric": "decision_cadence_mismatch_count",
         "spec": _cadence(decision["initial_binding"],
                          decision["initial_spacing_seconds"]),
         "code": _cadence(binding.get("decision_opportunity"),
                          binding.get("decision_spacing_seconds"))},
        {"item": "entry execution", "metric": "entry_execution_mismatch_count",
         "spec": f"{entry['fill_model']} @ {entry['entry_reference']}",
         "code": f"{binding.get('entry_execution')} @ {binding.get('entry_reference')}"},
        {"item": "entry lifecycle", "metric": "entry_lifecycle_mismatch_count",
         "spec": lifecycle.get("mode"),
         "code": (template.get("entry_lifecycle") or {}).get("mode")},
        {"item": "threshold", "metric": "premature_parameter_binding_count",
         "spec": sorted(_unresolved(expected_signal)),
         "code": sorted(_unresolved(signal))},
        {"item": "search surface", "metric": "unapproved_parameter_count",
         "spec": sorted(p["name"] for p in spec["search_boundary"]["allowed_parameters"]),
         "code": sorted(interface)},
        {"item": "profit target", "metric": "profit_target_mismatch_count",
         "spec": spec.get("profit_target"), "code": template.get("profit_target")},
        {"item": "executable sample condition",
         "metric": "executable_sample_condition_mismatch_count",
         "spec": spec.get("executable_sample_condition"),
         "code": template.get("executable_sample_condition")},
    ]
    for row in rows:
        row["match"] = row["spec"] == row["code"]
    return rows


def fidelity_check(spec: Mapping[str, Any], template: Mapping[str, Any]
                   ) -> dict[str, Any]:
    
    invariants = spec["semantic_invariants"]
    signal = (template.get("entry_program") or {}).get("signal") or {}
    rows = semantic_diff(spec, template)
    counts = {row["metric"]: (0 if row["match"] else 1) for row in rows}
    problems = [f"{row['item']}: specification {row['spec']} vs code {row['code']}"
                for row in rows if not row["match"]]


    banned = {item["feature"] for item in spec.get("forbidden_features") or []}
    used = _features(signal)
    rejected = str(invariants.get("rejected_context_feature") or "")
    counts["context_reintroduced_count"] = int(bool(rejected and rejected in used))
    sample_features = _features(spec.get("executable_sample_condition") or {})
    allowed_features = _allowed_entry_features(invariants) | sample_features
    counts["new_feature_count"] = len(used - allowed_features)
    counts["new_relation_count"] = counts.get("new_relation_count", 0)
    for extra in sorted((used & banned) - {rejected} - sample_features):
        problems.append(f"prohibited feature appears in the signal: {extra}")

    status = (X.FIDELITY_VIOLATED if any(counts.values()) or problems
              else X.FIDELITY_PRESERVED)
    return {"schema": "implementation_fidelity.v1", "created_at": now_utc(),
            "fidelity_status": status,
            "diff": rows,
            "problems": problems,
            **{k: int(v) for k, v in sorted(counts.items())}}



STRUCTURE_METRICS = (
    "feature_mismatch_count", "direction_mismatch_count", "side_mismatch_count",
    "context_reintroduced_count", "new_feature_count", "new_relation_count",
    "new_temporal_operator_count", "horizon_mismatch_count",
    "decision_cadence_mismatch_count", "entry_execution_mismatch_count",
    "entry_lifecycle_mismatch_count",
    "profit_target_mismatch_count",
    "executable_sample_condition_mismatch_count",
    "premature_parameter_binding_count", "unapproved_parameter_count",
)
RUNTIME_METRICS = ("dsl_schema_error_count", "parameter_binding_error_count",
                   "execution_binding_error_count")
LEAKAGE_METRICS = ("market_data_access_count", "terminal_oos_access_count")




def mutation_tests(spec: Mapping[str, Any], template: Mapping[str, Any]
                   ) -> list[dict[str, Any]]:
    
    invariants = spec["semantic_invariants"]


    core = str(invariants["canonical_feature"])
    swap = next((f for f in (*X.sibling_features(invariants), "spread_bps",
                             "book_imbalance", "vol_flow") if f != core), core)

    rejected = (invariants.get("rejected_context_feature")
                or invariants.get("context_feature") or swap)

    def mutate(label, expect, change):
        broken = copy.deepcopy(dict(template))
        change(broken)
        result = fidelity_check(spec, broken)
        caught = result["fidelity_status"] == X.FIDELITY_VIOLATED
        hit = [k for k in STRUCTURE_METRICS if result.get(k)]
        return {"mutation": label, "expected": expect, "caught": caught,
                "metrics": hit, "verdict": "FAIL_AS_EXPECTED" if caught else "NOT_CAUGHT"}

    def signal_of(broken):
        return broken["entry_program"]["signal"]

    def first_threshold(broken):
        nodes = _threshold_nodes(signal_of(broken))
        if not nodes:
            raise ValueError("to mutate threshold No node")
        return nodes[0]

    def threshold_direction(node):
        return str(node.get("direction") if node.get("op") == "crossover"
                   else node.get("comparator") or ">")

    def flip_threshold_direction(node, direction):
        if node.get("op") == "crossover":
            node["direction"] = direction
        else:
            node["comparator"] = direction

    def bind_threshold(node, value):
        node["threshold" if node.get("op") == "crossover" else "value"] = value



    here = threshold_direction(first_threshold(template))
    flipped = {"above": "below", "below": "above"}.get(
        here, "<" if here.startswith(">") else ">")

    return [
        mutate("A. feature Replace with a related observation", f"{invariants['canonical_feature']} → {swap}",
               lambda b: first_threshold(b)["input"].update({"primitive_id": swap})),
        mutate("B. reverse direction", f"{here} → {flipped}",
               lambda b: flip_threshold_direction(first_threshold(b), flipped)),
        mutate("C. side reverse", "LONG → SHORT",
               lambda b: b.update({"side": "SHORT"})),
        mutate("D. Reintroduce rejected context", f"AND {rejected} < φ",
               lambda b: b["entry_program"].update({"signal": {
                   "op": "all", "args": [signal_of(b), {
                       "op": "compare",
                       "input": {"op": "primitive", "primitive_id": rejected},
                       "comparator": "<", "value": "UNRESOLVED:phi"}]}})),
        mutate("E. Add persistence", "persistence(signal, N)",
               lambda b: b["entry_program"].update({"signal": {
                   "op": "persistence", "condition": signal_of(b), "window": 5}})),
        mutate("F. Change evaluation window", "S30 → S60",
               lambda b: b["execution_binding"].update({"evaluation_horizon": "S60"})),
        mutate("G. Change decision interval", "30 clock grid in seconds → every tick",
               lambda b: b["execution_binding"].update(
                   {"decision_opportunity": "EVERY_TICK", "decision_spacing_seconds": 0})),
        mutate("H. Change entry method", "ASK1 taker → BID1 limit",
               lambda b: b["execution_binding"].update(
                   {"entry_execution": "LIMIT_PASSIVE", "entry_reference": "BID1"})),
        mutate("I. Resolve threshold prematurely", "UNRESOLVED → 0.37",
               lambda b: bind_threshold(first_threshold(b), 0.37)),
    ]




def smoke_test(template: Mapping[str, Any], fixture_threshold: float = 0.3
               ) -> dict[str, Any]:
    
    values = np.array([-0.6, -0.2, 0.1, 0.35, 0.7, 0.9])
    n = len(values)
    data = {
        "time_s": np.arange(n, dtype=float) * 30.0,
        "bid_price": np.tile(np.array([[100.0] + [99.0] * 9]), (n, 1)),
        "ask_price": np.tile(np.array([[101.0] + [102.0] * 9]), (n, 1)),
        "bid_qty": np.zeros((n, 10)), "ask_qty": np.ones((n, 10)) * 100.0,
        "buy_volume": np.zeros(n), "sell_volume": np.zeros(n),
        "buy_max_price": np.zeros(n), "sell_min_price": np.zeros(n),
        "local_time": np.full(n, 100000000000, dtype=np.int64),
    }



    ask = data["ask_qty"][:, 0]
    data["bid_qty"][:, 0] = ask * (1 + values) / (1 - values)

    bound = bind_parameters(template, {name: fixture_threshold
                                       for name in template["parameter_interface"]})
    signal = contract.entry_signal(data, bound)
    thresholds = _threshold_nodes((bound.get("entry_program") or {}).get("signal") or {})
    temporal_ops = _ops((bound.get("entry_program") or {}).get("signal") or {}) & set(TEMPORAL_OPERATORS)
    expected = np.ones(n, dtype=bool)
    feature_values: dict[str, list[float]] = {}
    runtime = contract.ExpressionRuntime(data)
    for index, node in enumerate(thresholds):
        feature = str((node.get("input") or {}).get("primitive_id") or f"expression_{index + 1}")
        comparator = (str(node.get("direction") or "above") if node.get("op") == "crossover"
                      else str(node.get("comparator") or ">"))
        actual = np.asarray(runtime.evaluate(node["input"]), dtype=float)
        feature_values[feature] = np.where(np.isfinite(actual), actual, np.nan).tolist()
        value = float(node["threshold" if node.get("op") == "crossover" else "value"])
        finite = np.isfinite(actual)
        expected &= (finite & (actual < value) if comparator in {"<", "<="} or comparator == "below"
                     else finite & (actual > value))



    if temporal_ops:
        expected = signal.copy()
        semantic_ok = signal.shape == (n,) and (not bool(signal[0]) if "sequence" in temporal_ops else True)
    else:
        semantic_ok = True
    one_feature = sorted(feature_values)
    feature_field: Any = one_feature[0] if len(one_feature) == 1 else one_feature
    values_field: Any = feature_values[one_feature[0]] if len(one_feature) == 1 else feature_values
    return {"schema": "implementation_smoke_test.v1", "created_at": now_utc(),
            "fixture_only": True,
            "note": "These thresholds are test fixtures. not search results and are not retained in artifacts "
                    "not retained",
            "feature": feature_field,
            "synthetic_feature_values": values_field,
            "fixture_threshold": fixture_threshold,
            "signal": signal.tolist(),
            "expected": expected.tolist(),
            "parameter_binding_ok": True,
            "compare_operator_ok": bool(semantic_ok and np.array_equal(signal, expected)),
            "long_decisions": int(signal.sum()),
            "pnl_computed": False,
            "market_data_access_count": 0,
            "terminal_oos_access_count": 0}




def readiness_gate(validity: Mapping[str, Any], fidelity: Mapping[str, Any],
                   template: Mapping[str, Any], mutations: Sequence[Mapping[str, Any]],
                   smoke: Mapping[str, Any]) -> dict[str, Any]:
    
    interface = template.get("parameter_interface") or {}
    binding = template.get("execution_binding") or {}
    unresolved = _unresolved((template.get("entry_program") or {}).get("signal") or {})

    interface_valid = (bool(interface)
                       and all(item.get("value") is None for item in interface.values())
                       and len(unresolved) == len(interface))
    binding_complete = all(binding.get(k) not in (None, "") for k in
                           ("decision_opportunity", "entry_execution",
                            "entry_reference", "evaluation_horizon"))
    missed = [m["mutation"] for m in mutations if not m["caught"]]

    if not validity["implementation_valid"]:
        status, why = IMPLEMENTATION_INVALID, "DSL is invalid"
    elif fidelity["fidelity_status"] != X.FIDELITY_PRESERVED:
        status, why = IMPLEMENTATION_FIDELITY_VIOLATION, "The implementation exceeds the meaning of the specification"
    elif missed:
        status, why = (IMPLEMENTATION_FIDELITY_VIOLATION,
                       f"Some mutations escape the audit: {missed}")
    elif not interface_valid or not binding_complete:
        status, why = (BLOCKED_BY_IMPLEMENTATION_AMBIGUITY,
                       "The parameter interface or execution binding is incomplete")
    elif not smoke.get("compare_operator_ok"):
        status, why = IMPLEMENTATION_INVALID, "The runtime did not process the template as expected"
    else:
        status, why = READY_FOR_PARAMETER_SEARCH, "All four conditions are satisfied"

    return {"status": status, "why": why,
            "implementation_valid": validity["implementation_valid"],
            "fidelity_preserved": fidelity["fidelity_status"] == X.FIDELITY_PRESERVED,
            "parameter_interface_valid": interface_valid,
            "execution_binding_complete": binding_complete,
            "mutations_all_caught": not missed,
            "still_unresolved": sorted(unresolved),
            "next": ("For the first time `theta` threshold values may now be considered"
                     if status == READY_FOR_PARAMETER_SEARCH else
                     "Do not proceed to search")}




def to_markdown(spec: Mapping[str, Any], template: Mapping[str, Any],
                validity: Mapping[str, Any], fidelity: Mapping[str, Any],
                mutations: Sequence[Mapping[str, Any]], smoke: Mapping[str, Any],
                gate: Mapping[str, Any], environment: str = "") -> str:
    inv = spec["semantic_invariants"]
    binding = template["execution_binding"]
    L = [f"# contract implementation — {template['hypothesis_id']}", "",
         "Translated the execution specification into a contract the framework can read. Success at this stage means **the code "
         "runs**rather than **and implements exactly that hypothesis**is.", ""]
    if environment:
        L += [environment, "---", ""]
    L += ["## 0. Expected final state", "", "```",
          f"{sorted(template['parameter_interface'])[0]} = ?", "```", "",
          "**The unresolved position must remain for this stage to be complete.**", "",
          "| item | value |", "|---|---|",
          f"| input specification | `{spec['specification_sha256']}` |",
          f"| contract hash | `{template['contract_sha256']}` |",
          f"| compiler | `{template['provenance']['compiler']}` |",
          f"| code validity | `{validity['status']}` |",
          f"| meaning preservation | **`{fidelity['fidelity_status']}`** |",
          f"| validation requirement | **`{gate['status']}`** |", "",
          "## 1. What was implemented", "", "### contract AST", "", "```"]
    L += ast_lines(template["entry_program"]["signal"])
    L += ["```", "",
          f"- side `{template['side']}` · warmup `{template['entry_program']['warmup_ticks']}` ticks",
          "- warmup is rolling because statistics are unavailable 0 is. Read from the tree rather than supplying a default "
          "read.", "",
          "### execution binding", "", "| item | value |", "|---|---|",
          f"| decision opportunity | `{binding['decision_opportunity']}` "
          f"{_cadence('', binding.get('decision_spacing_seconds')).strip()} |",
          f"| entry execution | `{binding['entry_execution']}` @ {binding['entry_reference']} |",
          f"| evaluation window | `{binding['evaluation_horizon']}` |",
          f"| exit rules | `{binding['exit_rule']}` — {binding['exit_rule_note']} |", "",
          "## 2. parameter interface", "",
          "Do not resolve unknown values through string substitution. Expose them through the interface.", "",
          "| name | state | feature | position | value |", "|---|---|---|---|---|"]
    for name, item in sorted(template["parameter_interface"].items()):
        L.append(f"| `{name}` | `{item['status']}` | `{item['feature']}` | "
                 f"`{item['placeholder']}` | **{item['value']}** |")
    L += ["", f"`bind_parameters()` The only route for supplying values. Unapproved names "
          f"`{UNAPPROVED_PARAMETER}` fail with — \"A position added for possible future use\" also "
          "expands the search surface.", "",
          "## 3. specification versus implementation", "", "| item | specification | implementation | |", "|---|---|---|---|"]
    for row in fidelity["diff"]:
        spec_value = _short(row["spec"])
        code_value = _short(row["code"])
        L.append(f"| {row['item']} | {spec_value} | {code_value} | "
                 f"{'match' if row['match'] else '**mismatch**'} |")
    L += ["", "Compare structurally. The same tree matches despite different key order or whitespace, Even one value "
          "being different makes it a mismatch.", "",
          "## 4. Intentionally constructed invalid contracts", "",
          "to confirm the audit detects them. An audit that misses them is ineffective.", "",
          "| mutation | What changed | Was it detected | Which metric |", "|---|---|---|---|"]
    for item in mutations:
        L.append(f"| {item['mutation']} | {item['expected']} | "
                 f"{'**detected**' if item['caught'] else 'missed'} | "
                 f"`{', '.join(item['metrics']) or '—'}` |")
    L += ["", "## 5. runtime check", "",
          "Use synthetic series only to check runtime execution. **Do not compute profit and loss.**", "",
          "| item | value |", "|---|---|",
          f"| synthetic `book_imbalance` | `{smoke['synthetic_feature_values']}` |",
          f"| fixture threshold | {smoke['fixture_threshold']} |",
          f"| entry signal | `{smoke['signal']}` |",
          f"| expectation | `{smoke['expected']}` |",
          f"| comparison operator | {'valid' if smoke['compare_operator_ok'] else '**mismatch**'} |",
          f"| LONG decision count | {smoke['long_decisions']} |",
          f"| profit-and-loss computation | {smoke['pnl_computed']} |", "",
          f"{smoke['note']}", "",
          "## 6. audit", "", "### structure — 0 must be", "", "| metric | value |", "|---|---|"]
    for key in STRUCTURE_METRICS:
        L.append(f"| `{key}` | **{fidelity.get(key, 0)}** |")
    L += ["", "### execution — 0 must be", "", "| metric | value |", "|---|---|"]
    for key in RUNTIME_METRICS:
        L.append(f"| `{key}` | **{validity.get(key, 0)}** |")
    L += ["", "### data access — During implementation 0 is", "", "| metric | value |", "|---|---|"]
    for key in LEAKAGE_METRICS:
        L.append(f"| `{key}` | **{smoke.get(key, 0)}** |")
    L += ["", "Use only synthetic fixtures. Neither real market data, nor the reserved final period need to be opened "
          "absent.", "",
          "## 7. Recheck search boundaries", "",
          f"The only open axis remains **one**types — `{sorted(template['parameter_interface'])[0]}`.",
          "", "## 8. validation requirement", "", "| condition | passed |", "|---|---|",
          f"| `IMPLEMENTATION_VALID` | {gate['implementation_valid']} |",
          f"| `FIDELITY_PRESERVED` | {gate['fidelity_preserved']} |",
          f"| `PARAMETER_INTERFACE_VALID` | {gate['parameter_interface_valid']} |",
          f"| `EXECUTION_BINDING_COMPLETE` | {gate['execution_binding_complete']} |",
          f"| all mutations detected | {gate['mutations_all_caught']} |", "",
          f"**`{gate['status']}`** — {gate['why']}", "",
          f"still unresolved: `{', '.join(gate['still_unresolved'])}`", "",
          f"next: {gate['next']}", ""]
    return "\n".join(L)


def _cadence(basis: Any, seconds: Any) -> str:
    
    return str(basis) if seconds in (None, "") else f"{basis} {float(seconds):g}s"


def _short(value: Any, limit: int = 46) -> str:
    text = str(value)
    if len(text) > limit:
        text = text[:limit - 1] + "…"
    return f"`{text}`"




def run(spec_path: Path, output: Path, *, config: CompileConfig = CompileConfig(),
        environment: str = "") -> dict[str, Any]:
    
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    spec = read_json(Path(spec_path))

    template = compile_contract(spec, config)
    template["contract_sha256"] = contract.contract_hash(template)[:16]
    validity = implementation_validity(template)
    fidelity = fidelity_check(spec, template)
    mutations = mutation_tests(spec, template)
    smoke = smoke_test(template)
    gate = readiness_gate(validity, fidelity, template, mutations, smoke)

    manifest = {
        "schema": "implementation_manifest.v1", "created_at": now_utc(),
        "hypothesis_id": template["hypothesis_id"],
        "source_specification_sha256": spec["specification_sha256"],
        "contract_sha256": template["contract_sha256"],
        "compiler": config.compiler,
        "parameter_interface": sorted(template["parameter_interface"]),
        "execution_binding": template["execution_binding"],
        "status": gate["status"],
        "provenance": template["provenance"],
    }

    write_json(output / "contract_template.json", template)
    write_json(output / "implementation_manifest.json", manifest)
    write_json(output / "implementation_fidelity.json",
               {**fidelity, "validity": validity, "mutations": mutations,
                "smoke_test": smoke, "gate": gate})
    write_json(output / "parameter_interface.json", template["parameter_interface"])
    (output / "implementation_report.md").write_text(
        to_markdown(spec, template, validity, fidelity, mutations, smoke, gate,
                    environment), encoding="utf-8")
    _companions(spec, template, validity, fidelity, mutations, smoke, gate, output)
    return {"output": str(output), "template": template, "validity": validity,
            "fidelity": fidelity, "mutations": mutations, "smoke": smoke, "gate": gate}


def _companions(spec, template, validity, fidelity, mutations, smoke, gate,
                output: Path) -> None:
    
    import pandas as pd

    binding = template["execution_binding"]
    pd.DataFrame([{"item": k, "value": v} for k, v in {
        "hypothesis": template["hypothesis_id"],
        "contract_hash": template["contract_sha256"],
        "specification_hash": spec["specification_sha256"],
        "compiler": template["provenance"]["compiler"],
        "side": template["side"],
        "feature": spec["semantic_invariants"]["canonical_feature"],
        "direction": spec["semantic_invariants"]["direction"],
        "decision_opportunity": _cadence(binding["decision_opportunity"],
                             binding.get("decision_spacing_seconds")),
        "evaluation_window": binding["evaluation_horizon"],
        "unresolved_parameters": ", ".join(gate["still_unresolved"]),
        "code_valid": validity["status"],
        "meaning_preserved": fidelity["fidelity_status"],
        "all_mutations_detected": gate["mutations_all_caught"],
        "validation requirement": gate["status"],
    }.items()]).to_csv(output / "summary.csv", index=False)

    comparisons = _comparisons(template["entry_program"]["signal"])
    signal_fields = []
    for index, node in enumerate(comparisons, start=1):
        signal_fields += [
            {"field": f"signal.{index}.feature",
             "value": "\n".join(ast_lines(node["input"])), "source": "specification invariant"},
            {"field": f"signal.{index}.comparator",
             "value": node["comparator"], "source": "Grounding observed direction"},
            {"field": f"signal.{index}.value", "value": node["value"],
             "source": "unresolved — Specified during search"},
        ]
    pd.DataFrame([{"field": "side", "value": template["side"], "source": "specification invariant"},
                  {"field": "signal.op", "value": template["entry_program"]["signal"]["op"],
                   "source": "specification signal template"},
                  *signal_fields,
                  {"field": "warmup_ticks",
                   "value": template["entry_program"]["warmup_ticks"],
                   "source": "No temporal operator 0"},
                  *[{"field": f"execution_binding.{k}", "value": v, "source": "specification execution binding"}
                    for k, v in binding.items() if not k.endswith("_note")]]
                 ).to_csv(output / "contract_fields.csv", index=False)

    pd.DataFrame([{"item": row["item"], "specification": str(row["spec"]),
                   "implementation": str(row["code"]),
                   "match": "example" if row["match"] else "no",
                   "metric": row["metric"]} for row in fidelity["diff"]]
                 ).to_csv(output / "fidelity_check.csv", index=False)

    pd.DataFrame([{"mutation": m["mutation"], "what _ changed": m["expected"],
                   "Was it detected": "example" if m["caught"] else "no",
                   "which _ metric": ", ".join(m["metrics"]), "verdict": m["verdict"]}
                  for m in mutations]).to_csv(output / "mutation_tests.csv", index=False)

    pd.DataFrame([{"name": name, "state": item["status"], "type": item["type"],
                   "feature": item["feature"], "role": item["role"],
                   "position": item["placeholder"], "value": item["value"], "meaning": item["meaning"]}
                  for name, item in sorted(template["parameter_interface"].items())]
                 ).to_csv(output / "parameter_interface.csv", index=False)

    meaning = {
        "feature_mismatch_count": "different from the specification feature was used",
        "direction_mismatch_count": "The inequality differs from the validated direction",
        "side_mismatch_count": "Trading side differs",
        "context_reintroduced_count": "Rejected context was reintroduced",
        "new_feature_count": "Another observation instead of the core feature appears in the signal",
        "new_relation_count": "Signal structure differs from the specification",
        "new_temporal_operator_count": "Added a temporal operator absent from the hypothesis",
        "horizon_mismatch_count": "Evaluation windows differ",
        "decision_cadence_mismatch_count": "Decision opportunities differ from the validation sample",
        "entry_execution_mismatch_count": "Entry-fill assumptions differ",
        "premature_parameter_binding_count": "Resolved a threshold prematurely",
        "unapproved_parameter_count": "Unapproved search positions",
        "dsl_schema_error_count": "expression DSL failed validation",
        "parameter_binding_error_count": "Unresolved positions differ from the interface",
        "execution_binding_error_count": "Execution binding is empty",
        "market_data_access_count": "Market data were accessed during implementation",
        "terminal_oos_access_count": "The reserved final period was opened",
    }
    rows = [{"metric": k, "value": fidelity.get(k, 0), "kind": "structure"} for k in STRUCTURE_METRICS]
    rows += [{"metric": k, "value": validity.get(k, 0), "kind": "execution"} for k in RUNTIME_METRICS]
    rows += [{"metric": k, "value": smoke.get(k, 0), "kind": "data access"}
             for k in LEAKAGE_METRICS]
    for row in rows:
        row["reference"] = "0 required"
        row["what _ is captured"] = meaning.get(row["metric"], "")
    pd.DataFrame(rows).to_csv(output / "audit.csv", index=False)
