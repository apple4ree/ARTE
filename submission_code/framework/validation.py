from __future__ import annotations

import hashlib
import dataclasses
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd

from . import capability as C, catalog, data as tickdata, grounding as G
from .config import FEE_BPS, PRIMARY_HORIZON_SECONDS, TICK_ROOT, now_utc, read_json, \
    sha256_json, write_json


SCHEMA_VERSION = "mechanism_validation.v1_1"


STATISTIC_NOTES = {
    "v1_defect_already_priced":
        "residual net of  **absolute level**was used for the verdict. The median value is -(spread+fees) because "
        "taker merely the round-trip cost floor 'movement trigger whether it completed before' cannot be measured. "
        "v2 must be trigger Pair strong and weak states **Compare prior movement and subsequent residual movement separately**do.",
    "v2_defect_incremental":
        "Verdict uses the median paired difference. Because quotes lie on a tick grid, the differences 19~24% are exactly 0 therefore "
        "the median 0 collapses to. v2 excluding ties **sign test**is the primary statistic.",
}

DISCOVERY_REPLAY, FROZEN_HOLDOUT = "DISCOVERY_REPLAY", "FROZEN_HOLDOUT"
SPLITS = (DISCOVERY_REPLAY, FROZEN_HOLDOUT)

TARGET_STATUS = ("NOT_RUN", "SUPPORTED", "NOT_SUPPORTED", "INCONCLUSIVE",
                 "INCONCLUSIVE_DUE_TO_MATCHING", "BLOCKED_BY_CAPABILITY", "INVALID_TARGET",
                 "NON_IDENTIFYING_CHECK", "INVALID_VALIDATION_STATISTIC")
PREDICTION_STATUS = ("SUPPORTED", "NOT_SUPPORTED", "INCONCLUSIVE", "NOT_RUN")
RELATION_STATUS = ("CONTEXT_AND_TRIGGER_SUPPORTED", "TRIGGER_ONLY_SUPPORTED",
                   "CONTEXT_ONLY_SUPPORTED", "NEITHER_SUPPORTED", "INCONCLUSIVE",

                   "SINGLE_STATE_SUPPORTED", "REMOVAL_CONTRADICTED")
MECHANISM_STATUS = ("IDENTIFIED", "CONSISTENT_BUT_UNIDENTIFIED", "CONTRADICTED",
                    "BLOCKED_BY_CAPABILITY")
ALREADY_PRICED_STATUS = ("RESIDUAL_MOVE_SUPPORTED", "ALREADY_PRICED_SUPPORTED",
                         "MIXED", "INCONCLUSIVE")
HYPOTHESIS_STATUS = ("MECHANISM_SUPPORTED", "REDUCED_FORM_SUPPORTED", "HYPOTHESIS_REVISE",
                     "HYPOTHESIS_REJECT", "INCONCLUSIVE", "DATA_CAPABILITY_BLOCKED")











IDENTIFIABILITY = ("DIRECTLY_TESTABLE", "REDUCED_FORM_TESTABLE", "NON_IDENTIFYING_PROXY",
                   "BLOCKED_BY_CAPABILITY", "INVALID_TARGET")


QUANTITY_KINDS = ("ABSOLUTE_LEVEL", "RELATIVE_COMPARISON", "RANK_ASSOCIATION")


EVIDENCE_TIERS = ("DISCOVERY_SUPPORTED", "INTERNAL_HOLDOUT_SUPPORTED",
                  "REPEATED_HOLDOUT_SUPPORTED", "TERMINAL_OOS_SUPPORTED",
                  "CROSS_REGIME_SUPPORTED")


CONTINUOUS_SESSION_ONLY = "CONTINUOUS_SESSION_ONLY"
FULL_CURRENT_FRAMEWORK_SESSION = "FULL_CURRENT_FRAMEWORK_SESSION"
SESSION_POLICIES = (CONTINUOUS_SESSION_ONLY, FULL_CURRENT_FRAMEWORK_SESSION)


LEDGER_USES = ("DISCOVERY", "VALIDATION", "REVISION_FEEDBACK", "FINAL_OOS", "UNUSED")


CONFIRMATORY_REVISION, DISCOVERY_REVISION = "CONFIRMATORY_REVISION", "DISCOVERY_REVISION"
REVISION_TYPES = (CONFIRMATORY_REVISION, DISCOVERY_REVISION)


MATERIAL_TIE_RATE = 0.05


@dataclass(frozen=True)
class ValidationConfig:
    


    horizon_seconds: float = float(PRIMARY_HORIZON_SECONDS)
    fee_bps: float = FEE_BPS
    profit_floor_bps: float = 10.0
    sustain_ticks: int = 10

    pre_window_seconds: float = 10.0
    bucket_minutes: int = 15

    anchor_spacing_seconds: float | None = None

    trigger_feature: str = "book_imbalance"
    context_feature: str = "vol_flow"
    quote_state_feature: str = "spread_bps"
    discovery_dates: tuple[str, ...] = ("20260316", "20260317", "20260318",
                                        "20260319", "20260320")
    holdout_dates: tuple[str, ...] = ("20260323", "20260324", "20260325",
                                      "20260326", "20260327")
    min_pairs: int = 100
    bootstrap: int = 1000
    seed: int = 0


    extra_features: tuple[str, ...] = ()

    @property
    def spacing(self) -> float:
        return self.anchor_spacing_seconds or self.horizon_seconds

    @property
    def feature_names(self) -> tuple[str, ...]:
        
        return tuple(dict.fromkeys(
            (self.trigger_feature, self.context_feature, self.quote_state_feature)
            + tuple(self.extra_features)))



_TRIGGER_ROLES = ("LATE_TRIGGER", "TRIGGER", "SETUP_STATE")
_CONTEXT_ROLES = ("PERSISTENT_CONTEXT", "SUPPORTING_STATE")


def config_for(hypothesis: Mapping[str, Any],
               base: "ValidationConfig | None" = None) -> "ValidationConfig":
    
    base = base or ValidationConfig()
    feature_of: dict[str, str] = {}
    for item in hypothesis.get("evidence_basis") or []:
        family = str(item.get("family") or "")
        feature = item.get("representative_feature")
        if family and feature and family not in feature_of:
            feature_of[family] = str(feature)

    roles = {str(k): str(v) for k, v in (hypothesis.get("evidence_roles") or {}).items()}
    trigger = next((feature_of[f] for f, r in roles.items()
                    if r in _TRIGGER_ROLES and f in feature_of), None)
    context = next((feature_of[f] for f, r in roles.items()
                    if r in _CONTEXT_ROLES and f in feature_of), None)
    if trigger is None:
        trigger = next(iter(feature_of.values()), base.trigger_feature)
    if context is None:


        context = next((v for v in feature_of.values() if v != trigger),
                       base.context_feature)
    known = [f for f in (trigger, context) if f in catalog.FEATURES]
    if len(known) < 2:
        trigger = trigger if trigger in catalog.FEATURES else base.trigger_feature
        context = context if context in catalog.FEATURES else base.context_feature
    return dataclasses.replace(base, trigger_feature=trigger, context_feature=context)




def eligible_anchors(arrays: Mapping[str, np.ndarray], config: ValidationConfig
                     ) -> np.ndarray:
    
    time_s = np.asarray(arrays["time_s"], dtype=float)
    ask1 = np.asarray(arrays["ask_price"], dtype=float)[:, 0]
    if len(time_s) < 2:
        return np.empty(0, dtype=int)
    grid = np.arange(time_s[0] + config.pre_window_seconds,
                     time_s[-1] - config.horizon_seconds, config.spacing)
    if not len(grid):
        return np.empty(0, dtype=int)
    idx = np.searchsorted(time_s, grid, side="left")
    idx = np.unique(idx[idx < len(time_s)])
    end = np.searchsorted(time_s, time_s[idx] + config.horizon_seconds, side="left")
    pre = np.searchsorted(time_s, time_s[idx] - config.pre_window_seconds, side="right") - 1
    keep = (end < len(time_s)) & (pre >= 0) & np.isfinite(ask1[idx]) & (ask1[idx] > 0)
    return idx[keep]


def anchor_frame(symbol: str, date: str, config: ValidationConfig,
                 root: Path = TICK_ROOT, *, arrays: Mapping[str, np.ndarray] | None = None,
                 values: Mapping[str, np.ndarray] | None = None) -> pd.DataFrame:
    
    if arrays is None:
        arrays, _ = tickdata.load(symbol, date, root)
    book = catalog.Book(arrays)
    ticks = eligible_anchors(arrays, config)
    if not len(ticks):
        return pd.DataFrame()
    time_s = np.asarray(arrays["time_s"], dtype=float)
    bid1 = book.bid1
    ask1 = book.ask1
    mid = book.mid
    names = config.feature_names
    values = catalog.compute_features(names, book) if values is None else values

    pre_idx = np.searchsorted(time_s, time_s[ticks] - config.pre_window_seconds,
                              side="right") - 1
    end_idx = np.searchsorted(time_s, time_s[ticks] + config.horizon_seconds, side="left")

    rows = []
    for k, t in enumerate(ticks):
        entry = float(ask1[t])
        end = int(end_idx[k])
        marks = bid1[t + 1: end + 1]
        net = (marks / entry - 1.0) * 1e4 - config.fee_bps if len(marks) else np.empty(0)
        finite = np.isfinite(net)
        best = float(np.max(net[finite])) if finite.any() else np.nan

        good = np.isfinite(net) & (net >= config.profit_floor_bps)
        run = sustained = 0
        first = -1
        for i, flag in enumerate(good):
            run = run + 1 if flag else 0
            if run >= config.sustain_ticks and not sustained:
                sustained, first = 1, i
        best_at = int(np.argmax(np.where(finite, net, -np.inf))) if finite.any() else -1
        rows.append({
            "symbol": symbol, "date": date, "tick": int(t),
            "time_s": float(time_s[t]),
            "bucket": int(time_s[t] // (config.bucket_minutes * 60)),

            "anchor_ask1": entry, "anchor_bid1": float(bid1[t]),
            "pre_move_bps": float((mid[t] / mid[int(pre_idx[k])] - 1.0) * 1e4)
            if mid[int(pre_idx[k])] > 0 else np.nan,
            **{name: float(values[name][t]) for name in names if name in values},

            "max_net_bps_s30": best,
            "sustained_success": int(sustained),
            "time_to_best_s": float(time_s[t + 1 + best_at] - time_s[t]) if best_at >= 0 else np.nan,
            "time_to_success_s": float(time_s[t + 1 + first] - time_s[t]) if first >= 0 else np.nan,
            "future_label_not_used_for_selection": True})
    return pd.DataFrame(rows)



SELECTION_BASE_COLUMNS = ("symbol", "date", "tick", "time_s", "bucket",
                          "anchor_ask1", "anchor_bid1", "pre_move_bps")


def selection_columns(config: "ValidationConfig | None" = None) -> tuple[str, ...]:
    return SELECTION_BASE_COLUMNS + (config or ValidationConfig()).feature_names


SELECTION_COLUMNS = selection_columns()
RESPONSE_COLUMNS = ("max_net_bps_s30", "sustained_success", "time_to_best_s",
                    "time_to_success_s")




def integrity_audit(frame: pd.DataFrame, plan: Mapping[str, Any],
                    config: "ValidationConfig | None" = None) -> dict[str, Any]:
    
    controls = set(plan.get("matching_variables", []))
    tested = {plan.get("trigger_feature"), plan.get("context_feature")}
    leak = sorted((controls | tested) & set(RESPONSE_COLUMNS))
    return {
        "future_selection_leakage_count": len(leak),
        "leaked_columns": leak,
        "outcome_conditioning_violation_count": int(
            bool(set(plan.get("population_filters", [])) & set(RESPONSE_COLUMNS))),
        "new_threshold_count": int(plan.get("new_thresholds", 0)),
        "new_lag_count": int(plan.get("new_lags", 0)),
        "new_horizon_count": int(plan.get("new_horizons", 0)),
        "post_result_metric_change_count": 0,
        "post_result_control_change_count": 0,
        "selection_columns": list(selection_columns(config)),
        "response_columns": list(RESPONSE_COLUMNS),
        "population": plan.get("population"),
        "anchors": int(len(frame)),
        "outcome_conditioned_population": False,
    }




def _bootstrap_median(values: np.ndarray, config: ValidationConfig) -> tuple[float, float]:
    x = np.asarray(values, dtype=float)
    x = x[np.isfinite(x)]
    if len(x) < 10:
        return np.nan, np.nan
    rng = np.random.default_rng(config.seed)
    draws = rng.integers(0, len(x), size=(config.bootstrap, len(x)))
    medians = np.median(x[draws], axis=1)
    return float(np.percentile(medians, 2.5)), float(np.percentile(medians, 97.5))


def _bootstrap_spearman(x: np.ndarray, y: np.ndarray,
                        config: ValidationConfig) -> tuple[float, float]:
    ok = np.isfinite(x) & np.isfinite(y)
    a, b = x[ok], y[ok]
    if len(a) < 100:
        return np.nan, np.nan
    rng = np.random.default_rng(config.seed)
    draws = rng.integers(0, len(a), size=(min(config.bootstrap, 400), len(a)))
    values = [_spearman(a[d], b[d]) for d in draws]
    values = np.array([v for v in values if np.isfinite(v)])
    if len(values) < 50:
        return np.nan, np.nan
    return float(np.percentile(values, 2.5)), float(np.percentile(values, 97.5))


def _sign_test(delta: np.ndarray, config: ValidationConfig) -> dict[str, Any]:
    
    d = np.asarray(delta, dtype=float)
    d = d[np.isfinite(d)]
    ties = int(np.sum(d == 0))
    nz = d[d != 0]
    if len(nz) < 100:
        return {"share_positive": np.nan, "interval_low": np.nan, "interval_high": np.nan,
                "n_effective": int(len(nz)), "tie_rate": ties / max(len(d), 1)}
    rng = np.random.default_rng(config.seed)
    share_positive = float((nz > 0).mean())


    shares = rng.binomial(len(nz), share_positive, size=config.bootstrap) / len(nz)
    return {"share_positive": share_positive,
            "interval_low": float(np.percentile(shares, 2.5)),
            "interval_high": float(np.percentile(shares, 97.5)),
            "n_effective": int(len(nz)), "tie_rate": ties / max(len(d), 1)}


def _spearman(x: np.ndarray, y: np.ndarray) -> float:
    ok = np.isfinite(x) & np.isfinite(y)
    if ok.sum() < 30 or len(np.unique(x[ok])) < 2:
        return np.nan
    return float(pd.Series(x[ok]).corr(pd.Series(y[ok]), method="spearman"))




def path_target(frame: pd.DataFrame, config: ValidationConfig, *,
                validation_id: str = "MV-H1-01", claim_id: str = "C6",
                feature: str | None = None) -> dict[str, Any]:
    
    feature = feature or config.trigger_feature
    trigger = frame[feature].to_numpy(float)
    response = frame["max_net_bps_s30"].to_numpy(float)
    rho = _spearman(trigger, response)
    success = _spearman(trigger, frame["sustained_success"].to_numpy(float))
    low, high = _bootstrap_spearman(trigger, response, config)
    return {"validation_id": validation_id, "claim_id": claim_id,
            "target_type": "PATH_TARGET", "tested": feature,
            "population_n": int(len(frame)),
            "effect_metric": "spearman(trigger, max_net_bps_s30)",
            "effect_size": rho, "secondary_effect": success,
            "interval_low": low, "interval_high": high,
            "response_median": float(np.nanmedian(response)),
            "sustained_rate": float(np.nanmean(frame["sustained_success"])),
            "expected_direction": "POSITIVE"}


def already_priced(frame: pd.DataFrame, config: ValidationConfig, *,
                   validation_id: str = "MV-H1-02", claim_id: str = "C7/C13",
                   feature: str | None = None) -> dict[str, Any]:
    
    feature = feature or config.trigger_feature
    pairs = matched_pairs(frame, feature,
                          [config.quote_state_feature], config,
                          extra_responses=("pre_move_bps",))
    if len(pairs) < config.min_pairs:
        return {"validation_id": validation_id, "claim_id": claim_id,
                "target_type": "ALREADY_PRICED_CHECK", "tested": feature,
                "n_matched_pairs": int(len(pairs)),
                "status_hint": "INCONCLUSIVE",
                "reason": f"pair count {len(pairs)} below the prespecified {config.min_pairs} below"}
    post = _sign_test(pairs.future_path_delta.to_numpy(float), config)
    pre = _sign_test(pairs.pre_move_bps_delta.to_numpy(float), config)
    return {"validation_id": validation_id, "claim_id": claim_id,
            "target_type": "ALREADY_PRICED_CHECK", "tested": feature,
            "n_matched_pairs": int(len(pairs)),
            "controls": [config.quote_state_feature],
            "effect_metric": "share of matched pairs where the stronger trigger has the "
                             "better POST residual (ties dropped)",
            "effect_size": post["share_positive"],
            "interval_low": post["interval_low"], "interval_high": post["interval_high"],
            "post_n_effective": post["n_effective"], "post_tie_rate": post["tie_rate"],
            "pre_share_positive": pre["share_positive"],
            "pre_interval_low": pre["interval_low"], "pre_interval_high": pre["interval_high"],
            "pre_n_effective": pre["n_effective"],
            "post_residual_median_bps": float(np.nanmedian(frame["max_net_bps_s30"])),
            "cost_floor_bps": float(-(np.nanmedian(frame[config.quote_state_feature])
                                      + config.fee_bps)),
            "expected_direction": "SHARE_ABOVE_HALF"}




def matched_pairs(frame: pd.DataFrame, tested: str, controls: Sequence[str],
                  config: ValidationConfig,
                  extra_responses: Sequence[str] = ()) -> pd.DataFrame:
    
    pairs = []
    for (symbol, date, bucket), group in frame.groupby(["symbol", "date", "bucket"],
                                                       sort=True):
        if len(group) < 4:
            continue
        ranked = group.copy()
        for name in [tested, *controls]:
            ranked[f"_r_{name}"] = ranked[name].rank(pct=True)
        cut = ranked[f"_r_{tested}"].median()
        high = ranked[ranked[f"_r_{tested}"] > cut]
        low = ranked[ranked[f"_r_{tested}"] <= cut]
        if high.empty or low.empty:
            continue
        used: set[int] = set()
        cols = [f"_r_{c}" for c in controls]
        low_matrix = low[cols].to_numpy(float)
        for _, row in high.iterrows():
            distance = np.abs(low_matrix - row[cols].to_numpy(float)).sum(axis=1)
            order = np.argsort(distance, kind="stable")
            choice = next((i for i in order if int(low.index[i]) not in used), None)
            if choice is None:
                break
            partner = low.iloc[choice]
            used.add(int(low.index[choice]))
            pairs.append({
                "pair_id": f"{symbol}:{date}:{bucket}:{int(row.tick)}",
                "symbol": symbol, "date": date, "bucket": bucket,
                "anchor_a": int(row.tick), "anchor_b": int(partner.tick),
                "tested_variable": tested,
                "control_distance": float(distance[choice]),
                "tested_variable_delta": float(row[tested] - partner[tested]),
                "tested_rank_delta": float(row[f"_r_{tested}"] - partner[f"_r_{tested}"]),
                "future_path_delta": float(row.max_net_bps_s30 - partner.max_net_bps_s30),
                "success_delta": int(row.sustained_success - partner.sustained_success),
                **{f"{name}_delta": float(row[name] - partner[name])
                   for name in extra_responses}})
    return pd.DataFrame(pairs)


def incremental_effect(frame: pd.DataFrame, tested: str, controls: Sequence[str],
                       validation_id: str, claim_id: str,
                       config: ValidationConfig) -> tuple[dict[str, Any], pd.DataFrame]:
    
    pairs = matched_pairs(frame, tested, controls, config)
    diagnostics = matching_diagnostics(pairs, len(frame), len(controls))
    if len(pairs) < config.min_pairs:
        return ({"validation_id": validation_id, "claim_id": claim_id,
                 "target_type": "INCREMENTAL_EFFECT_TARGET", "tested_variable": tested,
                 "controls": list(controls), "n_matched_pairs": int(len(pairs)),
                 "status_hint": "INCONCLUSIVE",
                 "matching_diagnostics": diagnostics,
                 "reason": f"pair count {len(pairs)} below the prespecified {config.min_pairs} below"},
                pairs)
    if not diagnostics["quality_ok"]:

        return ({"validation_id": validation_id, "claim_id": claim_id,
                 "target_type": "INCREMENTAL_EFFECT_TARGET", "tested_variable": tested,
                 "controls": list(controls), "n_matched_pairs": int(len(pairs)),
                 "status_hint": "INCONCLUSIVE_DUE_TO_MATCHING",
                 "matching_diagnostics": diagnostics,
                 "reason": f"Pairing quality fails the prespecified criterion "
                           f"(balance_ratio {diagnostics['balance_ratio']:.3f} > "
                           f"{MAX_BALANCE_RATIO})"},
                pairs)
    delta = pairs.future_path_delta.to_numpy(float)
    sign = _sign_test(delta, config)
    return ({"validation_id": validation_id, "claim_id": claim_id,
             "target_type": "INCREMENTAL_EFFECT_TARGET", "tested_variable": tested,
             "controls": list(controls),
             "n_matched_pairs": int(len(pairs)),

             "effect_metric": "share of matched pairs where the higher tested value has "
                              "the better future path (ties dropped)",
             "effect_size": sign["share_positive"],
             "interval_low": sign["interval_low"], "interval_high": sign["interval_high"],
             "n_effective": sign["n_effective"], "tie_rate": sign["tie_rate"],
             "median_delta_bps": float(np.nanmedian(delta)),
             "mean_delta_bps": float(np.nanmean(delta)),
             "success_delta_mean": float(pairs.success_delta.mean()),
             "match_quality": float(pairs.control_distance.median()),
             "matching_diagnostics": diagnostics,
             "expected_direction": "SHARE_ABOVE_HALF"}, pairs)




def _supported(effect: float | None, low: float | None, high: float | None,
               null: float = 0.0) -> str:
    
    if effect is None or not np.isfinite(effect) or low is None or not np.isfinite(low):
        return "INCONCLUSIVE"
    if low > null:
        return "SUPPORTED"
    if high < null:
        return "NOT_SUPPORTED"
    return "INCONCLUSIVE"


def verdict(results: Mapping[str, Any], blocks: Mapping[str, Any],
            target_roles: Mapping[str, str] | None = None,
            hypothesis_id: str = "H1",
            target_contracts: Mapping[str, Mapping[str, Any]] | None = None,
            config: "ValidationConfig | None" = None) -> dict[str, Any]:
    
    roles = dict(target_roles or {})
    targets = dict(target_contracts or TARGET_CONTRACTS)


    def named(kind: str) -> list[str]:
        return [n for n in sorted(results)
                if (targets.get(n) or {}).get("target_type") == kind]

    path_names = named("PATH_TARGET")
    priced_names = named("ALREADY_PRICED_CHECK")
    incremental = named("INCREMENTAL_EFFECT_TARGET")

    path = results.get(path_names[0], {}) if path_names else {}
    priced = results.get(priced_names[0], {}) if priced_names else {}



    trigger_feature = (targets.get(path_names[0]) or {}).get("tested") if path_names else None
    if config is not None and trigger_feature is None:
        trigger_feature = getattr(config, "trigger_feature", None)

    trigger_names = [n for n in incremental
                     if (targets.get(n) or {}).get("tested") == trigger_feature]
    context_names = [n for n in incremental if n not in trigger_names]
    if not trigger_names and incremental:
        trigger_names, context_names = incremental[:1], incremental[1:]




    trigger = (results.get(trigger_names[0], {}) if trigger_names else
               path if path_names and not incremental else {})

    contexts = [(n, results.get(n, {})) for n in context_names]
    claimed_contexts = [(n, r) for n, r in contexts
                        if roles.get(n, "CLAIMED") == "CLAIMED"]
    context_is_claimed = bool(claimed_contexts)
    if context_is_claimed:

        context = next((r for _n, r in claimed_contexts if r.get("status") == "SUPPORTED"),
                       claimed_contexts[0][1])
    else:
        context = next((r for _n, r in contexts if r.get("status") == "SUPPORTED"),
                       contexts[0][1] if contexts else {})

    prediction = path.get("status", "NOT_RUN")
    residual = priced.get("status", "INCONCLUSIVE")
    already = ("RESIDUAL_MOVE_SUPPORTED" if residual == "SUPPORTED" else
               "ALREADY_PRICED_SUPPORTED" if residual == "NOT_SUPPORTED" else
               "INCONCLUSIVE")
    t_ok = trigger.get("status") == "SUPPORTED"
    c_ok = context.get("status") == "SUPPORTED"
    if not incremental and path_names:
        relation = ("SINGLE_STATE_SUPPORTED" if t_ok else
                    "INCONCLUSIVE" if trigger.get("status") == "INCONCLUSIVE"
                    else "NEITHER_SUPPORTED")
    elif not context_is_claimed:

        relation = ("REMOVAL_CONTRADICTED" if c_ok else
                    "SINGLE_STATE_SUPPORTED" if t_ok else
                    "INCONCLUSIVE" if trigger.get("status") == "INCONCLUSIVE"
                    else "NEITHER_SUPPORTED")
    else:
        relation = ("CONTEXT_AND_TRIGGER_SUPPORTED" if t_ok and c_ok else
                    "TRIGGER_ONLY_SUPPORTED" if t_ok else
                    "CONTEXT_ONLY_SUPPORTED" if c_ok else
                    "INCONCLUSIVE" if "INCONCLUSIVE" in (trigger.get("status"),
                                                         context.get("status"))
                    else "NEITHER_SUPPORTED")
    mechanism = "BLOCKED_BY_CAPABILITY" if blocks.get("blocked") else \
        "IDENTIFIED" if blocks.get("mechanism_identified") else \
        "CONSISTENT_BUT_UNIDENTIFIED"

    if already == "ALREADY_PRICED_SUPPORTED" or prediction == "NOT_SUPPORTED":
        status, route = "HYPOTHESIS_REJECT", "END_BRANCH_OR_NEW_HYPOTHESIS"
        reason = "trigger Executable residual movement after observation is unsupported"
    elif prediction != "SUPPORTED":
        status, route = "INCONCLUSIVE", "RERUN_WITH_MORE_SUPPORT"
        reason = "The core economic prediction is inconclusive"
    elif relation == "REMOVAL_CONTRADICTED":
        status, route = "HYPOTHESIS_REVISE", "RETURN_TO_HYPOTHESIS"
        reason = ("Context removed during revision contributes on new data. That removal was incorrect")
    elif relation in ("CONTEXT_AND_TRIGGER_SUPPORTED", "SINGLE_STATE_SUPPORTED"):


        if mechanism == "IDENTIFIED":
            status, route = "MECHANISM_SUPPORTED", "DOWNSTREAM"
            reason = "observational structure·future path·and mechanism identification are both supported"
        else:
            status, route = "REDUCED_FORM_SUPPORTED", "DATA_CAPABILITY_OR_EXECUTABLE_SPEC"
            reason = ("The link between observed structure and subsequent execution paths is supported. However, the proposed mechanism "
                      f"cannot be identified using the current data ({mechanism})")
    elif relation == "TRIGGER_ONLY_SUPPORTED":
        status, route = "HYPOTHESIS_REVISE", "RETURN_TO_HYPOTHESIS"
        reason = ("Residual movement exists, but context adds no information. "
                  "CONTEXT_TRIGGER No basis to retain the structure unchanged")
    elif relation == "CONTEXT_ONLY_SUPPORTED":
        status, route = "HYPOTHESIS_REVISE", "RETURN_TO_HYPOTHESIS"
        reason = "trigger Reconsider the interpretation"
    elif relation == "NEITHER_SUPPORTED":
        status, route = "HYPOTHESIS_REVISE", "RETURN_TO_HYPOTHESIS"
        reason = "Reconsider the observational structure itself"
    else:
        status, route = "INCONCLUSIVE", "RERUN_WITH_MORE_SUPPORT"
        reason = "Insufficient pairs to assess contribution"

    return {"hypothesis_id": hypothesis_id, "prediction_status": prediction,
            "relation_status": relation,
            "mechanism_identification_status": mechanism,
            "already_priced_status": already,
            "hypothesis_status": status, "route": route, "reason": reason,
            "fresh_validation_required": status in ("HYPOTHESIS_REVISE", "HYPOTHESIS_REJECT"),
            "fresh_validation_note": (
                "Revising the hypothesis using these results turns these data into development data. "
                "The revision requires validation on a new holdout")}






DIRECT, INVERSE = "DIRECT", "INVERSE"


def _null_value(effect_metric: str) -> float:
    
    return 0.0 if effect_metric.startswith("spearman") else 0.5


def results_from_frame(frame, split: str) -> dict[str, Any]:
    
    rows = frame[(frame["split"] == split) & (frame["date"] == "ALL")]
    def scalar(value):
        if isinstance(value, np.ndarray) or isinstance(value, (list, tuple)):
            return list(value)
        return None if pd.isna(value) else value

    return {str(r["validation_id"]): {k: scalar(v) for k, v in r.items()}
            for _, r in rows.iterrows()}
TARGET_CLAIMS: dict[str, list[tuple[str, str]]] = {
    "MV-H1-01": [("C6", DIRECT)],
    "MV-H1-02": [("C7", DIRECT), ("C13", INVERSE)],
    "MV-H1-03": [("C8", DIRECT)],

    "MV-H1-04": [("STRUCTURE:CONTEXT_CONTRIBUTION", DIRECT), ("C10", INVERSE)],
}
STRUCTURE_CLAIMS = {
    "STRUCTURE:CONTEXT_CONTRIBUTION":
        "prior high TRADE_ACTIVITY context anchor after matching quote states, to future execution results "
        "contributes additionally",
}

GROUNDING_VERDICT = {
    "UNOBSERVABLE": "BLOCKED_BY_CAPABILITY",
    "UNRESOLVED_MECHANISM": "BLOCKED_BY_CAPABILITY",
    "INVALID_GROUNDING": "INVALID_TARGET",
    "GROUNDED_DIRECT": "OBSERVATIONAL_INPUT",
    "GROUNDED_DERIVED": "OBSERVATIONAL_INPUT",
}
_FLIP = {"SUPPORTED": "NOT_SUPPORTED", "NOT_SUPPORTED": "SUPPORTED"}


def claim_feedback(routing: Mapping[str, Any], results: Mapping[str, Any],
                   grounded: Mapping[str, Any],
                   include_statistics: bool = False,
                   targets: Mapping[str, Mapping[str, Any]] | None = None) -> dict[str, Any]:
    
    hypothesis = (grounded.get("hypotheses") or [{}])[0]
    texts = {c.get("claim_id"): c for c in hypothesis.get("claims") or []}


    tested: dict[str, dict[str, Any]] = {}
    mapping = target_claims(targets) if targets else TARGET_CLAIMS
    for validation_id, pairs in mapping.items():
        outcome = results.get(validation_id) or {}
        status = outcome.get("status")
        if status is None:
            continue
        for claim_id, polarity in pairs:
            resolved = _FLIP.get(status, status) if polarity == INVERSE else status
            row: dict[str, Any] = {
                "claim_id": claim_id, "status": resolved,
                "provenance": validation_id,
                "split": outcome.get("split") or routing.get("primary_split")}
            if polarity == INVERSE:
                row["note"] = (f"{validation_id} tested the opposite directional claim. "
                               f"The statistic {status} means this claim {resolved} types")
            null = _null_value(str(outcome.get("effect_metric", "")))
            if resolved == "NOT_SUPPORTED" and outcome.get("effect_size") is not None:
                if float(outcome["effect_size"]) < null:
                    row["direction"] = "OPPOSITE"
            if include_statistics:
                row["statistic"] = {"null_value": null,
                                    **{k: outcome.get(k) for k in
                                       ("effect_size", "interval_low", "interval_high",
                                        "n_matched_pairs")}}
            tested[claim_id] = row

    rows: list[dict[str, Any]] = []
    for claim_id, claim in texts.items():
        row = tested.pop(claim_id, None) or {
            "claim_id": claim_id,
            "status": GROUNDING_VERDICT.get(claim.get("grounding_status"), "NOT_TESTED"),
            "provenance": f"grounding:{claim.get('grounding_status')}"}
        row["claim"] = claim.get("claim")
        row["grounding_status"] = claim.get("grounding_status")
        rows.append(row)
    for claim_id, row in tested.items():
        row["claim"] = STRUCTURE_CLAIMS.get(claim_id, claim_id)
        rows.append(row)
    rows.sort(key=lambda r: (r["claim_id"].startswith("STRUCTURE"), r["claim_id"]))

    return {"schema": "validation_claim_feedback.v1", "created_at": now_utc(),
            "hypothesis_id": routing.get("hypothesis_id"),
            "prediction_status": routing.get("prediction_status"),
            "relation_status": routing.get("relation_status"),
            "mechanism_identification_status":
                routing.get("mechanism_identification_status"),
            "already_priced_status": routing.get("already_priced_status"),
            "hypothesis_status": routing.get("hypothesis_status"),
            "route": routing.get("route"),
            "primary_split": routing.get("primary_split"),
            "blocked_note": "BLOCKED_BY_CAPABILITY does not imply falsity. "
                            "It cannot be identified with the current data",
            "claim_feedback": rows}













STATISTIC_KINDS: dict[str, dict[str, Any]] = {
    "PATH_TARGET": {
        "claim_asks": "RANK_ASSOCIATION", "statistic_measures": "RANK_ASSOCIATION",
        "statistic": "spearman(trigger, max_net_bps_s30)", "null": 0.0,
        "structural_terms_controlled": True,
        "structural_note": "With rank correlation, absolute spread·and fee levels do not determine the correlation",
        "estimand_template": "selected without future outcomes anchor among, anchor time point "
                             "{feature} Covariation of state strength and subsequent executable paths"},
    "ALREADY_PRICED_CHECK": {
        "claim_asks": "RELATIVE_COMPARISON", "statistic_measures": "RELATIVE_COMPARISON",
        "statistic": "share of matched pairs where the stronger trigger has the better "
                     "POST residual (ties dropped)", "null": 0.5,
        "structural_terms_controlled": True,
        "structural_note": "The comparison is relative within pairs -(spread+fees) so the floor cancels on both sides",
        "estimand_template": "Within pairs matched by strata and controls {feature} the stronger side "
                             "**subsequent residual**is it better. the same pair **prior movement**consider separately"},
    "INCREMENTAL_EFFECT_TARGET": {
        "claim_asks": "RELATIVE_COMPARISON", "statistic_measures": "RELATIVE_COMPARISON",
        "statistic": "share of matched pairs where the higher tested value has the better "
                     "future path (ties dropped)", "null": 0.5,
        "structural_terms_controlled": True,
        "structural_note": "A sign test excluding ties. Due to the tick grid, the median 0 is forced to",
        "estimand_template": "within control-matched pairs {feature} the future path on the higher side "
                             "fraction that is better"},
    "NOT_TESTABLE": {
        "claim_asks": "RELATIVE_COMPARISON", "statistic_measures": None,
        "statistic": None, "null": None, "structural_terms_controlled": None,
        "structural_note": "Cannot test with the current data",
        "estimand_template": "{claim}"},
}


GROUNDING_TO_TARGET = {
    "VALIDATION_TARGET": ("DIRECTLY_TESTABLE", None),
    "UNRESOLVED_MECHANISM": ("BLOCKED_BY_CAPABILITY", "NOT_TESTABLE"),
    "UNOBSERVABLE": ("BLOCKED_BY_CAPABILITY", "NOT_TESTABLE"),
    "INVALID_GROUNDING": ("INVALID_TARGET", "NOT_TESTABLE"),
}


def build_targets(grounded: Mapping[str, Any], config: "ValidationConfig",
                  hypothesis_id: str | None = None) -> dict[str, dict[str, Any]]:
    
    items = grounded.get("hypotheses") or []
    if not items:
        return {}
    hypothesis = items[0]
    name = hypothesis_id or hypothesis.get("hypothesis_id") or "H"
    trigger, context = config.trigger_feature, config.context_feature

    targets: dict[str, dict[str, Any]] = {}
    index = 0
    for claim in hypothesis.get("claims") or []:
        status = str(claim.get("grounding_status"))
        if status not in GROUNDING_TO_TARGET:
            continue
        index += 1
        identifiability, forced = GROUNDING_TO_TARGET[status]



        if status == "UNRESOLVED_MECHANISM" and not (claim.get("missing_capability") or []):
            identifiability, forced = "DIRECTLY_TESTABLE", None
        kind = forced or _statistic_for(claim, trigger, context)
        spec = STATISTIC_KINDS[kind]
        feature = trigger if kind != "INCREMENTAL_EFFECT_TARGET" else \
            _tested_feature(claim, trigger, context)
        cost_floor = dominates_cost_floor(feature)
        targets[f"MV-{name}-{index:02d}"] = {
            "claim_id": claim.get("claim_id"),
            "claim": claim.get("claim_text") or claim.get("claim"),
            "claim_type": claim.get("claim_type"),
            "target_type": kind,
            "tested": feature,
            "estimand": spec["estimand_template"].format(
                feature=feature, claim=claim.get("claim_text") or claim.get("claim")),
            "claim_asks": spec["claim_asks"],
            "statistic": spec["statistic"],
            "statistic_measures": spec["statistic_measures"],
            "null": spec["null"],
            "identifiability": identifiability,
            "structural_terms_controlled": (False if cost_floor
                                            else spec["structural_terms_controlled"]),
            "structural_note": (
                f"`{feature}` is already subtracted from the outcome metric. Using this "
                "remeasures the cost floor rather than predicts the future"
                if cost_floor else spec["structural_note"]),
            "population_outcome_conditioned": False,
            "required_capabilities": [c for c in
                                      (claim.get("missing_capability"),
                                       claim.get("catalog_feature")) if c],
        }
    return targets









TESTABLE_CLAIM_TYPES = ("PREDICTED_CONSEQUENCE", "ALTERNATIVE_EXPLANATION")


_ALREADY_PRICED = ("already", "all before", "all completed", "incorporated", "no longer remains")
_MATCHED = ("after matching", "control", "additional", "additionally")


def _statistic_for(claim: Mapping[str, Any], trigger: str, context: str) -> str:
    
    text = str(claim.get("claim_text") or claim.get("claim") or "")
    if any(word in text for word in _ALREADY_PRICED):
        return "ALREADY_PRICED_CHECK"


    if str(claim.get("claim_type")) == "ALTERNATIVE_EXPLANATION":
        return "INCREMENTAL_EFFECT_TARGET"
    if any(word in text for word in _MATCHED):
        return "INCREMENTAL_EFFECT_TARGET"
    return "PATH_TARGET"


def _tested_feature(claim: Mapping[str, Any], trigger: str, context: str) -> str:
    
    named = claim.get("catalog_feature")
    if named and str(named) in catalog.FEATURES:
        return str(named)
    text = str(claim.get("claim_text") or claim.get("claim") or "")


    context_family = (E_family(context) if context else None)
    if context_family and context_family in text:
        return context
    return trigger





COST_FLOOR_FAMILIES = ("SPREAD",)


def dominates_cost_floor(feature: str | None) -> bool:
    
    return bool(feature) and E_family(str(feature)) in COST_FLOOR_FAMILIES


def E_family(feature: str) -> str | None:
    from .evidence import family_of
    spec = catalog.FEATURES.get(feature)
    return family_of(spec) if spec else None



TARGET_CONTRACTS: dict[str, dict[str, Any]] = {
    "MV-H1-01": {
        "target_type": "PATH_TARGET", "tested": "book_imbalance",
        "claim": "book_imbalance even after observation S30 actual within BID1 costs on the path "
                 "can be offset by remaining improvement",
        "claim_asks": "RANK_ASSOCIATION",
        "estimand": "selected without future outcomes anchor among, anchor time point trigger strength and "
                    "quality of the subsequent executable path covary",
        "statistic": "spearman(trigger, max_net_bps_s30)",
        "statistic_measures": "RANK_ASSOCIATION",
        "null": 0.0,
        "identifiability": "DIRECTLY_TESTABLE",
        "structural_terms_controlled": True,
        "structural_note": "With rank correlation, absolute spread·and fee levels do not determine the correlation",
        "population_outcome_conditioned": False,
        "required_capabilities": ["post_anchor_executable_quotes", "book_imbalance"],
    },
    "MV-H1-02": {
        "target_type": "ALREADY_PRICED_CHECK", "tested": "book_imbalance",
        "claim": "price adjustment trigger remains after observation rather than completing beforehand",
        "claim_asks": "RELATIVE_COMPARISON",
        "estimand": "Within pairs matched by strata and controls, trigger the stronger side compared with the weaker "
                    "**subsequent residual**is it better. the same pair **prior movement**consider separately",
        "statistic": "share of matched pairs where the stronger trigger has the better "
                     "POST residual (ties dropped)",
        "statistic_measures": "RELATIVE_COMPARISON",
        "null": 0.5,
        "identifiability": "DIRECTLY_TESTABLE",
        "structural_terms_controlled": True,
        "structural_note": "The comparison is relative within pairs -(spread+fees) so the floor cancels on both sides. "
                           "v1 measured this floor by examining absolute levels",
        "population_outcome_conditioned": False,
        "required_capabilities": ["post_anchor_executable_quotes", "l1_quote"],
    },
    "MV-H1-03": {
        "target_type": "INCREMENTAL_EFFECT_TARGET", "tested": "book_imbalance",
        "claim": "after matching prior trade activity and current quote characteristics anchor of book_imbalance must be "
                 "further distinguishes future execution outcomes",
        "claim_asks": "RELATIVE_COMPARISON",
        "estimand": "within control-matched pairs trigger Fraction with better future paths on the higher side",
        "statistic": "share of matched pairs where the higher tested value has the better "
                     "future path (ties dropped)",
        "statistic_measures": "RELATIVE_COMPARISON",
        "null": 0.5,
        "identifiability": "DIRECTLY_TESTABLE",
        "structural_terms_controlled": True,
        "structural_note": "A sign test excluding ties. Due to the tick grid, the median 0 is forced to",
        "population_outcome_conditioned": False,
        "required_capabilities": ["post_anchor_executable_quotes", "book_imbalance"],
    },
    "MV-H1-04": {
        "target_type": "INCREMENTAL_EFFECT_TARGET", "tested": "vol_flow",
        "claim": "prior trading-activity context anchor after matching quote states, to future execution results "
                 "contributes additionally",
        "claim_asks": "RELATIVE_COMPARISON",
        "estimand": "Fraction with better future paths on the higher-context side within matched pairs",
        "statistic": "share of matched pairs where the higher tested value has the better "
                     "future path (ties dropped)",
        "statistic_measures": "RELATIVE_COMPARISON",
        "null": 0.5,
        "identifiability": "DIRECTLY_TESTABLE",
        "structural_terms_controlled": True,
        "structural_note": "same as above",
        "population_outcome_conditioned": False,
        "required_capabilities": ["post_anchor_executable_quotes", "trade_prints"],
    },
    "MV-H1-05": {
        "target_type": "NOT_TESTABLE", "tested": "book_imbalance",
        "claim": "anchor Displayed depth asymmetry reflects quote updates by order participants that have not "
                 "completed simultaneously",
        "claim_asks": "RELATIVE_COMPARISON",
        "estimand": "Separating displayed-depth reductions into additions·cancellations·and fills to identify asynchronous updates",
        "statistic": None,
        "statistic_measures": None,
        "null": None,
        "identifiability": "BLOCKED_BY_CAPABILITY",
        "structural_terms_controlled": None,
        "structural_note": "Impossible with snapshots rather than an order-event log",
        "population_outcome_conditioned": False,
        "required_capabilities": ["order_add_cancel_decomposition", "participant_identity"],
    },
    "MV-H1-06": {
        "target_type": "NOT_TESTABLE", "tested": "book_imbalance",
        "claim": "Both observations reflect an unobserved common information shock",
        "claim_asks": "RELATIVE_COMPARISON", "estimand": "Comparison with external information-arrival times",
        "statistic": None, "statistic_measures": None, "null": None,
        "identifiability": "BLOCKED_BY_CAPABILITY",
        "structural_terms_controlled": None,
        "structural_note": "news·Disclosures are absent from this dataset",
        "population_outcome_conditioned": False,
        "required_capabilities": ["information_arrival"],
    },
    "MV-H1-07": {
        "target_type": "NOT_TESTABLE", "tested": "book_imbalance",
        "claim": "Both observations reflect a common volatility state",
        "claim_asks": "RELATIVE_COMPARISON", "estimand": "Comparison stratified by prior volatility regime",
        "statistic": None, "statistic_measures": None, "null": None,
        "identifiability": "BLOCKED_BY_CAPABILITY",
        "structural_terms_controlled": None,
        "structural_note": "The catalog lacks a canonical prior-volatility feature value",
        "population_outcome_conditioned": False,
        "required_capabilities": ["pre_anchor_volatility"],
    },
    "MV-H1-08": {
        "target_type": "NOT_TESTABLE", "tested": "book_imbalance",
        "claim": "The observation order repeats in raw series selected without future labels",
        "claim_asks": "RELATIVE_COMPARISON",
        "estimand": "Order of state onsets within individual events",
        "statistic": None, "statistic_measures": None, "null": None,
        "identifiability": "INVALID_TARGET",
        "structural_terms_controlled": None,
        "structural_note": "Replacing group-separation order with individual-event order grounding absent from "
                           "requires a new state-onset threshold",
        "population_outcome_conditioned": False,
        "required_capabilities": [],
    },
}


_NULL_BY_FAMILY = {"spearman": 0.0, "share": 0.5}


def _statistic_family(statistic: str) -> str | None:
    for family in _NULL_BY_FAMILY:
        if family in statistic:
            return family
    return None


def estimand_fidelity_audit(contracts: Mapping[str, Mapping[str, Any]] = None
                            ) -> dict[str, Any]:
    
    contracts = TARGET_CONTRACTS if contracts is None else contracts
    problems: list[dict[str, str]] = []
    cost_floor: list[str] = []
    verdicts: dict[str, str] = {}

    for validation_id, contract in sorted(contracts.items()):
        def fail(question: str, why: str) -> None:
            problems.append({"validation_id": validation_id, "question": question,
                             "problem": why})

        identifiability = contract.get("identifiability")
        if identifiability not in IDENTIFIABILITY:
            fail("SCHEMA", f"unknown identifiability {identifiability!r}")
        for key in ("claim", "estimand"):
            if not contract.get(key):
                fail("SCHEMA", f"{key} is empty")

        statistic = contract.get("statistic")
        if statistic is None:

            if identifiability in ("DIRECTLY_TESTABLE", "REDUCED_FORM_TESTABLE"):
                fail("SCHEMA", "Declared testable, but no statistic is available")
            verdicts[validation_id] = identifiability
            continue

        asks, measures = contract.get("claim_asks"), contract.get("statistic_measures")
        if asks not in QUANTITY_KINDS or measures not in QUANTITY_KINDS:
            fail("SCHEMA", f"quantity kind {QUANTITY_KINDS} out of bounds: {asks!r} / {measures!r}")
        elif asks != measures:
            fail("Q1", f"The claim {asks} asks about this, but the statistic {measures} measures")
        if measures == "ABSOLUTE_LEVEL" and asks != "ABSOLUTE_LEVEL":
            fail("Q2", "The claim concerns a relative comparison, but the statistic measures an absolute level")
        if not contract.get("structural_terms_controlled"):
            fail("Q3", contract.get("structural_note")
                 or "spread·The fee floor was not removed")
            cost_floor.append(validation_id)
        if contract.get("population_outcome_conditioned"):
            fail("Q4", "Rechecking future outcomes on samples selected by those outcomes — is tautological")
        family = _statistic_family(str(statistic))
        if family is None:
            fail("Q5", f"Unknown statistic family: {statistic!r}")
        elif contract.get("null") != _NULL_BY_FAMILY[family]:
            fail("Q5", f"{family} null reference value {_NULL_BY_FAMILY[family]} although "
                       f"{contract.get('null')!r} was specified as")

        hit = [item for item in problems if item["validation_id"] == validation_id
               and item["question"] != "SCHEMA"]
        verdicts[validation_id] = "INVALID_VALIDATION_STATISTIC" if hit else identifiability

    return {"schema": "estimand_fidelity_audit.v1", "created_at": now_utc(),
            "ok": not problems,
            "estimand_mismatch_count": sum(1 for p in problems if p["question"] == "Q1"),
            "invalid_statistic_count": sum(1 for p in problems
                                           if p["question"] in ("Q2", "Q4", "Q5", "SCHEMA")),
            "cost_floor_artifact_count": len(cost_floor),
            "problems": problems,
            "identifiability": verdicts,
            "note": "A correct computation does not necessarily measure the claim. This examines the subsequent path"}




def measurement_artifact_audit(frame: pd.DataFrame, results: Mapping[str, Any],
                               config: "ValidationConfig",
                               contracts: Mapping[str, Mapping[str, Any]] | None = None
                               ) -> dict[str, Any]:
    
    warnings: list[dict[str, Any]] = []
    unhandled: list[str] = []

    spread = frame["spread_bps"].to_numpy(float) if "spread_bps" in frame else np.array([])
    floor = float(np.nanmedian(spread)) + config.fee_bps if spread.size else float("nan")
    structural = {
        "median_spread_bps": float(np.nanmedian(spread)) if spread.size else None,
        "fee_bps": config.fee_bps,
        "cost_floor_bps": -floor if np.isfinite(floor) else None,
        "why": "round trip net absolute level is generally -(spread+fees) constrained by. absolute level "
               "A statistic of this quantity measures the floor",
    }

    contracts = TARGET_CONTRACTS if contracts is None else contracts
    per_target: dict[str, Any] = {}
    for validation_id, result in sorted(results.items()):
        contract = contracts.get(validation_id, {})
        tie_rate = result.get("tie_rate")
        if tie_rate is None:
            tie_rate = result.get("post_tie_rate")
        entry: dict[str, Any] = {
            "tie_rate": None if tie_rate is None else float(tie_rate),
            "effective_non_tie_n": result.get("n_effective") or result.get("post_n_effective"),
            "n": result.get("population_n") or result.get("n_matched_pairs"),
            "statistic": contract.get("statistic"),
            "statistic_measures": contract.get("statistic_measures"),
        }
        if tie_rate is not None and float(tie_rate) >= MATERIAL_TIE_RATE:
            entry["tie_warning"] = True
            warnings.append({"validation_id": validation_id, "tie_rate": float(tie_rate),
                             "why": f"ties {float(tie_rate):.1%} types. Using the median as the primary statistic "
                                    f"if used 0 is forced to"})

            statistic = str(contract.get("statistic") or "")
            if "median" in statistic:
                entry["unhandled"] = True
                unhandled.append(validation_id)
        per_target[validation_id] = entry


    cadence = {}
    if {"symbol", "time_s"} <= set(frame.columns):
        for symbol, part in frame.groupby("symbol"):
            times = np.sort(part["time_s"].to_numpy(float))
            if times.size > 1:
                cadence[str(symbol)] = float(np.median(np.diff(times)))
    ratio = (max(cadence.values()) / min(cadence.values())) if len(cadence) > 1 else None

    return {"schema": "measurement_artifact_audit.v1", "created_at": now_utc(),
            "structural_floor": structural,
            "per_target": per_target,
            "tick_discreteness_warning_count": len(warnings),
            "tick_discreteness_warnings": warnings,
            "unhandled_high_tie_count": len(unhandled),
            "unhandled_high_tie_targets": unhandled,
            "anchor_spacing_seconds": config.spacing,
            "anchor_spacing_basis": "clock",
            "quote_cadence_seconds": dict(sorted(cadence.items())),
            "quote_cadence_spread_ratio": ratio,
            "cadence_note": "anchor The grid is based on clock time. Do not interpret tick-count windows across stocks "
                            "as the same financial time",
            "note": "The warning 0 need not indicate this. May reflect characteristics of the data. 0 What must hold "
                    "`unhandled_high_tie_count` types"}




def hygiene_gate(dates: Sequence[str], symbols: Sequence[str], frame: pd.DataFrame
                 ) -> dict[str, Any]:
    
    synthetic = [d for d in dates if d in C.NOT_REAL_DATES]
    usable = [d for d in dates if d not in C.NOT_REAL_DATES]
    seen_symbols = sorted(frame["symbol"].astype(str).unique()) if len(frame) else []
    seen_dates = sorted(frame["date"].astype(str).unique()) if len(frame) else []
    per_symbol = ({str(k): int(v) for k, v in
                   frame.groupby("symbol").size().sort_index().items()}
                  if len(frame) else {})
    return {"requested_dates": list(dates),
            "usable_dates": usable,
            "excluded_synthetic_dates": synthetic,
            "synthetic_reason": {d: C.NOT_REAL_DATES[d] for d in synthetic},
            "missing_dates": [d for d in usable if d not in seen_dates],
            "eligible_symbols": seen_symbols,
            "missing_symbols": [s for s in symbols if s not in seen_symbols],
            "per_symbol_anchor_count": per_symbol,
            "synthetic_date_inclusion_count": sum(1 for d in seen_dates
                                                  if d in C.NOT_REAL_DATES)}


def _clock(local_time: int) -> str:
    
    return (f"{local_time // 10 ** 10:02d}:{local_time // 10 ** 8 % 100:02d}:"
            f"{local_time // 10 ** 6 % 100:02d}")


def session_policy() -> dict[str, Any]:
    
    return {
        "policy": FULL_CURRENT_FRAMEWORK_SESSION,
        "window": f"{_clock(tickdata.SESSION_START)}~{_clock(tickdata.SESSION_END)}",
        "known_regime_difference":
            "15:20~15:30 The closing-auction-like period has few fills and deeper levels are often 0 is",
        "why_not_trimmed":
            "Evidence·Hypothesis·Grounding all used this window. Restricting only this stage "
            "validates the same hypothesis on a different population. Update the entire pipeline together to change it",
    }


def session_policy_violation(manifest: Mapping[str, Any]) -> int:
    
    frozen = (manifest.get("validation_plan") or {}).get("session_policy") or {}
    return 0 if frozen.get("window") == session_policy()["window"] else 1





MATCHING_CONTRACT = {
    "exact_match_fields": ["symbol", "date", "bucket"],
    "distance_variables": "target prespecified control variables for each",
    "distance_metric": "percentile-rank L1",
    "split_rule": "within strata tested split high and low by the median rank of the variable·low group",
    "replacement_policy": "NO_REPLACEMENT",
    "assignment": "1:1 nearest",
    "caliper": None,
    "minimum_pair_count": 100,
    "matching_quality_metric": "balance_ratio = Residual rank imbalance per control variable / tested variable "
                               "relative to rank. Measures the objective of pairing itself",
    "acceptable_quality_rule": "balance_ratio <= 0.5",
    "quality_rule_derivation":
        "Pairing aims to match control variables tested and retain only the contrast in the target variable. Therefore, the remaining "
        "control imbalance must be smaller than that contrast **must be smaller** to be meaningful. Above half, the comparison "
        "cannot be identified. An absolute-distance cutoff depends on the number and distribution of controls. "
        "random-pairing reference value(per variable E|U1-U2| = 1/3)also report",
    "on_failure": "INCONCLUSIVE_DUE_TO_MATCHING — Do not search for looser matching",
}
MAX_BALANCE_RATIO = 0.5
RANDOM_RANK_DISTANCE = 1.0 / 3.0


def matching_diagnostics(pairs: pd.DataFrame, candidates: int,
                         n_controls: int) -> dict[str, Any]:
    
    empty = {"n_candidate": int(candidates), "n_matched": 0, "match_rate": 0.0,
             "n_controls": int(n_controls),
             "distance_median": None, "distance_p90": None,
             "control_imbalance_per_variable": None, "tested_rank_contrast": None,
             "balance_ratio": None, "random_baseline_per_variable": RANDOM_RANK_DISTANCE,
             "quality_ok": False,
             "quality_rule": MATCHING_CONTRACT["acceptable_quality_rule"]}
    if not len(pairs):
        return empty
    distance = pairs["control_distance"].to_numpy(float)
    per_variable = float(np.nanmedian(distance)) / max(n_controls, 1)
    contrast = (float(np.nanmedian(np.abs(pairs["tested_rank_delta"].to_numpy(float))))
                if "tested_rank_delta" in pairs else None)
    ratio = (per_variable / contrast) if contrast else None
    return {"n_candidate": int(candidates), "n_matched": int(len(pairs)),
            "match_rate": float(len(pairs) * 2 / candidates) if candidates else None,
            "n_controls": int(n_controls),
            "distance_median": float(np.nanmedian(distance)),
            "distance_p90": float(np.nanpercentile(distance, 90)),
            "control_imbalance_per_variable": per_variable,
            "random_baseline_per_variable": RANDOM_RANK_DISTANCE,
            "tested_rank_contrast": contrast,
            "balance_ratio": ratio,
            "balance_after": {name.replace("_delta", ""): float(np.nanmedian(
                np.abs(pairs[name].to_numpy(float))))
                for name in pairs.columns if name.endswith("_delta")
                and name not in ("future_path_delta", "success_delta",
                                 "tested_rank_delta")},
            "quality_ok": bool(ratio is not None and ratio <= MAX_BALANCE_RATIO),
            "quality_rule": MATCHING_CONTRACT["acceptable_quality_rule"]}




def evidence_tier(split: str, ledger: Mapping[str, Any],
                  revision_count: int = 0) -> dict[str, Any]:
    
    if split == DISCOVERY_REPLAY:
        tier = "DISCOVERY_SUPPORTED"
        why = "Data used to construct the hypothesis. Implementation check rather than confirmation"
    elif ledger.get("terminal_block_opened"):
        tier = "TERMINAL_OOS_SUPPORTED"
        why = "loop Supported on the final period never previously inspected anywhere in the pipeline"
    elif revision_count > 0:
        tier = "REPEATED_HOLDOUT_SUPPORTED"
        why = "The same reduced claim reproduced on another new holdout after revision"
    else:
        tier = "INTERNAL_HOLDOUT_SUPPORTED"
        why = "Supported on new dates in the same period first opened after freezing the contract"
    return {"evidence_tier": tier, "why": why,
            "cross_regime_claimable": False,
            "cross_regime_note": (
                f"actual trading dates {ledger.get('total_days')} days, Only one period. "
                "`CROSS_REGIME_SUPPORTED` cannot be claimed using these data")}




def data_ledger(*, discovery: Sequence[str] = (), validation: Sequence[str] = (),
                revision_feedback: Sequence[str] = (), final_oos: Sequence[str] = (),
                terminal_block: Sequence[str] = (), root=None) -> dict[str, Any]:
    
    dates = [d for d in (tickdata.available_dates() if root is None
                         else tickdata.available_dates(root))
             if d not in C.NOT_REAL_DATES]
    used: dict[str, str] = {}
    for label, group in (("DISCOVERY", discovery), ("VALIDATION", validation),
                         ("REVISION_FEEDBACK", revision_feedback),
                         ("FINAL_OOS", final_oos)):
        for date in group:
            used[date] = label
    reserved = [d for d in terminal_block if d in dates]
    rows = [{"date": d,
             "used_for": used.get(d, "UNUSED"),
             "status": ("RESERVED_TERMINAL" if d in reserved and d not in used
                        else "CONSUMED" if d in used else "AVAILABLE")}
            for d in dates]
    consumed = sorted(used)
    available = [r["date"] for r in rows if r["status"] == "AVAILABLE"]
    return {"schema": "validation_data_ledger.v1", "created_at": now_utc(),
            "total_days": len(dates),
            "rows": rows,
            "consumed_dates": consumed,
            "consumed_days": len(consumed),
            "reserved_terminal_block": reserved,
            "terminal_block_opened": bool(set(reserved) & set(used)),
            "remaining_fresh_dates": available,
            "remaining_fresh_days": len(available),
            "note": "Do not open the reserved final period during hypothesis generation·revision·or debugging"}


def data_budget_violations(ledger: Mapping[str, Any], using: Sequence[str]) -> dict[str, Any]:
    
    consumed = set(ledger.get("consumed_dates") or [])
    terminal = set(ledger.get("reserved_terminal_block") or [])
    reuse = sorted(set(using) & consumed)
    leak = sorted(set(using) & terminal)
    return {"consumed_data_reuse_count": len(reuse),
            "consumed_data_reused": reuse,
            "terminal_block_leakage_count": len(leak),
            "terminal_block_leaked": leak,
            "why": "Confirming a revision on previously inspected dates grades against an exposed answer"}




def revision_type(revision: Mapping[str, Any], audit: Mapping[str, Any]) -> dict[str, Any]:
    
    validation = audit.get("validation") or {}
    invented = {key: int(validation.get(key) or 0) for key in
                ("revision_new_feature_count", "revision_new_relation_count",
                 "revision_new_mechanism_count")}
    actions = {str(item.get("action")) for item in revision.get("revision_diff") or []}
    added = sum(invented.values()) or bool(revision.get("new_claims"))
    if added:
        return {"revision_type": DISCOVERY_REVISION,
                "route": "RETURN_TO_EVIDENCE_DISCOVERY",
                "invented": invented,
                "why": "new feature·relation·A mechanism was introduced. directly on existing validation data "
                       "cannot be confirmed. Evidence return to the stage"}
    return {"revision_type": CONFIRMATORY_REVISION,
            "route": "FREEZE_AND_VALIDATE_ON_FRESH_DATES",
            "actions": sorted(actions),
            "invented": invented,
            "why": "removal·downgrade·only narrowed. Freeze again and validate on a new holdout"}





MUST_BE_ZERO = (
    "estimand_mismatch_count", "invalid_statistic_count",
    "capability_identifiability_violation_count", "proxy_as_identifying_evidence_count",
    "session_policy_violation_count", "synthetic_date_inclusion_count",
    "matching_quality_violation_count", "post_result_matching_change_count",
    "consumed_data_reuse_count", "terminal_block_leakage_count",
    "future_selection_leakage_count", "outcome_conditioning_violation_count",
    "new_threshold_count", "new_lag_count", "new_horizon_count",
    "post_result_metric_change_count", "post_result_control_change_count",
    "unhandled_high_tie_count",
)

WARNING_ONLY = ("tick_discreteness_warning_count", "cost_floor_artifact_count")


def capability_identifiability_audit(results: Mapping[str, Any],
                                     capabilities: Mapping[str, Any]) -> dict[str, Any]:
    
    violations: list[dict[str, Any]] = []
    promoted: list[dict[str, Any]] = []
    for validation_id, contract in sorted(TARGET_CONTRACTS.items()):
        declared = contract.get("identifiability")
        for name in contract.get("required_capabilities") or []:
            actual = (capabilities.get(name) or {}).get("status") if capabilities else None
            actual = actual or C.lookup(name)
            if actual is None:
                violations.append({"validation_id": validation_id,
                                   "problem": f"unknown capability '{name}'"})
            elif actual == C.UNAVAILABLE and declared in ("DIRECTLY_TESTABLE",
                                                          "REDUCED_FORM_TESTABLE"):
                violations.append({"validation_id": validation_id, "capability": name,
                                   "problem": f"'{name}' this UNAVAILABLE although "
                                              f"{declared} was specified as"})
            elif actual == C.PROXY_ONLY and declared == "DIRECTLY_TESTABLE":
                violations.append({"validation_id": validation_id, "capability": name,
                                   "problem": f"'{name}'  is PROXY_ONLY types. "
                                              f"DIRECTLY_TESTABLE cannot be"})

        status = (results.get(validation_id) or {}).get("status")
        if declared == "NON_IDENTIFYING_PROXY" and status == "SUPPORTED":
            promoted.append({"validation_id": validation_id,
                             "problem": "proxy target Support for the proxy does not establish mechanism identification "
                                        "not. state NON_IDENTIFYING_CHECK set to"})
    return {"capability_identifiability_violation_count": len(violations),
            "capability_identifiability_violations": violations,
            "proxy_as_identifying_evidence_count": len(promoted),
            "proxy_as_identifying_evidence": promoted}


def validation_fidelity_audit(*, fidelity: Mapping[str, Any],
                              artifacts: Mapping[str, Any],
                              hygiene: Mapping[str, Any],
                              matching: Mapping[str, Any],
                              capability: Mapping[str, Any],
                              budget: Mapping[str, Any],
                              integrity: Mapping[str, Any],
                              manifest: Mapping[str, Any]) -> dict[str, Any]:
    
    metrics: dict[str, int] = {

        "future_selection_leakage_count": int(integrity.get("future_selection_leakage_count", 0)),
        "outcome_conditioning_violation_count":
            int(integrity.get("outcome_conditioning_violation_count", 0)),
        "new_threshold_count": int((manifest.get("validation_plan") or {}).get("new_thresholds", 0)),
        "new_lag_count": int((manifest.get("validation_plan") or {}).get("new_lags", 0)),
        "new_horizon_count": int((manifest.get("validation_plan") or {}).get("new_horizons", 0)),
        "post_result_metric_change_count": 0,
        "post_result_control_change_count": 0,
        "post_result_matching_change_count": 0,

        "estimand_mismatch_count": int(fidelity.get("estimand_mismatch_count", 0)),
        "invalid_statistic_count": int(fidelity.get("invalid_statistic_count", 0)),
        "cost_floor_artifact_count": int(fidelity.get("cost_floor_artifact_count", 0)),
        "tick_discreteness_warning_count":
            int(artifacts.get("tick_discreteness_warning_count", 0)),
        "unhandled_high_tie_count": int(artifacts.get("unhandled_high_tie_count", 0)),
        "capability_identifiability_violation_count":
            int(capability.get("capability_identifiability_violation_count", 0)),
        "proxy_as_identifying_evidence_count":
            int(capability.get("proxy_as_identifying_evidence_count", 0)),
        "session_policy_violation_count": session_policy_violation(manifest),
        "synthetic_date_inclusion_count": int(hygiene.get("synthetic_date_inclusion_count", 0)),
        "symbol_universe_unreported_count": 0 if hygiene.get("eligible_symbols") else 1,
        "matching_quality_violation_count": int(matching.get("quality_violation_count", 0)),
        "consumed_data_reuse_count": int(budget.get("consumed_data_reuse_count", 0)),
        "terminal_block_leakage_count": int(budget.get("terminal_block_leakage_count", 0)),
    }
    failed = {k: v for k, v in metrics.items() if k in MUST_BE_ZERO and v}
    return {"schema": "validation_fidelity_audit.v1", "created_at": now_utc(),
            "metrics": dict(sorted(metrics.items())),
            "must_be_zero": list(MUST_BE_ZERO),
            "warning_only": list(WARNING_ONLY),
            "failed": failed, "ok": not failed,
            "note": "warning metrics 0 need not indicate this. May reflect characteristics of the data"}







REVISION_TARGET_ROLE = {
    "MV-H1-01": "CLAIMED", "MV-H1-02": "CLAIMED", "MV-H1-03": "CLAIMED",
    "MV-H1-04": "REMOVAL_CHECK",
    "MV-H1-05": "CLAIMED_AS_UNIDENTIFIED", "MV-H1-06": "CLAIMED_AS_UNIDENTIFIED",
    "MV-H1-07": "CLAIMED_AS_UNIDENTIFIED", "MV-H1-08": "NOT_CLAIMED",
}


def revision_target_roles(targets: Mapping[str, Mapping[str, Any]],
                          revision: Mapping[str, Any] | None) -> dict[str, str] | None:
    
    if not revision:
        return None
    hypothesis = revision.get("revised_hypothesis") or {}
    families = {str(k) for k in (hypothesis.get("evidence_roles") or {})}
    family_of = {str(e.get("representative_feature")): str(e.get("family"))
                 for e in hypothesis.get("evidence_basis") or []}
    roles: dict[str, str] = {}
    for name, spec in targets.items():
        identifiability = spec.get("identifiability")
        if identifiability == "INVALID_TARGET":
            roles[name] = "NOT_CLAIMED"
        elif identifiability == "BLOCKED_BY_CAPABILITY":
            roles[name] = "CLAIMED_AS_UNIDENTIFIED"
        elif (spec.get("target_type") == "INCREMENTAL_EFFECT_TARGET" and families
              and family_of.get(str(spec.get("tested"))) not in families):
            roles[name] = "REMOVAL_CHECK"
        else:
            roles[name] = "CLAIMED"
    return roles


def target_claims(targets: Mapping[str, Mapping[str, Any]]) -> dict[str, list[tuple[str, str]]]:
    
    out: dict[str, list[tuple[str, str]]] = {}
    for name, spec in targets.items():
        claim_id = spec.get("claim_id")
        if not claim_id:
            continue
        polarity = INVERSE if spec.get("claim_type") == "ALTERNATIVE_EXPLANATION" else DIRECT
        out[name] = [(str(claim_id), polarity)]
    return out


def freeze(hypotheses_path: Path, grounding_path: Path, package_path: Path,
           output: Path, *, config: ValidationConfig = ValidationConfig(),
           ledger: Mapping[str, Any] | None = None,
           revision: Mapping[str, Any] | None = None,
           target_contracts: Mapping[str, Mapping[str, Any]] | None = None,
           validation_plan_artifact_id: str | None = None) -> dict[str, Any]:
    
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    hypotheses = read_json(Path(hypotheses_path))
    grounded = read_json(Path(grounding_path))
    package = read_json(Path(package_path))
    capabilities = G.data_capability_inventory()["capabilities"]
    profile = C.research_capability_profile(
        (ledger or {}).get("consumed_dates") or [])


    hypothesis_id = ((revision or {}).get("revised_hypothesis", {}).get("hypothesis_id")
                     or (grounded.get("hypotheses") or [{}])[0].get("hypothesis_id")
                     or "H1")
    contracts = (dict(target_contracts) if target_contracts is not None
                 else build_targets(grounded, config, hypothesis_id) or TARGET_CONTRACTS)


    fidelity = estimand_fidelity_audit(contracts)
    if not fidelity["ok"]:
        raise RuntimeError(
            "estimand fidelity Blocked by the audit. Do not access future data:\n"
            + "\n".join(f"  {x['validation_id']} {x['question']} {x['problem']}"
                         for x in fidelity["problems"]))

    plan = {
        "population": "outcome-unconditioned eligible anchors on a fixed time grid",
        "population_filters": ["session time grid", "complete S30 window",
                               "valid ASK1", "pre-window observable"],
        "matching_variables": [config.context_feature, config.quote_state_feature,
                               "pre_move_bps"],
        "trigger_feature": config.trigger_feature,
        "context_feature": config.context_feature,
        "future_metrics": list(RESPONSE_COLUMNS),
        "new_thresholds": 0, "new_lags": 0, "new_horizons": 0,
        "targets": [
            {"validation_id": name, "claim_id": spec.get("claim_id"),
             "target_type": spec.get("target_type"), "tested": spec.get("tested"),
             "primary": spec.get("identifiability") == "DIRECTLY_TESTABLE",
             **({"status": spec["identifiability"]}
                if spec.get("identifiability") in ("BLOCKED_BY_CAPABILITY",
                                                   "INVALID_TARGET") else {})}
            for name, spec in sorted(contracts.items())],
        "statistics": {"effect": "tie-dropped paired sign share / spearman",
                       "interval": "percentile bootstrap",
                       "bootstrap": config.bootstrap, "seed": config.seed},
        "splits": {DISCOVERY_REPLAY: list(config.discovery_dates),
                   FROZEN_HOLDOUT: list(config.holdout_dates)},

        "target_contracts": contracts,
        "identifiability": fidelity["identifiability"],
        "session_policy": session_policy(),
        "matching_contract": MATCHING_CONTRACT,
        "tie_policy": {"material_tie_rate": MATERIAL_TIE_RATE,
                       "primary_statistic": "sign share excluding ties",
                       "why": "Due to the tick grid, the median paired difference 0 is forced to. after inspecting results "
                              "Prespecify to avoid changing the statistic after seeing results"},
        "excluded_synthetic_dates": sorted(C.NOT_REAL_DATES),
        "hypothesis_id": hypothesis_id,
        "target_roles": revision_target_roles(contracts, revision),
    }
    manifest = {
        "schema": "validation_freeze_manifest.v1_1", "created_at": now_utc(),
        "statistic_notes": STATISTIC_NOTES,
        "schema_version": SCHEMA_VERSION,
        "catalog_hash": catalog.catalog_hash(),
        "hypothesis_hash": sha256_json(hypotheses)[:16],
        "grounding_hash": sha256_json(grounded)[:16],
        "evidence_package_hash": sha256_json(package)[:16],
        "outcome_definition": package.get("outcome_definition"),
        "outcome_definition_hash": sha256_json(package.get("outcome_definition") or {})[:16],
        "validation_plan": plan,
        "validation_plan_hash": sha256_json(plan)[:16],
        "validation_plan_artifact_id": validation_plan_artifact_id,
        "config": asdict(config),
        "capabilities": capabilities,
        "research_capability_profile": profile,
        "capability_profile_hash": sha256_json(profile)[:16],
        "estimand_fidelity_audit": fidelity,
        "data_ledger": ledger,
        "revision": ({"parent_hypothesis_id": revision.get("parent_hypothesis_id"),
                      "status_after_revision": revision.get("status_after_revision"),
                      "revision_hash": sha256_json(revision)[:16],
                      "revised_hypothesis_hash":
                          sha256_json(revision.get("revised_hypothesis") or {})[:16],
                      "consumed_data_manifest": revision.get("consumed_data_manifest"),
                      "grounding_note":
                          "A confirmatory revision introduces no new claims. retained claim grounding is  "
                          "unchanged from the parent — Therefore grounding Do not recreate"}
                     if revision else None),
        "frozen_before_opening_future": True,
    }
    write_json(output / "validation_freeze_manifest.json", manifest)
    return manifest




def collect(dates: Sequence[str], symbols: Sequence[str], config: ValidationConfig,
            root: Path = TICK_ROOT) -> pd.DataFrame:
    frames = []
    for date in dates:
        for symbol in symbols:
            try:
                part = anchor_frame(symbol, date, config, root)
            except (FileNotFoundError, tickdata.InsufficientQuoteData):
                continue
            if len(part):
                frames.append(part)
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def run(output: Path, *, config: ValidationConfig = ValidationConfig(),
        symbols: Sequence[str] | None = None, root: Path = TICK_ROOT,
        revision_count: int = 0) -> dict[str, Any]:
    
    output = Path(output)
    manifest_path = output / "validation_freeze_manifest.json"
    if not manifest_path.exists():
        raise FileNotFoundError(
            "freeze manifest value. before accessing future data `freeze()` call first")
    manifest = read_json(manifest_path)
    plan = manifest["validation_plan"]
    if manifest["catalog_hash"] != catalog.catalog_hash():
        raise RuntimeError(f"catalog changed after freezing: {manifest['catalog_hash']} "
                           f"!= {catalog.catalog_hash()}")
    symbols = list(symbols or catalog.DEFAULT_PROFILE_SYMBOLS)
    contracts = plan.get("target_contracts") or TARGET_CONTRACTS
    path_feature = next((t.get("tested") for t in sorted(contracts.values(),
                                                         key=lambda x: str(x.get("claim_id")))
                         if t.get("target_type") == "PATH_TARGET"),
                        config.trigger_feature)

    blocked = [t for t in plan["targets"] if t.get("status") == "BLOCKED_BY_CAPABILITY"]
    invalid = [t for t in plan["targets"] if t.get("status") == "INVALID_TARGET"]

    rows, paths, pair_frames = [], [], []
    integrity: dict[str, Any] = {}
    artifacts: dict[str, Any] = {}
    per_split: dict[str, dict[str, Any]] = {}
    ledger = manifest.get("data_ledger") or {}
    routing_hypothesis_id = (manifest.get("validation_plan") or {}).get(
        "hypothesis_id", "H1")

    hygiene: dict[str, Any] = {}
    for split, dates in ((DISCOVERY_REPLAY, config.discovery_dates),
                         (FROZEN_HOLDOUT, config.holdout_dates)):

        dates = [d for d in dates if d not in C.NOT_REAL_DATES]
        frame = collect(dates, symbols, config, root)
        hygiene[split] = hygiene_gate(dates, symbols, frame)
        if not len(frame):
            continue
        paths.append(frame.assign(split=split))
        integrity[split] = integrity_audit(frame, plan, config)



        results: dict[str, Any] = {}
        incremental_features = sorted(
            {str(t.get("tested")) for t in contracts.values()
             if t.get("target_type") == "INCREMENTAL_EFFECT_TARGET"})
        for name, spec in sorted(contracts.items()):
            kind = spec.get("target_type")
            tested = spec.get("tested") or config.trigger_feature
            claim_id = str(spec.get("claim_id") or "")
            if tested not in frame.columns:
                continue
            if kind == "PATH_TARGET":
                value = path_target(frame, config, validation_id=name,
                                    claim_id=claim_id, feature=tested)
                value["status"] = _supported(value["effect_size"],
                                             value["interval_low"], value["interval_high"])
            elif kind == "ALREADY_PRICED_CHECK":
                value = already_priced(frame, config, validation_id=name,
                                       claim_id=claim_id, feature=tested)
                value["status"] = value.get("status_hint") or _supported(
                    value.get("effect_size"), value.get("interval_low"),
                    value.get("interval_high"), 0.5)
            elif kind == "INCREMENTAL_EFFECT_TARGET":

                controls = [f for f in incremental_features if f != tested]
                controls += [config.quote_state_feature, "pre_move_bps"]
                controls = [c for c in dict.fromkeys(controls) if c in frame.columns]
                value, pairs = incremental_effect(frame, tested, controls,
                                                  name, claim_id, config)
                value["status"] = value.get("status_hint") or _supported(
                    value.get("effect_size"), value.get("interval_low"),
                    value.get("interval_high"), 0.5)
                if len(pairs):
                    pair_frames.append(pairs.assign(split=split, validation_id=name))
            else:
                continue
            results[name] = value

        artifacts[split] = measurement_artifact_audit(frame, results, config, contracts)
        tier = evidence_tier(split, ledger or {}, revision_count)
        for key, value in results.items():
            contract = contracts.get(key, {})
            diagnostics = value.get("matching_diagnostics") or {}
            rows.append({
                "split": split, "date": "ALL", **value,

                "hypothesis_id": routing_hypothesis_id,
                "claim": contract.get("claim"),
                "estimand": contract.get("estimand"),
                "statistic_contract": contract.get("statistic"),
                "null_value": contract.get("null"),
                "identifiability": contract.get("identifiability"),
                "matching_balance_ratio": diagnostics.get("balance_ratio"),
                "matching_quality_ok": diagnostics.get("quality_ok"),
                "evidence_tier": (tier["evidence_tier"]
                                  if value.get("status") == "SUPPORTED" else None)})

        for date, part in frame.groupby("date"):
            daily = path_target(part, config, feature=path_feature)
            daily["status"] = _supported(daily["effect_size"], daily["interval_low"],
                                         daily["interval_high"])
            rows.append({"split": split, "date": date, **daily})
        per_split[split] = results

    primary = per_split.get(FROZEN_HOLDOUT) or per_split.get(DISCOVERY_REPLAY) or {}
    blocks = {"blocked": bool(blocked),
              "targets": blocked,
              "capabilities": {k: manifest["capabilities"].get(k, {}).get("status")
                               for k in ("order_add_cancel_decomposition",
                                         "participant_identity", "information_arrival")},
              "pre_anchor_volatility": "UNAVAILABLE_IN_CATALOG"}
    routing = verdict(primary, blocks, plan.get("target_roles"),
                      routing_hypothesis_id, contracts, config)
    primary_split = FROZEN_HOLDOUT if FROZEN_HOLDOUT in per_split else DISCOVERY_REPLAY
    routing["primary_split"] = primary_split
    routing["blocked_capability_count"] = len(blocked)
    routing["invalid_target_count"] = len(invalid)


    opened = [d for split, dates in ((DISCOVERY_REPLAY, config.discovery_dates),
                                     (FROZEN_HOLDOUT, config.holdout_dates))
              for d in dates if d not in C.NOT_REAL_DATES]
    capability = capability_identifiability_audit(
        primary, manifest.get("capabilities") or {})
    budget = data_budget_violations(ledger, opened) if ledger else {
        "consumed_data_reuse_count": 0, "terminal_block_leakage_count": 0,
        "why": "Executed without a ledger — freeze at ledger Passing it checks reuse"}
    quality_failures = [key for key, value in primary.items()
                        if value.get("status_hint") == "INCONCLUSIVE_DUE_TO_MATCHING"]
    matching = {"quality_violation_count": 0,
                "inconclusive_due_to_matching": quality_failures,
                "contract": MATCHING_CONTRACT}
    tier = evidence_tier(primary_split, ledger, revision_count)
    routing.update({k: v for k, v in tier.items()})
    routing["revision_count"] = revision_count
    routing["consumed_validation_days"] = ledger.get("consumed_days")
    routing["remaining_fresh_days"] = ledger.get("remaining_fresh_days")

    fidelity_audit = validation_fidelity_audit(
        fidelity=manifest.get("estimand_fidelity_audit") or estimand_fidelity_audit(),
        artifacts=artifacts.get(primary_split) or {},
        hygiene=hygiene.get(primary_split) or {},
        matching=matching, capability=capability, budget=budget,
        integrity=integrity.get(primary_split) or {}, manifest=manifest)

    results_frame = pd.DataFrame(rows)
    path_frame = pd.concat(paths, ignore_index=True) if paths else pd.DataFrame()
    pair_frame = pd.concat(pair_frames, ignore_index=True) if pair_frames else pd.DataFrame()

    results_frame.to_parquet(output / "mechanism_validation_results.parquet", index=False)
    if len(path_frame):
        path_frame.to_parquet(output / "path_validation.parquet", index=False)
    if len(pair_frame):
        pair_frame.to_parquet(output / "matched_control_results.parquet", index=False)
    write_json(output / "mechanism_capability_blocks.json", blocks)
    write_json(output / "hypothesis_routing.json", routing)
    write_json(output / "validation_integrity_audit.json", integrity)
    write_json(output / "validation_fidelity_audit.json", fidelity_audit)
    write_json(output / "measurement_artifact_audit.json", artifacts)
    write_json(output / "validation_hygiene_audit.json", hygiene)
    if ledger:
        write_json(output / "validation_data_ledger.json", ledger)
    return {"output": str(output), "manifest": manifest, "per_split": per_split,
            "routing": routing, "integrity": integrity, "blocks": blocks,
            "fidelity_audit": fidelity_audit, "artifacts": artifacts,
            "hygiene": hygiene, "ledger": ledger,
            "results": results_frame, "paths": path_frame, "pairs": pair_frame}
