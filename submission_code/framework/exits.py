from __future__ import annotations

from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd

from .config import FEE_BPS, PRIMARY_HORIZON_SECONDS, sha256_json
from .outcome import net_path


SCHEMA = "framework_exit_rule.v1"

STOP_LEVELS_BPS: tuple[float, ...] = (-80.0, -60.0, -40.0, -30.0, -20.0)
TAKE_LEVELS_BPS: tuple[float, ...] = (10.0, 20.0, 30.0, 50.0)
TRAIL_SPECS: tuple[tuple[float, float], ...] = (
    (10.0, 5.0), (10.0, 10.0), (20.0, 5.0), (20.0, 10.0), (30.0, 10.0), (30.0, 15.0),
)

STATE_EXITS: tuple[dict[str, Any], ...] = (
    {"feature": "signed_aggr_flow_20", "operator": "<=", "threshold": -0.30},
    {"feature": "queue_imbalance_best", "operator": "<=", "threshold": 0.40},
    {"feature": "bid_queue_depletion_5s_bps", "operator": ">=", "threshold": 5.0},
)

REASON_STOP = "stop"
REASON_TAKE = "take_profit"
REASON_TRAIL = "trail"
REASON_STATE = "state"
REASON_CAP = "horizon_cap"


def rule(stop_net_bps: float | None = None, take_net_bps: float | None = None,
         *, trail: tuple[float, float] | None = None,
         state_exit: Sequence[Mapping[str, Any]] = (),
         cap_seconds: int = PRIMARY_HORIZON_SECONDS) -> dict[str, Any]:
    
    return {
        "schema": SCHEMA,
        "stop_net_bps": None if stop_net_bps is None else float(stop_net_bps),
        "take_net_bps": None if take_net_bps is None else float(take_net_bps),
        "trail_start_bps": None if trail is None else float(trail[0]),
        "trail_giveback_bps": None if trail is None else float(trail[1]),
        "state_exit": [dict(c) for c in state_exit],
        "cap_seconds": int(cap_seconds),
        "decision_time": "first_tick_at_or_after_entry_meeting_a_level",
        "uses_current_or_past_only": True,
    }


def rule_id(expression: Mapping[str, Any]) -> str:
    
    parts = []
    if expression.get("stop_net_bps") is not None:
        parts.append(f"stop{float(expression['stop_net_bps']):g}")
    if expression.get("take_net_bps") is not None:
        parts.append(f"take{float(expression['take_net_bps']):g}")
    if expression.get("trail_start_bps") is not None:
        parts.append(f"trail{float(expression['trail_start_bps']):g}"
                     f"-{float(expression['trail_giveback_bps']):g}")
    if expression.get("state_exit"):
        parts.append(f"state{len(expression['state_exit'])}")
    return "exit|" + ("+".join(parts) or "none")


def candidates(stop_levels: Sequence[float] = STOP_LEVELS_BPS,
               take_levels: Sequence[float] = TAKE_LEVELS_BPS,
               trails: Sequence[tuple[float, float]] = TRAIL_SPECS) -> list[dict[str, Any]]:
    
    out = [rule(stop_net_bps=s) for s in stop_levels]
    out += [rule(take_net_bps=t) for t in take_levels]
    out += [rule(trail=t) for t in trails]
    for stop in stop_levels:
        out += [rule(stop_net_bps=stop, take_net_bps=t) for t in take_levels]
        out += [rule(stop_net_bps=stop, trail=t) for t in trails]
    return out


def level_stems() -> list[tuple[str, float, str]]:
    
    out = [(f"xstop{level:g}", float(level), "stop") for level in STOP_LEVELS_BPS]
    out += [(f"xtake{level:g}", float(level), "take") for level in TAKE_LEVELS_BPS]
    return out


def trail_stem(start: float, giveback: float) -> str:
    return f"xtrail{float(start):g}_{float(giveback):g}"


def crossing_columns() -> list[str]:
    
    stems = [s for s, _l, _k in level_stems()] + [trail_stem(a, b) for a, b in TRAIL_SPECS]
    return ["cap:tick", "cap:net"] + [f"{s}:{k}" for s in stems for k in ("tick", "net")]


def _trail_mask(path: np.ndarray, start: float | None, giveback: float | None) -> np.ndarray | None:
    
    if start is None or giveback is None:
        return None
    running = np.maximum.accumulate(np.where(np.isfinite(path), path, -np.inf))
    return np.isfinite(path) & (running >= float(start)) & (path <= running - float(giveback))


def state_exit_mask(features: Mapping[str, np.ndarray], start: int, end: int,
                    conditions: Sequence[Mapping[str, Any]]) -> np.ndarray | None:
    
    if not conditions:
        return None
    fired = np.zeros(max(int(end) - int(start) + 1, 0), dtype=bool)
    for condition in conditions:
        values = features.get(str(condition["feature"]))
        if values is None:
            continue
        window = np.asarray(values, dtype=float)[int(start): int(end) + 1]
        threshold = float(condition["threshold"])
        usable = np.isfinite(window)
        fired |= usable & ((window <= threshold) if str(condition["operator"]) == "<="
                           else (window >= threshold))
    return fired


def first_crossings(bid1: np.ndarray, entry_tick: int, cap_tick: int, entry_price: float,
                    *, fee_bps: float = FEE_BPS) -> dict[str, float]:
    
    stems = [s for s, _l, _k in level_stems()] + [trail_stem(a, b) for a, b in TRAIL_SPECS]
    out: dict[str, float] = {}
    if not np.isfinite(entry_price) or entry_price <= 0.0 or cap_tick <= entry_tick:
        out["cap:tick"] = out["cap:net"] = float("nan")
        for stem in stems:
            out[f"{stem}:tick"] = out[f"{stem}:net"] = float("nan")
        return out

    path = net_path(bid1, float(entry_price), int(entry_tick), int(cap_tick), fee_bps)
    out["cap:tick"] = float(cap_tick)
    out["cap:net"] = float(path[-1])

    def record(stem: str, hit: np.ndarray | None) -> None:
        where = np.flatnonzero(hit) if hit is not None else np.empty(0, dtype=int)
        if len(where):
            offset = int(where[0])
            out[f"{stem}:tick"] = float(int(entry_tick) + offset)
            out[f"{stem}:net"] = float(path[offset])
        else:
            out[f"{stem}:tick"] = out[f"{stem}:net"] = float("nan")

    for stem, level, kind in level_stems():
        record(stem, np.isfinite(path) & ((path <= level) if kind == "stop" else (path >= level)))
    for start, giveback in TRAIL_SPECS:
        record(trail_stem(start, giveback), _trail_mask(path, start, giveback))
    return out


def realised_net(frame: pd.DataFrame, expression: Mapping[str, Any]) -> np.ndarray:
    
    stems: list[str] = []
    for level, kind in ((expression.get("stop_net_bps"), "stop"),
                        (expression.get("take_net_bps"), "take")):
        if level is not None:
            stems.append(f"x{kind}{float(level):g}")
    if expression.get("trail_start_bps") is not None:
        stems.append(trail_stem(expression["trail_start_bps"], expression["trail_giveback_bps"]))

    cap = pd.to_numeric(frame["cap:net"], errors="coerce").to_numpy(dtype=float)
    if not stems:
        return cap
    ticks = np.vstack([pd.to_numeric(frame[f"{s}:tick"], errors="coerce").to_numpy(dtype=float)
                       for s in stems])
    nets = np.vstack([pd.to_numeric(frame[f"{s}:net"], errors="coerce").to_numpy(dtype=float)
                      for s in stems])
    hit = np.any(np.isfinite(ticks), axis=0)
    winner = np.argmin(np.where(np.isfinite(ticks), ticks, np.inf), axis=0)
    chosen = nets[winner, np.arange(nets.shape[1])]
    return np.where(hit, chosen, cap)


def apply(bid1: np.ndarray, entry_tick: int, cap_tick: int, entry_price: float,
          expression: Mapping[str, Any], *, fee_bps: float = FEE_BPS,
          features: Mapping[str, np.ndarray] | None = None) -> tuple[int, float, str]:
    
    if not np.isfinite(entry_price) or entry_price <= 0.0 or cap_tick <= entry_tick:
        return int(cap_tick), float("nan"), REASON_CAP
    path = net_path(bid1, float(entry_price), int(entry_tick), int(cap_tick), fee_bps)
    stop, take = expression.get("stop_net_bps"), expression.get("take_net_bps")
    hits = {
        REASON_STOP: np.isfinite(path) & (path <= float(stop)) if stop is not None else None,
        REASON_TAKE: np.isfinite(path) & (path >= float(take)) if take is not None else None,
        REASON_TRAIL: _trail_mask(path, expression.get("trail_start_bps"),
                                  expression.get("trail_giveback_bps")),
        REASON_STATE: (state_exit_mask(features, entry_tick, cap_tick, expression["state_exit"])
                       if features is not None and expression.get("state_exit") else None),
    }
    fired = np.zeros(len(path), dtype=bool)
    for mask in hits.values():
        if mask is not None:
            fired |= mask
    where = np.flatnonzero(fired)
    if not len(where):
        return int(cap_tick), float(path[-1]), REASON_CAP
    offset = int(where[0])
    reason = next((name for name, mask in hits.items() if mask is not None and mask[offset]),
                  REASON_CAP)
    return int(entry_tick) + offset, float(path[offset]), reason


































EXIT_CATALOG_SCHEMA = "framework_exit_catalog.v3"

UPPER_ASK1_FIXED = "ASK1_FIXED"
UPPER_TRAILING = "TRAILING"
UPPER_TARGET = "TARGET"
UPPER_KINDS: tuple[str, ...] = (UPPER_ASK1_FIXED, UPPER_TRAILING, UPPER_TARGET)

TRAILING_TICKS: tuple[int, ...] = (1, 2, 3, 4)











TRAILING_PCT: tuple[float, ...] = (0.05, 0.075, 0.1, 0.15, 0.2, 0.3, 0.5)
TRAILING_AXIS_TICK, TRAILING_AXIS_PCT = "tick", "pct"


def upper_kinds() -> tuple[str, ...]:
    
    from . import market
    value = market.active().get("exit_upper_kinds")
    if not value:
        return UPPER_KINDS
    out = tuple(str(x) for x in value)
    unknown = [x for x in out if x not in UPPER_KINDS]
    if unknown:
        raise ValueError(f"exit_upper_kinds contains an unknown upper bound: {unknown}")
    return out


def price_stop_multiples() -> tuple:
    
    from . import market
    value = market.active().get("exit_price_stop_multiples")
    if value is None:
        return PRICE_STOP_SPREAD_MULTIPLES
    out = tuple(None if x is None else float(x) for x in value)
    unknown = [x for x in out if x not in PRICE_STOP_SPREAD_MULTIPLES]
    if unknown:
        raise ValueError(f"exit_price_stop_multiples contains values outside the grid: {unknown}")
    return out


def lower_executions() -> tuple[str, ...]:
    
    from . import market
    value = market.active().get("exit_lower_executions")
    if not value:
        return LOWER_EXECUTIONS
    out = tuple(str(x) for x in value)
    unknown = [x for x in out if x not in LOWER_EXECUTIONS]
    if unknown:
        raise ValueError(f"exit_lower_executions contains an unknown value: {unknown}")
    return out


def trailing_axis() -> str:
    
    from . import market
    value = str(market.active().get("trailing_axis") or TRAILING_AXIS_TICK)
    if value not in (TRAILING_AXIS_TICK, TRAILING_AXIS_PCT):
        raise ValueError(f"trailing_axis must be tick or pct must be: {value}")
    return value


def trailing_values() -> tuple[float, ...]:
    
    from . import market
    if trailing_axis() != TRAILING_AXIS_PCT:
        return tuple(float(x) for x in TRAILING_TICKS)
    value = market.active().get("exit_trailing_pct")
    if not value:
        return TRAILING_PCT
    out = tuple(float(x) for x in value)
    unknown = [x for x in out if x not in TRAILING_PCT]
    if unknown:
        raise ValueError(f"exit_trailing_pct contains values outside the grid: {unknown}")
    return out


def trailing_rest_values() -> tuple[float, ...]:
    
    return _spec_subset("exit_trailing_rest_seconds", TRAILING_REST_SECONDS)


def trailing_time_stop_values() -> tuple[float, ...]:
    
    return _spec_subset("exit_trailing_time_stop_seconds", TRAILING_TIME_STOP_SECONDS)


def _spec_subset(key: str, grid: tuple[float, ...]) -> tuple[float, ...]:
    from . import market
    value = market.active().get(key)
    if not value:
        return grid
    out = tuple(float(x) for x in value)
    unknown = [x for x in out if x not in grid]
    if unknown:
        raise ValueError(f"{key} contains values outside the grid: {unknown}")
    return out

TARGET_PCT: tuple[float, ...] = (1.0, 1.5, 2.0, 3.0)

PRICE_STOP_SPREAD_MULTIPLES: tuple[float | None, ...] = (None, 3.0, 5.0)
PRICE_STOP_MIN_TICKS = 2.0
TIME_STOP_SECONDS: tuple[float, ...] = (30.0, 60.0, 180.0, 900.0)
TRAILING_TIME_STOP_SECONDS: tuple[float, ...] = (180.0, 900.0)

LOWER_MARKET = "MARKET"
LOWER_ASK1_FOLLOW = "ASK1_FOLLOW"
LOWER_EXECUTIONS: tuple[str, ...] = (LOWER_MARKET, LOWER_ASK1_FOLLOW)
FOLLOW_SECONDS: tuple[float, ...] = (300.0,)
FOLLOW_EMERGENCY_STOP_MULTIPLE = 2.0



TRAILING_REST_SECONDS: tuple[float, ...] = (60.0, 900.0)

UPPER_NOT_YET_EXECUTABLE: frozenset[str] = frozenset()


def exit_catalog() -> dict[str, Any]:
    
    return {
        "schema": EXIT_CATALOG_SCHEMA,
        "upper": {
            UPPER_ASK1_FIXED: {"parameter": None,
                               "action": "At the tick when the entry order terminates ASK1 Post a fixed limit sell at"},
            UPPER_TRAILING: {"parameter": "trailing_ticks", "values": list(trailing_values()),
                             "unit": "%" if trailing_axis() == TRAILING_AXIS_PCT else "tick",
                             "axis": trailing_axis(),
                             "time_stop_seconds": list(trailing_time_stop_values()),
                             "rest_parameter": "trailing_rest_seconds", "rest_seconds": list(trailing_rest_values()),
                             "action": "highest ASK1 from n ticks lower ASK1 limit order, ASK1 Repost when it changes, "
                                       "R Use the lower execution rule if unfilled within the wait time in seconds"},
            UPPER_TARGET: {"parameter": "target_pct", "values": list(TARGET_PCT), "unit": "%",
                           "action": "entry price×(1+p%) Post a fixed limit sell at the price rounded up to the tick grid (gross)",
                           "executable": UPPER_TARGET not in UPPER_NOT_YET_EXECUTABLE},
        },
        "lower": {
            "PRICE_STOP": {"parameter": "price_stop_spread", "values": list(PRICE_STOP_SPREAD_MULTIPLES),
                           "unit": "multiple of the spread at entry", "min_ticks": PRICE_STOP_MIN_TICKS,
                           "action": "BID1 relative to the entry price − max(m×spread, 2 ticks) Use the lower execution rule when at or below. When absent, no price stop loss is imposed"},
            "TIME_STOP": {"parameter": "time_stop_seconds", "values": list(TIME_STOP_SECONDS),
                          "action": "holding N Use the lower execution rule after the holding time in seconds"},
            "EXECUTION": {
                LOWER_MARKET: {"parameter": None, "action": "BID1 then use market orders from"},
                LOWER_ASK1_FOLLOW: {"parameter": "follow_seconds", "values": list(FOLLOW_SECONDS),
                                    "emergency_stop_multiple": FOLLOW_EMERGENCY_STOP_MULTIPLE,
                                    "action": "at that instant ASK1 post a limit sell at, ASK1 when it changes, use the new ASK1 repost at, "
                                              "W Use a market order if unfilled within the wait time in seconds. During quote following, relative to the entry price − 2×(stop-loss distance) at "
                                              "trigger an emergency stop loss when reached. Without a stop loss, no emergency stop is applied"},
            },
        },
        "always_on": ["TIME_STOP"],
        "max_holding": "MARKET is TIME_STOP, ASK1_FOLLOW must be TIME_STOP + W",
        "grid_size": len(exit_grid()),
        "not_in_catalog": ["signal invalidation(state)", "trailing upward", "quote-based stop loss", "flow-based stop loss", "partial liquidation"],
    }


def exit_choice(upper: str, *, trailing_ticks: int | None = None, target_pct: float | None = None,
                trailing_rest_seconds: float | None = None,
                price_stop_spread: float | None, time_stop_seconds: float,
                lower_execution: str = LOWER_MARKET, follow_seconds: float | None = None) -> dict[str, Any]:
    
    if upper not in UPPER_KINDS:
        raise ValueError(f"Upper-rule kind is absent from the catalog: {upper}")
    stop = None if price_stop_spread is None else float(price_stop_spread)
    if stop not in PRICE_STOP_SPREAD_MULTIPLES:
        raise ValueError(f"PRICE_STOP Spread multiple is absent from the grid: {price_stop_spread}")
    times = trailing_time_stop_values() if upper == UPPER_TRAILING else TIME_STOP_SECONDS
    if float(time_stop_seconds) not in times:
        raise ValueError(f"{upper} of TIME_STOP Value is absent from the grid: {time_stop_seconds}")
    choice: dict[str, Any] = {"schema": EXIT_CATALOG_SCHEMA, "upper": upper,
                              "price_stop_spread": stop,
                              "time_stop_seconds": float(time_stop_seconds)}
    if upper == UPPER_TRAILING:
        grid = trailing_values()
        if trailing_ticks is None or float(trailing_ticks) not in grid:
            raise ValueError(f"TRAILING Value is absent from the grid: {trailing_ticks} (grid {grid}, axis {trailing_axis()})")

        choice["trailing_axis"] = trailing_axis()
        choice["trailing_ticks"] = (float(trailing_ticks) if trailing_axis() == TRAILING_AXIS_PCT
                                    else int(trailing_ticks))
        if trailing_rest_seconds is None or float(trailing_rest_seconds) not in trailing_rest_values():
            raise ValueError(f"TRAILING Limit-order wait time is absent from the grid: {trailing_rest_seconds}")
        choice["trailing_rest_seconds"] = float(trailing_rest_seconds)
    elif upper == UPPER_TARGET:
        if target_pct is None or float(target_pct) not in TARGET_PCT:
            raise ValueError(f"TARGET value(%)is absent from the grid: {target_pct}")
        choice["target_pct"] = float(target_pct)
    if trailing_ticks is not None and upper != UPPER_TRAILING:
        raise ValueError(f"{upper} is trailing_ticks does not accept")
    if target_pct is not None and upper != UPPER_TARGET:
        raise ValueError(f"{upper} is target_pct does not accept")
    if trailing_rest_seconds is not None and upper != UPPER_TRAILING:
        raise ValueError(f"{upper} is trailing_rest_seconds does not accept")
    if lower_execution not in LOWER_EXECUTIONS:
        raise ValueError(f"Lower execution rule is absent from the catalog: {lower_execution}")
    if lower_execution == LOWER_ASK1_FOLLOW:
        if follow_seconds is None or float(follow_seconds) not in FOLLOW_SECONDS:
            raise ValueError(f"ASK1_FOLLOW Wait time is absent from the grid: {follow_seconds}")
        choice["lower_execution"] = LOWER_ASK1_FOLLOW
        choice["follow_seconds"] = float(follow_seconds)
    elif follow_seconds is not None:
        raise ValueError("MARKET is follow_seconds does not accept")
    return choice


def exit_choice_id(choice: Mapping[str, Any]) -> str:
    
    upper = str(choice["upper"])
    if upper == UPPER_TRAILING:
        unit = "PCT" if choice.get("trailing_axis") == TRAILING_AXIS_PCT else "T"
        upper += f"{float(choice['trailing_ticks']):g}{unit}__R{float(choice['trailing_rest_seconds']):g}"
    elif upper == UPPER_TARGET:
        upper += f"{float(choice['target_pct']):g}PCT"
    stop = choice["price_stop_spread"]
    stop_text = "NONE" if stop is None else f"{float(stop):g}X"
    base = f"{upper}__S{stop_text}__T{float(choice['time_stop_seconds']):g}"
    if choice.get("lower_execution") == LOWER_ASK1_FOLLOW:
        base += f"__F{float(choice['follow_seconds']):g}"
    return base


def exit_grid() -> list[dict[str, Any]]:
    
    kinds = upper_kinds()
    uppers: list[tuple[str, dict[str, float], tuple[float, ...]]] = []
    if UPPER_ASK1_FIXED in kinds:
        uppers.append((UPPER_ASK1_FIXED, {}, TIME_STOP_SECONDS))
    if UPPER_TRAILING in kinds:
        uppers += [(UPPER_TRAILING, {"trailing_ticks": k, "trailing_rest_seconds": r}, trailing_time_stop_values())
                   for k in trailing_values() for r in trailing_rest_values()]
    if UPPER_TARGET in kinds:
        uppers += [(UPPER_TARGET, {"target_pct": t}, TIME_STOP_SECONDS) for t in TARGET_PCT]
    kinds_lower = lower_executions()
    lowers: list[dict[str, Any]] = []
    if LOWER_MARKET in kinds_lower:
        lowers.append({"lower_execution": LOWER_MARKET})
    if LOWER_ASK1_FOLLOW in kinds_lower:
        lowers += [{"lower_execution": LOWER_ASK1_FOLLOW, "follow_seconds": w} for w in FOLLOW_SECONDS]
    return [exit_choice(upper, **extra, price_stop_spread=s, time_stop_seconds=n, **lower)
            for upper, extra, times in uppers for s in price_stop_multiples() for n in times
            for lower in lowers]


def profile_exit_fields(choice: Mapping[str, Any]) -> dict[str, Any]:
    
    upper = str(choice["upper"])
    if upper in UPPER_NOT_YET_EXECUTABLE:
        raise ValueError(f"{upper} is not yet supported by the engine. portfolio.post_exit Specify the posting price first")
    follow = choice.get("lower_execution") == LOWER_ASK1_FOLLOW
    stop = choice["price_stop_spread"]
    fields: dict[str, Any] = {
        "stop_gross_bps": None,
        "stop_spread_multiple": None if stop is None else float(stop),
        "stop_min_ticks": None if stop is None else PRICE_STOP_MIN_TICKS,
        "max_holding_seconds": float(choice["time_stop_seconds"]),
        "lower_follow_seconds": float(choice["follow_seconds"]) if follow else None,
        "lower_follow_emergency_multiple": FOLLOW_EMERGENCY_STOP_MULTIPLE if follow and stop is not None else None,
        "trailing_drawdown_gross_bps": None,
        "trailing_drawdown_ticks": None,
        "target_gross_bps": None,
        "exit_catalog_choice": exit_choice_id(choice),
    }
    if upper == UPPER_ASK1_FIXED:
        fields.update(posted_at_entry=True, reprice_on_best_ask_change=False,
                      limit_rest_seconds=float(choice["time_stop_seconds"]))
    elif upper == UPPER_TRAILING:

        if choice.get("trailing_axis") == TRAILING_AXIS_PCT:
            fields.update(posted_at_entry=False, reprice_on_best_ask_change=True,
                          trailing_drawdown_gross_bps=-round(abs(float(choice["trailing_ticks"])) * 100.0, 6),
                          limit_rest_seconds=float(choice["trailing_rest_seconds"]))
        else:
            fields.update(posted_at_entry=False, trailing_drawdown_ticks=float(choice["trailing_ticks"]),
                          reprice_on_best_ask_change=True, limit_rest_seconds=float(choice["trailing_rest_seconds"]))
    elif upper == UPPER_TARGET:
        fields.update(posted_at_entry=True, reprice_on_best_ask_change=False,

                      target_gross_bps=round(abs(float(choice["target_pct"])) * 100.0, 6),
                      limit_rest_seconds=float(choice["time_stop_seconds"]))
    return fields


def apply_exit_choice(profile: Mapping[str, Any], choice: Mapping[str, Any]) -> dict[str, Any]:
    
    import copy
    out = copy.deepcopy(dict(profile))
    out["exit"] = {**out["exit"], **profile_exit_fields(choice)}
    out["profile_id"] = f"{profile['profile_id']}__{exit_choice_id(choice)}"
    out.pop("profile_sha256", None)
    out["profile_sha256"] = sha256_json(out)[:16]
    return out
