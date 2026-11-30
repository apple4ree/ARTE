from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Sequence

import numpy as np
import pandas as pd

try:
    from numba import njit
except ImportError:
    def njit(*args, **kwargs):
        if args and callable(args[0]):
            return args[0]
        return lambda fn: fn


PATH_SCHEMA = "maker_profit_path_cache.v2"
REGION_SCHEMA = "maker_profit_region_cache.v2"

REGION_COLUMNS = (
    "horizon_key", "horizon_kind", "horizon_value",
    "start_tick", "end_tick", "length_ticks",
    "start_time", "start_time_us", "end_time_us",
    "entry_bid", "region_end_ask", "region_end_net_bps",
    "window_end_tick", "window_end_seconds", "fixed_net_bps",
    "oracle_ask_tick", "oracle_hold_ticks", "oracle_hold_seconds",
    "oracle_best_ask_gross_bps", "oracle_best_ask_net_bps", "oracle_at_horizon_boundary",
    "first_profit_tick", "first_profit_hold_ticks", "first_profit_hold_seconds",
    "oracle_mae_gross_bps", "oracle_mfe_gross_bps",
)




@dataclass(frozen=True, order=True)
class HorizonSpec:
    

    kind: str
    value: int

    def __post_init__(self) -> None:
        if self.kind not in {"ticks", "seconds"}:
            raise ValueError(f"Unknown horizon kind: {self.kind}")
        if int(self.value) < 1:
            raise ValueError("Horizon value must be at least 1")

    @classmethod
    def ticks(cls, value: int) -> "HorizonSpec":
        return cls("ticks", int(value))

    @classmethod
    def seconds(cls, value: int) -> "HorizonSpec":
        return cls("seconds", int(value))

    @property
    def key(self) -> str:
        return ("T" if self.kind == "ticks" else "S") + str(self.value)

    def as_dict(self) -> dict[str, Any]:
        return {"key": self.key, "kind": self.kind, "value": self.value}



STANDARD_HORIZONS = (
    HorizonSpec.ticks(100),
    HorizonSpec.seconds(30),
    HorizonSpec.seconds(60),
    HorizonSpec.seconds(90),
    HorizonSpec.seconds(120),
    HorizonSpec.seconds(180),
    HorizonSpec.seconds(240),
)


def _validate_horizons(horizons: Iterable[HorizonSpec]) -> tuple[HorizonSpec, ...]:
    result = tuple(horizons)
    if not result:
        raise ValueError("At least one horizon is required")
    keys = [item.key for item in result]
    if len(keys) != len(set(keys)):
        raise ValueError(f"Horizon keys overlap: {keys}")
    return result


def packed_time_to_us(values: np.ndarray) -> np.ndarray:
    
    packed = np.asarray(values, dtype=np.int64)
    hours = packed // 10_000_000_000
    minutes = (packed // 100_000_000) % 100
    seconds = (packed // 1_000_000) % 100
    micros = packed % 1_000_000
    return ((hours * 3600 + minutes * 60 + seconds) * 1_000_000 + micros).astype(np.int64)




def find_contiguous_runs(is_good: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    
    if len(is_good) == 0:
        return np.array([], dtype=int), np.array([], dtype=int)
    pad = np.concatenate([[False], is_good, [False]])
    transitions = np.diff(pad.astype(np.int8))
    return np.where(transitions == +1)[0], np.where(transitions == -1)[0]


def fill_short_false_gaps(mask: np.ndarray, max_gap_ticks: int) -> np.ndarray:
    
    if max_gap_ticks <= 0 or len(mask) == 0:
        return mask
    out = mask.copy()
    starts, ends = find_contiguous_runs(~mask)
    for start, end in zip(starts, ends):
        if start == 0 or end == len(mask):
            continue
        if (end - start) <= max_gap_ticks:
            out[start:end] = True
    return out


def fill_short_false_gaps_dual(mask: np.ndarray, time_us: np.ndarray, *,
                               max_gap_ticks: int, max_gap_seconds: float) -> np.ndarray:
    
    if len(mask) != len(time_us):
        raise ValueError("mask and time_us Lengths differ")
    if max_gap_ticks <= 0 or len(mask) == 0:
        return mask
    if max_gap_seconds < 0:
        raise ValueError("max_gap_seconds must be must be >= 0")
    out = mask.copy()
    starts, ends = find_contiguous_runs(~mask)
    for start, end in zip(starts, ends):
        if start == 0 or end == len(mask) or end - start > max_gap_ticks:
            continue
        if float(time_us[end] - time_us[start - 1]) / 1.0e6 <= max_gap_seconds:
            out[start:end] = True
    return out




@njit(cache=True)
def _forward_best_details(bid: np.ndarray, ask: np.ndarray,
                          window_end: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    
    n = len(bid)
    gross = np.empty(n, dtype=np.float64)
    best_delta = np.empty(n, dtype=np.int64)
    for i in range(n):
        gross[i] = np.nan
        best_delta[i] = -1
    if n <= 1:
        return gross, best_delta

    deque = np.empty(n, dtype=np.int64)
    head = 0
    tail = 0
    for i in range(n - 2, -1, -1):
        j = i + 1

        while tail > head and ask[deque[tail - 1]] <= ask[j]:
            tail -= 1
        deque[tail] = j
        tail += 1

        end = int(window_end[i])
        while tail > head and deque[head] > end:
            head += 1
        if end >= j and tail > head and bid[i] > 0.0:
            best = int(deque[head])
            gross[i] = (ask[best] - bid[i]) / bid[i] * 1.0e4
            best_delta[i] = best - i
    return gross, best_delta


def _window_end_indices(time_us: np.ndarray,
                        horizon: HorizonSpec) -> tuple[np.ndarray, np.ndarray]:
    
    n = len(time_us)
    indices = np.arange(n, dtype=np.int64)
    if horizon.kind == "ticks":
        end = indices + horizon.value
        complete = end < n
    else:
        deadline = time_us + int(horizon.value) * 1_000_000
        end = np.searchsorted(time_us, deadline, side="right") - 1
        complete = (deadline <= time_us[-1]) & (end > indices)
    end = np.where(complete, end, -1).astype(np.int64)
    return end, complete.astype(bool)


def path_labels(arrays: Mapping[str, np.ndarray],
                horizons: Iterable[HorizonSpec] = STANDARD_HORIZONS) -> pd.DataFrame:
    
    specs = _validate_horizons(horizons)
    bid = np.asarray(arrays["bid_price"], dtype=np.float64)[:, 0]
    ask = np.asarray(arrays["ask_price"], dtype=np.float64)[:, 0]
    packed = np.asarray(arrays["local_time"], dtype=np.int64)
    time_us = packed_time_to_us(packed)
    if len(time_us) and np.any(np.diff(time_us) < 0):
        raise ValueError("Ticks are not sorted by time")

    n = len(bid)
    out = pd.DataFrame({
        "tick_idx": np.arange(n, dtype=np.int32),
        "recv_ts_kst": packed,
        "time_us": time_us,
        "bid_1": bid.astype(np.float32),
        "ask_1": ask.astype(np.float32),
    })
    for spec in specs:
        key = spec.key
        end, complete = _window_end_indices(time_us, spec)
        gross, best_delta = _forward_best_details(bid, ask, end)

        fixed = np.full(n, np.nan, dtype=np.float64)
        valid = np.flatnonzero(complete)
        if len(valid):
            fixed[valid] = (ask[end[valid]] - bid[valid]) / bid[valid] * 1.0e4

        best_seconds = np.full(n, np.nan, dtype=np.float64)
        reached = np.flatnonzero(best_delta >= 1)
        if len(reached):
            exits = reached + best_delta[reached]
            best_seconds[reached] = (time_us[exits] - time_us[reached]) / 1.0e6

        out[f"complete__{key}"] = complete
        out[f"window_end_delta_ticks__{key}"] = np.where(
            complete, end - np.arange(n), -1).astype(np.int32)
        out[f"best_ask_gross_bps__{key}"] = gross.astype(np.float32)
        out[f"best_ask_delta_ticks__{key}"] = best_delta.astype(np.int32)
        out[f"best_ask_seconds__{key}"] = best_seconds.astype(np.float32)
        out[f"fixed_ask_gross_bps__{key}"] = fixed.astype(np.float32)
    return out




def _time_text(packed: int) -> str:
    value = int(packed)
    return (f"{value // 10_000_000_000:02d}:"
            f"{(value // 100_000_000) % 100:02d}:"
            f"{(value // 1_000_000) % 100:02d}")


def regions(labels: pd.DataFrame, horizons: Iterable[HorizonSpec] = STANDARD_HORIZONS, *,
            fee_bps_rt: float, tradeable_edge_bps: float,
            min_run_ticks: int, max_gap_ticks: int,
            max_gap_seconds: float | None = None
            ) -> tuple[pd.DataFrame, dict[str, dict[str, Any]]]:
    
    specs = _validate_horizons(horizons)
    bid = labels["bid_1"].to_numpy(dtype=np.float64)
    ask = labels["ask_1"].to_numpy(dtype=np.float64)
    packed = labels["recv_ts_kst"].to_numpy(dtype=np.int64)
    time_us = labels["time_us"].to_numpy(dtype=np.int64)
    n = len(labels)
    rows: list[dict[str, Any]] = []
    summaries: dict[str, dict[str, Any]] = {}

    for spec in specs:
        key = spec.key
        best_gross = labels[f"best_ask_gross_bps__{key}"].to_numpy(dtype=float)
        complete = labels[f"complete__{key}"].to_numpy(dtype=bool)
        best_net = best_gross - float(fee_bps_rt)

        good_raw = complete & np.isfinite(best_net) & (best_net > float(tradeable_edge_bps))
        good = (fill_short_false_gaps(good_raw, int(max_gap_ticks))
                if max_gap_seconds is None
                else fill_short_false_gaps_dual(
                    good_raw, time_us, max_gap_ticks=int(max_gap_ticks),
                    max_gap_seconds=float(max_gap_seconds)))
        starts, ends = find_contiguous_runs(good)
        long_enough = (ends - starts) >= int(min_run_ticks)

        summaries[key] = {
            "horizon": spec.as_dict(),
            "n_valid_ticks": int(complete.sum()),
            "n_good_ticks_raw": int(good_raw.sum()),
            "n_good_ticks_after_gap_fill": int(good.sum()),
            "n_runs": int(len(starts)),
            "n_long_runs": int(long_enough.sum()),
            "long_run_total_ticks": int((ends[long_enough] - starts[long_enough]).sum()),
            "max_gap_ticks": int(max_gap_ticks),
            "max_gap_seconds": None if max_gap_seconds is None else float(max_gap_seconds),
        }

        for start, end in zip(starts[long_enough], ends[long_enough]):
            s, e = int(start), int(end)
            best_delta = int(labels.at[s, f"best_ask_delta_ticks__{key}"])
            end_delta = int(labels.at[s, f"window_end_delta_ticks__{key}"])
            oracle_ask = s + best_delta
            window_end = s + end_delta
            if not (0 <= s < oracle_ask <= window_end < n):
                raise AssertionError(
                    f"stratum 0 Label indices do not align {key} tick={s}: "
                    f"oracle={oracle_ask} end={window_end} n={n}")

            gross_path = (ask[s + 1: window_end + 1] - bid[s]) / bid[s] * 1.0e4
            net_path = gross_path - float(fee_bps_rt)
            hit = np.flatnonzero(net_path > float(tradeable_edge_bps))
            first_offset = int(hit[0]) + 1 if len(hit) else None
            first_tick = s + first_offset if first_offset is not None else None
            region_last = min(e - 1, n - 1)

            rows.append({
                "horizon_key": key, "horizon_kind": spec.kind, "horizon_value": spec.value,
                "start_tick": s, "end_tick": e, "length_ticks": e - s,
                "start_time": _time_text(int(packed[s])),
                "start_time_us": int(time_us[s]), "end_time_us": int(time_us[region_last]),
                "entry_bid": float(bid[s]), "region_end_ask": float(ask[region_last]),
                "region_end_net_bps": float(
                    (ask[region_last] - bid[s]) / bid[s] * 1.0e4 - fee_bps_rt),
                "window_end_tick": window_end,
                "window_end_seconds": float((time_us[window_end] - time_us[s]) / 1.0e6),
                "fixed_net_bps": float(labels.at[s, f"fixed_ask_gross_bps__{key}"] - fee_bps_rt),
                "oracle_ask_tick": oracle_ask,
                "oracle_hold_ticks": best_delta,
                "oracle_hold_seconds": float(labels.at[s, f"best_ask_seconds__{key}"]),
                "oracle_best_ask_gross_bps": float(best_gross[s]),
                "oracle_best_ask_net_bps": float(best_net[s]),
                "oracle_at_horizon_boundary": oracle_ask == window_end,
                "first_profit_tick": first_tick,
                "first_profit_hold_ticks": first_offset,
                "first_profit_hold_seconds": (
                    float((time_us[first_tick] - time_us[s]) / 1.0e6)
                    if first_tick is not None else None),
                "oracle_mae_gross_bps": float(np.nanmin(gross_path)),
                "oracle_mfe_gross_bps": float(np.nanmax(gross_path)),
            })
    return pd.DataFrame(rows, columns=list(REGION_COLUMNS)), summaries
