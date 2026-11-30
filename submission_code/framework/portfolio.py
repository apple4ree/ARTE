from __future__ import annotations

from collections import Counter, OrderedDict
from concurrent.futures import ProcessPoolExecutor, as_completed
import multiprocessing as mp
import os
import shutil
from time import perf_counter
from datetime import datetime
import heapq
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import numpy as np
import pandas as pd
from numba import njit

from . import catalog, fill
from .config import FEE_BPS, now_utc, sha256_json, write_json



SHARPE_MIN_OBSERVATIONS = 2


class EquityCurve:
    
    def __init__(self):
        self.blocks = []
        self.size = 0

    def buffer(self, date):
        if not self.blocks or self.blocks[-1][0] != date or self.blocks[-1][2] == len(self.blocks[-1][1]):
            self.blocks.append([date, np.empty((65536, 5), dtype=np.float64), 0])
        _, values, used = self.blocks[-1]
        return values[used:]

    def advance(self, count):
        self.blocks[-1][2] += count
        self.size += count

    def append(self, row):
        self.write(row["date"], row["time"], row["cash_krw"], row["reserved_krw"],
                   row["available_krw"], row["equity_krw"])

    def write(self, date, time, cash, reserved, available, equity):
        out = self.buffer(date)
        out[0] = (time, cash, reserved, available, equity)
        self.advance(1)

    def __len__(self):
        return self.size

    def __iter__(self):
        for date, values, used in self.blocks:
            for t, cash, reserved, available, equity in values[:used]:
                yield {"date": date, "time": t, "cash_krw": cash, "reserved_krw": reserved,
                       "available_krw": available, "equity_krw": equity}

    def equities(self):
        return np.concatenate([values[:used, 4] for _, values, used in self.blocks]) if self.size else np.empty(0)

    def frame(self):
        columns = ["time", "cash_krw", "reserved_krw", "available_krw", "equity_krw"]
        values = np.concatenate([a[:used] for _, a, used in self.blocks]) if self.size else np.empty((0, 5))
        frame = pd.DataFrame(values, columns=columns)
        frame.insert(0, "date", np.concatenate([np.repeat(date, used) for date, _, used in self.blocks]) if self.size else [])
        return frame


def tick_size_won(bid_levels, ask_levels):
    
    return float(catalog.tick_size_won_arrays(np.asarray(bid_levels, float)[None, :],
                                              np.asarray(ask_levels, float)[None, :])[0])


def grid_up(price, bid_levels, ask_levels):
    
    tick = tick_size_won(bid_levels, ask_levels)
    if not np.isfinite(tick):
        return float(price)
    return float(np.ceil(price / tick - 1e-9) * tick)


@njit(cache=True)
def _duplicate_ordinals(clock, offsets):
    ranks = np.zeros(len(clock), dtype=np.int32)
    for k in range(len(offsets) - 1):
        for i in range(offsets[k] + 1, offsets[k + 1]):
            if clock[i] == clock[i - 1]:
                ranks[i] = ranks[i - 1] + 1
    return ranks


_TIMELINES = OrderedDict()


def _quote_timeline(date, prepared):
    symbols = sorted(prepared)
    key = (date, tuple((s, id(prepared[s]["arrays"]["time_s"])) for s in symbols))
    if key in _TIMELINES:
        _TIMELINES.move_to_end(key)
        return _TIMELINES[key]
    base = (datetime.strptime(date, "%Y%m%d") - datetime(1970, 1, 1)).days * 86400.0
    arrays = [prepared[s]["arrays"] for s in symbols]
    lengths = [len(a["time_s"]) for a in arrays]
    offsets = np.r_[0, np.cumsum(lengths)]
    clock = np.concatenate([base + a["time_s"] for a in arrays]) if arrays else np.empty(0)
    ids = np.repeat(np.arange(len(symbols), dtype=np.int32), lengths)
    ticks = np.concatenate([np.arange(n, dtype=np.int32) for n in lengths]) if arrays else np.empty(0, np.int32)
    ranks = _duplicate_ordinals(clock, offsets)
    order = np.lexsort((ids, ranks, clock))
    clock, ranks = clock[order], ranks[order]
    starts = np.r_[0, np.flatnonzero((clock[1:] != clock[:-1]) | (ranks[1:] != ranks[:-1])) + 1, len(clock)] if len(clock) else np.array([0])
    bids = np.concatenate([a["bid_price"][:, 0] for a in arrays])[order] if arrays else np.empty(0)

    asks = np.concatenate([a["ask_price"][:, 0] for a in arrays])[order] if arrays else np.empty(0)
    value = (symbols, order, starts, clock[starts[:-1]], ids[order], ticks[order], bids, asks, arrays)
    _TIMELINES[key] = value
    while len(_TIMELINES) > 2:
        _TIMELINES.popitem(last=False)
    return value




GATE_INACTIVE = 0
GATE_ALWAYS = 1
GATE_HOLDING = 2


@njit(cache=True)
def _advance_quotes(cursor, starts, clock, ids, bids, asks, signals, active, held, quantities,
                    last_bid, cash, reserved, deadline, curve, event_quotes,
                    gate, peak, entry_price, stop_gross, trail_bps, trail_won, hold_deadline,
                    last_index):
    
    written = 0
    now = 0.0
    while cursor < len(clock):
        now = clock[cursor]
        if deadline < now:
            return cursor, 0, 0, written, deadline, 0
        start, stop = starts[cursor], starts[cursor + 1]
        relevant = deadline == now
        count = 0
        for i in range(start, stop):
            sid = ids[i]
            last_bid[sid] = bids[i]

            last_index[sid] = i
            hit = signals[i]
            if active[sid]:
                kind = gate[sid]
                if kind == GATE_ALWAYS:
                    hit = True
                elif kind == GATE_HOLDING:
                    ask = asks[i]
                    if ask > peak[sid]:
                        peak[sid] = ask

                    if trail_won[sid] > 0.0:
                        fired = ask <= peak[sid] - trail_won[sid] + 1e-9
                    else:
                        fired = (ask / peak[sid] - 1.0) * 10000.0 <= trail_bps[sid]
                    if fired or now >= hold_deadline[sid]:
                        hit = True
                    elif stop_gross[sid] < 0.0 and (
                            (bids[i] / entry_price[sid] - 1.0) * 10000.0 <= stop_gross[sid]):
                        hit = True
                else:
                    hit = True
            if hit:
                relevant = True
                event_quotes[count] = i
                count += 1
        cursor += 1
        if relevant:
            return cursor, 0, count, written, now, 0
        value = 0.0
        for j in range(len(held)):
            value += quantities[j] * last_bid[held[j]]
        curve[written, 0] = now
        curve[written, 1] = cash
        curve[written, 2] = reserved
        curve[written, 3] = cash - reserved
        curve[written, 4] = cash + value
        written += 1
        if written == len(curve):
            return cursor, 0, 0, written, now, 1
    return cursor, 0, 0, written, now, 2


class CashAccount:
    def __init__(self, initial_cash=10_000_000.0):
        if not np.isfinite(initial_cash) or initial_cash <= 0:
            raise ValueError("Initial cash must be finite and positive")
        self.cash = float(initial_cash)
        self.reservations: dict[int, float] = {}
        self._reserved = sum(self.reservations.values())

    @property
    def reserved(self):

        if self._reserved is None:
            self._reserved = sum(self.reservations.values())
        return self._reserved

    @property
    def available(self):
        return self.cash - self.reserved

    def reserve(self, order_id, value):
        if order_id in self.reservations or not np.isfinite(value) or value <= 0:
            raise ValueError("Invalid reservation order or amount")
        if value > self.available + 1e-8:
            return False
        self.reservations[order_id] = value
        self._reserved = None
        return True

    def spend(self, order_id, value):
        if value < 0 or value > self.reservations[order_id] + 1e-8:
            raise ValueError("Fill value exceeds the reserved amount")
        self.reservations[order_id] = max(0.0, self.reservations[order_id] - value)
        self._reserved = None
        self.cash -= value
        if self.available < -1e-7:
            raise ValueError("Shared cash became negative")

    def release(self, order_id):
        self._reserved = None
        return self.reservations.pop(order_id, 0.0)


class Replay:
    def __init__(self, contract_id, settings):
        self.contract_id = contract_id
        self.settings = settings
        self.initial = float(settings.get("initial_cash_krw", 10_000_000))
        self.account = CashAccount(self.initial)
        self.fraction = settings.get("equity_fraction")
        self.notional = float(settings.get("notional_krw", 1_000_000))
        if not np.isfinite(self.notional) or self.notional <= 0:
            raise ValueError("Fixed order notional must be positive")
        if self.fraction is not None and (not np.isfinite(self.fraction) or not 0 < self.fraction <= 1):
            raise ValueError("Compounding fraction 0 greater than 1 and at most")
        self.fee = float(settings.get("fee_bps", FEE_BPS)) / 10000


        self.fee_by_symbol = {str(k): float(v) / 10000
                              for k, v in (settings.get("fee_bps_by_symbol") or {}).items()}
        if not np.isfinite(self.fee) or self.fee < 0:
            raise ValueError("Costs must be finite and 0 at least this value")

        self.max_open_orders = settings.get("max_open_orders")
        if self.max_open_orders is not None:
            self.max_open_orders = int(self.max_open_orders)
            if self.max_open_orders < 1:
                raise ValueError("Concurrent-order limit must be at least 1")

        guard = settings.get("close_guard")
        self.close_guard = None
        if guard is not None:
            self.close_guard = {key: float(guard[key]) for key in ("entry_cutoff_s", "flatten_start_s", "flatten_market_s")}
            g = self.close_guard
            if not all(np.isfinite(v) for v in g.values()) or not (
                    g["entry_cutoff_s"] <= g["flatten_start_s"] <= g["flatten_market_s"]):
                raise ValueError("Closing times must follow entry cutoff ≤ liquidation start ≤ then market liquidation")
        self.follow_cap = None
        self.books = {}
        self.positions = {}

        self.skipped_slots_full = {}
        self.position_revision = 0
        self.rows, self.orders, self.curve, self.daily = [], [], EquityCurve(), []
        self.timers = []
        self.serial = 0
        self.now = 0.0
        self.date = ""
        self.closed_at = {}
        self.max_positions = 0
        self.max_reserved = 0.0

    def equity(self):
        return self.account.cash + sum(self.open_qty(s) * self.books[symbol]["bid"]
            for symbol, s in self.positions.items())

    @staticmethod
    def open_qty(state):
        return max(0, state["row"]["executed_quantity"] - state["row"]["sold_quantity"])

    def mark(self):

        cash = self.account.cash
        reserved = self.account.reserved
        open_positions = 0


        held = 0
        for symbol, state in self.positions.items():
            quantity = self.open_qty(state)
            held = held + quantity * self.books[symbol]["bid"]
            if quantity > 1e-10:
                open_positions += 1
        self.curve.write(self.date, self.now, cash, reserved, cash - reserved, cash + held)
        self.max_positions = max(self.max_positions, open_positions)
        self.max_reserved = max(self.max_reserved, reserved)

    def log(self, state, event, *, quantity=0, price=None, side="BUY"):
        self.orders.append({"contract_id": self.contract_id, "order_id": state["row"]["order_id"],
            "symbol": state["row"]["symbol"], "date": self.date, "time": self.now,
            "event": event, "side": side, "quantity": quantity, "price": price,
            "cash_krw": self.account.cash, "reserved_krw": self.account.reserved,
            "available_krw": self.account.available})
        self.mark()

    def timer(self, when, symbol, kind, token):
        self.serial += 1
        heapq.heappush(self.timers, (when, self.serial, symbol, kind, token))

    def cancel_buy(self, symbol, reason):
        state = self.positions[symbol]
        remaining = state["buy"].remaining if state["buy"] else 0
        self.account.release(state["row"]["order_id"])
        state["buy"] = None
        state["row"]["entry_order_terminal_status"] = reason
        self.log(state, reason, quantity=remaining)
        if state["row"]["executed_quantity"] <= 1e-10:
            self.positions.pop(symbol)
            self.position_revision += 1
        elif (state["job"].get("exit_posted_at_entry") and state["sell"] is None
              and not state["market_exit"] and not state.get("following") and self.open_qty(state) > 0):
            target = state["job"].get("exit_target_gross_bps")
            if target is None:

                state["row"]["exit_reason"] = "ask1_at_fill_queue"
                self.post_exit(symbol)
            else:

                book = self.books[symbol]
                raw = state["row"]["entry_price"] * (1.0 + float(target) / 10000.0)
                price = grid_up(raw, book["arrays"]["bid_price"][book["tick"]], book["arrays"]["ask_price"][book["tick"]])
                state["row"]["exit_reason"] = "target_limit_queue"
                self.post_exit(symbol, price=price)

    def buy(self, symbol, qty, price):
        if not np.isfinite(qty) or qty <= 0 or qty != int(qty):
            raise ValueError("Buy-fill quantity must be a positive integer")
        qty = int(qty)
        state = self.positions[symbol]
        row = state["row"]
        value = qty * price
        fee = self.fee_for(symbol)
        self.account.spend(row["order_id"], value * (1 + fee))
        row["executed_quantity"] += qty
        self.position_revision += 1
        row["entry_value_krw"] += value
        row["cost_krw"] += value * fee
        row["entry_price"] = row["entry_value_krw"] / row["executed_quantity"]
        if row["fill_tick"] < 0:
            row["fill_tick"] = self.books[symbol]["tick"]
            row["fill_time"] = self.now
            row["fill_date"] = self.date
            state["peak"] = self.books[symbol]["ask"]
            self._set_exit_levels(symbol, state, price)
            state["hold_deadline"] = self.now + float(state["job"].get("horizon_seconds") or 900)
            self.timer(state["hold_deadline"], symbol, "hold", row)
        self.log(state, "BUY_FILL", quantity=qty, price=price)

    def sell(self, symbol, qty, price):
        if not np.isfinite(qty) or qty <= 0 or qty != int(qty):
            raise ValueError("Sell-fill quantity must be a positive integer")
        qty = int(qty)
        state = self.positions[symbol]
        row = state["row"]
        if qty > self.open_qty(state) + 1e-8:
            raise ValueError("Sell quantity exceeds held quantity")
        row["sold_quantity"] += qty
        self.position_revision += 1
        row["exit_value_krw"] += qty * price
        self.account.cash += qty * price
        self.log(state, "SELL_FILL", quantity=qty, price=price, side="SELL")
        if self.open_qty(state) <= 1e-10:
            row["status"] = "FILLED"
            row["exit_tick"] = self.books[symbol]["tick"]
            row["exit_time"] = self.now
            row["exit_date"] = self.date
            row["exit_price"] = row["exit_value_krw"] / row["sold_quantity"]
            row["net_pnl_krw"] = row["exit_value_krw"] - row["entry_value_krw"] - row["cost_krw"]
            row["gross_bps"] = (row["exit_value_krw"] / row["entry_value_krw"] - 1) * 10000
            fee = self.fee_for(symbol)
            row["net_bps"] = row["gross_bps"] - fee * 10000
            row["holding_seconds"] = self.now - row["fill_time"]
            row["partial_entry"] = row["executed_quantity"] < row["order_qty"] - 1e-8

            if row["fill_date"] == self.date:
                from . import outcome
                a = self.books[symbol]["arrays"]
                result = outcome.path_outcome(a, row["fill_tick"], entry_price=row["entry_price"],
                    exit_price=row["exit_price"], exit_tick=row["exit_tick"], fee_bps=fee * 10000)
                if result:
                    for key in ("diagnostic_cohort", "max_favorable_gross_bps",
                                "max_adverse_gross_bps", "early_max_net_bps"):
                        row[key] = result[key]
                    row["cohort"] = outcome.cohort(endpoint_net=row["net_bps"],
                        early_max_net=result["early_max_net_bps"],
                        max_gross=result["max_favorable_gross_bps"], fee_bps=fee * 10000)
                f, x = row["fill_tick"], row["exit_tick"]
                bp, bf, bx = a["bid_price"][row["entry_tick"], 0], a["bid_price"][f, 0], a["bid_price"][x, 0]
                af, ax = a["ask_price"][f, 0], a["ask_price"][x, 0]
                if min(bp, bf, bx, af, ax) > 0:
                    row.update(fill_slippage_bps=(bf / bp - 1) * 10000,
                        bid_move_bps=(bx / bf - 1) * 10000, ask_move_bps=(ax / af - 1) * 10000,
                        entry_spread_bps=(af / bf - 1) * 10000, exit_spread_bps=(ax / bx - 1) * 10000)
            self.closed_at[symbol] = (self.date, self.books[symbol]["tick"])
            self.positions.pop(symbol)
            self.position_revision += 1

    def market_exit(self, symbol, reason):
        state = self.positions.get(symbol)
        if not state:
            return
        if state["buy"] is not None:
            self.cancel_buy(symbol, "CANCEL_FOR_EXIT")
        state = self.positions.get(symbol)
        if not state:
            return
        if state["sell"] is not None:
            self.log(state, "CANCEL_EXIT", quantity=state["sell"].remaining, side="SELL")
        state["sell"] = None
        state["market_exit"] = True
        state["row"]["exit_reason"] = reason
        book = self.books[symbol]
        if book["bid_available"] is None:
            book["bid_available"] = book["arrays"]["bid_qty"][book["tick"]].astype(float).copy()
        fills, remaining = fill.market_fills(book["arrays"]["bid_price"][book["tick"]],
                                             book["bid_available"], self.open_qty(state))
        for qty, price in fills:
            self.sell(symbol, qty, price)
        if remaining > 1e-10:
            self.log(state, "MARKET_REMAINDER", quantity=remaining, side="SELL")

    def _set_exit_levels(self, symbol, state, price):
        
        job, book = state["job"], self.books[symbol]
        ticks, multiple = job.get("exit_trailing_ticks"), job.get("exit_stop_spread_multiple")
        if not ticks and not multiple:
            return
        arrays, tick = book["arrays"], book["tick"]
        tick_won = tick_size_won(arrays["bid_price"][tick], arrays["ask_price"][tick])
        if ticks and np.isfinite(tick_won):
            state["trailing_won"] = float(ticks) * tick_won
        if multiple:
            spread_bps = (book["ask"] / book["bid"] - 1) * 10000 if book["bid"] > 0 else 0.0
            floor_bps = (float(job.get("exit_stop_min_ticks") or 0.0) * tick_won / float(price) * 10000
                         if np.isfinite(tick_won) else 0.0)
            state["stop_bps"] = -max(float(multiple) * spread_bps, floor_bps)

    def fee_for(self, symbol):
        
        return self.fee_by_symbol.get(symbol, self.fee)

    @staticmethod
    def stop_level(state):
        
        return state.get("stop_bps", state["job"].get("stop_gross_bps"))

    def follow_emergency(self, symbol):
        
        state = self.positions.get(symbol)
        if not state or not state.get("following") or state["market_exit"] or self.open_qty(state) <= 1e-10:
            return False
        stop, multiple = self.stop_level(state), state["job"].get("exit_follow_emergency_multiple")
        if stop is None or not multiple:
            return False
        if (self.books[symbol]["bid"] / state["row"]["entry_price"] - 1) * 10000 <= float(multiple) * float(stop):
            self.market_exit(symbol, f'{state["follow_base"]}_follow_emergency_bid_depth')
            return True
        return False

    def lower_exit(self, symbol, reason):
        
        state = self.positions.get(symbol)
        if not state or state.get("following"):
            return
        follow = state["job"].get("exit_lower_follow_seconds")
        if not follow or state["market_exit"]:
            self.market_exit(symbol, reason)
            return
        state["following"] = True
        state["follow_base"] = reason.removesuffix("_bid_depth")
        if state["buy"] is not None:
            self.cancel_buy(symbol, "CANCEL_FOR_EXIT")
            state = self.positions.get(symbol)
            if not state:
                return
        if self.open_qty(state) <= 1e-10:
            return
        state["row"]["exit_reason"] = f'{state["follow_base"]}_ask1_follow'
        deadline = self.now + float(follow)

        state["exit_deadline"] = deadline if self.follow_cap is None else min(deadline, self.follow_cap)
        self.post_exit(symbol, reprice=True)

    def session_flatten(self, market, base):
        
        if not market:
            self.follow_cap = base + self.close_guard["flatten_market_s"]
        for symbol in list(self.positions):
            state = self.positions.get(symbol)
            if state is None or symbol not in self.books:
                continue
            if state["buy"] is not None:
                self.cancel_buy(symbol, "SESSION_FLATTEN")
            if symbol not in self.positions:
                continue
            if market:
                self.market_exit(symbol, "session_flatten_market_bid_depth")
            else:
                self.lower_exit(symbol, "session_flatten_bid_depth")

    def limit_timeout(self, symbol):
        
        state = self.positions.get(symbol)
        if not state:
            return
        if state.get("following"):
            self.market_exit(symbol, f'{state["follow_base"]}_follow_timeout_bid_depth')
        else:
            self.lower_exit(symbol, "exit_limit_timeout")

    def post_exit(self, symbol, *, reprice=False, price=None):
        state = self.positions[symbol]
        if state["buy"] is not None:
            self.cancel_buy(symbol, "CANCEL_FOR_EXIT")
        book, job = self.books[symbol], state["job"]
        if not reprice:
            state["exit_deadline"] = min(state["hold_deadline"], self.now + float(job.get("exit_limit_rest_seconds") or 60))
        if state["sell"] is not None:
            self.log(state, "REPRICE_CANCEL", quantity=state["sell"].remaining, side="SELL")
        if price is None:
            order = fill.LimitOrder.post(book["arrays"], book["tick"], fill.SELL, self.open_qty(state),
                max_seconds=max(0.0, state["exit_deadline"] - self.now), max_ticks=2**31-1)
        else:

            tick = book["tick"]
            levels = book["arrays"]["ask_price"][tick]
            at = np.flatnonzero(levels == float(price))
            depth = float(book["arrays"]["ask_qty"][tick, at[0]]) if len(at) else 0.0
            quantity = self.open_qty(state)
            order = fill.LimitOrder(fill.SELL, float(price), quantity, quantity, fill.DEFAULT_QFRAC * depth,
                                    depth, tick, self.now + max(0.0, state["exit_deadline"] - self.now), 2**31-1)
        state["sell"] = order
        self.timer(state["exit_deadline"], symbol, "sell", order)
        self.log(state, "POST_EXIT", quantity=order.quantity, price=order.price, side="SELL")

    def priority_score(self, prepared, tick):
        
        job = prepared["job"]
        names = (((job.get("contract") or {}).get("entry_program") or {}).get("priority_features")
                 or catalog.DEFAULT_PRIORITY_FEATURES)
        parts = []
        for name in names:
            values = (prepared.get("features") or {}).get(name)
            stats = catalog.DEFAULT_PROFILE.stats.get(name)
            if values is None or stats is None:
                continue
            x = float(values[tick])
            if not np.isfinite(x):
                continue
            span = stats.p99 - stats.p1
            parts.append(min(1.0, max(0.0, (x - stats.p1) / span)) if span > 0 else 0.0)
        return float(np.mean(parts)) if parts else 0.0

    def slots_full(self, priority):
        
        if priority is None or self.max_open_orders is None:
            return False
        if len(self.positions) < self.max_open_orders:
            return False
        for state in self.positions.values():
            if state["buy"] is None or state["row"]["executed_quantity"] > 1e-10:
                continue
            score = state["row"].get("priority_score")
            if score is not None and score < priority:
                return False
        return True

    def post_entry(self, symbol, prepared, priority=None):
        book, job = self.books[symbol], prepared["job"]
        tick = book["tick"]
        equity = self.equity()
        target = equity * self.fraction if self.fraction is not None else self.notional
        price = book["bid"] if job["limit_entry"] else book["ask"]
        quantity = max(0, int(target / price))




        if quantity > 0 and self.slots_full(priority):
            key = (symbol, self.date)
            self.skipped_slots_full[key] = self.skipped_slots_full.get(key, 0) + 1
            return
        row = {"contract_id": self.contract_id, "symbol": symbol, "date": self.date,
            "order_id": len(self.rows), "decision_index": len(self.rows), "episode_index": 0,
            "entry_tick": tick, "entry_time": self.now, "fill_tick": -1, "exit_tick": -1,
            "status": "UNFILLED", "order_qty": quantity, "executed_quantity": 0,
            "sold_quantity": 0, "notional_krw": target, "entry_value_krw": 0.0,
            "exit_value_krw": 0.0, "cost_krw": 0.0, "net_pnl_krw": 0.0,
            "entry_price": None, "net_bps": None, "gross_bps": None,
            "cohort": None, "diagnostic_cohort": None,
            "equity_at_post_krw": equity, "prior_reference_date": prepared.get("reference_date"),
            "entry_order_terminal_status": "OPEN"}
        row.update(prepared.get("day_profile") or {})
        if "_entry_features" not in prepared:
            prepared["_entry_features"] = tuple({**prepared.get("features", {}),
                                                  **prepared.get("thresholds", {})}.items())
        for name, values in prepared["_entry_features"]:
            row[name] = float(values[tick])
        if "tick_size_bps" in prepared:
            row["tick_size_bps"] = float(prepared["tick_size_bps"][tick])
        row["priority_score"] = priority
        self.rows.append(row)
        state = {"row": row}


        if quantity == 0:
            row["entry_order_terminal_status"] = "REJECTED_BELOW_ONE_SHARE"
            self.log(state, "REJECTED_BELOW_ONE_SHARE", price=price)
            return
        if (priority is not None and self.max_open_orders is not None
                and len(self.positions) >= self.max_open_orders):

            weakest = None
            for other, other_state in self.positions.items():
                if other_state["buy"] is None or other_state["row"]["executed_quantity"] > 1e-10:
                    continue
                other_score = other_state["row"].get("priority_score")
                if other_score is None or other_score >= priority:
                    continue
                if weakest is None or other_score < weakest[0]:
                    weakest = (other_score, other)
            if weakest is None:
                row["entry_order_terminal_status"] = "REJECTED_SLOTS_FULL"
                self.log(state, "REJECTED_SLOTS_FULL", price=price)
                return
            self.cancel_buy(weakest[1], "REPLACED_BY_STRONGER")
        if quantity == 0:
            row["entry_order_terminal_status"] = "REJECTED_BELOW_ONE_SHARE"
            self.log(state, "REJECTED_BELOW_ONE_SHARE", price=price)
            return

        budget = quantity * price if job["limit_entry"] else target
        if not self.account.reserve(row["order_id"], budget * (1 + self.fee_for(symbol))):
            row["entry_order_terminal_status"] = "REJECTED_INSUFFICIENT_CASH"
            self.log(state, "REJECTED_INSUFFICIENT_CASH", quantity=quantity, price=price)
            return
        state.update(job=job, buy=None, sell=None, market_exit=False,
                     hold_deadline=float("inf"), peak=book["ask"], prepared=prepared)
        self.positions[symbol] = state
        self.position_revision += 1
        self.log(state, "RESERVE", quantity=quantity, price=price)
        if job["limit_entry"]:
            order = fill.LimitOrder.post(book["arrays"], tick, fill.BUY, quantity,
                max_seconds=float(job["entry_max_rest_seconds"]), max_ticks=int(job["entry_max_rest_ticks"]))
            state["buy"] = order
            self.timer(self.now + float(job["entry_max_rest_seconds"]), symbol, "buy", order)
            self.log(state, "POST_ENTRY", quantity=quantity, price=price)
        else:
            if book["ask_available"] is None:
                book["ask_available"] = book["arrays"]["ask_qty"][tick].astype(float).copy()
            executions, _ = fill.market_fills(book["arrays"]["ask_price"][tick],
                                              book["ask_available"], quantity, max_notional=target)
            for qty, px in executions:
                self.buy(symbol, qty, px)
            self.cancel_buy(symbol, "MARKET_IOC_END")

    def check_exit(self, symbol):
        state = self.positions.get(symbol)
        if not state or self.open_qty(state) <= 1e-10 or state["market_exit"]:
            return
        row, job, book = state["row"], state["job"], self.books[symbol]
        if state.get("following"):
            self.follow_emergency(symbol)
            return
        gross = (book["bid"] / row["entry_price"] - 1) * 10000
        stop = self.stop_level(state)
        if stop is not None and gross <= stop:
            self.lower_exit(symbol, "stop_bid_depth")
            return
        if self.now >= state["hold_deadline"]:
            self.lower_exit(symbol, "horizon_bid_depth")
            return
        prepared = state["prepared"]
        if row["fill_date"] == self.date:
            if prepared.get("legacy_program"):
                from . import legacy
                if legacy.first_exit_trigger(book["arrays"], prepared["legacy_program"], row["fill_tick"], book["tick"]) is not None:
                    self.market_exit(symbol, "legacy_state_bid_depth")
                    return
            if job.get("exit_rule"):
                from . import exits
                _, _, reason = exits.apply(book["arrays"]["bid_price"][:, 0], row["fill_tick"],
                    book["tick"], row["entry_price"], job["exit_rule"], features=prepared["features"])
                if reason != exits.REASON_CAP:
                    self.market_exit(symbol, reason)
                    return
        state["peak"] = max(state["peak"], book["ask"])
        trailing = job.get("trailing_drawdown_gross_bps")
        trailing_won = state.get("trailing_won")
        if trailing_won is not None:
            fired = book["ask"] <= state["peak"] - trailing_won + 1e-9
        else:
            fired = trailing is not None and (book["ask"] / state["peak"] - 1) * 10000 <= trailing
        if state["sell"] is None and fired:
            if job["limit_exit"]:
                row["exit_reason"] = "trailing_ask_queue"
                self.post_exit(symbol)
            else:
                self.market_exit(symbol, "trailing_bid_depth")

    def _fill_gate(self, symbols, symbol_ids, gate, peak, entry_price, stop_gross,
                   trail_bps, trail_won, hold_deadline):
        
        gate.fill(GATE_INACTIVE)
        skip_allowed = os.environ.get("FRAMEWORK_KERNEL_GATE", "1") != "0"
        for symbol, state in self.positions.items():
            sid = symbol_ids.get(symbol)
            if sid is None:
                continue
            gate[sid] = GATE_ALWAYS



            peak[sid] = float(state["peak"])
            row, job = state["row"], state["job"]
            quantity = self.open_qty(state)
            if (quantity <= 1e-10 or state["market_exit"] or state.get("following")
                    or state["buy"] is not None or state["sell"] is not None
                    or job.get("exit_rule") or (state.get("prepared") or {}).get("legacy_program")
                    or row.get("fill_date") != self.date):
                continue
            deadline = state.get("hold_deadline")
            if deadline is None:
                continue
            stop = self.stop_level(state)
            if stop is not None and stop >= 0.0:
                continue
            trailing = job.get("trailing_drawdown_gross_bps")
            won = state.get("trailing_won")
            if won is None and trailing is None:
                continue
            if not skip_allowed:
                continue
            gate[sid] = GATE_HOLDING
            entry_price[sid] = float(row["entry_price"])
            stop_gross[sid] = float(stop) if stop is not None else 0.0
            trail_bps[sid] = float(trailing) if trailing is not None else 0.0
            trail_won[sid] = float(won) if won is not None else 0.0
            hold_deadline[sid] = float(deadline)

    def day(self, date, prepared_by_symbol):
        self.date = date
        base = (datetime.strptime(date, "%Y%m%d") - datetime(1970, 1, 1)).days * 86400.0
        opening = self.equity()
        self.now = base
        self.mark()
        self.follow_cap = None
        if self.close_guard is not None:
            self.timer(base + self.close_guard["flatten_start_s"], "", "flatten", None)
            self.timer(base + self.close_guard["flatten_market_s"], "", "flatten_market", None)
        symbols, order, starts, clock, quote_ids, quote_ticks, quote_bids, quote_asks, _ = \
            _quote_timeline(date, prepared_by_symbol)
        signal = (np.concatenate([prepared_by_symbol[s]["signal"] for s in symbols])[order]
                  if symbols else np.empty(0, dtype=np.bool_))

        symbols = symbols + sorted(set(self.positions) - set(symbols))
        symbol_ids = {s: i for i, s in enumerate(symbols)}
        active_symbols = np.zeros(len(symbols), dtype=np.bool_)
        last_bid = np.array([self.books[s]["bid"] if s in self.books else 0.0 for s in symbols])
        gate = np.zeros(len(symbols), dtype=np.int64)
        peak = np.zeros(len(symbols), dtype=np.float64)
        entry_price = np.ones(len(symbols), dtype=np.float64)
        stop_gross = np.zeros(len(symbols), dtype=np.float64)
        trail_bps = np.zeros(len(symbols), dtype=np.float64)
        trail_won = np.zeros(len(symbols), dtype=np.float64)
        hold_deadline = np.full(len(symbols), np.inf, dtype=np.float64)
        last_index = np.full(len(symbols), -1, dtype=np.int64)
        cursor = 0
        revision = -1
        event_quotes = np.empty(len(symbols), dtype=np.int64)
        while cursor < len(clock):
            if revision != self.position_revision:
                revision = self.position_revision
                active_symbols.fill(False)
                held = np.array([symbol_ids[s] for s in self.positions], dtype=np.int64)
                quantities = np.array([self.open_qty(s) for s in self.positions.values()], dtype=np.float64)
                active_symbols[held] = True




            self._fill_gate(symbols, symbol_ids, gate, peak, entry_price, stop_gross,
                            trail_bps, trail_won, hold_deadline)
            cursor, first, stop, written, now, kind = _advance_quotes(
                cursor, starts, clock, quote_ids, quote_bids, quote_asks, signal, active_symbols,
                held, quantities, last_bid,
                self.account.cash, self.account.reserved,
                self.timers[0][0] if self.timers else float("inf"), self.curve.buffer(date), event_quotes,
                gate, peak, entry_price, stop_gross, trail_bps, trail_won, hold_deadline,
                last_index)
            self.curve.advance(written)
            self.now = now




            for symbol, state in self.positions.items():
                sid = symbol_ids.get(symbol)
                if sid is None:
                    continue
                if peak[sid] > state.get("peak", 0.0):
                    state["peak"] = float(peak[sid])
                j = last_index[sid]
                if j < 0:
                    continue
                tick = int(quote_ticks[j])
                book = self.books.get(symbol)
                if book is not None and book["tick"] == tick:
                    continue
                arrays = (book or {}).get("arrays")
                if arrays is None:
                    prepared = prepared_by_symbol.get(symbol)
                    if prepared is None:
                        continue
                    arrays = prepared["arrays"]
                self.books[symbol] = {"arrays": arrays, "tick": tick,
                                      "bid": float(arrays["bid_price"][tick, 0]),
                                      "ask": float(arrays["ask_price"][tick, 0]),
                                      "bid_available": None, "ask_available": None}
            if kind:
                continue
            batch = []
            for event in range(first, stop):
                j = event_quotes[event]
                symbol, i = symbols[quote_ids[j]], int(quote_ticks[j])
                p = prepared_by_symbol[symbol]
                if symbol not in self.positions and not p["signal"][i]:
                    continue
                a = p["arrays"]
                self.books[symbol] = {"arrays": a, "tick": i, "bid": float(a["bid_price"][i, 0]),
                    "ask": float(a["ask_price"][i, 0]), "bid_available": None,
                    "ask_available": None}
                batch.append((symbol, i, p))
            self.mark()

            for symbol, i, p in batch:
                state = self.positions.get(symbol)
                if not state:
                    continue
                if state.get("following") and self.follow_emergency(symbol):
                    continue
                stop = self.stop_level(state)
                if (not state.get("following") and state["sell"] is not None and self.open_qty(state) > 0
                        and stop is not None and (self.books[symbol]["bid"] / state["row"]["entry_price"] - 1) * 10000 <= stop):
                    self.lower_exit(symbol, "stop_bid_depth")
                    continue
                if state["market_exit"]:
                    self.market_exit(symbol, state["row"].get("exit_reason", "market_retry"))
                elif state["sell"] is not None:
                    order = state["sell"]
                    if (self.books[symbol]["ask"] != order.price
                            and (state["job"].get("exit_reprice_on_best_ask_change", True) or state.get("following"))):
                        self.post_exit(symbol, reprice=True)
                    else:
                        qty = order.advance(p["arrays"], i)
                        if qty > 0:
                            self.sell(symbol, qty, order.price)
                        if symbol in self.positions and order.status not in {"OPEN", fill.FILLED}:
                            self.limit_timeout(symbol)
            for symbol, i, p in batch:
                state = self.positions.get(symbol)
                if state and state["buy"] is not None:
                    order = state["buy"]
                    active = not state["job"]["cancel_when_entry_signal_false"] or bool(p["entry_condition"][i])
                    qty = order.advance(p["arrays"], i, active=active)
                    if qty > 0:
                        self.buy(symbol, qty, order.price)
                    if order.status != "OPEN":
                        self.cancel_buy(symbol, order.status)
                self.check_exit(symbol)
            while self.timers and self.timers[0][0] <= now:
                _, _, symbol, kind, token = heapq.heappop(self.timers)
                if kind in ("flatten", "flatten_market"):
                    self.session_flatten(kind == "flatten_market", base)
                    continue
                state = self.positions.get(symbol)
                if not state:
                    continue
                if kind == "buy" and state["buy"] is token:
                    self.cancel_buy(symbol, fill.TIMEOUT)
                elif kind == "sell" and state["sell"] is token:
                    self.limit_timeout(symbol)
                elif kind == "hold" and state["row"] is token:
                    self.lower_exit(symbol, "horizon_bid_depth")
            candidates = []
            for symbol, i, p in batch:
                if bool(p["signal"][i]):
                    if symbol in self.positions or self.closed_at.get(symbol) == (date, i):
                        p["blocked"] += 1
                    else:
                        candidates.append((symbol, i, p))
            if (candidates and self.close_guard is not None
                    and now >= base + self.close_guard["entry_cutoff_s"]):
                candidates = []
            if self.max_open_orders is None:
                for symbol, i, p in candidates:
                    self.post_entry(symbol, p)
            else:

                scored = sorted(((self.priority_score(p, i), symbol, p) for symbol, i, p in candidates),
                                key=lambda item: (-item[0], item[1]))
                for score, symbol, p in scored:
                    self.post_entry(symbol, p, priority=score)

        for symbol in list(self.positions):
            state = self.positions[symbol]
            if state["buy"] is not None:
                self.cancel_buy(symbol, fill.END_OF_DATA)
            if symbol in self.positions:
                self.market_exit(symbol, "session_end_bid_depth")
        self.timers.clear()
        self.follow_cap = None
        closing = self.equity()
        self.daily.append({"date": date, "equity_krw": closing,
                           "return": closing / opening - 1 if opening > 0 else 0.0})
        self.mark()

    def release_inputs(self):
        
        for symbol, book in list(self.books.items()):
            if symbol in self.positions or "arrays" not in book:
                continue
            self.books[symbol] = {"tick": 0, "bid": book["bid"], "ask": book["ask"],
                                  "bid_available": None, "ask_available": None}
        _TIMELINES.clear()

    def input_owners(self, owner):
        
        live = set()
        for symbol, state in self.positions.items():
            for arrays in (((state.get("prepared") or {}).get("arrays")),
                           (self.books.get(symbol) or {}).get("arrays")):
                name = owner.get(id(arrays)) if arrays is not None else None
                if name is not None:
                    live.add(name)
        return sorted(live)

    def summary(self, dates, incomplete=False):
        for state in self.positions.values():
            state["row"]["status"] = "CENSORED"
            state["row"]["net_pnl_krw"] = None
        equity = self.equity()
        curve = self.curve.equities() if self.curve else np.asarray([self.initial])
        peaks = np.maximum.accumulate(np.r_[self.initial, curve])[1:]
        returns = np.asarray([d["return"] for d in self.daily])
        std = float(returns.std(ddof=1)) if len(returns) >= 2 else 0.0
        closed = [r for r in self.rows if r["status"] == "FILLED"]
        pnls = [r["net_pnl_krw"] for r in closed]
        complete = not self.positions and not incomplete
        if complete and not np.isclose(sum(pnls), equity - self.initial, atol=1e-5, rtol=1e-10):
            raise ValueError("Fill ledger and account profit and loss do not reconcile")
        if self.account.reserved > 1e-7:
            raise ValueError("Reserved cash remains after completion")
        return {"schema": "canonical_portfolio.v1", "state": "COMPLETE" if complete else "INCOMPLETE",
            "contract_id": self.contract_id, "dates": list(dates), "initial_cash_krw": self.initial,
            "notional_krw": self.notional if self.fraction is None else None, "equity_fraction": self.fraction,
            "ending_equity_krw": equity, "ending_cash_krw": self.account.cash,
            "net_pnl_krw": equity - self.initial, "total_return": equity / self.initial - 1,
            "max_drawdown": float(np.max(1 - curve / peaks)),
            **_sharpe(returns),
            "fills": len(closed), "entry_filled_orders": sum(r["executed_quantity"] > 0 for r in self.rows),
            "partial_entries": sum(r["executed_quantity"] > 0 and r["executed_quantity"] < r["order_qty"] - 1e-8 for r in self.rows),
            "skipped_insufficient_cash": sum(r["entry_order_terminal_status"] == "REJECTED_INSUFFICIENT_CASH" for r in self.rows),
            "skipped_below_one_share": sum(r["entry_order_terminal_status"] == "REJECTED_BELOW_ONE_SHARE" for r in self.rows),


            "skipped_slots_full": int(sum(self.skipped_slots_full.values())),
            "open_positions": {symbol: self.open_qty(s) for symbol, s in self.positions.items()},
            "max_concurrent_positions": self.max_positions, "max_reserved_krw": self.max_reserved,
            "mean_net_pnl_krw": float(np.mean(pnls)) if pnls else None,
            "median_net_pnl_krw": float(np.median(pnls)) if pnls else None,
            "win_rate": float(np.mean(np.asarray(pnls) > 0)) if pnls else None,
            "daily_returns": self.daily, "accounting_identity_ok": complete,
            "objective": {"metric": "net_pnl_krw", "direction": "maximize",
                          "value": equity - self.initial if complete else None},
            "assumptions": {"fractional_shares": False, "quantity_rounding": "floor",
                "cost_timing": "round_trip_at_entry_fill",
                "valuation": "BID1", "sharpe_annualized": False, "risk_free_rate": 0,
                "same_time_order": "observed_quotes_then_sells_then_buys_then_expiry_then_symbol_code_entries",
                "market_remainder": "retry_on_next_quote_and_mark_open_if_unliquidated",
                "queue_unexplained_fill_fraction": fill.DEFAULT_UNEXPLAINED_FILL_FRACTION,
                "market_impact": "historical_snapshots_unchanged"}}



_PREPARED = {}
_INPUT_CACHE = OrderedDict()

_INPUT_CACHE_MAX_BYTES = min(64 * 1024**3,
    os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") // 8)


def _partition_status_counts(frame):
    counts = {}
    for (symbol, date, status), size in frame.groupby(
            ["symbol", "date", "status"], sort=False, observed=True, dropna=False).size().items():
        counts.setdefault((symbol, date), Counter())[status] = int(size)
    return counts


def _signal_parts(contract_id, date, prepared, skipped=None):
    
    parts = []
    for symbol, item in sorted(prepared.items()):
        signal = item["signal"]
        parts.append({"contract_id": contract_id, "symbol": symbol, "date": date,
            "raw_signal_ticks": int(signal.sum()),
            "signal_episodes": int(np.sum(signal & ~np.r_[False, signal[:-1]])),
            "blocked_signal_ticks": item["blocked"],
            "skipped_slots_full": int((skipped or {}).get((symbol, date), 0))})
    return parts


def _execute_contract(contract_id, dates, output, settings, *, return_frame=False):
    replay = Replay(contract_id, settings)
    parts, missing, errors = [], [], []
    started = perf_counter()
    for date in dates:
        prepared = {}
        for job, result in _PREPARED.get((contract_id, date), []):
            if result.get("error"):
                errors.append(result["error"])
            elif result.get("missing"):
                missing.append(result["missing"])
            else:
                prepared[job["symbol"]] = {**result, "job": job, "blocked": 0}
        replay.day(date, prepared)
        parts.extend(_signal_parts(contract_id, date, prepared, replay.skipped_slots_full))
    return _finalize_contract(replay, contract_id, dates, output, parts, missing, errors,
                              perf_counter() - started, return_frame=return_frame)


def _finalize_contract(replay, contract_id, dates, output, parts, missing, errors, seconds,
                       *, return_frame=False):
    
    summary = replay.summary(dates, bool(missing or errors))
    from . import ledger
    frame = pd.DataFrame(replay.rows) if replay.rows else pd.DataFrame(columns=ledger._ledger_columns())
    by_partition = _partition_status_counts(frame)
    for part in parts:
        counts = by_partition.get((part["symbol"], part["date"]), Counter())
        part.update(decisions=sum(counts.values()), filled=counts["FILLED"],
                    unfilled=counts["UNFILLED"], censored=counts["CENSORED"])
    folder = Path(output).parent / "portfolio" / sha256_json(contract_id)[:16]
    folder.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(replay.orders).to_parquet(folder / "orders.parquet", index=False)
    replay.curve.frame().to_parquet(folder / "equity.parquet", index=False)
    frame.to_parquet(folder / "ledger.parquet", index=False)
    summary["artifacts"] = {"orders": str(folder / "orders.parquet"),
                            "equity": str(folder / "equity.parquet"),
                            "ledger": str(folder / "ledger.parquet")}
    write_json(folder / "summary.json", summary)
    return {"contract_id": contract_id, "summary": summary, "parts": parts,
            "missing": missing, "errors": errors, "seconds": seconds,
            **({"frame": frame} if return_frame else {})}


def date_chunk_size(dates) -> int:
    
    try:
        value = int(os.environ.get("FRAMEWORK_DATE_CHUNK", "0"))
    except ValueError:
        value = 0
    return max(1, value) if value > 0 else max(1, len(dates))


def _stream_worker(contract_id, settings, output, dates, commands, answers):
    
    replay = Replay(contract_id, settings)
    parts, missing, errors, owner = [], [], [], {}
    started = perf_counter()
    try:
        while True:
            message = commands.get()
            if message is None:
                break
            chunk_dates, plan, shared_name = message
            for date in chunk_dates:
                prepared = {}
                for payload, index, job in plan.get(date, ()):
                    result = _read_shared(payload)["results"][index]
                    if result.get("error"):
                        errors.append(result["error"])
                    elif result.get("missing"):
                        missing.append(result["missing"])
                    else:
                        prepared[job["symbol"]] = {**result, "job": job, "blocked": 0}
                        owner[id(result["arrays"])] = shared_name
                replay.day(date, prepared)
                parts.extend(_signal_parts(contract_id, date, prepared, replay.skipped_slots_full))
            replay.release_inputs()
            answers.put(("ok", replay.input_owners(owner)))
        answers.put(("done", _finalize_contract(replay, contract_id, dates, output, parts,
                                                missing, errors, perf_counter() - started)))
    except BaseException as error:
        import traceback
        answers.put(("error", f"{type(error).__name__}: {error}\n{traceback.format_exc()}"))


class _ContractStream:
    

    def __init__(self, contract_ids, settings, output, dates, ctx):
        self.answers = ctx.Queue()
        self.commands = {cid: ctx.Queue() for cid in contract_ids}
        self.workers = {}
        for cid in contract_ids:
            worker = ctx.Process(target=_stream_worker, daemon=True,
                                 args=(cid, settings, output, dates, self.commands[cid],
                                       self.answers))
            worker.start()
            self.workers[cid] = worker

    def advance(self, chunk_dates, plans, shared_name):
        for cid, queue in self.commands.items():
            queue.put((chunk_dates, plans.get(cid, {}), shared_name))
        return self._collect(len(self.workers))

    def finish(self):
        for queue in self.commands.values():
            queue.put(None)
        results = self._collect(len(self.workers))
        for worker in self.workers.values():
            worker.join(timeout=60)
        return results

    def _collect(self, count):
        out = []
        for _ in range(count):
            kind, value = self.answers.get()
            if kind == "error":
                self.terminate()
                raise RuntimeError(f"Contract replay worker failed:\n{value}")
            out.append(value)
        return out

    def terminate(self):
        for worker in self.workers.values():
            if worker.is_alive():
                worker.terminate()


def _sharpe(returns: np.ndarray) -> dict[str, Any]:
    
    count = len(returns)
    std = float(returns.std(ddof=1)) if count >= 2 else 0.0
    if count < SHARPE_MIN_OBSERVATIONS:
        reason = f"fewer_than_{SHARPE_MIN_OBSERVATIONS}_days"
    elif std <= 0.0:
        reason = "zero_variance"
    else:
        reason = None
    return {"sharpe": float(returns.mean() / std) if reason is None else None,
            "sharpe_observations": count,
            "sharpe_unavailable_reason": reason,
            "sharpe_min_observations": SHARPE_MIN_OBSERVATIONS}


def _cache_arrays(cached):
    arrays, seen = [], set()
    def visit(value):
        if isinstance(value, np.ndarray) and id(value) not in seen:
            seen.add(id(value))
            arrays.append(value)
        elif isinstance(value, dict):
            for child in value.values():
                visit(child)
    visit(cached)
    return arrays


def _input_nbytes(cached):

    buffers = {}
    for array in _cache_arrays(cached):
        while isinstance(array.base, np.ndarray):
            array = array.base
        buffers[id(array)] = array.nbytes
    return sum(buffers.values())


def _prepare_shared(group, directory, cache_key=None, pack_all=False):
    
    from . import ledger
    cached = _INPUT_CACHE.get(cache_key) if cache_key is not None else None
    if cached is not None:
        group[0]["_prepared_input"] = cached
    base_arrays = ({} if pack_all else
                   {id(value): i for i, value in enumerate(_cache_arrays(cached))})
    result = ledger._one_symbol_day_group(group)
    arrays, known = [], {}
    def pack(value):
        if isinstance(value, np.ndarray):
            key = id(value)
            if key in base_arrays:
                return {"_cached_array": base_arrays[key]}
            if key not in known:
                known[key] = len(arrays)
                arrays.append(value)
            return {"_shared_array": known[key]}
        if isinstance(value, dict):
            return {k: pack(v) for k, v in value.items()}
        if isinstance(value, list):
            return [pack(v) for v in value]
        return value
    packed = pack(result)
    offsets, size = [], 0
    for array in arrays:
        offsets.append(size)
        size += (array.nbytes + 63) // 64 * 64
    path = Path(directory) / (str(group[0]["date"]) + "_" + str(group[0]["symbol"]))
    layouts = []
    if size:
        block = np.memmap(path, dtype=np.uint8, mode="w+", shape=(size,))
        for array, offset in zip(arrays, offsets):
            view = np.ndarray(array.shape, dtype=array.dtype, buffer=block, offset=offset)
            view[...] = array
            layouts.append((array.shape, array.dtype.str, offset))
    return packed, str(path), size, layouts


def _read_shared(payload, cached=None):
    base_arrays = _cache_arrays(cached)
    packed, path, size, layouts = payload
    block = np.memmap(path, dtype=np.uint8, mode="r", shape=(size,)) if size else None
    arrays = [np.ndarray(shape, dtype=np.dtype(dtype), buffer=block, offset=offset)
              for shape, dtype, offset in layouts]
    def unpack(value):
        if isinstance(value, dict):
            if "_shared_array" in value:
                return arrays[value["_shared_array"]]
            if "_cached_array" in value:
                return base_arrays[value["_cached_array"]]
            return {k: unpack(v) for k, v in value.items()}
        if isinstance(value, list):
            return [unpack(v) for v in value]
        return value
    return unpack(packed)


def active_inputs(root: str = "/dev/shm") -> list[str]:
    
    base = Path(root)
    candidates = sorted(base.glob("framework-inputs-*")) if base.is_dir() else []
    if not candidates:
        return []
    live: set[str] = set()
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            maps = (entry / "maps").read_text()
        except (OSError, PermissionError, ProcessLookupError):
            continue
        for path in candidates:
            if str(path) in maps:
                live.add(str(path))
    return sorted(live)


def _release_orphan_inputs(root: str = "/dev/shm") -> dict[str, Any]:
    
    base = Path(root)
    candidates = sorted(base.glob("framework-inputs-*")) if base.is_dir() else []
    if not candidates:
        return {"scanned": 0, "released": 0, "released_bytes": 0}
    in_use: set[str] = set()
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            maps = (entry / "maps").read_text()
        except (OSError, PermissionError, ProcessLookupError):
            continue
        for path in candidates:
            if str(path) in maps:
                in_use.add(str(path))
    released = released_bytes = 0
    for path in candidates:
        if str(path) in in_use:
            continue
        try:
            size = sum(f.stat().st_size for f in path.rglob("*") if f.is_file())
            shutil.rmtree(path)
        except OSError:
            continue
        released += 1
        released_bytes += size
    return {"scanned": len(candidates), "released": released, "released_bytes": released_bytes}


def build(jobs, dates, output, settings, *, workers=1, frame_sink=None):
    from . import ledger
    global _PREPARED
    output = Path(output)
    dates = sorted(set(dates))
    contract_ids = sorted({j["contract_id"] for j in jobs})
    workers = max(1, int(workers))





    try:
        requested = int(os.environ.get("FRAMEWORK_CONTRACT_BATCH", "8"))
    except ValueError:
        requested = 8
    batch_size = max(4, min(requested if requested > 0 else 8, max(4, workers)))
    if workers > 1 and "fork" not in mp.get_all_start_methods():
        raise RuntimeError("Parallel account execution requires fork a supported environment")
    ctx = mp.get_context("fork") if workers > 1 else None

    orphans = _release_orphan_inputs()
    started = perf_counter()
    stats = {"orphan_inputs": orphans,
             "execution_workers": workers, "portfolio_workers": min(workers, len(contract_ids)),
             "contract_symbol_day_jobs": len(jobs), "symbol_day_groups": 0,
             "raw_loads_avoided": 0, "input_cache_hits": 0, "group_load_seconds": 0.0, "group_feature_seconds": 0.0,
             "group_execution_seconds": 0.0, "phase_seconds": {},
             "preparation_wall_seconds": 0.0, "execution_wall_seconds": 0.0}
    cache_bytes = sum(value["_nbytes"] for value in _INPUT_CACHE.values())
    while _INPUT_CACHE and cache_bytes > _INPUT_CACHE_MAX_BYTES:
        cache_bytes -= _INPUT_CACHE.popitem(last=False)[1]["_nbytes"]
    completed = []
    progress = {"contracts": len(contract_ids), "completed_contracts": 0,
                "prepared_symbol_days": 0, "workers": workers}
    progress_path = output.with_name(output.stem + "_progress.json")
    def report(stage):
        write_json(progress_path, {**progress, "stage": stage, "updated_at": now_utc()})
    chunk = date_chunk_size(dates)


    streaming = chunk < len(dates) and workers > 1
    chunks = ([dates[i:i + chunk] for i in range(0, len(dates), chunk)]
              if streaming else [list(dates)])
    chunk = date_chunk_size(dates)


    streaming = chunk < len(dates) and workers > 1
    chunks = ([dates[i:i + chunk] for i in range(0, len(dates), chunk)]
              if streaming else [list(dates)])
    for offset in range(0, len(contract_ids), batch_size):
        batch = contract_ids[offset:offset + batch_size]
        stream = _ContractStream(batch, settings, output, dates, ctx) if streaming else None
        retained = {}
        try:
            for chunk_dates in chunks:
                chunk_set = set(chunk_dates)
                grouped = {}
                for job in jobs:
                    if job["contract_id"] in batch and job["date"] in chunk_set:
                        grouped.setdefault((job["date"], job["symbol"]), []).append({**job, "_prepare_only": True})
                groups = [grouped[key] for key in sorted(grouped)]





                cache_keys = {}
                for group in ([] if streaming else groups):
                    first = group[0]
                    try:
                        path = ledger.tickdata.find_parquet(first["symbol"], first["date"], Path(first["root"]))
                        stat = path.stat()
                        key = (str(path.resolve()), stat.st_size, stat.st_mtime_ns, first.get("input_format", "raw_tick"))
                    except (FileNotFoundError, OSError):
                        continue
                    cache_keys[id(group)] = key
                    if key in _INPUT_CACHE:
                        first["_prepared_input"] = _INPUT_CACHE[key]
                        _INPUT_CACHE.move_to_end(key)
                        stats["input_cache_hits"] += 1
                stats["symbol_day_groups"] += len(groups)
                stats["raw_loads_avoided"] += sum(len(group) - 1 for group in groups)
                _PREPARED = {}
                payloads = {}
                def collect(group, result):
                    nonlocal cache_bytes
                    key = cache_keys.get(id(group))
                    if key is not None:
                        for prepared in result["results"]:
                            if "arrays" in prepared:
                                cached = {name: prepared[name] for name in
                                          ("arrays", "features", "tick_size_bps", "day_profile")}
                                cached["rolling_quantiles"] = result.get("rolling_quantiles", {})
                                size = _input_nbytes(cached)
                                previous = _INPUT_CACHE.pop(key, None)
                                if previous is not None:
                                    cache_bytes -= previous["_nbytes"]
                                if size <= _INPUT_CACHE_MAX_BYTES:
                                    while _INPUT_CACHE and cache_bytes + size > _INPUT_CACHE_MAX_BYTES:
                                        cache_bytes -= _INPUT_CACHE.popitem(last=False)[1]["_nbytes"]
                                    _INPUT_CACHE[key] = {**cached, "path": key[0], "_nbytes": size}
                                    cache_bytes += size
                                break
                    for job, prepared in zip(group, result["results"]):
                        _PREPARED.setdefault((job["contract_id"], job["date"]), []).append((job, prepared))
                    runtime = result["runtime"]
                    stats["group_load_seconds"] += runtime.get("load_seconds", 0.0)
                    stats["group_feature_seconds"] += runtime.get("feature_seconds", 0.0)
                    stats["group_execution_seconds"] += runtime.get("execution_seconds", 0.0)

                    for name, seconds in (runtime.get("phase_seconds") or {}).items():
                        stats["phase_seconds"][name] = stats["phase_seconds"].get(name, 0.0) + float(seconds)
                    progress["prepared_symbol_days"] += 1
                report("PREPARING_INPUTS")
                phase = perf_counter()
                shared = TemporaryDirectory(prefix="framework-inputs-", dir="/dev/shm")
                held = set()
                try:
                    if workers == 1:
                        for group in groups:
                            collect(group, ledger._one_symbol_day_group(group))
                    else:
                        with ProcessPoolExecutor(max_workers=workers, mp_context=ctx) as pool:
                            pending = {}
                            remaining = iter(groups)
                            def submit_group(group):

                                clean = [{k: v for k, v in job.items() if k != "_prepared_input"} for job in group]
                                key = cache_keys.get(id(group)) if "_prepared_input" in group[0] else None

                                pending[pool.submit(_prepare_shared, clean, shared.name, key,
                                                    streaming)] = group


                            for _ in range(min(len(groups), 2 * workers)):
                                submit_group(next(remaining))
                            while pending:
                                future = next(as_completed(pending))
                                group = pending.pop(future)
                                payload = future.result()
                                payloads[id(group)] = payload
                                collect(group, _read_shared(payload, group[0].get("_prepared_input")))
                                if progress["prepared_symbol_days"] % 25 == 0:
                                    report("PREPARING_INPUTS")
                                group = next(remaining, None)
                                if group is not None:
                                    submit_group(group)
                        del pending
                    if stream is not None:

                        plans = {}
                        for group in groups:
                            payload = payloads.get(id(group))
                            if payload is None:
                                continue
                            for index, job in enumerate(group):
                                plans.setdefault(job["contract_id"], {}).setdefault(
                                    str(job["date"]), []).append((payload, index, job))
                        stats["preparation_wall_seconds"] += perf_counter() - phase
                        report("REPLAYING_PORTFOLIOS")
                        phase = perf_counter()
                        held = {name for names in stream.advance(list(chunk_dates), plans, shared.name)
                                for name in names}
                        stats["execution_wall_seconds"] += perf_counter() - phase
                    else:
                        for prepared in _PREPARED.values():
                            prepared.sort(key=lambda item: item[0]["symbol"])
                        for contract_id in batch:
                            for date in dates:
                                _quote_timeline(date, {job["symbol"]: prepared for job, prepared
                                    in _PREPARED.get((contract_id, date), []) if "arrays" in prepared})
                        stats["preparation_wall_seconds"] += perf_counter() - phase
                        report("REPLAYING_PORTFOLIOS")
                        phase = perf_counter()
                        if workers == 1 or len(batch) == 1:
                            for contract_id in batch:
                                completed.append(_execute_contract(contract_id, dates, output, settings, return_frame=True))
                                progress["completed_contracts"] += 1
                                report("REPLAYING_PORTFOLIOS")
                        else:

                            with ProcessPoolExecutor(max_workers=min(workers, len(batch)), mp_context=ctx) as pool:
                                futures = [pool.submit(_execute_contract, contract_id, dates, output, settings)
                                           for contract_id in batch]
                                for future in as_completed(futures):
                                    completed.append(future.result())
                                    progress["completed_contracts"] += 1
                                    report("REPLAYING_PORTFOLIOS")
                        stats["execution_wall_seconds"] += perf_counter() - phase
                finally:
                    _PREPARED = {}


                    if stream is None or shared.name not in held:
                        shared.cleanup()
                    else:
                        retained[shared.name] = shared
                    for name in [n for n in retained if n not in held]:
                        retained.pop(name).cleanup()
            if stream is not None:
                completed.extend(stream.finish())
                progress["completed_contracts"] += len(batch)
                report("REPLAYING_PORTFOLIOS")
                stream = None
        finally:
            if stream is not None:
                stream.terminate()
            for holder in retained.values():
                holder.cleanup()

    completed.sort(key=lambda result: result["contract_id"])
    frames = [result.pop("frame") if "frame" in result else
              pd.read_parquet(result["summary"]["artifacts"]["ledger"]) for result in completed]
    frame = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=ledger._ledger_columns())
    parts = [p for result in completed for p in result["parts"]]
    missing = [e for result in completed for e in result["missing"]]
    errors = [e for result in completed for e in result["errors"]]
    summaries = {result["contract_id"]: result["summary"] for result in completed}
    keys = ("raw_signal_ticks", "signal_episodes", "blocked_signal_ticks", "decisions", "filled", "unfilled", "censored")
    stats["wall_seconds"] = perf_counter() - started
    stats.update(input_cache_entries=len(_INPUT_CACHE), input_cache_bytes=cache_bytes,
                 input_cache_limit_bytes=_INPUT_CACHE_MAX_BYTES)
    stats["portfolio_execution_seconds"] = sum(result["seconds"] for result in completed)
    manifest = {"schema": "canonical_portfolio_ledger.v1", "created_at": now_utc(), "output": str(output),
        "contracts": sorted(summaries), "dates": dates, "rows": len(frame),
        "by_partition": parts, "totals": {k: sum(p[k] for p in parts) for k in keys},
        "partitions": len(parts), "missing": missing, "errors": errors,
        "entry_execution": "portfolio_cash_and_partial_fills", "portfolio": summaries,
        "portfolio_settings": settings, "runtime": stats}
    frame.to_parquet(output, index=False)
    if frame_sink is not None:
        frame_sink(frame)
    write_json(output.with_name(output.stem + "_manifest.json"), manifest)
    report("COMPLETE")
    return manifest
