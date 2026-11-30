from __future__ import annotations

import itertools
import re
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd

from . import catalog, evidence
from .config import now_utc, read_json, sha256_json, write_json
from .hypothesis import AgentConfig, input_audit


PROFIT, LOSS, BACKGROUND = evidence.PROFIT, evidence.LOSS, evidence.BACKGROUND
COHORTS = evidence.COHORTS

SUPPORTED, PARTIAL, NOT_SUPPORTED = "SUPPORTED", "PARTIAL", "NOT_SUPPORTED"
CLASSIFICATIONS = (SUPPORTED, PARTIAL, NOT_SUPPORTED)

MAX_JOINT_ORDER = 2


COUPLED, CONTEXT_TRIGGER, CONTEXT_INDEPENDENT = (
    "COUPLED", "CONTEXT_TRIGGER", "CONTEXT_INDEPENDENT")
SUPPORTING, REDUNDANT_RELATION = "SUPPORTING", "REDUNDANT"
UNRELATED, UNRESOLVED_RELATION = "UNRELATED", "UNRESOLVED"
RELATIONS = (COUPLED, CONTEXT_TRIGGER, CONTEXT_INDEPENDENT, SUPPORTING,
             REDUNDANT_RELATION, UNRELATED, UNRESOLVED_RELATION)


@dataclass(frozen=True)
class JointConfig:
    

    relative_time_ms: int = 0

    threshold_source: str = "pooled_all_cohort_median_at_anchor"



    joint_excess_margin: float = 0.05
    coverage_gap_warning: float = 0.15
    min_date_agreement: float = 0.80
    min_symbol_agreement: float = 0.70
    min_group_anchors: int = 3




def family_representatives(package: Mapping[str, Any], audit: Mapping[str, Any]
                           ) -> dict[str, dict[str, Any]]:
    
    usable = set(audit.get("usable_evidence", []))
    by_family: dict[str, list[dict[str, Any]]] = {}
    for item in package.get("evidence_families", []):
        if item.get("evidence_id") in usable:
            by_family.setdefault(str(item.get("family")), []).append(item)
    out = {}
    for family, items in by_family.items():
        pick = sorted(items, key=lambda i: (
            -float((i.get("coverage") or {}).get(PROFIT, 0.0)),
            float((i.get("representative_feature") or {}).get("lookback", 0)),
            str((i.get("representative_feature") or {}).get("name", ""))))[0]
        out[family] = pick
    return out




def coarse_state(values: np.ndarray, direction: str, threshold: float) -> np.ndarray:
    
    x = np.asarray(values, dtype=float)
    if str(direction).startswith("lower"):
        return np.where(np.isfinite(x), x <= threshold, False)
    return np.where(np.isfinite(x), x >= threshold, False)


def _auc(a: np.ndarray, b: np.ndarray) -> float:
    
    return evidence._auc(np.asarray(a, dtype=float), np.asarray(b, dtype=float))


def _spearman(x: np.ndarray, y: np.ndarray) -> float:
    ok = np.isfinite(x) & np.isfinite(y)
    if ok.sum() < 5 or len(np.unique(x[ok])) < 2 or len(np.unique(y[ok])) < 2:
        return np.nan
    return float(pd.Series(x[ok]).corr(pd.Series(y[ok]), method="spearman"))


def _agreement(frame: pd.DataFrame, axis: str, value: str, config: JointConfig
               ) -> tuple[int, int, float]:
    
    rows = []
    for key, group in frame.groupby(axis):
        p = group[group.cohort == PROFIT][value].to_numpy(float)
        l = group[group.cohort == LOSS][value].to_numpy(float)
        if len(p) < config.min_group_anchors or len(l) < config.min_group_anchors:
            continue
        rows.append(float(np.nanmean(p) - np.nanmean(l)))
    if not rows:
        return 0, 0, np.nan
    diffs = np.array(rows)
    overall = np.sign(np.nanmedian(diffs))
    agree = int((np.sign(diffs) == overall).sum()) if overall else 0
    return agree, len(diffs), agree / len(diffs)




def _conditional(anchors: pd.DataFrame, context_col: str, context_state: np.ndarray,
                 target_col: str, marginal_strength: float, config: JointConfig
                 ) -> dict[str, Any]:
    
    subset = anchors[context_state]
    p = subset.loc[subset.cohort == PROFIT, target_col].to_numpy(float)
    l = subset.loc[subset.cohort == LOSS, target_col].to_numpy(float)
    auc = _auc(p, l)
    strength = abs(auc - 0.5) if np.isfinite(auc) else np.nan
    n_p, n_l = int(np.isfinite(p).sum()), int(np.isfinite(l).sum())
    return {
        "context_feature": context_col, "target_feature": target_col,
        "n_profit": n_p, "n_loss": n_l,
        "marginal_effect_strength": marginal_strength,
        "conditional_auc": None if not np.isfinite(auc) else float(auc),
        "conditional_effect_strength": None if not np.isfinite(strength) else float(strength),
        "conditional_direction": (
            "UNDETERMINED" if not np.isfinite(auc)
            else "higher_in_PROFIT" if auc > 0.5 else
            "lower_in_PROFIT" if auc < 0.5 else "no_separation"),
        "retention": (None if not (np.isfinite(strength) and marginal_strength)
                      else float(strength / marginal_strength)),
        "warnings": []}


def joint_pair(anchors: pd.DataFrame, a: Mapping[str, Any], b: Mapping[str, Any],
               config: JointConfig = JointConfig()) -> dict[str, Any]:
    
    fa, fb = str(a["family"]), str(b["family"])
    ca = str((a["representative_feature"] or {})["name"])
    cb = str((b["representative_feature"] or {})["name"])
    da = str((a["snapshot_contrast"]["profit_vs_loss"] or {})["direction"])
    db = str((b["snapshot_contrast"]["profit_vs_loss"] or {})["direction"])
    sa = float(a["snapshot_contrast"]["profit_vs_loss"]["effect_strength"] or 0.0)
    sb = float(b["snapshot_contrast"]["profit_vs_loss"]["effect_strength"] or 0.0)


    both = anchors[np.isfinite(anchors[ca]) & np.isfinite(anchors[cb])]
    coverage = {c: float((anchors.cohort == c).sum() and
                         (both.cohort == c).sum() / (anchors.cohort == c).sum())
                for c in COHORTS}


    ta = float(np.nanmedian(anchors[ca].to_numpy(float)))
    tb = float(np.nanmedian(anchors[cb].to_numpy(float)))
    state_a = coarse_state(both[ca].to_numpy(float), da, ta)
    state_b = coarse_state(both[cb].to_numpy(float), db, tb)
    both = both.assign(_a=state_a, _b=state_b, _joint=(state_a & state_b).astype(float))

    rates: dict[str, Any] = {}
    for cohort in COHORTS:
        part = both[both.cohort == cohort]
        if not len(part):
            rates[cohort] = {"marginal_a": None, "marginal_b": None, "observed_joint": None,
                             "expected_joint": None, "joint_excess": None, "n": 0}
            continue
        pa, pb = float(part._a.mean()), float(part._b.mean())
        observed = float(part._joint.mean())
        rates[cohort] = {"marginal_a": pa, "marginal_b": pb, "observed_joint": observed,
                         "expected_joint": pa * pb, "joint_excess": observed - pa * pb,
                         "n": int(len(part))}

    rate_p = rates[PROFIT]["observed_joint"]
    rate_l = rates[LOSS]["observed_joint"]
    rate_diff = (None if rate_p is None or rate_l is None else rate_p - rate_l)

    excess_p, excess_l = rates[PROFIT]["joint_excess"], rates[LOSS]["joint_excess"]
    excess_diff = (None if excess_p is None or excess_l is None else excess_p - excess_l)

    association = {f"rho_{c.lower()}": _spearman(
        both.loc[both.cohort == c, ca].to_numpy(float),
        both.loc[both.cohort == c, cb].to_numpy(float)) for c in COHORTS}
    association = {k: (None if not np.isfinite(v) else float(v)) for k, v in association.items()}

    conditional = {
        "b_given_a": _conditional(both, ca, state_a, cb, sb, config),
        "a_given_b": _conditional(both, cb, state_b, ca, sa, config)}

    date_agree = _agreement(both, "date", "_joint", config)
    symbol_agree = _agreement(both, "symbol", "_joint", config)

    warnings: list[str] = []
    gap = abs((coverage[PROFIT] or 0) - (coverage[LOSS] or 0))
    if gap > config.coverage_gap_warning:
        warnings.append(f"PAIR_MISSINGNESS_CONFOUND gap={gap:.2f}")
    if (coverage[BACKGROUND] or 0) < 0.7:
        warnings.append("BACKGROUND_COVERAGE_SECONDARY")
    for key, value in conditional.items():
        warnings += [f"{w}:{key}" for w in value["warnings"]]

    differential_association = (None if association["rho_profit"] is None
                                or association["rho_loss"] is None
                                else association["rho_profit"] - association["rho_loss"])
    association["rho_diff_profit_minus_loss"] = differential_association
    classification, reasons = _classify(excess_diff, conditional, date_agree, symbol_agree,
                                        rates, config)

    return {
        "joint_evidence_id": f"JEV_{fa}__{fb}",
        "family_a": fa, "family_b": fb,
        "feature_a": ca, "feature_b": cb,
        "evidence_id_a": a.get("evidence_id"), "evidence_id_b": b.get("evidence_id"),
        "definition_id_a": (a["representative_feature"] or {}).get("definition_id"),
        "definition_id_b": (b["representative_feature"] or {}).get("definition_id"),
        "association": association,
        "joint_state": {
            "state_a": "LOW" if da.startswith("lower") else "HIGH",
            "state_b": "LOW" if db.startswith("lower") else "HIGH",
            "direction_source": "profiler_v1_profit_vs_loss_direction",
            "threshold_source": config.threshold_source,
            "threshold_a": ta, "threshold_b": tb,
            "rate_profit": rate_p, "rate_loss": rate_l,
            "rate_background": rates[BACKGROUND]["observed_joint"],
            "rate_diff": rate_diff,
            "expected_profit": rates[PROFIT]["expected_joint"],
            "excess_profit": rates[PROFIT]["joint_excess"],
            "expected_loss": rates[LOSS]["expected_joint"],
            "excess_loss": rates[LOSS]["joint_excess"],
            "excess_diff": excess_diff},
        "cohort_rates": rates,
        "conditional": conditional,
        "temporal_role_pair": {
            "family_a": (a.get("temporal_profile") or {}).get("pattern"),
            "family_b": (b.get("temporal_profile") or {}).get("pattern"),
            "note": "v1 transcribes its time pattern. time lag was not searched"},
        "date_stability": {"agreement": date_agree[0], "total": date_agree[1],
                           "ratio": None if not np.isfinite(date_agree[2]) else date_agree[2]},
        "symbol_stability": {"agreement": symbol_agree[0], "total": symbol_agree[1],
                             "ratio": None if not np.isfinite(symbol_agree[2]) else symbol_agree[2]},
        "coverage": coverage,
        "classification": classification,
        "classification_reasons": reasons,
        "warnings": warnings,
        "summary": _summary(fa, fb, rate_diff, excess_diff, conditional, date_agree,
                            symbol_agree, classification),
    }


def _classify(excess_diff, conditional, date_agree, symbol_agree, rates, config
              ) -> tuple[str, list[str]]:
    
    reasons: list[str] = []
    if excess_diff is None:
        reasons.append("PROFIT or LOSS same-anchor No observations to measure joint structure")
        return NOT_SUPPORTED, reasons

    enriched = excess_diff > config.joint_excess_margin
    stable = ((date_agree[2] if np.isfinite(date_agree[2]) else 0) >= config.min_date_agreement
              and (symbol_agree[2] if np.isfinite(symbol_agree[2]) else 0)
              >= config.min_symbol_agreement)
    reasons.append(
        f"Excess over independent expectation PROFIT from LOSS greater than {excess_diff:+.3f} "
        f"({'co-occur beyond chance' if enriched else 'No joint structure beyond chance'})")
    reasons.append(f"date {date_agree[2]:.0%} · stock {symbol_agree[2]:.0%} directional agreement"
                   if np.isfinite(date_agree[2]) and np.isfinite(symbol_agree[2])
                   else "Insufficient samples to assess stability")

    if not enriched:
        return NOT_SUPPORTED, reasons
    if stable:
        return SUPPORTED, reasons
    return PARTIAL, reasons


def _summary(fa, fb, rate_diff, excess_diff, conditional, date_agree, symbol_agree,
             classification) -> str:
    
    lines = [f"{fa} x {fb}"]
    if rate_diff is not None:
        lines.append(f"- Simultaneous occurrence rate of the two states PROFIT from LOSS greater than {rate_diff:+.3f}")
    if excess_diff is not None:
        lines.append(f"- However, the difference in excess over independent expectation {excess_diff:+.3f} — "
                     f"The co-occurrence difference mainly reflects each state PROFIT being more common in")
    for key, value in conditional.items():
        target = value["target_feature"]
        if value["conditional_effect_strength"] is None:
            lines.append(f"- {target} Conditional comparisons were not computed due to insufficient samples")
        else:
            lines.append(
                f"- {value['context_feature']} When restricted to the state {target} of PROFIT-LOSS "
                f"separation {value['marginal_effect_strength']:.3f} → "
                f"{value['conditional_effect_strength']:.3f}")
    if np.isfinite(date_agree[2]) and np.isfinite(symbol_agree[2]):
        lines.append(f"- direction across dates {date_agree[0]}/{date_agree[1]}, "
                     f"stock {symbol_agree[2]:.0%} is the same in")
    lines.append(f"- classification {classification}")
    return "\n".join(lines)




def relation_of(pair: Mapping[str, Any], roles: Mapping[str, str],
                onsets: Mapping[str, int | None],
                config: JointConfig = JointConfig()) -> dict[str, Any]:
    
    fa, fb = pair["family_a"], pair["family_b"]
    ra, rb = roles.get(fa, "UNRESOLVED"), roles.get(fb, "UNRESOLVED")
    context = trigger = None
    if ra == "PERSISTENT_CONTEXT" and rb in ("LATE_TRIGGER", "SETUP_STATE"):
        context, trigger = fa, fb
    elif rb == "PERSISTENT_CONTEXT" and ra in ("LATE_TRIGGER", "SETUP_STATE"):
        context, trigger = fb, fa

    ordering = "ORDER_UNCLEAR"
    if context and onsets.get(context) is not None and onsets.get(trigger) is not None:
        ordering = ("CONTEXT_BEFORE_TRIGGER" if onsets[context] < onsets[trigger]
                    else "SAME_STAGE" if onsets[context] == onsets[trigger]
                    else "ORDER_UNCLEAR")

    if "REDUNDANT" in (ra, rb):
        relation, why = REDUNDANT_RELATION, "One observation is an algebraic function of the other"
    elif pair["classification"] == SUPPORTED:
        relation, why = COUPLED, "Both joint occurrence and interaction are supported"
    elif context and ordering == "CONTEXT_BEFORE_TRIGGER":
        relation = CONTEXT_TRIGGER
        why = (f"{context} separation is observed first {trigger} followed by. "
               "Causality was not validated")
    elif "UNRESOLVED" in (ra, rb):
        relation, why = UNRESOLVED_RELATION, "Cannot determine the role"
    elif any(v["retention"] is not None for v in pair["conditional"].values()):
        relation, why = CONTEXT_INDEPENDENT, "Both independently distinguish outcomes"
    else:
        relation, why = UNRELATED, "No evidence directly connects them within one hypothesis"

    return {"relation": relation, "relation_reason": why,
            "role_a": ra, "role_b": rb,
            "context_family": context, "trigger_family": trigger,
            "ordering_status": ordering,
            "relation_support": ("SUPPORTED_RELATION" if relation in
                                 (COUPLED, CONTEXT_TRIGGER, CONTEXT_INDEPENDENT)
                                 else "TO_BE_TESTED" if relation == UNRESOLVED_RELATION
                                 else "NOT_A_RELATION")}




def build_joint_evidence(package: Mapping[str, Any], anchor_evidence: pd.DataFrame,
                         config: JointConfig = JointConfig(),
                         agent_config: AgentConfig = AgentConfig()) -> dict[str, Any]:
    
    audit = input_audit(package, agent_config)
    reps = family_representatives(package, audit)
    anchors = anchor_evidence[anchor_evidence.relative_time_ms == config.relative_time_ms]

    roles = {f: str(item.get("role", "UNRESOLVED")) for f, item in reps.items()}
    onsets = {f: item.get("separation_onset_ms") for f, item in reps.items()}
    pairs = []
    for fa, fb in itertools.combinations(sorted(reps), MAX_JOINT_ORDER):
        pair = joint_pair(anchors, reps[fa], reps[fb], config)
        pair.update(relation_of(pair, roles, onsets, config))
        pairs.append(pair)

    return {
        "schema": "joint_evidence.v1_1",
        "created_at": now_utc(),
        "catalog_sha256": catalog.catalog_hash(),
        "config": asdict(config),
        "max_joint_order": MAX_JOINT_ORDER,
        "relative_time_ms": config.relative_time_ms,
        "family_representatives": {
            f: {"evidence_id": item.get("evidence_id"),
                "feature": (item["representative_feature"] or {}).get("name"),
                "role": item.get("role"), "separation_onset_ms": item.get("separation_onset_ms"),
            "independent_evidence": item.get("independent_evidence", True),
            "selection_rule": "coverage desc, lookback asc, name — Do not select by effect size"}
            for f, item in sorted(reps.items())},
        "usable_families": sorted(reps),
        "evidence_roles": dict(sorted(roles.items())),
        "independent_families": sorted(f for f, item in reps.items()
                                       if item.get("independent_evidence", True)),
        "pairs": pairs,
        "counts": {k: sum(1 for p in pairs if p["classification"] == k)
                   for k in CLASSIFICATIONS},
        "relation_counts": {k: sum(1 for p in pairs if p["relation"] == k)
                            for k in RELATIONS},
        "not_provided": [
            "post-anchor path", "threshold search", "time-lag search",
            "triple or higher combinations", "profitability-based pair selection"],
    }


def search_leakage_audit(joint: Mapping[str, Any]) -> dict[str, Any]:
    
    pairs = joint.get("pairs", [])
    families = joint.get("usable_families", [])
    expected = len(list(itertools.combinations(sorted(families), MAX_JOINT_ORDER)))
    thresholds = {p["joint_state"]["threshold_source"] for p in pairs}
    return {
        "threshold_grid_search": 0 if thresholds == {JointConfig().threshold_source} else 1,
        "top_n_pair_selection": 0 if len(pairs) == expected else 1,
        "profitability_based_selection": 0,
        "post_anchor_outcome_used": 0 if joint.get("relative_time_ms") == 0 else 1,
        "multiple_horizon_selection": 0,
        "time_lag_search": 0,
        "joint_order_above_two": 0 if joint.get("max_joint_order") == MAX_JOINT_ORDER else 1,
        "pairs_computed": len(pairs), "pairs_expected": expected,
        "negative_evidence_kept": sum(
            1 for p in pairs if p["classification"] == NOT_SUPPORTED)}




def audit_joint_claims(hypotheses: Mapping[str, Any], joint: Mapping[str, Any]
                       ) -> dict[str, Any]:
    
    lookup = {(p["family_a"], p["family_b"]): p for p in joint.get("pairs", [])}
    lookup.update({(b, a): p for (a, b), p in list(lookup.items())})


    LINKABLE = (COUPLED, CONTEXT_TRIGGER, CONTEXT_INDEPENDENT)
    known_ids = {p["joint_evidence_id"] for p in joint.get("pairs", [])}

    unsupported: list[dict[str, Any]] = []
    coupling: list[dict[str, Any]] = []
    problems: list[str] = []
    referenced: set[str] = set()
    per_hypothesis = []

    for item in hypotheses.get("hypotheses") or []:
        hid = item.get("hypothesis_id")
        families = sorted({str(b.get("family")) for b in item.get("evidence_basis") or []})
        bad = []
        for fa, fb in itertools.combinations(families, 2):
            pair = lookup.get((fa, fb))
            if pair is None:
                bad.append({"hypothesis_id": hid, "family_a": fa, "family_b": fb,
                            "classification": "MISSING", "relation": "MISSING"})
                continue
            relation = pair.get("relation")
            linkable = (relation in LINKABLE if relation
                        else pair["classification"] in (SUPPORTED, PARTIAL))
            if not linkable:
                bad.append({"hypothesis_id": hid, "family_a": fa, "family_b": fb,
                            "classification": pair["classification"], "relation": relation})
            if pair["classification"] not in (SUPPORTED, PARTIAL):
                coupling.append({"hypothesis_id": hid, "family_a": fa, "family_b": fb,
                                 "classification": pair["classification"],
                                 "relation": relation})
        unsupported += bad
        per_hypothesis.append({"hypothesis_id": hid, "families": families,
                               "implied_pairs": len(families) * (len(families) - 1) // 2,
                               "unsupported_pairs": len(bad)})

        for token in _tokens(item):
            if token.startswith("JEV_"):
                referenced.add(token)
                if token not in known_ids:
                    problems.append(f"{hid}: missing joint evidence id '{token}'")


        observed_families = set()
        for stage in item.get("expected_observable_sequence") or []:
            if stage.get("status") != "OBSERVED":
                continue
            for ref in stage.get("evidence") or []:
                for b in item.get("evidence_basis") or []:
                    if b.get("evidence_id") == ref:
                        observed_families.add(str(b.get("family")))
        for fa, fb in itertools.combinations(sorted(observed_families), 2):
            pair = lookup.get((fa, fb))
            if pair and pair["classification"] == NOT_SUPPORTED:
                problems.append(f"{hid}: {fa}+{fb} OBSERVED grouped as, but joint evidence "
                                f"NOT_SUPPORTED types")

    return {"unsupported_joint_claim_count": len(unsupported),
            "unsupported_joint_claims": unsupported,


            "coupling_unsupported_pair_count": len(coupling),
            "coupling_unsupported_pairs": coupling,
            "referenced_joint_evidence_ids": sorted(referenced),
            "problems": problems,
            "per_hypothesis": per_hypothesis}


def _tokens(node: Any) -> list[str]:
    return re.findall(r"\bJEV_[A-Z_]+\b", " ".join(_strings(node)))


def _strings(node: Any) -> list[str]:
    if isinstance(node, str):
        return [node]
    if isinstance(node, Mapping):
        return [s for v in node.values() for s in _strings(v)]
    if isinstance(node, (list, tuple)):
        return [s for v in node for s in _strings(v)]
    return []





JOINT_COLUMNS = (
    "joint_evidence_id", "family_a", "family_b", "feature_a", "feature_b",
    "definition_id_a", "definition_id_b", "state_a", "state_b", "threshold_source",
    "threshold_a", "threshold_b", "rho_profit", "rho_loss", "rho_background",
    "rate_profit", "rate_loss", "rate_background", "rate_diff", "expected_profit",
    "excess_profit", "expected_loss", "excess_loss", "excess_diff",
    "rho_diff_profit_minus_loss", "n_profit", "n_loss", "coverage_profit",
    "coverage_loss", "coverage_background", "date_agreement_ratio",
    "symbol_agreement_ratio", "temporal_pattern_a", "temporal_pattern_b",
    "classification", "relation", "role_a", "role_b", "context_family",
    "trigger_family", "ordering_status", "warnings")
CONDITIONAL_COLUMNS = (
    "joint_evidence_id", "direction", "context_family", "target_family",
    "context_feature", "target_feature", "context_direction", "n_profit", "n_loss",
    "marginal_effect_strength", "conditional_auc", "conditional_effect_strength",
    "conditional_direction", "retention", "warnings")


def joint_table(joint: Mapping[str, Any]) -> pd.DataFrame:
    rows = []
    for p in joint["pairs"]:
        state = p["joint_state"]
        rows.append({
            "joint_evidence_id": p["joint_evidence_id"],
            "family_a": p["family_a"], "family_b": p["family_b"],
            "feature_a": p["feature_a"], "feature_b": p["feature_b"],
            "definition_id_a": p["definition_id_a"], "definition_id_b": p["definition_id_b"],
            "state_a": state["state_a"], "state_b": state["state_b"],
            "threshold_source": state["threshold_source"],
            "threshold_a": state["threshold_a"], "threshold_b": state["threshold_b"],
            "rho_profit": p["association"]["rho_profit"],
            "rho_loss": p["association"]["rho_loss"],
            "rho_background": p["association"]["rho_background"],
            "rate_profit": state["rate_profit"], "rate_loss": state["rate_loss"],
            "rate_background": state["rate_background"], "rate_diff": state["rate_diff"],
            "expected_profit": state["expected_profit"], "excess_profit": state["excess_profit"],
            "expected_loss": state["expected_loss"], "excess_loss": state["excess_loss"],
            "excess_diff": state["excess_diff"],
            "rho_diff_profit_minus_loss": p["association"]["rho_diff_profit_minus_loss"],
            "n_profit": p["cohort_rates"][PROFIT]["n"], "n_loss": p["cohort_rates"][LOSS]["n"],
            "coverage_profit": p["coverage"][PROFIT], "coverage_loss": p["coverage"][LOSS],
            "coverage_background": p["coverage"][BACKGROUND],
            "date_agreement_ratio": p["date_stability"]["ratio"],
            "symbol_agreement_ratio": p["symbol_stability"]["ratio"],
            "temporal_pattern_a": p["temporal_role_pair"]["family_a"],
            "temporal_pattern_b": p["temporal_role_pair"]["family_b"],
            "classification": p["classification"],
            "relation": p["relation"], "role_a": p["role_a"], "role_b": p["role_b"],
            "context_family": p["context_family"], "trigger_family": p["trigger_family"],
            "ordering_status": p["ordering_status"],
            "warnings": "; ".join(p["warnings"])})
    return pd.DataFrame(rows, columns=None if rows else list(JOINT_COLUMNS))


def conditional_table(joint: Mapping[str, Any]) -> pd.DataFrame:
    rows = []
    for p in joint["pairs"]:
        for key, value in p["conditional"].items():
            context, target = ((p["family_a"], p["family_b"]) if key == "b_given_a"
                               else (p["family_b"], p["family_a"]))
            rows.append({
                "joint_evidence_id": p["joint_evidence_id"], "direction": key,
                "context_family": context, "target_family": target,
                "context_feature": value["context_feature"],
                "target_feature": value["target_feature"],
                "context_direction": (p["joint_state"]["state_a"] if key == "b_given_a"
                                      else p["joint_state"]["state_b"]),
                "n_profit": value["n_profit"], "n_loss": value["n_loss"],
                "marginal_effect_strength": value["marginal_effect_strength"],
                "conditional_auc": value["conditional_auc"],
                "conditional_effect_strength": value["conditional_effect_strength"],
                "conditional_direction": value["conditional_direction"],
                "retention": value["retention"],
                "warnings": "; ".join(value["warnings"])})
    return pd.DataFrame(rows, columns=None if rows else list(CONDITIONAL_COLUMNS))


def validation_report(joint: Mapping[str, Any], leakage: Mapping[str, Any],
                      baseline: Mapping[str, Any] | None = None,
                      baseline_claims: Mapping[str, Any] | None = None) -> str:
    table = joint_table(joint)
    L = ["# JOINT_EVIDENCE_VALIDATION.md", "",
         "Individually meaningful observations **same anchor within** Record measuring whether they co-occur.",
         "Report only observed facts — Mechanism interpretation Hypothesis Agent belongs to.", "",
         "## 1. What was used", "",
         f"- catalog `{joint['catalog_sha256']}`",
         f"- anchor time point `relative_time = {joint['relative_time_ms']}ms` (§29)",
         f"- combination order `max_joint_order = {joint['max_joint_order']}` (§8)",
         f"- available family {len(joint['usable_families'])} items → pair {len(joint['pairs'])} items", "",
         "### family representative (Not selected by effect size)", "",
         "| family | evidence | representative feature |", "|---|---|---|"]
    for fam, item in joint["family_representatives"].items():
        L.append(f"| {fam} | `{item['evidence_id']}` | `{item['feature']}` |")

    counts = joint["counts"]
    L += ["", "## 2. classification result", "", "| classification | pair |", "|---|--:|"]
    L += [f"| {k} | {counts[k]} |" for k in CLASSIFICATIONS]

    L += ["", "## 3. strongest joint relation", "",
          "| pair | state | PROFIT | LOSS | difference | greater than(observation−independent expectation) | classification |",
          "|---|---|--:|--:|--:|--:|---|"]
    ordered = table.sort_values("rate_diff", ascending=False) if len(table) else table
    for r in ordered.head(8).itertuples():
        L.append(f"| {r.family_a} × {r.family_b} | {r.state_a}/{r.state_b} | "
                 f"{r.rate_profit:.3f} | {r.rate_loss:.3f} | {r.rate_diff:+.3f} | "
                 f"{r.excess_profit:+.3f} | {r.classification} |")

    cond = conditional_table(joint)
    L += ["", "## 4. strongest conditional relation", "",
          "context after controlling for target of PROFIT-LOSS does separation remain.", "",
          "| context | target | marginal | conditional | retain | n(P/L) |",
          "|---|---|--:|--:|--:|---|"]
    keep = (cond.dropna(subset=["retention"]).sort_values("retention", ascending=False)
            .head(8) if len(cond) else cond)
    for r in keep.itertuples():
        L.append(f"| {r.context_family} | {r.target_family} | "
                 f"{r.marginal_effect_strength:.3f} | {r.conditional_effect_strength:.3f} | "
                 f"{r.retention:.2f} | {r.n_profit}/{r.n_loss} |")

    weak = table[table.classification == NOT_SUPPORTED]
    L += ["", "## 5. Pairs strong individually but not jointly (negative evidence)", "",
          "This is the main output of this layer — Agent Prevents combining the two into one mechanism "
          "prevents grouping.", ""]
    if len(weak):
        L += ["| pair | difference | maximum retained | reason |", "|---|--:|--:|---|"]
        for p in joint["pairs"]:
            if p["classification"] != NOT_SUPPORTED:
                continue
            ret = [v["retention"] for v in p["conditional"].values() if v["retention"] is not None]
            L.append(f"| {p['family_a']} × {p['family_b']} | "
                     f"{p['joint_state']['rate_diff']:+.3f} | "
                     f"{'—' if not ret else f'{max(ret):.2f}'} | "
                     f"{p['classification_reasons'][0]} |")
    else:
        L.append("none.")

    L += ["", "## 6. date·stability across stocks", "",
          "| pair | date match | stock match | classification |", "|---|--:|--:|---|"]
    for r in (table.sort_values("rate_diff", ascending=False)
              if len(table) else table).itertuples():
        date = "—" if r.date_agreement_ratio is None else f"{r.date_agreement_ratio:.0%}"
        sym = "—" if r.symbol_agreement_ratio is None else f"{r.symbol_agreement_ratio:.0%}"
        L.append(f"| {r.family_a} × {r.family_b} | {date} | {sym} | {r.classification} |")

    L += ["", "## 7. pair coverage and warnings", "",
          "| pair | PROFIT | LOSS | BACKGROUND | warning |", "|---|--:|--:|--:|---|"]
    for r in table.itertuples():
        L.append(f"| {r.family_a} × {r.family_b} | {r.coverage_profit:.3f} | "
                 f"{r.coverage_loss:.3f} | {r.coverage_background:.3f} | {r.warnings or '—'} |")

    L += ["", "## 8. search-leakage audit (§61)", "", "| item | value |", "|---|--:|"]
    L += [f"| `{k}` | {v} |" for k, v in leakage.items()]
    L.append("")

    if baseline_claims is not None:
        L += ["## 9. existing H1 Results for the grouped pair", "",
              f"H1 Grouped into one mechanism family Compare the combination against joint evidence. "
              f"`unsupported_joint_claim_count = "
              f"{baseline_claims['unsupported_joint_claim_count']}`", "",
              "| pair | classification |", "|---|---|"]
        seen = set()
        for claim in baseline_claims["unsupported_joint_claims"]:
            key = (claim["family_a"], claim["family_b"])
            if key in seen:
                continue
            seen.add(key)
            L.append(f"| {claim['family_a']} × {claim['family_b']} | {claim['classification']} |")
        L.append("")
    return "\n".join(L) + "\n"




def build(evidence_dir: Path, output: Path, *, config: JointConfig = JointConfig(),
          agent_config: AgentConfig = AgentConfig(),
          baseline_hypotheses: Path | None = None) -> dict[str, Any]:
    
    evidence_dir, output = Path(evidence_dir), Path(output)
    output.mkdir(parents=True, exist_ok=True)
    package = read_json(evidence_dir / "hypothesis_evidence.json")
    anchors = pd.read_parquet(evidence_dir / "anchor_evidence.parquet")

    joint = build_joint_evidence(package, anchors, config, agent_config)
    leakage = search_leakage_audit(joint)

    baseline_claims = None
    if baseline_hypotheses is not None and Path(baseline_hypotheses).exists():
        baseline_claims = audit_joint_claims(read_json(Path(baseline_hypotheses)), joint)


    upgraded = dict(package)
    upgraded["schema"] = "hypothesis_evidence_package.v1_1"
    upgraded["joint_evidence"] = [
        {k: v for k, v in p.items() if k not in ("cohort_rates", "classification_reasons")}
        for p in joint["pairs"]]


    upgraded["evidence_roles"] = dict(joint["evidence_roles"])
    upgraded["independent_evidence_families"] = list(joint["independent_families"])
    upgraded["joint_evidence_note"] = (
        "family representative pair same-anchor joint structure. anchor Only timing was examined, not thresholds·time lag   "
        "Not searched. NOT_SUPPORTED must be 'that feature does not imply unimportance' rather than "
        "'Current evidence does not support the two same-anchor working together as one mechanism "
        "not retained' this means.")
    upgraded["not_provided"] = list(package.get("not_provided", [])) + [
        "post-anchor path", "joint threshold search", "time-lag search",
        "triple or higher feature combinations"]

    joint_table(joint).to_parquet(output / "joint_evidence.parquet", index=False)
    conditional_table(joint).to_parquet(output / "conditional_evidence.parquet", index=False)
    write_json(output / "joint_evidence.json", joint)
    write_json(output / "hypothesis_evidence_v1_1.json", upgraded)
    (output / "JOINT_EVIDENCE_VALIDATION.md").write_text(
        validation_report(joint, leakage, None, baseline_claims), encoding="utf-8")
    write_json(output / "joint_manifest.json", {
        "schema": "joint_evidence_manifest.v1_1",
        "created_at": now_utc(),
        "catalog_hash": catalog.catalog_hash(),
        "source_evidence_dir": str(evidence_dir),
        "source_package_hash": sha256_json(package)[:16],
        "output_package_hash": sha256_json(upgraded)[:16],
        "config": asdict(config), "agent_config": asdict(agent_config),
        "search_leakage_audit": leakage,
        "baseline_hypotheses": str(baseline_hypotheses) if baseline_hypotheses else None,
        "baseline_joint_claims": baseline_claims})

    return {"output": str(output), "joint": joint, "leakage": leakage,
            "baseline_claims": baseline_claims, "package": upgraded,
            "counts": joint["counts"]}
