from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

import numpy as np
import pandas as pd

from .. import canonical as K
from ..config import TICK_ROOT, clean, execution_workers, sha256_json, write_json
from ..ledger import CENSORED, FILLED, UNFILLED
from ..outcome import EARLY_RECOVERY_LATE_REVERSAL, NET_RECOVERY, PERSISTENT_ADVERSE
from . import profile
from .profile import ProfileSelection


SCHEMA_VERSION = "execution_anchor_replay.v2"



EXECUTION_EVIDENCE_SOURCE_PROFILE_COHORTS = ("BACKGROUND",)
STOP_EXIT_REASONS = frozenset({"stop_bid1", "stop_bid1_after_trailing"})


def input_signature(selection: ProfileSelection) -> dict[str, Any]:
    
    records = anchor_records(selection)
    return {
        "selection": clean(selection.as_input()),
        "anchor_count": len(records),
        "anchor_sha256": sha256_json(records),
    }


def anchor_records(selection: ProfileSelection) -> list[dict[str, Any]]:
    
    _long, anchors = profile.load(selection)
    return _anchor_records(anchors)


def run(selection: ProfileSelection, output: Path, *, root: Path = TICK_ROOT,
        workers: int | None = None) -> dict[str, Any]:
    
    workers = execution_workers() if workers is None else int(workers)
    if workers < 1:
        raise ValueError("execution anchor worker count must be at least 1")
    _long, anchors = profile.load(selection)
    records = _anchor_records(anchors)
    signature = {
        "selection": clean(selection.as_input()),
        "anchor_count": len(records),
        "anchor_sha256": sha256_json(records),
    }
    output = Path(output)
    ledger_root = output / "ledgers"
    ledger_root.mkdir(parents=True, exist_ok=True)

    indexed = _indexed_anchors(anchors)
    ledgers: list[pd.DataFrame] = []
    manifests: list[dict[str, Any]] = []
    unavailable: dict[str, str] = {}
    for date, group in indexed.groupby("date", sort=True):
        contracts, members = _anchor_contracts(group)
        ledger_path = ledger_root / f"{date}.parquet"
        manifest = K.run_backtest(
            contracts, members, [str(date)], ledger_path, workers=workers, root=Path(root),


            strict_contract=False,
        )
        manifests.append(_manifest_summary(manifest, date=str(date), ledger_path=ledger_path))
        for item in [*(manifest.get("missing") or []), *(manifest.get("errors") or [])]:
            contract_id = str(item.get("contract_id") or "")
            if contract_id:
                unavailable[contract_id] = str(item.get("reason") or item.get("error") or "unavailable")
        frame = pd.read_parquet(ledger_path)
        if len(frame):
            ledgers.append(frame)

    replayed = (pd.concat(ledgers, ignore_index=True) if ledgers else pd.DataFrame())
    outcomes = _outcomes(indexed, replayed, unavailable)
    outcomes_path = output / "anchor_execution_outcomes.parquet"
    outcomes.to_parquet(outcomes_path, index=False)
    summary = _summary(outcomes, manifests)
    write_json(output / "execution_anchor_summary.json", summary)
    return {
        "schema": SCHEMA_VERSION,
        "input": signature,
        "canonical_backtest_profile_id": K.CANONICAL["profile_id"],
        "canonical_backtest_profile_hash": K.CANONICAL["profile_sha256"],
        "execution_definition": {
            "entry": "stored anchor tick from canonical BID1 queue entry",
            "exit": "unchanged canonical fixed exit",
            "independence": "each anchor replay as independent orders; anchor between position blocking not shared",
            "use": "Discovery execution-alignment diagnostic only",
            "not_a_strategy_pnl": True,
        },
        "summary": summary,
        "outcomes_path": str(outcomes_path),
        "ledger_manifests": manifests,
    }


def execution_labelled_profile(
        selection: ProfileSelection, replay: Mapping[str, Any], *,
        source_profile_cohorts: tuple[str, ...] = EXECUTION_EVIDENCE_SOURCE_PROFILE_COHORTS,
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    
    signature = input_signature(selection)
    if replay.get("input") != signature:
        raise ValueError("Execution replay and execution Evidence of Feature Profile Inputs differ")
    outcome_path = Path(str(replay.get("outcomes_path") or ""))
    if not outcome_path.is_file():
        raise FileNotFoundError("Execution replay of anchor outcome No ledger")
    outcomes = pd.read_parquet(outcome_path)
    needed = {"anchor_id", "profile_cohort", "execution_label"}
    if not needed <= set(outcomes):
        raise ValueError("Execution replay outcome in the ledger execution label is missing")
    source_cohorts = tuple(dict.fromkeys(str(value) for value in source_profile_cohorts))
    if not source_cohorts:
        raise ValueError("Execution Evidence original Profile cohort is empty")
    label_map = {
        "EXECUTED_PROFIT": "PROFIT",
        "EXECUTED_LOSS": "LOSS",
        "ENTRY_UNFILLED": "BACKGROUND",
    }
    source_outcomes = outcomes.loc[outcomes["profile_cohort"].isin(source_cohorts)].copy()
    labels = source_outcomes.loc[source_outcomes["execution_label"].isin(label_map),
                          ["anchor_id", "profile_cohort", "execution_label"]].copy()
    if labels["anchor_id"].duplicated().any():
        raise ValueError("Execution replay outcome in the ledger anchor is duplicated")
    labels["cohort"] = labels["execution_label"].map(label_map)
    long, anchors = profile.load(selection)
    anchors = anchors.drop(columns=["cohort"]).merge(
        labels[["anchor_id", "profile_cohort", "cohort"]], on="anchor_id", how="inner")
    long = long.drop(columns=["cohort"]).merge(labels[["anchor_id", "cohort"]],
                                                 on="anchor_id", how="inner")
    long = long.merge(labels[["anchor_id", "profile_cohort"]], on="anchor_id", how="inner")
    counts = anchors["cohort"].value_counts().to_dict()




    complete = set(counts) == {"PROFIT", "LOSS", "BACKGROUND"}
    context = {
        "state": ("EXECUTION_EVIDENCE_READY" if complete
                  else "EXECUTION_EVIDENCE_INCOMPLETE"),
        "label_source": "canonical_execution_anchor_replay",
        "source_profile_cohorts": list(source_cohorts),
        "source_anchor_count": int(len(source_outcomes)),
        "source_execution_label_counts": {
            str(key): int(value)
            for key, value in source_outcomes["execution_label"].value_counts().sort_index().items()},
        "profit_rule": "canonical order filled and net_bps > 0",
        "loss_rule": "canonical order filled and net_bps <= 0",
        "background_rule": (
            "source is original Profile BACKGROUND; within that source, canonical entry order was unfilled"),
        "original_profile_preserved": True,
        "execution_label_counts": {str(key): int(value)
                                   for key, value in outcomes["execution_label"].value_counts().sort_index().items()},
        "evidence_cohort_counts": {str(key): int(value) for key, value in counts.items()},
        "interpretation_boundary": (
            "execution label is Discovery anchor independent per canonical replay comes from. "
            "original Profile of BACKGROUND profit/A time-matched sample not selected by profit or loss outcomes, "
            "only within that sample canonical fill outcomes PROFIT/LOSS/unfilled BACKGROUND changed to. "
            "Feature must be anchor Uses only pre-observation inputs, label but the label is a future execution outcome."
        ),
    }
    return long.reset_index(drop=True), anchors.reset_index(drop=True), context


def execution_stop_avoidance_profile(
        selection: ProfileSelection, replay: Mapping[str, Any], *,
        source_profile_cohorts: tuple[str, ...] = EXECUTION_EVIDENCE_SOURCE_PROFILE_COHORTS,
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    
    signature = input_signature(selection)
    if replay.get("input") != signature:
        raise ValueError("Execution replay and stop-avoidance Evidence of Feature Profile Inputs differ")
    outcome_path = Path(str(replay.get("outcomes_path") or ""))
    if not outcome_path.is_file():
        raise FileNotFoundError("Execution replay outcome No ledger")
    outcomes = pd.read_parquet(outcome_path)
    needed = {"anchor_id", "profile_cohort", "execution_label", "exit_reason"}
    if not needed <= set(outcomes):
        raise ValueError("Execution replay outcome in the ledger stop-avoidance label No inputs")
    source_cohorts = tuple(dict.fromkeys(str(value) for value in source_profile_cohorts))
    if not source_cohorts:
        raise ValueError("Stop-avoidance Evidence original Profile cohort is empty")
    source = outcomes.loc[
        outcomes["profile_cohort"].isin(source_cohorts)
        & outcomes["execution_label"].isin(["EXECUTED_PROFIT", "EXECUTED_LOSS"])
        & outcomes["exit_reason"].notna(),
        ["anchor_id", "profile_cohort", "exit_reason"],
    ].copy()
    if source["anchor_id"].duplicated().any():
        raise ValueError("Execution replay outcome in the ledger anchor is duplicated")
    source["stop_avoidance_label"] = np.where(
        source["exit_reason"].astype(str).isin(STOP_EXIT_REASONS), "STOP", "NON_STOP")


    source["cohort"] = np.where(source["stop_avoidance_label"].eq("NON_STOP"),
                                "PROFIT", "LOSS")
    long, anchors = profile.load(selection)
    labels = source[["anchor_id", "profile_cohort", "cohort", "stop_avoidance_label"]]
    anchors = anchors.drop(columns=["cohort"]).merge(
        labels[["anchor_id", "profile_cohort", "cohort", "stop_avoidance_label"]],
        on="anchor_id", how="inner")
    long = long.drop(columns=["cohort"]).merge(
        labels[["anchor_id", "cohort", "stop_avoidance_label"]], on="anchor_id", how="inner")
    counts = source["stop_avoidance_label"].value_counts().sort_index()
    context = {
        "state": ("EXECUTION_STOP_AVOIDANCE_EVIDENCE_READY"
                  if set(counts.index) == {"STOP", "NON_STOP"}
                  else "EXECUTION_STOP_AVOIDANCE_EVIDENCE_INCOMPLETE"),
        "label_source": "canonical_execution_anchor_replay",
        "source_profile_cohorts": list(source_cohorts),
        "source_anchor_count": int(len(source)),
        "label_counts": {str(key): int(value) for key, value in counts.items()},
        "stop_exit_reasons": sorted(STOP_EXIT_REASONS),
        "positive_label": "NON_STOP",
        "negative_label": "STOP",
        "interpretation_boundary": (
            "NON_STOP profit label not. fixed canonical exit to the immediate stop-loss category "
            "a fill not ending in this category, This comparison Discovery entry-harm is diagnostic only. "
            "Exit rules remain unchanged."),
    }
    return long.reset_index(drop=True), anchors.reset_index(drop=True), context


def execution_recovery_path_profile(
        selection: ProfileSelection, replay: Mapping[str, Any], *,
        source_profile_cohorts: tuple[str, ...] = EXECUTION_EVIDENCE_SOURCE_PROFILE_COHORTS,
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    
    return _raw_path_profile(
        selection, replay, source_profile_cohorts=source_profile_cohorts,
        positive_label=NET_RECOVERY, negative_label=PERSISTENT_ADVERSE,
        state_prefix="EXECUTION_RECOVERY_PATH_EVIDENCE",
        name="Recovery-path",
        interpretation=(
            "NET_RECOVERY/PERSISTENT_ADVERSE post-fill entry price relative to 30 seconds BID1 raw path of  "
            "endpoint Diagnostics determined only by the observed path label is. canonical exit, exit reason, realization PnL is  "
            "this label not used for, This comparison Discovery entry Used only for state observation. "
            "Exit rules remain unchanged."),
    )


def execution_early_reversal_path_profile(
        selection: ProfileSelection, replay: Mapping[str, Any], *,
        source_profile_cohorts: tuple[str, ...] = EXECUTION_EVIDENCE_SOURCE_PROFILE_COHORTS,
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    
    return _raw_path_profile(
        selection, replay, source_profile_cohorts=source_profile_cohorts,
        positive_label=EARLY_RECOVERY_LATE_REVERSAL, negative_label=PERSISTENT_ADVERSE,
        state_prefix="EXECUTION_EARLY_REVERSAL_PATH_EVIDENCE",
        name="Early-reversal-path",
        interpretation=(
            "EARLY_RECOVERY_LATE_REVERSAL/PERSISTENT_ADVERSE post-fill entry price relative to 30 seconds "
            "BID1 raw path diagnostics based only on label is. positive cases 30 exceeded costs before the end in seconds "
            "recovered, but endpoint were negative cases. canonical exit, exit reason, realization PnL is  "
            "this label not used for, This comparison uses fixed trailing exit observable through entry "
            "state Discovery Observe only; do not learn exit rules."),
    )


def _raw_path_profile(
        selection: ProfileSelection, replay: Mapping[str, Any], *,
        source_profile_cohorts: tuple[str, ...], positive_label: str, negative_label: str,
        state_prefix: str, name: str, interpretation: str,
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    
    signature = input_signature(selection)
    if replay.get("input") != signature:
        raise ValueError(f"Execution replay and {name} Evidence of Feature Profile Inputs differ")
    outcome_path = Path(str(replay.get("outcomes_path") or ""))
    if not outcome_path.is_file():
        raise FileNotFoundError("Execution replay outcome No ledger")
    outcomes = pd.read_parquet(outcome_path)
    needed = {"anchor_id", "profile_cohort", "execution_label"}
    if not needed <= set(outcomes):
        raise ValueError(f"Execution replay outcome in the ledger {name} label No inputs")
    source_cohorts = tuple(dict.fromkeys(str(value) for value in source_profile_cohorts))
    if not source_cohorts:
        raise ValueError(f"{name} Evidence original Profile cohort is empty")
    long, anchors = profile.load(selection)
    if "diagnostic_cohort" not in outcomes:
        return long.iloc[0:0].copy(), anchors.iloc[0:0].copy(), {
            "state": f"{state_prefix}_UNAVAILABLE",
            "label_source": "canonical_execution_anchor_replay.raw_30s_diagnostic_path",
            "source_profile_cohorts": list(source_cohorts),
            "reason": "execution anchor replay outcome at diagnostic_cohort value",
            "original_profile_preserved": True,
            "interpretation_boundary": (
                "this replay artifact raw 30 path in seconds label version before preservation. "
                "existing execution/exit Evidence remains usable raw-path Evidence Do not create."),
        }
    source = outcomes.loc[
        outcomes["profile_cohort"].isin(source_cohorts)
        & outcomes["execution_label"].isin(["EXECUTED_PROFIT", "EXECUTED_LOSS"])
        & outcomes["diagnostic_cohort"].isin([positive_label, negative_label]),
        ["anchor_id", "profile_cohort", "diagnostic_cohort"],
    ].copy()
    if source["anchor_id"].duplicated().any():
        raise ValueError("Execution replay outcome in the ledger anchor is duplicated")
    source["cohort"] = np.where(source["diagnostic_cohort"].eq(positive_label),
                                 "PROFIT", "LOSS")
    labels = source[["anchor_id", "profile_cohort", "cohort", "diagnostic_cohort"]]
    anchors = anchors.drop(columns=["cohort"]).merge(labels, on="anchor_id", how="inner")
    long = long.drop(columns=["cohort"]).merge(
        labels[["anchor_id", "cohort", "diagnostic_cohort"]], on="anchor_id", how="inner")
    counts = source["diagnostic_cohort"].value_counts().sort_index()
    context = {
        "state": (f"{state_prefix}_READY"
                  if set(counts.index) == {positive_label, negative_label}
                  else f"{state_prefix}_INCOMPLETE"),
        "label_source": "canonical_execution_anchor_replay.raw_30s_diagnostic_path",
        "source_profile_cohorts": list(source_cohorts),
        "source_anchor_count": int(len(source)),
        "label_counts": {str(key): int(value) for key, value in counts.items()},
        "positive_label": positive_label,
        "negative_label": negative_label,
        "original_profile_preserved": True,
        "interpretation_boundary": interpretation,
    }
    return long.reset_index(drop=True), anchors.reset_index(drop=True), context


def _anchor_records(anchors: pd.DataFrame) -> list[dict[str, Any]]:
    required = ("anchor_id", "cohort", "cluster_id", "symbol", "date", "tick")
    missing = [name for name in required if name not in anchors]
    if missing:
        raise ValueError(f"Execution anchor replay required for Profile column is missing: {missing}")
    frame = anchors.loc[:, list(required)].copy()
    frame["symbol"] = frame["symbol"].astype(str).str.zfill(6)
    frame["date"] = frame["date"].astype(str)
    frame["tick"] = pd.to_numeric(frame["tick"], errors="raise").astype(int)
    return [{key: (int(value) if key == "tick" else str(value)) for key, value in row.items()}
            for row in frame.sort_values(["cluster_id", "symbol", "date", "tick", "cohort", "anchor_id"])
            .to_dict(orient="records")]


def _indexed_anchors(anchors: pd.DataFrame) -> pd.DataFrame:
    records = _anchor_records(anchors)
    frame = pd.DataFrame(records)
    frame.insert(0, "contract_id", [f"EAR_{index:06d}" for index in range(len(frame))])
    if frame["anchor_id"].duplicated().any():
        raise ValueError("Feature Profile anchor_id is duplicated")
    return frame


def _anchor_contracts(group: pd.DataFrame) -> tuple[dict[str, dict[str, Any]], dict[str, list[str]]]:
    contracts: dict[str, dict[str, Any]] = {}
    members: dict[str, list[str]] = {}
    for row in group.itertuples(index=False):
        contract_id = str(row.contract_id)
        contracts[contract_id] = {
            "hypothesis_id": contract_id,
            "diagnostic_frozen_entry_ticks": [int(row.tick)],
            "diagnostic_anchor_id": str(row.anchor_id),
        }
        members[contract_id] = [str(row.symbol).zfill(6)]
    return contracts, members


def _manifest_summary(manifest: Mapping[str, Any], *, date: str, ledger_path: Path) -> dict[str, Any]:
    return {
        "date": str(date), "ledger_path": str(ledger_path),
        "rows": int(manifest.get("rows") or 0),
        "totals": dict(manifest.get("totals") or {}),
        "missing_count": len(manifest.get("missing") or []),
        "error_count": len(manifest.get("errors") or []),
    }


def _outcomes(indexed: pd.DataFrame, replayed: pd.DataFrame,
              unavailable: Mapping[str, str]) -> pd.DataFrame:
    rows = indexed.copy()
    columns = ["contract_id", "status", "fill_tick", "exit_tick", "entry_price", "net_bps",
               "gross_bps", "exit_reason", "holding_seconds", "diagnostic_cohort",
               "max_favorable_gross_bps", "max_adverse_gross_bps"]
    available = [name for name in columns if name in replayed]
    ledger_rows = replayed.loc[:, available].copy() if available else pd.DataFrame(columns=columns)
    if len(ledger_rows) and ledger_rows["contract_id"].duplicated().any():
        raise ValueError("anchor replay contract per decision more than one")
    rows = rows.merge(ledger_rows, on="contract_id", how="left")
    rows = rows.rename(columns={"cohort": "profile_cohort", "status": "ledger_status"})
    rows["execution_label"] = rows.apply(
        lambda row: _execution_label(row.get("ledger_status"), row.get("net_bps"),
                                     str(row["contract_id"]) in unavailable), axis=1)
    rows["unavailable_reason"] = rows["contract_id"].map(dict(unavailable))
    return rows.sort_values(["cluster_id", "symbol", "date", "tick", "profile_cohort"]).reset_index(drop=True)


def _execution_label(status: Any, net_bps: Any, unavailable: bool) -> str:
    if unavailable or pd.isna(status):
        return "DATA_UNAVAILABLE"
    if str(status) == FILLED:
        value = float(net_bps)
        return "EXECUTED_PROFIT" if np.isfinite(value) and value > 0.0 else "EXECUTED_LOSS"
    if str(status) == UNFILLED:
        return "ENTRY_UNFILLED"
    if str(status) == CENSORED:
        return "EXECUTION_CENSORED"
    return "DATA_UNAVAILABLE"


def _summary(outcomes: pd.DataFrame, manifests: list[Mapping[str, Any]]) -> dict[str, Any]:
    labels = outcomes["execution_label"].value_counts().sort_index()
    filled = outcomes.loc[outcomes["execution_label"].isin(["EXECUTED_PROFIT", "EXECUTED_LOSS"])].copy()
    net = pd.to_numeric(filled.get("net_bps"), errors="coerce")
    counts = {str(key): int(value) for key, value in labels.items()}
    by_profile = (outcomes.groupby(["profile_cohort", "execution_label"]).size().unstack(fill_value=0)
                  if len(outcomes) else pd.DataFrame())
    return {
        "anchor_count": int(len(outcomes)),
        "execution_label_counts": counts,
        "filled_anchor_count": int(len(filled)),
        "filled_anchor_rate": (float(len(filled) / len(outcomes)) if len(outcomes) else None),
        "executed_profit_rate_among_fills": (
            float((filled["execution_label"] == "EXECUTED_PROFIT").mean()) if len(filled) else None),
        "filled_net_bps": {
            "mean": _number(net.mean()), "median": _number(net.median()),
            "positive_count": int((net > 0.0).sum()), "nonpositive_count": int((net <= 0.0).sum()),
        },
        "profile_cohort_by_execution_label": {
            str(index): {str(column): int(value) for column, value in row.items()}
            for index, row in by_profile.iterrows()
        },
        "ledger_dates": [dict(value) for value in manifests],
        "interpretation_boundary": (
            "stored Feature Profile anchor independent per canonical replayed orders Discovery diagnostics. "
            "anchor do not share position blocking so total net profit and loss·and the mean "
            "do not represent an executable strategy PnL, Validation, Final or OOS not fill evidence."
        ),
    }


def _number(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if np.isfinite(number) else None
