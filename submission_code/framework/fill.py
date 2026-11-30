from __future__ import annotations

from typing import Any, Mapping
from dataclasses import dataclass

import numpy as np
from numba import njit


FILLED = "filled"
PRICE_CHANGED = "cancelled_price_moved"
TIMEOUT = "cancelled_timeout"
END_OF_DATA = "end_of_data"
SIGNAL_LOST = "cancelled_signal_lost"

_CODE_TO_NAME = {1: FILLED, 2: PRICE_CHANGED, 3: TIMEOUT, 4: END_OF_DATA,
                 5: SIGNAL_LOST}

DEFAULT_ORDER_QTY = 1.0
DEFAULT_QFRAC = 1.0
DEFAULT_UNEXPLAINED_FILL_FRACTION = 1.0
DEFAULT_MAX_TICKS = 100
DEFAULT_MAX_SECONDS = 10.0
CANCEL_ON_PRICE_CHANGE = False

BUY = -1
SELL = 1


@dataclass
class LimitOrder:
    
    side: int
    price: float
    quantity: int
    remaining: int
    ahead: float
    previous_depth: float
    post_tick: int
    deadline: float
    max_ticks: int
    unexplained: float = DEFAULT_UNEXPLAINED_FILL_FRACTION
    status: str = "OPEN"
    fill_credit: float = 0.0

    @classmethod
    def post(cls, arrays, tick, side, quantity, *, max_seconds=DEFAULT_MAX_SECONDS,
             max_ticks=DEFAULT_MAX_TICKS, qfrac=DEFAULT_QFRAC,
             unexplained=DEFAULT_UNEXPLAINED_FILL_FRACTION):
        if not np.isfinite(quantity) or quantity <= 0 or quantity != int(quantity):
            raise ValueError("Order quantity must be a positive integer")
        quantity = int(quantity)
        prefix = "bid" if side == BUY else "ask"
        price = float(arrays[f"{prefix}_price"][tick, 0])
        depth = max(0.0, float(arrays[f"{prefix}_qty"][tick, 0]))
        return cls(side, price, quantity, quantity, qfrac * depth, depth, tick,
                   float(arrays["time_s"][tick]) + max_seconds, max_ticks, unexplained)

    def advance(self, arrays, tick, *, active=True):
        if self.status != "OPEN" or tick <= self.post_tick:
            return 0.0
        if arrays["time_s"][tick] > self.deadline or tick - self.post_tick > self.max_ticks:
            self.status = TIMEOUT
            return 0.0
        prefix, volume, price = (("bid", "sell_volume", "sell_min_price") if self.side == BUY
                                  else ("ask", "buy_volume", "buy_max_price"))
        at_best = float(arrays[f"{prefix}_price"][tick, 0]) == self.price
        v, px = float(arrays[volume][tick]), float(arrays[price][tick])
        eligible = v if np.isfinite(v) and v > 0 and self.side * (px - self.price) >= 0 else 0.0
        if "trade_offsets" in arrays:
            eligible = _eligible_volume(tick, self.price, self.side,
                                        *_trade_arrays(arrays))
        consumption = eligible
        if at_best:
            depth = max(0.0, float(arrays[f"{prefix}_qty"][tick, 0]))
            consumption += self.unexplained * max(0.0, self.previous_depth - depth - eligible)
            self.previous_depth = depth
        used_ahead = min(self.ahead, consumption)
        self.ahead -= used_ahead

        self.fill_credit += max(0.0, consumption - used_ahead)
        executed = min(self.remaining, int(self.fill_credit))
        self.fill_credit -= executed
        self.remaining -= executed
        if self.remaining <= 1e-10:
            self.status = FILLED
        elif not active:
            self.status = SIGNAL_LOST
        elif arrays["time_s"][tick] >= self.deadline or tick - self.post_tick >= self.max_ticks:
            self.status = TIMEOUT
        elif tick == len(arrays["time_s"]) - 1:
            self.status = END_OF_DATA
        return executed


def market_fills(prices, available, quantity, *, max_notional=float("inf")):
    
    if (not np.isfinite(quantity) or quantity < 0 or quantity != int(quantity)
            or np.isnan(max_notional) or max_notional < 0):
        raise ValueError("Invalid market-order quantity or budget")
    remaining, budget = int(quantity), float(max_notional)
    executions = []
    for level, value in enumerate(prices):
        price, depth = float(value), float(available[level])
        if not np.isfinite([price, depth]).all() or price <= 0 or depth <= 0:
            continue
        qty = int(min(remaining, depth, budget / price))
        if qty <= 1e-10:
            continue
        executions.append((qty, price))
        available[level] -= qty
        remaining -= qty
        budget -= qty * price
        if remaining <= 1e-10 or budget <= 1e-8:
            break
    return executions, max(0, remaining)


@njit(cache=True)
def _eligible_volume(tick, posted_price, cross_sign, offsets, prices, volumes, sides):
    total = 0.0
    wanted = 1 if cross_sign == BUY else 2
    for k in range(offsets[tick], offsets[tick + 1]):
        if sides[k] == wanted and cross_sign * (prices[k] - posted_price) >= 0.0:
            if np.isfinite(volumes[k]) and volumes[k] > 0.0:
                total += volumes[k]
    return total


def _trade_arrays(data):
    keys = ("trade_offsets", "trade_prices", "trade_volumes", "trade_sides")
    if not any(key in data for key in keys):

        return (np.empty(0, dtype=np.int64), np.empty(0), np.empty(0),
                np.empty(0, dtype=np.int64))
    if not all(key in data for key in keys):
        raise ValueError("Some per-price trade arrays are missing")
    return tuple(np.ascontiguousarray(data[key], dtype=(np.int64 if i in (0, 3) else np.float64))
                 for i, key in enumerate(keys))


@njit(cache=True)
def _replay_one(own_px, own_depth, opp_v, opp_px, t_sec, post,
                cross_sign, order_qty, qfrac, unexplained, max_ticks, max_seconds, cancel,
                cancel_when_inactive, trade_offsets, trade_prices, trade_volumes, trade_sides):
    n = own_px.shape[0]
    post_price = own_px[post]
    ahead = qfrac * own_depth[post]
    remaining = ahead + order_qty
    prev_depth = own_depth[post]
    deadline = t_sec[post] + max_seconds
    end = min(n - 1, post + max_ticks)
    last = post
    status = 3
    fill = -1
    for j in range(post + 1, end + 1):
        if t_sec[j] > deadline:
            break
        last = j
        at_best = own_px[j] == post_price
        if (not at_best) and cancel > 0.5:
            status = 2
            break
        eligible = 0.0
        if opp_v[j] > 0.0 and cross_sign * (opp_px[j] - post_price) >= 0.0:
            eligible = opp_v[j]
        if len(trade_offsets):
            eligible = _eligible_volume(j, post_price, cross_sign, trade_offsets,
                                        trade_prices, trade_volumes, trade_sides)
        if at_best:
            depth = own_depth[j] if own_depth[j] > 0.0 else 0.0
            residual = depth - prev_depth + eligible
            depletion = -residual if residual < 0.0 else 0.0
            consumption = eligible + unexplained * depletion
            prev_depth = depth
        else:


            consumption = eligible
        remaining -= consumption
        if remaining <= 1e-12:
            status = 1
            fill = j
            break


        if cancel_when_inactive[j] <= 0.5:
            status = 5
            break
    if status == 3 and last >= n - 1:
        status = 4
    return status, last, fill, ahead, remaining


@njit(cache=True)
def _replay_batch(own_px, own_depth, opp_v, opp_px, t_sec, posts,
                  cross_sign, order_qty, qfrac, unexplained, max_ticks, max_seconds, cancel,
                  cancel_when_inactive, trade_offsets, trade_prices, trade_volumes, trade_sides):
    count = posts.shape[0]
    statuses = np.empty(count, dtype=np.int64)
    terminals = np.empty(count, dtype=np.int64)
    fills = np.empty(count, dtype=np.int64)
    aheads = np.empty(count, dtype=np.float64)
    remainings = np.empty(count, dtype=np.float64)
    for k in range(count):
        s, term, fill, ahead, remaining = _replay_one(
            own_px, own_depth, opp_v, opp_px, t_sec, posts[k],
            cross_sign, order_qty[k], qfrac, unexplained, max_ticks, max_seconds, cancel,
            cancel_when_inactive, trade_offsets, trade_prices, trade_volumes, trade_sides)
        statuses[k] = s
        terminals[k] = term
        fills[k] = fill
        aheads[k] = ahead
        remainings[k] = remaining
    return statuses, terminals, fills, aheads, remainings


def replay(
    own_price: np.ndarray, own_depth: np.ndarray,
    opposite_volume: np.ndarray, opposite_price: np.ndarray,
    time_s: np.ndarray, post_ticks: np.ndarray,
    *,
    cross_sign: int,
    order_qty: float | np.ndarray = DEFAULT_ORDER_QTY,
    qfrac: float = DEFAULT_QFRAC,
    unexplained_fill_fraction: float = DEFAULT_UNEXPLAINED_FILL_FRACTION,
    max_ticks: int = DEFAULT_MAX_TICKS,
    max_seconds: float = DEFAULT_MAX_SECONDS,
    cancel_on_price_change: bool = CANCEL_ON_PRICE_CHANGE,
    cancel_when_inactive: np.ndarray | None = None,
    with_queue_state: bool = False,
    trade_data: Mapping[str, np.ndarray] | None = None,
) -> tuple[np.ndarray, ...]:
    
    if cross_sign not in (BUY, SELL):
        raise ValueError("cross_sign is  -1(limit buy) or +1(limit sell)")
    if not 0.0 <= float(unexplained_fill_fraction) <= 1.0:
        raise ValueError("unexplained_fill_fraction is [0, 1]")
    arrays = [np.ascontiguousarray(np.asarray(a, dtype=np.float64))
              for a in (own_price, own_depth, opposite_volume, opposite_price, time_s)]
    n = len(arrays[0])
    if any(a.ndim != 1 or len(a) != n for a in arrays):
        raise ValueError("Queue arrays must be 1 dimensional and equal in length")


    arrays[2] = np.where(np.isfinite(arrays[2]), arrays[2], 0.0)
    arrays[3] = np.where(np.isfinite(arrays[3]), arrays[3], np.inf)
    if cancel_when_inactive is None:
        active = np.ones(n, dtype=np.float64)
    else:
        active = np.ascontiguousarray(np.asarray(cancel_when_inactive, dtype=np.float64))
        if active.ndim != 1 or len(active) != n:
            raise ValueError("cancel_when_inactive must have the same length as quote arrays")

        active = np.where(np.isfinite(active) & (active > 0.5), 1.0, 0.0)

    posts = np.ascontiguousarray(np.asarray(post_ticks, dtype=np.int64))
    quantities = np.asarray(order_qty, dtype=np.float64)
    if quantities.ndim == 0:
        quantities = np.full(len(posts), float(quantities), dtype=np.float64)
    if quantities.ndim != 1 or len(quantities) != len(posts):
        raise ValueError("order_qty must be a positive scalar or post_ticks an array of matching length")
    if not np.isfinite(quantities).all() or (quantities <= 0).any():
        raise ValueError("Order quantity must be finite and positive")
    quantities = np.ascontiguousarray(quantities)
    if not len(posts):
        empty = np.empty(0, dtype=np.int64)
        blank = np.empty(0, dtype=object)
        if with_queue_state:
            zero = np.empty(0, dtype=np.float64)
            return blank, empty, empty, zero, zero
        return blank, empty, empty
    if posts.min() < 0 or posts.max() >= n:
        raise IndexError("post_ticks is outside the array bounds")
    codes, terminals, fills, aheads, remainings = _replay_batch(
        *arrays, posts, float(cross_sign), quantities, float(qfrac),
        float(unexplained_fill_fraction), int(max_ticks), float(max_seconds),
        1.0 if cancel_on_price_change else 0.0, active, *_trade_arrays(trade_data or {}))
    names = np.array([_CODE_TO_NAME[int(c)] for c in codes], dtype=object)
    if with_queue_state:
        return names, terminals, fills, aheads, remainings
    return names, terminals, fills


def entry_fills(data: Mapping[str, np.ndarray], post_ticks: np.ndarray,
                **kwargs: Any) -> tuple[np.ndarray, ...]:
    
    missing = [k for k in ("sell_volume", "sell_min_price") if k not in data]
    if missing:
        raise ValueError(f"Limit-buy queue replay requires trade events. missing key: {missing}")
    return replay(np.asarray(data["bid_price"])[:, 0], np.asarray(data["bid_qty"])[:, 0],
                  data["sell_volume"], data["sell_min_price"], data["time_s"],
                  post_ticks, cross_sign=BUY, trade_data=data, **kwargs)


def exit_fills(data: Mapping[str, np.ndarray], post_ticks: np.ndarray,
               **kwargs: Any) -> tuple[np.ndarray, ...]:
    
    missing = [k for k in ("buy_volume", "buy_max_price") if k not in data]
    if missing:
        raise ValueError(f"Limit-sell queue replay requires trade events. missing key: {missing}")
    return replay(np.asarray(data["ask_price"])[:, 0], np.asarray(data["ask_qty"])[:, 0],
                  data["buy_volume"], data["buy_max_price"], data["time_s"],
                  post_ticks, cross_sign=SELL, trade_data=data, **kwargs)


@njit(cache=True)
def _replay_repriced_exit(ask_price, ask_depth, buy_volume, buy_max_price, time_s, bid_price,
                          post, hard_stop_price, order_qty, qfrac, unexplained, max_seconds,
                          trade_offsets, trade_prices, trade_volumes, trade_sides):
    
    n = len(ask_price)
    posted_price = ask_price[post]
    remaining = qfrac * ask_depth[post] + order_qty
    previous_depth = ask_depth[post]
    deadline = time_s[post] + max_seconds
    last = post
    reposts = 0
    for j in range(post + 1, n):
        if time_s[j] > deadline:
            break
        last = j
        if bid_price[j] <= hard_stop_price:
            return 5, j, -1, posted_price, reposts
        if ask_price[j] != posted_price:
            posted_price = ask_price[j]
            remaining = qfrac * ask_depth[j] + order_qty
            previous_depth = ask_depth[j]
            reposts += 1
            continue
        eligible = buy_volume[j] if buy_max_price[j] >= posted_price else 0.0
        if len(trade_offsets):
            eligible = _eligible_volume(j, posted_price, SELL, trade_offsets,
                                        trade_prices, trade_volumes, trade_sides)
        depth = ask_depth[j] if ask_depth[j] > 0.0 else 0.0
        residual = depth - previous_depth + eligible
        depletion = -residual if residual < 0.0 else 0.0
        remaining -= eligible + unexplained * depletion
        previous_depth = depth
        if remaining <= 1e-12:
            return 1, j, j, posted_price, reposts
    if last >= n - 1:
        return 4, last, -1, posted_price, reposts
    return 3, last, -1, posted_price, reposts


def repriced_trailing_exit(data: Mapping[str, np.ndarray], post_tick: int, *,
                           hard_stop_price: float,
                           order_qty: float = DEFAULT_ORDER_QTY,
                           qfrac: float = DEFAULT_QFRAC,
                           unexplained_fill_fraction: float = DEFAULT_UNEXPLAINED_FILL_FRACTION,
                           max_seconds: float = DEFAULT_MAX_SECONDS
                           ) -> tuple[str, int, int, float, int]:
    
    missing = [key for key in ("buy_volume", "buy_max_price") if key not in data]
    if missing:
        raise ValueError(f"Trailing-exit queue replay requires trade events. missing key: {missing}")
    if not 0.0 <= float(unexplained_fill_fraction) <= 1.0:
        raise ValueError("unexplained_fill_fraction is [0, 1]")
    ask_price = np.ascontiguousarray(np.asarray(data["ask_price"], dtype=np.float64)[:, 0])
    ask_depth = np.ascontiguousarray(np.asarray(data["ask_qty"], dtype=np.float64)[:, 0])
    buy_volume = np.ascontiguousarray(np.where(
        np.isfinite(data["buy_volume"]), data["buy_volume"], 0.0), dtype=np.float64)
    buy_max_price = np.ascontiguousarray(np.where(
        np.isfinite(data["buy_max_price"]), data["buy_max_price"], -np.inf), dtype=np.float64)
    time_s = np.ascontiguousarray(np.asarray(data["time_s"], dtype=np.float64))
    bid_price = np.ascontiguousarray(np.asarray(data["bid_price"], dtype=np.float64)[:, 0])
    code, terminal, filled_at, price, reposts = _replay_repriced_exit(
        ask_price, ask_depth, buy_volume, buy_max_price, time_s, bid_price, int(post_tick),
        float(hard_stop_price), float(order_qty), float(qfrac),
        float(unexplained_fill_fraction), float(max_seconds), *_trade_arrays(data))
    status = {1: FILLED, 3: TIMEOUT, 4: END_OF_DATA, 5: "hard_stop"}[int(code)]
    return status, int(terminal), int(filled_at), float(price), int(reposts)
