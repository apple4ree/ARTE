"""한 종목-일의 호가·체결 배열(`Book`)과 feature 계산에 쓰는 공용 계산."""

from __future__ import annotations

import dataclasses
import numbers
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Mapping, Sequence
import numpy as np
from numba import njit
from ..config import FEE_BPS, sha256_json
from .data import DataCapabilities, EPS, SESSION_OPEN_SECONDS


# ---- 호가에서 매번 다시 만들던 중간값 -----------------------------------------

class Book:
    """한 종목-일의 공통 중간값. 구 코드는 분기마다 이 8줄을 다시 썼다."""

    __slots__ = ("data", "n", "bid_price", "ask_price", "bid_qty", "ask_qty",
                 "bid1", "ask1", "mid", "l1_total", "_microprice", "_tick_won", "_capabilities")

    def __init__(self, data: Mapping[str, np.ndarray]) -> None:
        self.data = data
        self.bid_price = np.asarray(data["bid_price"], dtype=float)
        self.ask_price = np.asarray(data["ask_price"], dtype=float)
        raw_bid_qty = np.asarray(data["bid_qty"], dtype=float)
        raw_ask_qty = np.asarray(data["ask_qty"], dtype=float)
        # 음수·비유한 잔량은 0 으로. 그대로 두면 합이 오염된다.
        self.bid_qty = np.where(np.isfinite(raw_bid_qty) & (raw_bid_qty >= 0), raw_bid_qty, 0.0)
        self.ask_qty = np.where(np.isfinite(raw_ask_qty) & (raw_ask_qty >= 0), raw_ask_qty, 0.0)
        self.n = len(self.bid_price)
        self.bid1 = self.bid_price[:, 0]
        self.ask1 = self.ask_price[:, 0]
        self.mid = (self.bid1 + self.ask1) / 2.0
        self.l1_total = self.bid_qty[:, 0] + self.ask_qty[:, 0]
        self._microprice: np.ndarray | None = None
        self._tick_won: np.ndarray | None = None
        self._capabilities: DataCapabilities | None = None

    @property
    def microprice(self) -> np.ndarray:
        """잔량 가중 중간가. 잔량이 없으면 mid 로 둔다."""
        if self._microprice is None:
            self._microprice = np.divide(
                self.ask1 * self.bid_qty[:, 0] + self.bid1 * self.ask_qty[:, 0],
                self.l1_total, out=self.mid.copy(), where=self.l1_total > 0)
        return self._microprice

    @property
    def tick_won(self) -> np.ndarray:
        """틱마다 호가 한 칸(원). 칸 수 feature 들이 `tick_size_won_arrays` 한 번 계산을 나눠 쓴다."""
        if self._tick_won is None:
            self._tick_won = tick_size_won_arrays(self.bid_price, self.ask_price)
        return self._tick_won

    @property
    def capabilities(self) -> DataCapabilities:
        if self._capabilities is None:
            self._capabilities = DataCapabilities.from_arrays(self.data)
        return self._capabilities

    @property
    def has_trades(self) -> bool:
        return self.capabilities.has_trade_classification

    def empty(self, fill: float = np.nan) -> np.ndarray:
        return np.full(self.n, fill, dtype=float)


# ---- 계산 도우미 --------------------------------------------------------------

def rolling_sum(values: np.ndarray, window: int) -> np.ndarray:
    """과거 `window` 틱(현재 포함)의 합. 앞부분은 있는 만큼만."""
    cumulative = np.concatenate(([0.0], np.cumsum(np.asarray(values, dtype=float))))
    n = len(values)
    start = np.maximum(np.arange(n) + 1 - int(window), 0)
    return cumulative[np.arange(n) + 1] - cumulative[start]


def rolling_zscore(values: np.ndarray, *, window: int, min_observations: int) -> np.ndarray:
    """인과적 z-score. 현재 틱을 포함하고 이후는 보지 않는다."""
    x = np.asarray(values, dtype=float)
    valid = np.isfinite(x)
    filled = np.where(valid, x, 0.0)
    prefix = np.concatenate(([0.0], np.cumsum(filled)))
    prefix_sq = np.concatenate(([0.0], np.cumsum(filled * filled)))
    counts = np.concatenate(([0], np.cumsum(valid.astype(np.int64))))
    indices = np.arange(len(x), dtype=np.int64)
    starts = np.maximum(0, indices - int(window) + 1)
    count = counts[indices + 1] - counts[starts]
    safe = np.maximum(count, 1)
    mean = (prefix[indices + 1] - prefix[starts]) / safe
    variance = np.maximum((prefix_sq[indices + 1] - prefix_sq[starts]) / safe - mean * mean, 0.0)
    usable = valid & (count >= int(min_observations)) & (variance > EPS)
    out = np.zeros(len(x), dtype=float)
    out[usable] = (x[usable] - mean[usable]) / np.sqrt(variance[usable])
    return out


@njit(cache=True)
def _depth_ofi(bid_price, ask_price, bid_qty, ask_qty, depth):
    """레벨과 tick 을 한 번에 훑는다. 배열 전체를 오가는 임시 배열을 만들지 않는다.

    numpy 판은 레벨마다 마스크·where·boolean indexing 으로 배열을 48번쯤 왕복했다.
    산술량은 같고 메모리 왕복만 줄인다. 레벨을 더하는 순서가 같으므로 결과는 비트 동일하다.
    """
    n = bid_price.shape[0]
    result = np.zeros(n)
    if n < 2:
        return result
    for level in range(depth):
        for t in range(1, n):
            bp_now = bid_price[t, level]
            bp_prior = bid_price[t - 1, level]
            bid_event = 0.0
            if np.isfinite(bp_now) and np.isfinite(bp_prior) and bp_now > 0.0 and bp_prior > 0.0:
                if bp_now > bp_prior:
                    bid_event = bid_qty[t, level]
                elif bp_now < bp_prior:
                    bid_event = -bid_qty[t - 1, level]
                else:
                    bid_event = bid_qty[t, level] - bid_qty[t - 1, level]
            ap_now = ask_price[t, level]
            ap_prior = ask_price[t - 1, level]
            ask_event = 0.0
            # 매도 호가가 사라지거나 올라가면 양수. CKS 규약대로 매수측에서 뺀다.
            if np.isfinite(ap_now) and np.isfinite(ap_prior) and ap_now > 0.0 and ap_prior > 0.0:
                if ap_now < ap_prior:
                    ask_event = ask_qty[t, level]
                elif ap_now > ap_prior:
                    ask_event = -ask_qty[t - 1, level]
                else:
                    ask_event = ask_qty[t, level] - ask_qty[t - 1, level]
            result[t] += bid_event - ask_event
    return result


def depth_ofi(book: Book, depth: int) -> np.ndarray:
    """가격 조건부 CKS OFI. 레벨마다 독립적으로 유효성을 본다."""
    return _depth_ofi(book.bid_price, book.ask_price, book.bid_qty, book.ask_qty, int(depth))


def _tick_diff(values: np.ndarray, n: int) -> np.ndarray:
    """직전 틱과의 차. 첫 틱은 직전이 없으므로 NaN 이다.

    구 구현은 첫 틱을 0.0 으로 뒀는데, 0 은 "변화가 없었다" 는 관측을 지어내는 것이고
    `difference(lag=1)` 연산자와도 어긋났다. 정의와 구현이 같아야 §11 의 parity 가
    성립한다.
    """
    out = np.full(n, np.nan)
    if n > 1:
        valid = np.isfinite(values[1:]) & np.isfinite(values[:-1])
        indices = np.flatnonzero(valid) + 1
        out[indices] = values[indices] - values[indices - 1]
    return out


def _lagged_return_bps(mid: np.ndarray, lag: int, n: int) -> np.ndarray:
    """`lag` 틱 전 대비 수익률(bps). 앞부분은 첫 값 기준으로 채운다."""
    out = np.full(n, np.nan)
    if n and mid[0] > 0:
        before = min(lag, n)
        out[:before] = (mid[:before] / mid[0] - 1.0) * 10_000.0
    if n > lag:
        valid = np.isfinite(mid[lag:]) & np.isfinite(mid[:-lag]) & (mid[:-lag] > 0)
        indices = np.flatnonzero(valid) + lag
        out[indices] = (mid[indices] / mid[indices - lag] - 1.0) * 10_000.0
    return out


def _lagged_change_ticks(book: Book, lag: int) -> np.ndarray:
    """`lag` 틱 전 대비 mid 변화 ÷ 지금 호가 한 칸. 앞부분은 첫 값 기준으로 채운다."""
    mid, n = book.mid, book.n
    change = np.full(n, np.nan)
    if n and np.isfinite(mid[0]) and mid[0] > 0:
        before = min(lag, n)
        change[:before] = mid[:before] - mid[0]
    if n > lag:
        valid = np.isfinite(mid[lag:]) & np.isfinite(mid[:-lag]) & (mid[:-lag] > 0)
        indices = np.flatnonzero(valid) + lag
        change[indices] = mid[indices] - mid[indices - lag]
    return change / book.tick_won


def _drop_events(prices: np.ndarray) -> np.ndarray:
    """직전 틱보다 내려온 event 표시. 직전 값이 0이면 세지 않는다."""
    p = np.asarray(prices, dtype=float)
    out = np.zeros(len(p), dtype=float)
    if len(p) > 1:
        out[1:] = ((p[1:] < p[:-1]) & (p[:-1] > 0)).astype(float)
    return out


def _book_slope(book: Book, side: str) -> np.ndarray:
    """1~5호가의 가격 폭을 잔량으로 나눈 값. 호가창이 얼마나 가파른가."""
    price = book.bid_price if side == "bid" else book.ask_price
    qty = book.bid_qty if side == "bid" else book.ask_qty
    numerator = price[:, 0] - price[:, 4] if side == "bid" else price[:, 4] - price[:, 0]
    denominator = qty[:, :5].sum(axis=1)
    valid = np.isfinite(numerator) & (price[:, 4] > 0) & (denominator > 0)
    return np.divide(numerator, denominator, out=book.empty(), where=valid)


def _depth_total(book: Book, side: str, depth: int) -> np.ndarray:
    qty = book.bid_qty if side == "bid" else book.ask_qty
    return qty[:, :depth].sum(axis=1)


def _depth_concentration(book: Book, side: str) -> np.ndarray:
    qty = book.bid_qty if side == "bid" else book.ask_qty
    total = qty[:, :10].sum(axis=1)
    return np.divide(qty[:, 0], total, out=book.empty(), where=total > 0)


def _deep_depth_imbalance(book: Book) -> np.ndarray:
    bid = book.bid_qty[:, 5:10].sum(axis=1)
    ask = book.ask_qty[:, 5:10].sum(axis=1)
    total = bid + ask
    return np.divide(bid - ask, total, out=book.empty(), where=total > 0)


def _vamp(book: Book, depth: int) -> np.ndarray:
    bid_price, ask_price = book.bid_price[:, :depth], book.ask_price[:, :depth]
    bid_qty, ask_qty = book.bid_qty[:, :depth], book.ask_qty[:, :depth]
    total = bid_qty.sum(axis=1) + ask_qty.sum(axis=1)
    numerator = (bid_price * ask_qty).sum(axis=1) + (ask_price * bid_qty).sum(axis=1)
    valid_prices = np.all(np.isfinite(bid_price) & np.isfinite(ask_price)
                          & (bid_price > 0) & (ask_price > 0), axis=1)
    return np.divide(numerator, total, out=book.empty(), where=valid_prices & (total > 0))


def _l1_imbalance(book: Book) -> np.ndarray:
    return np.divide(book.bid_qty[:, 0] - book.ask_qty[:, 0], book.l1_total,
                     out=book.empty(), where=book.l1_total > 0)


def _spread_to_round_trip_cost_ratio(book: Book) -> np.ndarray:
    """현재 스프레드가 **그 종목의** 왕복비용의 몇 배인가.

    한국은 비용이 거래대금 비례라 전 종목 같은 값(23bp)이고, 그래서 이 비율에 문턱을 걸면
    전 종목에 같은 뜻이 됐다. 미국은 수수료가 주당 정액이라 같은 금액을 거래해도 종목마다
    비용이 12배 다르다 (ASML 0.0035% ~ BMNR 0.041%, $10만 주문 기준 실측).
    그래서 계좌 단위 단일 비용으로 나누면 이 비율이 경제적 의미를 잃는다.

    로더가 `fee_bps` 를 배열에 실어 주면 그 값을 쓰고, 없으면 예전처럼 카탈로그 기본값을 쓴다.
    """
    spread_bps = np.divide((book.ask1 - book.bid1) * 10_000.0, book.mid,
                           out=book.empty(), where=book.mid > 0)
    fee = book.data.get("fee_bps")
    return spread_bps / (float(fee) if fee is not None else FEE_BPS)


def _signed_flow(book: Book, window: int) -> np.ndarray:
    buy = np.asarray(book.data["buy_volume"], dtype=float)
    sell = np.asarray(book.data["sell_volume"], dtype=float)
    b, s = rolling_sum(buy, window), rolling_sum(sell, window)
    return (b - s) / (b + s + EPS)

# 맥락 — 그날 그 종목이 어떤 종목-일인가 -----------------------------------------
# 위 feature 는 전부 100틱(약 40초) 안의 순간값이다. 원장에서 손익을 가장 크게 가른 축은
# "활발한 종목인가·넓은 종목인가·가격대가 어디인가" 였는데(가격 2천원 미만 체결당 −17 vs
# 5만원 이상 +7), 그것을 조건이나 우선순위로 쓸 어휘가 없었다. 세션 시작부터 누적한
# 값이라 인과적이고, 같은 시각의 종목 간 비교가 뜻을 가진다. 전일 값이 아니라 당일 누적을
# 쓰는 이유는 Book 하나(한 종목-일)만으로 계산되기 때문이다.

def _minutes_since_open(book: Book) -> np.ndarray:
    # 장 여는 시각은 시장마다 다르다. `minute_of_session` 과 같은 훅을 읽는다
    open_s = float(book.data.get("session_open_s", SESSION_OPEN_SECONDS))
    minutes = (np.asarray(book.data["time_s"], dtype=float) - open_s) / 60.0
    return np.maximum(minutes, 1.0)


def _trade_rate_session(book: Book) -> np.ndarray:
    buy = np.nan_to_num(np.asarray(book.data["buy_volume"], dtype=float))
    sell = np.nan_to_num(np.asarray(book.data["sell_volume"], dtype=float))
    traded = np.cumsum(((buy > 0.0) | (sell > 0.0)).astype(float))
    return traded / _minutes_since_open(book)


def _spread_ticks_session_mean(book: Book) -> np.ndarray:
    spread = (book.ask1 - book.bid1) / book.tick_won
    finite = np.isfinite(spread)
    count = np.cumsum(finite.astype(float))
    total = np.cumsum(np.where(finite, spread, 0.0))
    return np.divide(total, count, out=book.empty(), where=count > 0)


def _mid_range_session_bps(book: Book) -> np.ndarray:
    mid = np.where(np.isfinite(book.mid) & (book.mid > 0), book.mid, np.nan)
    high = np.fmax.accumulate(np.where(np.isfinite(mid), mid, -np.inf))
    low = np.fmin.accumulate(np.where(np.isfinite(mid), mid, np.inf))
    first = mid[np.flatnonzero(np.isfinite(mid))[0]] if np.isfinite(mid).any() else np.nan
    span = np.where(np.isfinite(high) & np.isfinite(low), high - low, np.nan)
    return span / first * 10_000.0 if np.isfinite(first) and first > 0 else book.empty()


def tick_size_won_arrays(bid_price: np.ndarray, ask_price: np.ndarray) -> np.ndarray:
    """호가 한 칸(원). 인접 호가단 간격의 최솟값으로 잡는다 — 빈 단이 있으면 그 간격은 틱의 배수라
    최솟값이 가장 좋은 추정이다. 가격이 0 이하인 빈 단은 뺀다. 못 재면 NaN.
    칸 수 feature · 원장(`ledger.tick_size_bps`) · 청산(`portfolio.tick_size_won`)이 이 정의 하나를 쓴다."""
    bid = np.where(bid_price > 0.0, bid_price, np.nan)
    ask = np.where(ask_price > 0.0, ask_price, np.nan)
    gaps = np.concatenate([bid[:, :-1] - bid[:, 1:], ask[:, 1:] - ask[:, :-1]], axis=1)
    gaps = np.where(np.isfinite(gaps) & (gaps > 0.0), gaps, np.inf)
    tick = gaps.min(axis=1)
    return np.where(np.isfinite(tick), tick, np.nan)


def tick_size_bps_arrays(bid_price: np.ndarray, ask_price: np.ndarray, mid: np.ndarray,
                         tick: np.ndarray | None = None) -> np.ndarray:
    """호가 한 칸 ÷ mid, bps. `tick` 은 이미 구한 `tick_size_won_arrays` (같은 배열에서)."""
    tick = tick_size_won_arrays(bid_price, ask_price) if tick is None else tick
    return np.where(np.isfinite(tick) & np.isfinite(mid) & (mid > 0.0), tick / mid * 1e4, np.nan)


def _tick_size_bps(book: Book) -> np.ndarray:
    return tick_size_bps_arrays(book.bid_price, book.ask_price, book.mid, tick=book.tick_won)


# ---- 지표 feature: 시계(초) 창 위의 고전 지표 ------------------------------------
# 연산자로도 조립할 수 있지만, 생성 Agent 는 feature 목록에서 생각을 시작한다 (10-23 생성 시험:
# 연산자 예시만 줬을 때 가설 18개 중 clock 창·새 연산자 사용 0). 그래서 목록에 올린다.
# 값은 전부 bps 나 0~1 이라 종목끼리 같은 뜻이다. 계산은 실행기 연산자 하나를 그대로 쓴다.

_MID = {"op": "primitive", "primitive_id": "mid_price"}
_MID_STEP = {"op": "difference", "input": _MID, "lag": 1, "time_basis": "tick"}


def _clock(op: str, source: Mapping[str, Any], seconds: int) -> dict[str, Any]:
    return {"op": op, "input": source, "window": seconds, "time_basis": "clock"}


def _evaluate(book: Book, expression: Mapping[str, Any]) -> np.ndarray:
    # contract 가 catalog 를 import 하므로 여기서는 부를 때 가져온다
    from ..contract import ExpressionRuntime
    return np.asarray(ExpressionRuntime(book.data, book=book).evaluate(expression), dtype=float)


def _gap_bps(value: np.ndarray, reference: np.ndarray) -> np.ndarray:
    ok = np.isfinite(value) & np.isfinite(reference) & (reference > 0)
    return np.where(ok, (value / np.where(ok, reference, 1.0) - 1.0) * 1e4, np.nan)


def _share(part: np.ndarray, whole: np.ndarray) -> np.ndarray:
    ok = np.isfinite(part) & np.isfinite(whole) & (whole > 0)
    return np.where(ok, part / np.where(ok, whole, 1.0), np.nan)


def _vwap_gap_session_bps(book: Book) -> np.ndarray:
    buy = np.asarray(book.data["buy_volume"], dtype=float)
    sell = np.asarray(book.data["sell_volume"], dtype=float)
    buy_px = np.asarray(book.data["buy_max_price"], dtype=float)
    sell_px = np.asarray(book.data["sell_min_price"], dtype=float)
    buy = np.where(np.isfinite(buy) & (buy > 0) & np.isfinite(buy_px) & (buy_px > 0), buy, 0.0)
    sell = np.where(np.isfinite(sell) & (sell > 0) & np.isfinite(sell_px) & (sell_px > 0), sell, 0.0)
    volume = np.cumsum(buy + sell)
    notional = np.cumsum(buy * np.where(buy > 0, buy_px, 0.0) + sell * np.where(sell > 0, sell_px, 0.0))
    vwap = np.divide(notional, volume, out=np.full(book.n, np.nan), where=volume > 0)
    return _gap_bps(book.mid, vwap)


def _session_range_position(book: Book) -> np.ndarray:
    high = _evaluate(book, {"op": "cumulative", "input": _MID, "reducer": "max"})
    low = _evaluate(book, {"op": "cumulative", "input": _MID, "reducer": "min"})
    return _share(book.mid - low, high - low)


_INDICATOR_POLICY_NOTE = "bps 나 0~1 이라 원값이 종목끼리 같은 뜻. 원값도, 직전 100 tick q 도 쓸 수 있다"


# ---- 개별 체결 (2026-10-26) -----------------------------------------------------
# `data.load` 는 체결 j 를 그 체결 시각 이상인 첫 호가 틱 i 에 붙인다 (`trade_offsets`).
# 그래서 틱 i 의 체결은 틱 i 시점에 이미 일어난 일이고, 체결 직전 호가는 틱 i−1 이다.

def _trade_ticks(book: Book) -> tuple[np.ndarray, np.ndarray]:
    """체결마다 붙은 호가 틱, 그리고 `trade_offsets` (길이 n+1)."""
    offsets = np.asarray(book.data["trade_offsets"], dtype=np.int64)
    return np.repeat(np.arange(book.n), np.diff(offsets)), offsets


def _last_trades_sum(values: np.ndarray, offsets: np.ndarray, k: int) -> tuple[np.ndarray, np.ndarray]:
    """틱마다 그 틱까지의 마지막 k 건 체결 값의 (합, 건수). 비유한 값은 건너뛴다."""
    finite = np.isfinite(values)
    total = np.concatenate(([0.0], np.cumsum(np.where(finite, values, 0.0))))
    count = np.concatenate(([0.0], np.cumsum(finite.astype(float))))
    last = offsets[1:]
    start = np.maximum(last - int(k), 0)
    return total[last] - total[start], count[last] - count[start]


def _at_last_trade(per_trade: np.ndarray, offsets: np.ndarray) -> np.ndarray:
    """틱마다 그 틱까지의 마지막 체결 값. 첫 체결 전은 NaN."""
    last = offsets[1:] - 1
    return np.where(last >= 0, per_trade[np.maximum(last, 0)] if len(per_trade) else np.nan, np.nan)
