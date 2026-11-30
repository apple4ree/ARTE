from __future__ import annotations

import copy
import hashlib
import json
import re
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any, Mapping, Sequence

from . import (capability as C, catalog, mechanism_graph as M, profit_target as PT,
               sample_condition as SC)
from .config import now_utc, read_json, sha256_json, write_json


from .agents.runtime import (AGENT_TIMEOUT_SECONDS, MODEL, REASONING_EFFORT,
                            AgentCallError, parse_payload, run_agent)


SCHEMA_VERSION = "hypothesis_generation.v3"
PROMPT_VERSION = "v5"

GENERATED = "HYPOTHESES_GENERATED"

LEGACY_NO_HYPOTHESIS = "NO_HYPOTHESIS"
DUPLICATE_HYPOTHESIS = "DUPLICATE_HYPOTHESIS"
STATUSES = (GENERATED,)

EVIDENCE_ROLES = ("PERSISTENT_CONTEXT", "SETUP", "TRIGGER", "SUPPORTING_STATE",
                  "WEAK_OR_AMBIGUOUS")
SEQUENCE_STATUS = ("OBSERVED", "PREDICTED", "TO_BE_TESTED")
TEST_TYPES = ("MATCHED_CONTROL", "TEMPORAL_PRECEDENCE", "DOSE_RESPONSE",
              "INCREMENTAL_EFFECT", "PATH_TEST")
OBSERVABILITY = ("DIRECT", "PROXY", "WEAK_PROXY", "UNOBSERVABLE")
CONFIDENCE = ("HIGH", "MEDIUM", "LOW")


GROUNDING_ROLES = ("CORE", "SUPPORTING")
IMPLEMENTATION_REPRESENTATIONS = ("LEVEL", "PRE_ANCHOR_CHANGE", "PERSISTENCE",
                                  "SEQUENCE", "COMPOSITE")


STRUCTURES = ("COUPLED_MECHANISM", "CONTEXT_TRIGGER", "CONTEXT_INDEPENDENT",
              "SINGLE_MECHANISM")
EVIDENCE_ROLES_IN = ("PERSISTENT_CONTEXT", "SETUP_STATE", "LATE_TRIGGER",
                     "SUPPORTING_STATE", "REDUNDANT", "UNRESOLVED")
RELATION_TYPES = ("COUPLED", "CONTEXT_TRIGGER", "CONTEXT_INDEPENDENT", "SUPPORTING",
                  "REDUNDANT", "UNRELATED", "UNRESOLVED")
RELATION_STATUS = ("OBSERVED_ORDERING", "SUPPORTED_RELATION", "INDEPENDENT",
                   "TO_BE_TESTED", "REDUNDANT")
OBSERVABILITY_ROLES = ("PERSISTENT_CONTEXT", "SETUP_STATE", "LATE_TRIGGER",
                       "MECHANISM_INTERPRETATION", "SUPPORTING_STATE")



GENERATE, REVISE = "GENERATE", "REVISE"
MODES = (GENERATE, REVISE)



DATA_FIT = ("FULLY_TESTABLE", "REDUCED_FORM_TESTABLE", "DATA_BLOCKED")
CORE_OBSERVABILITY = ("SUPPORTED", "PARTIAL", "UNSUPPORTED")
MECHANISM_OBSERVABILITY = ("IDENTIFIABLE", "PROXY_ONLY", "UNRESOLVED")
PREDICTION_TESTABILITY = ("AVAILABLE", "PARTIAL", "UNAVAILABLE")
VALIDATION_FEASIBILITY = ("READY", "PARTIAL", "BLOCKED")


CHANGE_TYPES = ("KEEP", "REMOVE", "DOWNGRADE", "NARROW", "REPHRASE")
CLAIM_STATUS = ("SUPPORTED", "NOT_SUPPORTED", "CONTRADICTED", "BLOCKED_BY_CAPABILITY",
                "INCONCLUSIVE")


REVISED, NEW_DISCOVERY_REQUIRED = "HYPOTHESIS_REVISED", "NEW_DISCOVERY_REQUIRED"
REVISION_STATUSES = (REVISED, NEW_DISCOVERY_REQUIRED)
REVISED_UNVALIDATED = "REVISED_UNVALIDATED"


CONTRADICTED_STATUS = ("NOT_SUPPORTED", "CONTRADICTED")

MAX_HYPOTHESES = 3




RUBRIC_AXES = (
    ("execution_edge", "BID1 waiting·Is the observed state compatible with profit after costs"),
    ("temporal_coherence", "Does the narrative order match observed temporal evidence"),
    ("economic_edge", "Does it explain why a future executable movement remains"),
    ("falsifiability", "Can the falsifying observation actually fail"),
    ("alternative_quality", "Are there competing explanations and distinguishing observations"),
    ("observability_awareness", "proxy Are risks explicitly identified"),
)
RUBRIC_MAX_PER_AXIS = 2
RUBRIC_REFERENCE = "docs/project_portal_mockups/hybrid_site/tick-profit-hypotheses-H01-H09.ko.md"


def rubric_template(payload: Mapping[str, Any]) -> list[dict[str, Any]]:
    
    return [{"hypothesis_id": item.get("hypothesis_id"),
             "title": item.get("title"),
             "scores": {axis: None for axis, _ in RUBRIC_AXES},
             "max_per_axis": RUBRIC_MAX_PER_AXIS,
             "max_total": RUBRIC_MAX_PER_AXIS * len(RUBRIC_AXES),
             "reference": RUBRIC_REFERENCE,
             "axis_meaning": dict(RUBRIC_AXES)}
            for item in payload.get("hypotheses") or []]


@dataclass(frozen=True)
class AgentConfig:
    

    filter_evidence_by_strength: bool = False
    min_effect_strength: float = 0.10
    min_date_agreement: float = 0.80
    min_symbol_agreement: float = 0.70
    execution_state_min_effect_strength: float = 0.05
    min_usable_families: int = 2
    severe_coverage_gap: float = 0.30
    model: str = MODEL
    effort: str = REASONING_EFFORT
    max_hypotheses: int = MAX_HYPOTHESES
    tool_timeout_seconds: int = 720


    require_mechanism_graph: bool = True






def execution_temporal_evidence_items(package: Mapping[str, Any]) -> list[dict[str, Any]]:
    
    items: list[dict[str, Any]] = []
    for raw in ((package.get("execution_temporal_evidence") or {}).get("items") or []):
        if not isinstance(raw, Mapping):
            continue
        feature = str((raw.get("representative_feature") or {}).get("name") or "")
        if feature not in catalog.FEATURES or not raw.get("evidence_id"):
            continue
        spec = catalog.FEATURES[feature]
        representative = {
            **dict(raw.get("representative_feature") or {}),
            "name": feature,
            "observable_description": spec.observable_description,
            "economic_interpretation": spec.economic_interpretation,
        }
        items.append({
            **dict(raw),
            "representative_feature": representative,


            "role": "TRIGGER",
            "evidence_source": "EXECUTION_TEMPORAL_PREANCHOR",
        })
    return items


def execution_state_evidence_items(package: Mapping[str, Any]) -> list[dict[str, Any]]:
    
    items: list[dict[str, Any]] = []
    for raw in ((package.get("execution_state_evidence") or {}).get("items") or []):
        if not isinstance(raw, Mapping):
            continue
        feature = str((raw.get("representative_feature") or {}).get("name") or "")
        if feature not in catalog.FEATURES or not raw.get("evidence_id"):
            continue
        spec = catalog.FEATURES[feature]
        representative = {
            **dict(raw.get("representative_feature") or {}),
            "name": feature,
            "observable_description": spec.observable_description,
            "economic_interpretation": spec.economic_interpretation,
        }
        items.append({
            **dict(raw),
            "representative_feature": representative,
            "role": "TRIGGER",
            "evidence_source": "CANONICAL_EXECUTION_ANCHOR_STATE",
        })
    return items


def raw_path_evidence_items(package: Mapping[str, Any]) -> list[dict[str, Any]]:
    
    sources = (
        ("execution_recovery_path_evidence", "recovery_vs_persistent_adverse",
         "RAW_30S_NET_RECOVERY_PATH", "NET_RECOVERY", "PERSISTENT_ADVERSE"),
        ("execution_early_reversal_path_evidence", "early_reversal_vs_persistent_adverse",
         "RAW_30S_EARLY_REVERSAL_PATH", "EARLY_RECOVERY_LATE_REVERSAL",
         "PERSISTENT_ADVERSE"),
    )
    items: list[dict[str, Any]] = []
    for package_key, contrast_key, source, positive_label, negative_label in sources:
        for raw in ((package.get(package_key) or {}).get("items") or []):
            if not isinstance(raw, Mapping):
                continue
            feature = str((raw.get("representative_feature") or {}).get("name") or "")
            if feature not in catalog.FEATURES or not raw.get("evidence_id"):
                continue
            spec = catalog.FEATURES[feature]
            representative = {
                **dict(raw.get("representative_feature") or {}),
                "name": feature,
                "observable_description": spec.observable_description,
                "economic_interpretation": spec.economic_interpretation,
            }
            items.append({
                **dict(raw),
                "representative_feature": representative,
                "role": "TRIGGER",
                "evidence_source": source,
                "primary_contrast_key": contrast_key,
                "raw_path_positive_label": positive_label,
                "raw_path_negative_label": negative_label,
            })
    return items


def _agent_evidence_items(package: Mapping[str, Any]) -> list[dict[str, Any]]:
    
    return [*list(package.get("evidence_families", []) or []),
            *execution_state_evidence_items(package),
            *execution_temporal_evidence_items(package),
            *raw_path_evidence_items(package)]


def _primary_contrast(item: Mapping[str, Any]) -> Mapping[str, Any]:
    
    snapshot = item.get("snapshot_contrast") or {}
    key = str(item.get("primary_contrast_key") or "profit_vs_loss")
    value = snapshot.get(key) or {}
    return value if isinstance(value, Mapping) else {}


def input_audit(package: Mapping[str, Any], config: AgentConfig = AgentConfig()
                ) -> dict[str, Any]:
    
    families = _agent_evidence_items(package)
    notes: list[str] = []
    usable, rejected = [], []

    for item in families:
        contrast = _primary_contrast(item)
        strength = contrast.get("effect_strength")
        date_ratio = (item.get("date_stability") or {}).get("ratio")
        symbol_ratio = (item.get("symbol_stability") or {}).get("ratio")
        why = []
        temporal = item.get("evidence_source") == "EXECUTION_TEMPORAL_PREANCHOR"
        execution_state = item.get("evidence_source") == "CANONICAL_EXECUTION_ANCHOR_STATE"
        raw_path = str(item.get("evidence_source") or "").startswith("RAW_30S_")
        execution_labelled = temporal or execution_state or raw_path
        if config.filter_evidence_by_strength:
            minimum_effect = (config.execution_state_min_effect_strength
                              if (execution_state or raw_path) else config.min_effect_strength)
            if not isinstance(strength, (int, float)) or strength < minimum_effect:
                why.append(f"effect_strength {strength} < {minimum_effect}")



            if ((not isinstance(date_ratio, (int, float)) and not execution_labelled)
                    or (isinstance(date_ratio, (int, float))
                        and date_ratio < config.min_date_agreement)):
                why.append(f"date_agreement {date_ratio} < {config.min_date_agreement}")
            if ((not isinstance(symbol_ratio, (int, float)) and not execution_labelled)
                    or (isinstance(symbol_ratio, (int, float))
                        and symbol_ratio < config.min_symbol_agreement)):
                why.append(f"symbol_agreement {symbol_ratio} < {config.min_symbol_agreement}")
        coverage_gap = ((item.get("coverage") or {}).get("gap"))
        if (execution_labelled and isinstance(coverage_gap, (int, float))
                and coverage_gap >= config.severe_coverage_gap):
            why.append(f"coverage_gap {coverage_gap} >= {config.severe_coverage_gap}")
        (usable if not why else rejected).append(
            {"evidence_id": item.get("evidence_id"), "family": item.get("family"),
             "reasons": why})

    severe = [w for w in package.get("global_warnings", [])
              if "MISSINGNESS_CONFOUND" in str(w)
              and _worst_gap(str(w)) >= config.severe_coverage_gap]
    if severe:
        notes.append(f"Severe missingness-gap warning {len(severe)} items — Use evidence at that time only as supporting evidence")





    split = {}
    for item in families:
        if item.get("evidence_id") in set(audit_usable := {u["evidence_id"] for u in usable}):
            contrast = _primary_contrast(item)
            split.setdefault(item.get("family"), set()).add(contrast.get("direction"))
    for name in sorted(f for f, d in split.items() if len(d) > 1):
        notes.append(f"{name} Directions differ across groups within — They are different quantities "
                     f"Do not merge them into a single piece of evidence")



    for item in families:
        if item.get("evidence_id") not in audit_usable:
            continue
        snapshot = item.get("snapshot_contrast") or {}
        primary, secondary = snapshot.get("profit_vs_loss") or {}, snapshot.get("profit_vs_background") or {}
        if (primary.get("direction") and secondary.get("direction")
                and primary["direction"] != secondary["direction"]
                and (secondary.get("effect_strength") or 0) >= config.min_effect_strength):
            notes.append(f"{item.get('evidence_id')}: PROFIT-vs-LOSS and "
                         f"PROFIT-vs-BACKGROUND Directions differ — primary follow")

    return {"ok": True, "usable_evidence": [u["evidence_id"] for u in usable],
            "rejected_evidence": rejected,
            "usable_families": sorted({u["family"] for u in usable}),
            "severe_missingness_warnings": severe, "notes": notes}


def _worst_gap(warning: str) -> float:
    numbers = [float(x) for x in re.findall(r"(\d+\.\d+)", warning)]
    return max(numbers) if numbers else 0.0




def evidence_digest(package: Mapping[str, Any], audit: Mapping[str, Any]) -> dict[str, Any]:
    
    usable = set(audit.get("usable_evidence", []))
    rejected = {str(item.get("evidence_id")): list(item.get("reasons") or [])
                for item in audit.get("rejected_evidence", []) if item.get("evidence_id")}
    items = []
    omitted_pre_anchor_changes = []
    for item in _agent_evidence_items(package):
        snapshot = item.get("snapshot_contrast") or {}
        temporal = item.get("temporal_profile") or {}
        rep = item.get("representative_feature") or {}
        is_pre_anchor_change = item.get("evidence_source") == "EXECUTION_TEMPORAL_PREANCHOR"
        is_execution_state = item.get("evidence_source") == "CANONICAL_EXECUTION_ANCHOR_STATE"
        is_raw_path = str(item.get("evidence_source") or "").startswith("RAW_30S_")



        if is_pre_anchor_change and item.get("evidence_id") not in usable:
            omitted_pre_anchor_changes.append({
                "evidence_id": item.get("evidence_id"), "family": item.get("family"),
                "reasons": rejected.get(str(item.get("evidence_id")), []),
            })
            continue
        items.append({
            "evidence_id": item.get("evidence_id"),
            "family": item.get("family"),
            "tier": "PRIMARY" if item.get("evidence_id") in usable else "WEAK",
            "evidence_source": item.get("evidence_source", "PROFILE_STATE"),
            "representative_feature": rep.get("name"),
            "observable_description": rep.get("observable_description"),
            "catalog_note": rep.get("economic_interpretation"),
            "correlated_features_same_evidence": item.get("related_features", []),
            "profit_vs_loss": snapshot.get("profit_vs_loss"),
            "profit_vs_background": snapshot.get("profit_vs_background"),
            "primary_contrast": _primary_contrast(item),
            "temporal": {"relative_times_ms": temporal.get("relative_times_ms"),
                         "separation_profit_vs_loss": temporal.get("separation_profit_vs_loss"),
                         "pattern": temporal.get("pattern")},
            "role": item.get("role"), "role_reason": item.get("role_reason"),
            "separation_onset_ms": item.get("separation_onset_ms"),
            "independent_evidence": item.get("independent_evidence", True),
            "derived_from": item.get("derived_from") or None,
            "deterministic_dependency": item.get("deterministic_dependency"),
            "coverage": item.get("coverage"),
            "date_stability": item.get("date_stability"),
            "symbol_stability": item.get("symbol_stability"),
            "warnings": item.get("warnings", []),


            "pre_anchor_change": ({
                "expression": item.get("expression"),
                "observation_window": item.get("observation_window"),
                "role_constraint": "TRIGGER",
                "interpretation_boundary": (
                    "stored Profile t-lag to t change only; no post-anchor observation "
                    "or lag selection"),
            } if is_pre_anchor_change else None),
            "execution_anchor_state": ({
                "observation_window": item.get("observation_window"),
                "label_source": "canonical_execution_anchor_replay",
                "interpretation_boundary": (
                    "individual anchor replay diagnostic; not aggregate strategy PnL"),
            } if is_execution_state else None),
            "raw_path_state": ({
                "observation_window": item.get("observation_window"),
                "label_source": "canonical_execution_anchor_replay.raw_30s_diagnostic_path",
                "positive_label": item.get("raw_path_positive_label"),
                "negative_label": item.get("raw_path_negative_label"),
                "interpretation_boundary": (
                    "individual canonical queue fill's 30-second BID1 raw-path diagnostic; "
                    "not canonical exit PnL or an exit-policy target"),
            } if is_raw_path else None)})
    execution_evidence = package.get("execution_evidence")
    digest = {"outcome_definition": package.get("outcome_definition"),
              "executable_sample_condition": package.get("executable_sample_condition"),
              "executable_sample_condition_sha256": package.get(
                  "executable_sample_condition_sha256"),
              "cohort_summary": package.get("cohort_summary"),
              "evidence": items,
              "global_warnings": package.get("global_warnings", []),
              "not_provided": package.get("not_provided", []),
              "profile_compatibility": package.get("profile_compatibility", {}),
              "canonical_execution_anchor_replay": package.get(
                  "canonical_execution_anchor_replay")}
    if omitted_pre_anchor_changes:
        digest["omitted_pre_anchor_change_evidence"] = {
            "count": len(omitted_pre_anchor_changes),
            "policy": ("input audit rejected by pre-anchor change cannot support the hypothesis. "
                       "another PRIMARY level Evidence does not invalidate."),
            "items": omitted_pre_anchor_changes,
        }
    if isinstance(execution_evidence, Mapping):
        digest["execution_evidence"] = {
            key: execution_evidence.get(key)
            for key in ("state", "label_source", "source_profile_cohorts", "source_anchor_count",
                        "source_execution_label_counts", "evidence_cohort_counts",
                        "profit_rule", "loss_rule", "background_rule",
                        "interpretation_boundary")
        }


    if package.get("joint_evidence"):
        digest["evidence_relations"] = [
            {k: v for k, v in item.items()
             if k in ("joint_evidence_id", "family_a", "family_b", "relation",
                      "relation_reason", "relation_support", "role_a", "role_b",
                      "context_family", "trigger_family", "ordering_status",
                      "classification", "summary")}
            for item in package["joint_evidence"]]
        digest["joint_evidence_note"] = package.get("joint_evidence_note")
        digest["independent_evidence_families"] = package.get("independent_evidence_families")
    path_access = package.get("path_observation") or {}
    if path_access.get("anchors"):
        counts: dict[str, int] = {}
        for item in path_access["anchors"]:
            cohort = str(item.get("cohort"))
            counts[cohort] = counts.get(cohort, 0) + 1
        if package.get("price_path_context_required", True):
            digest["price_path_tool"] = {
                "tool_server": path_access.get("tool_name"),
                "horizon_key": path_access.get("horizon_key"),
                "anchors_by_cohort": dict(sorted(counts.items())),
                "policy": path_access.get("policy"),
            }
        else:
            digest["price_path_context"] = {
                "status": "UNAVAILABLE",
                "reason": "stored FeatureProfile corresponds to discovery price-path cache value",
            }
    return digest




ROLE = """\
You search for market states that could become profitable execution candidates for strategy design.
Your primary goal is a falsifiable, fee-inclusive net-profit hypothesis under the fixed BID1 queue
execution model. Economic mechanism is an optional interpretation, not an eligibility requirement.
You do not design or optimize a trading strategy.

When at least one usable Evidence item is supplied, you must emit at least one exploratory
hypothesis. Weak effect size, unstable diagnostics, missing temporal ordering, unavailable raw
paths, or an unresolved economic mechanism lower confidence and become explicit limitations;
they do not authorize an empty result. Search, not this Agent, determines profitability.

Hard rules:
- Copy the supplied `profit_target` exactly. It is the fixed result contract, not a
  strategy parameter or an observed result.
- When the Evidence supplies `executable_sample_condition`, copy it exactly. It is the
  Feature Profile's fixed sample condition and is applied before the hypothesis's
  additional observable condition.
- Separate observations from interpretations. Never state a prediction as an observation.
- Do not invent executable features. If a financial concept has no catalog observable,
  name the concept in `grounding_requirements` and leave it unresolved.
- Do not choose thresholds, quantiles, entry rules, exit rules, holding periods,
  position sizes, or any trading parameter. That belongs to a later stage. The only
  execution choice allowed in `mechanism_graph` is one already-supported pending-order
  mode: HOLD_THROUGH, or CANCEL_WHEN_ENTRY_SIGNAL_FALSE using the complete PENDING
  entry signal.
  It never changes the BID1 entry, exit, horizon, or a threshold.
- Features inside one `evidence_id` are correlated measurements of one thing.
  Never count them as separate supporting evidence.
- The Feature Profile is a discovery hint and an anchor sampler, not a causal explanation.
  Inspect raw pre-anchor episodes when the tool is available. When it is unavailable,
  construct the narrowest reduced-form candidate from the supplied Profile Evidence and
  preserve the missing path as a limitation.
- Do not combine evidence families merely because their cards exist. `SINGLE_MECHANISM`
  is allowed whenever one directly observed, non-redundant family supports a distinct
  falsifiable mechanism. Use multiple families only when their supplied relation adds a
  necessary observed part of the same path. A conjunction of feature conditions is not
  a mechanism.
- State what future execution result would show the profit hypothesis is wrong.
- A missing economic explanation is acceptable when a distinct, observable, execution-aware
  profit prediction remains. Mark it unresolved instead of inventing one.
- A reduced-form prediction is allowed when one observable condition is measurable.
  Do not turn two `CONTEXT_INDEPENDENT` or `ORDER_UNCLEAR` Profile cards into a claimed
  coupled mechanism. Keep them separate or use the strongest non-redundant item as a
  single-observable exploratory candidate.

Optional reasoning examples — use these only as a vocabulary and structure guide, not as
templates, facts, feature requirements, or trading rules. A simple observation can be
the correct final hypothesis when that is all the Evidence supports. Do not pad it into
a richer story. Conversely, when Evidence genuinely supports multiple families and their
ordering, do not compress the idea into an unrelated list of conditions.

- Simple observation: "anchor immediately before ofi_depth_5 is PROFIT higher in." This is a
  useful observed state, but by itself it does not say whether flow was persistent, was
  a reversal, coincided with a book change, or could still leave an executable move.
- Richer *possible* reading: "Selling pressure persists over a period, afterward bid depth
  recovery and ask weakening on the other side are observed, Finally, short-term price changes turn upward." This may be
  described as an earlier context followed by a later trigger only when the supplied
  Evidence relation supports that order; it does not establish causal order.
- Another possible reading: "BID1 Queued depth first declines and is then replenished, simultaneously ask
  Quote imbalance improves as opposite-side depth or concentration declines." This is not evidence of
  participant intent or hidden liquidity. Treat those as unresolved interpretations and
  state the directly observable transition separately.
- Another possible reading: "After a short decline or sustained aggressive selling, OFI and
  microprice changes jointly indicate recovery." It needs an observed temporal relation;
  simultaneous late states must remain CONTEXT_INDEPENDENT when ordering is absent.
- Another possible reading: "relative deep-book bid support and moderate spread/cost
  are already present, followed by short-term recovery event appears." The depth/spread state is a
  context or execution-relevance question, not proof that an order will fill.

The Catalog can later express supported versions of these shapes with `difference`,
`rolling_zscore`, `rolling_sum`, `persistence`, `crossover`, `sequence`, `ratio`, and
`level_aggregate`. You do not need to emit that DSL or choose its thresholds here.
Describe the economic observation and the falsifiable temporal relation precisely enough
that Grounding can preserve it. Do not mention an operator merely to sound sophisticated:
if Evidence supports only a level state, say only a level state.

Reading the numbers:
- `auc` is the probability a PROFIT anchor ranks above a LOSS anchor. It is NOT a
  model score. `direction` already states the sign; `effect_strength` is |auc - 0.5|.
- `effect_strength`, `date_stability`, and `symbol_stability` are descriptive diagnostics,
  not eligibility filters. Preserve weak or unstable values as limitations. They may support
  an exploratory, falsifiable candidate but never a claim that the relation is strong or stable.
- `separation_profit_vs_loss` is 2*(auc-0.5) at each relative time, oldest first.
  `pattern` is a deterministic label over that trajectory.
- For `PROFILE_STATE`, PROFIT vs LOSS is the PRIMARY contrast: identical eligibility,
  entry price, exit price, horizon, cost and sampling quality — only the future outcome
  differs. For an execution or raw-path Evidence item, its `primary_contrast` and the
  labels stated in `execution_anchor_state` or `raw_path_state` are authoritative;
  never relabel that item as PROFIT vs LOSS.
- PROFIT vs BACKGROUND is SECONDARY context only. Where the two disagree, trust
  PROFIT vs LOSS.

Evidence relationships have explicit meanings. They are given to you; do not invent them.

- `evidence_roles` in a hypothesis contains only the families it actually cites. The
  input map is the fixed role of each evidence family for a multi-family relation. For a
  SINGLE_MECHANISM, copy the role of its exact `EV_*` item; do not replace a persistent
  item with the shorter-lookback representative role of the same family.
- A joint relation's `context_family` or `trigger_family` describes only that pair's
  observed ordering. It never changes the role of the evidence item that supports it.

- PERSISTENT_CONTEXT describes a market condition that appears earlier and remains present.
- LATE_TRIGGER describes a later state change near the outcome anchor.
- SETUP_STATE forms after the context but before the late trigger.
- CONTEXT_TRIGGER permits a temporal description: the context is observed earlier and the
  trigger later. It does NOT permit the claim that the context causes the trigger.
- CONTEXT_INDEPENDENT means both observations may be used in one hypothesis, but their
  contributions must be described independently, never as one coupled state.
- COUPLED may only be claimed where the evidence states relation COUPLED. Do not create it.
- REDUNDANT evidence must not be counted as a separate source of support. One of the pair
  is a deterministic function of the other.
- UNRELATED pairs must not be linked inside one mechanism chain.
- UNRESOLVED relations may be used only when marked TO_BE_TESTED.

Do not turn observed ordering into causal ordering. "A separates earlier than B" is an
observation; "A causes B", "A induces B", "the effect of A operates through B" and
"B is the consequence of A" are not supported by this evidence.

Vocabulary contract. The deterministic contract rejects causal wording in every retained
field. Do not use `because of`, `because of`, `causes`, `caus`, `is a result`, `causes`,
`induces`, `consequence of`, or `operates through`. This includes an otherwise harmless
epistemic sentence such as "observations X do not show ..."; rewrite it as
"observations alone X cannot establish. therefore ...". State only observed order, a possible
interpretation, or a falsifiable prediction.

What the data environment does and does not decide:

- The research capability profile defines what you may claim to OBSERVE. It does NOT
  define which financial mechanisms you are allowed to CONSIDER.
- You may propose a mechanism that is not directly observable here — temporary liquidity
  pressure, liquidity resilience, inventory adjustment, stale quote adjustment. Label it
  as an interpretation and give at least one falsifiable prediction that can be measured
  under the stated capabilities.
- A mechanism whose core is UNAVAILABLE and which yields no distinct testable prediction
  is a poor primary hypothesis. Say so instead of dressing it up.
- Never replace an unavailable financial concept with an arbitrary available feature just
  to make the hypothesis executable. Leave the concept unresolved instead.
- Never label an UNAVAILABLE or PROXY_ONLY capability as a direct observation.
- VALIDATION_ONLY data exists but you cannot see its values. You may build a prediction
  about it. You may never state it as something you observed.
- The sample is one short period. Do not claim generality "across market regimes".
- Quote cadence differs by symbol by more than an order of magnitude, so a tick-count
  window is not the same amount of financial time in two different symbols.

Prose fields must be written in Korean. Enum values, ids and feature names stay as given.
Return one JSON object and nothing else. No markdown fence, no commentary.
"""

_SCHEMA = """\
{
  "status": "HYPOTHESES_GENERATED",
  "path_observations": [
    {"path_id": str, "cohort": "PROFIT" | "LOSS" | "BACKGROUND",
     "execution_label": optional "EXECUTED_PROFIT" | "EXECUTED_LOSS",
     "diagnostic_cohort": optional raw-path diagnostic cohort,
     "observations": [str]}
  ],
  "loss_ledger_observations": [
    {"case_id": str, "diagnostic_cohort": str, "observation": str,
     "research_question": str}
  ],
  "evidence_relation_map": [
    {"a": family, "b": family, "relation": one of %(relations)s,
     "basis_evidence": [evidence_id or joint_evidence_id], "basis_paths": [path_id], "observation": str}
  ],
  "evidence_synthesis": {
    "PERSISTENT_CONTEXT": [{"evidence_id": str, "observation": str}],
    "SETUP": [...], "TRIGGER": [...], "SUPPORTING_STATE": [...],
    "WEAK_OR_AMBIGUOUS": [...]
  },
  "hypotheses": [
    {
      "hypothesis_id": "H1",
      "title": str,
      "profit_target": %(profit_target)s,
      "executable_sample_condition": Catalog DSL object | null,
      "hypothesis_structure": one of %(structures)s,
      "evidence_roles": {family: one of %(eroles)s},
      "evidence_relations": [{"a": family, "b": family, "relation": one of %(relations)s}],
      "mechanistic_claim": str | null,
      "evidence_basis": [
        {"evidence_id": str, "family": str, "representative_feature": str,
         "observation": str, "role": one of %(roles)s}
      ],
      "expected_observable_sequence": [
        {"stage": int, "claim": str, "status": one of %(seq)s, "evidence": [evidence_id],
         "relation_status": one of %(rstatus)s}
      ],
      "mechanism_graph": {
        "schema": "mechanism_graph.v1",
        "observables": [
          {"node_id": str, "evidence_id": str,
           "available_at": "DECISION" | "PENDING"}
        ],
        "relations": [
          {"node_id": str, "relation": "CONTEXT_TRIGGER" | "COUPLED" | "CONTEXT_INDEPENDENT",
           "input_ids": [observable_node_id], "available_at": "DECISION" | "PENDING"}
        ],
        "execution": {
          "entry_state": "DECISION", "pending_state": "PENDING", "entry_action": "BID1_QUEUE",
          "entry_lifecycle_policy": {
            "mode": "HOLD_THROUGH" | "CANCEL_WHEN_ENTRY_SIGNAL_FALSE",
            "pending_observable_ids": [observable_node_id]
          }
        },
        "prediction": {"input_ids": [observable_or_relation_node_id], "evaluation_state": "FILLED",
                       "target_type": "PATH_TARGET" | "MATCHED_CONTROL_TARGET",
                       "direction": "HIGHER" | "LOWER"},
        "catalog_bindings": []
      },
      "implementation_directions": [
        {"direction_id": "D1", "title": str,
         "representation": one of %(representations)s,
         "evidence_ids": [evidence_id], "observation_focus": str,
         "expected_execution_edge": str}
      ],
      "source_of_profit": str,
      "already_priced_risk": bool,
      "mechanism_tests": [
        {"test_type": one of %(tests)s, "claim": str, "control": str,
         "expected_result": str, "required_evidence": str}
      ],
      "alternative_explanations": [
        {"explanation": str, "why_plausible": str, "discriminating_test": str}
      ],
      "observability": [
        {"concept": str, "level": one of %(obs)s, "note": str}
      ],
      "grounding_requirements": [
        {"concept": str, "role": one of %(oroles)s,
         "importance": one of %(ground)s, "observability": one of %(obs)s}
      ],
      "evidence_warnings": [str],
      "data_fit": {
        "observable_core": one of %(core)s,
        "mechanism_observability": one of %(mobs)s,
        "prediction_testability": one of %(ptest)s,
        "overall": one of %(fit)s
      },
      "capability_requirements": [
        {"concept": str, "capability": <name from the capability profile>,
         "availability": <its status in the profile>}
      ],
      "validation_feasibility": one of %(feas)s,
      "confidence": one of %(conf)s
    }
  ]
}""" % {"roles": list(EVIDENCE_ROLES),
        "seq": list(SEQUENCE_STATUS), "tests": list(TEST_TYPES),
        "obs": list(OBSERVABILITY), "conf": list(CONFIDENCE),
        "structures": list(STRUCTURES), "eroles": list(EVIDENCE_ROLES_IN),
        "relations": list(RELATION_TYPES), "rstatus": list(RELATION_STATUS),
        "oroles": list(OBSERVABILITY_ROLES), "ground": list(GROUNDING_ROLES),
        "representations": list(IMPLEMENTATION_REPRESENTATIONS),
        "core": list(CORE_OBSERVABILITY), "mobs": list(MECHANISM_OBSERVABILITY),
        "ptest": list(PREDICTION_TESTABILITY), "fit": list(DATA_FIT),
        "feas": list(VALIDATION_FEASIBILITY),
        "profit_target": json.dumps(PT.canonical_target(), ensure_ascii=False)}


def generation_prompt(digest: Mapping[str, Any], config: AgentConfig = AgentConfig(),
                      profile: Mapping[str, Any] | None = None) -> str:
    
    profile = C.research_capability_profile() if profile is None else profile
    path_tool = digest.get("price_path_tool")
    alignment = ((digest.get("profile_compatibility") or {}).get("entry_execution_alignment") or {})
    alignment_pass = "" if not alignment else f"""
PASS 0.1 — Entry-execution alignment. `profile_compatibility.entry_execution_alignment`
states whether this stored Feature Profile recorded BID1 queue fills before the discovery
oracle ASK. It is an input capability fact, not a result. When its state is
`ENTRY_QUEUE_UNOBSERVED`, do not present a PROFIT oracle path as evidence that the
canonical BID1 queue entry could have filled in time. A mechanism whose executable edge
depends on that missing fact is not defensible from this input.

{json.dumps(alignment, ensure_ascii=False, indent=1)}
"""
    execution_replay = digest.get("canonical_execution_anchor_replay")
    execution_replay_pass = "" if not execution_replay else f"""
PASS 0.15 — Canonical anchor execution replay. This is a fixed-exit, independent
canonical queue replay at every stored Feature Profile anchor. It resolves the missing
fill fact for this Discovery input, but the anchors overlap and do not share position
blocking. Therefore it is not strategy PnL, Validation, Final, OOS, or Evidence for a
new mechanism. Use it only to avoid describing an oracle price opportunity as an
executable fill. Do not cite it in `evidence_basis`, and do not make aggregate replay
PnL a prediction or a source of profit.

When a `get_price_path` response includes `canonical_execution`, it is the same
single-anchor Discovery diagnostic. You may distinguish an oracle price path from its
actual queue fill and fixed exit, but it cannot itself support a new mechanism.

{json.dumps(execution_replay, ensure_ascii=False, indent=1)}
"""
    execution_evidence = digest.get("execution_evidence")
    execution_evidence_pass = "" if not execution_evidence else f"""
PASS 0.2 — Canonical execution diagnostic. This is a separate replay of stored anchors
with the canonical BID1 queue entry and unchanged fixed exit. It does **not** replace the
stored Feature Profile's original PROFIT/LOSS cohort or the primary `EV_*` Evidence
contrast shown below. Do not describe a raw `canonical_execution` path, its aggregate,
or this diagnostic summary as Evidence for a mechanism, strategy PnL, Validation, Final,
or OOS. Its only role is distinguishing a discovery oracle opportunity from an actual
queue fill when that fact is available.

{json.dumps(execution_evidence, ensure_ascii=False, indent=1)}
"""
    execution_anchor_states = [item for item in digest.get("evidence") or []
                               if item.get("evidence_source") == "CANONICAL_EXECUTION_ANCHOR_STATE"]
    execution_state_pass = "" if not execution_anchor_states else """
PASS 0.22 — Canonical anchor execution-state Evidence. Each supplied `EVX_STATE_*`
item compares one stored `t=0` Feature Profile state between independently replayed
canonical execution PROFIT and LOSS anchors. These explicitly listed items may be cited
as direct observations, unlike the aggregate replay summary above. They come only from
original Profile BACKGROUND anchors and are not strategy PnL: never use their aggregate,
fill count, or a raw path as profitability or OOS evidence.

For one such item, write a SINGLE_MECHANISM using exactly that one family. Its observed
state and direction are fixed. Do not mix it with an
oracle `EV_*` level of the same family as if they were independent confirmation, and do
not introduce another family merely to make the mechanism sound richer.
"""
    raw_path_states = [item for item in digest.get("evidence") or []
                       if str(item.get("evidence_source") or "").startswith("RAW_30S_")]
    raw_path_pass = "" if not raw_path_states else """
PASS 0.23 — Raw 30-second path Evidence. Each supplied raw-path item compares an
independently filled Profile BACKGROUND anchor's post-entry 30-second BID1 path between
the exact `raw_path_state.positive_label` and `negative_label` shown in its item. This
is neither canonical exit PnL nor an exit-policy target. It may be cited only as a
Discovery entry-state observation. For one item, write a SINGLE_MECHANISM using exactly
that one family. Do not mix it with an oracle `EV_*`
level of the same family as independent confirmation, and do not tune an exit around
the path label.
"""
    pre_anchor_changes = [item for item in digest.get("evidence") or []
                          if item.get("evidence_source") == "EXECUTION_TEMPORAL_PREANCHOR"]
    temporal_change_pass = "" if not pre_anchor_changes else """
PASS 0.25 — Stored pre-anchor change Evidence. Each supplied `EVT_DIFFERENCE_*` item is
a directly observed change between exactly two stored Feature Profile times, `t-lag` and
`t`, before the anchor. Its expression, lag and TRIGGER role are fixed observations, not
search choices. It uses the same canonical fixed-exit Discovery labels as PASS 0.2 and
may be cited in `evidence_basis` and an OBSERVED sequence.

For one such item, write a SINGLE_MECHANISM using exactly that one evidence family.
Do not silently change its lag, treat it as a persistent context,
or combine multiple lags of the same feature as independent support. The later contract
will replay the exact supplied difference expression; you must not choose a threshold or
an alternative timing expression here.
"""
    execution_state_path_grounding = any(
        item.get("evidence_source") == "CANONICAL_EXECUTION_ANCHOR_STATE"
        for item in digest.get("evidence") or []) and str(
            ((digest.get("research_lens") or {}).get("lens_id") or "")).startswith(
                "single-execution-state:")
    raw_path_path_grounding = bool(raw_path_states) and str(
        ((digest.get("research_lens") or {}).get("lens_id") or "")).startswith(
            "single-raw-path:")
    path_pass = "" if path_tool is None else ("""
PASS 0 — Raw-path price-path observation. This lens uses original Profile `BACKGROUND`
anchors labelled by the canonical queue replay's 30-second BID1 raw path. Before emitting
a hypothesis, call the read-only `list_price_paths` and then `get_price_path` for at
least one `cohort="BACKGROUND", diagnostic_cohort=<positive_label>` path and one
`cohort="BACKGROUND", diagnostic_cohort=<negative_label>` path, using the exact labels
in the cited raw-path Evidence. Record each returned path id with `cohort="BACKGROUND"`
and its exact `diagnostic_cohort` in `path_observations`. Record only returned BID1/ASK1
facts; do not invent or alter them. These are individual Discovery diagnostics, not
strategy PnL, Validation, Final, OOS, or proof that the fixed exit captures the path.
""" if raw_path_path_grounding else """
PASS 0 — Canonical execution-state price-path observation. This lens uses original
Profile `BACKGROUND` anchors, labelled by the canonical fixed-exit anchor replay.
Before emitting a hypothesis, call the read-only `list_price_paths` and then
`get_price_path` for at least one `cohort="BACKGROUND", execution_label="EXECUTED_PROFIT"`
path and one `cohort="BACKGROUND", execution_label="EXECUTED_LOSS"` path. Record each
returned path id with `cohort="BACKGROUND"` and its exact `execution_label` in
`path_observations`. Record only returned BID1/ASK1 facts; do not invent or alter them.
The system records these MCP calls, so a generated hypothesis without both actual reads
is not valid. These are individual anchor diagnostics, not strategy PnL, Validation,
Final, or OOS. Price points and future oracle peaks remain illustrations, never evidence
for the mechanism or execution proof.
""" if execution_state_path_grounding else """
PASS 0 — Evidence-selected Discovery price-path observation. Choose the price paths that
match the Evidence you actually cite in the final hypothesis:

* If it cites any `EVX_STATE_*` canonical execution-state Evidence, first call the
  read-only `list_price_paths` and then `get_price_path` for at least one
  `cohort="BACKGROUND", execution_label="EXECUTED_PROFIT"` path and one
  `cohort="BACKGROUND", execution_label="EXECUTED_LOSS"` path. Record each returned
  path id with `cohort="BACKGROUND"` and its exact `execution_label` in
  `path_observations`.
* If it cites raw 30-second path Evidence, first call `list_price_paths` with the exact
  `diagnostic_cohort` labels from that Evidence and then read one returned BACKGROUND
  path for each of its positive and negative raw-path labels. Record each path id with
  `cohort="BACKGROUND"` and its exact `diagnostic_cohort` in `path_observations`.
* Otherwise, first call `list_price_paths` and then `get_price_path` for at least one
  allowed PROFIT path and one allowed LOSS path. Record their returned path ids and
  observed BID1/ASK1 facts in `path_observations`.

Do not mix the two path contracts. Record only returned facts; do not invent or alter
them. The system records these MCP calls, so a generated hypothesis without the reads
matching its Evidence is not valid. Price paths are individual Discovery diagnostics,
not strategy PnL, Validation, Final, OOS, or execution proof. Future peaks remain
discovery-oracle labels, never fills.
""" if (execution_anchor_states or raw_path_states) else """
PASS 0 — Discovery price-path observation. Before emitting any hypothesis, call the
read-only `list_price_paths` and then `get_price_path` for at least one allowed PROFIT
path and one allowed LOSS path. Record only the returned path ids and observed BID1/ASK1
facts in `path_observations`; do not invent or alter them. The system records those MCP
calls, so a generated hypothesis without those two actual reads is not valid. You may
read additional allowed paths when useful, but cannot select a path outside the tool
result. Future peaks remain discovery-oracle labels, never fills, validation, OOS, or
execution proof.
""")
    mechanism_probe_pass = "" if path_tool is None else """
PASS 0.05 — Pre-anchor mechanism probe. Feature Profile cards are only leads. For the
same required PROFIT/LOSS (or BACKGROUND execution/raw-path) cases from PASS 0, call
`get_pre_anchor_microstructure`. It returns only ticks at or before the anchor: BID1,
ASK1, L1/depth-10 queue, and, when available, buy/sell initiated volume. It never
returns a future price or outcome.

In `path_observations`, record only exact tool-returned pre-anchor facts as well as the
price-path facts. Use those facts to ask one narrow question: what observed pre-anchor
state could leave a BID1 fill exposed to a later reprice, and what economic actor or
liquidity process would have to be true for that to happen? Do not claim that actor was
observed. Do not use a raw field as a new executable feature, choose a threshold, or
search additional anchors for a better result. Any later executable condition still
needs Catalog grounding.

If the PROFIT/LOSS episodes do not support one coherent execution edge, do not rescue it
by joining independent Feature Profile cards. Keep one single-observable reduced-form
prediction and record the missing coherent path as a limitation.
"""
    loss_tool = digest.get("loss_ledger_tool")
    loss_pass = "" if loss_tool is None else """
PASS 0.45 — Current parent entry policy. `discovery_execution_context.prior_entry_policy`
is the earlier algorithm's last Discovery-tested entry guard set, and its listed
`refinement_round` is the exact parent ledger behind the loss tool. It tells you which
entry policy has already been tried. It is neither Evidence nor a claim that these
guards will transfer to a successor. Do not call the policy profitable, do not cite it
in `evidence_basis`, and do not merely rename its mechanism. Use it only to make the
next research question change a real part of the earlier entry logic.

PASS 0.4 — Prior-hypothesis boundary. `discovery_execution_context.prior_hypothesis`
describes the earlier mechanism whose Discovery execution ledger you are reading. Do
not restate that mechanism with new wording. A hypothesis using the same Evidence may
have a genuinely different execution edge or falsifiable prediction. When the mechanism
remains unresolved, retain the narrowest observable candidate and mark the novelty risk.

PASS 0.5 — Discovery execution-loss observation. `discovery_execution_context` is a
fixed-exit execution diagnostic for an earlier hypothesis on the same Discovery input.
Read its aggregate contrast first. Before emitting a hypothesis, call
`list_execution_cases` and then `get_execution_case` for at least one returned case. If
both `PERSISTENT_ADVERSE` and `NET_RECOVERY` cases are available, open one of each and
record both sides; one loss case alone cannot establish what distinguishes recovery.
The system records those MCP calls, so a generated successor without that concrete
comparison is not valid. In `loss_ledger_observations`, record each exact returned
`case_id`, its exact `diagnostic_cohort`, a short observation, and the one next research
question that observation motivates. This context may tell you what question the next
mechanism should answer; it is NOT Evidence for the new hypothesis. Do not cite it in
`evidence_basis`, do not turn its net/gross PnL, exit reason, or cohort into a prediction,
and do not claim it validates a new mechanism. Every retained hypothesis must still be
supported by the supplied Feature Profile Evidence and relation map.

When a returned case has `entry_signal_active_at_fill`, it says only whether the earlier
entry condition was true at that case's actual `fill_tick`; the optional
`entry_signal_persisted_until_fill` says whether it stayed true continuously from posting
through that fill. `entry_signal_active_share_until_fill` is the fraction of that same
posting-to-fill interval for which it was true. All three use only then-available data. They
can motivate one explicit next research question about an entry-order lifecycle. They are not Evidence: do not infer
participant intent, claim cancellation would help, or change this hypothesis's execution
or exit from them. A missing/null value supports no statement.
"""
    validation_feedback = digest.get("development_validation_feedback")
    validation_feedback_pass = "" if validation_feedback is None else f"""
PASS 0.55 — Development validation feedback. `development_validation_feedback` is the
earlier algorithm's fixed-exit Validation Backtest result with total net bps at or below
zero. It tells you that the parent entry mechanism did not transfer to these already-used
development dates. Its current parameter lock, entry guards, aggregate and sampled cases
may only help choose what part of the *next entry question* must materially change.

It is not Feature Profile Evidence, does not support any factual claim or prediction,
and must never appear in `evidence_basis`, `evidence_relations`, source of profit, or a
mechanism test. Do not call it independent validation or profitability. The listed dates
are now development feedback for this successor; Final Backtest has not been opened and
is not available here. Preserve the fixed canonical exit. Every retained hypothesis must
still be justified only by the supplied Feature Profile Evidence and relation map.

{json.dumps(validation_feedback, ensure_ascii=False, indent=1)}
"""
    library_pass = "" if not digest.get("historical_candidate_library") else """
PASS 0.3 — Historical candidate boundary. `historical_candidate_library` is a compact
fingerprint subset of earlier Sandbox proposals. It is not evidence and may be wrong, but
do not make a prior financial mechanism look new by changing its prose, feature threshold,
or cluster name. A later novelty audit compares the retained candidate with the complete
history. Use this fingerprint to seek a materially different mechanism, source of
executable movement, and falsifiable prediction. If the current Evidence supports only a
similar observable, retain it as a low-confidence candidate for the novelty audit.

Some records have `candidate_kind=DIRECT_EVIDENCE_CANDIDATE`. They are prior observed
entry logics, not financial mechanism claims. `reserved_direct_entry_logic_fingerprints`
lists **all** prior Direct Evidence entry contracts, including records omitted from the
compact prose subset. Do not emit a new hypothesis whose executable core is one of those
fingerprints as if it were new: different prose, thresholds, financial stories, or
falsification wording do not make a new algorithm. Generate a different testable
interpretation when supported; otherwise retain the observable candidate for the
explicit novelty audit.
"""
    lens = digest.get("research_lens")
    lens_pass = "" if lens is None else f"""
PASS 0.2 — Targeted Evidence relation. This invocation is restricted to the supplied
`research_lens`. It is not a new observation and it does not prove a mechanism.
Emit **exactly one** hypothesis. It must use exactly the listed
`families` in its `evidence_basis` and use the exact `allowed_hypothesis_structure`.
When `required_evidence_ids` is present, cite exactly those ids and no other Evidence
in `evidence_basis`; this pins a stored temporal expression rather than letting you
substitute another lag of the same feature.
For a two-family lens, include its exact `relation` in `evidence_relations`. For a
`SINGLE` lens, do not invent a relationship. Do not borrow another family to make the
story sound stronger, do not change a relation into causality, and do not escape to
another relation if this lens is weak. Emit a low-confidence reduced-form hypothesis
when the mechanism is unresolved; it may not turn the relation into causality.

Research lens:
{json.dumps(lens, ensure_ascii=False, indent=1)}
"""
    return f"""{ROLE}
# Task

Work through these passes in order, then return only the final JSON.

{path_pass}
{mechanism_probe_pass}
{alignment_pass}
{execution_replay_pass}
{execution_evidence_pass}
{execution_state_pass}
{raw_path_pass}
{temporal_change_pass}
{lens_pass}
{library_pass}
{loss_pass}
{validation_feedback_pass}
PASS 0.26 — Missingness scope. An omitted pre-anchor change item failed the input audit
for its own value/coverage only. It is not Evidence and must not be cited. Its omission
does not invalidate a different PRIMARY level Evidence item. Work from the remaining
PRIMARY Evidence and record missingness as a limitation.
PASS 1 — Evidence synthesis. Before any interpretation, sort the evidence into
  PERSISTENT_CONTEXT (differs long before the anchor), SETUP, TRIGGER (separates
  sharply near the anchor), SUPPORTING_STATE, WEAK_OR_AMBIGUOUS. Use no economic
  vocabulary yet — no "absorption", "exhaustion", "institutional", "vacuum".

PASS 1.5 — Evidence relation mapping. For a hypothesis using two or more distinct
evidence families, write `evidence_relation_map` before making a mechanism. The supplied
relation map is the maximum supported relation: copy it or downgrade it to UNRESOLVED,
never upgrade it. For a SINGLE_MECHANISM, an empty relation map is correct. A path may
illustrate a relation but may not turn coincidence into coupling or causal order.
PERSISTENT_CONTEXT means only "earlier within the observed Profile window"; it is not a
multi-day or multi-week state. In `basis_evidence`, cite the supplied
`joint_evidence_id` for a family relation, or the underlying `EV_*` evidence_id for an
individual observation. Both are valid identifiers.

PASS 2 — Profit-hypothesis construction. Start with the pre-anchor tool observations,
  then ask what observable state could leave positive fee-inclusive net PnL after the
  fixed BID1 queue fill, spread already in the fill, and explicit 23bp cost. When the
  input carries `executable_sample_condition`, that Feature Profile condition
  is already fixed and must be copied unchanged. The later executable entry is that
  condition AND the additional observable condition derived from Profile Evidence.
  An economic mechanism may explain the state, but it is optional. If it is unresolved,
  write that plainly and retain the narrower observable profit hypothesis.
  First pick a `hypothesis_structure` the relations allow:
  COUPLED_MECHANISM only where a COUPLED relation exists; CONTEXT_TRIGGER where a
  context is observed earlier than a trigger; CONTEXT_INDEPENDENT where both contribute
  independently; SINGLE_MECHANISM when one evidence suffices — do not pad with
  correlated or redundant evidence. Then prefer the shape:
  market context -> pressure/shock -> market response -> state transition -> repricing.
  Each non-SINGLE_MECHANISM hypothesis must explain every necessary evidence family.
  A SINGLE_MECHANISM must stay within exactly one directly observed, non-redundant
  family and make a distinct falsifiable execution prediction. Never add a family for decoration.

PASS 2b — Data awareness. For each hypothesis answer these before writing it:
  1. What is directly observed?
  2. At what exact point could the BID1 order fill, and what post-fill price path could
     still leave net profit after the stated cost?
  3. Is the economic interpretation observable, proxy-only, or unresolved?
  4. What distinct execution result would refute the profit hypothesis?
  5. Is that result measurable with existing or VALIDATION_ONLY data?
  6. Would the observable profit hypothesis still be meaningful if the mechanism stays unidentified?
  Record the outcome in `data_fit` and `capability_requirements`. Every capability you
  name must exist in the profile and carry the availability the profile gives it.
  `overall` is FULLY_TESTABLE only when the mechanism itself is identifiable here;
  REDUCED_FORM_TESTABLE when the mechanism is unresolved but the prediction is testable;
  DATA_BLOCKED when neither. REDUCED_FORM_TESTABLE is a normal hypothesis, not a defect.

An unresolved financial mechanism is normal at this stage. A single observable condition
must remain `REDUCED_FORM_TESTABLE`. Independent Profile cards without a tool-observed
path are not one coupled condition: keep their predictions separate or choose the
strongest non-redundant observable for the candidate.

PASS 3 — Temporal story. Use only the temporal evidence given. Write the sequence by
  role: persistent context first, later trigger after, and mark each stage's
  `relation_status`. Do not invent timing the evidence does not contain, and do not
  convert an observed ordering into a causal one. A `JEV_*` relation item belongs only
  in `evidence_relation_map`; never put it in an `expected_observable_sequence.evidence`
  list. Sequence stages cite their individual `EV_*` observations only.

PASS 4 — Execution edge and implementation directions. Fill `source_of_profit` as a
testable execution thesis: (1) returned pre-anchor state, (2) fixed BID1 queue/fill,
(3) post-fill BID1/ASK1 path, and (4) explicit 23bp cost. It is a hypothesis, not a
profit claim. An unobserved participant story is optional and must stay unresolved.
"Feature X predicts returns" alone is not enough: name the expected net path and the
failure observation.

Emit one to three `implementation_directions` for the SAME profit hypothesis. They are
alternative observation representations, not separate mechanisms or parameter searches.
Each direction names only evidence already in `evidence_basis`, a representation
(`LEVEL`, `PRE_ANCHOR_CHANGE`, `PERSISTENCE`, `SEQUENCE`, or `COMPOSITE`), and the
execution edge it is meant to test. Do not choose a lag, window, threshold, entry, exit,
or guard. Use `PRE_ANCHOR_CHANGE` only when the cited Evidence is an exact stored
pre-anchor change. Directions must differ in the observable representation, not merely
in prose. Grounding will either turn each direction into a Catalog expression or record
why that representation is unsupported.
Set `already_priced_risk` true when the observed state might already be reflected in the
quote; that risk requires a later comparison but does not block code generation.

PASS 4.5 — Distinguishing prediction. Check that the hypothesis makes a prediction
that differs from a simpler baseline explanation such as unconditional short-horizon
momentum or a general market-state effect. This is not a claim of academic novelty;
state the concrete matched comparison that would distinguish the two.

PASS 5 — Falsification. At least one MATCHED_CONTROL (or equivalent) test and at
  least one alternative explanation with a discriminating test are required for every
  hypothesis. A CONTEXT_TRIGGER structure additionally requires a TEMPORAL_PRECEDENCE
  test; prefer a context-present/trigger-absent control and a trigger-present/context-
  absent control. For CONTEXT_INDEPENDENT with ORDER_UNCLEAR, do not invent a temporal
  order merely to fill this slot: use INCREMENTAL_EFFECT or PATH_TEST to test each
  independent contribution instead. At least one alternative must consider that the
  context is merely an incidental regime, or that both are consequences of an
  unobserved third condition.

PASS 5.5 — MechanismGraph. For every retained hypothesis emit the exact graph in the
output schema. Every observable must cite one item already in `evidence_basis`. Use
`available_at="PENDING"` only if the same observable is readable while the BID1 order waits. For
`CANCEL_WHEN_ENTRY_SIGNAL_FALSE`, every graph observable must be PENDING because the
current runtime recomputes the complete entry signal. The graph always
uses `BID1_QUEUE`; do not invent order, exit, hold, or sizing rules. A cancellation
mode must name the PENDING observable(s) that are checked, and HOLD_THROUGH must leave
that list empty. `prediction` is evaluated only after FILLED and cannot be an input to
entry or cancellation.

PASS 6 — Emit {1 if lens is not None else '1 to ' + str(config.max_hypotheses)} hypotheses.
Do not pad to {config.max_hypotheses}. Multiple hypotheses must differ in observed
Evidence relation, execution edge, or financial interpretation, not in parameter
strength. Weak, contradictory, unstable, or mechanism-unresolved Evidence still produces
the narrowest measurable reduced-form candidate. Record every weakness in
`evidence_warnings`, set confidence accordingly, and leave profitability to Search.

# Output schema

{_SCHEMA}

# Research capability profile

What this environment can and cannot observe. Values of VALIDATION_ONLY data are not
shown to you and must not be treated as observed.

{json.dumps(profile, ensure_ascii=False, indent=1)}

# Evidence

{json.dumps(digest, ensure_ascii=False, indent=1)}
"""


def audit_prompt(digest: Mapping[str, Any], drafts: Mapping[str, Any],
                 profile: Mapping[str, Any] | None = None) -> str:
    
    profile = C.research_capability_profile() if profile is None else profile
    return f"""{ROLE}
# Task

You wrote the draft below. Now audit it against the evidence. You are the same role,
not a judge: your job is to keep at least one exploratory candidate while narrowing
every claim to what the Evidence carries. Do not add a richer mechanism. If the draft
is empty, create one minimal `REDUCED_FORM_TESTABLE` candidate from the strongest
non-redundant Evidence item and mark its limitations and `LOW` confidence.

Check every hypothesis for:
- unsupported claims — a claim with no evidence carrying it
- feature hallucination — a feature name not present in the evidence
- redundant evidence counting — features inside one evidence_id treated as separate support
- temporal invention — timing the evidence does not contain
- missing or weak execution edge — does it address post-fill net outcome and cost?
- weak falsifiability — is there a test that could actually fail?
- implementation leakage — thresholds, quantiles, entry/exit rules, sizing, PnL
- context confused with cause — did the draft turn an observed ordering into causality?
- independent late triggers merged into one coupled state
- redundant evidence counted twice as separate support
- an UNRESOLVED or UNRELATED relation stated as an observed fact
- a capability named with an availability the profile does not give it
- an UNAVAILABLE or PROXY_ONLY concept described as a direct observation
- VALIDATION_ONLY data described as something already observed
- an unavailable financial concept quietly swapped for an available feature
- a generality claim the 6-week single-period sample cannot carry
- a `path_observations` entry without a path_id from the draft, or a future oracle
  price path described as a fill, validation result, OOS result, or execution proof
- a `path_observations` entry that is an exact, tool-returned BID1/ASK1 or pre-anchor
  raw microstructure observation from the draft: retain it verbatim when it is valid. It records what the generation
  Agent actually inspected; audit the hypothesis claims around it, not the observation
  itself.
- a `loss_ledger_observations` entry that is an exact, tool-returned Discovery diagnostic
  from the draft: retain it verbatim when it is valid. It records the prior failure and
  the next research question, never Evidence or proof for the new mechanism.
- an `evidence_relation_map` relation upgraded beyond the supplied evidence relation
- an `evidence_roles` entry that differs from the exact cited `EV_*` role in a
  SINGLE_MECHANISM, or from the supplied family role in a multi-family relation; a joint
  relation's context/trigger label is not permission to change that role
- a Discovery execution-loss diagnostic cited as new Evidence, a prediction, Validation,
  Final result, or direct support for the new mechanism

For each draft hypothesis decide RETAIN, REVISE or DROP. REVISE means narrow the claim
to what the evidence carries — never broaden it. Do not drop the last candidate: revise
it to the smallest measurable profit prediction. Return `HYPOTHESES_GENERATED` with at
least one hypothesis.

# Output schema

Same schema as the draft, plus a top-level "verdicts" array:

"verdicts": [{{"hypothesis_id": str, "verdict": "RETAIN"|"REVISE"|"DROP",
               "reasons": [str]}}]

{_SCHEMA}

# Research capability profile

{json.dumps(profile, ensure_ascii=False, indent=1)}

# Evidence

{json.dumps(digest, ensure_ascii=False, indent=1)}

# Draft to audit

{json.dumps(drafts, ensure_ascii=False, indent=1)}
"""


def contract_repair_prompt(digest: Mapping[str, Any], payload: Mapping[str, Any],
                           problems: Sequence[str],
                           profile: Mapping[str, Any] | None = None) -> str:
    
    profile = C.research_capability_profile() if profile is None else profile
    return f"""{ROLE}
# Task

Repair the payload so it satisfies every listed problem and the exact canonical schema below.
Return `HYPOTHESES_GENERATED` with at least one evidence-bounded exploratory hypothesis.
Use only enum values shown in the schema. Do not rename fields or invent a new structure.
Do not add a feature, threshold, relation, path observation, or result not present in Evidence.
When `price_path_tool` is absent from Evidence, `path_observations` must be an empty array.
Weak Evidence remains a LOW-confidence `REDUCED_FORM_TESTABLE` candidate; Search later decides
profitability. Preserve valid draft meaning and make the smallest structural repair.

# Problems

{json.dumps(list(problems), ensure_ascii=False, indent=1)}

# Canonical output schema

{_SCHEMA}

# Research capability profile

{json.dumps(profile, ensure_ascii=False, indent=1)}

# Evidence

{json.dumps(digest, ensure_ascii=False, indent=1)}

# Payload to repair

{json.dumps(payload, ensure_ascii=False, indent=1)}
"""


def apply_fixed_contracts(payload: Mapping[str, Any], package: Mapping[str, Any], *,
                          path_observations_available: bool = True) -> dict[str, Any]:
    
    result = copy.deepcopy(dict(payload))
    if not path_observations_available:
        result["path_observations"] = []
    sample_condition = package.get("executable_sample_condition")
    for hypothesis in result.get("hypotheses") or []:
        if not isinstance(hypothesis, dict):
            continue
        hypothesis["profit_target"] = PT.canonical_target()
        hypothesis["executable_sample_condition"] = copy.deepcopy(sample_condition)
        graph = hypothesis.get("mechanism_graph")
        if not isinstance(graph, dict):
            continue
        execution = dict(graph.get("execution") or {})
        execution.update({"entry_state": "DECISION", "pending_state": "PENDING",
                          "entry_action": "BID1_QUEUE"})
        graph["execution"] = execution
    return result


def novelty_prompt(prior_hypotheses: Sequence[Mapping[str, Any]], candidate_payload: Mapping[str, Any]) -> str:
    
    return f"""You compare a prior financial hypothesis with proposed successors.

Return one JSON object only:
{{"status":"RETAIN"|"DUPLICATE_HYPOTHESIS", "decisions":[{{"hypothesis_id":str,
"status":"RETAIN"|"DUPLICATE_HYPOTHESIS", "reason":str}}]}}

Mark DUPLICATE_HYPOTHESIS when a proposal merely rephrases the same financial mechanism,
source of profit, and falsification logic. Some historical records are
DIRECT_EVIDENCE_CANDIDATE: they reserve an existing `entry_logic_fingerprint` but make no
mechanism claim. Do not mark a proposal duplicate solely because it uses the same direct
logic; do mark it duplicate if it only supplies new prose or a threshold change for that
logic without a materially different source of profit and distinguishing test. Shared
features alone do not make two ideas duplicates; retain one only when its financial cause,
why executable movement remains, and a test that could distinguish it are materially
different. Do not create, revise, or score any hypothesis. The earlier execution diagnostic
is not Evidence for either side.

# Historical hypotheses
{json.dumps(list(prior_hypotheses), ensure_ascii=False, indent=1)}

# Proposed hypotheses
{json.dumps(candidate_payload, ensure_ascii=False, indent=1)}
"""


def validate_novelty(value: Mapping[str, Any], payload: Mapping[str, Any]) -> dict[str, Any]:
    
    allowed = {str(item.get("hypothesis_id")) for item in payload.get("hypotheses") or []}
    decisions = list(value.get("decisions") or [])
    by_id = {str(item.get("hypothesis_id")): item for item in decisions if isinstance(item, Mapping)}
    missing = sorted(allowed - set(by_id))
    unknown = sorted(set(by_id) - allowed)
    if missing or unknown:
        raise ValueError(f"Novelty audit The hypothesis scope differs: missing={missing}, unknown={unknown}")
    statuses = {str(item.get("status")) for item in by_id.values()}
    if not statuses <= {"RETAIN", DUPLICATE_HYPOTHESIS}:
        raise ValueError("Novelty audit status differ")
    state = DUPLICATE_HYPOTHESIS if statuses == {DUPLICATE_HYPOTHESIS} else "RETAIN"
    return {"status": state, "decisions": [dict(by_id[identifier]) for identifier in sorted(allowed)]}













FORBIDDEN = (
    (re.compile(r"\bq\d{1,2}\b", re.I), "quantile cutoff"),
    (re.compile(r"[<>]=?\s*[-+]?\d"), "threshold comparison"),
    (re.compile(r"(?:buy|sell|enter|exit|buy|sell|entry|exit)\s*(?:when|if|at|if|when|do)", re.I),
     "entry·exit rules"),
    (re.compile(r"\b(stop[- ]?loss|take[- ]?profit|position siz|stop loss|take profit)", re.I), "execution rule"),
    (re.compile(r"\b\d{1,3}(?:th|st|nd|rd)\s+percentile\b|\bpercentile\s*\d", re.I), "quantile"),
)





CAUSAL_WORDS = re.compile(
    r"(causes?\b|induces?\b|caused by|consequence of|operates? through|"
    r"because of |because of|causes|causes|induces|induces|is a result of|because)", re.I)


DISCLAIMER = re.compile(
    r"(claim(?: is | )? ?does not|does not state|does not|not(?:types|and|and|while)|absent|do(?:es)? not (?:claim|assert|imply)|"
    r"is not (?:claimed|asserted|implied)|no claim)")



HYPOTHETICAL_INTERPRETATION = re.compile(
    r"(possible interpretation|financial interpretation|possibility(?: is |this)?|may be|may be and|may be|possible interpretation)", re.I)


def _asserted(text: str, match: re.Match[str]) -> bool:
    
    start = max(text.rfind(".", 0, match.start()), text.rfind("types ", 0, match.start())) + 1
    end = text.find(".", match.end())
    sentence = text[start: end if end != -1 else len(text)]
    return not (DISCLAIMER.search(sentence) or HYPOTHETICAL_INTERPRETATION.search(sentence))



COUPLING_WORDS = re.compile(
    r"(coupled state|joint (?:latent )?state|one (?:single )?latent state|"
    r"combined state|one state|single latent state|one latent state|joint state)", re.I)

RESULT_WORDS = re.compile(
    r"\b(sharpe|pnl|p&l|backtest|out[- ]of[- ]sample|oos|backtest|return curve)", re.I)


_TOKEN = re.compile(r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b")
_ALLOWED_TOKENS = frozenset({
    "evidence_id", "profit_vs_loss", "profit_vs_background", "loss_vs_background",
    "source_of_profit", "already_priced_risk", "mechanism_tests", "effect_strength",
    "date_stability", "symbol_stability", "grounding_requirements", "time_basis",
    "relative_times_ms", "separation_profit_vs_loss", "observable_description",
    "expected_observable_sequence", "evidence_basis", "mechanistic_claim",
    "alternative_explanations", "evidence_warnings", "hypothesis_id",
    "implementation_directions", "direction_id", "evidence_ids", "observation_focus",
    "expected_execution_edge", "pre_anchor_change",
    "matched_control", "temporal_precedence", "dose_response", "incremental_effect",
    "path_test", "to_be_tested", "cohort_summary",
})


def _combinations(items: Sequence[str]) -> list[tuple[str, str]]:
    return [(items[i], items[j]) for i in range(len(items)) for j in range(i + 1, len(items))]


def _strings(node: Any) -> list[str]:
    if isinstance(node, str):
        return [node]
    if isinstance(node, Mapping):
        return [s for v in node.values() for s in _strings(v)]
    if isinstance(node, (list, tuple)):
        return [s for v in node for s in _strings(v)]
    return []




def _environment_vocabulary() -> set[str]:
    return set(C.CAPABILITIES) | {status.lower() for status in C.STATUSES}


def _package_vocabulary(package: Mapping[str, Any]) -> set[str]:
    
    words = set(_ALLOWED_TOKENS) | _environment_vocabulary()
    for text in _strings({k: v for k, v in package.items()
                          if k in ("not_provided", "outcome_definition", "cohort_summary",
                                   "global_warnings", "joint_evidence_note")}):
        words |= set(_TOKEN.findall(text))
    words |= {str(k).lower() for k in (package.get("cohort_summary") or {})}
    words |= {"near_miss", "mechanism_failure", "context_failure", "legacy_time_baseline"}
    return words



def _derive_fit(mechanism: str, prediction: str) -> str:
    if prediction == "UNAVAILABLE":
        return "DATA_BLOCKED"
    if mechanism == "IDENTIFIABLE":
        return "FULLY_TESTABLE"
    return "REDUCED_FORM_TESTABLE"


def data_fit_checks(hypotheses: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    
    capability_problems: list[dict[str, Any]] = []
    as_direct: list[dict[str, Any]] = []
    leakage: list[dict[str, Any]] = []
    fit_problems: list[dict[str, Any]] = []

    for item in hypotheses:
        tag = str(item.get("hypothesis_id"))
        requirements = item.get("capability_requirements") or []
        for message in C.validate_requirements(requirements):
            capability_problems.append({"hypothesis_id": tag, "problem": message})



        levels = {str(o.get("concept")): str(o.get("level"))
                  for o in item.get("observability") or [] if isinstance(o, Mapping)}
        levels.update({str(g.get("concept")): str(g.get("observability"))
                       for g in item.get("grounding_requirements") or []
                       if isinstance(g, Mapping)})
        for requirement in requirements:
            if not isinstance(requirement, Mapping):
                capability_problems.append({"hypothesis_id": tag,
                                            "problem": f"capability The request is not an object: "
                                                       f"{requirement!r}"})
                continue
            concept = str(requirement.get("concept"))
            actual = C.lookup(str(requirement.get("capability")))
            level = levels.get(concept)
            if level != "DIRECT":
                continue
            if actual in (C.UNAVAILABLE, C.PROXY_ONLY):
                as_direct.append({"hypothesis_id": tag, "concept": concept,
                                  "capability_status": actual, "claimed_level": level})
            elif actual == C.VALIDATION_ONLY:
                leakage.append({"hypothesis_id": tag, "concept": concept,
                                "why": "Unopened future data were labeled as direct observations"})


        future = {str(r.get("concept")) for r in requirements
                  if C.lookup(str(r.get("capability"))) == C.VALIDATION_ONLY}
        for stage in item.get("expected_observable_sequence") or []:
            if stage.get("status") != "OBSERVED":
                continue
            claim = str(stage.get("claim", ""))
            hit = [c for c in future if c and c in claim]
            if hit:
                leakage.append({"hypothesis_id": tag, "stage": stage.get("stage"),
                                "concept": hit[0],
                                "why": "VALIDATION_ONLY which is OBSERVED was labeled as"})

        fit = item.get("data_fit") or {}
        if not isinstance(fit, Mapping):
            fit_problems.append({"hypothesis_id": tag, "problem": "data_fit is not an object"})
            continue
        if not fit:
            fit_problems.append({"hypothesis_id": tag, "problem": "data_fit is missing"})
            continue
        axes = {"observable_core": CORE_OBSERVABILITY,
                "mechanism_observability": MECHANISM_OBSERVABILITY,
                "prediction_testability": PREDICTION_TESTABILITY,
                "overall": DATA_FIT}
        for key, allowed in axes.items():
            if fit.get(key) not in allowed:
                fit_problems.append({"hypothesis_id": tag,
                                     "problem": f"data_fit.{key} is {allowed} out of bounds: "
                                                f"{fit.get(key)!r}"})
        derived = _derive_fit(str(fit.get("mechanism_observability")),
                              str(fit.get("prediction_testability")))
        if fit.get("overall") in DATA_FIT and fit.get("overall") != derived:
            fit_problems.append({"hypothesis_id": tag,
                                 "problem": f"data_fit.overall this {fit.get('overall')} although "
                                            f"Values derived from two axes {derived} types"})
        if item.get("validation_feasibility") not in VALIDATION_FEASIBILITY:
            fit_problems.append({"hypothesis_id": tag,
                                 "problem": f"validation_feasibility is "
                                            f"{VALIDATION_FEASIBILITY} out of bounds: "
                                            f"{item.get('validation_feasibility')!r}"})

    return {"capability_violation_count": len(capability_problems),
            "capability_violations": capability_problems,
            "unobservable_as_direct_count": len(as_direct),
            "unobservable_as_direct": as_direct,
            "validation_only_leakage_count": len(leakage),
            "validation_only_leakage": leakage,
            "data_fit_problem_count": len(fit_problems),
            "data_fit_problems": fit_problems,
            "data_fit_distribution": _counts(
                [str((h.get("data_fit") or {}).get("overall")) for h in hypotheses])}


def _counts(values: Sequence[str]) -> dict[str, int]:
    out: dict[str, int] = {}
    for value in values:
        out[value] = out.get(value, 0) + 1
    return dict(sorted(out.items()))


def uses_execution_state_evidence(payload: Mapping[str, Any],
                                  package: Mapping[str, Any]) -> bool:
    
    execution_state_ids = {
        str(item.get("evidence_id"))
        for item in execution_state_evidence_items(package)
    }
    return any(
        str(basis.get("evidence_id")) in execution_state_ids
        for hypothesis in payload.get("hypotheses") or [] if isinstance(hypothesis, Mapping)
        for basis in (hypothesis.get("evidence_basis") or []) if isinstance(basis, Mapping))


def raw_path_labels_used(payload: Mapping[str, Any], package: Mapping[str, Any]) -> set[str]:
    
    cited = {
        str(basis.get("evidence_id"))
        for hypothesis in payload.get("hypotheses") or [] if isinstance(hypothesis, Mapping)
        for basis in (hypothesis.get("evidence_basis") or []) if isinstance(basis, Mapping)
    }
    labels: set[str] = set()
    for item in raw_path_evidence_items(package):
        if str(item.get("evidence_id")) in cited:
            labels.add(str(item.get("raw_path_positive_label")))
            labels.add(str(item.get("raw_path_negative_label")))
    return {label for label in labels if label}


def uses_raw_path_evidence(payload: Mapping[str, Any], package: Mapping[str, Any]) -> bool:
    return bool(raw_path_labels_used(payload, package))


def validate_output(payload: Mapping[str, Any], package: Mapping[str, Any],
                    config: AgentConfig = AgentConfig(), *,
                    path_observations_available: bool | None = None) -> dict[str, Any]:
    
    problems: list[str] = []
    evidence_items = _agent_evidence_items(package)
    known = {item.get("evidence_id") for item in evidence_items}
    known_features = {item.get("representative_feature", {}).get("name")
                      for item in evidence_items}
    known_features |= {f for item in evidence_items
                       for f in item.get("related_features", [])}
    vocabulary = _package_vocabulary(package)

    status = payload.get("status")
    if status not in STATUSES:
        problems.append(f"status is {STATUSES} are not an allowed option: {status!r}")
    hypotheses = payload.get("hypotheses") or []
    if status == GENERATED and not hypotheses:
        problems.append("HYPOTHESES_GENERATED but no hypothesis is present")
    if len(hypotheses) > config.max_hypotheses:
        problems.append(f"hypotheses {len(hypotheses)} count. maximum {config.max_hypotheses} items")



    path_source = package.get("path_observation") or {}
    allowed_paths = {
        f"{item.get('anchor_id')}:{path_source.get('horizon_key')}"
        for item in path_source.get("anchors") or []
    }
    path_observations = payload.get("path_observations") or []
    raw_path_labels = raw_path_labels_used(payload, package)
    uses_raw_path = bool(raw_path_labels)
    uses_execution_state = uses_execution_state_evidence(payload, package)
    observed_path_ids: set[str] = set()
    path_observation_problems: list[str] = []
    for item in path_observations:
        if not isinstance(item, Mapping):
            path_observation_problems.append("path_observations The item is not an object")
            continue
        path = str(item.get("path_id"))
        if path not in allowed_paths:
            path_observation_problems.append(f"not allowed path_id '{path}'")
        else:
            observed_path_ids.add(path)
        if item.get("cohort") not in {"PROFIT", "LOSS", "BACKGROUND"}:
            path_observation_problems.append(f"path {path}: unknown cohort")
        if uses_raw_path:
            diagnostic = str(item.get("diagnostic_cohort") or "")
            if item.get("cohort") != "BACKGROUND":
                path_observation_problems.append(
                    f"path {path}: raw-path Evidence must be BACKGROUND anchor Use only these paths")
            if diagnostic not in raw_path_labels:
                path_observation_problems.append(
                    f"path {path}: raw-path diagnostic_cohort is missing or its citation Evidence does not match")
        elif uses_execution_state:
            label = str(item.get("execution_label") or "")
            if item.get("cohort") != "BACKGROUND":
                path_observation_problems.append(
                    f"path {path}: execution-state Evidence must be BACKGROUND anchor Use only these paths")
            if label not in {"EXECUTED_PROFIT", "EXECUTED_LOSS"}:
                path_observation_problems.append(
                    f"path {path}: execution-state path execution_label is missing")
        if not item.get("observations"):
            path_observation_problems.append(f"path {path}: contains no observed facts")
    path_observations_required = (package.get("price_path_context_required", True)
                                  if path_observations_available is None
                                  else path_observations_available)
    if allowed_paths and path_observations_required and status == GENERATED:
        if uses_raw_path:
            seen_raw_labels = {str(item.get("diagnostic_cohort") or "")
                               for item in path_observations if isinstance(item, Mapping)}
            for label in sorted(raw_path_labels - seen_raw_labels):
                path_observation_problems.append(f"{label} raw-path The price path was not observed")
        elif uses_execution_state:
            seen_execution_labels = {str(item.get("execution_label"))
                                     for item in path_observations if isinstance(item, Mapping)}
            for label in ("EXECUTED_PROFIT", "EXECUTED_LOSS"):
                if label not in seen_execution_labels:
                    path_observation_problems.append(f"{label} The price path was not observed")
        else:
            seen_cohorts = {str(item.get("cohort")) for item in path_observations
                            if isinstance(item, Mapping)}
            for cohort in ("PROFIT", "LOSS"):
                if cohort not in seen_cohorts:
                    path_observation_problems.append(f"{cohort} The price path was not observed")
        hypothesis_family_counts = {
            len({str(b.get("family")) for b in (hypothesis.get("evidence_basis") or [])})
            for hypothesis in hypotheses if isinstance(hypothesis, Mapping)
        }
        if any(count >= 2 for count in hypothesis_family_counts) and not payload.get("evidence_relation_map"):
            path_observation_problems.append("After inspecting the price path Evidence No relation map was written")

    relation_source = {
        tuple(sorted((str(item.get("family_a")), str(item.get("family_b"))))):
        str(item.get("relation"))
        for item in package.get("joint_evidence", []) or []
    }



    known_relation_evidence = known | {
        str(item.get("joint_evidence_id"))
        for item in package.get("joint_evidence", []) or []
    }
    relation_map_problems: list[str] = []
    for item in payload.get("evidence_relation_map") or []:
        if not isinstance(item, Mapping):
            relation_map_problems.append("evidence_relation_map The item is not an object")
            continue
        pair = tuple(sorted((str(item.get("a")), str(item.get("b")))))
        source_relation = relation_source.get(pair)
        relation = str(item.get("relation"))
        if source_relation is None:
            relation_map_problems.append(f"No supporting relation-map evidence family pair {pair}")
        elif relation not in (source_relation, "UNRESOLVED"):
            relation_map_problems.append(
                f"{pair} relation {relation} was promoted to (support {source_relation})")
        for path in item.get("basis_paths") or []:
            if str(path) not in observed_path_ids:
                relation_map_problems.append(f"{pair}: unobserved path_id '{path}'was cited")
        for evidence_id in item.get("basis_evidence") or []:
            if str(evidence_id) not in known_relation_evidence:
                relation_map_problems.append(f"{pair}: missing evidence_id '{evidence_id}'")
    problems.extend(path_observation_problems)
    problems.extend(relation_map_problems)

    required = ("hypothesis_id", "title", "profit_target", "evidence_basis",
                "expected_observable_sequence", "source_of_profit", "mechanism_tests",
                "alternative_explanations", "observability", "grounding_requirements",
                "implementation_directions", "confidence")
    unknown_features: set[str] = set()
    invalid_refs: set[str] = set()
    result_mentions: list[dict[str, str]] = []
    mechanism_graph_problem_count = 0

    for index, item in enumerate(hypotheses):
        tag = f"hypotheses[{index}]"
        for field in required:
            if not item.get(field):
                problems.append(f"{tag}: required item '{field}' is empty")
        target_validation = PT.validate(item.get("profit_target"))
        problems.extend(f"{tag}: {problem}" for problem in target_validation["problems"])
        expected_sample_condition = package.get("executable_sample_condition")
        actual_sample_condition = item.get("executable_sample_condition")
        if expected_sample_condition is not None:
            sample_validation = SC.validate(actual_sample_condition)
            problems.extend(f"{tag}: {problem}" for problem in sample_validation["problems"])
            if actual_sample_condition != expected_sample_condition:
                problems.append(
                    f"{tag}: executable_sample_condition this Feature Profile differs from the condition")
        elif actual_sample_condition is not None:
            problems.append(f"{tag}: Feature Profile absent from executable_sample_condition was created")

        basis = item.get("evidence_basis") or []
        families = {str(b.get("family")) for b in basis}
        structure = item.get("hypothesis_structure")
        groups = {str(b.get("evidence_id")) for b in basis}
        if structure == "SINGLE_MECHANISM" and len(families) != 1:
            problems.append(f"{tag}: SINGLE_MECHANISM although evidence family is {len(families)} count")
        elif structure != "SINGLE_MECHANISM" and len(families) < 2:
            problems.append(f"{tag}: evidence family is {len(families)} count. minimum 2 items")
        for ref in groups:
            if ref not in known:
                invalid_refs.add(ref)
                problems.append(f"{tag}: missing evidence_id '{ref}'")
        for b in basis:
            if b.get("role") not in EVIDENCE_ROLES:
                problems.append(f"{tag}: unknown role {b.get('role')!r}")
            name = b.get("representative_feature")
            if name and name not in catalog.FEATURES:
                unknown_features.add(str(name))
                problems.append(f"{tag}: absent from the catalog feature '{name}'")

        directions = item.get("implementation_directions") or []
        if not isinstance(directions, list) or not (1 <= len(directions) <= 3):
            problems.append(f"{tag}: implementation_directions must be 1~3 must have this count")
        else:
            direction_ids: set[str] = set()
            fingerprints: set[tuple[str, tuple[str, ...]]] = set()
            temporal_ids = {str(evidence.get("evidence_id")) for evidence in evidence_items
                            if evidence.get("evidence_source") == "EXECUTION_TEMPORAL_PREANCHOR"}
            for direction_index, direction in enumerate(directions):
                label = f"{tag}: implementation_directions[{direction_index}]"
                if not isinstance(direction, Mapping):
                    problems.append(f"{label} is not an object")
                    continue
                direction_id = str(direction.get("direction_id") or "")
                if not direction_id or direction_id in direction_ids:
                    problems.append(f"{label}.direction_id is missing or duplicated")
                direction_ids.add(direction_id)
                representation = str(direction.get("representation") or "")
                if representation not in IMPLEMENTATION_REPRESENTATIONS:
                    problems.append(f"{label}.representation is invalid: {representation!r}")
                evidence_ids = tuple(sorted(str(value) for value in direction.get("evidence_ids") or []))
                if not evidence_ids or any(value not in groups for value in evidence_ids):
                    problems.append(f"{label}.evidence_ids for this hypothesis evidence_basis must use only")
                if representation == "PRE_ANCHOR_CHANGE" and not set(evidence_ids) <= temporal_ids:
                    problems.append(f"{label}: PRE_ANCHOR_CHANGE uses the stored pre-anchor change Evidence use only")
                fingerprint = (representation, evidence_ids)
                if fingerprint in fingerprints:
                    problems.append(f"{label}: Same observation expression as the previous direction")
                fingerprints.add(fingerprint)
                for field in ("title", "observation_focus", "expected_execution_edge"):
                    if not str(direction.get(field) or "").strip():
                        problems.append(f"{label}.{field} is empty")

        graph = item.get("mechanism_graph")
        if graph is None:
            if config.require_mechanism_graph:
                problems.append(f"{tag}: mechanism_graph value")
                mechanism_graph_problem_count += 1
        else:
            graph_report = M.validate(
                graph,
                known_evidence_ids={str(b.get("evidence_id")) for b in basis},
                known_features={str(b.get("representative_feature")) for b in basis},
            )
            if graph_report["problems"]:
                mechanism_graph_problem_count += len(graph_report["problems"])
                problems.extend(f"{tag}: {problem}" for problem in graph_report["problems"])

        for stage in item.get("expected_observable_sequence") or []:
            if stage.get("status") not in SEQUENCE_STATUS:
                problems.append(f"{tag}: unknown stage status {stage.get('status')!r}")
            for ref in stage.get("evidence") or []:


                is_relation_evidence = (
                    ref in known_relation_evidence
                    and stage.get("relation_status") in ("SUPPORTED_RELATION", "INDEPENDENT")
                )
                if ref not in known and not is_relation_evidence:
                    invalid_refs.add(str(ref))
                    problems.append(f"{tag}: stage without evidence_id '{ref}' points to")
        if not any(s.get("status") == "OBSERVED"
                   for s in item.get("expected_observable_sequence") or []):
            problems.append(f"{tag}: OBSERVED No stages")

        types = {t.get("test_type") for t in item.get("mechanism_tests") or []}
        if not types & {"MATCHED_CONTROL", "INCREMENTAL_EFFECT", "PATH_TEST"}:
            problems.append(f"{tag}: No control-based falsification test")
        relations = {str(relation.get("relation"))
                     for relation in item.get("evidence_relations") or []}
        if (len(families) >= 2 or structure == "CONTEXT_TRIGGER" or "CONTEXT_TRIGGER" in relations) \
                and "TEMPORAL_PRECEDENCE" not in types:
            problems.append(f"{tag}: TEMPORAL_PRECEDENCE No test")
        for t in item.get("mechanism_tests") or []:
            if t.get("test_type") not in TEST_TYPES:
                problems.append(f"{tag}: unknown test_type {t.get('test_type')!r}")
        if not item.get("alternative_explanations"):
            problems.append(f"{tag}: No competing explanation")
        for need in item.get("grounding_requirements") or []:
            if not isinstance(need, Mapping):
                continue

            if need.get("role") is not None and need.get("role") not in OBSERVABILITY_ROLES:
                problems.append(f"{tag}: unknown grounding role {need.get('role')!r}")
            if need.get("importance") is not None and need.get("importance") not in GROUNDING_ROLES:
                problems.append(f"{tag}: unknown grounding importance {need.get('importance')!r}")
            if need.get("observability") is not None and need.get("observability") not in OBSERVABILITY:
                problems.append(f"{tag}: unknown grounding observability {need.get('observability')!r}")
        for level in [o.get("level") for o in item.get("observability") or []]:
            if level not in OBSERVABILITY:
                problems.append(f"{tag}: unknown observability {level!r}")
        if item.get("confidence") not in CONFIDENCE:
            problems.append(f"{tag}: unknown confidence {item.get('confidence')!r}")


        for text in _strings({k: v for k, v in item.items()
                              if k not in ("evidence_warnings", "mechanism_graph",
                                           "profit_target", "executable_sample_condition")}):
            for pattern, label in FORBIDDEN:
                match = pattern.search(text)
                if match:
                    problems.append(f"{tag}: in structural fields {label} — {match.group()!r} in "
                                    f"{text[:70]!r}")
                    break
            found = RESULT_WORDS.search(text)
            if found:
                result_mentions.append(
                    {"hypothesis_id": item.get("hypothesis_id"), "term": found.group(),
                     "context": text[max(0, found.start() - 60): found.end() + 40]})

        for text in _strings({key: value for key, value in item.items()
                              if key not in ("mechanism_graph", "profit_target",
                                             "executable_sample_condition")}):
            for token in _TOKEN.findall(text):
                if (token not in catalog.FEATURES and token not in catalog.ALIASES
                        and token not in known_features and token not in vocabulary):
                    unknown_features.add(token)


    relations = {}
    roles_given = {}
    for item in package.get("joint_evidence", []) or []:
        key = tuple(sorted((str(item.get("family_a")), str(item.get("family_b")))))
        relations[key] = str(item.get("relation", "UNRESOLVED"))



    roles_given = {str(k): str(v) for k, v in (package.get("evidence_roles") or {}).items()}
    roles_by_evidence = {str(source.get("evidence_id")): str(source.get("role"))
                         for source in evidence_items
                         if source.get("evidence_id") and source.get("role")}
    for item in package.get("joint_evidence", []) or []:
        for side in ("a", "b"):
            family, role = item.get(f"family_{side}"), item.get(f"role_{side}")
            if family and role:
                roles_given.setdefault(str(family), str(role))
    non_independent = {str(i.get("family")) for i in package.get("evidence_families", []) or []
                       if i.get("independent_evidence") is False}



    independent_by_evidence = {
        str(i.get("evidence_id")): bool(i.get("independent_evidence", True))
        for i in evidence_items if i.get("evidence_id")
    }

    coupling_claims, causal_claims, redundant_claims, policy_violations = [], [], [], []
    for item in hypotheses:
        tag = item.get("hypothesis_id")
        families = sorted({str(b.get("family")) for b in item.get("evidence_basis") or []})
        pairs = [tuple(sorted(pair)) for pair in _combinations(families)]
        labels = {p: relations.get(p, "UNRESOLVED") for p in pairs}
        text = " ".join(_strings({k: v for k, v in item.items()
                                  if k not in ("evidence_warnings", "alternative_explanations",
                                               "mechanism_tests")}))


        if structure == "SINGLE_MECHANISM":
            used_redundant = sorted({str(b.get("family")) for b in item.get("evidence_basis") or []
                                     if b.get("evidence_id")
                                     and not independent_by_evidence.get(
                                         str(b.get("evidence_id")), True)})
        else:
            used_redundant = sorted(set(families) & non_independent)
        if used_redundant:
            redundant_claims.append({"hypothesis_id": tag, "families": used_redundant})
            problems.append(f"{tag}: not independent evidence {used_redundant} was counted as support")


        match = COUPLING_WORDS.search(text)
        if match and _asserted(text, match) and "COUPLED" not in labels.values():
            coupling_claims.append({"hypothesis_id": tag, "phrase": match.group()})
            problems.append(f"{tag}: COUPLED Described as a combined state without an observed relation "
                            f"({match.group()!r})")


        for match in CAUSAL_WORDS.finditer(text):
            if not _asserted(text, match):
                continue
            causal_claims.append({"hypothesis_id": tag, "phrase": match.group()})
            problems.append(f"{tag}: An observed sequence was described as causal ({match.group()!r})")
            break


        for pair, label in labels.items():
            if label == "UNRELATED":
                policy_violations.append({"hypothesis_id": tag, "pair": pair,
                                          "relation": label})
                problems.append(f"{tag}: UNRELATED pair {pair} were included in one mechanism")


        observed = set()
        for stage in item.get("expected_observable_sequence") or []:
            if stage.get("status") != "OBSERVED":
                continue
            for ref in stage.get("evidence") or []:
                for b in item.get("evidence_basis") or []:
                    if b.get("evidence_id") == ref:
                        observed.add(str(b.get("family")))
        for pair in _combinations(sorted(observed)):
            key = tuple(sorted(pair))
            if labels.get(key) == "UNRESOLVED" and key in relations:
                policy_violations.append({"hypothesis_id": tag, "pair": key,
                                          "relation": "UNRESOLVED"})
                problems.append(f"{tag}: UNRESOLVED relation {key} OBSERVED was described as")


        structure = item.get("hypothesis_structure")
        if structure and structure not in STRUCTURES:
            problems.append(f"{tag}: unknown hypothesis_structure {structure!r}")
        if structure == "COUPLED_MECHANISM" and "COUPLED" not in labels.values():
            policy_violations.append({"hypothesis_id": tag, "structure": structure})
            problems.append(f"{tag}: COUPLED_MECHANISM although COUPLED No relation")
        if structure == "CONTEXT_TRIGGER" and "CONTEXT_TRIGGER" not in labels.values():
            policy_violations.append({"hypothesis_id": tag, "structure": structure})
            problems.append(f"{tag}: CONTEXT_TRIGGER but that relation is absent")
        basis_families = {str(b.get("family")) for b in item.get("evidence_basis") or []}
        single_basis_roles = {
            str(b.get("family")): roles_by_evidence.get(str(b.get("evidence_id")))
            for b in item.get("evidence_basis") or []
            if roles_by_evidence.get(str(b.get("evidence_id")))
        }
        for declared in (item.get("evidence_roles") or {}).items():
            family, role = str(declared[0]), str(declared[1])
            if family not in basis_families:
                continue
            given = (single_basis_roles.get(family)
                     if structure == "SINGLE_MECHANISM" else roles_given.get(family))
            if given is not None and role != given:
                policy_violations.append({"hypothesis_id": tag, "family": family,
                                          "declared": role, "given": given})
                problems.append(f"{tag}: {family} role {role} was changed to "
                                f"(evidence {given})")
        for declared in item.get("evidence_relations") or []:
            key = tuple(sorted((str(declared.get("a")), str(declared.get("b")))))
            given = relations.get(key)
            if given and str(declared.get("relation")) != given:
                policy_violations.append({"hypothesis_id": tag, "pair": key,
                                          "declared": declared.get("relation"), "given": given})
                problems.append(f"{tag}: {key} relation {declared.get('relation')} was changed to "
                                f"(evidence {given})")
        for stage in item.get("expected_observable_sequence") or []:
            status = stage.get("relation_status")
            if status is not None and status not in RELATION_STATUS:
                problems.append(f"{tag}: unknown relation_status {status!r}")


    already_priced = []
    for item in hypotheses:
        families = {str(b.get("family")) for b in item.get("evidence_basis") or []}
        if families and families <= {"PRICE_MOMENTUM", "MICROPRICE"}:
            already_priced.append(item.get("hypothesis_id"))

    return {"problems": problems,
            "evidence_reference_validity": (
                0.0 if invalid_refs else 1.0),
            "invalid_evidence_references": sorted(invalid_refs),
            "unknown_feature_count": len(unknown_features),
            "unknown_features": sorted(unknown_features),
            "unsupported_claim_count": sum(1 for p in problems if "evidence" in p),
            "downstream_result_mentions": result_mentions,
            "already_priced_candidates": already_priced,

            "unsupported_coupling_claim_count": len(coupling_claims),
            "unsupported_causal_claim_count": len(causal_claims),
            "redundant_evidence_count": len(redundant_claims),
            "relation_policy_violation_count": len(policy_violations),
            "unsupported_coupling_claims": coupling_claims,
            "unsupported_causal_claims": causal_claims,
            "redundant_evidence_claims": redundant_claims,
            "relation_policy_violations": policy_violations,
            "path_observation_problem_count": len(path_observation_problems),
            "path_observation_problems": path_observation_problems,
            "relation_map_problem_count": len(relation_map_problems),
            "relation_map_problems": relation_map_problems,
            "mechanism_graph_problem_count": mechanism_graph_problem_count,

            **data_fit_checks(hypotheses),
            "hypothesis_count": len(hypotheses)}




REVISION_ROLE = """\
You revise one existing financial hypothesis after validation. You are the same role that
wrote it. You are not searching for a new hypothesis.

Revision is not new hypothesis generation.

- Preserve every claim validation SUPPORTED. You may not weaken or drop it without cause.
- Remove, narrow or downgrade every claim validation contradicted.
- BLOCKED_BY_CAPABILITY does NOT mean false. It means the current data cannot identify it.
  Do not delete it and do not keep asserting it. Downgrade it to an explicitly
  unidentified interpretation.
- Do not use the validation result as new evidence. It tested the hypothesis; it is not a
  fresh observation to mine. If a control variable behaved unexpectedly, that is a finding
  for a separate discovery branch, not a new claim here.
- Do not introduce a feature, a relation, a mechanism, a threshold, a lag or a horizon that
  was not already in the original hypothesis.
- Make the SMALLEST change that makes the hypothesis consistent with the feedback.
- Reducing the hypothesis to the evidence that survived is a legitimate minimal revision,
  even when only one evidence family is left. The rule that a hypothesis must span two
  different evidence families governs GENERATION, when you are free to pick the evidence.
  It does not force you to keep a family validation has already refuted, and it is not a
  reason to declare the hypothesis unrevisable.
- NEW_DISCOVERY_REQUIRED is for when nothing defensible is left without inventing
  something new — not for when what is left is simply smaller than what you started with.
  When you return it, set `revised_hypothesis` to null.
- If no meaningful hypothesis survives without inventing a new explanatory structure,
  return NEW_DISCOVERY_REQUIRED. That is a normal outcome, not a failure.

The capability profile still applies: it defines what you may claim to observe, not which
mechanisms you may consider. A revised hypothesis whose mechanism stays unidentified but
whose prediction remains testable is a normal scientific hypothesis.

Prose fields must be written in Korean. Enum values, ids and feature names stay as given.
Return one JSON object and nothing else. No markdown fence, no commentary.
"""

_REVISION_SCHEMA = """\
{
  "status": "HYPOTHESIS_REVISED" | "NEW_DISCOVERY_REQUIRED",
  "new_discovery_reason": null | str,
  "parent_hypothesis_id": str,
  "revision_reason": str,
  "revision_diff": [
    {"claim_id": str, "original_claim": str, "validation": one of %(cstatus)s,
     "action": one of %(actions)s, "revised_claim": null | str, "why": str}
  ],
  "preserved_claims": [claim_id],
  "removed_claims": [claim_id],
  "downgraded_claims": [claim_id],
  "new_claims": [],
  "unresolved_mechanism": [str],

  // NEW_DISCOVERY_REQUIRED when null is. Providing a revision after deciding revision is impossible
  // makes the output ambiguous.
  "revised_hypothesis": null | {
    "hypothesis_id": str,
    "title": str,
    "hypothesis_structure": one of %(structures)s,
    "evidence_roles": {family: one of %(eroles)s},
    "evidence_relations": [{"a": family, "b": family, "relation": one of %(relations)s}],
    "mechanistic_claim": str,
    "evidence_basis": [
      {"evidence_id": str, "family": str, "representative_feature": str,
       "observation": str, "role": one of %(roles)s}
    ],
    "expected_observable_sequence": [
      {"stage": int, "claim": str, "status": one of %(seq)s, "evidence": [evidence_id],
       "relation_status": one of %(rstatus)s}
    ],
    "source_of_profit": str,
    "already_priced_risk": bool,
    "mechanism_tests": [
      {"test_type": one of %(tests)s, "claim": str, "control": str,
       "expected_result": str, "required_evidence": str}
    ],
    "alternative_explanations": [
      {"explanation": str, "why_plausible": str, "discriminating_test": str}
    ],
    "observability": [{"concept": str, "level": one of %(obs)s, "note": str}],
    "grounding_requirements": [
      {"concept": str, "role": one of %(oroles)s,
       "importance": one of %(ground)s, "observability": one of %(obs)s}
    ],
    "data_fit": {
      "observable_core": one of %(core)s,
      "mechanism_observability": one of %(mobs)s,
      "prediction_testability": one of %(ptest)s,
      "overall": one of %(fit)s
    },
    "capability_requirements": [
      {"concept": str, "capability": <name from the capability profile>,
       "availability": <its status in the profile, verbatim>}
    ],
    "validation_feasibility": one of %(feas)s,
    "confidence": one of %(conf)s
  }
}""" % {"cstatus": list(CLAIM_STATUS) + ["OBSERVATIONAL_INPUT", "INVALID_TARGET",
                                         "NOT_TESTED"],
        "actions": list(CHANGE_TYPES), "structures": list(STRUCTURES),
        "eroles": list(EVIDENCE_ROLES_IN), "relations": list(RELATION_TYPES),
        "roles": list(EVIDENCE_ROLES), "seq": list(SEQUENCE_STATUS),
        "rstatus": list(RELATION_STATUS), "tests": list(TEST_TYPES),
        "obs": list(OBSERVABILITY), "oroles": list(OBSERVABILITY_ROLES),
        "ground": list(GROUNDING_ROLES), "core": list(CORE_OBSERVABILITY),
        "mobs": list(MECHANISM_OBSERVABILITY), "ptest": list(PREDICTION_TESTABILITY),
        "fit": list(DATA_FIT), "feas": list(VALIDATION_FEASIBILITY),
        "conf": list(CONFIDENCE)}


def revision_input_audit(hypothesis: Mapping[str, Any], grounded: Mapping[str, Any],
                         feedback: Mapping[str, Any],
                         consumed_dates: Sequence[str]) -> dict[str, Any]:
    
    problems: list[str] = []
    route = feedback.get("hypothesis_status")
    if route != "HYPOTHESIS_REVISE":
        problems.append(f"REVISE Cannot call it in this state (hypothesis_status={route!r})")
    rows = feedback.get("claim_feedback") or []
    if not rows:
        problems.append("claim Per-item feedback is empty")
    bad = [r.get("claim_id") for r in rows
           if r.get("status") not in set(CLAIM_STATUS) | {"OBSERVATIONAL_INPUT",
                                                          "INVALID_TARGET", "NOT_TESTED"}]
    if bad:
        problems.append(f"unknown claim contains a state: {bad}")

    parent = hypothesis.get("hypothesis_id")
    grounded_items = grounded.get("hypotheses") or []
    if not grounded_items:
        problems.append("grounding Results are empty")
    elif grounded_items[0].get("hypothesis_id") != parent:
        problems.append(f"grounding points to a different hypothesis: "
                        f"{grounded_items[0].get('hypothesis_id')!r} vs {parent!r}")
    if feedback.get("hypothesis_id") != parent:
        problems.append(f"Feedback points to a different hypothesis: "
                        f"{feedback.get('hypothesis_id')!r} vs {parent!r}")
    if not consumed_dates:
        problems.append("The list of previously inspected dates is empty. Reuse cannot be prevented")

    return {"ok": not problems, "problems": problems,
            "parent_hypothesis_id": parent,
            "claim_count": len(rows),
            "consumed_dates": list(consumed_dates),
            "hypothesis_sha256": sha256_json(hypothesis)[:16],
            "grounding_sha256": sha256_json(grounded)[:16],
            "feedback_sha256": sha256_json(feedback)[:16]}


def revision_prompt(hypothesis: Mapping[str, Any], grounded: Mapping[str, Any],
                    feedback: Mapping[str, Any],
                    profile: Mapping[str, Any] | None = None) -> str:
    
    profile = C.research_capability_profile() if profile is None else profile
    return f"""{REVISION_ROLE}
# Task

PASS R1 — Claim survival map. For every claim in the feedback, record whether it was
  SUPPORTED, NOT_SUPPORTED, CONTRADICTED, BLOCKED_BY_CAPABILITY or INCONCLUSIVE.
  OBSERVATIONAL_INPUT means it was an input observation, not a validation target — it
  stays unless a tested claim built on it fell.

PASS R2 — Minimal revision. Change as few claims as possible while making the hypothesis
  consistent with the feedback. Give every claim an action: KEEP, REMOVE, DOWNGRADE,
  NARROW or REPHRASE. If a structural claim fell, reduce the structure rather than
  replacing it — a CONTEXT_TRIGGER whose context contributes nothing becomes a single
  late state, it does not become a different pairing.

PASS R3 — Data capability recheck. Confirm the revised hypothesis still matches the
  capability profile: recompute `data_fit`, `capability_requirements` and
  `validation_feasibility` for what is left.

PASS R4 — Prediction preservation. The SUPPORTED predictions must survive the edit with
  the same meaning. Do not restate them more strongly or more weakly.

PASS R5 — Novelty check on yourself. Did you introduce any feature, relation, mechanism,
  threshold, lag or horizon that was not in the original hypothesis? Did you turn a
  validation result into a new observation? If a defensible hypothesis needs one, stop and
  return NEW_DISCOVERY_REQUIRED with a reason instead of writing it.

PASS R6 — Emit the revised hypothesis and the diff.

# Output schema

{_REVISION_SCHEMA}

# Research capability profile

{json.dumps(profile, ensure_ascii=False, indent=1)}

# Original hypothesis

{json.dumps(hypothesis, ensure_ascii=False, indent=1)}

# Original grounding

{json.dumps(grounded, ensure_ascii=False, indent=1)}

# Validation feedback

Claim-level verdicts only. This is not a new dataset to mine.

{json.dumps(feedback, ensure_ascii=False, indent=1)}
"""


def revision_audit_prompt(hypothesis: Mapping[str, Any], feedback: Mapping[str, Any],
                          draft: Mapping[str, Any]) -> str:
    
    return f"""{REVISION_ROLE}
# Task

You wrote the revision below. Audit it against the original hypothesis and the feedback.
You are the same role, not a judge. Remove what you invented; do not add anything.

Check:
- a claim validation did not support, still asserted as fact
- a claim validation supported, silently dropped or weakened
- BLOCKED_BY_CAPABILITY treated as false and deleted, or still asserted as established
- a feature, relation, mechanism, threshold, lag or horizon that is new
- the validation result itself used as a new observation or as new evidence
- a prediction restated with a different meaning
- `data_fit` or `capability_requirements` no longer matching what is left

If the revision only survives because of something new, return NEW_DISCOVERY_REQUIRED.

# Output schema

Same schema as the draft.

{_REVISION_SCHEMA}

# Original hypothesis

{json.dumps(hypothesis, ensure_ascii=False, indent=1)}

# Validation feedback

{json.dumps(feedback, ensure_ascii=False, indent=1)}

# Draft revision to audit

{json.dumps(draft, ensure_ascii=False, indent=1)}
"""






_NUMBER = re.compile(r"\d+\.\d+")
_VALIDATION_WORDS = re.compile(
    r"during validation|validation (?:showed|found)|bootstrap|bootstrap|confidence interval|"
    r"spearman|rank correlation|paired fraction|sign share")


def _relation_pairs(item: Mapping[str, Any]) -> set[tuple[str, str]]:
    return {tuple(sorted((str(r.get("a")), str(r.get("b")))))
            for r in item.get("evidence_relations") or []}


def validate_revision(payload: Mapping[str, Any], hypothesis: Mapping[str, Any],
                      feedback: Mapping[str, Any],
                      consumed_dates: Sequence[str]) -> dict[str, Any]:
    
    problems: list[str] = []
    status = payload.get("status")
    if status not in REVISION_STATUSES:
        problems.append(f"status is {REVISION_STATUSES} are not an allowed option: {status!r}")

    verdicts = {str(r.get("claim_id")): str(r.get("status"))
                for r in feedback.get("claim_feedback") or []}
    diff = payload.get("revision_diff") or []
    actions = {str(d.get("claim_id")): str(d.get("action")) for d in diff}

    if status == NEW_DISCOVERY_REQUIRED:
        if not payload.get("new_discovery_reason"):
            problems.append("NEW_DISCOVERY_REQUIRED but no reason is provided")
        if payload.get("revised_hypothesis"):
            problems.append("NEW_DISCOVERY_REQUIRED but contains a revision")

    revised = payload.get("revised_hypothesis") or {}
    if status == REVISED and not revised:
        problems.append("HYPOTHESIS_REVISED but lacks a revision")


    uncovered = sorted(set(verdicts) - set(actions))
    if status == REVISED and uncovered:
        problems.append(f"present in feedback but diff claim absent from: {uncovered}")
    unknown_actions = sorted({a for a in actions.values() if a not in CHANGE_TYPES})
    if unknown_actions:
        problems.append(f"unknown revision action: {unknown_actions}")

    retained: list[dict[str, str]] = []
    dropped: list[dict[str, str]] = []
    blocked_mishandled: list[dict[str, str]] = []
    for claim_id, verdict_status in verdicts.items():
        action = actions.get(claim_id)
        if action is None:
            continue
        if verdict_status in CONTRADICTED_STATUS and action in ("KEEP", "REPHRASE"):
            retained.append({"claim_id": claim_id, "validation": verdict_status,
                             "action": action})
        if verdict_status == "SUPPORTED" and action == "REMOVE":
            dropped.append({"claim_id": claim_id, "action": action})

        if verdict_status == "BLOCKED_BY_CAPABILITY" and action in ("KEEP", "REMOVE"):
            blocked_mishandled.append({"claim_id": claim_id, "action": action,
                                       "why": "KEEP is an established claim, REMOVE is treated as false. "
                                              "DOWNGRADE retain as an unidentified interpretation"})


    original_tokens = {t for text in _strings(hypothesis) for t in _TOKEN.findall(text)}
    original_tokens |= {str(b.get("representative_feature"))
                        for b in hypothesis.get("evidence_basis") or []}
    original_tokens |= {str(b.get("family")) for b in hypothesis.get("evidence_basis") or []}
    revised_tokens = {t for text in _strings(revised) for t in _TOKEN.findall(text)}
    revised_tokens |= {str(b.get("representative_feature"))
                       for b in revised.get("evidence_basis") or []}
    new_features = sorted(revised_tokens - original_tokens - _ALLOWED_TOKENS
                          - _environment_vocabulary() - {"None"})

    new_relations = sorted(_relation_pairs(revised) - _relation_pairs(hypothesis))
    new_claims = list(payload.get("new_claims") or [])
    invented_ids = sorted(set(actions) - set(verdicts))
    new_mechanisms = new_claims + invented_ids


    original_numbers = {n for text in _strings(hypothesis) for n in _NUMBER.findall(text)}
    feedback_numbers = {n for text in _strings(feedback) for n in _NUMBER.findall(text)}
    statistic_as_evidence: list[str] = []
    for text in _strings(revised) + [str(d.get("revised_claim") or "") for d in diff]:
        borrowed = (set(_NUMBER.findall(text)) & feedback_numbers) - original_numbers
        if _VALIDATION_WORDS.search(text) or borrowed:
            statistic_as_evidence.append(text[:160])

    fresh_problems: list[str] = []
    if payload.get("requires_fresh_validation") is not True:
        fresh_problems.append("requires_fresh_validation this true is not")
    if payload.get("status_after_revision") != REVISED_UNVALIDATED:
        fresh_problems.append(f"The state immediately after revision {REVISED_UNVALIDATED} is not")
    manifest = payload.get("consumed_data_manifest") or {}
    if sorted(manifest.get("consumed_dates") or []) != sorted(consumed_dates):
        fresh_problems.append("consumed_data_manifest differs from the dates actually consumed")
    overlap = sorted(set(manifest.get("next_validation_dates") or [])
                     & set(consumed_dates))
    if overlap:
        fresh_problems.append(f"The next validation dates overlap previously used dates: {overlap}")

    fit = data_fit_checks([revised] if revised else [])

    return {"problems": problems,
            "uncovered_claims": uncovered,

            "unsupported_claim_retained_count": len(retained),
            "unsupported_claims_retained": retained,
            "supported_claim_dropped_count": len(dropped),
            "supported_claims_dropped": dropped,
            "blocked_claim_mishandled_count": len(blocked_mishandled),
            "blocked_claims_mishandled": blocked_mishandled,
            "revision_new_feature_count": len(new_features),
            "revision_new_features": new_features,
            "revision_new_relation_count": len(new_relations),
            "revision_new_relations": [list(r) for r in new_relations],
            "revision_new_mechanism_count": len(new_mechanisms),
            "revision_new_mechanisms": new_mechanisms,
            "validation_result_as_evidence_count": len(statistic_as_evidence),
            "validation_result_as_evidence": statistic_as_evidence,
            "fresh_validation_violation_count": len(fresh_problems),
            "fresh_validation_problems": fresh_problems,
            "capability_violation_count": fit["capability_violation_count"],
            "capability_violations": fit["capability_violations"],
            "unobservable_as_direct_count": fit["unobservable_as_direct_count"],
            "validation_only_leakage_count": fit["validation_only_leakage_count"],
            "data_fit_problem_count": fit["data_fit_problem_count"],
            "data_fit_problems": fit["data_fit_problems"],
            "action_counts": _counts(sorted(actions.values()))}




def to_markdown(payload: Mapping[str, Any], package: Mapping[str, Any]) -> str:
    outcome = package.get("outcome_definition", {})
    L = ["# hypotheses.md", "",
         "Canonical Evidence Financial-mechanism hypothesis generated from. **Not a trading rule.**", "",
         "## explanation target outcome", "", "| item | value |", "|---|---|"]
    L += [f"| `{k}` | {v} |" for k, v in outcome.items()]
    L += ["", f"- state `{payload.get('status')}`",
          f"- catalog `{package.get('catalog_sha256')}`", ""]

    synthesis = payload.get("evidence_synthesis") or {}
    if synthesis:
        L += ["## evidence summary (before interpretation)", ""]
        for role in EVIDENCE_ROLES:
            items = synthesis.get(role) or []
            if items:
                L.append(f"**{role}**")
                L += [f"- `{i.get('evidence_id')}` — {i.get('observation')}" for i in items]
                L.append("")

    for item in payload.get("hypotheses") or []:
        L += [f"## {item.get('hypothesis_id')} — {item.get('title')}", "",
              f"**confidence `{item.get('confidence')}`**"
              + (" · ⚠️ `ALREADY_PRICED_RISK`" if item.get("already_priced_risk") else ""), "",
              "### mechanism claim", "", str(item.get("mechanistic_claim")), "",
              "### evidence support", "", "| evidence | family | representative feature | observation | role |",
              "|---|---|---|---|---|"]
        for b in item.get("evidence_basis") or []:
            L.append(f"| `{b.get('evidence_id')}` | {b.get('family')} | "
                     f"`{b.get('representative_feature')}` | {b.get('observation')} | "
                     f"{b.get('role')} |")
        L += ["", "### expected observation sequence", "", "| # | claim | state | evidence |", "|--:|---|---|---|"]
        for s in item.get("expected_observable_sequence") or []:
            refs = ", ".join(f"`{r}`" for r in s.get("evidence") or []) or "—"
            L.append(f"| {s.get('stage')} | {s.get('claim')} | `{s.get('status')}` | {refs} |")
        L += ["", "### profit source", "", str(item.get("source_of_profit")), "",
              "### mechanism validation", ""]
        for t in item.get("mechanism_tests") or []:
            L += [f"- **{t.get('test_type')}** — {t.get('claim')}",
                  f"  - control: {t.get('control')}",
                  f"  - expectation: {t.get('expected_result')}",
                  f"  - required observation: {t.get('required_evidence')}"]
        L += ["", "### competing explanation", ""]
        for a in item.get("alternative_explanations") or []:
            L += [f"- {a.get('explanation')}",
                  f"  - Why it is plausible: {a.get('why_plausible')}",
                  f"  - distinguishing observation: {a.get('discriminating_test')}"]
        L += ["", "### observability", "", "| concept | level | note |", "|---|---|---|"]
        for o in item.get("observability") or []:
            L.append(f"| {o.get('concept')} | `{o.get('level')}` | {o.get('note')} |")
        L += ["", "### Grounding Financial concept to be resolved", ""]
        L += [f"- {g}" for g in item.get("grounding_requirements") or []]
        warnings = item.get("evidence_warnings") or []
        if warnings:
            L += ["", "### evidence warning", ""] + [f"- {w}" for w in warnings]
        L.append("")
    return "\n".join(L) + "\n"


def revision_to_markdown(payload: Mapping[str, Any], feedback: Mapping[str, Any]) -> str:
    
    verdicts = {str(r.get("claim_id")): r for r in feedback.get("claim_feedback") or []}
    L = ["# hypothesis_revision.md", "",
         "Validation when some claims were contradicted **without finding a new hypothesis** minimally revised the existing hypothesis "
         "record.", "",
         f"- parent hypothesis `{payload.get('parent_hypothesis_id')}`",
         f"- state `{payload.get('status')}`",
         f"- state immediately after revision `{payload.get('status_after_revision')}`",
         f"- Revalidation on new data is required `{payload.get('requires_fresh_validation')}`", ""]

    L += ["## Validation What was reported", "",
          f"- prediction `{feedback.get('prediction_status')}`",
          f"- relation `{feedback.get('relation_status')}`",
          f"- mechanism identification `{feedback.get('mechanism_identification_status')}`",
          f"- already reflected `{feedback.get('already_priced_status')}`",
          f"- path `{feedback.get('route')}`",
          f"- primary verdict split `{feedback.get('primary_split')}`", ""]

    if payload.get("status") == NEW_DISCOVERY_REQUIRED:
        L += ["## NEW_DISCOVERY_REQUIRED", "",
              str(payload.get("new_discovery_reason") or ""), "",
              "Removing existing claims leaves no meaningful hypothesis. This "
              "Revision requires a separate discovery branch rather than this procedure.", ""]
        return "\n".join(L) + "\n"

    L += ["## Which claims survived and which were rejected", "",
          "| claim | validation | action | after revision |", "|---|---|---|---|"]
    for row in payload.get("revision_diff") or []:
        claim_id = str(row.get("claim_id"))
        given = verdicts.get(claim_id, {})
        direction = f" ({given.get('direction')})" if given.get("direction") else ""
        after = str(row.get("revised_claim") or "—").replace("|", "/")
        L.append(f"| `{claim_id}` | {row.get('validation')}{direction} | "
                 f"**{row.get('action')}** | {after[:80]} |")
    L += ["",
          f"- preserve `{payload.get('preserved_claims')}`",
          f"- remove `{payload.get('removed_claims')}`",
          f"- downgrade `{payload.get('downgraded_claims')}`",
          f"- new claim `{payload.get('new_claims')}` — must be empty", ""]

    L += ["## Not observing something does not make it false", "",
          str(feedback.get("blocked_note") or ""), ""]
    unresolved = payload.get("unresolved_mechanism") or []
    if unresolved:
        L += ["remaining unidentified interpretation:", ""] + [f"- {u}" for u in unresolved] + [""]

    revised = payload.get("revised_hypothesis") or {}
    if revised:
        fit = revised.get("data_fit") or {}
        L += ["## minimal revision result", "",
              f"### {revised.get('hypothesis_id')} — {revised.get('title')}", "",
              f"- structure `{revised.get('hypothesis_structure')}`",
              f"- confidence `{revised.get('confidence')}`",
              f"- data compatibility `{fit.get('overall')}` "
              f"(core_observation {fit.get('observable_core')} · "
              f"mechanism {fit.get('mechanism_observability')} · "
              f"prediction {fit.get('prediction_testability')})",
              f"- testability `{revised.get('validation_feasibility')}`", "",
              "**mechanism claim**", "", str(revised.get("mechanistic_claim") or ""), "",
              "**source of profit**", "", str(revised.get("source_of_profit") or ""), ""]

    L += ["## Why nothing new was added", "",
          str(payload.get("revision_reason") or ""), "",
          "Validation The results test this hypothesis rather than constitute newly observed data. "
          "Turning those results directly into new variables·or relations is discovery rather than revision, "
          "and uses the answer from the same data.", ""]

    manifest = payload.get("consumed_data_manifest") or {}
    L += ["## revalidation requirements", "", "| item | value |", "|---|---|",
          f"| previously used dates | `{', '.join(manifest.get('consumed_dates') or [])}` |",
          f"| next validation candidates | `{', '.join(manifest.get('next_validation_dates') or [])}` |",
          f"| state | `{payload.get('status_after_revision')}` |", "",
          "The revision remains unvalidated. These dates were already used to construct the revision "
          "and cannot be reused for confirmation.", ""]
    return "\n".join(L) + "\n"




def route_mode(routing: Mapping[str, Any]) -> str | None:
    
    status = routing.get("hypothesis_status")
    if status == "HYPOTHESIS_REVISE":
        return REVISE
    if status == "HYPOTHESIS_REJECT":
        return GENERATE
    return None


def run_revision(hypothesis: Mapping[str, Any], grounded: Mapping[str, Any],
                 feedback: Mapping[str, Any], output: Path, *,
                 consumed_dates: Sequence[str], next_validation_dates: Sequence[str],
                 config: AgentConfig = AgentConfig(), agent=None) -> dict[str, Any]:
    
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    call = agent or (lambda prompt: run_agent(prompt, model=config.model, effort=config.effort))
    profile = C.research_capability_profile(consumed_dates)

    audit = revision_input_audit(hypothesis, grounded, feedback, consumed_dates)
    prompt = revision_prompt(hypothesis, grounded, feedback, profile)
    record: dict[str, Any] = {"schema": "hypothesis_revision_audit.v1",
                              "created_at": now_utc(), "mode": REVISE,
                              "input_audit": audit}

    if not audit["ok"]:
        final = {"status": NEW_DISCOVERY_REQUIRED,
                 "new_discovery_reason": "; ".join(audit["problems"]),
                 "parent_hypothesis_id": audit["parent_hypothesis_id"],
                 "revision_diff": [], "blocked_at": "PASS_R0_INPUT_AUDIT"}
    else:
        draft = call(prompt)
        final = dict(call(revision_audit_prompt(hypothesis, feedback, draft)))
        record["draft_status"] = draft.get("status")
        record["draft_action_counts"] = _counts(
            sorted(str(d.get("action")) for d in draft.get("revision_diff") or []))


    final["parent_hypothesis_id"] = hypothesis.get("hypothesis_id")
    final["requires_fresh_validation"] = True
    final["status_after_revision"] = REVISED_UNVALIDATED
    final["consumed_data_manifest"] = {
        "consumed_dates": list(consumed_dates),
        "next_validation_dates": list(next_validation_dates),
        "why": "The hypothesis was revised after inspecting validation results on these dates. The same data cannot confirm it again"}
    final.setdefault("new_claims", [])

    validation = validate_revision(final, hypothesis, feedback, consumed_dates)
    record["validation"] = validation
    record["final_status"] = final.get("status")

    manifest = {"schema": "hypothesis_revision_manifest.v1", "created_at": now_utc(),
                "mode": REVISE, "catalog_hash": catalog.catalog_hash(),
                "parent_hypothesis_id": hypothesis.get("hypothesis_id"),
                "parent_hypothesis_sha256": sha256_json(hypothesis)[:16],
                "feedback_sha256": sha256_json(feedback)[:16],
                "capability_profile_sha256": sha256_json(profile)[:16],
                "model": config.model, "reasoning_effort": config.effort,
                "prompt_version": PROMPT_VERSION,
                "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest()[:16],
                "role_sha256": hashlib.sha256(REVISION_ROLE.encode()).hexdigest()[:16],
                "output_sha256": sha256_json(final)[:16],
                "consumed_dates": list(consumed_dates),
                "next_validation_dates": list(next_validation_dates)}

    write_json(output / "hypothesis_revision.json", final)
    write_json(output / "hypothesis_revision_audit.json", record)
    write_json(output / "hypothesis_revision_manifest.json", manifest)
    write_json(output / "research_capability_profile.json", profile)
    (output / "hypothesis_revision.md").write_text(
        revision_to_markdown(final, feedback), encoding="utf-8")
    return {"status": final.get("status"), "mode": REVISE, "output": str(output),
            "validation": validation}


def run(package_path: Path, output: Path, *, config: AgentConfig = AgentConfig(),
        agent=None) -> dict[str, Any]:
    
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    package = read_json(Path(package_path))
    call = agent or (lambda prompt: run_agent(prompt, model=config.model, effort=config.effort))

    profile = C.research_capability_profile()
    audit = input_audit(package, config)
    digest = evidence_digest(package, audit)
    if not digest.get("evidence"):
        raise ValueError("Hypothesis for generation Evidence value")
    generation = generation_prompt(digest, config, profile)

    record: dict[str, Any] = {
        "schema": "hypothesis_generation_audit.v1",
        "created_at": now_utc(),
        "input_evidence_ids": [i["evidence_id"] for i in digest["evidence"]],
        "input_audit": audit,
        "mode": GENERATE,
    }

    draft = call(generation)
    revision = call(audit_prompt(digest, draft, profile))
    final = apply_fixed_contracts(revision, package)
    final.setdefault("evidence_synthesis", draft.get("evidence_synthesis", {}))
    validation = validate_output(final, package, config)
    if final.get("status") != GENERATED or not final.get("hypotheses"):
        raise ValueError("Hypothesis Agent did not generate any search candidates")
    verdicts = revision.get("verdicts") or []
    record.update({
        "draft_count": len(draft.get("hypotheses") or []),
        "dropped_count": sum(1 for v in verdicts if v.get("verdict") == "DROP"),
        "revised_count": sum(1 for v in verdicts if v.get("verdict") == "REVISE"),
        "verdicts": verdicts,
        "draft_status": draft.get("status"),
        "validation": validation,
        "unsupported_claims_detected": validation["unsupported_claim_count"],
        "unknown_features_detected": validation["unknown_features"],
        "final_count": len(final.get("hypotheses") or []),
        "offline_rubric": rubric_template(final)})

    manifest = {
        "schema": "hypothesis_generation_manifest.v1",
        "created_at": now_utc(),
        "catalog_hash": catalog.catalog_hash(),
        "evidence_package_hash": sha256_json(package)[:16],
        "evidence_package_path": str(Path(package_path)),
        "observation_profile_id": package.get("config", {}).get("horizon_key"),
        "model": config.model,
        "reasoning_effort": config.effort,
        "prompt_version": PROMPT_VERSION,
        "prompt_sha256": hashlib.sha256(generation.encode()).hexdigest()[:16],
        "role_sha256": hashlib.sha256(ROLE.encode()).hexdigest()[:16],
        "schema_version": SCHEMA_VERSION,
        "config": asdict(config),
        "output_sha256": sha256_json(final)[:16],
        "generation_timestamp": now_utc(),
        "mode": GENERATE,
        "capability_profile_sha256": sha256_json(profile)[:16],
    }

    write_json(output / "research_capability_profile.json", profile)
    write_json(output / "hypotheses.json", final)
    write_json(output / "hypothesis_generation_audit.json", record)
    write_json(output / "hypothesis_generation_manifest.json", manifest)
    (output / "hypotheses.md").write_text(to_markdown(final, package), encoding="utf-8")
    return {"status": final.get("status"), "output": str(output),
            "audit": record, "manifest": manifest, "hypotheses": final}
