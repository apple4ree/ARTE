from __future__ import annotations

from typing import Any, Mapping, Sequence

import numpy as np

from .config import EARLY_WINDOW_SECONDS, FEE_BPS, PATH_SECONDS, PRIMARY_HORIZON_SECONDS


NET_RECOVERY = "NET_RECOVERY"
EARLY_RECOVERY_LATE_REVERSAL = "EARLY_RECOVERY_LATE_REVERSAL"
COST_INSUFFICIENT = "COST_INSUFFICIENT"
PERSISTENT_ADVERSE = "PERSISTENT_ADVERSE"

COHORTS = (NET_RECOVERY, EARLY_RECOVERY_LATE_REVERSAL, COST_INSUFFICIENT, PERSISTENT_ADVERSE)
FAILURE_COHORTS = (PERSISTENT_ADVERSE, EARLY_RECOVERY_LATE_REVERSAL, COST_INSUFFICIENT)


def executable_marks(bid1: np.ndarray) -> np.ndarray:
    
    marks = np.asarray(bid1, dtype=float)
    return np.where(np.isfinite(marks) & (marks > 0.0), marks, np.nan)


def net_path(bid1: np.ndarray, entry_price: float, start: int, end: int,
             fee_bps: float = FEE_BPS) -> np.ndarray:
    
    if not np.isfinite(entry_price) or entry_price <= 0.0:
        return np.full(max(int(end) - int(start) + 1, 0), np.nan)
    marks = executable_marks(np.asarray(bid1)[int(start): int(end) + 1])
    return (marks / float(entry_price) - 1.0) * 10_000.0 - float(fee_bps)


def cohort(*, endpoint_net: float, early_max_net: float, max_gross: float,
           fee_bps: float = FEE_BPS) -> str:
    
    if endpoint_net > 0.0:
        return NET_RECOVERY
    if early_max_net > 0.0:
        return EARLY_RECOVERY_LATE_REVERSAL
    if max_gross > 0.0 and max_gross - fee_bps <= 0.0:
        return COST_INSUFFICIENT
    return PERSISTENT_ADVERSE


def path_outcome(
    data: Mapping[str, np.ndarray],
    entry_tick: int,
    *,
    entry_price: float | None = None,
    exit_price: float | None = None,
    exit_tick: int | None = None,
    horizons: Sequence[int] = PATH_SECONDS,
    fee_bps: float = FEE_BPS,
    early_window_seconds: float = EARLY_WINDOW_SECONDS,
) -> dict[str, Any] | None:
    
    if PRIMARY_HORIZON_SECONDS not in tuple(horizons):
        raise ValueError("horizons requires the reference evaluation window(30 seconds)must be present")

    time_s = np.asarray(data["time_s"], dtype=float)
    bid1 = np.asarray(data["bid_price"], dtype=float)[:, 0]
    ask1 = np.asarray(data["ask_price"], dtype=float)[:, 0]
    entry = int(entry_tick)
    bought_at = float(ask1[entry]) if entry_price is None else float(entry_price)

    last = int(np.searchsorted(time_s, time_s[entry] + float(PRIMARY_HORIZON_SECONDS), side="left"))
    if last >= len(time_s):
        return None

    exits: dict[int, int] = {}
    gross: dict[int, float] = {}
    net: dict[int, float] = {}
    for seconds in horizons:
        index = int(np.searchsorted(time_s, time_s[entry] + float(seconds), side="left"))
        index = min(index, last)
        exits[int(seconds)] = index
        if exit_price is not None and exit_tick is not None and 0 <= int(exit_tick) <= index:
            realised = (float(exit_price) / bought_at - 1.0) * 10_000.0 - fee_bps
        else:
            realised = float(net_path(bid1, bought_at, index, index, fee_bps)[0])
        net[int(seconds)] = realised
        gross[int(seconds)] = realised + fee_bps

    path = net_path(bid1, bought_at, entry, last, fee_bps)
    if not np.any(np.isfinite(path)):
        return None

    early_last = int(np.searchsorted(time_s, time_s[entry] + float(early_window_seconds), side="right"))
    early = path[: max(1, early_last - entry)]
    early_max = float(np.nanmax(early)) if np.any(np.isfinite(early)) else float("nan")
    max_gross = float(np.nanmax(path)) + fee_bps
    min_gross = float(np.nanmin(path)) + fee_bps

    raw_endpoint_net = float(path[-1])
    return {
        "entry_price": bought_at,
        "exit_tick": exits,
        "gross_bps": gross,
        "net_bps": net,
        "max_favorable_gross_bps": max_gross,
        "max_adverse_gross_bps": min_gross,
        "early_max_net_bps": early_max,
        "ever_net_positive": max_gross > fee_bps,
        "cohort": cohort(endpoint_net=net[PRIMARY_HORIZON_SECONDS],
                         early_max_net=early_max, max_gross=max_gross, fee_bps=fee_bps),
        "diagnostic_cohort": cohort(endpoint_net=raw_endpoint_net,
                                    early_max_net=early_max, max_gross=max_gross,
                                    fee_bps=fee_bps),
    }
