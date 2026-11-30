from __future__ import annotations

from typing import Any, Mapping

import pandas as pd

from . import ledger, outcome


SCHEMA_VERSION = "path_alignment.v3"




















MOVE_DEAD_ZONE_BPS = 1.0
SHARE_TIE_BAND = 0.05
FILL_RATE_HIGH = 0.2
ALIGNED_MIN_HITS = 5
CONTRADICTED_MAX_HITS = 2

ALIGNED, PARTIAL, CONTRADICTED = "ALIGNED", "PARTIAL", "CONTRADICTED"
NOT_MEASURABLE = "NOT_MEASURABLE"

MOVE_VALUES = ("POSITIVE", "NEGATIVE", "NEUTRAL")




BID_MOVE_VALUES = ("NEGATIVE", "NEUTRAL", "POSITIVE_UNDER_COST", "POSITIVE_OVER_COST")



SLIPPAGE_VALUES = ("NEGATIVE", "NEUTRAL")
COMPARE_VALUES = ("MORE", "SAME", "LESS")
LOSS_KIND_VALUES = ("PERSISTENT_ADVERSE", "ROSE_THEN_LOST", "MIXED")
RATE_VALUES = ("HIGH", "LOW")


FIELDS: dict[str, tuple[str, ...]] = {

    "bid_move_bps": BID_MOVE_VALUES,

    "fill_slippage_bps": SLIPPAGE_VALUES,

    "fill_rate": RATE_VALUES,

    "fill_spread_selection": COMPARE_VALUES,

    "fill_opportunity_selection": COMPARE_VALUES,

    "loss_kind": LOSS_KIND_VALUES,
}






FAVOURABLE = {
    "bid_move_bps": "POSITIVE_OVER_COST",
    "fill_slippage_bps": "NEUTRAL",
    "fill_spread_selection": "MORE",
    "fill_opportunity_selection": "MORE",
    "loss_kind": "ROSE_THEN_LOST",
}


def _median(frame: pd.DataFrame, column: str) -> float | None:
    if column not in frame.columns:
        return None
    values = pd.to_numeric(frame[column], errors="coerce")
    values = values.loc[values.notna()]
    return float(values.median()) if len(values) else None


def _mean(frame: pd.DataFrame, column: str) -> float | None:
    
    if column not in frame.columns:
        return None
    values = pd.to_numeric(frame[column], errors="coerce")
    values = values.loc[values.notna()]
    return float(values.mean()) if len(values) else None


def _bid_move(value: float | None) -> str | None:
    
    if value is None:
        return None
    if value > ledger.FEE_BPS:
        return "POSITIVE_OVER_COST"
    if value > 0:
        return "POSITIVE_UNDER_COST"
    if value < 0:
        return "NEGATIVE"
    return "NEUTRAL"


def _move(value: float | None) -> str | None:
    if value is None:
        return None
    if value > MOVE_DEAD_ZONE_BPS:
        return "POSITIVE"
    if value < -MOVE_DEAD_ZONE_BPS:
        return "NEGATIVE"
    return "NEUTRAL"


def observe(frame: pd.DataFrame, *, unfilled_available: bool = True) -> dict[str, Any]:
    
    if not len(frame) or "status" not in frame.columns:
        return {name: None for name in FIELDS}
    status = frame["status"].astype(str)
    filled = frame.loc[status.eq(ledger.FILLED)]
    unfilled = frame.loc[status.eq(ledger.UNFILLED)]
    decisions = int(len(filled)) + int(len(unfilled))
    usable_unfilled = unfilled_available and len(unfilled) > 0

    def compare(left: float | None, right: float | None) -> str | None:
        if left is None or right is None:
            return None
        gap = left - right
        return ("MORE" if gap > MOVE_DEAD_ZONE_BPS
                else "LESS" if gap < -MOVE_DEAD_ZONE_BPS else "SAME")

    loss_kind = None
    if "diagnostic_cohort" in filled.columns and len(filled):
        cohorts = filled["diagnostic_cohort"].astype(str)
        never = int(cohorts.eq(outcome.PERSISTENT_ADVERSE).sum())
        rose = int(cohorts.isin((outcome.COST_INSUFFICIENT,
                                 outcome.EARLY_RECOVERY_LATE_REVERSAL)).sum())
        if never + rose:
            share = never / (never + rose)
            loss_kind = ("PERSISTENT_ADVERSE" if share > 0.5 + SHARE_TIE_BAND
                         else "ROSE_THEN_LOST" if share < 0.5 - SHARE_TIE_BAND else "MIXED")

    return {
        "bid_move_bps": _bid_move(_mean(filled, "bid_move_bps")),
        "fill_slippage_bps": _move(_median(filled, "fill_slippage_bps")),
        "fill_rate": (("HIGH" if len(filled) / decisions > FILL_RATE_HIGH else "LOW")
                      if decisions and usable_unfilled else None),
        "fill_spread_selection": (compare(_median(filled, "spread_bps"),
                                          _median(unfilled, "spread_bps"))
                                  if usable_unfilled else None),
        "fill_opportunity_selection": (
            compare(_median(filled, "max_favorable_gross_bps"),
                    _median(unfilled, "counterfactual_max_favorable_gross_bps"))
            if usable_unfilled else None),
        "loss_kind": loss_kind,
    }


def evaluate(frame: pd.DataFrame,
             prediction: Mapping[str, Any] | None) -> dict[str, Any] | None:
    
    if not isinstance(prediction, Mapping) or not prediction:
        return None
    actual = observe(frame)
    items = []
    hits = measurable = 0
    for name in FIELDS:
        predicted = prediction.get(name)
        observed = actual.get(name)
        hit = None if (predicted is None or observed is None) else bool(predicted == observed)
        if hit is not None:
            measurable += 1
            hits += int(hit)
        items.append({"field": name, "predicted": predicted, "actual": observed, "hit": hit})
    scored = [item for item in items if item["hit"] is not None
              and item["field"] in FAVOURABLE]
    optimism = {
        "fields": len(scored),
        "predicted_favourable": sum(1 for item in scored
                                    if item["predicted"] == FAVOURABLE[item["field"]]),
        "actual_favourable": sum(1 for item in scored
                                 if item["actual"] == FAVOURABLE[item["field"]]),
        "note": "How much predictions favor favorable outcomes. Separate from accuracy and not used for selection",
    }
    if not measurable:
        verdict = NOT_MEASURABLE
    elif hits >= ALIGNED_MIN_HITS:
        verdict = ALIGNED
    elif hits <= CONTRADICTED_MAX_HITS:
        verdict = CONTRADICTED
    else:
        verdict = PARTIAL
    return {
        "schema": SCHEMA_VERSION,
        "items": items,
        "hit_count": hits,
        "measurable_count": measurable,
        "total": len(FIELDS),
        "verdict": verdict,
        "optimism": optimism,
        "thresholds": {
            "move_dead_zone_bps": MOVE_DEAD_ZONE_BPS,
            "bid_move_dead_zone_bps": 0.0,
            "bid_move_cost_bps": ledger.FEE_BPS,
            "share_tie_band": SHARE_TIE_BAND,
            "fill_rate_high": FILL_RATE_HIGH,
            "aligned_min_hits": ALIGNED_MIN_HITS,
            "contradicted_max_hits": CONTRADICTED_MAX_HITS,
        },
        "note": "Alignment is recorded. Discovery selection uses net_bps_total only one metric",
    }
