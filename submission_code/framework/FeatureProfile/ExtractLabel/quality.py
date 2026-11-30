from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable

import numpy as np
import pandas as pd

from .extract import (HorizonSpec, STANDARD_HORIZONS, _time_text, _validate_horizons,
                      fill_short_false_gaps, find_contiguous_runs, njit)


QUALITY_REGION_SCHEMA = "maker_quality_profit_region.v2"


NO_LABEL = 0
ROBUST_PROFIT = 1
RISK_FAIL = 2
TRANSIENT = 3
THIN = 4
ADVERSE = 5
OUTCOME_NAMES = {NO_LABEL: "NO_LABEL", ROBUST_PROFIT: "ROBUST_PROFIT",
                 RISK_FAIL: "RISK_FAIL", TRANSIENT: "TRANSIENT",
                 THIN: "THIN", ADVERSE: "ADVERSE"}

QUALITY_REGION_COLUMNS = (
    "horizon_key", "horizon_kind", "horizon_value",
    "start_tick", "end_tick", "length_ticks",
    "start_time", "start_time_us", "end_time_us",
    "entry_bid", "window_end_tick", "window_end_seconds",
    "profit_streak_start_tick", "profit_streak_start_hold_ticks",
    "profit_streak_start_seconds",
    "confirmation_tick", "confirmation_hold_ticks", "confirmation_hold_seconds",
    "confirmation_ask", "confirmation_net_bps", "preconfirmation_mae_net_bps",
    "oracle_ask_tick", "oracle_hold_ticks", "oracle_hold_seconds",
    "oracle_best_ask_net_bps", "fixed_net_bps",
    "raw_qualified_ticks_in_region", "gap_filled_ticks_in_region",
)


@dataclass(frozen=True)
class QualityContract:
    

    fee_bps_rt: float = 23.0
    min_profit_bps: float = 10.0
    min_profit_streak_ticks: int = 10
    mae_floor_bps: float = -60.0
    min_region_ticks: int = 5
    max_gap_ticks: int = 2

    def __post_init__(self) -> None:
        if self.fee_bps_rt < 0:
            raise ValueError("fee_bps_rt must be must be >= 0")
        if self.min_profit_bps < 0:
            raise ValueError("min_profit_bps must be must be >= 0")
        if self.min_profit_streak_ticks < 1:
            raise ValueError("min_profit_streak_ticks must be at least 1")
        if self.mae_floor_bps > self.min_profit_bps:
            raise ValueError("mae_floor_bps is min_profit_bps cannot exceed")
        if self.min_region_ticks < 1:
            raise ValueError("min_region_ticks must be at least 1")
        if self.max_gap_ticks < 0:
            raise ValueError("max_gap_ticks must be must be >= 0")

    def as_dict(self) -> dict[str, Any]:
        return {
            "schema": QUALITY_REGION_SCHEMA,
            "fee_bps_rt": float(self.fee_bps_rt),
            "min_profit_bps": float(self.min_profit_bps),
            "min_profit_streak_ticks": int(self.min_profit_streak_ticks),
            "mae_floor_bps": float(self.mae_floor_bps),
            "min_region_ticks": int(self.min_region_ticks),
            "max_gap_ticks": int(self.max_gap_ticks),
            "profit_streak_rule": "net ASK is min_profit_bps consecutive ticks at or above",
            "mae_rule": "Minimum from the tick after entry through the confirmation tick net ASK valuation amount",
            "confirmation_rule": "Last tick of the first consecutive interval satisfying the condition",
        }






@njit(cache=True)
def _rolling_min_forward(values: np.ndarray, window: int) -> np.ndarray:
    
    n = len(values)
    out = np.empty(n, dtype=np.float64)
    out[:] = -np.inf
    if window < 1 or n < window:
        return out
    deque = np.empty(n, dtype=np.int64)
    head = 0
    tail = 0
    for i in range(n):
        while tail > head and values[deque[tail - 1]] >= values[i]:
            tail -= 1
        deque[tail] = i
        tail += 1
        left = i - window + 1
        while tail > head and deque[head] < left:
            head += 1
        if left >= 0:
            out[left] = values[deque[head]]
    return out


@njit(cache=True)
def _tree_size(n: int) -> int:
    size = 1
    while size < n:
        size *= 2
    return size


@njit(cache=True)
def _build_max_tree(values: np.ndarray) -> tuple[np.ndarray, int]:
    size = _tree_size(len(values))
    tree = np.empty(size * 2, dtype=np.float64)
    tree[:] = -np.inf
    for i in range(len(values)):
        tree[size + i] = values[i]
    for i in range(size - 1, 0, -1):
        tree[i] = max(tree[i * 2], tree[i * 2 + 1])
    return tree, size


@njit(cache=True)
def _build_min_tree(values: np.ndarray) -> tuple[np.ndarray, int]:
    size = _tree_size(len(values))
    tree = np.empty(size * 2, dtype=np.float64)
    tree[:] = np.inf
    for i in range(len(values)):
        tree[size + i] = values[i]
    for i in range(size - 1, 0, -1):
        tree[i] = min(tree[i * 2], tree[i * 2 + 1])
    return tree, size


@njit(cache=True)
def _first_ge(tree: np.ndarray, size: int, left: int, right: int,
              threshold: float) -> int:
    
    if left > right or right < 0 or left >= size or tree[1] < threshold:
        return -1
    left = max(left, 0)
    right = min(right, size - 1)
    nodes = np.empty(128, dtype=np.int64)
    lo = np.empty(128, dtype=np.int64)
    hi = np.empty(128, dtype=np.int64)
    top = 0
    nodes[top] = 1
    lo[top] = 0
    hi[top] = size - 1
    top += 1
    while top:
        top -= 1
        node = nodes[top]
        node_lo = lo[top]
        node_hi = hi[top]
        if node_hi < left or node_lo > right or tree[node] < threshold:
            continue
        if node_lo == node_hi:
            return node_lo
        middle = (node_lo + node_hi) // 2

        nodes[top] = node * 2 + 1
        lo[top] = middle + 1
        hi[top] = node_hi
        top += 1
        nodes[top] = node * 2
        lo[top] = node_lo
        hi[top] = middle
        top += 1
    return -1


@njit(cache=True)
def _range_min(tree: np.ndarray, size: int, left: int, right: int) -> float:
    if left > right:
        return np.nan
    left += size
    right += size
    result = np.inf
    while left <= right:
        if left % 2 == 1:
            result = min(result, tree[left])
            left += 1
        if right % 2 == 0:
            result = min(result, tree[right])
            right -= 1
        left //= 2
        right //= 2
    return result




@njit(cache=True)
def _quality_outcomes(bid, ask, complete, window_end_delta, best_gross,
                      fee_bps_rt, min_profit_bps, min_profit_streak_ticks,
                      mae_floor_bps):
    
    n = len(bid)
    outcome = np.full(n, NO_LABEL, dtype=np.int8)
    streak_start = np.full(n, -1, dtype=np.int64)
    confirmation = np.full(n, -1, dtype=np.int64)
    mae_net = np.full(n, np.nan, dtype=np.float64)

    streak_floor = _rolling_min_forward(ask, min_profit_streak_ticks)
    max_tree, max_size = _build_max_tree(streak_floor)
    min_tree, min_size = _build_min_tree(ask)
    required_best_gross = fee_bps_rt + min_profit_bps

    for i in range(n):
        if not complete[i] or bid[i] <= 0.0 or not np.isfinite(best_gross[i]):
            continue
        best_net = best_gross[i] - fee_bps_rt
        if best_net < 0.0:
            outcome[i] = ADVERSE
            continue
        if best_net < min_profit_bps:
            outcome[i] = THIN
            continue

        window_end = i + int(window_end_delta[i])
        latest_start = window_end - min_profit_streak_ticks + 1
        if latest_start < i + 1:
            outcome[i] = TRANSIENT
            continue
        required_ask = bid[i] * (1.0 + required_best_gross / 1.0e4)
        start = _first_ge(max_tree, max_size, i + 1, latest_start, required_ask)
        if start < 0:
            outcome[i] = TRANSIENT
            continue

        confirm = start + min_profit_streak_ticks - 1
        low_ask = _range_min(min_tree, min_size, i + 1, confirm)
        low_net = (low_ask - bid[i]) / bid[i] * 1.0e4 - fee_bps_rt
        streak_start[i] = start
        confirmation[i] = confirm
        mae_net[i] = low_net
        outcome[i] = RISK_FAIL if low_net < mae_floor_bps else ROBUST_PROFIT
    return outcome, streak_start, confirmation, mae_net


def classify_outcomes(labels: pd.DataFrame, horizon_key: str,
                      contract: QualityContract = QualityContract()
                      ) -> dict[str, np.ndarray]:
    
    outcome, streak, confirm, mae = _quality_outcomes(
        labels["bid_1"].to_numpy(dtype=np.float64),
        labels["ask_1"].to_numpy(dtype=np.float64),
        labels[f"complete__{horizon_key}"].to_numpy(dtype=np.bool_),
        labels[f"window_end_delta_ticks__{horizon_key}"].to_numpy(dtype=np.int64),
        labels[f"best_ask_gross_bps__{horizon_key}"].to_numpy(dtype=np.float64),
        float(contract.fee_bps_rt), float(contract.min_profit_bps),
        int(contract.min_profit_streak_ticks), float(contract.mae_floor_bps))
    return {"outcome": outcome, "streak_start": streak,
            "confirmation": confirm, "preconfirmation_mae_net_bps": mae}




def quality_regions(labels: pd.DataFrame,
                    horizons: Iterable[HorizonSpec] = STANDARD_HORIZONS,
                    contract: QualityContract = QualityContract()
                    ) -> tuple[pd.DataFrame, dict[str, dict[str, Any]]]:
    
    specs = _validate_horizons(horizons)
    bid = labels["bid_1"].to_numpy(dtype=np.float64)
    ask = labels["ask_1"].to_numpy(dtype=np.float64)
    packed = labels["recv_ts_kst"].to_numpy(dtype=np.int64)
    time_us = labels["time_us"].to_numpy(dtype=np.int64)
    fee = float(contract.fee_bps_rt)
    rows: list[dict[str, Any]] = []
    summaries: dict[str, dict[str, Any]] = {}

    for spec in specs:
        key = spec.key
        complete = labels[f"complete__{key}"].to_numpy(dtype=bool)
        end_delta = labels[f"window_end_delta_ticks__{key}"].to_numpy(dtype=np.int64)
        best_gross = labels[f"best_ask_gross_bps__{key}"].to_numpy(dtype=np.float64)
        graded = classify_outcomes(labels, key, contract)
        outcome = graded["outcome"]
        streak_start = graded["streak_start"]
        confirmation = graded["confirmation"]
        mae_net = graded["preconfirmation_mae_net_bps"]
        raw = outcome == ROBUST_PROFIT

        filled = fill_short_false_gaps(raw, int(contract.max_gap_ticks))
        all_starts, all_ends = find_contiguous_runs(filled)
        keep = (all_ends - all_starts) >= int(contract.min_region_ticks)
        starts, ends = all_starts[keep], all_ends[keep]

        summaries[key] = {
            "horizon": spec.as_dict(),
            "n_valid_ticks": int(complete.sum()),
            "n_best_net_ge_threshold": int((
                complete & np.isfinite(best_gross)
                & (best_gross - fee >= float(contract.min_profit_bps))).sum()),
            "n_quality_ticks_raw": int(raw.sum()),
            "n_quality_ticks_after_gap_fill": int(filled.sum()),
            "n_runs_after_gap_fill": int(len(all_starts)),
            "n_regions": int(len(starts)),
            "region_total_ticks": int((ends - starts).sum()),
            "outcomes": {OUTCOME_NAMES[code]: int((outcome == code).sum())
                         for code in sorted(OUTCOME_NAMES)},
        }

        for start, end in zip(starts, ends):
            s, e = int(start), int(end)

            if not raw[s]:
                raise AssertionError(f"Interval start is not a passing tick: {key}/{s}")
            streak = int(streak_start[s])
            confirm = int(confirmation[s])
            window_end = s + int(end_delta[s])
            oracle_delta = int(labels.at[s, f"best_ask_delta_ticks__{key}"])
            oracle_ask = s + oracle_delta
            region_last = min(e - 1, len(labels) - 1)
            rows.append({
                "horizon_key": key, "horizon_kind": spec.kind,
                "horizon_value": int(spec.value),
                "start_tick": s, "end_tick": e, "length_ticks": e - s,
                "start_time": _time_text(int(packed[s])),
                "start_time_us": int(time_us[s]),
                "end_time_us": int(time_us[region_last]),
                "entry_bid": float(bid[s]),
                "window_end_tick": window_end,
                "window_end_seconds": float((time_us[window_end] - time_us[s]) / 1e6),
                "profit_streak_start_tick": streak,
                "profit_streak_start_hold_ticks": streak - s,
                "profit_streak_start_seconds": float((time_us[streak] - time_us[s]) / 1e6),
                "confirmation_tick": confirm,
                "confirmation_hold_ticks": confirm - s,
                "confirmation_hold_seconds": float((time_us[confirm] - time_us[s]) / 1e6),
                "confirmation_ask": float(ask[confirm]),
                "confirmation_net_bps": float((ask[confirm] - bid[s]) / bid[s] * 1e4 - fee),
                "preconfirmation_mae_net_bps": float(mae_net[s]),
                "oracle_ask_tick": oracle_ask,
                "oracle_hold_ticks": oracle_delta,
                "oracle_hold_seconds": float((time_us[oracle_ask] - time_us[s]) / 1e6),
                "oracle_best_ask_net_bps": float(best_gross[s] - fee),
                "fixed_net_bps": float(labels.at[s, f"fixed_ask_gross_bps__{key}"] - fee),
                "raw_qualified_ticks_in_region": int(raw[s:e].sum()),
                "gap_filled_ticks_in_region": int((~raw[s:e]).sum()),
            })
    return pd.DataFrame(rows, columns=list(QUALITY_REGION_COLUMNS)), summaries





CLEAN_SAFE = {
    "additional_mae_floor_bps": -10.0,
    "confirmation_horizon_fraction_max": 0.5,
    "fixed_net_bps_min": 10.0,
}


def clean_safe(regions: pd.DataFrame,
               rule: dict[str, float] | None = None) -> pd.DataFrame:
    
    rule = {**CLEAN_SAFE, **(rule or {})}
    if regions.empty:
        return regions.copy()
    frame = regions.copy()
    additional_mae = frame["preconfirmation_mae_net_bps"].to_numpy(dtype=np.float64)
    horizon_value = frame["horizon_value"].to_numpy(dtype=np.float64)
    fraction = np.where(
        frame["horizon_kind"].astype(str).eq("ticks"),
        frame["confirmation_hold_ticks"].to_numpy(dtype=np.float64) / horizon_value,
        frame["confirmation_hold_seconds"].to_numpy(dtype=np.float64) / horizon_value)

    selected = ((additional_mae >= rule["additional_mae_floor_bps"])
                & (fraction <= rule["confirmation_horizon_fraction_max"])
                & (frame["fixed_net_bps"].to_numpy(dtype=np.float64)
                   >= rule["fixed_net_bps_min"]))
    frame = frame.loc[selected].copy()
    frame["additional_mae_bps"] = additional_mae[selected]
    frame["confirmation_horizon_fraction"] = fraction[selected]
    frame["clean_safe_selected"] = True
    return frame.reset_index(drop=True)
