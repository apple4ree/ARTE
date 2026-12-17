"""공용 현금 계좌의 주문·체결·지연을 시간순 재생한다. 파일 저장과 병렬 실행은 portfolio 모듈 담당."""
from __future__ import annotations

from collections import OrderedDict
from datetime import datetime
import heapq
import os
from typing import Any

import numpy as np
import pandas as pd
from numba import njit

from .. import catalog, contract
from . import fill
from ..config import FEE_BPS


# 연율 Sharpe 를 낼 최소 일수. 이보다 짧으면 표준편차가 자유도 1~2 라 값이 발산한다.
SHARPE_MIN_OBSERVATIONS = 20


class EquityCurve:
    """The original every-quote curve, held in numeric blocks instead of dicts."""
    def __init__(self, *, retain=True, initial=0.0):
        self.blocks = []
        self.size = 0
        self.retain = retain
        self.peak, self.drawdown = initial, 0.0

    @staticmethod
    def _measure(block, peak, drawdown):
        _, values, used = block
        if not used:
            return peak, drawdown
        equity = values[:used, 4]
        peaks = np.maximum.accumulate(np.r_[peak, equity])[1:]
        return peaks[-1], max(drawdown, float(np.max(1 - equity / peaks)))

    def max_drawdown(self):
        peak, drawdown = self.peak, self.drawdown
        for block in self.blocks:
            peak, drawdown = self._measure(block, peak, drawdown)
        return drawdown

    def buffer(self, date):
        if not self.blocks or self.blocks[-1][0] != date or self.blocks[-1][2] == len(self.blocks[-1][1]):
            if self.blocks and not self.retain:
                self.peak, self.drawdown = self._measure(self.blocks[0], self.peak, self.drawdown)
                self.blocks[0] = [date, self.blocks[0][1], 0]
            else:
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
    """호가 한 칸(원). 카탈로그의 정의 하나(`catalog.tick_size_won_arrays`)를 한 틱에 쓴다. 못 재면 NaN."""
    return float(catalog.tick_size_won_arrays(np.asarray(bid_levels, float)[None, :],
                                              np.asarray(ask_levels, float)[None, :])[0])


def grid_up(price, bid_levels, ask_levels):
    """가격을 호가 눈금으로 올림."""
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
    # 추적 청산은 ASK1 의 진입 후 최고값을 본다. 커널이 그것을 갱신하려면 ask 도 타임라인에 필요하다
    asks = np.concatenate([a["ask_price"][:, 0] for a in arrays])[order] if arrays else np.empty(0)
    # 매도 지정가를 걸어 둔 종목은 이 호가 구간의 매수 주도 최고 체결가가 그 가격에 닿아야 체결될 수 있다 (GATE_RESTING)
    buy_max = (np.concatenate([np.asarray(a["buy_max_price"], dtype=float) if "buy_max_price" in a
                               else np.full(len(a["time_s"]), np.nan) for a in arrays])[order]
               if arrays else np.empty(0))
    buy_max = np.where(np.isfinite(buy_max), buy_max, -np.inf)
    # 종목마다 그날 마지막 호가. 지정가는 마지막 틱에서 END_OF_DATA 로 상태가 바뀐다
    last_quote = np.zeros(int(offsets[-1]), dtype=np.bool_)
    if arrays:
        last_quote[(offsets[1:] - 1)[np.asarray(lengths) > 0].astype(np.int64)] = True
    last_quote = last_quote[order]
    value = (symbols, order, starts, clock[starts[:-1]], ids[order], ticks[order], bids, asks, arrays, buy_max, last_quote)
    _TIMELINES[key] = value
    while len(_TIMELINES) > 2:
        _TIMELINES.popitem(last=False)
    return value


# 게이트 등급. 보유 중이라도 "이 호가에서는 아무 일도 못 일어난다" 를 커널이 증명하면 건너뛴다.
# 판정은 여전히 Python 이 한다 — 커널은 넘길지 말지만 고른다. 보수적으로 틀리면 느려질 뿐이다.
GATE_INACTIVE = 0      # 들고 있는 것이 없다. 신호일 때만 넘긴다
GATE_ALWAYS = 1        # 대기 주문·따라가기·청산규칙 등. 무조건 Python 으로 넘긴다
GATE_HOLDING = 2       # 보유만 하고 있다. 발동·손절·만기 중 하나라도 걸리면 넘긴다
# 다시 걸지 않는 매도 지정가(목표가)만 걸려 있다 (2026-10-28). ASK1 이 그 가격에 오거나, 그 가격 이상 매수 체결이
# 있거나, 손절·만기·상태 청산·그 종목 마지막 호가일 때만 넘긴다. 그 밖의 호가에서는 주문 상태가 바뀌지 않는다
# (fill.LimitOrder.advance: 최우선이 아니고 체결도 없으면 줄·체결 몫이 그대로다)
GATE_RESTING = 3


@njit(cache=True)
def _held_hit(i, sid, now, asks, bids, buy_max, last_quote, state_exits, gate, peak, entry_price, stop_gross,
              trail_bps, trail_won, hold_deadline, sell_price):
    """GATE_HOLDING·GATE_RESTING 종목의 이 호가가 Python 으로 가야 하나. `_advance_quotes` 안의 판정과 같다."""
    if gate[sid] == GATE_HOLDING:
        ask = asks[i]
        if trail_won[sid] > 0.0:
            fired = ask <= peak[sid] - trail_won[sid] + 1e-9
        else:
            fired = (ask / peak[sid] - 1.0) * 10000.0 <= trail_bps[sid]
        if fired or now >= hold_deadline[sid] or state_exits[i]:
            return True
    else:
        price = sell_price[sid]
        if (asks[i] >= price - 1e-9 or buy_max[i] >= price - 1e-9 or last_quote[i]
                or now >= hold_deadline[sid] or state_exits[i]):
            return True
    return stop_gross[sid] < 0.0 and (bids[i] / entry_price[sid] - 1.0) * 10000.0 <= stop_gross[sid]


@njit(cache=True)
def _advance_quotes(cursor, starts, clock, ids, bids, asks, signals, active, held, quantities,
                    last_bid, cash, reserved, deadline, curve, event_quotes,
                    gate, peak, entry_price, stop_gross, trail_bps, trail_won, hold_deadline,
                    last_index, state_exits, buy_max, last_quote, sell_price,
                    entries_blocked, entry_cutoff, skip_price_cap, slot_skips, skip_buf,
                    cash_check, available, fee, cash_skips):
    """Walk a shared quote timeline; call Python only for signals/orders/timers.

    보유 중(GATE_HOLDING)인 종목은 추적 최고 ASK1 을 여기서 갱신하고, Python 의 판정식과 같은
    비교를 해 본다. 하나도 안 걸리면 Python 을 부르지 않는다 — 실측으로 보유 시간의 98% 가
    추적 발동 전이라 그 구간의 왕복이 전부 사라진다.
    """
    written = 0
    now = 0.0
    while cursor < len(clock):
        now = clock[cursor]
        if deadline < now:
            return cursor, 0, 0, written, deadline, 0
        start, stop = starts[cursor], starts[cursor + 1]
        relevant = deadline == now
        count = 0
        skipped = 0
        for i in range(start, stop):
            sid = ids[i]
            last_bid[sid] = bids[i]
            # 건너뛴 호가에서도 Python 이 장부를 맞출 수 있게 마지막 위치를 남긴다
            last_index[sid] = i
            hit = signals[i]
            # 들고 있지 않은 종목의 진입 신호 중 아무 일도 못 하는 것 (2026-10-28):
            #  · 장 마감 규칙의 진입 마감 뒤 — Python 도 후보를 버린다
            #  · 자리가 다 찼고 뺄 수 있는 대기 주문이 없으며, 한 주 이상 살 수 있는 가격(ASK1 ≤ 주문 금액) —
            #    Python 은 `skipped_slots_full` 만 센다. 여기서 같이 센다
            #  · 자리는 있지만 현금이 모자라 반드시 거절될 때: 가장 작은 주문도 (주문 금액 − ASK1)×(1+수수료) 보다 크다
            if hit and not active[sid] and (now >= entry_cutoff or (entries_blocked and asks[i] <= skip_price_cap) or (
                    cash_check and asks[i] <= skip_price_cap
                    and (skip_price_cap - asks[i]) * (1.0 + fee) > available + 1e-8)):
                skip_buf[skipped] = i      # 이 시각이 Python 으로 안 가면 건너뛴다 (아래)
                skipped += 1
                hit = False
            if active[sid]:
                kind = gate[sid]
                if kind == GATE_ALWAYS:
                    hit = True
                elif kind == GATE_HOLDING:
                    ask = asks[i]
                    if ask > peak[sid]:
                        peak[sid] = ask
                    # Python 의 check_exit 과 같은 비교를 그대로 쓴다
                    if trail_won[sid] > 0.0:
                        fired = ask <= peak[sid] - trail_won[sid] + 1e-9
                    else:
                        fired = (ask / peak[sid] - 1.0) * 10000.0 <= trail_bps[sid]
                    # 상태 청산식이 참인 호가도 Python 이 판정한다
                    if fired or now >= hold_deadline[sid] or state_exits[i]:
                        hit = True
                    elif stop_gross[sid] < 0.0 and (
                            (bids[i] / entry_price[sid] - 1.0) * 10000.0 <= stop_gross[sid]):
                        hit = True
                elif kind == GATE_RESTING:
                    price = sell_price[sid]
                    if (asks[i] >= price - 1e-9 or buy_max[i] >= price - 1e-9 or last_quote[i]
                            or now >= hold_deadline[sid] or state_exits[i]):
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
            # 이 시각은 Python 이 처리한다 — 그 안에서 주문이 도착·취소되면 자리 판정이 바뀌므로 건너뛴 신호도 넘긴다.
            # 원래 순서(호가 순)를 지키려고 다시 모은다
            if skipped:
                count = 0
                k = 0
                for i in range(start, stop):
                    if k < skipped and skip_buf[k] == i:
                        k += 1
                        event_quotes[count] = i
                        count += 1
                    elif signals[i] or (active[ids[i]] and gate[ids[i]] != GATE_HOLDING and gate[ids[i]] != GATE_RESTING):
                        event_quotes[count] = i
                        count += 1
                    elif active[ids[i]] and _held_hit(i, ids[i], now, asks, bids, buy_max, last_quote, state_exits, gate,
                                                      peak, entry_price, stop_gross, trail_bps, trail_won,
                                                      hold_deadline, sell_price):
                        event_quotes[count] = i
                        count += 1
            return cursor, 0, count, written, now, 0
        for k in range(skipped):
            if now < entry_cutoff:
                # 진입 마감 전에 못 낸 신호. Python 과 같이 센다 — 자리가 찼으면 자리, 아니면 현금
                if entries_blocked:
                    slot_skips[ids[skip_buf[k]]] += 1
                else:
                    cash_skips[ids[skip_buf[k]]] += 1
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
            raise ValueError("초기자금은 유한한 양수여야 한다")
        self.cash = float(initial_cash)
        self.reservations: dict[int, float] = {}
        self._reserved = sum(self.reservations.values())

    @property
    def reserved(self):
        # 예약이 바뀔 때만 다시 합산한다. 같은 딕셔너리·같은 순서라 값이 같다.
        if self._reserved is None:
            self._reserved = sum(self.reservations.values())
        return self._reserved

    @property
    def available(self):
        return self.cash - self.reserved

    def reserve(self, order_id, value):
        if order_id in self.reservations or not np.isfinite(value) or value <= 0:
            raise ValueError("예약 주문과 금액이 유효하지 않다")
        if value > self.available + 1e-8:
            return False
        self.reservations[order_id] = value
        self._reserved = None
        return True

    def spend(self, order_id, value):
        if value < 0 or value > self.reservations[order_id] + 1e-8:
            raise ValueError("체결 대금이 예약 금액보다 크다")
        self.reservations[order_id] = max(0.0, self.reservations[order_id] - value)
        self._reserved = None
        self.cash -= value
        if self.available < -1e-7:
            raise ValueError("공용 현금이 음수가 되었다")

    def release(self, order_id):
        self._reserved = None
        return self.reservations.pop(order_id, 0.0)


class Replay:
    def __init__(self, contract_id, settings):
        self.contract_id = contract_id
        self.settings = settings
        self.order_latency_ms = float(settings.get("order_latency_ms", 0.0))
        if not np.isfinite(self.order_latency_ms) or self.order_latency_ms < 0:
            raise ValueError("order_latency_ms는 유한한 0 이상 값이어야 한다")
        self.order_latency = self.order_latency_ms / 1000.0
        self.initial = float(settings.get("initial_cash_krw", 10_000_000))
        self.account = CashAccount(self.initial)
        self.fraction = settings.get("equity_fraction")
        self.notional = float(settings.get("notional_krw", 1_000_000))
        if not np.isfinite(self.notional) or self.notional <= 0:
            raise ValueError("고정 주문 금액은 양수여야 한다")
        if self.fraction is not None and (not np.isfinite(self.fraction) or not 0 < self.fraction <= 1):
            raise ValueError("복리 비율은 0 초과 1 이하여야 한다")
        self.fee = float(settings.get("fee_bps", FEE_BPS)) / 10000
        # 종목별 왕복 수수료. 미국은 주당 정액이라 같은 금액을 거래해도 종목마다 비용이 다르다
        # (실측 ASML 0.0035% ~ BMNR 0.041%, $10만 주문 기준). 없으면 계좌 단위 단일 값을 쓴다.
        self.fee_by_symbol = {str(k): float(v) / 10000
                              for k, v in (settings.get("fee_bps_by_symbol") or {}).items()}
        if not np.isfinite(self.fee) or self.fee < 0:
            raise ValueError("비용은 유한한 0 이상 값이어야 한다")
        # 동시 주문 상한(포지션 + 대기 매수). None 이면 지금까지처럼 현금이 유일한 제한이다.
        self.max_open_orders = settings.get("max_open_orders")
        if self.max_open_orders is not None:
            self.max_open_orders = int(self.max_open_orders)
            if self.max_open_orders < 1:
                raise ValueError("동시 주문 상한은 1 이상이어야 한다")
        # 장 마감 규칙 (canonical.CLOSE_GUARD). 초는 그날 0시 기준. None 이면 마지막 틱에서만 정리한다.
        guard = settings.get("close_guard")
        self.close_guard = None
        if guard is not None:
            self.close_guard = {key: float(guard[key]) for key in ("entry_cutoff_s", "flatten_start_s", "flatten_market_s")}
            g = self.close_guard
            if not all(np.isfinite(v) for v in g.values()) or not (
                    g["entry_cutoff_s"] <= g["flatten_start_s"] <= g["flatten_market_s"]):
                raise ValueError("장 마감 규칙 시각은 진입 마감 ≤ 정리 시작 ≤ 시장가 정리 순서여야 한다")
        self.follow_cap = None
        self.books = {}
        self.positions = {}
        # 자리가 없어 아무 일도 못 한 진입 시도. 원장 행 대신 숫자로만 센다
        self.skipped_slots_full = {}
        self.skipped_insufficient_cash = {}
        self.position_revision = 0
        self.rows, self.orders, self.daily = [], [], []
        self.curve = EquityCurve(retain=settings.get("save_equity", True), initial=self.initial)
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
        # reserved 와 포지션 수량을 마크마다 한 번만 구한다. 계산식과 순서는 그대로다.
        cash = self.account.cash
        reserved = self.account.reserved
        open_positions = 0
        # `equity()` 와 같은 순서로 더한다 — sum() 은 0 에서 시작해 왼쪽부터 누적하고,
        # 현금은 마지막에 한 번 더한다. 순서를 바꾸면 마지막 자리가 달라진다.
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

    def send_order(self, symbol, kind, **arguments):
        """고정 전송 지연. 도착 예정 시각 이후 해당 종목의 첫 호가에서 처리한다."""
        state = self.positions[symbol]
        pending = state.setdefault("pending", {})
        if kind not in pending:
            pending[kind] = (self.now + self.order_latency, arguments)
            side = "BUY" if kind in {"entry", "cancel_buy"} else "SELL"
            self.log(state, "SEND_" + kind.upper(), quantity=arguments.get("quantity", 0),
                     price=arguments.get("price"), side=side)

    def deliver_orders(self, symbol):
        state = self.positions.get(symbol)
        if state is None:
            return
        for kind, (due, arguments) in list(state.get("pending", {}).items()):
            if self.positions.get(symbol) is not state:
                break
            if due > self.now:
                continue
            del state["pending"][kind]
            if kind == "entry":
                self.activate_entry(symbol, **arguments)
            elif kind == "cancel_buy":
                # 이미 끝난 매수 주문의 상태를 늦게 온 취소로 덮어쓰지 않는다.
                if state["buy"] is not None:
                    self.cancel_buy(symbol, **arguments, arrived=True)
            elif kind == "post_exit":
                if self.open_qty(state) > 0 and not state["market_exit"]:
                    self.post_exit(symbol, **arguments, arrived=True)
            elif kind == "market_exit":
                self.market_exit(symbol, **arguments, arrived=True)

    def cancel_buy(self, symbol, reason, *, arrived=False):
        state = self.positions[symbol]
        if self.order_latency and not arrived:
            self.send_order(symbol, "cancel_buy", reason=reason)
            return
        state.get("pending", {}).pop("entry", None)
        remaining = state["buy"].remaining if state["buy"] else 0
        self.account.release(state["row"]["order_id"])
        state["buy"] = None
        state["row"]["entry_order_terminal_status"] = reason
        self.log(state, reason, quantity=remaining)
        if state["row"]["executed_quantity"] <= 1e-10:
            self.positions.pop(symbol)
            self.position_revision += 1
        elif (reason != "CANCEL_FOR_EXIT" and state["job"].get("exit_posted_at_entry") and state["sell"] is None
              and not state["market_exit"] and not state.get("following") and self.open_qty(state) > 0):
            target = state["job"].get("exit_target_gross_bps")
            if target is None:
                # 매수 주문이 끝난 틱의 ASK1 에 보유 수량 전부를 바로 건다.
                state["row"]["exit_reason"] = "ask1_at_fill_queue"
                self.post_exit(symbol)
            else:
                # 진입가 +T 를 호가 눈금으로 올린 가격에 건다. 눈금은 그 틱 호가단 간격의 최솟값.
                book = self.books[symbol]
                raw = state["row"]["entry_price"] * (1.0 + float(target) / 10000.0)
                price = grid_up(raw, book["arrays"]["bid_price"][book["tick"]], book["arrays"]["ask_price"][book["tick"]])
                state["row"]["exit_reason"] = "target_limit_queue"
                self.post_exit(symbol, price=price)

    def buy(self, symbol, qty, price):
        if not np.isfinite(qty) or qty <= 0 or qty != int(qty):
            raise ValueError("매수 체결 수량은 양의 정수여야 한다")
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
            raise ValueError("매도 체결 수량은 양의 정수여야 한다")
        qty = int(qty)
        state = self.positions[symbol]
        row = state["row"]
        if qty > self.open_qty(state) + 1e-8:
            raise ValueError("보유 수량보다 많은 매도")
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
            # 기존 Refinement가 읽는 사후 경로 설명. 주문·선택 입력으로 사용하지 않는다.
            if row["fill_date"] == self.date:
                from ..evaluation import outcome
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

    def market_exit(self, symbol, reason, *, arrived=False, quantity=None):
        state = self.positions.get(symbol)
        if not state:
            return
        if self.order_latency and not arrived and not state["market_exit"]:
            self.send_order(symbol, "market_exit", reason=reason, quantity=self.open_qty(state))
            return
        if state["buy"] is not None:
            self.cancel_buy(symbol, "CANCEL_FOR_EXIT", arrived=True)
        state = self.positions.get(symbol)
        if not state:
            return
        if state["sell"] is not None:
            self.log(state, "CANCEL_EXIT", quantity=state["sell"].remaining, side="SELL")
        state["sell"] = None
        if not state["market_exit"]:
            state["market_remaining"] = self.open_qty(state) if quantity is None else min(quantity, self.open_qty(state))
        state["market_exit"] = True
        state["row"]["exit_reason"] = reason
        book = self.books[symbol]
        if book["bid_available"] is None:
            book["bid_available"] = book["arrays"]["bid_qty"][book["tick"]].astype(float).copy()
        fills, remaining = fill.market_fills(book["arrays"]["bid_price"][book["tick"]],
                                             book["bid_available"], state["market_remaining"])
        for qty, price in fills:
            self.sell(symbol, qty, price)
        state["market_remaining"] = remaining
        if remaining <= 1e-10:
            state["market_exit"] = False
        if remaining > 1e-10:
            self.log(state, "MARKET_REMAINDER", quantity=remaining, side="SELL")

    def _set_exit_levels(self, symbol, state, price):
        """카탈로그 청산(틱·스프레드 단위)을 이 포지션의 가격으로 바꿔 둔다. 첫 체결 순간 한 번.

        추적: 최고 ASK1 에서 n틱(원) 내려오면. 손절: 진입가 − max(m×진입 순간 스프레드, 최소 틱) (bp).
        호가 간격을 못 재면(호가단이 모두 비어 있음) 틱 기준은 쓰지 않는다 — 추적은 발동하지 않고
        손절은 스프레드 배수만 쓴다.
        """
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
            floor_bps = max(floor_bps, float(job.get("exit_stop_min_bps") or 0.0))   # 최소 거리 (한국 0.5%)
            state["stop_bps"] = -max(float(multiple) * spread_bps, floor_bps)

    def fee_for(self, symbol):
        """그 종목의 왕복 수수료(비율). 표에 없으면 계좌 단위 값."""
        return self.fee_by_symbol.get(symbol, self.fee)

    @staticmethod
    def stop_level(state):
        """이 포지션의 가격 손절선(gross bp). 카탈로그 청산이면 포지션별 값, 아니면 프로필 bp."""
        return state.get("stop_bps", state["job"].get("stop_gross_bps"))

    def follow_emergency(self, symbol):
        """ASK1_FOLLOW 중 비상 손절. 진입가 대비 손절선의 N배(카탈로그 2배)까지 떨어지면 시장가."""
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
        """하한 청산 — 가격 손절 · 시간 손절 · 매도 지정가 만료. 기본은 시장가.

        job 에 `exit_lower_follow_seconds` 가 있으면(카탈로그 ASK1_FOLLOW) 먼저 그 틱 ASK1 에 매도
        지정가를 걸고, ASK1 이 바뀔 때마다 새 ASK1 로 다시 건다. 그 시간 안에 못 팔면 시장가.
        따라가는 동안 손절을 다시 걸지 않는다. 청산 사유는 `<원래 사유>_ask1_follow` 또는
        `<원래 사유>_follow_timeout_bid_depth` 라 "stop" 접두어 판정은 그대로 동작한다.
        """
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
        # 장 마감 정리 중이면 따라가기도 시장가 정리 시각을 넘기지 않는다
        state["exit_deadline"] = deadline if self.follow_cap is None else min(deadline, self.follow_cap)
        self.post_exit(symbol, reprice=True)

    def session_flatten(self, market, base):
        """장 마감 규칙. 대기 매수를 빼고 보유를 정리한다. market 이면 남은 수량을 시장가로(뒤 틱마다 재시도)."""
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
        """매도 지정가가 제시간에 안 팔렸다. ASK1_FOLLOW 중이었으면 시장가로 끝내고, 아니면 하한 청산."""
        state = self.positions.get(symbol)
        if not state:
            return
        if state.get("following"):
            self.market_exit(symbol, f'{state["follow_base"]}_follow_timeout_bid_depth')
        else:
            self.lower_exit(symbol, "exit_limit_timeout")

    def post_exit(self, symbol, *, reprice=False, price=None, arrived=False, quantity=None):
        state = self.positions[symbol]
        if self.order_latency and not arrived:
            self.send_order(symbol, "post_exit", reprice=reprice,
                            price=self.books[symbol]["ask"] if price is None else float(price),
                            quantity=self.open_qty(state))
            return
        if state["buy"] is not None:
            self.cancel_buy(symbol, "CANCEL_FOR_EXIT", arrived=True)
        book, job = self.books[symbol], state["job"]
        quantity = self.open_qty(state) if quantity is None else min(quantity, self.open_qty(state))
        if quantity <= 0:
            return
        if not reprice:
            state["exit_deadline"] = min(state["hold_deadline"], self.now + float(job.get("exit_limit_rest_seconds") or 60))
        if self.order_latency and state["exit_deadline"] <= self.now:
            self.limit_timeout(symbol)
            return
        if state["sell"] is not None:
            self.log(state, "REPRICE_CANCEL", quantity=state["sell"].remaining, side="SELL")
        if price is None:
            order = fill.LimitOrder.post(book["arrays"], book["tick"], fill.SELL, quantity,
                max_seconds=max(0.0, state["exit_deadline"] - self.now), max_ticks=2**31-1)
        else:
            # 지정한 가격에 건다. 그 가격에 매도 호가단이 있으면 그 잔량 뒤에 서고, 없으면 내 주문뿐이다.
            tick = book["tick"]
            levels = book["arrays"]["ask_price"][tick]
            at = np.flatnonzero(levels == float(price))
            depth = float(book["arrays"]["ask_qty"][tick, at[0]]) if len(at) else 0.0
            previous_depth = depth if book["ask"] == float(price) else np.nan
            order = fill.LimitOrder(fill.SELL, float(price), quantity, quantity, fill.DEFAULT_QFRAC * depth,
                                    previous_depth, tick, float(book["arrays"]["time_s"][tick]) +
                                    max(0.0, state["exit_deadline"] - self.now), 2**31-1)
        state["sell"] = order
        self.timer(state["exit_deadline"], symbol, "sell", order)
        self.log(state, "POST_EXIT", quantity=order.quantity, price=order.price, side="SELL")
        if arrived and self.order_latency:
            self.cross_limit(symbol, order)

    def cross_limit(self, symbol, order):
        """도착한 지정가가 반대 호가를 넘으면 지정 가격 이내 잔량만 소비한다."""
        book = self.books[symbol]
        prefix = "ask" if order.side == fill.BUY else "bid"
        if book[f"{prefix}_available"] is None:
            book[f"{prefix}_available"] = book["arrays"][f"{prefix}_qty"][book["tick"]].astype(float).copy()
        prices = book["arrays"][f"{prefix}_price"][book["tick"]]
        allowed = prices <= order.price if order.side == fill.BUY else prices >= order.price
        available = book[f"{prefix}_available"]
        eligible = np.where(allowed, available, 0.0)
        before = eligible.copy()
        executions, remaining = fill.market_fills(prices, eligible, order.remaining)
        available -= before - eligible
        order.remaining = remaining
        for qty, price in executions:
            if order.side == fill.BUY:
                self.buy(symbol, qty, price)
            else:
                self.sell(symbol, qty, price)
        if remaining == 0:
            order.status = fill.FILLED
            if symbol in self.positions:
                if order.side == fill.BUY:
                    self.cancel_buy(symbol, fill.FILLED, arrived=True)
                else:
                    self.positions[symbol]["sell"] = None

    def priority_score(self, prepared, tick):
        """신호 강도. 우선순위 feature 값을 관측 범위(p1~p99)로 0~1 에 놓고 평균한다.

        범위 밖은 0·1 로 자른다. 값이 없거나 범위를 모르는 feature 는 뺀다. 재는 feature 는
        계약의 `priority_features` 이고, 없으면 카탈로그 기본값이다.
        """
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

    def member(self, prepared, tick):
        """조합 전략: 이 틱에 신호를 낸 구성 규칙 중 강도가 가장 큰 것. 같으면 먼저 넣은 것."""
        firing = [m for m in prepared["members"] if m["signal"][tick]]
        return max(firing, key=lambda m: self.priority_score(m, tick))

    def slots_full(self, priority):
        """자리가 찼고, 뺄 수 있는 약한 대기 주문도 없는가.

        `post_entry` 의 자리 싸움과 **같은 판정**이다. 행을 만들기 전에 미리 물어보려고 뗐다.
        """
        if priority is None or self.max_open_orders is None:
            return False
        if len(self.positions) < self.max_open_orders:
            return False
        for state in self.positions.values():
            if state["buy"] is None or state["row"]["executed_quantity"] > 1e-10:
                continue
            score = state["row"].get("priority_score")
            if score is not None and score < priority:
                return False          # 이 대기 주문을 빼고 들어갈 수 있다
        return True

    @staticmethod
    def entry_limit_price(book, job):
        """진입 지정가. 전략이 진입 가격 카탈로그(`catalog.ENTRY_PRICES`)에서 고른 자리, 없으면 BID1.

        칸은 그 틱 호가단 간격(`tick_size_won`). BID1+1 은 스프레드가 두 칸 이상일 때만 안쪽에 서고,
        한 칸이면 들어갈 자리가 없어 BID1 에 선다. 호가 간격을 못 재면 BID1.
        """
        choice = ((job.get("contract") or {}).get("entry_program") or {}).get("entry_price")
        if choice in (None, "BID1"):
            return book["bid"]
        if choice == "ASK1":
            return book["ask"]
        arrays, tick = book["arrays"], book["tick"]
        tick_won = tick_size_won(arrays["bid_price"][tick], arrays["ask_price"][tick])
        if not np.isfinite(tick_won):
            return book["bid"]
        price = book["bid"] + catalog.ENTRY_PRICE_TICKS[choice] * tick_won
        if price >= book["ask"] - 1e-9 or price <= 0:
            return book["bid"]
        return float(price)

    def post_entry(self, symbol, prepared, priority=None):
        book, job = self.books[symbol], prepared["job"]
        tick = book["tick"]
        equity = self.equity()
        target = equity * self.fraction if self.fraction is not None else self.notional
        price = self.entry_limit_price(book, job) if job["limit_entry"] else book["ask"]
        quantity = max(0, int(target / price))
        # 자리가 없어 아무 일도 일어나지 않는 시도는 **행을 만들지 않는다.** 계좌에 영향이
        # 없는데도 결정 시점 feature 80여 개를 복사한 행이 쌓여, 틱이 촘촘한 미국장에서
        # 계약 하나가 2,300만 행 47GB 가 됐다 — 탐색 시도 18개 중 16개가 그것으로 죽었다.
        # 대신 종목-일별로 횟수를 센다. 한 주도 못 사는 경우는 예전처럼 행으로 남긴다.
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
        if "pattern_match" in prepared:
            match = prepared["pattern_match"][tick]
            row["pattern_match"] = bool(match) if match >= 0 else None
        if "member_id" in job:
            row["member_id"] = job["member_id"]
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
        # 한 주도 못 사는 신호는 자리 싸움 전에 거절한다. 교체 뒤에 거절하면 대기 주문만 빼고 자리를 비운다
        # (priority_rationing_20260914: 가격 순서 강도에서 100만원 넘는 종목이 강도 1등으로 대기 주문을 뺐다).
        if quantity == 0:
            row["entry_order_terminal_status"] = "REJECTED_BELOW_ONE_SHARE"
            self.log(state, "REJECTED_BELOW_ONE_SHARE", price=price)
            return
        if (priority is not None and self.max_open_orders is not None
                and len(self.positions) >= self.max_open_orders):
            # 자리가 찼다. 더 약한 대기 주문(미체결)이 있으면 그것을 빼고 들어간다. 체결된 포지션은 안 건드린다.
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
            if weakest[1] in self.positions:
                row["entry_order_terminal_status"] = "REJECTED_SLOTS_FULL"
                self.log(state, "REJECTED_SLOTS_FULL", price=price)
                return
        if quantity == 0:
            row["entry_order_terminal_status"] = "REJECTED_BELOW_ONE_SHARE"
            self.log(state, "REJECTED_BELOW_ONE_SHARE", price=price)
            return
        # 지정가는 정수 수량의 실제 대금만 예약. 시장가는 호가별 가격 상승에 대비한다.
        budget = quantity * price if job["limit_entry"] else target
        if not self.account.reserve(row["order_id"], budget * (1 + self.fee_for(symbol))):
            # 자리 찬 시도처럼 행을 지우고 종목-일별로 센다. 계좌는 그대로다. 정제 자식이 2일에
            # 현금 부족 거절 461만 행을 쌓아 worker 16개가 435GB 를 먹었다 (2026-10-25)
            self.rows.pop()
            key = (symbol, self.date)
            self.skipped_insufficient_cash[key] = self.skipped_insufficient_cash.get(key, 0) + 1
            return
        state.update(job=job, buy=None, sell=None, market_exit=False,
                     hold_deadline=float("inf"), peak=book["ask"], prepared=prepared)
        self.positions[symbol] = state
        self.position_revision += 1
        self.log(state, "RESERVE", quantity=quantity, price=price)
        row.update(entry_send_time=self.now, entry_arrival_time=None, entry_arrival_tick=None,
                   entry_limit_price=price if job["limit_entry"] else None)
        if self.order_latency:
            self.send_order(symbol, "entry", quantity=quantity, price=price, target=target)
        else:
            self.activate_entry(symbol, quantity=quantity, price=price, target=target)

    def activate_entry(self, symbol, *, quantity, price, target):
        state, book = self.positions[symbol], self.books[symbol]
        job, row, tick = state["job"], state["row"], book["tick"]
        row.update(entry_arrival_time=self.now, entry_arrival_tick=tick)
        if job["limit_entry"]:
            levels = book["arrays"]["bid_price"][tick]
            at = np.flatnonzero(levels == price)
            depth = max(0.0, float(book["arrays"]["bid_qty"][tick, at[0]])) if len(at) else 0.0
            previous_depth = depth if book["bid"] == price else np.nan
            order = fill.LimitOrder(fill.BUY, price, quantity, quantity, fill.DEFAULT_QFRAC * depth,
                previous_depth, tick, float(book["arrays"]["time_s"][tick]) + float(job["entry_max_rest_seconds"]),
                int(job["entry_max_rest_ticks"]))
            state["buy"] = order
            self.timer(self.now + float(job["entry_max_rest_seconds"]), symbol, "buy", order)
            self.log(state, "POST_ENTRY", quantity=quantity, price=price)
            # ASK1 에 건 매수(진입 가격 카탈로그)는 지연이 없어도 바로 반대 호가를 먹는다
            if self.order_latency or price >= book["ask"]:
                self.cross_limit(symbol, order)
        else:
            if book["ask_available"] is None:
                book["ask_available"] = book["arrays"]["ask_qty"][tick].astype(float).copy()
            executions, _ = fill.market_fills(book["arrays"]["ask_price"][tick],
                                              book["ask_available"], quantity, max_notional=target)
            for qty, px in executions:
                self.buy(symbol, qty, px)
            self.cancel_buy(symbol, "MARKET_IOC_END", arrived=True)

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
        # 상태 청산: 산 이유가 사라졌다(식이 참). 체결 틱 다음부터, 같은 날 배열에서만 본다
        # `state_exit` 는 상한이다. 포지션 비교(진입가 대비 %·보유 초)가 있으면 프로그램으로 실제 값을 푼다
        state_exit = prepared.get("state_exit")
        if (state_exit is not None and row["fill_date"] == self.date
                and book["tick"] > row["fill_tick"] and bool(state_exit[book["tick"]])):
            program = prepared.get("state_exit_program")
            if program is None or contract.state_exit_at(
                    program, book["tick"], (book["bid"] / row["entry_price"] - 1.0) * 100.0,
                    self.now - row["fill_time"]):
                self.lower_exit(symbol, "state_exit_bid_depth")
                return
        if row["fill_date"] == self.date:
            if prepared.get("legacy_program"):
                from .. import legacy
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
                   trail_bps, trail_won, hold_deadline, sell_price):
        """종목마다 커널이 건너뛸 수 있는지 등급을 매긴다.

        **의심스러우면 GATE_ALWAYS 다.** 커널이 건너뛴 호가에서 실제로 무슨 일이 일어났어야 했다면
        원장이 조용히 달라진다. 반대로 너무 자주 넘기면 느려질 뿐이다 — 그쪽으로만 틀린다.

        GATE_HOLDING(건너뛰기 가능) 조건: 수량을 들고 있고, 대기 주문이 없고, 따라가기 중이 아니고,
        청산 규칙(격자 셀)·legacy 프로그램이 없고, 손절·추적·만기를 숫자로 표현할 수 있을 때.
        """
        gate.fill(GATE_INACTIVE)
        skip_allowed = os.environ.get("FRAMEWORK_KERNEL_GATE", "1") != "0"
        for symbol, state in self.positions.items():
            sid = symbol_ids.get(symbol)
            if sid is None:
                continue
            gate[sid] = GATE_ALWAYS
            # 최고 ASK1 은 등급과 무관하게 지금 포지션의 값으로 맞춘다. 안 맞추면 같은 종목의
            # **이전 포지션** 최고가가 배열에 남아 새 포지션으로 새어 들어간다 — 그러면 "20bp 하락"
            # 이 즉시 성립해 진입하자마자 청산된다 (실측: 보유 중앙 48.3초 → 1.1초, 체결 233 → 2,994).
            peak[sid] = float(state["peak"])
            row, job = state["row"], state["job"]
            quantity = self.open_qty(state)
            sell = state["sell"]
            if (skip_allowed and sell is not None and quantity > 1e-10 and not state["market_exit"]
                    and not state.get("following") and not state.get("pending") and state["buy"] is None
                    and not job.get("exit_rule") and not (state.get("prepared") or {}).get("legacy_program")
                    and row.get("fill_date") == self.date and state.get("hold_deadline") is not None
                    and not job.get("exit_reprice_on_best_ask_change", True)
                    and job.get("trailing_drawdown_gross_bps") is None and state.get("trailing_won") is None
                    and sell.status == "OPEN" and not np.isfinite(sell.previous_depth)):
                stop = self.stop_level(state)
                if stop is None or stop < 0.0:
                    gate[sid] = GATE_RESTING
                    entry_price[sid] = float(row["entry_price"])
                    stop_gross[sid] = float(stop) if stop is not None else 0.0
                    hold_deadline[sid] = float(state["hold_deadline"])
                    sell_price[sid] = float(sell.price)
                continue
            if (quantity <= 1e-10 or state["market_exit"] or state.get("following")
                    or state.get("pending")
                    or state["buy"] is not None or state["sell"] is not None
                    or job.get("exit_rule") or (state.get("prepared") or {}).get("legacy_program")
                    or row.get("fill_date") != self.date):
                continue
            deadline = state.get("hold_deadline")
            if deadline is None:
                continue
            stop = self.stop_level(state)
            if stop is not None and stop >= 0.0:
                continue            # 손절선이 0 이상이면 숫자 규약(<0)으로 표현 못 한다
            trailing = job.get("trailing_drawdown_gross_bps")
            won = state.get("trailing_won")
            if won is None and trailing is None:
                continue            # 추적이 없으면 발동 판정을 커널이 못 한다
            if not skip_allowed:
                continue          # FRAMEWORK_KERNEL_GATE=0 → 전부 GATE_ALWAYS = 게이트 이전 동작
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
        symbols, order, starts, clock, quote_ids, quote_ticks, quote_bids, quote_asks, _, quote_buy_max, last_quote = \
            _quote_timeline(date, prepared_by_symbol)
        signal = (np.concatenate([prepared_by_symbol[s]["signal"] for s in symbols])[order]
                  if symbols else np.empty(0, dtype=np.bool_))
        # 상태 청산식. 없는 종목은 늘 거짓이다
        state_exits = (np.concatenate([prepared_by_symbol[s].get("state_exit", np.zeros(len(prepared_by_symbol[s]["signal"]), dtype=np.bool_))
                                       for s in symbols])[order]
                       if symbols else np.empty(0, dtype=np.bool_))
        # Missing symbols may carry an unliquidated position from the previous day.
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
        sell_price = np.full(len(symbols), np.inf, dtype=np.float64)
        slot_skips = np.zeros(len(symbols), dtype=np.int64)
        skip_buf = np.zeros(len(symbols) + 1, dtype=np.int64)
        cash_skips = np.zeros(len(symbols), dtype=np.int64)
        skip_allowed = os.environ.get("FRAMEWORK_KERNEL_GATE", "1") != "0"
        entry_cutoff = (base + self.close_guard["entry_cutoff_s"]
                        if skip_allowed and self.close_guard is not None else np.inf)
        # 고정 금액 계좌에서만: 그 금액 이하 가격이면 어떤 진입 자리로도 한 주 이상이다
        skip_price_cap = (self.notional if skip_allowed and self.fraction is None and self.max_open_orders is not None
                          else -np.inf)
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
            # 게이트는 **매번** 다시 잰다. `position_revision` 은 포지션이 생기고 사라질 때만 오르는데,
            # 매도 지정가 게시(`post_exit`)·따라가기 전환·만기 변경은 그것을 올리지 않는다. 한 번만
            # 재면 낡은 등급으로 건너뛰어 대기 주문이 체결될 호가를 놓친다 (실측: 체결 47 → 1,773).
            # 열린 포지션은 자리 수(기본 10) 이하라 매번 재도 싸다.
            self._fill_gate(symbols, symbol_ids, gate, peak, entry_price, stop_gross,
                            trail_bps, trail_won, hold_deadline, sell_price)
            # `slots_full` 과 같은 판정을 어떤 강도에도: 자리가 찼고, 강도가 있는 미체결 대기 주문이 하나도 없다
            entries_blocked = (self.max_open_orders is not None and len(self.positions) >= self.max_open_orders
                               and not any(s["buy"] is not None and s["row"]["executed_quantity"] <= 1e-10
                                           and s["row"].get("priority_score") is not None
                                           for s in self.positions.values()))
            # 자리가 남았을 때만 (꽉 찼으면 약한 대기 주문을 빼는 길이 상태를 바꾼다). 종목별 수수료가 있으면 끈다
            cash_check = (skip_price_cap > 0 and not self.fee_by_symbol and self.max_open_orders is not None
                          and len(self.positions) < self.max_open_orders)
            cursor, first, stop, written, now, kind = _advance_quotes(
                cursor, starts, clock, quote_ids, quote_bids, quote_asks, signal, active_symbols,
                held, quantities, last_bid,
                self.account.cash, self.account.reserved,
                self.timers[0][0] if self.timers else float("inf"), self.curve.buffer(date), event_quotes,
                gate, peak, entry_price, stop_gross, trail_bps, trail_won, hold_deadline,
                last_index, state_exits, quote_buy_max, last_quote, sell_price,
                entries_blocked, entry_cutoff, skip_price_cap, slot_skips, skip_buf,
                cash_check, self.account.available, float(self.fee), cash_skips)
            self.curve.advance(written)
            self.now = now
            # 커널이 만진 두 가지를 Python 으로 되돌린다. 둘 다 안 하면 조용히 결과가 달라진다.
            #  · 최고 ASK1 — 뒤처지면 추적 발동을 놓친다
            #  · 호가 장부 — `mark()` 와 타이머 청산이 이 값을 읽는다. 커널이 건너뛴 호가에서
            #    낡은 채로 두면 equity 곡선과 청산 가격이 어긋난다 (실측: 3,238행 중 10행·MDD).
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
            # 기존 매도 체결 대금부터 가용 현금에 반영한다.
            for symbol, i, p in batch:
                state = self.positions.get(symbol)
                if not state:
                    continue
                if state.get("following") and self.follow_emergency(symbol):
                    if not self.order_latency:
                        continue
                stop = self.stop_level(state)
                if (not state.get("following") and state["sell"] is not None and self.open_qty(state) > 0
                        and stop is not None and (self.books[symbol]["bid"] / state["row"]["entry_price"] - 1) * 10000 <= stop):
                    self.lower_exit(symbol, "stop_bid_depth")
                    if not self.order_latency:
                        continue
                if state["market_exit"]:
                    self.market_exit(symbol, state["row"].get("exit_reason", "market_retry"))
                elif state["sell"] is not None:
                    order = state["sell"]
                    if self.order_latency:
                        qty = order.advance(p["arrays"], i)
                        if qty > 0:
                            self.sell(symbol, qty, order.price)
                        if symbol not in self.positions:
                            continue
                        if order.status == fill.FILLED:
                            state["sell"] = None
                            continue
                        if order.status != "OPEN":
                            self.limit_timeout(symbol)
                            continue
                    if (self.books[symbol]["ask"] != order.price
                            and (state["job"].get("exit_reprice_on_best_ask_change", True) or state.get("following"))):
                        self.post_exit(symbol, reprice=True)
                    elif not self.order_latency:
                        qty = order.advance(p["arrays"], i)
                        if qty > 0:
                            self.sell(symbol, qty, order.price)
                        if symbol in self.positions and order.status not in {"OPEN", fill.FILLED}:
                            self.limit_timeout(symbol)
            for symbol, i, p in batch:
                state = self.positions.get(symbol)
                if (state and self.order_latency and state["job"]["cancel_when_entry_signal_false"]
                        and (state["buy"] is not None or "entry" in state.get("pending", {}))
                        and not bool(state["prepared"]["entry_condition"][i])):
                    self.cancel_buy(symbol, fill.SIGNAL_LOST)
                if state and state["buy"] is not None:
                    order = state["buy"]
                    active = not state["job"]["cancel_when_entry_signal_false"] or bool(state["prepared"]["entry_condition"][i])
                    qty = order.advance(p["arrays"], i, active=True if self.order_latency else active)
                    if qty > 0:
                        self.buy(symbol, qty, order.price)
                    if order.status != "OPEN":
                        self.cancel_buy(symbol, order.status, arrived=True)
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
                    self.cancel_buy(symbol, fill.TIMEOUT, arrived=True)
                elif kind == "sell" and state["sell"] is token:
                    self.limit_timeout(symbol)
                elif kind == "hold" and state["row"] is token:
                    self.lower_exit(symbol, "horizon_bid_depth")
            for symbol, _, _ in batch:
                self.deliver_orders(symbol)
            candidates = []
            for symbol, i, p in batch:
                if bool(p["signal"][i]):
                    if symbol in self.positions or self.closed_at.get(symbol) == (date, i):
                        p["blocked"] += 1
                    else:
                        candidates.append((symbol, i, self.member(p, i) if "members" in p else p))
            if (candidates and self.close_guard is not None
                    and now >= base + self.close_guard["entry_cutoff_s"]):
                candidates = []          # 장 마감 규칙: 진입 마감 뒤 새 주문을 내지 않는다
            if self.max_open_orders is None:
                for symbol, i, p in candidates:
                    self.post_entry(symbol, p)
            else:
                # 같은 틱의 신호는 강도순으로 게시한다. 같은 강도면 종목 코드순.
                scored = sorted(((self.priority_score(p, i), symbol, p) for symbol, i, p in candidates),
                                key=lambda item: (-item[0], item[1]))
                for score, symbol, p in scored:
                    self.post_entry(symbol, p, priority=score)
        for sid in np.flatnonzero(slot_skips[:len(symbols)]):
            key = (symbols[sid], date)
            self.skipped_slots_full[key] = self.skipped_slots_full.get(key, 0) + int(slot_skips[sid])
        for sid in np.flatnonzero(cash_skips[:len(symbols)]):
            key = (symbols[sid], date)
            self.skipped_insufficient_cash[key] = self.skipped_insufficient_cash.get(key, 0) + int(cash_skips[sid])
        # 없는 유동성으로 강제 체결하지 않는다. 남은 보유는 다음 평가일로 넘긴다.
        for symbol in list(self.positions):
            state = self.positions[symbol]
            if state["buy"] is not None:
                self.cancel_buy(symbol, fill.END_OF_DATA, arrived=True)
            elif "entry" in state.get("pending", {}):
                self.cancel_buy(symbol, "END_OF_DATA_BEFORE_ARRIVAL", arrived=True)
            if symbol in self.positions:
                self.market_exit(symbol, "session_end_bid_depth")
        self.timers.clear()
        self.follow_cap = None
        closing = self.equity()
        self.daily.append({"date": date, "equity_krw": closing,
                           "return": closing / opening - 1 if opening > 0 else 0.0})
        self.mark()

    def release_inputs(self):
        """준비 입력(공유 메모리)을 더 이상 붙들지 않게 한다. 날짜를 나눠 돌릴 때 쓴다.

        엔진은 종목마다 그 날의 배열을 `books[symbol]["arrays"]` 로 들고 있다. 하루치를 버리고
        다음 날을 올리려면 그 참조를 놓아야 한다. **보유 중인 종목은 놓지 않는다** — 다음 날
        그 종목의 호가가 없으면 시장가 청산이 이 배열의 잔량을 그대로 읽기 때문이다.

        포지션이 없는 종목은 스칼라(마지막 매수·매도 호가)만 남긴다. 그 값은 다음 날 시작
        평가에만 쓰이고, 배열이 필요한 일(주문 게시·체결)은 그 날 호가가 와서 장부가 다시
        채워진 뒤에만 일어난다.
        """
        for symbol, book in list(self.books.items()):
            if symbol in self.positions or "arrays" not in book:
                continue
            self.books[symbol] = {"tick": 0, "bid": book["bid"], "ask": book["ask"],
                                  "bid_available": None, "ask_available": None}
        _TIMELINES.clear()

    def input_owners(self, owner):
        """아직 붙들고 있는 준비 입력의 주인(공유 메모리 폴더) 이름."""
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
        returns = np.asarray([d["return"] for d in self.daily])
        std = float(returns.std(ddof=1)) if len(returns) >= 2 else 0.0
        closed = [r for r in self.rows if r["status"] == "FILLED"]
        pnls = [r["net_pnl_krw"] for r in closed]
        complete = not self.positions and not incomplete
        if complete and not np.isclose(sum(pnls), equity - self.initial, atol=1e-5, rtol=1e-10):
            raise ValueError("체결 장부와 계좌 손익 불일치")
        if self.account.reserved > 1e-7:
            raise ValueError("종료 후 예약 현금이 남았다")
        return {"schema": "canonical_portfolio.v1", "state": "COMPLETE" if complete else "INCOMPLETE",
            "contract_id": self.contract_id, "dates": list(dates), "initial_cash_krw": self.initial,
            "notional_krw": self.notional if self.fraction is None else None, "equity_fraction": self.fraction,
            "ending_equity_krw": equity, "ending_cash_krw": self.account.cash,
            "net_pnl_krw": equity - self.initial, "total_return": equity / self.initial - 1,
            "max_drawdown": self.curve.max_drawdown(),
            **_sharpe(returns),
            "fills": len(closed), "entry_filled_orders": sum(r["executed_quantity"] > 0 for r in self.rows),
            "partial_entries": sum(r["executed_quantity"] > 0 and r["executed_quantity"] < r["order_qty"] - 1e-8 for r in self.rows),
            "skipped_insufficient_cash": int(sum(self.skipped_insufficient_cash.values())),
            "skipped_below_one_share": sum(r["entry_order_terminal_status"] == "REJECTED_BELOW_ONE_SHARE" for r in self.rows),
            # 자리가 없어 놓친 신호. 행이 없으므로 여기서만 보인다 — 이 수가 체결 수보다 훨씬
            # 크면 전략이 자기 자리 한계에 막혀 있다는 뜻이다
            "skipped_slots_full": int(sum(self.skipped_slots_full.values())),
            "open_positions": {symbol: self.open_qty(s) for symbol, s in self.positions.items()},
            "max_concurrent_positions": self.max_positions, "max_reserved_krw": self.max_reserved,
            "mean_net_pnl_krw": float(np.mean(pnls)) if pnls else None,
            "median_net_pnl_krw": float(np.median(pnls)) if pnls else None,
            "win_rate": float(np.mean(np.asarray(pnls) > 0)) if pnls else None,
            # 고르는 점수. 가장 많이 번 체결 3건을 뺀 net — 몇 건의 대박에 기댄 칸이 1등이 못 되게.
            # 체결이 3건 이하면 잴 수 없다 (None)
            "net_pnl_krw_without_top3": (float(equity - self.initial - sum(sorted(pnls, reverse=True)[:3]))
                                         if complete and len(pnls) > 3 else None),
            "daily_returns": self.daily, "accounting_identity_ok": complete,
            "objective": {"metric": "net_pnl_krw", "direction": "maximize",
                          "value": equity - self.initial if complete else None},
            "assumptions": {"fractional_shares": False, "quantity_rounding": "floor",
                "cost_timing": "round_trip_at_entry_fill",
                "valuation": "BID1", "annual_trading_days": 252, "risk_free_rate": 0,
                "same_time_order": "observed_quotes_then_sells_then_buys_then_expiry_then_symbol_code_entries",
                "market_remainder": "retry_on_next_quote_and_mark_open_if_unliquidated",
                "queue_unexplained_fill_fraction": fill.DEFAULT_UNEXPLAINED_FILL_FRACTION,
                "queue_depth_depletion_rule": fill.DEPTH_DEPLETION_RULE,
                "order_latency_ms": self.order_latency_ms,
                "order_arrival": "first_symbol_quote_at_or_after_send_plus_latency_after_observed_trades",
                "limit_price": "fixed_at_send",
                "order_expiry": "exchange_clock_from_arrival",
                "market_impact": "historical_snapshots_unchanged"}}


def _sharpe(returns: np.ndarray) -> dict[str, Any]:
    """연율 Sharpe. 일별 수익이 적으면 값을 내지 않는다.

    전에는 이틀치 일별 수익 2개로 표준편차를 내고 sqrt(252) 를 곱했다. 자유도 1 이라
    "이틀 다 비슷하게 벌었다"가 Sharpe 265 로 찍혔다. 연율 Sharpe 의 표준오차는 대략
    1/sqrt(관측 수)라 달력 길이가 짧으면 어떤 틱 수로도 줄지 않는다 — 그래서 값을 감춘다.
    발굴 구간이 짧을 때 쓸 지표는 체결당 net 과 그 군집 표준오차다(`metrics.Metrics`).
    """
    count = len(returns)
    std = float(returns.std(ddof=1)) if count >= 2 else 0.0
    if count < SHARPE_MIN_OBSERVATIONS:
        reason = f"fewer_than_{SHARPE_MIN_OBSERVATIONS}_days"
    elif std <= 0.0:
        reason = "zero_variance"
    else:
        reason = None
    return {"sharpe": float(returns.mean() / std * np.sqrt(252)) if reason is None else None,
            "sharpe_observations": count,
            "sharpe_unavailable_reason": reason,
            "sharpe_min_observations": SHARPE_MIN_OBSERVATIONS}
