from __future__ import annotations

from collections import Counter
from itertools import combinations
import hashlib
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd

from . import catalog, metrics
from .config import MIN_DECISIONS, MIN_DECISION_FRACTION, QUANTILES, sha256_json
from .ledger import FILLED, UNFILLED, threshold_column
from .metrics import Metrics
from .outcome import (COHORTS, COST_INSUFFICIENT, EARLY_RECOVERY_LATE_REVERSAL,
                      FAILURE_COHORTS, NET_RECOVERY, PERSISTENT_ADVERSE)


ROUTE_ENTRY = "ENTRY_GUARD"
ROUTE_FIXED_EXIT = "FIXED_EXIT_DIAGNOSTIC"
ROUTE_COST = "OUT_OF_LOOP_COST_RESEARCH"
ROUTE_REFUTED = "HYPOTHESIS_REFUTED"
ROUTE_NOTHING = "NO_FAILING_DECISIONS"

ROUTE_BY_COHORT = {
    PERSISTENT_ADVERSE: ROUTE_ENTRY,
    EARLY_RECOVERY_LATE_REVERSAL: ROUTE_FIXED_EXIT,
    COST_INSUFFICIENT: ROUTE_COST,
}


REFUTED_RECOVERY_RATE = 0.01
REFUTED_ADVERSE_RATE = 0.90

DEFAULT_SHORTLIST = 10
MIN_SEPARATION = 0.0
RETENTION_BOUNDS = (0.0, 1.0)
PAIRWISE_SEED_LIMIT = 16
COHORT_SELECTION = "COHORT"
FIXED_EXIT_NET_SELECTION = "FIXED_EXIT_NET"


def route(frame: pd.DataFrame, *, recovery_rate: float = REFUTED_RECOVERY_RATE,
          adverse_rate: float = REFUTED_ADVERSE_RATE) -> dict[str, Any]:
    
    filled = frame.loc[frame["status"].eq(FILLED)] if len(frame) else frame
    counts = Counter(str(v) for v in filled["cohort"]) if len(filled) else Counter()
    total = sum(counts[c] for c in COHORTS)

    verdict: dict[str, Any] = {"refuted": False, "fills": total}
    if total:
        recovered = counts[NET_RECOVERY] / total
        adverse = counts[PERSISTENT_ADVERSE] / total
        verdict.update({
            "recovery_rate": recovered, "persistent_adverse_rate": adverse,
            "thresholds": {"recovery_below": recovery_rate, "adverse_above": adverse_rate},
            "refuted": bool(recovered < recovery_rate and adverse > adverse_rate),
        })
        verdict["reason"] = ("No predicted movement. Not a timing issue"
                             if verdict["refuted"] else
                             "Some fills recover enough to be selected by a guard")

    failures = {c: counts[c] for c in FAILURE_COHORTS}
    if not total:
        primary = ROUTE_NOTHING
    elif verdict["refuted"]:
        primary = ROUTE_REFUTED
    elif not any(failures.values()):
        primary = ROUTE_NOTHING
    else:
        primary = ROUTE_BY_COHORT[max(failures, key=lambda c: failures[c])]

    return {"route": primary, "cohort_counts": dict(counts), "failures": failures,
            "verdict": verdict,
            "decision_sha256": sha256_json({"counts": dict(counts), "route": primary})[:16]}




def guard_mask(frame: pd.DataFrame, expression: Mapping[str, Any]) -> np.ndarray:
    
    feature = str(expression["feature"])
    column = threshold_column(feature, float(expression["quantile"]))
    if feature not in frame.columns or column not in frame.columns:
        raise KeyError(f"in the ledger {feature} or {column} is missing")
    values = pd.to_numeric(frame[feature], errors="coerce").to_numpy(dtype=float)
    cut = pd.to_numeric(frame[column], errors="coerce").to_numpy(dtype=float)
    usable = np.isfinite(values) & np.isfinite(cut)
    keep = values <= cut if str(expression["operator"]) == "<=" else values >= cut
    return usable & keep


def _mask_fingerprint(keep: np.ndarray) -> str:
    
    bits = np.packbits(np.asarray(keep, dtype=bool), bitorder="little").tobytes()
    size = int(len(keep)).to_bytes(8, byteorder="little", signed=False)
    return hashlib.sha256(size + bits).hexdigest()[:16]


def _selection_masks(frame: pd.DataFrame, selection_target: str) -> tuple[np.ndarray, np.ndarray]:
    
    filled = frame["status"].eq(FILLED).to_numpy()
    net = pd.to_numeric(frame.get("net_bps"), errors="coerce").to_numpy(dtype=float)
    if selection_target == FIXED_EXIT_NET_SELECTION:
        observed = filled & np.isfinite(net)
        unfilled = frame["status"].eq(UNFILLED).to_numpy()
        return observed & (net > 0.0), (observed & (net <= 0.0)) | unfilled
    if selection_target == COHORT_SELECTION:
        cohort = frame["cohort"].to_numpy() if "cohort" in frame.columns else np.array([""] * len(frame))
        return filled & (cohort == NET_RECOVERY), filled & (cohort == PERSISTENT_ADVERSE)
    raise ValueError(f"Unknown entry guard selection target: {selection_target}")


def guard_candidates(frame: pd.DataFrame, manifest: Mapping[str, Any],
                     parent: Metrics | None = None,
                     axes: Sequence[str] | None = None,
                     quantiles: Sequence[float] = QUANTILES,
                     selection_target: str = COHORT_SELECTION) -> list[dict[str, Any]]:
    
    parent = parent or metrics.measure(frame, manifest)
    axes = tuple(axes or catalog.guard_axes())



    metric_columns = [name for name in (
        "contract_id", "symbol", "date", "entry_tick", "exit_tick", "episode_index",
        "status", "net_bps", "gross_bps",
    ) if name in frame]
    metric_frame = frame.loc[:, metric_columns].copy()
    filled = frame["status"].eq(FILLED).to_numpy()
    net = pd.to_numeric(frame.get("net_bps"), errors="coerce").to_numpy(dtype=float)
    recovery, adverse = _selection_masks(frame, selection_target)




    seen: dict[str, str] = {}
    duplicates: list[dict[str, str]] = []
    out: list[dict[str, Any]] = []
    for feature in axes:
        if feature not in frame.columns:
            continue
        for quantile in quantiles:
            if threshold_column(feature, quantile) not in frame.columns:
                continue
            for operator in ("<=", ">="):
                expression = {"feature": feature, "operator": operator,
                              "quantile": float(quantile),
                              "threshold_policy": "prior_valid_day_per_symbol",
                              "decision_time": "same_tick",
                              "uses_current_or_past_only": True}
                keep = guard_mask(frame.loc[:, [feature, threshold_column(feature, quantile)]],
                                  expression)
                fingerprint = _mask_fingerprint(keep)
                candidate_id = f"{feature}|{operator}|q{quantile:.2f}"
                if fingerprint in seen:
                    duplicates.append({"candidate_id": candidate_id,
                                       "same_as": seen[fingerprint]})
                    continue
                seen[fingerprint] = candidate_id


                scored = metrics.measure_masked_screening(metric_frame, keep, manifest)
                kept_net = net[keep & filled]
                removed_net = net[~keep & filled]
                out.append({
                    "candidate_id": candidate_id,
                    "expression": expression,
                    "selection_target": selection_target,
                    "metrics": scored,
                    "recovery_retention": float(keep[recovery].mean()) if recovery.any() else 0.0,
                    "adverse_retention": float(keep[adverse].mean()) if adverse.any() else 0.0,
                    "decision_retention": float(keep.mean()) if len(keep) else 0.0,

                    "kept": _side(kept_net),
                    "removed": _side(removed_net),
                    "delta_total_net_bps": float(scored.total_net_bps - parent.total_net_bps),
                    "delta_bps_per_decision": _delta(scored.bps_per_decision, parent.bps_per_decision),
                    "decomposition": metrics.compare(scored, parent),
                })
    for row in out:
        row["separation"] = row["recovery_retention"] - row["adverse_retention"]
        row["duplicates_removed"] = duplicates
    return out


def guard_pair_candidates(frame: pd.DataFrame, manifest: Mapping[str, Any],
                          candidates: Sequence[Mapping[str, Any]],
                          parent: Metrics | None = None,
                          *, seed_limit: int = PAIRWISE_SEED_LIMIT,
                          selection_target: str = COHORT_SELECTION) -> list[dict[str, Any]]:
    
    parent = parent or metrics.measure(frame, manifest)
    low, high = RETENTION_BOUNDS
    eligible = [row for row in candidates
                if isinstance(row.get("expression"), Mapping)
                and float(row.get("separation") or 0.0) > MIN_SEPARATION
                and low <= float(row.get("decision_retention") or 0.0) <= high]

    eligible.sort(key=lambda row: (-float(row.get("separation") or 0.0),
                                   str(row.get("candidate_id") or "")))
    seeds = eligible[:max(0, int(seed_limit))]
    if len(seeds) < 2:
        return []

    metric_columns = [name for name in (
        "contract_id", "symbol", "date", "entry_tick", "exit_tick", "episode_index",
        "status", "net_bps", "gross_bps",
    ) if name in frame]
    metric_frame = frame.loc[:, metric_columns].copy()
    filled = frame["status"].eq(FILLED).to_numpy()
    net = pd.to_numeric(frame.get("net_bps"), errors="coerce").to_numpy(dtype=float)
    recovery, adverse = _selection_masks(frame, selection_target)
    masks = {
        str(row["candidate_id"]): guard_mask(frame, row["expression"])
        for row in seeds
    }

    seen = {_mask_fingerprint(mask) for mask in masks.values()}
    out: list[dict[str, Any]] = []
    for left, right in combinations(seeds, 2):
        left_id, right_id = str(left["candidate_id"]), str(right["candidate_id"])
        keep = masks[left_id] & masks[right_id]
        fingerprint = _mask_fingerprint(keep)
        if fingerprint in seen:
            continue
        seen.add(fingerprint)
        scored = metrics.measure_masked_screening(metric_frame, keep, manifest)
        kept_net = net[keep & filled]
        removed_net = net[~keep & filled]
        expressions = [dict(left["expression"]), dict(right["expression"])]
        out.append({
            "candidate_id": f"{left_id}&&{right_id}",
            "expressions": expressions,
            "candidate_kind": "PAIRWISE_ENTRY_GUARD",
            "selection_target": selection_target,
            "metrics": scored,
            "recovery_retention": float(keep[recovery].mean()) if recovery.any() else 0.0,
            "adverse_retention": float(keep[adverse].mean()) if adverse.any() else 0.0,
            "decision_retention": float(keep.mean()) if len(keep) else 0.0,
            "kept": _side(kept_net),
            "removed": _side(removed_net),
            "delta_total_net_bps": float(scored.total_net_bps - parent.total_net_bps),
            "delta_bps_per_decision": _delta(scored.bps_per_decision, parent.bps_per_decision),
            "decomposition": metrics.compare(scored, parent),
        })
    for row in out:
        row["separation"] = row["recovery_retention"] - row["adverse_retention"]
    return out


def _side(values: np.ndarray) -> dict[str, Any]:
    finite = values[np.isfinite(values)]
    if not len(finite):
        return {"fills": 0, "mean_net_bps": None, "positive_share": None}
    return {"fills": int(len(finite)), "mean_net_bps": float(finite.mean()),
            "median_net_bps": float(np.median(finite)),
            "positive_share": float((finite > 0).mean())}


def _delta(left: float | None, right: float | None) -> float | None:
    return None if left is None or right is None else float(left - right)


def choose_guard(
    candidates: Sequence[Mapping[str, Any]],
    parent: Metrics,
    *,
    baseline_decisions: int,
    min_decisions: int = MIN_DECISIONS,
    min_decision_fraction: float = MIN_DECISION_FRACTION,
    shortlist: int = DEFAULT_SHORTLIST,
) -> dict[str, Any]:
    
    floor = max(int(min_decisions), int(baseline_decisions * float(min_decision_fraction)))
    reasons = Counter()
    surviving = []
    for row in candidates:
        scored: Metrics = row["metrics"]
        if scored.scorable < floor:
            reasons["BELOW_SAMPLE_FLOOR"] += 1
            continue
        if row["separation"] <= MIN_SEPARATION:
            reasons["NO_SEPARATION"] += 1
            continue
        low, high = RETENTION_BOUNDS
        if not low <= row["decision_retention"] <= high:
            reasons["RETENTION_OUT_OF_BOUNDS"] += 1
            continue
        if scored.total_net_bps <= parent.total_net_bps:
            reasons["NO_IMPROVEMENT"] += 1
            continue
        surviving.append(row)

    surviving.sort(key=lambda r: (-float(r["metrics"].total_net_bps),
                                  -float(r["metrics"].bps_per_decision or 0.0),
                                  str(r["candidate_id"])))
    top = surviving[: int(shortlist)]
    return {
        "decision_floor": floor,
        "candidates": len(candidates),
        "surviving": len(surviving),
        "rejected": dict(reasons),
        "shortlist": top,
        "shortlist_ids": [r["candidate_id"] for r in top],
        "exact": False,
        "note": "existing decision total ledger net profit and loss screening ranking. To establish this, attach the guard and recreate the same fixed-exit Backtest result",
    }


def score_on(frame: pd.DataFrame, manifest: Mapping[str, Any],
             expression: Mapping[str, Any]) -> Metrics:
    
    return metrics.measure_masked(frame, guard_mask(frame, expression), manifest)


def replication_verdict(discovery: Metrics, per_day: Sequence[Metrics],
                        *, minimum_retained_fraction: float = 0.5) -> dict[str, Any]:
    
    values = [m.bps_per_decision for m in per_day]
    usable = [v for v in values if v is not None]
    base = discovery.bps_per_decision
    if not usable or base is None:
        return {"replicates": False, "reason": "Some dates cannot be measured",
                "per_day": values, "discovery": base}
    mean = float(np.mean(usable))
    all_positive = all(v > 0.0 for v in usable)
    floor = float(minimum_retained_fraction) * base
    keeps = mean >= floor if base > 0 else mean > 0.0
    return {
        "per_day_bps_per_decision": values,
        "per_day_decisions": [m.scorable for m in per_day],
        "mean_bps_per_decision": mean,
        "discovery_bps_per_decision": base,
        "all_days_positive": all_positive,
        "retained_fraction": mean / base if base else None,
        "keeps_magnitude": bool(keeps),
        "replicates": bool(all_positive and keeps),
        "minimum_retained_fraction": float(minimum_retained_fraction),
    }
