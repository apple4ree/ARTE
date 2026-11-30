from __future__ import annotations

import copy
import hashlib
import json
from typing import Any, Iterable, Mapping


SCHEMA_VERSION = "mechanism_graph.v1"
OBSERVATION_STATES = ("DECISION", "PENDING")
ENTRY_STATE = "DECISION"
PENDING_STATE = "PENDING"
FILLED_STATE = "FILLED"
ENTRY_ACTION = "BID1_QUEUE"
LIFECYCLE_MODES = ("HOLD_THROUGH", "CANCEL_WHEN_ENTRY_SIGNAL_FALSE")
RELATION_TYPES = ("CONTEXT_TRIGGER", "COUPLED", "CONTEXT_INDEPENDENT")
PREDICTION_TARGETS = ("PATH_TARGET", "MATCHED_CONTROL_TARGET")
DIRECTIONS = ("HIGHER", "LOWER")


def _canonical(value: Any) -> Any:
    
    if isinstance(value, Mapping):
        return {str(key): _canonical(item) for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))}
    if isinstance(value, list):
        return [_canonical(item) for item in value]
    return value


def _hash(value: Mapping[str, Any]) -> str:
    encoded = json.dumps(_canonical(value), ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:16]


def semantic_payload(graph: Mapping[str, Any]) -> dict[str, Any]:
    
    value = copy.deepcopy(dict(graph))
    value.pop("catalog_bindings", None)
    return _canonical(value)


def semantic_hash(graph: Mapping[str, Any]) -> str:
    return _hash(semantic_payload(graph))


def full_hash(graph: Mapping[str, Any]) -> str:
    return _hash(dict(graph))


def _strings(values: Iterable[Any]) -> set[str]:
    return {str(value) for value in values if str(value)}


def validate(graph: Any, *, known_evidence_ids: Iterable[Any] = (),
             known_features: Iterable[Any] = (), require_bindings: bool = False) -> dict[str, Any]:
    
    problems: list[str] = []
    if not isinstance(graph, Mapping):
        return {"problems": ["mechanism_graph is not an object"], "semantic_hash": None,
                "full_hash": None, "observable_ids": [], "binding_count": 0}
    graph = dict(graph)
    allowed = {"schema", "observables", "relations", "execution", "prediction", "catalog_bindings"}
    extra = sorted(set(graph) - allowed)
    if extra:
        problems.append(f"mechanism_graph contains prohibited fields: {extra}")
    if graph.get("schema") != SCHEMA_VERSION:
        problems.append(f"mechanism_graph.schema is {SCHEMA_VERSION!r} is not")

    known_evidence = _strings(known_evidence_ids)
    known_feature_set = _strings(known_features)
    observables = graph.get("observables")
    if not isinstance(observables, list) or not observables:
        problems.append("mechanism_graph.observables is empty")
        observables = []
    observable_ids: set[str] = set()
    observable_by_id: dict[str, Mapping[str, Any]] = {}
    for index, item in enumerate(observables):
        label = f"observables[{index}]"
        if not isinstance(item, Mapping):
            problems.append(f"{label} is not an object")
            continue
        if extra := sorted(set(item) - {"node_id", "evidence_id", "available_at"}):
            problems.append(f"{label} contains prohibited fields: {extra}")
        node_id = str(item.get("node_id") or "")
        if not node_id:
            problems.append(f"{label}.node_id value")
        elif node_id in observable_ids:
            problems.append(f"observable node_id is duplicated: {node_id}")
        else:
            observable_ids.add(node_id)
            observable_by_id[node_id] = item
        evidence_id = str(item.get("evidence_id") or "")
        if not evidence_id:
            problems.append(f"{label}.evidence_id value")
        elif known_evidence and evidence_id not in known_evidence:
            problems.append(f"{label}.evidence_id input Evidence is absent from: {evidence_id}")
        if item.get("available_at") not in OBSERVATION_STATES:
            problems.append(f"{label}.available_at is {OBSERVATION_STATES} must be one of")

    relations = graph.get("relations")
    if not isinstance(relations, list):
        problems.append("mechanism_graph.relations is list is not")
        relations = []
    relation_ids: set[str] = set()
    for index, item in enumerate(relations):
        label = f"relations[{index}]"
        if not isinstance(item, Mapping):
            problems.append(f"{label} is not an object")
            continue
        if extra := sorted(set(item) - {"node_id", "relation", "input_ids", "available_at"}):
            problems.append(f"{label} contains prohibited fields: {extra}")
        node_id = str(item.get("node_id") or "")
        if not node_id:
            problems.append(f"{label}.node_id value")
        elif node_id in observable_ids or node_id in relation_ids:
            problems.append(f"graph node_id is duplicated: {node_id}")
        else:
            relation_ids.add(node_id)
        if item.get("relation") not in RELATION_TYPES:
            problems.append(f"{label}.relation is invalid")
        inputs = item.get("input_ids")
        if not isinstance(inputs, list) or not inputs:
            problems.append(f"{label}.input_ids is empty")
        else:
            unknown = sorted(_strings(inputs) - observable_ids)
            if unknown:
                problems.append(f"{label}.input_ids absent from observable contains: {unknown}")
        if item.get("available_at") not in OBSERVATION_STATES:
            problems.append(f"{label}.available_at is {OBSERVATION_STATES} must be one of")

    execution = graph.get("execution")
    if not isinstance(execution, Mapping):
        problems.append("mechanism_graph.execution is not an object")
        execution = {}
    elif extra := sorted(set(execution) - {"entry_state", "pending_state", "entry_action",
                                            "entry_lifecycle_policy"}):
        problems.append(f"execution contains prohibited fields: {extra}")
    if execution.get("entry_state") != ENTRY_STATE:
        problems.append(f"execution.entry_state must be {ENTRY_STATE} must be")
    if execution.get("pending_state") != PENDING_STATE:
        problems.append(f"execution.pending_state must be {PENDING_STATE} must be")
    if execution.get("entry_action") != ENTRY_ACTION:
        problems.append(f"execution.entry_action is {ENTRY_ACTION} must be")
    lifecycle = execution.get("entry_lifecycle_policy")
    if not isinstance(lifecycle, Mapping) or lifecycle.get("mode") not in LIFECYCLE_MODES:
        problems.append(f"execution.entry_lifecycle_policy.mode must be {LIFECYCLE_MODES} must be one of")
        lifecycle = {}
    elif extra := sorted(set(lifecycle) - {"mode", "pending_observable_ids"}):
        problems.append(f"entry_lifecycle_policy contains prohibited fields: {extra}")
    pending_ids = lifecycle.get("pending_observable_ids", [])
    if not isinstance(pending_ids, list):
        problems.append("entry_lifecycle_policy.pending_observable_ids is list is not")
        pending_ids = []
    unknown_pending = sorted(_strings(pending_ids) - observable_ids)
    if unknown_pending:
        problems.append(f"pending_observable_ids absent from observable contains: {unknown_pending}")
    if lifecycle.get("mode") == "HOLD_THROUGH" and pending_ids:
        problems.append("HOLD_THROUGH contains pending_observable_ids must not be present")
    if lifecycle.get("mode") == "CANCEL_WHEN_ENTRY_SIGNAL_FALSE":
        if not pending_ids:
            problems.append("CANCEL_WHEN_ENTRY_SIGNAL_FALSE contains pending_observable_ids requires")
        if set(_strings(pending_ids)) != observable_ids:
            problems.append("The current runtime recomputes the full entry signal so the cancellation policy must include all observable PENDING must declare as")
        not_pending = sorted(node_id for node_id in _strings(pending_ids)
                             if observable_by_id.get(node_id, {}).get("available_at") != PENDING_STATE)
        if not_pending:
            problems.append(f"The cancellation policy PENDING may use only states observable at: {not_pending}")

    prediction = graph.get("prediction")
    if not isinstance(prediction, Mapping):
        problems.append("mechanism_graph.prediction is not an object")
        prediction = {}
    elif extra := sorted(set(prediction) - {"input_ids", "evaluation_state", "target_type", "direction"}):
        problems.append(f"prediction contains prohibited fields: {extra}")
    prediction_inputs = prediction.get("input_ids")
    all_nodes = observable_ids | relation_ids
    if not isinstance(prediction_inputs, list) or not prediction_inputs:
        problems.append("prediction.input_ids is empty")
    elif (unknown := sorted(_strings(prediction_inputs) - all_nodes)):
        problems.append(f"prediction.input_ids absent from graph node is present: {unknown}")
    if prediction.get("evaluation_state") != FILLED_STATE:
        problems.append(f"prediction.evaluation_state must be {FILLED_STATE} must be")
    if prediction.get("target_type") not in PREDICTION_TARGETS:
        problems.append(f"prediction.target_type is {PREDICTION_TARGETS} must be one of")
    if prediction.get("direction") not in DIRECTIONS:
        problems.append(f"prediction.direction is {DIRECTIONS} must be one of")

    bindings = graph.get("catalog_bindings", [])
    if not isinstance(bindings, list):
        problems.append("mechanism_graph.catalog_bindings is list is not")
        bindings = []
    binding_ids: set[str] = set()
    for index, item in enumerate(bindings):
        label = f"catalog_bindings[{index}]"
        if not isinstance(item, Mapping):
            problems.append(f"{label} is not an object")
            continue
        if extra := sorted(set(item) - {"observable_id", "catalog_feature"}):
            problems.append(f"{label} contains prohibited fields: {extra}")
        node_id = str(item.get("observable_id") or "")
        bound_feature = str(item.get("catalog_feature") or "")
        if node_id not in observable_ids:
            problems.append(f"{label}.observable_id is graph observable is absent from: {node_id}")
        elif node_id in binding_ids:
            problems.append(f"{label}.observable_id is duplicated: {node_id}")
        else:
            binding_ids.add(node_id)
        if not bound_feature:
            problems.append(f"{label}.catalog_feature value")
        elif known_feature_set and bound_feature not in known_feature_set:
            problems.append(f"{label}.catalog_feature known feature is not: {bound_feature}")
    if require_bindings and binding_ids != observable_ids:
        problems.append("Grounding graph requires every observable of catalog binding exactly once")

    return {"problems": problems, "semantic_hash": semantic_hash(graph), "full_hash": full_hash(graph),
            "observable_ids": sorted(observable_ids), "binding_count": len(binding_ids)}


def validate_preservation(source: Any, grounded: Any, *, known_evidence_ids: Iterable[Any] = (),
                          known_features: Iterable[Any] = ()) -> dict[str, Any]:
    
    source_report = validate(source, known_evidence_ids=known_evidence_ids,
                             known_features=known_features, require_bindings=False)
    grounded_report = validate(grounded, known_evidence_ids=known_evidence_ids,
                               known_features=known_features, require_bindings=True)
    problems = [*(f"source graph: {problem}" for problem in source_report["problems"]),
                *(f"grounded graph: {problem}" for problem in grounded_report["problems"])]
    if not source_report["problems"] and not grounded_report["problems"]:
        if source_report["semantic_hash"] != grounded_report["semantic_hash"]:
            problems.append("Grounding this MechanismGraph changed the meaning")
    return {"problems": problems,
            "source_semantic_hash": source_report["semantic_hash"],
            "grounded_semantic_hash": grounded_report["semantic_hash"],
            "grounded_full_hash": grounded_report["full_hash"]}
