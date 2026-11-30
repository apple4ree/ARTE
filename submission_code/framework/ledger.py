from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from time import perf_counter
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd

from . import catalog, contract, data as tickdata, exits, fill, outcome
from .config import (
    ENTRY_ORDER_MAX_SECONDS, ENTRY_ORDER_MAX_TICKS,
    FEE_BPS, LIMIT_ENTRY, LIMIT_EXIT, MIN_REFERENCE_SAMPLES, PRIMARY_HORIZON_SECONDS,
    QUANTILES, TICK_ROOT, now_utc, sha256_json, write_json,
)


BLOCKED = "BLOCKED"
CENSORED = "CENSORED"
FILLED = "FILLED"
UNFILLED = "UNFILLED"

STATUSES = (FILLED, UNFILLED, CENSORED)

THRESHOLD_PREFIX = "pq"


@dataclass(frozen=True)
class Partition:
    

    contract_id: str
    symbol: str
    date: str

    @property
    def key(self) -> str:
        return f"{self.contract_id}|{self.symbol}|{self.date}"


def threshold_column(feature: str, quantile: float) -> str:
    return f"{THRESHOLD_PREFIX}{quantile:.2f}:{feature}"


def _ledger_columns() -> tuple[str, ...]:
    
    axes = tuple(catalog.list_features())
    guard = tuple(catalog.guard_axes())
    return (
        "contract_id", "symbol", "date", "decision_index", "episode_index",
        "entry_tick", "status", "fill_tick", "exit_tick", "prior_reference_date",
        "entry_signal_active_at_fill", "entry_signal_persisted_until_fill",
        "entry_signal_active_share_until_fill", "order_type", "entry_order_terminal_status",

        "priority_score",
        "entry_price", "order_qty", "executed_quantity", "notional_krw", "net_pnl_krw",
        "net_bps", "gross_bps", "cohort", "diagnostic_cohort",
        "max_favorable_gross_bps", "max_adverse_gross_bps", "early_max_net_bps",
        "exit_reason", "holding_seconds",

        "fill_slippage_bps", "bid_move_bps", "ask_move_bps",
        "entry_spread_bps", "exit_spread_bps",



        "queue_ahead_at_post", "queue_remaining_at_end", "queue_consumed_share",

        "day_spread_bps_median", "day_tick_size_bps_median",
        "day_trade_tick_count", "day_mid_range_bps",


        "counterfactual_net_bps", "counterfactual_cohort",
        "counterfactual_max_favorable_gross_bps", "counterfactual_max_adverse_gross_bps",
        *axes,
        *(threshold_column(feature, quantile) for feature in guard for quantile in QUANTILES),
    )


def tick_size_bps(arrays: Mapping[str, np.ndarray]) -> np.ndarray:
    

    bid_px = np.asarray(arrays["bid_price"], dtype=float)
    ask_px = np.asarray(arrays["ask_price"], dtype=float)
    bid1, ask1 = bid_px[:, 0], ask_px[:, 0]
    mid = np.where(np.isfinite(bid1) & (bid1 > 0.0) & np.isfinite(ask1) & (ask1 > 0.0),
                   (bid1 + ask1) / 2.0, np.nan)
    return catalog.tick_size_bps_arrays(bid_px, ask_px, mid)


def day_profile(arrays: Mapping[str, np.ndarray],
                ticks_bps: np.ndarray | None = None) -> dict[str, float | None]:
    
    bid1 = np.asarray(arrays["bid_price"], dtype=float)[:, 0]
    ask1 = np.asarray(arrays["ask_price"], dtype=float)[:, 0]
    usable = np.isfinite(bid1) & (bid1 > 0.0) & np.isfinite(ask1) & (ask1 > 0.0)
    mid = np.where(usable, (bid1 + ask1) / 2.0, np.nan)
    spread = np.where(usable, (ask1 / bid1 - 1.0) * 1e4, np.nan)

    def median(values: np.ndarray) -> float | None:
        finite = values[np.isfinite(values)]
        return float(np.median(finite)) if len(finite) else None

    middle = median(mid)
    span = (float(np.nanmax(mid) - np.nanmin(mid)) if np.isfinite(mid).any() else None)
    traded = None
    if "buy_volume" in arrays and "sell_volume" in arrays:
        buy = np.nan_to_num(np.asarray(arrays["buy_volume"], dtype=float))
        sell = np.nan_to_num(np.asarray(arrays["sell_volume"], dtype=float))
        traded = float(np.count_nonzero((buy > 0.0) | (sell > 0.0)))
    return {
        "day_spread_bps_median": median(spread),
        "day_tick_size_bps_median": (median(np.asarray(ticks_bps, dtype=float))
                                     if ticks_bps is not None else None),
        "day_trade_tick_count": traded,
        "day_mid_range_bps": (span / middle * 1e4
                              if span is not None and middle and middle > 0.0 else None),
    }


def horizon_exit_ticks(time_s: np.ndarray, seconds: int = PRIMARY_HORIZON_SECONDS) -> np.ndarray:
    
    return np.searchsorted(np.asarray(time_s, dtype=float),
                           np.asarray(time_s, dtype=float) + float(seconds), side="left")


def decisions_from_signal(
    signal: np.ndarray,
    exit_ticks: np.ndarray,
    *,
    fill_ticks: np.ndarray | None = None,
    order_terminal: np.ndarray | None = None,
    observable: np.ndarray | None = None,
) -> pd.DataFrame:
    
    signal = np.asarray(signal, dtype=bool)
    n = len(signal)
    exit_ticks = np.asarray(exit_ticks, dtype=np.int64)
    if observable is None:
        observable = exit_ticks < n
    observable = np.asarray(observable, dtype=bool)
    if fill_ticks is None:
        fill_ticks = np.arange(n, dtype=np.int64)
    if order_terminal is None:
        order_terminal = np.arange(n, dtype=np.int64)
    fill_ticks = np.asarray(fill_ticks, dtype=np.int64)
    order_terminal = np.asarray(order_terminal, dtype=np.int64)

    ticks = np.flatnonzero(signal)
    columns = ["entry_tick", "episode_index", "status", "fill_tick", "exit_tick"]
    if not len(ticks):
        empty = pd.DataFrame(columns=columns)
        empty.attrs.update({"blocked_signal_ticks": 0, "raw_signal_ticks": 0,
                            "signal_episodes": 0})
        return empty


    episode = np.concatenate(([0], np.cumsum(np.diff(ticks) != 1)))

    rows: list[tuple[int, int, str, int, int]] = []
    blocked = 0
    available = -1
    for position, raw in enumerate(ticks):
        tick = int(raw)
        if tick < available:
            blocked += 1
            continue
        episode_index = int(episode[position])
        executed = int(fill_ticks[tick])
        if executed < 0:

            rows.append((tick, episode_index, UNFILLED, -1, -1))
            available = int(order_terminal[tick]) + 1
        elif observable[executed]:
            rows.append((tick, episode_index, FILLED, executed, int(exit_ticks[executed])))
            available = int(exit_ticks[executed]) + 1
        else:

            rows.append((tick, episode_index, CENSORED, -1, -1))

    frame = pd.DataFrame(rows, columns=columns)
    frame.attrs["blocked_signal_ticks"] = blocked
    frame.attrs["raw_signal_ticks"] = int(len(ticks))
    frame.attrs["signal_episodes"] = int(episode[-1] + 1)
    return frame


def apply_guard(
    signal: np.ndarray,
    features: Mapping[str, np.ndarray],
    guard: Mapping[str, Any],
    thresholds: Mapping[str, float | np.ndarray] | None,
) -> np.ndarray:
    
    if str(guard.get("kind", "")) == "sklearn_probability":
        if str(guard.get("operator", ">=")) != ">=":
            raise ValueError("sklearn_probability guard must be >= only these operators are supported")
        active = np.flatnonzero(np.asarray(signal, dtype=bool))
        if not len(active):
            return np.zeros_like(signal, dtype=bool)
        names = tuple(map(str, guard["features"]))
        missing = sorted(set(names) - set(features))
        if missing:
            raise KeyError(f"classifier inputs feature value: {missing}")
        frame = pd.DataFrame(
            {name: np.asarray(features[name], dtype=float)[active] for name in names})
        frame = frame.replace([np.inf, -np.inf], np.nan)
        model = _load_probability_model(str(guard["model_path"]))
        probabilities = np.asarray(model.predict_proba(frame), dtype=float)
        positive_class = guard.get("positive_class", 1)
        classes = np.asarray(model.classes_)
        matched = np.flatnonzero(classes == positive_class)
        if len(matched) != 1:
            raise ValueError(f"classifier positive_class cannot be found: {positive_class}")
        score = probabilities[:, int(matched[0])]
        keep = np.zeros_like(signal, dtype=bool)
        keep[active] = np.isfinite(score) & (score >= float(guard["threshold"]))
        return keep

    feature = str(guard["feature"])
    column = threshold_column(feature, float(guard["quantile"]))
    if not thresholds or column not in thresholds:
        return np.zeros_like(signal, dtype=bool)
    values = np.asarray(features[feature], dtype=float)
    cut = np.asarray(thresholds[column], dtype=float)
    if cut.ndim == 0:
        cut = np.full(len(values), float(cut))
    if cut.shape != values.shape:
        raise ValueError(f"guard Threshold-array shape {cut.shape} is. {values.shape} must be")
    keep = values <= cut if str(guard["operator"]) == "<=" else values >= cut
    return np.asarray(signal, dtype=bool) & np.isfinite(values) & np.isfinite(cut) & keep


@lru_cache(maxsize=8)
def _load_probability_model(path: str) -> Any:
    
    import joblib
    return joblib.load(path)


def rolling_tick_thresholds(features: Mapping[str, np.ndarray], *,
                            guards: Sequence[Mapping[str, Any]] | None = None,
                            quantiles: Sequence[float] = QUANTILES) -> dict[str, np.ndarray]:
    
    requested: dict[str, set[float]] = {}
    if guards is None:
        requested = {name: {float(q) for q in quantiles} for name in features}
    else:
        for guard in guards:
            if str(guard.get("kind", "")) == "sklearn_probability":
                continue
            name = str(guard["feature"])
            if name in features:
                requested.setdefault(name, set()).add(float(guard["quantile"]))

    out: dict[str, np.ndarray] = {}
    for name, requested_quantiles in requested.items():
        values = np.asarray(features[name], dtype=float)
        requests = [(quantile, "higher") for quantile in sorted(requested_quantiles)]
        cuts = contract.prior_tick_quantile_grid(values, requests)
        for quantile, _method in requests:
            out[threshold_column(name, quantile)] = cuts[(quantile, "higher")]
    return out


def prior_day_thresholds(
    symbol: str,
    date: str,
    reference_dates: Sequence[str],
    *,
    features: Sequence[str] | None = None,
    quantiles: Sequence[float] = QUANTILES,
    min_samples: int = MIN_REFERENCE_SAMPLES,
    root: Path = TICK_ROOT,
) -> tuple[dict[str, float], str] | None:
    
    features = tuple(features or catalog.guard_axes())
    prior = tickdata.prior_valid_day(symbol, date, list(reference_dates), root)
    while prior is not None:
        try:
            arrays, _ = tickdata.load(symbol, prior, root)
        except (FileNotFoundError, tickdata.InsufficientQuoteData):
            prior = tickdata.prior_valid_day(symbol, prior, list(reference_dates), root)
            continue
        book = catalog.Book(arrays)
        values = catalog.compute_features(features, book)
        out: dict[str, float] = {}
        for name in features:
            column = values.get(name)
            finite = column[np.isfinite(column)] if column is not None else np.empty(0)
            for quantile in quantiles:
                out[threshold_column(name, quantile)] = (
                    float(np.quantile(finite, quantile)) if len(finite) >= min_samples else np.nan)
        return out, prior
    return None


def _resolve_exit(arrays, time_s, bid1, ask1, n, executed, entry_price,
                  horizon_tick, limit_exit, job, legacy_program=None, order_qty=fill.DEFAULT_ORDER_QTY):
    
    stop_level = job.get("stop_gross_bps")
    trailing_level = job.get("trailing_drawdown_gross_bps")
    horizon_observable = int(horizon_tick) < n
    cap = min(int(horizon_tick), n - 1)
    if job.get("ask1_exit"):


        if cap <= executed:
            return float(bid1[executed]), int(executed), "ask1_no_horizon_bid1"
        max_ticks = min(cap - executed, int(job.get("ask1_exit_max_ticks") or (cap - executed)))
        max_seconds = min(
            float(time_s[cap] - time_s[executed]),
            float(job.get("ask1_exit_max_seconds") or (time_s[cap] - time_s[executed])),
        )
        status, terminal, sold = fill.exit_fills(
            arrays, np.asarray([executed], dtype=np.int64),
            max_ticks=max_ticks, max_seconds=max_seconds, order_qty=order_qty)
        if status[0] == fill.FILLED:
            return float(ask1[executed]), int(sold[0]), "ask1_queue"
        return float(bid1[int(terminal[0])]), int(terminal[0]), f"ask1_{status[0]}_bid1"

    triggered_at = trigger_reason = None
    if entry_price > 0 and cap > executed and (
            stop_level is not None or trailing_level is not None):
        hits = []
        if stop_level is not None:
            bid_prices = bid1[executed: cap + 1]
            stop_path = (bid_prices / entry_price - 1.0) * 1e4
            finite_bid = np.isfinite(stop_path) & (bid_prices > 0.0)
            where = np.flatnonzero(finite_bid & (stop_path <= float(stop_level)))
            if len(where):
                hits.append((int(where[0]), 0, "stop"))
        if trailing_level is not None:
            ask_prices = ask1[executed: cap + 1]
            finite_ask = np.isfinite(ask_prices) & (ask_prices > 0.0)
            peaks = np.maximum.accumulate(np.where(finite_ask, ask_prices, -np.inf))
            drawdown = (ask_prices / peaks - 1.0) * 1e4
            where = np.flatnonzero(finite_ask & np.isfinite(drawdown) &
                                   (drawdown <= float(trailing_level)))
            if len(where):
                hits.append((int(where[0]), 1, "trailing"))
        if hits:
            offset, _priority, trigger_reason = min(hits)
            triggered_at = executed + offset




    legacy_at = None
    if legacy_program is not None:
        from . import legacy
        legacy_at = legacy.first_exit_trigger(arrays, legacy_program, executed, cap)
    if legacy_at is not None and (triggered_at is None or legacy_at < triggered_at):
        return float(bid1[legacy_at]), int(legacy_at), "legacy_state_bid1"

    if triggered_at is None:



        if job.get("horizon_seconds") is not None:
            if not horizon_observable:
                return None, None, "horizon_unobserved"
            return float(bid1[cap]), int(cap), "horizon_cap"
        return None, None, "horizon_cap"



    if trigger_reason == "stop" or not limit_exit:
        return float(bid1[triggered_at]), int(triggered_at), f"{trigger_reason}_bid1"

    rest = float(job.get("exit_limit_rest_seconds") or fill.DEFAULT_MAX_SECONDS)
    hard_stop_price = entry_price * (1.0 + float(stop_level) / 1e4)
    status, last, sold, sell_price, reposts = fill.repriced_trailing_exit(
        arrays, triggered_at, hard_stop_price=hard_stop_price, max_seconds=rest, order_qty=order_qty)

    def within_explicit_horizon(price: float, tick: int, reason: str) -> tuple[float, int, str]:
        if job.get("horizon_seconds") is not None and int(tick) > cap:
            return float(bid1[cap]), int(cap), "horizon_cap_after_trailing"
        return float(price), int(tick), reason

    if status == fill.FILLED:
        reason = "trailing_repriced_ask1" if reposts else "trailing_ask1"
        return within_explicit_horizon(sell_price, sold, reason)
    if status == "hard_stop":
        return within_explicit_horizon(float(bid1[last]), last, "stop_bid1_after_trailing")
    reason = "trailing_repriced_timeout_bid1" if reposts else "trailing_timeout_bid1"
    return within_explicit_horizon(float(bid1[last]), last, reason)


def _one_partition(job: dict[str, Any]) -> dict[str, Any]:
    
    part = Partition(job["contract_id"], job["symbol"], job["date"])

    timing: dict[str, float] = {}
    _mark = perf_counter()

    def lap(name: str) -> None:
        nonlocal _mark
        now = perf_counter()
        timing[name] = timing.get(name, 0.0) + (now - _mark)
        _mark = now

    if "_shared_arrays" in job:
        arrays, path = job["_shared_arrays"], Path(job["_shared_path"])
    else:
        try:
            loader = tickdata.load_snapshot if job.get("input_format") == "nas_snapshot" else tickdata.load
            arrays, path = loader(part.symbol, part.date, Path(job["root"]))
        except (FileNotFoundError, tickdata.InsufficientQuoteData) as error:

            return {"rows": [], "counts": None, "missing": {**part.__dict__, "reason": str(error)}}
        except Exception as error:
            return {"rows": [], "counts": None,
                    "error": {**part.__dict__, "error": f"{type(error).__name__}: {error}"}}
    lap("load")
    try:
        template = job["contract"]
        parameters = job.get("parameters") or {}
        required_parameters = set((template.get("parameter_interface") or {}).keys())
        unresolved = sorted(required_parameters - set(parameters))
        if unresolved:


            return {"rows": [], "counts": None,
                    "missing": {**part.__dict__,
                                "reason": f"Cannot resolve the threshold: {unresolved}"}}
        if parameters:


            missing = [name for name, value in parameters.items()
                       if value is None or not np.isfinite(float(value))]
            if missing:
                return {"rows": [], "counts": None,
                        "missing": {**part.__dict__,
                                    "reason": f"Cannot resolve the threshold: {missing}"}}
            if not contract.uses_rolling_quantiles(template):
                template = dict(template)
                template["entry_program"] = contract._substitute(
                    template["entry_program"],
                    {f"{catalog.UNRESOLVED_PREFIX}{k}": float(v)
                     for k, v in parameters.items()})
        legacy_program = template.get("legacy_program")
        legacy_threshold_detail = None
        legacy_reference_date = None
        if legacy_program is None:
            try:
                runtimes: list = []
                signal = contract.entry_signal(
                    arrays, template,
                    rolling_quantiles=parameters if contract.uses_rolling_quantiles(template) else None,
                    rolling_thresholds=job.get("_shared_rolling_thresholds"),
                    precomputed_expressions=job.get("_shared_entry_expression_cache"),
                    book=job.get("_shared_book"), runtime_sink=runtimes.append)

                declared = (contract.declared_consistency(runtimes[0], template["entry_program"], signal)
                            if runtimes else None)
            except KeyError as error:


                return {"rows": [], "counts": None,
                        "missing": {**part.__dict__, "reason": str(error)}}
        else:
            from . import legacy
            bound = legacy.bind_prior_day_thresholds(
                legacy_program, symbol=part.symbol, date=part.date,
                reference_dates=job["reference_dates"], root=Path(job["root"]))
            if bound is None:
                return {"rows": [], "counts": None,
                        "missing": {**part.__dict__, "reason": "Cannot resolve per-stock previous-day quantiles"}}
            legacy_program, legacy_threshold_detail = bound
            legacy_reference_date = str(legacy_threshold_detail["reference_date"])
            signal = legacy.entry_signal(arrays, legacy_program)
            declared = None
        lap("expression")
        if "_shared_features" in job:
            features = job["_shared_features"]
        else:
            book = catalog.Book(arrays)
            axes = catalog.list_features()
            features = catalog.compute_features(axes, book)
        lap("feature")

        thresholds: dict[str, float | np.ndarray] = {}
        reference_date = ("PREVIOUS_100_TICKS" if legacy_program is None
                          and contract.uses_rolling_quantiles(template) else legacy_reference_date)
        if job["guards"] and legacy_program is None:
            thresholds = job.get("_shared_guard_thresholds") or rolling_tick_thresholds(
                features, guards=job["guards"])
            reference_date = "PREVIOUS_100_TICKS"

        for guard in job["guards"]:
            signal = apply_guard(signal, features, guard, thresholds)
        lap("threshold")

        time_s = np.asarray(arrays["time_s"], dtype=float)

        entry_condition = np.asarray(signal, dtype=bool).copy()


        grid_seconds = job.get("decision_grid_seconds")
        if grid_seconds:
            from .canonical import decision_grid
            signal = np.asarray(signal, dtype=bool) & decision_grid(time_s, grid_seconds)
        ticks_bps = job.get("_shared_tick_size_bps")
        if ticks_bps is None:
            ticks_bps = tick_size_bps(arrays)
        day = job.get("_shared_day_profile")
        if day is None:
            day = day_profile(arrays, ticks_bps)
        n = len(time_s)

        if job.get("_prepare_only"):
            if job.get("input_format") == "nas_snapshot":

                arrays = dict(arrays)
                arrays.update(buy_volume=np.zeros(n), sell_volume=np.zeros(n),
                              buy_max_price=np.full(n, -np.inf), sell_min_price=np.full(n, np.inf))
            return {"arrays": arrays, "signal": np.asarray(signal, dtype=bool),
                    "entry_condition": entry_condition, "features": features, "declared": declared,
                    "day_profile": day, "tick_size_bps": ticks_bps, "thresholds": thresholds,
                    "legacy_program": legacy_program, "reference_date": reference_date,
                    "timing": {**timing, "prepare": perf_counter() - _mark}}

        inactive_prefix = np.cumsum(~entry_condition, dtype=np.int64)
        bid1 = np.asarray(arrays["bid_price"], dtype=float)[:, 0]
        ask1 = np.asarray(arrays["ask_price"], dtype=float)[:, 0]
        horizon_seconds = job.get("horizon_seconds")
        exit_ticks = horizon_exit_ticks(
            time_s, seconds=PRIMARY_HORIZON_SECONDS if horizon_seconds is None else horizon_seconds)
        limit_entry = bool(job["limit_entry"])
        limit_exit = bool(job["limit_exit"])
        exit_rule = job.get("exit_rule")
        order_quantities = np.full(n, float(job.get("order_qty", fill.DEFAULT_ORDER_QTY)))
        order_posts = np.flatnonzero(signal)
        if job.get("order_notional_krw") is not None:
            posted_prices = bid1[order_posts] if limit_entry else ask1[order_posts]
            if not np.isfinite(posted_prices).all() or (posted_prices <= 0).any():
                raise ValueError("Invalid order-posting price")
            order_quantities[order_posts] = float(job["order_notional_krw"]) / posted_prices


        fill_ticks = order_terminal = None
        fill_status = queue_ahead = queue_left = None
        if limit_entry:
            posts = np.flatnonzero(signal)
            fill_ticks = np.full(n, -1, dtype=np.int64)
            order_terminal = np.arange(n, dtype=np.int64)
            fill_status = np.full(n, "", dtype=object)
            queue_ahead = np.full(n, np.nan, dtype=float)
            queue_left = np.full(n, np.nan, dtype=float)
            if len(posts):
                status, terminal, filled_at, ahead, left = fill.entry_fills(
                    arrays, posts, order_qty=order_quantities[posts],
                    max_seconds=float(job["entry_max_rest_seconds"]),
                    max_ticks=int(job["entry_max_rest_ticks"]),
                    cancel_when_inactive=(entry_condition
                                          if job["cancel_when_entry_signal_false"] else None),
                    with_queue_state=True)
                fill_ticks[posts] = filled_at
                order_terminal[posts] = terminal
                fill_status[posts] = status


                queue_ahead[posts] = ahead
                queue_left[posts] = left
        lap("entry_fill")




        resolved: dict[int, tuple[float | None, int | None, str]] = {}
        blocking = np.array(exit_ticks, dtype=np.int64, copy=True)
        for post in np.flatnonzero(signal):
            executed = int(fill_ticks[post]) if fill_ticks is not None else int(post)
            if executed < 0:
                continue
            entry = float(bid1[post]) if limit_entry else float(ask1[executed])
            outcome_of = _resolve_exit(arrays, time_s, bid1, ask1, n, executed, entry,
                                       int(exit_ticks[executed]), limit_exit, job,
                                       legacy_program=legacy_program, order_qty=float(order_quantities[post]))
            resolved[int(post)] = outcome_of
            _price, sell_tick, _reason = outcome_of
            if sell_tick is not None:






                blocking[executed] = max(int(sell_tick), int(blocking[executed]))

        lap("exit_resolve")

        decisions = decisions_from_signal(
            signal, blocking, fill_ticks=fill_ticks, order_terminal=order_terminal)

        rows: list[dict[str, Any]] = []
        for record in decisions.itertuples(index=False):
            post = int(record.entry_tick)
            executed = int(record.fill_tick)
            row: dict[str, Any] = {
                "contract_id": part.contract_id, "symbol": part.symbol, "date": part.date,
                "decision_index": len(rows), "episode_index": int(record.episode_index),
                "entry_tick": post, "status": record.status,
                "fill_tick": executed, "exit_tick": int(record.exit_tick),
                "order_qty": float(order_quantities[post]),
                "notional_krw": float(order_quantities[post] * (bid1[post] if limit_entry else ask1[post])),
                "prior_reference_date": reference_date,
                "entry_signal_active_at_fill": None,
                "entry_signal_persisted_until_fill": None,
                "entry_signal_active_share_until_fill": None,
                "order_type": (
                    "limit_bid1_cancel_when_entry_signal_false"
                    if limit_entry and job["cancel_when_entry_signal_false"]
                    else "limit_bid1_hold_through" if limit_entry else "taker_ask1"),
                "entry_order_terminal_status": (
                    str(fill_status[post]) if fill_status is not None else "immediate_fill"),
            }
            if record.status == FILLED:
                row["entry_signal_active_at_fill"] = bool(entry_condition[executed])
                before_post = int(inactive_prefix[post - 1]) if post else 0
                inactive_until_fill = int(inactive_prefix[executed]) - before_post
                observed_order_ticks = executed - post + 1
                row["entry_signal_persisted_until_fill"] = bool(inactive_until_fill == 0)
                row["entry_signal_active_share_until_fill"] = float(
                    (observed_order_ticks - inactive_until_fill) / observed_order_ticks)

                entry_price = float(bid1[post]) if limit_entry else float(ask1[executed])
                sell_price, sell_tick, reason = resolved.get(
                    post, (None, None, "horizon_cap"))
                row["exit_reason_hint"] = reason

                result = outcome.path_outcome(arrays, executed, entry_price=entry_price,
                                              exit_price=sell_price, exit_tick=sell_tick)
                if result is None:

                    row["status"] = CENSORED
                    row["fill_tick"] = row["exit_tick"] = -1
                else:
                    row["entry_price"] = result["entry_price"]


                    if sell_price is not None:
                        net = (float(sell_price) / float(entry_price) - 1.0) * 1e4 - FEE_BPS
                    else:
                        net = result["net_bps"][PRIMARY_HORIZON_SECONDS]
                    row["net_bps"] = float(net)
                    row["gross_bps"] = float(net) + FEE_BPS
                    row["cohort"] = result["cohort"]


                    row["diagnostic_cohort"] = result["diagnostic_cohort"]
                    row["max_favorable_gross_bps"] = result["max_favorable_gross_bps"]
                    row["max_adverse_gross_bps"] = result["max_adverse_gross_bps"]
                    row["early_max_net_bps"] = result["early_max_net_bps"]
                    row["exit_reason"] = row.pop("exit_reason_hint", None) or "horizon_cap"
                    if sell_tick is not None:
                        row["exit_tick"] = int(sell_tick)
                        row["holding_seconds"] = float(
                            time_s[min(int(sell_tick), n - 1)] - time_s[executed])
                    if exit_rule is not None:


                        cap = min(int(record.exit_tick), n - 1)
                        tick, net, reason = exits.apply(
                            bid1, executed, cap, entry_price, exit_rule, features=features)
                        row["exit_tick"] = tick
                        row["net_bps"] = net
                        row["gross_bps"] = net + FEE_BPS
                        row["exit_reason"] = reason
                    if job.get("exit_crossings"):

                        row.update(exits.first_crossings(
                            bid1, executed, int(record.exit_tick), result["entry_price"]))
















                    exit_mark_tick = min(int(row["exit_tick"]), n - 1)
                    b_post, b_fill = float(bid1[post]), float(bid1[executed])
                    b_exit = float(bid1[exit_mark_tick])
                    a_fill, a_exit = float(ask1[executed]), float(ask1[exit_mark_tick])
                    if all(np.isfinite(value) and value > 0.0
                           for value in (b_post, b_fill, b_exit, a_fill, a_exit)):
                        row["fill_slippage_bps"] = (b_fill / b_post - 1.0) * 1e4
                        row["bid_move_bps"] = (b_exit / b_fill - 1.0) * 1e4
                        row["ask_move_bps"] = (a_exit / a_fill - 1.0) * 1e4
                        row["entry_spread_bps"] = (a_fill / b_fill - 1.0) * 1e4
                        row["exit_spread_bps"] = (a_exit / b_exit - 1.0) * 1e4
            elif record.status == UNFILLED:











                counterfactual = outcome.path_outcome(
                    arrays, post, entry_price=float(bid1[post]))
                if counterfactual is not None:
                    row["counterfactual_net_bps"] = float(
                        counterfactual["net_bps"][PRIMARY_HORIZON_SECONDS])
                    row["counterfactual_cohort"] = counterfactual["diagnostic_cohort"]
                    row["counterfactual_max_favorable_gross_bps"] = float(
                        counterfactual["max_favorable_gross_bps"])
                    row["counterfactual_max_adverse_gross_bps"] = float(
                        counterfactual["max_adverse_gross_bps"])
            row["executed_quantity"] = row["order_qty"] if row["status"] == FILLED else 0.0
            row["net_pnl_krw"] = (row["executed_quantity"] * row["entry_price"] * row["net_bps"] / 1e4
                                  if row["status"] == FILLED else 0.0 if row["status"] == UNFILLED else None)
            row["tick_size_bps"] = float(ticks_bps[post])
            row.update(day)
            if queue_ahead is not None:
                ahead = float(queue_ahead[post])
                left = float(queue_left[post])
                total = ahead + float(order_quantities[post])
                row["queue_ahead_at_post"] = ahead
                row["queue_remaining_at_end"] = left
                row["queue_consumed_share"] = (
                    float(min(max((total - left) / total, 0.0), 1.0))
                    if np.isfinite(left) and total > 0.0 else None)
            row.update({name: float(values[post]) for name, values in features.items()})
            row.update({name: float(values[post]) for name, values in thresholds.items()})
            rows.append(row)

        counts = {
            **part.__dict__,
            "raw_signal_ticks": int(decisions.attrs.get("raw_signal_ticks", 0)),
            "signal_episodes": int(decisions.attrs.get("signal_episodes", 0)),
            "blocked_signal_ticks": int(decisions.attrs.get("blocked_signal_ticks", 0)),
            "decisions": len(rows),
            "filled": sum(1 for r in rows if r["status"] == FILLED),
            "censored": sum(1 for r in rows if r["status"] == CENSORED),
            "unfilled": sum(1 for r in rows if r["status"] == UNFILLED),
            "reference_date": reference_date,
            "legacy_thresholds": legacy_threshold_detail,
            "declared": declared,
            "source": str(path),
            "source_identity": tickdata.source_identity(path),
        }
        lap("rows")
        return {"rows": rows, "counts": counts, "missing": None, "timing": timing}
    except Exception as error:
        return {"rows": [], "counts": None,
                "error": {**part.__dict__, "error": f"{type(error).__name__}: {error}"}}


def _one_symbol_day_group(jobs: Sequence[dict[str, Any]]) -> dict[str, Any]:
    
    if not jobs:
        return {"results": [], "runtime": {"contracts": 0}}
    first = jobs[0]
    symbol, date, root = str(first["symbol"]), str(first["date"]), Path(first["root"])
    started = perf_counter()
    cached = first.get("_prepared_input")
    try:
        loader = tickdata.load_snapshot if first.get("input_format") == "nas_snapshot" else tickdata.load
        arrays, path = (cached["arrays"], cached["path"]) if cached is not None else loader(symbol, date, root)
        if first.get("input_format") == "nas_snapshot":
            arrays = dict(arrays)
            arrays.update(buy_volume=arrays["signal_buy_volume"], sell_volume=arrays["signal_sell_volume"],
                          buy_max_price=arrays["ask_price"][:, 0], sell_min_price=arrays["bid_price"][:, 0])
    except (FileNotFoundError, tickdata.InsufficientQuoteData) as error:
        return {
            "results": [{"rows": [], "counts": None,
                         "missing": {**Partition(job["contract_id"], symbol, date).__dict__,
                                     "reason": str(error)}} for job in jobs],
            "runtime": {"contracts": len(jobs), "load_seconds": perf_counter() - started,
                        "feature_seconds": 0.0, "execution_seconds": 0.0},
        }
    except Exception as error:
        return {
            "results": [{"rows": [], "counts": None,
                         "error": {**Partition(job["contract_id"], symbol, date).__dict__,
                                   "error": f"{type(error).__name__}: {error}"}} for job in jobs],
            "runtime": {"contracts": len(jobs), "load_seconds": perf_counter() - started,
                        "feature_seconds": 0.0, "execution_seconds": 0.0},
        }

    loaded = perf_counter()
    try:
        shared_book = catalog.Book(arrays)
        shared_features = (cached["features"] if cached is not None else catalog.compute_features(
            catalog.list_features(), shared_book))
    except Exception as error:
        return {
            "results": [{"rows": [], "counts": None,
                         "error": {**Partition(job["contract_id"], symbol, date).__dict__,
                                   "error": f"{type(error).__name__}: {error}"}} for job in jobs],
            "runtime": {"contracts": len(jobs), "load_seconds": loaded - started,
                        "feature_seconds": perf_counter() - loaded, "execution_seconds": 0.0},
        }
    featured = perf_counter()
    try:
        shared_tick_size_bps = cached["tick_size_bps"] if cached is not None else tick_size_bps(arrays)
        shared_day_profile = cached["day_profile"] if cached is not None else day_profile(arrays, shared_tick_size_bps)
    except (KeyError, ValueError, IndexError):


        shared_tick_size_bps = shared_day_profile = None
    all_guards = [guard for job in jobs for guard in job["guards"]]
    try:
        shared_guard_thresholds = (rolling_tick_thresholds(shared_features, guards=all_guards)
                                   if all_guards else None)
    except (KeyError, ValueError):

        shared_guard_thresholds = None


    shared_q: dict[int, tuple[dict[str, np.ndarray], dict[str, np.ndarray]]] = {}
    rolling_cache = {name: dict((cached or {}).get("rolling_quantiles", {}).get(name, {}))
                     for name in ("expressions", "cuts")}
    q_groups: dict[str, list[tuple[int, dict[str, Any]]]] = {}
    for index, job in enumerate(jobs):
        template = job["contract"]
        if template.get("legacy_program") is not None or not contract.uses_rolling_quantiles(template):
            continue
        key = contract._expression_key({
            "entry_program": template.get("entry_program"),
            "parameter_interface": template.get("parameter_interface"),
        })
        q_groups.setdefault(key, []).append((index, job))
    for group in q_groups.values():
        first_template = group[0][1]["contract"]
        try:
            thresholds, expression_cache = contract.rolling_quantile_binding_grid(
                arrays, first_template["entry_program"],
                [dict(item.get("parameters") or {}) for _index, item in group],
                cache=rolling_cache, book=shared_book)
        except (KeyError, ValueError):


            continue
        for (index, _job), threshold in zip(group, thresholds):
            shared_q[index] = (threshold, expression_cache)
    shared_done = perf_counter()

    results = []
    for index, job in enumerate(jobs):
        shared_job = dict(job)
        shared_job["_shared_arrays"] = arrays
        shared_job["_shared_path"] = str(path)
        shared_job["_shared_features"] = shared_features
        shared_job["_shared_book"] = shared_book
        if shared_tick_size_bps is not None:
            shared_job["_shared_tick_size_bps"] = shared_tick_size_bps
            shared_job["_shared_day_profile"] = shared_day_profile
        if shared_guard_thresholds is not None:
            shared_job["_shared_guard_thresholds"] = shared_guard_thresholds
        if index in shared_q:
            thresholds, expression_cache = shared_q[index]
            shared_job["_shared_rolling_thresholds"] = thresholds
            shared_job["_shared_entry_expression_cache"] = expression_cache
        results.append(_one_partition(shared_job))
    finished = perf_counter()

    phases: dict[str, float] = {"shared_quantile": shared_done - featured,
                                "partitions": finished - shared_done}
    for prepared in results:
        for name, seconds in (prepared.get("timing") or {}).items():
            phases[name] = phases.get(name, 0.0) + float(seconds)
    return {
        "results": results,
        "rolling_quantiles": rolling_cache,
        "runtime": {"contracts": len(jobs), "load_seconds": loaded - started,
                    "feature_seconds": featured - loaded,
                    "execution_seconds": finished - featured,
                    "phase_seconds": phases},
    }



EXIT_JOB_KEYS: tuple[str, ...] = (
    "stop_gross_bps", "trailing_drawdown_gross_bps", "exit_limit_rest_seconds", "horizon_seconds",
    "exit_posted_at_entry", "exit_reprice_on_best_ask_change", "exit_target_gross_bps",
    "exit_lower_follow_seconds", "exit_trailing_ticks", "exit_stop_spread_multiple", "exit_stop_min_ticks",
    "exit_follow_emergency_multiple")


def exit_job_fields(exit_rule: Mapping[str, Any]) -> dict[str, Any]:
    
    def number(value):
        return None if value is None else float(value)
    return {
        "stop_gross_bps": number(exit_rule.get("stop_gross_bps")),
        "trailing_drawdown_gross_bps": number(exit_rule.get("trailing_drawdown_gross_bps")),
        "exit_limit_rest_seconds": number(exit_rule.get("limit_rest_seconds")),
        "horizon_seconds": number(exit_rule.get("max_holding_seconds")),
        "exit_posted_at_entry": bool(exit_rule.get("posted_at_entry", False)),
        "exit_reprice_on_best_ask_change": bool(exit_rule.get("reprice_on_best_ask_change", True)),
        "exit_target_gross_bps": number(exit_rule.get("target_gross_bps")),
        "exit_lower_follow_seconds": number(exit_rule.get("lower_follow_seconds")),
        "exit_trailing_ticks": number(exit_rule.get("trailing_drawdown_ticks")),
        "exit_stop_spread_multiple": number(exit_rule.get("stop_spread_multiple")),
        "exit_stop_min_ticks": number(exit_rule.get("stop_min_ticks")),
        "exit_follow_emergency_multiple": number(exit_rule.get("lower_follow_emergency_multiple")),
    }


def build_ledger(
    *,
    contracts: Mapping[str, Mapping[str, Any]],
    members: Mapping[str, Sequence[str]],
    dates: Sequence[str],
    output: Path,
    workers: int = 8,
    guards: Mapping[str, Sequence[Mapping[str, Any]]] | None = None,
    reference_dates: Sequence[str] = (),
    exit_crossings: bool = False,
    exit_rule: Mapping[str, Any] | None = None,
    limit_entry: bool = LIMIT_ENTRY,
    limit_exit: bool = LIMIT_EXIT,
    order_qty: float = fill.DEFAULT_ORDER_QTY,
    order_notional_krw: float | None = None,
    portfolio: Mapping[str, Any] | None = None,
    input_format: str = "raw_tick",
    decision_grid_seconds: float | None = None,
    entry_max_rest_seconds: float = ENTRY_ORDER_MAX_SECONDS,
    entry_max_rest_ticks: int = ENTRY_ORDER_MAX_TICKS,
    parameter_table: Mapping[str, Mapping[str, float]] | None = None,
    stop_gross_bps: float | None = None,
    trailing_drawdown_gross_bps: float | None = None,
    exit_limit_rest_seconds: float | None = None,
    horizon_seconds: float | None = None,
    exit_posted_at_entry: bool = False,
    exit_reprice_on_best_ask_change: bool = True,
    exit_target_gross_bps: float | None = None,
    exit_lower_follow_seconds: float | None = None,
    exit_trailing_ticks: float | None = None,
    exit_stop_spread_multiple: float | None = None,
    exit_stop_min_ticks: float | None = None,
    exit_follow_emergency_multiple: float | None = None,
    exit_overrides: Mapping[str, Mapping[str, Any]] | None = None,
    root: Path = TICK_ROOT,
    frame_sink=None,
) -> dict[str, Any]:
    
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    if input_format not in {"raw_tick", "nas_snapshot"}:
        raise ValueError(f"Unknown input format: {input_format}")
    if input_format == "nas_snapshot" and portfolio is None:
        raise ValueError("Quote-snapshot inputs must use the account execution module")
    if exit_posted_at_entry and portfolio is None:
        raise ValueError("immediately after a fill ASK1 posted exits must use the account execution module")
    if exit_lower_follow_seconds is not None and portfolio is None:
        raise ValueError("lower bound ASK1_FOLLOW exits must use the account execution module")
    if (exit_trailing_ticks or exit_stop_spread_multiple) and portfolio is None:
        raise ValueError("ticks·Spread-based exits must use the account execution module")
    exit_overrides = {str(k): dict(v) for k, v in (exit_overrides or {}).items()}
    for key, override in exit_overrides.items():
        unknown = sorted(set(override) - set(EXIT_JOB_KEYS))
        if unknown:
            raise ValueError(f"contract {key} Exit override contains unknown keys: {unknown}")
        if key not in contracts:
            raise ValueError(f"No contract matches the exit override: {key}")
        if (override.get("exit_posted_at_entry") or override.get("exit_lower_follow_seconds")
                or override.get("exit_trailing_ticks") or override.get("exit_stop_spread_multiple")) and portfolio is None:
            raise ValueError("Exits posted immediately after a fill must use the account execution module")
    if horizon_seconds is not None and float(horizon_seconds) <= 0.0:
        raise ValueError("horizon_seconds must be positive")
    if float(entry_max_rest_seconds) <= 0.0 or int(entry_max_rest_ticks) <= 0:
        raise ValueError("entry order wait time and tick must be positive")
    if not np.isfinite(order_qty) or order_qty <= 0:
        raise ValueError("Order quantity must be finite and positive")
    if order_notional_krw is not None and (not np.isfinite(order_notional_krw) or order_notional_krw <= 0):
        raise ValueError("Order notional must be finite and positive")
    jobs = [
        {"contract_id": key, "contract": dict(value), "symbol": symbol, "date": date,
         "input_format": input_format,


         "guards": [*list(value.get("entry_guards") or []),
                    *list((guards or {}).get(key, []))], "exit_crossings": bool(exit_crossings),
         "exit_rule": dict(exit_rule) if exit_rule else None,
         "limit_entry": bool(limit_entry), "limit_exit": bool(limit_exit),
         "order_qty": float(order_qty), "order_notional_krw": order_notional_krw,
         "decision_grid_seconds": (None if decision_grid_seconds is None
                                   else float(decision_grid_seconds)),
         "entry_max_rest_seconds": float(entry_max_rest_seconds),
         "entry_max_rest_ticks": int(entry_max_rest_ticks),


         "parameters": dict((parameter_table or {}).get(
             f"{key}:{symbol}:{date}", (parameter_table or {}).get(f"{symbol}:{date}", {}))),
         "stop_gross_bps": (None if stop_gross_bps is None else float(stop_gross_bps)),
         "trailing_drawdown_gross_bps": (
             None if trailing_drawdown_gross_bps is None else float(trailing_drawdown_gross_bps)),
         "exit_limit_rest_seconds": (None if exit_limit_rest_seconds is None
                                     else float(exit_limit_rest_seconds)),
         "horizon_seconds": (None if horizon_seconds is None else float(horizon_seconds)),
         "exit_posted_at_entry": bool(exit_posted_at_entry),
         "exit_reprice_on_best_ask_change": bool(exit_reprice_on_best_ask_change),
         "exit_target_gross_bps": (None if exit_target_gross_bps is None else float(exit_target_gross_bps)),
         "exit_lower_follow_seconds": (None if exit_lower_follow_seconds is None else float(exit_lower_follow_seconds)),
         "exit_trailing_ticks": (None if exit_trailing_ticks is None else float(exit_trailing_ticks)),
         "exit_stop_spread_multiple": (None if exit_stop_spread_multiple is None else float(exit_stop_spread_multiple)),
         "exit_stop_min_ticks": (None if exit_stop_min_ticks is None else float(exit_stop_min_ticks)),
         "exit_follow_emergency_multiple": (None if exit_follow_emergency_multiple is None else float(exit_follow_emergency_multiple)),

         **exit_overrides.get(key, {}),
         "cancel_when_entry_signal_false": bool(
             (value.get("entry_lifecycle") or {}).get("mode")
             == "CANCEL_WHEN_ENTRY_SIGNAL_FALSE"),
         "reference_dates": list(reference_dates), "root": str(root)}
        for key, value in contracts.items()
        for date in dates
        for symbol in (members.get(key, {}).get(str(date), ())
                       if isinstance(members.get(key), Mapping) else members.get(key, ()))
    ]

    if portfolio is not None:
        from .portfolio import build
        return build(jobs, dates, output, dict(portfolio), workers=workers, frame_sink=frame_sink)




    grouped_jobs: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for job in jobs:
        grouped_jobs.setdefault((str(job["symbol"]), str(job["date"])), []).append(job)

    rows: list[dict[str, Any]] = []
    counts: list[dict[str, Any]] = []
    missing: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    group_runtime: list[dict[str, Any]] = []
    started = perf_counter()

    def collect_group(result: Mapping[str, Any]) -> None:
        for item in result.get("results") or []:
            _collect(item, rows, counts, missing, errors)
        if isinstance(result.get("runtime"), Mapping):
            group_runtime.append(dict(result["runtime"]))

    if workers <= 1:
        for group in grouped_jobs.values():


            if len(group) == 1:
                _collect(_one_partition(group[0]), rows, counts, missing, errors)
            else:
                collect_group(_one_symbol_day_group(group))
    else:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(_one_symbol_day_group, group)
                       for group in grouped_jobs.values()]
            for future in as_completed(futures):
                collect_group(future.result())
    elapsed = perf_counter() - started

    frame = pd.DataFrame(rows)



    frame = frame.reindex(columns=tuple(dict.fromkeys([*frame.columns, *_ledger_columns()])))
    if len(frame):
        frame = frame.sort_values(["contract_id", "symbol", "date", "entry_tick"]).reset_index(drop=True)
    frame.to_parquet(output, index=False)

    totals = pd.DataFrame(counts)
    legacy_state_exit = any(
        bool((value.get("legacy_program") or {}).get("exit", {}).get("conditions"))
        for value in contracts.values())
    manifest = {
        "schema": "framework_decision_ledger.v1",
        "created_at": now_utc(),
        "output": str(output),
        "dates": list(dates),
        "reference_dates": list(reference_dates),
        "contracts": sorted(contracts),
        "order_qty": float(order_qty), "order_notional_krw": order_notional_krw,
        "order_sizing_note": "Fix quantity using the price at posting. Use the same quantity for limit buys and sells. "
                             "Fractional quantities are allowed. Shared cash reservations and partial fills, Market-order quote depth is not yet represented.",
        "entry_execution": (
            "taker_ask1" if not limit_entry else
            "limit_bid1_cancel_when_entry_signal_false"
            if jobs and all(job["cancel_when_entry_signal_false"] for job in jobs) else
            "limit_bid1_hold_through"
            if not any(job["cancel_when_entry_signal_false"] for job in jobs) else
            "limit_bid1_mixed_lifecycle"),
        "decision_grid_seconds": (None if decision_grid_seconds is None
                                  else float(decision_grid_seconds)),
        "entry_max_rest_seconds": float(entry_max_rest_seconds),
        "entry_max_rest_ticks": int(entry_max_rest_ticks),
        "stop_gross_bps": (None if stop_gross_bps is None else float(stop_gross_bps)),
        "trailing_drawdown_gross_bps": (
            None if trailing_drawdown_gross_bps is None else float(trailing_drawdown_gross_bps)),
        "exit_limit_rest_seconds": (None if exit_limit_rest_seconds is None
                                    else float(exit_limit_rest_seconds)),
        "horizon_seconds": (None if horizon_seconds is None else float(horizon_seconds)),
        "exit_posted_at_entry": bool(exit_posted_at_entry),
        "exit_reprice_on_best_ask_change": bool(exit_reprice_on_best_ask_change),
        "exit_target_gross_bps": (None if exit_target_gross_bps is None else float(exit_target_gross_bps)),
        "exit_lower_follow_seconds": (None if exit_lower_follow_seconds is None else float(exit_lower_follow_seconds)),
        "exit_trailing_ticks": (None if exit_trailing_ticks is None else float(exit_trailing_ticks)),
        "exit_stop_spread_multiple": (None if exit_stop_spread_multiple is None else float(exit_stop_spread_multiple)),
        "exit_stop_min_ticks": (None if exit_stop_min_ticks is None else float(exit_stop_min_ticks)),
        "exit_follow_emergency_multiple": (None if exit_follow_emergency_multiple is None else float(exit_follow_emergency_multiple)),
        "exit_overrides": exit_overrides,
        "exit_execution": (
            "legacy_state_or_canonical_profile_first_trigger"
            if legacy_state_exit
            else ("exit_rule" if exit_rule else
                  ("limit_ask1" if limit_exit else "horizon_bid1"))),
        "exit_rule": dict(exit_rule) if exit_rule else None,
        "legacy_exit_overlay": {
            "enabled": legacy_state_exit,
            "rule": "legacy state exit and canonical default exit race by first trigger; canonical wins ties",
            "legacy_action": "BID1 market exit",
        },
        "legacy_programs": {
            key: dict(value["legacy_program"])
            for key, value in contracts.items() if value.get("legacy_program") is not None
        },
        "exit_crossings": bool(exit_crossings),
        "rows": int(len(frame)),
        "partitions": len(counts),
        "runtime": {
            "wall_seconds": elapsed,
            "execution_workers": int(workers),
            "contract_symbol_day_jobs": len(jobs),
            "symbol_day_groups": len(grouped_jobs),
            "raw_loads_avoided": len(jobs) - len(grouped_jobs),
            "group_load_seconds": sum(float(item.get("load_seconds") or 0.0)
                                      for item in group_runtime),
            "group_feature_seconds": sum(float(item.get("feature_seconds") or 0.0)
                                         for item in group_runtime),
            "group_execution_seconds": sum(float(item.get("execution_seconds") or 0.0)
                                           for item in group_runtime),
        },
        "totals": {k: int(totals[k].sum()) for k in
                   ("raw_signal_ticks", "signal_episodes", "blocked_signal_ticks",
                    "decisions", "filled", "censored", "unfilled")} if len(totals) else {},
        "by_partition": counts,

        "declared": {cid: agg for cid in sorted({str(c["contract_id"]) for c in counts})
                     if (agg := contract.aggregate_declared(
                         [c for c in counts if str(c["contract_id"]) == cid])) is not None},
        "missing": missing,
        "errors": errors,
        **catalog.provenance(),


        "feature_definitions": catalog.definition_ids(catalog.list_features()),
    }
    write_json(output.with_name(output.stem + "_manifest.json"), manifest)
    verify_invariants(frame, manifest)
    if frame_sink is not None:
        frame_sink(frame)
    return manifest


def _collect(result, rows, counts, missing, errors) -> None:
    rows.extend(result["rows"])
    if result.get("counts"):
        counts.append(result["counts"])
    if result.get("missing"):
        missing.append(result["missing"])
    if result.get("error"):
        errors.append(result["error"])


class InvariantViolation(AssertionError):
    pass


def verify_invariants(frame: pd.DataFrame, manifest: Mapping[str, Any]) -> None:
    
    problems: list[str] = []
    taker = manifest.get("entry_execution") == "taker_ask1"


    if len(frame) and "status" in frame:
        unknown = sorted(set(frame["status"].astype(str)) - set(STATUSES))
        if unknown:
            problems.append(f"unknown status is present: {unknown}. available options "
                            f"{sorted(STATUSES)}")


    parts = manifest.get("by_partition") or []
    totals = manifest.get("totals") or {}
    for key in ("decisions", "filled", "censored", "unfilled",
                "raw_signal_ticks", "signal_episodes", "blocked_signal_ticks"):
        if key not in totals:
            continue
        summed = sum(int(p.get(key, 0)) for p in parts)
        if int(totals[key]) != summed:
            problems.append(f"totals.{key} is {totals[key]} but the sum of splits is {summed} types")

    for part in parts:
        if part["decisions"] != part["filled"] + part["censored"] + part["unfilled"]:
            problems.append(f"{part['symbol']}/{part['date']}: decisions differs from the sum across states")
        if taker and part["unfilled"]:
            problems.append(f"{part['symbol']}/{part['date']}: taker although UNFILLED is present")

    if len(frame):
        observed = frame.groupby(["contract_id", "symbol", "date"]).size()
        declared = {(p["contract_id"], p["symbol"], p["date"]): p["decisions"]
                    for p in manifest.get("by_partition", [])}
        for key, size in observed.items():
            if declared.get(key) != int(size):
                problems.append(f"{key}: manifest decisions {declared.get(key)} != row count {size}")

        filled = frame.loc[frame["status"].eq(FILLED)]
        for key, group in filled.groupby(["contract_id", "symbol", "date"], sort=False):
            group = group.sort_values("entry_tick")
            if (group["entry_tick"].to_numpy()[1:] <= group["exit_tick"].to_numpy()[:-1]).any():
                problems.append(f"{key}: Filled intervals overlap")
    if problems:
        raise InvariantViolation("Ledger invariant violation " + str(len(problems)) + "items:\n  - "
                                 + "\n  - ".join(problems[:20]))
