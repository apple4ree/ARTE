from __future__ import annotations

import hashlib
import copy
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

from . import (canonical as K, capability as C, catalog, contract, evidence as E,
               mechanism_graph as M, profit_target as PT, sample_condition as SC)
from .config import now_utc, read_json, sha256_json, write_json


SCHEMA_VERSION = "executable_specification.v1"


FIXED_BY_HYPOTHESIS = "FIXED_BY_HYPOTHESIS"
FIXED_BY_VALIDATION = "FIXED_BY_VALIDATION"
SEARCHABLE = catalog.SEARCHABLE
EXECUTION_ASSUMPTION = "EXECUTION_ASSUMPTION"
OUT_OF_SCOPE = "OUT_OF_SCOPE"
FORBIDDEN = "FORBIDDEN"
PARAMETER_STATUS = (FIXED_BY_HYPOTHESIS, FIXED_BY_VALIDATION, SEARCHABLE,
                    EXECUTION_ASSUMPTION, OUT_OF_SCOPE, FORBIDDEN)


FIDELITY_PRESERVED = "FIDELITY_PRESERVED"
FIDELITY_AMBIGUOUS = "FIDELITY_AMBIGUOUS"
FIDELITY_VIOLATED = "FIDELITY_VIOLATED"
FIDELITY_STATUS = (FIDELITY_PRESERVED, FIDELITY_AMBIGUOUS, FIDELITY_VIOLATED)


class UnsupportedTemporalGrounding(ValueError):
    pass


READY_FOR_IMPLEMENTATION = "READY_FOR_IMPLEMENTATION"
READY_FOR_PARAMETER_SEARCH = "READY_FOR_PARAMETER_SEARCH"
BLOCKED_BY_FIDELITY_AMBIGUITY = "BLOCKED_BY_FIDELITY_AMBIGUITY"
INVALID_SPECIFICATION = "INVALID_SPECIFICATION"
READINESS = (READY_FOR_IMPLEMENTATION, READY_FOR_PARAMETER_SEARCH,
             BLOCKED_BY_FIDELITY_AMBIGUITY, INVALID_SPECIFICATION)


SEARCH_DISCOVERY_CANDIDATE = "SEARCH_DISCOVERY_CANDIDATE"


HIGHER, LOWER = "HIGHER", "LOWER"


COMPARATOR = {HIGHER: ">", LOWER: "<"}



THRESHOLD_LITERAL = catalog.THRESHOLD_LITERAL
THRESHOLD_PRIOR_VALID_DAY_SYMBOL_QUANTILE = catalog.THRESHOLD_PRIOR_VALID_DAY_SYMBOL_QUANTILE
THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE = catalog.THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE
THRESHOLD_KINDS = (THRESHOLD_LITERAL, THRESHOLD_PRIOR_VALID_DAY_SYMBOL_QUANTILE,
                   THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE)


@dataclass(frozen=True)
class SpecConfig:
    

    threshold_prefix: str = "theta_"
    threshold_kind: str = THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE

    threshold_grid: tuple[float, ...] = ()


    primary_target_type: str = "PATH_TARGET"




def _core_feature(revised: Mapping[str, Any],
                  tested: str | None = None) -> tuple[str, str]:
    
    basis = revised.get("evidence_basis") or []
    if tested:
        for item in basis:
            if str(item.get("representative_feature")) == str(tested):
                return str(item.get("family")), str(tested)
    roles = revised.get("evidence_roles") or {}
    for role in ("LATE_TRIGGER", "TRIGGER", "SETUP_STATE"):
        trigger = {family for family, assigned in roles.items() if str(assigned) == role}
        for item in basis:
            if str(item.get("family")) in trigger:
                return str(item.get("family")), str(item.get("representative_feature"))
    for item in basis:
        if str(item.get("role")) in ("TRIGGER", "LATE_TRIGGER"):
            return str(item.get("family")), str(item.get("representative_feature"))
    raise ValueError("The revision lacks the core observation. The role table is empty")


def _direction(results: Mapping[str, Any], config: SpecConfig,
               contracts: Mapping[str, Mapping[str, Any]] | None = None) -> str:
    
    contracts = dict(contracts or {})

    def kind(name: str) -> str | None:
        return ((results.get(name) or {}).get("target_type")
                or (contracts.get(name) or {}).get("target_type"))

    ordered = sorted(results)
    target = next((results[n] for n in ordered
                   if kind(n) == config.primary_target_type), None)
    if target is None and not any(kind(n) for n in ordered):
        target = results[ordered[0]] if ordered else {}
    target = target or {}
    effect, null = target.get("effect_size"), target.get("null_value")
    if effect is None:
        raise ValueError(f"{config.primary_target_type} No result is available to determine direction")
    null = 0.0 if null is None else float(null)
    return HIGHER if float(effect) > null else LOWER


def semantic_invariants(revision: Mapping[str, Any], routing: Mapping[str, Any],
                        manifest: Mapping[str, Any], results: Mapping[str, Any],
                        config: SpecConfig = SpecConfig()) -> dict[str, Any]:
    
    revised = revision.get("revised_hypothesis") or (
        dict(revision) if revision.get("hypothesis_id")
        else dict((revision.get("hypotheses") or [{}])[0]))
    outcome = manifest.get("outcome_definition") or {}
    plan = manifest.get("validation_plan") or {}
    cfg = manifest.get("config") or {}

    validated_feature = plan.get("trigger_feature") or cfg.get("trigger_feature")
    family, feature = _core_feature(revised, validated_feature)

    removed = sorted({str(c) for c in revision.get("removed_claims") or []})
    context_feature = str(plan.get("context_feature") or cfg.get("context_feature") or "")
    context_family = (E.family_of(catalog.FEATURES[context_feature])
                      if context_feature in catalog.FEATURES else None)

    horizon = float(cfg.get("horizon_seconds") or 30.0)
    return {
        "hypothesis_id": routing.get("hypothesis_id"),
        "hypothesis_status": routing.get("hypothesis_status"),
        "evidence_tier": routing.get("evidence_tier"),

        "validated_feature": validated_feature,

        "feature_family": family,
        "canonical_feature": feature,
        "role": "late observable state",
        "direction": _direction(results, config, plan.get("target_contracts")),
        "side": str(outcome.get("side") or "LONG"),
        "context_required": False,
        "rejected_context_family": context_family,
        "rejected_context_feature": context_feature,
        "mechanism_identified": routing.get("mechanism_identification_status") == "IDENTIFIED",
        "unresolved_mechanism": list(revision.get("unresolved_mechanism") or []),
        "removed_claims": removed,

        "validation_horizon": f"S{int(horizon)}",
        "validation_horizon_seconds": horizon,
        "entry_reference": str(outcome.get("entry_price") or "ASK1"),
        "future_execution_reference": str(outcome.get("exit_price") or "BID1"),
        "cost_bps": outcome.get("cost_bps"),
        "why_fixed": {
            "canonical_feature": "Validated using this one observation. Substituting another observation with a similar financial meaning "
                                 "feature executes something that was never validated",
            "direction": "This direction was supported in multiple holdouts. Reversing it is a new discovery",
            "context_required": "Context contribution was removed because it was not supported in all three periods. "
                                "Reintroducing it, or reversing it is also a new discovery",
            "validation_horizon": "A claim retained within this evaluation window. Changing the evaluation window changes the claim "
                                  "not",
        },
    }




def sibling_features(invariants: Mapping[str, Any]) -> list[str]:
    
    family, canonical = invariants["feature_family"], invariants["canonical_feature"]
    spec = catalog.FEATURES.get(canonical)
    if spec is None:
        return []
    tags = set(spec.tags) - _ubiquitous_tags()
    if not tags:
        return []
    return sorted(name for name, other in catalog.FEATURES.items()
                  if E.family_of(other) == family and name != canonical
                  and (tags & set(other.tags)))


def _ubiquitous_tags(threshold: float = 0.5) -> set[str]:
    
    total = len(catalog.FEATURES)
    counts: dict[str, int] = {}
    for spec in catalog.FEATURES.values():
        for tag in spec.tags:
            counts[tag] = counts.get(tag, 0) + 1
    return {tag for tag, n in counts.items() if n > threshold * total}


def forbidden_features(invariants: Mapping[str, Any]) -> list[dict[str, str]]:
    
    out: list[dict[str, str]] = []
    rejected = invariants.get("rejected_context_feature")
    if rejected:
        out.append({"feature": rejected,
                    "family": invariants.get("rejected_context_family") or "",
                    "why": "Context removed because its contribution was unsupported in validation. Reintroducing it "
                           "Reversing the inequality is also a new discovery"})
    for name in sibling_features(invariants):
        out.append({"feature": name, "family": invariants["feature_family"],
                    "why": f"`{invariants['canonical_feature']}` measures the same quantity as "
                           "a related observation. Substituting a similar observation would execute something "
                           "that was never validated"})

    for family, info in sorted(E.DERIVED_FAMILIES.items()):
        if invariants["feature_family"] not in info.get("derived_from", ()):
            continue
        for name, spec in sorted(catalog.FEATURES.items()):
            if E.family_of(spec) != family:
                continue
            out.append({"feature": name, "family": family,
                        "why": f"`{invariants['feature_family']}` is deterministically derived from "
                               f"({info['identity']}). A different name for the same quantity "
                               "not new evidence"})
    if not invariants.get("mechanism_identified"):
        out.append({"feature": "<mechanism proxy>", "family": "—",
                    "why": "The mechanism was not identified. Adding an arbitrary proxy for it feature   "
                           "to the condition, turns an unvalidated observation into an execution condition"})
    return out




def signal_template(invariants: Mapping[str, Any],
                    config: SpecConfig = SpecConfig()) -> dict[str, Any]:
    
    if config.threshold_kind not in THRESHOLD_KINDS:
        raise ValueError(f"Unknown threshold source: {config.threshold_kind!r}")



    operational = invariants.get("operational_expression")
    if operational is not None:
        return SC.combine(invariants.get("executable_sample_condition"), operational)
    feature = invariants["canonical_feature"]
    name = f"{config.threshold_prefix}{feature}"
    source: dict[str, Any] = {"kind": config.threshold_kind}
    if config.threshold_grid:
        source["grid"] = [float(value) for value in config.threshold_grid]
    meaning = (
        "within the current stock session **current tick excluding the current observation, the preceding 100 tick** quantile cutoff in the distribution "
        "'high' is defined"
        if config.threshold_kind == THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE else
        "for that stock **previous day** quantile cutoff in the distribution 'high' is defined. Even if the value changes "
        "'higher values imply a better subsequent execution path' the claim remains unchanged"
        if config.threshold_kind == THRESHOLD_PRIOR_VALID_DAY_SYMBOL_QUANTILE else
        "this state 'high' fixed raw-value cutoff called. all stocks·Use the same value across dates")
    candidate = {
        "op": "compare",


        "input": {"op": "primitive", "primitive_id": feature},
        "comparator": COMPARATOR[invariants["direction"]],
        "value": f"{catalog.UNRESOLVED_PREFIX}{name}",
        "_parameter": {"name": name, "status": SEARCHABLE,
                       "threshold_source": source, "meaning": meaning},
    }
    return SC.combine(invariants.get("executable_sample_condition"), candidate)




def decision_opportunity_policy(manifest: Mapping[str, Any]) -> dict[str, Any]:
    
    canonical_validation = bool(manifest.get("canonical_backtest_validation"))
    cfg = manifest.get("config") or {}
    horizon = float(cfg.get("horizon_seconds") or 30.0)
    spacing = cfg.get("anchor_spacing_seconds") or horizon
    decided = K.CANONICAL["decision"]
    return {
        "status": EXECUTION_ASSUMPTION,
        "owner": "CANONICAL_BACKTEST_PROFILE",
        "profile_id": K.CANONICAL["profile_id"],
        "profile_sha256": K.CANONICAL["profile_sha256"],
        "validated_sampling": (
            "Validation Backtest also Final Backtest the same as canonical Backtest profile use"
            if canonical_validation else
            f"{spacing:g} on the clock grid in seconds, selected without future information anchor"),
        "initial_binding": decided["basis"],
        "initial_spacing_seconds": decided["interval_seconds"],
        "backtest_sampling_differs": not canonical_validation,
        "why": ("Validation and Final Backtest uses the same execution rules with different dates"
                if canonical_validation else
                "The validation grid **was a measurement design for statistics from nonoverlapping windows**was. "
                "The backtest 'asks what could actually have been done' and therefore observes continuously. "
                "Different questions appropriately use different samples"),
        "not_a_search_parameter": True,
        "why_not_searchable":
            "Changing the decision interval changes both opportunity count and correlation structure. That is not a parameter of the same hypothesis "
            "but a different experiment on a different sample",
        "tick_count_warning":
            f"Do not set intervals by tick count. Quote-observation intervals across stocks differ by up to "
            f"{C.MEASURED['median_quote_interval_seconds']['spread_ratio']} up to times "
            "apart, so the same tick count does not represent the same financial time",
        "change_requires": "Changing this value requires revalidation on the changed sample",
    }


def entry_execution_semantics(invariants: Mapping[str, Any]) -> dict[str, Any]:
    
    return {
        "status": EXECUTION_ASSUMPTION,
        "owner": "CANONICAL_BACKTEST_PROFILE",
        "profile_id": K.CANONICAL["profile_id"],
        "profile_sha256": K.CANONICAL["profile_sha256"],
        "fill_model": K.CANONICAL["entry"]["model"],
        "entry_reference": K.CANONICAL["entry"]["post_price"],
        "exit_reference": K.CANONICAL["exit"]["post_price"],
        "validation_reference": {
            "entry": invariants["entry_reference"],
            "exit": invariants["future_execution_reference"],
            "note": "A reference used to measure relations during validation. Not a fill model"},
        "spread_mode": K.CANONICAL["cost"]["spread_mode"],
        "cost_bps": K.CANONICAL["cost"]["explicit_cost_bps"],
        "why": "Execution must be identical across hypotheses. so performance differences can be interpreted as signal differences "
               "interpreted",
        "not_a_search_parameter": True,
        "limit_entry_note":
            "queue model·fill assumptions·Costs belong to the protocol. Neither the hypothesis nor search may change them",
    }


def exit_policy(invariants: Mapping[str, Any]) -> dict[str, Any]:
    
    return {
        "evaluation_horizon": invariants["validation_horizon"],
        "horizon_status": invariants.get("horizon_status", FIXED_BY_VALIDATION),
        "exit_rule_status": OUT_OF_SCOPE,
        "why": "A claim retained within this evaluation window. Evaluate over the same window",
        "not_yet_decided": ["exact exit time", "take-profit distance", "stop-loss distance", "holding period"],
        "horizon_search_forbidden":
            "Selecting the best profit across multiple evaluation windows, reports search results rather than the validated claim "
            "reports the result",
    }




def _parameter_entries_from_expression(expression: Mapping[str, Any],
                                       config: SpecConfig) -> list[dict[str, Any]]:
    
    entries: dict[str, dict[str, Any]] = {}

    def visit(node: Any) -> None:
        if not isinstance(node, Mapping):
            if isinstance(node, list):
                for item in node:
                    visit(item)
            return
        op = str(node.get("op") or "")
        value = node.get("threshold" if op == "crossover" else "value")
        if op in {"compare", "crossover"} and isinstance(value, str) \
                and value.startswith(catalog.UNRESOLVED_PREFIX):
            name = value[len(catalog.UNRESOLVED_PREFIX):]
            source = node.get("input")
            features = sorted(_feature_tokens(source))
            if not name or not features:
                raise ValueError("Grounding threshold must have a name and Catalog input")
            comparator = str(node.get("direction") if op == "crossover"
                             else node.get("comparator") or "")
            direction = ({">": HIGHER, "<": LOWER, "above": HIGHER,
                          "below": LOWER}.get(comparator))
            if direction is None:
                raise ValueError(f"Grounding threshold `{name}`Cannot determine the comparison direction")
            entry = {
                "name": name,
                "status": SEARCHABLE,
                "feature": features[0] if len(features) == 1 else " + ".join(features),
                "features": features,
                "direction": direction,
                "threshold_source": {"kind": config.threshold_kind},
                "meaning": "Grounding AST the declared threshold for this comparison. Expression structure·and direction remain fixed",
            }
            if config.threshold_grid:
                entry["threshold_source"]["grid"] = [float(v) for v in config.threshold_grid]
            previous = entries.get(name)
            if previous and {k: previous[k] for k in ("features", "direction")} != \
                    {k: entry[k] for k in ("features", "direction")}:
                raise ValueError(f"Grounding parameter `{name}`denote different comparisons")
            entries[name] = entry
        for child in node.values():
            visit(child)

    visit(expression)
    declared = _unresolved_names(expression)
    if declared != set(entries):
        unknown = sorted(declared - set(entries))
        raise ValueError(f"not a comparison threshold unresolved parameter is not yet supported: {unknown}")
    if not entries:
        raise ValueError("Grounding operational_expression requires a searchable unresolved threshold at least one")
    return [entries[name] for name in sorted(entries)]


def search_boundary(invariants: Mapping[str, Any], template: Mapping[str, Any],
                    config: SpecConfig = SpecConfig()) -> dict[str, Any]:
    
    composite = invariants.get("operational_expression") is not None
    parameter = template.get("_parameter")
    forbidden_axes = [
        {"axis": "persistence / N ticks", "why": "This hypothesis did not validate persistence. "
                                                 "N Searching it introduces an unvalidated temporal structure"},
        {"axis": "rolling window / velocity", "why": "The validated quantity was a level rather than a rate of change "
                                                     "not"},
        {"axis": "AST additional, outside feature condition", "why": "Adding conditions changes the validated rule"},
        {"axis": "context threshold", "why": "That context was removed because its contribution was unsupported"},
        {"axis": "spread condition", "why": "absent from the hypothesis. Adding it creates a new rule"},
        {"axis": "evaluation window", "why": "Changes the validation meaning"},
        {"axis": "direction", "why": "Reversing it creates a different hypothesis"},
        {"axis": "trading side(side)", "why": "Specified by the hypothesis"},
        {"axis": "decision interval", "why": "Changes the sample underlying validation. Execution binding rather than a parameter "
                                    "not"},
        {"axis": "entry-fill method", "why": "same as above"},
    ]
    if composite:
        allowed_parameters = _parameter_entries_from_expression(template, config)
    else:
        assert parameter is not None
        allowed = {"name": parameter["name"], "status": SEARCHABLE,
                   "feature": invariants["canonical_feature"],
                   "features": [invariants["canonical_feature"]],
                   "direction": invariants["direction"], "meaning": parameter["meaning"]}
        if parameter.get("threshold_source"):
            allowed["threshold_source"] = dict(parameter["threshold_source"])
        allowed_parameters = [allowed]
    entry_features = sorted(_feature_tokens(template))
    return {
        "allowed_parameters": allowed_parameters,
        "forbidden_parameters": forbidden_axes,
        "fixed_semantics": {
            "canonical_feature": invariants["canonical_feature"],
            "direction": invariants["direction"],
            "side": invariants["side"],
            "evaluation_horizon": invariants["validation_horizon"],
            "entry_reference": invariants["entry_reference"],
            "context_required": len(entry_features) > 1,
            "entry_features": entry_features,
            "operational_expression": copy.deepcopy(dict(template)) if composite else None,
            "executable_sample_condition": copy.deepcopy(
                invariants.get("executable_sample_condition")),
        },
        "on_promising_forbidden_axis": SEARCH_DISCOVERY_CANDIDATE,
        "on_promising_note":
            "Do not store favorable results from prohibited search axes as results of this hypothesis. "
            "Retain them as separate candidates Evidence for input to the next stage only",
        "minimal_surface_note":
            "Grounding AST each unresolved Only thresholds remain searchable. Expanding other axes 'the same hypothesis' "
            "makes its scope ambiguous",
    }




def fidelity_audit(spec: Mapping[str, Any], revision: Mapping[str, Any],
                   results: Mapping[str, Any], config: SpecConfig = SpecConfig(), *,
                   expected_direction: str | None = None) -> dict[str, Any]:
    
    invariants = spec["semantic_invariants"]
    template = spec["signal_template"]
    boundary = spec["search_boundary"]
    revised = revision.get("revised_hypothesis") or (
        dict(revision) if revision.get("hypothesis_id")
        else dict((revision.get("hypotheses") or [{}])[0]))
    problems: list[dict[str, str]] = []

    def fail(question: str, why: str) -> None:
        problems.append({"question": question, "problem": why})

    grounded_expression = invariants.get("operational_expression")
    if grounded_expression is not None:


        expected_template = _public_expression(SC.combine(
            invariants.get("executable_sample_condition"), grounded_expression))
        actual_template = _public_expression(template)
        expected_features = _feature_tokens(expected_template)
        actual_features = _feature_tokens(actual_template)
        new_feature = len(actual_features - expected_features)
        if actual_features != expected_features:
            fail("Q1", "Grounding AST of feature set and specification signal_template differ")
        direction_change = 0
        if expected_template != actual_template:
            fail("Q2", "Grounding approved comparison direction·relation·structure and specification signal_template differ")
            direction_change = 1
        expected_temporal = _ops(expected_template) & {"persistence", "sequence", "sequence_once", "rolling_sum",
                                                         "rolling_zscore", "crossover", "difference"}
        actual_temporal = _ops(actual_template) & {"persistence", "sequence", "sequence_once", "rolling_sum",
                                                     "rolling_zscore", "crossover", "difference"}
        new_relation = len(actual_temporal - expected_temporal)
        if new_relation:
            fail("Q5", f"Grounding AST introduces an unvalidated temporal structure: {sorted(actual_temporal - expected_temporal)}")
    else:

        _, validated = _core_feature(revised, invariants.get("validated_feature"))
        used = str((template.get("input") or {}).get("primitive_id"))
        new_feature = 0
        if used != validated:
            fail("Q1", f"The validated quantity `{validated}` differs from the specification `{used}` use")
            new_feature += 1
        if used != invariants["canonical_feature"]:
            fail("Q1", "Invariant and signal-template feature differ")
            new_feature += 1


        direction_change = 0
        expected = expected_direction or _direction(results, config)
        if invariants["direction"] != expected:
            source = "Grounding prediction" if expected_direction else "validation statistics"
            fail("Q2", f"{source} direction {expected} differs from the specification "
                       f"{invariants['direction']} was specified as")
            direction_change += 1
        if template.get("comparator") != COMPARATOR[invariants["direction"]]:
            fail("Q2", f"direction {invariants['direction']} the matching inequality "
                       f"{COMPARATOR[invariants['direction']]} types")
            direction_change += 1
        ops = _ops(template)
        temporal = sorted(ops & {"persistence", "sequence", "sequence_once", "rolling_sum", "rolling_zscore",
                                 "crossover", "difference"})
        new_relation = len(temporal)
        if temporal:
            fail("Q5", f"Added a temporal structure absent from the hypothesis: {temporal}")


    rejected = str(invariants.get("rejected_context_feature") or "")
    tokens = _feature_tokens(template)
    reintroduced = 0
    if rejected and rejected in tokens:
        fail("Q3", f"removed context `{rejected}` was reintroduced into the signal")
        reintroduced += 1


    banned = {item["feature"] for item in spec.get("forbidden_features") or []}
    mechanism_proxy = sorted(tokens & banned - {rejected})
    if mechanism_proxy:
        fail("Q4", f"prohibited feature was included in the signal: {mechanism_proxy}")


    horizon_change = 0
    if spec["exit_policy"]["evaluation_horizon"] != invariants["validation_horizon"]:
        fail("Q6", "The evaluation window differs from the validation window")
        horizon_change += 1


    allowed = {item["name"] for item in boundary["allowed_parameters"]}
    declared = {node for node in _unresolved_names(template)}
    unapproved = sorted(declared - allowed)
    if unapproved:
        fail("BOUNDARY", f"Some positions were not approved as search axes: {unapproved}")


    ambiguous: list[str] = []
    for key in ("decision_opportunity_policy", "entry_execution_semantics"):
        section = spec.get(key) or {}
        if not section.get("initial_binding") and not section.get("fill_model"):
            ambiguous.append(key)

    if problems:
        status = FIDELITY_VIOLATED
    elif ambiguous:
        status = FIDELITY_AMBIGUOUS
    else:
        status = FIDELITY_PRESERVED

    return {"schema": "specification_audit.v1", "created_at": now_utc(),
            "fidelity_status": status,
            "problems": problems,
            "ambiguous": ambiguous,

            "new_feature_count": new_feature,
            "new_relation_count": new_relation,
            "new_mechanism_count": len(mechanism_proxy),
            "rejected_context_reintroduced_count": reintroduced,
            "direction_change_count": direction_change,
            "horizon_change_count": horizon_change,
            "unapproved_search_parameter_count": len(unapproved),
            "unapproved_search_parameters": unapproved,
            "declared_search_parameters": sorted(declared)}


def _public_expression(node: Any) -> Any:
    
    if isinstance(node, Mapping):
        return {str(key): _public_expression(value) for key, value in node.items()
                if not str(key).startswith("_")}
    if isinstance(node, list):
        return [_public_expression(value) for value in node]
    return node


def _feature_tokens(node: Any, out: set[str] | None = None) -> set[str]:
    out = set() if out is None else out
    if isinstance(node, Mapping):
        if str(node.get("op")) == "primitive" and node.get("primitive_id"):
            out.add(str(node["primitive_id"]))
        for child in node.values():
            _feature_tokens(child, out)
    elif isinstance(node, list):
        for child in node:
            _feature_tokens(child, out)
    return out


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


def _unresolved_names(node: Any, out: set[str] | None = None) -> set[str]:
    out = set() if out is None else out
    if isinstance(node, Mapping):
        for key, value in node.items():
            if isinstance(value, str) and value.startswith(catalog.UNRESOLVED_PREFIX):
                out.add(value[len(catalog.UNRESOLVED_PREFIX):])
            else:
                _unresolved_names(value, out)
    elif isinstance(node, list):
        for child in node:
            _unresolved_names(child, out)
    return out






def readiness(audit: Mapping[str, Any]) -> dict[str, Any]:
    
    status = audit["fidelity_status"]
    if status == FIDELITY_VIOLATED:
        return {"readiness": INVALID_SPECIFICATION,
                "why": "The specification differs from the hypothesis. Do not pass it to implementation",
                "next": "Revise the specification or, branch into a new hypothesis to test something different"}
    if status == FIDELITY_AMBIGUOUS:
        return {"readiness": BLOCKED_BY_FIDELITY_AMBIGUITY,
                "why": "Execution bindings remain unspecified",
                "next": "decision interval·Specify entry execution and review again"}
    return {"readiness": READY_FOR_IMPLEMENTATION,
            "why": "Meaning is preserved. It can now be implemented in code",
            "next": f"implementation → `implementation_fidelity_check` passed → "
                    f"then `{READY_FOR_PARAMETER_SEARCH}` promote to",
            "not_yet": "Do not begin parameter search yet"}




def build(revision: Mapping[str, Any], routing: Mapping[str, Any],
          manifest: Mapping[str, Any], results: Mapping[str, Any],
          config: SpecConfig = SpecConfig()) -> dict[str, Any]:
    
    invariants = semantic_invariants(revision, routing, manifest, results, config)
    template = signal_template(invariants, config)
    revised = revision.get("revised_hypothesis") or revision
    target = (PT.require(revised, "Hypothesis revision")
              if revised.get("profit_target") is not None else PT.canonical_target())
    spec: dict[str, Any] = {
        "schema": SCHEMA_VERSION,
        "created_at": now_utc(),
        "hypothesis_id": invariants["hypothesis_id"],
        "hypothesis_status": invariants["hypothesis_status"],
        "evidence_tier": invariants["evidence_tier"],
        "profit_target": target,
        "profit_target_sha256": PT.target_hash(target),
        "semantic_invariants": invariants,
        "signal_template": template,
        "forbidden_features": forbidden_features(invariants),
        "decision_opportunity_policy": decision_opportunity_policy(manifest),
        "entry_execution_semantics": entry_execution_semantics(invariants),
        "exit_policy": exit_policy(invariants),
        "validation_semantics": {
            "horizon": invariants["validation_horizon"],
            "entry_reference": invariants["entry_reference"],
            "future_execution_reference": invariants["future_execution_reference"],
            "cost_bps": invariants["cost_bps"],
        },
        "provenance": {
            "hypothesis_hash": (manifest.get("revision") or {}).get(
                "revised_hypothesis_hash"),
            "revision_hash": (manifest.get("revision") or {}).get("revision_hash"),
            "grounding_hash": manifest.get("grounding_hash"),
            "validation_plan_hash": manifest.get("validation_plan_hash"),
            "catalog_hash": manifest.get("catalog_hash"),
            "capability_profile_hash": manifest.get("capability_profile_hash"),
        },
        "not_done_here": ["threshold selection", "parameter search", "profit optimization",
                          "exit rules", "position size", "terminal OOS access"],
    }
    spec["search_boundary"] = search_boundary(invariants, template, config)
    spec["specification_sha256"] = sha256_json(
        {k: v for k, v in spec.items() if k != "created_at"})[:16]
    return spec


def _grounded_prediction(grounded: Mapping[str, Any]) -> Mapping[str, Any]:
    
    claims = grounded.get("claims") or []
    graph_prediction = (grounded.get("mechanism_graph") or {}).get("prediction") or {}
    graph_target = graph_prediction.get("target_type")
    graph_direction = graph_prediction.get("direction")
    target_types = ((graph_target,) if graph_target in ("PATH_TARGET", "MATCHED_CONTROL_TARGET")
                    else ("PATH_TARGET", "MATCHED_CONTROL_TARGET"))
    for target_type in target_types:
        targets = [claim for claim in claims
                   if claim.get("grounding_status") == "VALIDATION_TARGET"
                   and claim.get("validation_target") == target_type
                   and claim.get("direction") in (HIGHER, LOWER)
                   and (graph_direction not in (HIGHER, LOWER)
                        or claim.get("direction") == graph_direction)]
        core = [claim for claim in targets if claim.get("importance") == "CORE"]
        if len(core) == 1:
            return core[0]
        if len(core) > 1:
            raise ValueError(f"An execution specification requires CORE {target_type} exactly one prediction")
        if len(targets) == 1:
            return targets[0]
        if len(targets) > 1:
            raise ValueError(f"An execution specification requires a directional {target_type} exactly one prediction")
    raise ValueError("An execution specification requires a directional PATH_TARGET or MATCHED_CONTROL_TARGET prediction")


def _grounded_lifecycle(hypothesis: Mapping[str, Any], grounded: Mapping[str, Any], *,
                        expression_features: Sequence[str], prediction: Mapping[str, Any]
                        ) -> tuple[dict[str, Any], dict[str, str]]:
    
    source = hypothesis.get("mechanism_graph")
    grounded_graph = grounded.get("mechanism_graph")
    if source is None and grounded_graph is None:
        return {"mode": "HOLD_THROUGH"}, {}
    if source is None or grounded_graph is None:
        raise ValueError("Hypothesis and Grounding is MechanismGraph must include both")
    evidence_ids = {str(item.get("evidence_id")) for item in hypothesis.get("evidence_basis") or []}
    report = M.validate_preservation(source, grounded_graph, known_evidence_ids=evidence_ids,
                                     known_features=catalog.FEATURES)
    if report["problems"]:
        raise ValueError("MechanismGraph Preservation failed: " + "; ".join(report["problems"]))
    bindings = grounded_graph.get("catalog_bindings") or []
    bound_features = {str(item.get("catalog_feature")) for item in bindings}
    if bound_features != set(expression_features):
        raise ValueError("Grounding operational_expression and MechanismGraph binding feature differ")
    graph_prediction = grounded_graph.get("prediction") or {}
    if (graph_prediction.get("target_type") != prediction.get("validation_target")
            or graph_prediction.get("direction") != prediction.get("direction")):
        raise ValueError("MechanismGraph prediction this Grounding validation target does not match")
    lifecycle = dict((grounded_graph.get("execution") or {}).get("entry_lifecycle_policy") or {})
    return lifecycle, {
        "mechanism_graph_semantic_hash": str(report["source_semantic_hash"]),
        "grounded_mechanism_graph_hash": str(report["grounded_full_hash"]),
    }


def grounded_semantic_invariants(hypothesis: Mapping[str, Any], grounded: Mapping[str, Any]
                                 ) -> dict[str, Any]:
    
    sample_condition = SC.optional(hypothesis, "Hypothesis")
    operational = grounded.get("operational_expression")
    if not isinstance(operational, Mapping):
        raise ValueError("new Grounding The contract operational_expression requires")
    operational = _public_expression(operational)
    inferred = catalog.infer_expression_type(operational, allow_unresolved=True)
    if getattr(inferred, "value_type", inferred) != "boolean":
        raise ValueError("Grounding operational_expression must be bool Catalog DSL must be an expression")
    expression_features = sorted(_feature_tokens(operational))
    if not expression_features:
        raise ValueError("Grounding operational_expression in the Catalog feature value")

    prediction = _grounded_prediction(grounded)
    evidence_ids = {str(value) for value in prediction.get("supporting_evidence_ids") or []}
    basis = list(hypothesis.get("evidence_basis") or [])
    matching = [item for item in basis if str(item.get("evidence_id")) in evidence_ids]
    if len(matching) != 1:


        operational_claim_ids = {
            str(value) for value in grounded.get("operational_claim_ids") or []
        }
        operational_features = {
            str(claim.get("catalog_feature"))
            for claim in grounded.get("claims") or []
            if str(claim.get("claim_id")) in operational_claim_ids
            and claim.get("grounding_status") in ("GROUNDED_DIRECT", "GROUNDED_DERIVED")
            and claim.get("catalog_feature")
        }
        operational_basis = [
            item for item in basis
            if str(item.get("representative_feature")) in operational_features
        ]
        if len(operational_basis) == 1:
            family, feature = (str(operational_basis[0].get("family")),
                               str(operational_basis[0].get("representative_feature")))
        else:

            family, feature = _core_feature(hypothesis)
    else:
        family, feature = (str(matching[0].get("family")),
                           str(matching[0].get("representative_feature")))
    if feature not in catalog.FEATURES:
        raise ValueError(f"Grounding prediction core feature is Catalog is absent from: {feature}")
    if feature not in expression_features:
        raise ValueError("Grounding prediction core observation operational_expression is absent from")
    signal_claims = [claim for claim in grounded.get("claims") or []
                     if claim.get("grounding_status") == "GROUNDED_DIRECT"
                     and claim.get("catalog_feature") in expression_features
                     and claim.get("direction") in (HIGHER, LOWER)]
    directions = {str(claim["catalog_feature"]): str(claim["direction"])
                  for claim in signal_claims}
    signal_direction = directions.get(feature, str(prediction["direction"]))
    entry_states = [{"feature": name, "direction": directions.get(name)}
                    for name in expression_features]
    lifecycle, graph_provenance = _grounded_lifecycle(
        hypothesis, grounded, expression_features=expression_features, prediction=prediction)
    seconds = float(K.CANONICAL["horizon"]["primary_seconds"])
    return {
        "hypothesis_id": str(hypothesis.get("hypothesis_id")),
        "hypothesis_status": "GROUNDED_FOR_PARAMETER_SEARCH",
        "evidence_tier": "GROUNDED_PREDICTION",
        "validated_feature": feature,
        "feature_family": family,
        "canonical_feature": feature,
        "entry_features": expression_features,
        "entry_states": entry_states,
        "entry_lifecycle_policy": lifecycle,
        "operational_expression": copy.deepcopy(operational),
        "executable_sample_condition": copy.deepcopy(sample_condition),
        "operational_claim_ids": [str(value) for value in
                                    (grounded.get("operational_claim_ids") or [])],
        "prediction_target": str(prediction.get("validation_target")),
        "prediction_direction": str(prediction.get("direction")),
        "prediction_measure": prediction.get("validation_measure"),
        "prediction_reference": prediction.get("validation_reference"),
        "role": "late observable state",
        "direction": signal_direction,
        "direction_status": FIXED_BY_HYPOTHESIS,
        "side": "LONG",
        "context_required": len(expression_features) > 1,
        "rejected_context_family": None,
        "rejected_context_feature": "",
        "mechanism_identified": False,
        "unresolved_mechanism": [],
        "removed_claims": [],
        "validation_horizon": f"S{int(seconds)}",
        "validation_horizon_seconds": seconds,
        "horizon_status": EXECUTION_ASSUMPTION,
        "entry_reference": str(K.CANONICAL["entry"]["post_price"]),
        "future_execution_reference": str(K.CANONICAL["exit"]["post_price"]),
        "cost_bps": K.CANONICAL["cost"]["explicit_cost_bps"],
        **({"temporal_warmup_ticks": SC.warmup_ticks(sample_condition)}
           if sample_condition is not None else {}),
        **graph_provenance,
        "why_fixed": {
            "canonical_feature": "Grounding prediction the specified core observation. The entire composite expression operational_expression is fixed in",
            "direction": "representative observation Grounding direction. Comparison directions within the composite expression operational_expression is fixed in",
            "context_required": "Grounding AST true only with at least two observations",
            "validation_horizon": "Validation and Final Backtest uses the same canonical Backtest profile holding-time limit",
        },
    }


def build_from_grounding(hypothesis: Mapping[str, Any], grounded: Mapping[str, Any],
                         package: Mapping[str, Any],
                         config: SpecConfig = SpecConfig()) -> dict[str, Any]:
    
    target = PT.require(hypothesis, "Hypothesis")
    invariants = grounded_semantic_invariants(hypothesis, grounded)
    template = signal_template(invariants, config)


    expression_features = set(invariants.get("entry_features") or [])
    forbidden = [item for item in forbidden_features(invariants)
                 if item.get("feature") not in expression_features]
    spec: dict[str, Any] = {
        "schema": SCHEMA_VERSION,
        "created_at": now_utc(),
        "hypothesis_id": invariants["hypothesis_id"],
        "hypothesis_status": invariants["hypothesis_status"],
        "evidence_tier": invariants["evidence_tier"],
        "profit_target": target,
        "profit_target_sha256": PT.target_hash(target),
        "executable_sample_condition": copy.deepcopy(
            invariants.get("executable_sample_condition")),
        "executable_sample_condition_sha256": (
            SC.condition_hash(invariants["executable_sample_condition"])
            if invariants.get("executable_sample_condition") is not None else None),
        "semantic_invariants": invariants,
        "signal_template": template,
        "forbidden_features": forbidden,
        "decision_opportunity_policy": decision_opportunity_policy(
            {"canonical_backtest_validation": True}),
        "entry_execution_semantics": entry_execution_semantics(invariants),
        "entry_lifecycle_policy": dict(invariants["entry_lifecycle_policy"]),
        "exit_policy": exit_policy(invariants),
        "validation_semantics": {
            "horizon": invariants["validation_horizon"],
            "entry_reference": invariants["entry_reference"],
            "future_execution_reference": invariants["future_execution_reference"],
            "cost_bps": invariants["cost_bps"],
        },
        "provenance": {
            "hypothesis_hash": sha256_json(hypothesis),
            "profit_target_sha256": PT.target_hash(target),
            "grounding_hash": sha256_json(grounded),
            "catalog_hash": package.get("catalog_sha256"),
            **{key: invariants[key] for key in ("mechanism_graph_semantic_hash",
                                                "grounded_mechanism_graph_hash")
               if key in invariants},
        },
        "not_done_here": ["threshold selection", "parameter search", "Validation Backtest",
                          "Final Backtest", "terminal OOS access"],
    }
    spec["search_boundary"] = search_boundary(invariants, template, config)
    spec["specification_sha256"] = sha256_json(
        {key: value for key, value in spec.items() if key != "created_at"})[:16]
    return spec


def _direct_evidence_expression(candidate: Mapping[str, Any], config: SpecConfig) -> dict[str, Any]:
    
    states = list(candidate.get("entry_states") or [])
    if not states:
        raise ValueError("Direct Evidence candidate entry_states value")
    temporal = candidate.get("temporal_entry") or {}

    def condition(state: Mapping[str, Any], *, event: bool = False) -> dict[str, Any]:
        feature = str(state.get("feature") or "")
        direction = str(state.get("direction") or "")
        if feature not in catalog.FEATURES or direction not in COMPARATOR:
            raise ValueError(f"Direct Evidence Invalid state: {feature} {direction}")
        parameter = str(state.get("parameter") or f"{config.threshold_prefix}{feature}")
        source = dict(state.get("expression") or {"op": "primitive", "primitive_id": feature})
        metadata = {"name": parameter, "status": SEARCHABLE,
                    "threshold_source": {"kind": config.threshold_kind},
                    "meaning": "Direct Evidence Previous-day quantile threshold for the state"}
        if event:
            return {
                "op": "crossover",
                "input": source,
                "threshold": f"{catalog.UNRESOLVED_PREFIX}{parameter}",
                "direction": "above" if direction == HIGHER else "below",
                "equality": "strict",
                "_parameter": metadata,
            }
        return {
            "op": "compare",
            "input": source,
            "comparator": COMPARATOR[direction],
            "value": f"{catalog.UNRESOLVED_PREFIX}{parameter}",
            "_parameter": metadata,
        }

    operator = str(temporal.get("operator") or "")
    if not operator:
        expressions = [condition(state) for state in states]
        return expressions[0] if len(expressions) == 1 else {"op": "all", "args": expressions}
    if operator == "CROSSOVER":
        if len(states) != 1:
            raise ValueError("CROSSOVER Direct Evidence A candidate must contain one state")
        return condition(states[0], event=True)
    if operator == "DIFFERENCE":
        expressions = [condition(states[0])]
        expressions.extend(condition(state) for state in states[1:])
        return expressions[0] if len(expressions) == 1 else {"op": "all", "args": expressions}
    if operator in {"SEQUENCE", "SEQUENCE_ONCE_PER_CONTEXT_EPISODE"}:
        if len(states) != 2:
            raise ValueError("SEQUENCE Direct Evidence The candidate context and trigger requires a state")
        return {
            "op": "sequence_once" if operator == "SEQUENCE_ONCE_PER_CONTEXT_EPISODE" else "sequence",
            "setup": condition(states[0]),
            "trigger": condition(states[1], event=True),
            "min_lag": int(float(temporal.get("min_lag_seconds", 0.0))),
            "max_lag": int(float(temporal.get("max_lag_seconds", 0.0))),
            "time_basis": str(temporal.get("time_basis") or "clock"),
        }
    raise ValueError(f"Direct Evidence Invalid temporal operator: {operator}")


def direct_evidence_semantic_invariants(candidate: Mapping[str, Any],
                                         config: SpecConfig = SpecConfig()) -> dict[str, Any]:
    
    sample_condition = SC.optional(candidate, "Direct Evidence candidate")
    states = [dict(state) for state in candidate.get("entry_states") or []]
    expression = _direct_evidence_expression(candidate, config)
    primary = states[0]
    feature = str(primary["feature"])
    direction = str(primary["direction"])
    temporal = dict(candidate.get("temporal_entry") or {})
    seconds = float(K.CANONICAL["horizon"]["primary_seconds"])
    return {
        "hypothesis_id": str(candidate.get("hypothesis_id")),
        "hypothesis_status": "DIRECT_EVIDENCE_FOR_PARAMETER_SEARCH",
        "evidence_tier": "DIRECT_DISCOVERY_EVIDENCE",
        "validated_feature": feature,
        "feature_family": str(primary.get("family") or E.family_of(catalog.FEATURES[feature])),
        "canonical_feature": feature,
        "entry_features": sorted(str(state["feature"]) for state in states),
        "entry_states": states,
        "operational_expression": expression,
        "executable_sample_condition": copy.deepcopy(sample_condition),
        "role": "late observable state",
        "direction": direction,
        "direction_status": FIXED_BY_HYPOTHESIS,
        "side": "LONG",
        "context_required": len(states) > 1,
        "rejected_context_family": None,
        "rejected_context_feature": "",
        "mechanism_identified": False,
        "unresolved_mechanism": [],
        "removed_claims": [],
        "validation_horizon": f"S{int(seconds)}",
        "validation_horizon_seconds": seconds,
        "horizon_status": EXECUTION_ASSUMPTION,
        "entry_reference": str(K.CANONICAL["entry"]["post_price"]),
        "future_execution_reference": str(K.CANONICAL["exit"]["post_price"]),
        "cost_bps": K.CANONICAL["cost"]["explicit_cost_bps"],
        **({"temporal_warmup_ticks": max(
            SC.warmup_ticks(sample_condition), int(temporal.get("warmup_ticks", 0)))}
           if temporal or sample_condition is not None else {}),
        "why_fixed": {
            "canonical_feature": "Direct Evidence observed entry state. The entire composite expression operational_expression is fixed in",
            "direction": "Direct Evidence Directions of the observed states. thresholds only Search selects",
            "context_required": "True only when at least two composite states are directly observed",
            "validation_horizon": "Validation and Final Backtest uses the same canonical Backtest profile holding-time limit",
        },
    }


def build_from_direct_evidence(candidate: Mapping[str, Any], package: Mapping[str, Any],
                               config: SpecConfig = SpecConfig()) -> dict[str, Any]:
    
    target = PT.require(candidate, "Direct Evidence candidate")
    invariants = direct_evidence_semantic_invariants(candidate, config)
    template = signal_template(invariants, config)
    expression_features = set(invariants["entry_features"])
    forbidden = [item for item in forbidden_features(invariants)
                 if item.get("feature") not in expression_features]
    spec: dict[str, Any] = {
        "schema": SCHEMA_VERSION,
        "created_at": now_utc(),
        "hypothesis_id": invariants["hypothesis_id"],
        "hypothesis_status": invariants["hypothesis_status"],
        "evidence_tier": invariants["evidence_tier"],
        "profit_target": target,
        "profit_target_sha256": PT.target_hash(target),
        "executable_sample_condition": copy.deepcopy(
            invariants.get("executable_sample_condition")),
        "executable_sample_condition_sha256": (
            SC.condition_hash(invariants["executable_sample_condition"])
            if invariants.get("executable_sample_condition") is not None else None),
        "semantic_invariants": invariants,
        "signal_template": template,
        "forbidden_features": forbidden,
        "decision_opportunity_policy": decision_opportunity_policy(
            {"canonical_backtest_validation": True}),
        "entry_execution_semantics": entry_execution_semantics(invariants),
        "entry_lifecycle_policy": {"mode": str(candidate.get("entry_lifecycle_mode") or "HOLD_THROUGH")},
        "exit_policy": exit_policy(invariants),
        "validation_semantics": {
            "horizon": invariants["validation_horizon"],
            "entry_reference": invariants["entry_reference"],
            "future_execution_reference": invariants["future_execution_reference"],
            "cost_bps": invariants["cost_bps"],
        },
        "provenance": {
            "direct_evidence_candidate_hash": sha256_json(candidate),
            "profit_target_sha256": PT.target_hash(target),
            "catalog_hash": package.get("catalog_sha256"),
        },
        "not_done_here": ["threshold selection", "parameter search", "Validation Backtest",
                          "Final Backtest", "terminal OOS access"],
    }
    spec["search_boundary"] = search_boundary(invariants, template, config)
    spec["specification_sha256"] = sha256_json(
        {key: value for key, value in spec.items() if key != "created_at"})[:16]
    return spec




def parameter_table(spec: Mapping[str, Any]) -> list[dict[str, str]]:
    
    inv = spec["semantic_invariants"]
    why = inv["why_fixed"]
    composite = inv.get("operational_expression") is not None
    feature_label = ", ".join(f"`{feature}`" for feature in inv.get("entry_features") or
                              [inv["canonical_feature"]])
    rows = [
        {"item": "Grounding input AST" if composite else feature_label, "value": "use",
         "state": FIXED_BY_HYPOTHESIS, "reason": why["canonical_feature"]},
        {"item": "comparison direction·operator" if composite else f"direction {inv['direction']}",
         "value": "AST fixed in" if composite else COMPARATOR[inv["direction"]],
         "state": inv.get("direction_status", FIXED_BY_VALIDATION), "reason": why["direction"]},
        {"item": f"trading side {inv['side']}", "value": inv["side"],
         "state": FIXED_BY_HYPOTHESIS, "reason": "Direction specified by the hypothesis"},
        {"item": f"`{inv['rejected_context_feature']}` context", "value": "not used",
         "state": FORBIDDEN, "reason": why["context_required"]},
        {"item": "persistence(N ticks)", "value": "not used", "state": FORBIDDEN,
         "reason": "This hypothesis did not validate persistence"},
        {"item": f"evaluation window {inv['validation_horizon']}", "value": "retain",
         "state": inv.get("horizon_status", FIXED_BY_VALIDATION), "reason": why["validation_horizon"]},
        {"item": f"entry {inv['entry_reference']}", "value": "execute immediately",
         "state": EXECUTION_ASSUMPTION,
         "reason": "Validation results were computed on this reference"},
        {"item": "decision interval",
         "value": str(spec["decision_opportunity_policy"]["initial_binding"]),
         "state": EXECUTION_ASSUMPTION,
         "reason": spec["decision_opportunity_policy"]["why_not_searchable"]},
        {"item": "exit rules", "value": "unresolved", "state": OUT_OF_SCOPE,
         "reason": "Not determined by this stage"},
    ]
    thresholds = [{"item": f"threshold `{item['name']}`", "value": "unresolved",
                   "state": SEARCHABLE, "reason": item["meaning"]}
                  for item in spec["search_boundary"]["allowed_parameters"]]
    rows[3:3] = thresholds
    return rows


def to_markdown(spec: Mapping[str, Any], audit: Mapping[str, Any],
                environment: str = "") -> str:
    inv = spec["semantic_invariants"]
    boundary = spec["search_boundary"]
    L = [f"# execution specification — {spec['hypothesis_id']}", "",
         "The validated hypothesis **without changing its meaning** is translated into an execution contract. code-writing "
         "begins at this stage, more precisely **Prevent code and search from silently changing the hypothesis "
         "by fixing the boundaries first**types.", ""]
    if environment:
        L += [environment, "---", ""]
    L += ["## 0. The question to answer", "",
          "> Regardless of favorable parameter-search results, **how much change still preserves "
          f"{spec['hypothesis_id']} the hypothesis, and what creates a new hypothesis?**", "",
          "| item | value |", "|---|---|",
          f"| input hypothesis | `{spec['hypothesis_id']}` |",
          f"| validation state | `{spec['hypothesis_status']}` |",
          f"| evidence strength | `{spec['evidence_tier']}` |",
          f"| specification hash | `{spec['specification_sha256']}` |",
          f"| fidelity | **`{audit['fidelity_status']}`** |", "",
          "## 1. What is fixed and what remains searchable", "",
          "| item | value | state | reason |", "|---|---|---|---|"]
    for row in parameter_table(spec):
        L.append(f"| {row['item']} | {row['value']} | `{row['state']}` | {row['reason']} |")

    L += ["", "## 2. execution signal", "",
          "Do not choose thresholds here. **Declare only their positions.**", "", "```json",
          _pretty(spec["signal_template"]), "```", "",
          f"`{catalog.UNRESOLVED_PREFIX}...` The positions `contract.py` use notation already understood by the runtime. "
          "New notation in the specification risks changing meaning during implementation.", "",
          "## 3. search boundaries", "",
          "### open axes", "", "| parameter | feature | meaning |", "|---|---|---|"]
    for item in boundary["allowed_parameters"]:
        L.append(f"| `{item['name']}` | `{item['feature']}` | {item['meaning']} |")
    L += ["", "### closed axes", "", "| axis | why |", "|---|---|"]
    for item in boundary["forbidden_parameters"]:
        L.append(f"| {item['axis']} | {item['why']} |")
    L += ["", f"If closed axes produce favorable search results `{SEARCH_DISCOVERY_CANDIDATE}` to "
          "retain. Do not store them as results of this hypothesis.", "",
          "## 4. Adding it creates a different hypothesis feature", "",
          "| feature | family | why |", "|---|---|---|"]
    for item in spec["forbidden_features"]:
        L.append(f"| `{item['feature']}` | {item['family']} | {item['why']} |")

    decision = spec["decision_opportunity_policy"]
    entry = spec["entry_execution_semantics"]
    L += ["", "## 5. execution binding — Must be specified but cannot be searched", "",
          "This is the core of the specification. Entry timing and similar settings 'parameter' if left searchable, change the validated "
          "sampling rule silently.", "", "| item | value | Why it is not searchable |",
          "|---|---|---|",
          f"| decision opportunity | {decision['initial_binding']} | "
          f"{decision['why_not_searchable']} |",
          f"| entry execution | {entry['fill_model']} @ {entry['entry_reference']} | "
          f"{entry['limit_entry_note']} |", "",
          f"- validation sample: {decision['validated_sampling']}",
          f"- {decision['tick_count_warning']}",
          f"- to change: {decision['change_requires']}", "",
          "## 6. exit and evaluation window", "",
          f"`{inv['validation_horizon']}`  is  **validation evaluation window**rather than an exit rule.", "",
          f"- Still unspecified: {', '.join(spec['exit_policy']['not_yet_decided'])}",
          f"- {spec['exit_policy']['horizon_search_forbidden']}", "",
          "## 7. fidelity check", "", "| metric | value |", "|---|---|"]
    for key in ("new_feature_count", "new_relation_count", "new_mechanism_count",
                "rejected_context_reintroduced_count", "direction_change_count",
                "horizon_change_count", "unapproved_search_parameter_count"):
        L.append(f"| `{key}` | **{audit[key]}** |")
    L += ["", f"- verdict `{audit['fidelity_status']}`",
          f"- problem `{audit['problems'] or 'none'}`", ""]
    if inv["unresolved_mechanism"]:
        L += ["## 8. Still unknown", "",
              "The mechanism was not identified. Adding an arbitrary proxy for it feature to the condition "
              "do not add.", ""]
        L += [f"- {item}" for item in inv["unresolved_mechanism"]] + [""]
    L += ["## 9. Not done at this stage", ""]
    L += [f"- {item}" for item in spec["not_done_here"]] + [""]
    return "\n".join(L)


def _pretty(node: Any, indent: int = 0) -> str:
    import json
    return json.dumps({k: v for k, v in node.items() if not k.startswith("_")},
                      ensure_ascii=False, indent=1)




def run(validation_dir: Path, revision_path: Path, output: Path, *,
        config: SpecConfig = SpecConfig(), environment: str = "") -> dict[str, Any]:
    
    import pandas as pd
    from . import validation as V

    validation_dir, output = Path(validation_dir), Path(output)
    output.mkdir(parents=True, exist_ok=True)
    manifest = read_json(validation_dir / "validation_freeze_manifest.json")
    routing = read_json(validation_dir / "hypothesis_routing.json")
    revision = read_json(Path(revision_path))
    frame = pd.read_parquet(validation_dir / "mechanism_validation_results.parquet")
    results = V.results_from_frame(frame, routing["primary_split"])

    contracts = (manifest.get("validation_plan") or {}).get("target_contracts") \
        or V.TARGET_CONTRACTS
    for validation_id, row in results.items():
        row.setdefault("null_value", (contracts.get(validation_id) or {}).get("null"))

    spec = build(revision, routing, manifest, results, config)
    audit = fidelity_audit(spec, revision, results, config)
    ready = readiness(audit)
    spec["readiness"] = ready

    write_json(output / "executable_specification.json", spec)
    write_json(output / "search_boundary.json", spec["search_boundary"])
    write_json(output / "specification_audit.json", audit)
    (output / "executable_specification.md").write_text(
        to_markdown(spec, audit, environment), encoding="utf-8")
    _companions(spec, audit, output)
    return {"output": str(output), "spec": spec, "audit": audit, "readiness": ready}


def run_from_grounding(hypothesis: Mapping[str, Any], grounded: Mapping[str, Any],
                       package: Mapping[str, Any], output: Path, *,
                       config: SpecConfig = SpecConfig(), environment: str = "") -> dict[str, Any]:
    
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    write_json(output / "source_hypothesis.json", hypothesis)
    write_json(output / "source_grounding.json", grounded)
    spec = build_from_grounding(hypothesis, grounded, package, config)
    audit = fidelity_audit(spec, hypothesis, {}, config,
                           expected_direction=spec["semantic_invariants"]["direction"])
    ready = readiness(audit)
    spec["readiness"] = ready
    write_json(output / "executable_specification.json", spec)
    write_json(output / "search_boundary.json", spec["search_boundary"])
    write_json(output / "specification_audit.json", audit)
    (output / "executable_specification.md").write_text(
        to_markdown(spec, audit, environment), encoding="utf-8")
    _companions(spec, audit, output)
    return {"output": str(output), "spec": spec, "audit": audit, "readiness": ready}


def run_from_direct_evidence(candidate: Mapping[str, Any], package: Mapping[str, Any],
                             output: Path, *, config: SpecConfig = SpecConfig(),
                             environment: str = "") -> dict[str, Any]:
    
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    write_json(output / "source_direct_evidence_candidate.json", candidate)
    spec = build_from_direct_evidence(candidate, package, config)
    audit = fidelity_audit(spec, candidate, {}, config,
                           expected_direction=spec["semantic_invariants"]["direction"])
    ready = readiness(audit)
    spec["readiness"] = ready
    write_json(output / "executable_specification.json", spec)
    write_json(output / "search_boundary.json", spec["search_boundary"])
    write_json(output / "specification_audit.json", audit)
    (output / "executable_specification.md").write_text(
        to_markdown(spec, audit, environment), encoding="utf-8")
    _companions(spec, audit, output)
    return {"output": str(output), "spec": spec, "audit": audit, "readiness": ready}


def _companions(spec: Mapping[str, Any], audit: Mapping[str, Any], output: Path) -> None:
    
    import pandas as pd

    inv = spec["semantic_invariants"]
    pd.DataFrame([{"item": k, "value": v} for k, v in {
        "hypothesis": spec["hypothesis_id"],
        "validation_state": spec["hypothesis_status"],
        "evidence_strength": spec["evidence_tier"],
        "core_observation": inv["canonical_feature"],
        "family": inv["feature_family"],
        "direction": inv["direction"],
        "trading_side": inv["side"],
        "context_required": inv["context_required"],
        "mechanism_identified": inv["mechanism_identified"],
        "evaluation_window": inv["validation_horizon"],
        "entry_reference": inv["entry_reference"],
        "exit_reference": inv["future_execution_reference"],
        "open_search_axes": len(spec["search_boundary"]["allowed_parameters"]),
        "closed_search_axes": len(spec["search_boundary"]["forbidden_parameters"]),
        "fidelity": audit["fidelity_status"],
        "readiness": spec["readiness"]["readiness"],
        "specification_hash": spec["specification_sha256"],
    }.items()]).to_csv(output / "summary.csv", index=False)

    pd.DataFrame(parameter_table(spec)).to_csv(
        output / "semantic_invariants.csv", index=False)

    pd.DataFrame([{"parameter": item["name"], "state": item["status"],
                   "feature": item["feature"], "meaning": item["meaning"]}
                  for item in spec["search_boundary"]["allowed_parameters"]]
                 ).to_csv(output / "searchable_parameters.csv", index=False)

    rows = [{"kind": "search axis", "target": item["axis"], "why": item["why"]}
            for item in spec["search_boundary"]["forbidden_parameters"]]
    rows += [{"kind": "feature", "target": item["feature"], "why": item["why"]}
             for item in spec["forbidden_features"]]
    pd.DataFrame(rows).to_csv(output / "forbidden_transformations.csv", index=False)

    meaning = {
        "new_feature_count": "unvalidated feature included in the signal",
        "new_relation_count": "Added a temporal structure absent from the hypothesis",
        "new_mechanism_count": "An unidentified mechanism was replaced with an arbitrary feature substitute",
        "rejected_context_reintroduced_count": "Removed context was reintroduced",
        "direction_change_count": "Differs from the validated direction",
        "horizon_change_count": "The validation window was changed silently",
        "unapproved_search_parameter_count": "An unapproved position was opened as a search axis",
    }
    pd.DataFrame([{"metric": k, "value": audit[k], "reference": "0 required",
                   "what _ is captured": v} for k, v in meaning.items()]
                 ).to_csv(output / "audit.csv", index=False)
