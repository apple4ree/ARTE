from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

import numpy as np
import pandas as pd

from .. import catalog, evidence as evidence_module, joint, sample_condition as SC
from ..config import read_json, write_json
from . import execution_anchor
from .profile import ProfileSelection, load


def build(selection: ProfileSelection, output: Path, *,
          execution_anchor_replay: Mapping[str, Any] | None = None) -> dict[str, Any]:
    
    output = Path(output)
    stored_long, stored_anchors = load(selection)



    long, anchors = stored_long, stored_anchors
    execution_long = None
    execution_context = None
    execution_stop_long = None
    execution_stop_context = None
    execution_recovery_long = None
    execution_recovery_context = None
    execution_early_reversal_long = None
    execution_early_reversal_context = None
    if execution_anchor_replay is not None:
        execution_long, _execution_anchors, execution_context = (
            execution_anchor.execution_labelled_profile(selection, execution_anchor_replay))
        execution_stop_long, _execution_stop_anchors, execution_stop_context = (
            execution_anchor.execution_stop_avoidance_profile(selection, execution_anchor_replay))
        execution_recovery_long, _execution_recovery_anchors, execution_recovery_context = (
            execution_anchor.execution_recovery_path_profile(selection, execution_anchor_replay))
        execution_early_reversal_long, _execution_early_reversal_anchors, execution_early_reversal_context = (
            execution_anchor.execution_early_reversal_path_profile(selection, execution_anchor_replay))
    evidence_result = evidence_module.build(
        output / "evidence", profile=(long, anchors))
    joint_result = joint.build(output / "evidence", output / "joint")



    profile_store = Path(selection.store)
    discovery_profit_root = (
        Path(selection.discovery_profit_root)
        if selection.discovery_profit_root is not None else profile_store / "profit")
    package = dict(joint_result["package"])
    if str(selection.profile_kind) == "execution_aligned":
        contract_path = profile_store / "execution_profile_contract.json"
        if not contract_path.is_file():
            raise FileNotFoundError("execution-aligned Profile contract value: " + str(contract_path))
        execution_contract = read_json(contract_path)
        sample_condition = SC.require_for_event_source(
            execution_contract, "execution-aligned Feature Profile")
        package["outcome_definition"] = {
            "profile_label": "execution-aligned canonical queue outcome",
            "entry": execution_contract.get("entry"),
            "exit": execution_contract.get("exit"),
            "cost_bps": execution_contract.get("cost_bps"),
            "cohorts": execution_contract.get("cohorts"),
            "cohort_rule": execution_contract.get("cohort_rule"),
            "boundary": "future execution labels are Discovery-only; they are not strategy PnL",
        }
        package["execution_aligned_profile"] = execution_contract
        package["executable_sample_condition"] = sample_condition
        package["executable_sample_condition_sha256"] = SC.condition_hash(sample_condition)
    package["profile_store"] = str(profile_store)
    package["discovery_profit_root"] = (
        str(discovery_profit_root) if discovery_profit_root.is_dir() else None)


    package["price_path_context_required"] = True
    package["profile_compatibility"] = {
        "profile_kind": str(selection.profile_kind),
        "missing_outcome_columns": list(stored_long.attrs.get("missing_outcome_columns", [])),
        "note": "missing auxiliary outcome columns remain missing. feature·cohort Do not change the evidence.",
        "entry_execution_alignment": entry_execution_alignment(
            stored_anchors, missing_outcome_columns=stored_long.attrs.get("missing_outcome_columns", [])),
    }
    if execution_anchor_replay is not None:


        assert execution_context is not None
        execution_context = {
            **execution_context,
            "source_profile_cohort_contrasts": _mark_profile_selection_confound(
                package, execution_long),
        }
        package["execution_evidence"] = execution_context
        package["execution_state_evidence"] = _execution_state_evidence(execution_long)
        package["execution_fill_evidence"] = _execution_fill_evidence(execution_long)
        package["execution_temporal_evidence"] = _execution_temporal_evidence(execution_long)
        assert execution_stop_long is not None and execution_stop_context is not None
        package["execution_stop_avoidance_evidence"] = _execution_stop_avoidance_evidence(
            execution_stop_long, execution_stop_context)
        assert execution_recovery_context is not None
        package["execution_recovery_path_evidence"] = (
            _execution_recovery_path_evidence(execution_recovery_long, execution_recovery_context)
            if execution_recovery_context["state"] == "EXECUTION_RECOVERY_PATH_EVIDENCE_READY"
            else _unavailable_execution_recovery_path_evidence(execution_recovery_context))
        package["execution_recovery_path_temporal_evidence"] = (
            _execution_recovery_path_temporal_evidence(
                execution_recovery_long, execution_recovery_context)
            if execution_recovery_context["state"] == "EXECUTION_RECOVERY_PATH_EVIDENCE_READY"
            else _unavailable_execution_recovery_path_temporal_evidence(execution_recovery_context))
        assert execution_early_reversal_context is not None
        package["execution_early_reversal_path_evidence"] = (
            _execution_early_reversal_path_evidence(
                execution_early_reversal_long, execution_early_reversal_context)
            if execution_early_reversal_context["state"]
            == "EXECUTION_EARLY_REVERSAL_PATH_EVIDENCE_READY"
            else _unavailable_execution_early_reversal_path_evidence(
                execution_early_reversal_context))
        package["not_provided"] = [
            *list(package.get("not_provided") or []),
            "aggregated execution-anchor replay PnL", "Validation/Final/OOS execution evidence",
        ]
        package["canonical_execution_anchor_replay"] = {
            "schema": execution_anchor_replay.get("schema"),
            "canonical_backtest_profile_id": execution_anchor_replay.get("canonical_backtest_profile_id"),
            "canonical_backtest_profile_hash": execution_anchor_replay.get("canonical_backtest_profile_hash"),
            "execution_definition": execution_anchor_replay.get("execution_definition"),
            "summary": execution_anchor_replay.get("summary"),
            "outcomes_path": execution_anchor_replay.get("outcomes_path"),
        }


        write_json(output / "evidence" / "hypothesis_evidence.json", package)
    return {
        "package": package,
        "selection": selection.as_input(),
        "profile_dates": sorted(str(value) for value in stored_anchors["date"].unique()),
        "profile_symbols": sorted(str(value) for value in stored_anchors["symbol"].unique()),
        "evidence_output": "evidence",
        "joint_output": "joint",
        "profile_rows": int(len(stored_long)),
        "anchor_count": int(len(stored_anchors)),
        "evidence": {key: value for key, value in evidence_result.items()
                     if key in ("catalog_sha256", "features", "anchors", "notes", "warnings", "tables")},
        "joint": {key: value for key, value in joint_result.items()
                  if key in ("counts", "leakage")},
        "execution_anchor_replay": (
            {"state": "OPENED", "summary": execution_anchor_replay.get("summary")}
            if execution_anchor_replay is not None else {"state": "NOT_REQUESTED"}),
    }


def _mark_profile_selection_confound(package: dict[str, Any], long: pd.DataFrame) -> list[dict[str, Any]]:
    
    if "profile_cohort" not in long:
        return []
    at0 = long.loc[(long["relative_time_ms"] == 0)
                   & long["cohort"].isin(["PROFIT", "LOSS"])].copy()
    rows: list[dict[str, Any]] = []
    by_feature: dict[str, dict[str, Any]] = {}
    for item in package.get("evidence_families") or []:
        feature = str((item.get("representative_feature") or {}).get("name") or "")
        if feature not in at0:
            continue
        contrasts = []
        signs: set[str] = set()
        for source, group in at0.groupby("profile_cohort", sort=True):
            profit = group.loc[group["cohort"].eq("PROFIT"), feature].to_numpy(float)
            loss = group.loc[group["cohort"].eq("LOSS"), feature].to_numpy(float)
            auc = evidence_module._auc(profit, loss)
            direction = ("UNDETERMINED" if not pd.notna(auc) else
                         "higher_in_PROFIT" if float(auc) > 0.5 else
                         "lower_in_PROFIT" if float(auc) < 0.5 else "no_separation")
            if direction in {"higher_in_PROFIT", "lower_in_PROFIT"}:
                signs.add(direction)
            contrasts.append({"profile_cohort": str(source),
                              "profit_anchors": int(np.isfinite(profit).sum()),
                              "loss_anchors": int(np.isfinite(loss).sum()),
                              "auc": _finite_number(auc), "direction": direction})
        confounded = len(signs) > 1
        row = {"feature": feature, "profile_cohort_contrasts": contrasts,
               "profile_selection_confound": confounded}
        rows.append(row)
        by_feature[feature] = row
    for item in package.get("evidence_families") or []:
        feature = str((item.get("representative_feature") or {}).get("name") or "")
        detail = by_feature.get(feature)
        if detail is None or not detail["profile_selection_confound"]:
            continue
        directions = ", ".join(
            f"{row['profile_cohort']}:{row['direction']}" for row in detail["profile_cohort_contrasts"])
        item["warnings"] = [*list(item.get("warnings") or []),
                            f"PROFILE_SELECTION_CONFOUND {directions}"]
    return rows


def _finite_number(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if np.isfinite(number) else None


def _execution_state_evidence(long: pd.DataFrame) -> dict[str, Any]:
    
    at0 = long.loc[long["relative_time_ms"].eq(0)].copy()
    feature_names = [name for name, spec in catalog.FEATURES.items()
                     if spec.value_type == "numeric" and name in at0]
    items: list[dict[str, Any]] = []
    for feature in feature_names:
        contrast = at0.loc[at0["cohort"].isin(["PROFIT", "LOSS"])].copy()
        profit = pd.to_numeric(
            contrast.loc[contrast["cohort"].eq("PROFIT"), feature], errors="coerce").to_numpy(float)
        loss = pd.to_numeric(
            contrast.loc[contrast["cohort"].eq("LOSS"), feature], errors="coerce").to_numpy(float)
        auc = evidence_module._auc(profit, loss)
        direction = ("higher_in_PROFIT" if np.isfinite(auc) and auc > 0.5 else
                     "lower_in_PROFIT" if np.isfinite(auc) and auc < 0.5 else
                     "no_separation" if np.isfinite(auc) else "UNDETERMINED")
        coverage_profit = float(np.isfinite(profit).mean()) if len(profit) else 0.0
        coverage_loss = float(np.isfinite(loss).mean()) if len(loss) else 0.0
        gap = abs(coverage_profit - coverage_loss)
        spec = catalog.FEATURES[feature]
        items.append({
            "evidence_id": f"EVX_STATE_{feature.upper()}",
            "family": evidence_module.family_of(spec),
            "representative_feature": {"name": feature, "definition_id": spec.definition_id},
            "observation_window": {"relative_time_ms": 0,
                                   "operator": "anchor_value_at_t"},
            "snapshot_contrast": {"profit_vs_loss": {
                "auc": _finite_number(auc), "direction": direction,
                "effect_strength": _finite_number(abs(auc - 0.5) if np.isfinite(auc) else np.nan),
                "median_diff": _finite_number(np.nanmedian(profit) - np.nanmedian(loss)
                                                if np.isfinite(profit).any() and np.isfinite(loss).any()
                                                else np.nan),
            }},
            "date_stability": _state_agreement(contrast, "date", feature, direction),
            "symbol_stability": _state_agreement(contrast, "symbol", feature, direction),
            "sample_counts": {"profit": int(np.isfinite(profit).sum()),
                              "loss": int(np.isfinite(loss).sum())},
            "coverage": {"PROFIT": coverage_profit, "LOSS": coverage_loss, "gap": gap},
            "independent_evidence": True,
            "warnings": ([f"MISSINGNESS_CONFOUND coverage_gap={gap:.2f}"]
                         if gap > 0.30 else []),
        })
    return {
        "schema": "execution_state_evidence.v1",
        "source": "stored FeatureProfile anchor timepoint t=0 only",
        "label_source": "canonical_execution_anchor_replay",
        "operator": "snapshot",
        "items": sorted(items, key=lambda item: str(item["evidence_id"])),
        "interpretation_boundary": (
            "t=0 stored Feature Profile of anchor value at that time. PROFIT/LOSS individual "
            "anchor canonical fixed-exit replay label and strategy PnL not."),
    }


def _execution_stop_avoidance_evidence(long: pd.DataFrame,
                                       context: Mapping[str, Any]) -> dict[str, Any]:
    
    at0 = long.loc[long["relative_time_ms"].eq(0)].copy()
    feature_names = [name for name, spec in catalog.FEATURES.items()
                     if spec.value_type == "numeric" and name in at0]
    items: list[dict[str, Any]] = []
    for feature in feature_names:
        contrast = at0.loc[at0["cohort"].isin(["PROFIT", "LOSS"])].copy()
        non_stop = pd.to_numeric(
            contrast.loc[contrast["cohort"].eq("PROFIT"), feature], errors="coerce").to_numpy(float)
        stop = pd.to_numeric(
            contrast.loc[contrast["cohort"].eq("LOSS"), feature], errors="coerce").to_numpy(float)
        auc = evidence_module._auc(non_stop, stop)
        direction = ("higher_in_NONSTOP" if np.isfinite(auc) and auc > 0.5 else
                     "lower_in_NONSTOP" if np.isfinite(auc) and auc < 0.5 else
                     "no_separation" if np.isfinite(auc) else "UNDETERMINED")
        agreement_direction = ("higher_in_PROFIT" if direction == "higher_in_NONSTOP" else
                               "lower_in_PROFIT" if direction == "lower_in_NONSTOP" else direction)
        coverage_non_stop = float(np.isfinite(non_stop).mean()) if len(non_stop) else 0.0
        coverage_stop = float(np.isfinite(stop).mean()) if len(stop) else 0.0
        gap = abs(coverage_non_stop - coverage_stop)
        spec = catalog.FEATURES[feature]
        items.append({
            "evidence_id": f"EVX_STOP_AVOID_{feature.upper()}",
            "family": evidence_module.family_of(spec),
            "representative_feature": {"name": feature, "definition_id": spec.definition_id},
            "observation_window": {"relative_time_ms": 0,
                                   "operator": "anchor_value_at_t"},
            "snapshot_contrast": {"nonstop_vs_stop": {
                "auc": _finite_number(auc), "direction": direction,
                "effect_strength": _finite_number(abs(auc - 0.5) if np.isfinite(auc) else np.nan),
                "median_diff": _finite_number(np.nanmedian(non_stop) - np.nanmedian(stop)
                                                if np.isfinite(non_stop).any() and np.isfinite(stop).any()
                                                else np.nan),
            }},
            "date_stability": _state_agreement(contrast, "date", feature, agreement_direction),
            "symbol_stability": _state_agreement(contrast, "symbol", feature, agreement_direction),
            "sample_counts": {"non_stop": int(np.isfinite(non_stop).sum()),
                              "stop": int(np.isfinite(stop).sum())},
            "coverage": {"NON_STOP": coverage_non_stop, "STOP": coverage_stop, "gap": gap},
            "independent_evidence": True,
            "warnings": ([f"MISSINGNESS_CONFOUND coverage_gap={gap:.2f}"]
                         if gap > 0.30 else []),
        })
    return {
        "schema": "execution_stop_avoidance_evidence.v1",
        "source": "stored FeatureProfile anchor timepoint t=0 only",
        "label_source": "canonical_execution_anchor_replay",
        "operator": "snapshot",
        "label_definition": dict(context),
        "items": sorted(items, key=lambda item: str(item["evidence_id"])),
        "interpretation_boundary": (
            "NON_STOP/STOP fixed canonical exit of exit reason from Discovery label is. "
            "NON_STOP not profit, this Evidence could avoid the immediate stop-loss path entry state "
            "observe only exit Do not learn or change the policy."),
    }


def _execution_recovery_path_evidence(long: pd.DataFrame,
                                      context: Mapping[str, Any]) -> dict[str, Any]:
    
    return _raw_path_snapshot_evidence(
        long, context,
        schema="execution_recovery_path_evidence.v1",
        evidence_prefix="EVX_RECOVERY_PATH",
        contrast_key="recovery_vs_persistent_adverse",
        positive_label="NET_RECOVERY",
        negative_label="PERSISTENT_ADVERSE",
        positive_count_key="net_recovery",
        negative_count_key="persistent_adverse",
        source_description=(
            "NET_RECOVERY/PERSISTENT_ADVERSE must be canonical exit post-fill, ignoring 30 seconds BID1 "
            "path diagnostics. profit/realization PnL or exit policy label not, this Evidence must be "
            "next entry Observe only the state."),
    )


def _execution_early_reversal_path_evidence(long: pd.DataFrame,
                                            context: Mapping[str, Any]) -> dict[str, Any]:
    
    return _raw_path_snapshot_evidence(
        long, context,
        schema="execution_early_reversal_path_evidence.v1",
        evidence_prefix="EVX_EARLY_REVERSAL_PATH",
        contrast_key="early_reversal_vs_persistent_adverse",
        positive_label="EARLY_RECOVERY_LATE_REVERSAL",
        negative_label="PERSISTENT_ADVERSE",
        positive_count_key="early_recovery_late_reversal",
        negative_count_key="persistent_adverse",
        source_description=(
            "EARLY_RECOVERY_LATE_REVERSAL/PERSISTENT_ADVERSE must be canonical exit post-fill, ignoring "
            "30 seconds BID1 path diagnostics. Positive cases initially exceeded costs, but 30 seconds endpoint were negative "
            "cases, this Evidence fixed trailing exit the next state that can be captured entry states only "
            "observe."),
    )


def _raw_path_snapshot_evidence(
        long: pd.DataFrame, context: Mapping[str, Any], *,
        schema: str, evidence_prefix: str, contrast_key: str,
        positive_label: str, negative_label: str,
        positive_count_key: str, negative_count_key: str,
        source_description: str,
) -> dict[str, Any]:
    
    at0 = long.loc[long["relative_time_ms"].eq(0)].copy()
    feature_names = [name for name, spec in catalog.FEATURES.items()
                     if spec.value_type == "numeric" and name in at0]
    items: list[dict[str, Any]] = []
    for feature in feature_names:
        contrast = at0.loc[at0["cohort"].isin(["PROFIT", "LOSS"])].copy()
        recovery = pd.to_numeric(
            contrast.loc[contrast["cohort"].eq("PROFIT"), feature], errors="coerce").to_numpy(float)
        adverse = pd.to_numeric(
            contrast.loc[contrast["cohort"].eq("LOSS"), feature], errors="coerce").to_numpy(float)
        auc = evidence_module._auc(recovery, adverse)
        direction = (f"higher_in_{positive_label}" if np.isfinite(auc) and auc > 0.5 else
                     f"lower_in_{positive_label}" if np.isfinite(auc) and auc < 0.5 else
                     "no_separation" if np.isfinite(auc) else "UNDETERMINED")
        agreement_direction = ("higher_in_PROFIT" if direction == f"higher_in_{positive_label}" else
                               "lower_in_PROFIT" if direction == f"lower_in_{positive_label}" else direction)
        coverage_recovery = float(np.isfinite(recovery).mean()) if len(recovery) else 0.0
        coverage_adverse = float(np.isfinite(adverse).mean()) if len(adverse) else 0.0
        gap = abs(coverage_recovery - coverage_adverse)
        spec = catalog.FEATURES[feature]
        items.append({
            "evidence_id": f"{evidence_prefix}_{feature.upper()}",
            "family": evidence_module.family_of(spec),
            "representative_feature": {"name": feature, "definition_id": spec.definition_id},
            "observation_window": {"relative_time_ms": 0, "operator": "anchor_value_at_t"},
            "snapshot_contrast": {contrast_key: {
                "auc": _finite_number(auc), "direction": direction,
                "effect_strength": _finite_number(abs(auc - 0.5) if np.isfinite(auc) else np.nan),
                "median_diff": _finite_number(np.nanmedian(recovery) - np.nanmedian(adverse)
                                                if np.isfinite(recovery).any() and np.isfinite(adverse).any()
                                                else np.nan),
            }},
            "date_stability": _state_agreement(contrast, "date", feature, agreement_direction),
            "symbol_stability": _state_agreement(contrast, "symbol", feature, agreement_direction),
            "sample_counts": {positive_count_key: int(np.isfinite(recovery).sum()),
                              negative_count_key: int(np.isfinite(adverse).sum())},
            "coverage": {positive_label: coverage_recovery,
                         negative_label: coverage_adverse, "gap": gap},
            "independent_evidence": True,
            "warnings": ([f"MISSINGNESS_CONFOUND coverage_gap={gap:.2f}"] if gap > 0.30 else []),
        })
    return {
        "schema": schema,
        "source": "stored FeatureProfile anchor timepoint t=0 only",
        "label_source": "canonical_execution_anchor_replay.raw_30s_diagnostic_path",
        "operator": "snapshot",
        "label_definition": dict(context),
        "items": sorted(items, key=lambda item: str(item["evidence_id"])),
        "interpretation_boundary": source_description,
    }


def _unavailable_execution_recovery_path_evidence(context: Mapping[str, Any]) -> dict[str, Any]:
    return _unavailable_raw_path_snapshot_evidence(
        context, schema="execution_recovery_path_evidence.v1",
        default_state="EXECUTION_RECOVERY_PATH_EVIDENCE_UNAVAILABLE")


def _unavailable_execution_early_reversal_path_evidence(
        context: Mapping[str, Any]) -> dict[str, Any]:
    return _unavailable_raw_path_snapshot_evidence(
        context, schema="execution_early_reversal_path_evidence.v1",
        default_state="EXECUTION_EARLY_REVERSAL_PATH_EVIDENCE_UNAVAILABLE")


def _unavailable_raw_path_snapshot_evidence(
        context: Mapping[str, Any], *, schema: str, default_state: str,
) -> dict[str, Any]:
    return {
        "schema": schema,
        "state": str(context.get("state") or default_state),
        "label_source": "canonical_execution_anchor_replay.raw_30s_diagnostic_path",
        "operator": "snapshot",
        "label_definition": dict(context),
        "items": [],
        "interpretation_boundary": str(context.get("interpretation_boundary") or ""),
    }


def _execution_recovery_path_temporal_evidence(long: pd.DataFrame,
                                               context: Mapping[str, Any]) -> dict[str, Any]:
    
    meta = ["anchor_id", "symbol", "date", "cohort"]
    feature_names = [name for name, spec in catalog.FEATURES.items()
                     if spec.value_type == "numeric" and name in long]
    items: list[dict[str, Any]] = []
    for lag_seconds in (1, 2, 5, 10):
        start_ms, end_ms = -int(lag_seconds * 1000), 0
        profile = long.loc[long["relative_time_ms"].isin([start_ms, end_ms])].copy()
        for feature in feature_names:
            values = profile.pivot_table(index=meta, columns="relative_time_ms",
                                         values=feature, aggfunc="first")
            if start_ms not in values or end_ms not in values:
                continue
            frame = values.reset_index()
            frame["difference"] = pd.to_numeric(frame[end_ms], errors="coerce") - pd.to_numeric(
                frame[start_ms], errors="coerce")
            contrast = frame.loc[frame["cohort"].isin(["PROFIT", "LOSS"])].copy()
            recovery = contrast.loc[contrast["cohort"].eq("PROFIT"), "difference"].to_numpy(float)
            adverse = contrast.loc[contrast["cohort"].eq("LOSS"), "difference"].to_numpy(float)
            auc = evidence_module._auc(recovery, adverse)
            direction = ("higher_in_NET_RECOVERY" if np.isfinite(auc) and auc > 0.5 else
                         "lower_in_NET_RECOVERY" if np.isfinite(auc) and auc < 0.5 else
                         "no_separation" if np.isfinite(auc) else "UNDETERMINED")
            agreement_direction = ("higher_in_PROFIT" if direction == "higher_in_NET_RECOVERY" else
                                   "lower_in_PROFIT" if direction == "lower_in_NET_RECOVERY" else direction)
            coverage_recovery = float(np.isfinite(recovery).mean()) if len(recovery) else 0.0
            coverage_adverse = float(np.isfinite(adverse).mean()) if len(adverse) else 0.0
            gap = abs(coverage_recovery - coverage_adverse)
            spec = catalog.FEATURES[feature]
            items.append({
                "evidence_id": f"EVT_RECOVERY_PATH_DIFFERENCE_{lag_seconds}S_{feature.upper()}",
                "family": evidence_module.family_of(spec),
                "representative_feature": {"name": feature, "definition_id": spec.definition_id},
                "expression": {"op": "difference",
                               "input": {"op": "primitive", "primitive_id": feature},
                               "lag": lag_seconds, "time_basis": "clock"},
                "observation_window": {"from_relative_time_ms": start_ms,
                                       "to_relative_time_ms": end_ms,
                                       "operator": "anchor_value_at_t_minus_lag_to_t"},
                "snapshot_contrast": {"recovery_vs_persistent_adverse": {
                    "auc": _finite_number(auc), "direction": direction,
                    "effect_strength": _finite_number(abs(auc - 0.5) if np.isfinite(auc) else np.nan),
                    "median_diff": _finite_number(np.nanmedian(recovery) - np.nanmedian(adverse)
                                                    if np.isfinite(recovery).any() and np.isfinite(adverse).any()
                                                    else np.nan),
                }},
                "date_stability": _temporal_agreement(contrast, "date", agreement_direction),
                "symbol_stability": _temporal_agreement(contrast, "symbol", agreement_direction),
                "sample_counts": {"net_recovery": int(np.isfinite(recovery).sum()),
                                  "persistent_adverse": int(np.isfinite(adverse).sum())},
                "coverage": {"NET_RECOVERY": coverage_recovery,
                             "PERSISTENT_ADVERSE": coverage_adverse, "gap": gap},
                "independent_evidence": True,
                "warnings": ([f"MISSINGNESS_CONFOUND coverage_gap={gap:.2f}"]
                             if gap > 0.30 else []),
            })
    return {
        "schema": "execution_recovery_path_temporal_evidence.v1",
        "source": "stored FeatureProfile pre-anchor timepoints only",
        "label_source": "canonical_execution_anchor_replay.raw_30s_diagnostic_path",
        "operator": "difference", "time_basis": "clock",
        "available_lag_seconds": [1, 2, 5, 10],
        "label_definition": dict(context),
        "items": sorted(items, key=lambda item: str(item["evidence_id"])),
        "interpretation_boundary": (
            "Changes use stored Feature Profile prior observations, NET_RECOVERY/"
            "PERSISTENT_ADVERSE must be canonical exit post-fill, ignoring 30 seconds BID1 raw path "
            "diagnostics. this Evidence must be exit/PnL without learning entry timing observe only."),
    }


def _unavailable_execution_recovery_path_temporal_evidence(
        context: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "schema": "execution_recovery_path_temporal_evidence.v1",
        "state": str(context.get("state") or "EXECUTION_RECOVERY_PATH_EVIDENCE_UNAVAILABLE"),
        "label_source": "canonical_execution_anchor_replay.raw_30s_diagnostic_path",
        "operator": "difference", "time_basis": "clock",
        "label_definition": dict(context), "items": [],
        "interpretation_boundary": str(context.get("interpretation_boundary") or ""),
    }


def _execution_fill_evidence(long: pd.DataFrame) -> dict[str, Any]:
    
    at0 = long.loc[long["relative_time_ms"].eq(0)].copy()
    feature_names = [name for name, spec in catalog.FEATURES.items()
                     if spec.value_type == "numeric" and name in at0]
    items: list[dict[str, Any]] = []
    for feature in feature_names:
        filled = pd.to_numeric(at0.loc[at0["cohort"].isin(["PROFIT", "LOSS"]), feature],
                               errors="coerce").to_numpy(float)
        unfilled = pd.to_numeric(at0.loc[at0["cohort"].eq("BACKGROUND"), feature],
                                 errors="coerce").to_numpy(float)
        auc = evidence_module._auc(filled, unfilled)
        direction = ("higher_in_FILLED" if np.isfinite(auc) and auc > 0.5 else
                     "lower_in_FILLED" if np.isfinite(auc) and auc < 0.5 else
                     "no_separation" if np.isfinite(auc) else "UNDETERMINED")
        coverage_filled = float(np.isfinite(filled).mean()) if len(filled) else 0.0
        coverage_unfilled = float(np.isfinite(unfilled).mean()) if len(unfilled) else 0.0
        gap = abs(coverage_filled - coverage_unfilled)
        spec = catalog.FEATURES[feature]
        items.append({
            "evidence_id": f"EVX_FILL_{feature.upper()}",
            "family": evidence_module.family_of(spec),
            "representative_feature": {"name": feature, "definition_id": spec.definition_id},
            "observation_window": {"relative_time_ms": 0,
                                   "operator": "anchor_value_at_t"},
            "snapshot_contrast": {"filled_vs_unfilled": {
                "auc": _finite_number(auc), "direction": direction,
                "effect_strength": _finite_number(abs(auc - 0.5) if np.isfinite(auc) else np.nan),
                "median_diff": _finite_number(np.nanmedian(filled) - np.nanmedian(unfilled)
                                                if np.isfinite(filled).any() and np.isfinite(unfilled).any()
                                                else np.nan),
            }},
            "date_stability": _execution_fill_agreement(at0, "date", feature, direction),
            "symbol_stability": _execution_fill_agreement(at0, "symbol", feature, direction),
            "sample_counts": {"filled": int(np.isfinite(filled).sum()),
                              "unfilled": int(np.isfinite(unfilled).sum())},
            "coverage": {"FILLED": coverage_filled, "UNFILLED": coverage_unfilled, "gap": gap},
            "independent_evidence": True,
            "warnings": ([f"MISSINGNESS_CONFOUND coverage_gap={gap:.2f}"]
                         if gap > 0.30 else []),
        })
    return {
        "schema": "execution_fill_evidence.v1",
        "source": "stored FeatureProfile anchor timepoint t=0 only",
        "label_source": "canonical_execution_anchor_replay",
        "operator": "snapshot",
        "items": sorted(items, key=lambda item: str(item["evidence_id"])),
        "interpretation_boundary": (
            "FILLED/UNFILLED original Profile BACKGROUND anchor independent canonical BID1 queue "
            "replay result. Fill-possibility diagnostics rather than strategy PnL or profit predictions."),
    }


def _execution_temporal_evidence(long: pd.DataFrame) -> dict[str, Any]:
    
    meta = ["anchor_id", "symbol", "date", "cohort"]
    feature_names = [name for name, spec in catalog.FEATURES.items()
                     if spec.value_type == "numeric" and name in long]
    items: list[dict[str, Any]] = []


    for lag_seconds in (1, 2, 5, 10):
        start_ms, end_ms = -int(lag_seconds * 1000), 0
        profile = long.loc[long["relative_time_ms"].isin([start_ms, end_ms])].copy()
        for feature in feature_names:
            values = profile.pivot_table(index=meta, columns="relative_time_ms",
                                         values=feature, aggfunc="first")
            if start_ms not in values or end_ms not in values:
                continue
            frame = values.reset_index()
            frame["difference"] = pd.to_numeric(frame[end_ms], errors="coerce") - pd.to_numeric(
                frame[start_ms], errors="coerce")
            contrast = frame.loc[frame["cohort"].isin(["PROFIT", "LOSS"])].copy()
            profit = contrast.loc[contrast["cohort"].eq("PROFIT"), "difference"].to_numpy(float)
            loss = contrast.loc[contrast["cohort"].eq("LOSS"), "difference"].to_numpy(float)
            auc = evidence_module._auc(profit, loss)
            direction = ("higher_in_PROFIT" if np.isfinite(auc) and auc > 0.5 else
                         "lower_in_PROFIT" if np.isfinite(auc) and auc < 0.5 else
                         "no_separation" if np.isfinite(auc) else "UNDETERMINED")
            date_stability = _temporal_agreement(contrast, "date", direction)
            symbol_stability = _temporal_agreement(contrast, "symbol", direction)
            coverage_profit = float(np.isfinite(profit).mean()) if len(profit) else 0.0
            coverage_loss = float(np.isfinite(loss).mean()) if len(loss) else 0.0
            gap = abs(coverage_profit - coverage_loss)
            spec = catalog.FEATURES[feature]
            items.append({
                "evidence_id": f"EVT_DIFFERENCE_{lag_seconds}S_{feature.upper()}",
                "family": evidence_module.family_of(spec),
                "representative_feature": {"name": feature, "definition_id": spec.definition_id},
                "expression": {"op": "difference",
                               "input": {"op": "primitive", "primitive_id": feature},
                               "lag": lag_seconds, "time_basis": "clock"},
                "observation_window": {"from_relative_time_ms": start_ms,
                                       "to_relative_time_ms": end_ms,
                                       "operator": "anchor_value_at_t_minus_lag_to_t"},
                "snapshot_contrast": {"profit_vs_loss": {
                    "auc": _finite_number(auc), "direction": direction,
                    "effect_strength": _finite_number(abs(auc - 0.5) if np.isfinite(auc) else np.nan),
                    "median_diff": _finite_number(np.nanmedian(profit) - np.nanmedian(loss)
                                                    if np.isfinite(profit).any() and np.isfinite(loss).any()
                                                    else np.nan),
                }},
                "date_stability": date_stability,
                "symbol_stability": symbol_stability,
                "sample_counts": {"profit": int(np.isfinite(profit).sum()),
                                  "loss": int(np.isfinite(loss).sum())},
                "coverage": {"PROFIT": coverage_profit, "LOSS": coverage_loss, "gap": gap},
                "independent_evidence": True,
                "warnings": ([f"MISSINGNESS_CONFOUND coverage_gap={gap:.2f}"]
                             if gap > 0.30 else []),
            })
    return {
        "schema": "execution_temporal_evidence.v1",
        "source": "stored FeatureProfile pre-anchor timepoints only",
        "label_source": "canonical_execution_anchor_replay",
        "operator": "difference", "time_basis": "clock",
        "available_lag_seconds": [1, 2, 5, 10],
        "items": sorted(items, key=lambda item: str(item["evidence_id"])),
        "interpretation_boundary": (
            "`t-lag`and `t`uses the stored Feature Profile prior observation. "
            "PROFIT/LOSS individual anchor canonical fixed-exit replay label and strategy PnL not."),
    }


def _temporal_agreement(frame: pd.DataFrame, axis: str, direction: str) -> dict[str, Any]:
    
    agrees, total = 0, 0
    for _name, group in frame.groupby(axis, sort=True):
        profit = group.loc[group["cohort"].eq("PROFIT"), "difference"].to_numpy(float)
        loss = group.loc[group["cohort"].eq("LOSS"), "difference"].to_numpy(float)
        auc = evidence_module._auc(profit, loss)
        local = ("higher_in_PROFIT" if np.isfinite(auc) and auc > 0.5 else
                 "lower_in_PROFIT" if np.isfinite(auc) and auc < 0.5 else None)
        if local is None:
            continue
        total += 1
        agrees += int(local == direction)
    return {"agreement": int(agrees), "total": int(total),
            "ratio": _finite_number(agrees / total if total else np.nan)}


def _state_agreement(frame: pd.DataFrame, axis: str, feature: str, direction: str) -> dict[str, Any]:
    
    agrees, total = 0, 0
    for _name, group in frame.groupby(axis, sort=True):
        profit = pd.to_numeric(group.loc[group["cohort"].eq("PROFIT"), feature],
                               errors="coerce").to_numpy(float)
        loss = pd.to_numeric(group.loc[group["cohort"].eq("LOSS"), feature],
                             errors="coerce").to_numpy(float)
        auc = evidence_module._auc(profit, loss)
        local = ("higher_in_PROFIT" if np.isfinite(auc) and auc > 0.5 else
                 "lower_in_PROFIT" if np.isfinite(auc) and auc < 0.5 else None)
        if local is None:
            continue
        total += 1
        agrees += int(local == direction)
    return {"agreement": int(agrees), "total": int(total),
            "ratio": _finite_number(agrees / total if total else np.nan)}


def _execution_fill_agreement(frame: pd.DataFrame, axis: str, feature: str,
                              direction: str) -> dict[str, Any]:
    
    agrees, total = 0, 0
    for _name, group in frame.groupby(axis, sort=True):
        filled = pd.to_numeric(group.loc[group["cohort"].isin(["PROFIT", "LOSS"]), feature],
                               errors="coerce").to_numpy(float)
        unfilled = pd.to_numeric(group.loc[group["cohort"].eq("BACKGROUND"), feature],
                                 errors="coerce").to_numpy(float)
        auc = evidence_module._auc(filled, unfilled)
        local = ("higher_in_FILLED" if np.isfinite(auc) and auc > 0.5 else
                 "lower_in_FILLED" if np.isfinite(auc) and auc < 0.5 else None)
        if local is None:
            continue
        total += 1
        agrees += int(local == direction)
    return {"agreement": int(agrees), "total": int(total),
            "ratio": _finite_number(agrees / total if total else np.nan)}


def entry_execution_alignment(anchors: pd.DataFrame, *,
                              missing_outcome_columns: list[str] | tuple[str, ...]) -> dict[str, Any]:
    
    required = {"entry_queue_status", "entry_queue_fraction", "entry_fill_before_oracle_ask"}
    missing = sorted(required & {str(value) for value in missing_outcome_columns})
    profit = anchors.loc[anchors["cohort"].astype(str).eq("PROFIT")].copy()
    known = (not missing and not profit.empty
             and profit["entry_queue_status"].notna().any()
             and profit["entry_fill_before_oracle_ask"].notna().any())
    if not known:
        return {
            "state": "ENTRY_QUEUE_UNOBSERVED",
            "profit_anchor_count": int(len(profit)),
            "fillable_profit_anchor_count": 0,
            "fillable_profit_anchor_rate": None,
            "missing_columns": missing,
            "note": ("stored Profile at BID1 queue fills and oracle ASK Without preceding fill status, "
                     "PROFIT cohort executable entry cannot be interpreted as evidence."),
        }
    status = profit["entry_queue_status"].fillna("missing").astype(str)
    fillable = profit["entry_fill_before_oracle_ask"].fillna(False).astype(bool)
    count = int(fillable.sum())
    return {
        "state": "ENTRY_QUEUE_OBSERVED",
        "profit_anchor_count": int(len(profit)),
        "fillable_profit_anchor_count": count,
        "fillable_profit_anchor_rate": float(count / len(profit)) if len(profit) else None,
        "entry_queue_status_counts": {str(key): int(value)
                                      for key, value in status.value_counts().sort_index().items()},
        "queue_fractions": sorted({float(value) for value in profit["entry_queue_fraction"].dropna()}),
        "missing_columns": [],
        "note": ("This information is stored Profile of BID1 queue auxiliary fill records. canonical exit profit or "
                 "Validation/Final do not imply results."),
    }
