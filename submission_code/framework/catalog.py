from __future__ import annotations

import dataclasses

import numbers
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Mapping, Sequence

import numpy as np
from numba import njit

from .config import FEE_BPS, sha256_json


EPS = 1.0e-12
DROP_COUNT_WINDOW = 50
SESSION_OPEN_SECONDS = 9 * 60 * 60


RAW_FIELDS = frozenset({
    "bid_price", "ask_price", "bid_qty", "ask_qty",
    "time_s", "local_time",
    "buy_volume", "sell_volume", "buy_max_price", "sell_min_price",
})

BOOK_L1 = ("bid_price", "ask_price", "bid_qty", "ask_qty")
TRADES = ("buy_volume", "sell_volume")

VALUE_TYPES = frozenset({"numeric", "boolean", "event"})
DIMENSIONS = frozenset({
    "price", "return", "quantity", "dimensionless", "price_per_quantity", "count", "boolean",
})
TIME_BASES = frozenset({"tick", "event", "clock"})
NORMALIZATION_SCOPES = frozenset({"global", "symbol", "symbol_day", "not_comparable"})




@dataclass(frozen=True)
class TypeInfo:
    

    value_type: str
    dimension: str
    unit: str


BOOLEAN = TypeInfo("boolean", "boolean", "0/1")
EVENT = TypeInfo("event", "boolean", "0/1")
ZSCORE = TypeInfo("numeric", "dimensionless", "sigma")
DERIVED_NUMERIC = TypeInfo("numeric", "dimensionless", "derived")

RAW_FIELD_TYPES = {
    "bid_price": TypeInfo("numeric", "price", "KRW"),
    "ask_price": TypeInfo("numeric", "price", "KRW"),
    "bid_qty": TypeInfo("numeric", "quantity", "quantity"),
    "ask_qty": TypeInfo("numeric", "quantity", "quantity"),
    "buy_volume": TypeInfo("numeric", "quantity", "quantity"),
    "sell_volume": TypeInfo("numeric", "quantity", "quantity"),
    "buy_max_price": TypeInfo("numeric", "price", "KRW"),
    "sell_min_price": TypeInfo("numeric", "price", "KRW"),
    "time_s": TypeInfo("numeric", "count", "seconds"),
    "local_time": TypeInfo("numeric", "count", "HHMMSSuuuuuu"),
}


def _is_numeric(info: TypeInfo) -> bool:
    return info.value_type == "numeric"


def _is_integer(value: Any) -> bool:
    
    return isinstance(value, numbers.Integral) and not isinstance(value, bool)


def _is_boolean(info: TypeInfo) -> bool:

    return info.value_type in ("boolean", "event")




@dataclass(frozen=True)
class DataCapabilities:
    

    fields: frozenset[str]
    book_depth: int
    has_trade_classification: bool
    has_timestamp: bool
    timestamp_resolution: str | None

    @classmethod
    def from_arrays(cls, data: Mapping[str, np.ndarray]) -> "DataCapabilities":
        depth = int(np.asarray(data["bid_price"]).shape[1]) if "bid_price" in data else 0
        return cls(
            fields=frozenset(str(k) for k in data),
            book_depth=depth,
            has_trade_classification=("buy_volume" in data and "sell_volume" in data),
            has_timestamp="time_s" in data,
            timestamp_resolution="microsecond" if "local_time" in data else None,
        )




class Book:
    

    __slots__ = ("data", "n", "bid_price", "ask_price", "bid_qty", "ask_qty",
                 "bid1", "ask1", "mid", "l1_total", "_microprice", "_tick_won", "_capabilities")

    def __init__(self, data: Mapping[str, np.ndarray]) -> None:
        self.data = data
        self.bid_price = np.asarray(data["bid_price"], dtype=float)
        self.ask_price = np.asarray(data["ask_price"], dtype=float)
        raw_bid_qty = np.asarray(data["bid_qty"], dtype=float)
        raw_ask_qty = np.asarray(data["ask_qty"], dtype=float)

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
        
        if self._microprice is None:
            self._microprice = np.divide(
                self.ask1 * self.bid_qty[:, 0] + self.bid1 * self.ask_qty[:, 0],
                self.l1_total, out=self.mid.copy(), where=self.l1_total > 0)
        return self._microprice

    @property
    def tick_won(self) -> np.ndarray:
        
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




def rolling_sum(values: np.ndarray, window: int) -> np.ndarray:
    
    cumulative = np.concatenate(([0.0], np.cumsum(np.asarray(values, dtype=float))))
    n = len(values)
    start = np.maximum(np.arange(n) + 1 - int(window), 0)
    return cumulative[np.arange(n) + 1] - cumulative[start]


def rolling_zscore(values: np.ndarray, *, window: int, min_observations: int) -> np.ndarray:
    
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
    
    return _depth_ofi(book.bid_price, book.ask_price, book.bid_qty, book.ask_qty, int(depth))


def _tick_diff(values: np.ndarray, n: int) -> np.ndarray:
    
    out = np.full(n, np.nan)
    if n > 1:
        valid = np.isfinite(values[1:]) & np.isfinite(values[:-1])
        indices = np.flatnonzero(valid) + 1
        out[indices] = values[indices] - values[indices - 1]
    return out


def _lagged_return_bps(mid: np.ndarray, lag: int, n: int) -> np.ndarray:
    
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
    
    p = np.asarray(prices, dtype=float)
    out = np.zeros(len(p), dtype=float)
    if len(p) > 1:
        out[1:] = ((p[1:] < p[:-1]) & (p[:-1] > 0)).astype(float)
    return out


def _book_slope(book: Book, side: str) -> np.ndarray:
    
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
    
    spread_bps = np.divide((book.ask1 - book.bid1) * 10_000.0, book.mid,
                           out=book.empty(), where=book.mid > 0)
    fee = book.data.get("fee_bps")
    return spread_bps / (float(fee) if fee is not None else FEE_BPS)


def _signed_flow(book: Book, window: int) -> np.ndarray:
    buy = np.asarray(book.data["buy_volume"], dtype=float)
    sell = np.asarray(book.data["sell_volume"], dtype=float)
    b, s = rolling_sum(buy, window), rolling_sum(sell, window)
    return (b - s) / (b + s + EPS)




@dataclass(frozen=True)
class Feature:
    


    name: str
    version: int


    value_type: str
    dimension: str
    unit: str


    compute: Callable[[Book], np.ndarray]
    definition: Mapping[str, Any] | None = None


    invalid_policy: str = ""


    dependencies: tuple[str, ...] = ()
    min_book_depth: int | None = None


    time_basis: str = "tick"
    lookback: int | float = 0
    current_included: bool = True
    causal: bool = True


    observable_description: str = ""
    economic_interpretation: str | None = None


    normalization_scope: str = "global"
    tags: tuple[str, ...] = ()
    aliases: tuple[str, ...] = ()

    @property
    def definition_id(self) -> str:
        
        return f"{self.name}.v{self.version}"

    @property
    def type_info(self) -> TypeInfo:
        return TypeInfo(self.value_type, self.dimension, self.unit)


FEATURES: dict[str, Feature] = {}
ALIASES: dict[str, str] = {}


def register(feature: Feature) -> Feature:
    
    if feature.name in FEATURES or feature.name in ALIASES:
        raise ValueError(f"feature {feature.name} is already registered")
    for alias in feature.aliases:
        if alias in ALIASES or alias in FEATURES:
            raise ValueError(f"alias {alias} is already used")
        ALIASES[alias] = feature.name
    FEATURES[feature.name] = feature
    return feature


def resolve(name: str) -> str:
    
    return ALIASES.get(name, name)


def get_feature(name: str) -> Feature:
    
    return FEATURES[name]


def resolve_feature(name: str) -> Feature:
    
    return FEATURES[resolve(str(name))]


def list_features() -> tuple[str, ...]:
    return tuple(sorted(FEATURES))



register(Feature(
    "mid_price", 1, "numeric", "price", "KRW", lambda b: b.mid,
    dependencies=("bid_price", "ask_price"), min_book_depth=1,
    invalid_policy="Only ticks with finite positive BID1 and ASK1 pass data.load; no NaN values.",
    observable_description="(BID1+ASK1)/2",
    economic_interpretation="Midpoint of executable prices. The price level itself is not meaningful for comparisons across stocks",
    normalization_scope="not_comparable", tags=("order_book", "price", "price_level")))
register(Feature(
    "bid_1", 1, "numeric", "price", "KRW", lambda b: b.bid1,
    dependencies=("bid_price",), min_book_depth=1,
    invalid_policy="Only ticks with finite positive BID1 enter the input; no NaN values.",
    observable_description="best bid",
    economic_interpretation="Posting price for limit-buy entry",
    normalization_scope="not_comparable",
    tags=("order_book", "price", "price_level", "execution")))
register(Feature(
    "ask_1", 1, "numeric", "price", "KRW", lambda b: b.ask1,
    dependencies=("ask_price",), min_book_depth=1,
    invalid_policy="Only ticks with finite ASK1 greater than BID1 enter the input; no NaN values.",
    observable_description="best ask",
    economic_interpretation="Fill price for taker-buy entry.",
    normalization_scope="not_comparable",
    tags=("order_book", "price", "price_level", "execution")))
register(Feature(
    "spread_bps", 1, "numeric", "return", "bps",
    lambda b: np.divide((b.ask1 - b.bid1) * 10_000.0, b.mid, out=b.empty(), where=b.mid > 0),
    dependencies=("bid_price", "ask_price"), min_book_depth=1,
    invalid_policy="NaN if mid <= 0.",
    observable_description="(ASK1-BID1)/mid, bps",
    economic_interpretation="Lower bound on immediate round-trip costs when trading as a taker.",
    tags=("order_book", "liquidity")))
register(Feature(
    "spread_to_round_trip_cost_ratio", 1, "numeric", "dimensionless", "ratio",
    _spread_to_round_trip_cost_ratio,
    dependencies=("bid_price", "ask_price"), min_book_depth=1,
    invalid_policy="NaN if mid <= 0. Round-trip cost uses the fixed config.FEE_BPS value.",
    observable_description="spread_bps / round_trip_cost_bps",
    economic_interpretation="Current quoted spread relative to the fixed round-trip cost",
    tags=("order_book", "liquidity", "normalized")))
register(Feature(
    "spread_ticks", 1, "numeric", "count", "ticks",
    lambda b: (b.ask1 - b.bid1) / b.tick_won,
    dependencies=("bid_price", "ask_price"), min_book_depth=2,
    invalid_policy="NaN if tick size cannot be measured because both sides lack usable adjacent levels.",
    observable_description="(ASK1 − BID1) ÷ tick size. Tick size is the minimum spacing between adjacent quote levels",
    economic_interpretation="Spread measured in price ticks. The same tick count has a comparable interpretation across price levels.",
    tags=("order_book", "liquidity", "tick")))
register(Feature(
    "ofi_cks_1", 1, "numeric", "quantity", "quantity", lambda b: depth_ofi(b, 1),
    dependencies=BOOK_L1, min_book_depth=1, lookback=1,
    invalid_policy="A level with a nonfinite or nonpositive price contributes zero. The first tick is zero.",
    observable_description="Signed sum of best-quote depth and price changes under the CKS convention.",
    economic_interpretation="May represent net buy-side order flow, but cannot separate cancellations from new orders",
    normalization_scope="symbol", tags=("order_book", "flow")))
register(Feature(
    "ofi_depth_5", 1, "numeric", "quantity", "quantity", lambda b: depth_ofi(b, 5),
    dependencies=BOOK_L1, min_book_depth=5, lookback=1,
    invalid_policy="A level with a nonfinite or nonpositive price contributes zero. The first tick is zero.",
    observable_description="Sum of CKS OFI across quote levels 1-5.",
    economic_interpretation="May represent net order flow across deeper levels",
    normalization_scope="symbol", tags=("order_book", "flow")))
register(Feature(
    "ofi_depth_10", 1, "numeric", "quantity", "quantity", lambda b: depth_ofi(b, 10),
    dependencies=BOOK_L1, min_book_depth=10, lookback=1,
    invalid_policy="A level with a nonfinite or nonpositive price contributes zero. The first tick is zero.",
    observable_description="Sum of CKS OFI across quote levels 1-10.",
    economic_interpretation="May represent net order flow across the full book",
    normalization_scope="symbol", tags=("order_book", "flow")))
register(Feature(
    "bid_depth_total_5", 1, "numeric", "quantity", "quantity",
    lambda b: _depth_total(b, "bid", 5),
    dependencies=("bid_qty",), min_book_depth=5,
    invalid_policy="Book replaces negative or nonfinite depth with zero; no NaN values.",
    observable_description="Sum of displayed bid depth at levels 1-5.",
    economic_interpretation="Total displayed liquidity near the bid",
    normalization_scope="symbol", tags=("order_book", "liquidity")))
register(Feature(
    "ask_depth_total_5", 1, "numeric", "quantity", "quantity",
    lambda b: _depth_total(b, "ask", 5),
    dependencies=("ask_qty",), min_book_depth=5,
    invalid_policy="Book replaces negative or nonfinite depth with zero; no NaN values.",
    observable_description="Sum of displayed ask depth at levels 1-5.",
    economic_interpretation="Total displayed liquidity near the ask",
    normalization_scope="symbol", tags=("order_book", "liquidity")))
register(Feature(
    "bid_depth_total_10", 1, "numeric", "quantity", "quantity",
    lambda b: _depth_total(b, "bid", 10),
    dependencies=("bid_qty",), min_book_depth=10,
    invalid_policy="Book replaces negative or nonfinite depth with zero; no NaN values.",
    observable_description="Sum of displayed bid depth at levels 1-10.",
    economic_interpretation="Total displayed buy-side liquidity across the book",
    normalization_scope="symbol", tags=("order_book", "liquidity")))
register(Feature(
    "ask_depth_total_10", 1, "numeric", "quantity", "quantity",
    lambda b: _depth_total(b, "ask", 10),
    dependencies=("ask_qty",), min_book_depth=10,
    invalid_policy="Book replaces negative or nonfinite depth with zero; no NaN values.",
    observable_description="Sum of displayed ask depth at levels 1-10.",
    economic_interpretation="Total displayed sell-side liquidity across the book",
    normalization_scope="symbol", tags=("order_book", "liquidity")))
register(Feature(
    "book_imbalance", 1, "numeric", "dimensionless", "ratio", _l1_imbalance,
    dependencies=("bid_qty", "ask_qty"), min_book_depth=1,
    invalid_policy="NaN if total L1 depth is zero. Book replaces negative or nonfinite depth with zero; no NaN values.",
    observable_description="(BID1 depth - ASK1 depth) / (BID1 depth + ASK1 depth), in [-1, 1].",
    economic_interpretation="Asymmetry in displayed bid and ask liquidity. Undisplayed orders are unobservable.",
    tags=("order_book", "liquidity")))
register(Feature(
    "deep_depth_imbalance_6_10", 1, "numeric", "dimensionless", "ratio",
    _deep_depth_imbalance,
    dependencies=("bid_qty", "ask_qty"), min_book_depth=10,
    invalid_policy="NaN if total depth on both sides at levels 6-10 is zero. Book replaces negative or nonfinite depth with zero; no NaN values.",
    observable_description="(total bid depth - total ask depth) / total depth on both sides at levels 6-10, in [-1, 1].",
    economic_interpretation="Directional liquidity asymmetry beyond the best quote",
    tags=("order_book", "liquidity")))
register(Feature(
    "bid_depth_concentration", 1, "numeric", "dimensionless", "ratio",
    lambda b: _depth_concentration(b, "bid"),
    dependencies=("bid_qty",), min_book_depth=10,
    invalid_policy="NaN if total bid depth at levels 1-10 is zero. Book replaces negative or nonfinite depth with zero; no NaN values.",
    observable_description="BID1 depth / total bid depth at levels 1-10, in [0, 1].",
    economic_interpretation="Buy-side liquidity concentration at the best quote",
    tags=("order_book", "liquidity")))
register(Feature(
    "ask_depth_concentration", 1, "numeric", "dimensionless", "ratio",
    lambda b: _depth_concentration(b, "ask"),
    dependencies=("ask_qty",), min_book_depth=10,
    invalid_policy="NaN if total ask depth at levels 1-10 is zero. Book replaces negative or nonfinite depth with zero; no NaN values.",
    observable_description="ASK1 depth / total ask depth at levels 1-10, in [0, 1].",
    economic_interpretation="Sell-side liquidity concentration at the best quote",
    tags=("order_book", "liquidity")))
register(Feature(
    "book_imbalance_velocity", 1, "numeric", "dimensionless", "ratio",
    lambda b: _tick_diff(_l1_imbalance(b), b.n),
    definition={"op": "difference", "lag": 1, "time_basis": "tick",
                "input": {"op": "primitive", "primitive_id": "book_imbalance"}},
    dependencies=("bid_qty", "ask_qty"), min_book_depth=1, lookback=1,
    invalid_policy="NaN if the preceding tick is absent or either value is NaN.",
    observable_description="Change in book_imbalance from the preceding tick. NaN on the first tick.",
    economic_interpretation="Direction of changes in liquidity asymmetry",
    tags=("order_book", "liquidity", "derived")))
register(Feature(
    "microprice_dev_bps", 1, "numeric", "return", "bps",
    lambda b: np.divide((b.microprice - b.mid) * 10_000.0, b.mid, out=b.empty(), where=b.mid > 0),
    dependencies=BOOK_L1, min_book_depth=1,
    invalid_policy="NaN if mid <= 0. Use mid as microprice if total L1 depth is zero.",
    observable_description="Difference between the depth-weighted midpoint and mid, expressed in bps relative to mid.",
    economic_interpretation="Proxy for the direction of the next fill price",
    tags=("order_book", "microprice")))
register(Feature(
    "vamp_bbo", 1, "numeric", "price", "KRW", lambda b: b.microprice,
    dependencies=BOOK_L1, min_book_depth=1,
    invalid_policy="Use mid if total L1 depth on both sides is zero.",
    observable_description="(BID1 price * ASK1 depth + ASK1 price * BID1 depth) / total L1 depth.",
    economic_interpretation="Price weighted by opposite-side best-quote depth. Equal to microprice.",
    normalization_scope="not_comparable", tags=("order_book", "microprice", "price_level")))
register(Feature(
    "vamp_5", 1, "numeric", "price", "KRW", lambda b: _vamp(b, 5),
    dependencies=BOOK_L1, min_book_depth=5,
    invalid_policy="NaN if any price at levels 1-5 is nonfinite or nonpositive, or total depth on both sides is zero.",
    observable_description="Sum of bid prices times ask depth and ask prices times bid depth at levels 1-5, divided by total depth on both sides.",
    economic_interpretation="Price across 5 quote levels weighted by opposite-side depth.",
    normalization_scope="not_comparable", tags=("order_book", "microprice", "price_level")))
register(Feature(
    "vamp_10", 1, "numeric", "price", "KRW", lambda b: _vamp(b, 10),
    dependencies=BOOK_L1, min_book_depth=10,
    invalid_policy="NaN if any price at levels 1-10 is nonfinite or nonpositive, or total depth on both sides is zero.",
    observable_description="Sum of bid prices times ask depth and ask prices times bid depth at levels 1-10, divided by total depth on both sides.",
    economic_interpretation="Price across 10 quote levels weighted by opposite-side depth.",
    normalization_scope="not_comparable", tags=("order_book", "microprice", "price_level")))
register(Feature(
    "microprice_velocity", 1, "numeric", "return", "bps",
    lambda b: np.divide(_tick_diff(b.microprice, b.n) * 10_000.0, b.mid,
                        out=b.empty(), where=b.mid > 0),
    dependencies=BOOK_L1, min_book_depth=1, lookback=1,
    invalid_policy="NaN if mid <= 0 or the preceding tick is absent.",
    observable_description="Change in microprice from the preceding tick, in bps relative to mid. NaN on the first tick.",
    economic_interpretation="Short-term drift of the depth-weighted price",
    tags=("order_book", "microprice", "derived"),
    aliases=("microprice_velocity_1t", "microprice_velocity_1t_bps")))
register(Feature(
    "mid_return_5t_bps", 1, "numeric", "return", "bps",
    lambda b: _lagged_return_bps(b.mid, 5, b.n),
    dependencies=("bid_price", "ask_price"), min_book_depth=1, lookback=5,
    invalid_policy="NaN if mid 5 ticks earlier is nonpositive or nonfinite. The first 5 ticks use the first value as the reference.",
    observable_description="Mid-price return relative to 5 ticks earlier, in bps. The first 5 ticks use the first value.",
    economic_interpretation="Price drift over a very short period",
    tags=("order_book", "price")))
register(Feature(
    "mid_return_20t_bps", 1, "numeric", "return", "bps",
    lambda b: _lagged_return_bps(b.mid, 20, b.n),
    dependencies=("bid_price", "ask_price"), min_book_depth=1, lookback=20,
    invalid_policy="NaN if mid 20 ticks earlier is nonpositive or nonfinite. The first 20 ticks use the first value as the reference.",
    observable_description="Mid-price return relative to 20 ticks earlier, in bps. The first 20 ticks use the first value.",
    economic_interpretation="Price drift over a short period",
    tags=("order_book", "price")))
register(Feature(
    "mid_return_5t_ticks", 1, "numeric", "count", "ticks",
    lambda b: _lagged_change_ticks(b, 5),
    dependencies=("bid_price", "ask_price"), min_book_depth=2, lookback=5,
    invalid_policy="NaN if mid 5 ticks earlier is nonpositive or nonfinite, or tick size is unavailable. The first 5 ticks use the first value as the reference.",
    observable_description="(mid - mid 5 ticks earlier) / current tick size, in half-tick increments. The first 5 ticks use the first value.",
    economic_interpretation="Price movement in ticks over a very short period",
    tags=("order_book", "price", "tick")))
register(Feature(
    "mid_return_20t_ticks", 1, "numeric", "count", "ticks",
    lambda b: _lagged_change_ticks(b, 20),
    dependencies=("bid_price", "ask_price"), min_book_depth=2, lookback=20,
    invalid_policy="NaN if mid 20 ticks earlier is nonpositive or nonfinite, or tick size is unavailable. The first 20 ticks use the first value as the reference.",
    observable_description="(mid - mid 20 ticks earlier) / current tick size, in half-tick increments. The first 20 ticks use the first value.",
    economic_interpretation="Price movement in ticks over a short period",
    tags=("order_book", "price", "tick")))
register(Feature(
    "mid_return_100t_bps", 1, "numeric", "return", "bps",
    lambda b: _lagged_return_bps(b.mid, 100, b.n),
    dependencies=("bid_price", "ask_price"), min_book_depth=1, lookback=100,
    invalid_policy="NaN if mid 100 ticks earlier is nonpositive or nonfinite. The first 100 ticks use the first value as the reference.",
    observable_description="Mid-price return relative to 100 ticks earlier, in bps. The first 100 ticks use the first value.",
    economic_interpretation="Price drift over a longer period",
    tags=("order_book", "price")))
register(Feature(
    "book_slope_bid", 1, "numeric", "price_per_quantity", "KRW/quantity",
    lambda b: _book_slope(b, "bid"),
    dependencies=("bid_price", "bid_qty"), min_book_depth=5,
    invalid_policy="NaN if BID5 price <= 0 or total bid depth at levels 1-5 is zero.",
    observable_description="(BID1 price - BID5 price) / total bid depth at levels 1-5.",
    economic_interpretation="Buy-side book slope. Proxy for the price displacement from a large order",
    normalization_scope="symbol", tags=("order_book", "liquidity")))
register(Feature(
    "book_slope_ask", 1, "numeric", "price_per_quantity", "KRW/quantity",
    lambda b: _book_slope(b, "ask"),
    dependencies=("ask_price", "ask_qty"), min_book_depth=5,
    invalid_policy="NaN if ASK5 price <= 0 or total ask depth at levels 1-5 is zero.",
    observable_description="(ASK5 price - ASK1 price) / total ask depth at levels 1-5.",
    economic_interpretation="Sell-side book slope",
    normalization_scope="symbol", tags=("order_book", "liquidity")))
register(Feature(
    "queue_imbalance_best", 1, "numeric", "dimensionless", "ratio",
    lambda b: np.divide(b.bid_qty[:, 0], b.l1_total, out=b.empty(), where=b.l1_total > 0),
    dependencies=("bid_qty", "ask_qty"), min_book_depth=1,
    invalid_policy="NaN if total L1 depth is zero.",
    observable_description="BID1 depth / (BID1 depth + ASK1 depth), in [0, 1].",
    economic_interpretation="Monotonically related to book_imbalance through 2q - 1, so it contains the same information.",
    tags=("order_book", "liquidity")))
register(Feature(
    "bid_queue_depth_at_l1", 1, "numeric", "quantity", "quantity", lambda b: b.bid_qty[:, 0],
    dependencies=("bid_qty",), min_book_depth=1,
    invalid_policy="Book replaces negative or nonfinite depth with zero; no NaN values.",
    observable_description="displayed best-bid depth",
    economic_interpretation="Length of the limit-buy queue. Upper bound on shares ahead of the order",
    normalization_scope="symbol", tags=("order_book", "liquidity")))
register(Feature(
    "bid_best_price_drop_count_50t", 1, "numeric", "count", "event count",
    lambda b: rolling_sum(_drop_events(b.bid1), DROP_COUNT_WINDOW),
    dependencies=("bid_price",), min_book_depth=1, lookback=DROP_COUNT_WINDOW,
    invalid_policy="Do not count decreases when the preceding price is nonpositive. The first 50 ticks sum available observations.",
    observable_description="Number of decreases in the best bid price from the preceding tick over the latest 50 ticks.",
    economic_interpretation="May reflect bid repricing or queue depletion. "
                            "Does not uniquely identify queue depletion",
    tags=("order_book", "event"),
    aliases=("bid_queue_depletion_5s_bps",)))
register(Feature(
    "ask_best_price_drop_count_50t", 1, "numeric", "count", "event count",
    lambda b: rolling_sum(_drop_events(b.ask1), DROP_COUNT_WINDOW),
    dependencies=("ask_price",), min_book_depth=1, lookback=DROP_COUNT_WINDOW,
    invalid_policy="Do not count decreases when the preceding price is nonpositive. The first 50 ticks sum available observations.",
    observable_description="Number of decreases in the best ask price from the preceding tick over the latest 50 ticks.",
    economic_interpretation="May reflect ask repricing or changes in displayed sell-side liquidity. "
                            "Does not uniquely identify new sell-order arrivals",
    tags=("order_book", "event"),
    aliases=("ask_queue_arrival_count_5s",)))


register(Feature(
    "minute_of_session", 1, "numeric", "count", "minute",

    lambda b: (np.asarray(b.data["time_s"], dtype=float)
               - float(b.data.get("session_open_s", SESSION_OPEN_SECONDS))) / 60.0,
    dependencies=("time_s",), time_basis="clock",
    invalid_policy="data.load derives time_s in seconds from the source timestamp and excludes observations outside the regular session.",
    observable_description="Minutes elapsed since 09:00 KST, approximately 0-390 during the regular session.",
    economic_interpretation="Separates time-of-day states such as the open, middle, and close.",
    tags=("clock",)))


register(Feature(
    "signed_aggr_flow_20", 1, "numeric", "dimensionless", "ratio",
    lambda b: _signed_flow(b, 20),
    dependencies=TRADES, lookback=20,
    invalid_policy="If no trades occur, EPS in the denominator yields zero. Zero may therefore indicate no observation rather than balanced flow.",
    observable_description="(buy-initiated volume - sell-initiated volume) / total volume over 20 ticks, in [-1, 1].",
    economic_interpretation="Directional bias of aggressive orders",
    tags=("trade_flow",)))
register(Feature(
    "signed_aggr_flow_100", 1, "numeric", "dimensionless", "ratio",
    lambda b: _signed_flow(b, 100),
    dependencies=TRADES, lookback=100,
    invalid_policy="If no trades occur, EPS in the denominator yields zero. Zero may therefore indicate no observation rather than balanced flow.",
    observable_description="(buy-initiated volume - sell-initiated volume) / total volume over 100 ticks, in [-1, 1].",
    economic_interpretation="Directional bias of aggressive orders over a longer window. "
                            "former `trade_imbalance_signed` has the same computation, so that name was removed",
    tags=("trade_flow",)))
register(Feature(
    "vol_flow", 1, "numeric", "quantity", "quantity",
    lambda b: rolling_sum(np.asarray(b.data["buy_volume"], dtype=float), 20)
    + rolling_sum(np.asarray(b.data["sell_volume"], dtype=float), 20),
    dependencies=TRADES, lookback=20,
    invalid_policy="Zero on ticks without trades. The first 20 ticks sum the available observations.",
    observable_description="Total traded volume over the preceding 20 ticks.",
    economic_interpretation="trading activity",
    normalization_scope="symbol", tags=("trade_flow",)))
register(Feature(
    "trade_event_indicator", 1, "boolean", "boolean", "0/1",
    lambda b: ((np.asarray(b.data["buy_volume"], dtype=float)
                + np.asarray(b.data["sell_volume"], dtype=float)) > 0.0).astype(float),
    dependencies=TRADES,
    invalid_policy="Zero if total traded volume at the tick is zero.",
    observable_description="Whether any trade occurred at this tick",
    economic_interpretation="An indicator rather than a market state. An expression input rather than a threshold axis",
    tags=("trade_flow", "event", "event_marker")))








def _minutes_since_open(book: Book) -> np.ndarray:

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
    
    bid = np.where(bid_price > 0.0, bid_price, np.nan)
    ask = np.where(ask_price > 0.0, ask_price, np.nan)
    gaps = np.concatenate([bid[:, :-1] - bid[:, 1:], ask[:, 1:] - ask[:, :-1]], axis=1)
    gaps = np.where(np.isfinite(gaps) & (gaps > 0.0), gaps, np.inf)
    tick = gaps.min(axis=1)
    return np.where(np.isfinite(tick), tick, np.nan)


def tick_size_bps_arrays(bid_price: np.ndarray, ask_price: np.ndarray, mid: np.ndarray) -> np.ndarray:
    
    tick = tick_size_won_arrays(bid_price, ask_price)
    return np.where(np.isfinite(tick) & np.isfinite(mid) & (mid > 0.0), tick / mid * 1e4, np.nan)


def _tick_size_bps(book: Book) -> np.ndarray:
    return tick_size_bps_arrays(book.bid_price, book.ask_price, book.mid)


register(Feature(
    "trade_rate_session", 1, "numeric", "count", "per_minute", _trade_rate_session,
    dependencies=TRADES + ("time_s",), time_basis="clock",
    invalid_policy="Use a one-minute denominator before one minute has elapsed since 09:00. Ticks without trades count as zero.",
    observable_description="Number of ticks with trades since session start / elapsed minutes.",
    economic_interpretation="Activity of the stock during the current session. Comparisons across stocks at the same time are meaningful.",
    tags=("context", "trade_flow")))
register(Feature(
    "spread_ticks_session_mean", 1, "numeric", "count", "ticks", _spread_ticks_session_mean,
    dependencies=("bid_price", "ask_price"), min_book_depth=2, time_basis="clock",
    invalid_policy="Exclude nonfinite spread_ticks from the mean. NaN if no valid ticks exist.",
    observable_description="Mean spread_ticks since session start.",
    economic_interpretation="Whether the stock has a wide spread during the day. Unlike instantaneous spread_ticks, this describes stock-day context; unlike bps, it is not confounded by price level.",
    tags=("context", "order_book")))
register(Feature(
    "mid_range_session_bps", 1, "numeric", "return", "bps", _mid_range_session_bps,
    dependencies=("bid_price", "ask_price"), min_book_depth=1, time_basis="clock",
    invalid_policy="Use the first valid mid as the reference. NaN if no valid mid exists.",
    observable_description="(maximum mid - minimum mid) / first valid mid since session start, in bps.",
    economic_interpretation="Price movement of the stock today",
    tags=("context", "price")))
register(Feature(
    "tick_size_bps", 1, "numeric", "return", "bps", _tick_size_bps,
    dependencies=("bid_price", "ask_price"), min_book_depth=2,
    invalid_policy="Minimum spacing between adjacent quote levels. NaN if neither side has usable adjacent levels.",
    observable_description="tick size / mid, in bps.",
    economic_interpretation="Determines how many ticks correspond to a bps rule. A single tick in a low-priced stock may span tens of bps.",
    tags=("context", "price")))






DEFAULT_PRIORITY_FEATURES: tuple[str, ...] = ("deep_depth_imbalance_6_10",)






SEARCHABLE = "SEARCHABLE"
THRESHOLD_LITERAL = "literal"
THRESHOLD_PRIOR_VALID_DAY_SYMBOL_QUANTILE = "prior_valid_day_symbol_quantile"
THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE = "rolling_prior_100_ticks_quantile"
THRESHOLD_LITERAL_TIME_RANGE = "literal_time_range"
THRESHOLD_BOOLEAN = "boolean"
THRESHOLD_EXECUTION_ONLY = "execution_only"
THRESHOLD_DERIVED_INPUT_ONLY = "derived_input_only"
THRESHOLD_DERIVED_DUPLICATE = "derived_duplicate"
FEATURE_THRESHOLD_KINDS = frozenset({
    THRESHOLD_LITERAL,
    THRESHOLD_PRIOR_VALID_DAY_SYMBOL_QUANTILE,
    THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
    THRESHOLD_LITERAL_TIME_RANGE,
    THRESHOLD_BOOLEAN,
    THRESHOLD_EXECUTION_ONLY,
    THRESHOLD_DERIVED_INPUT_ONLY,
    THRESHOLD_DERIVED_DUPLICATE,
})


@dataclass(frozen=True)
class FeatureUsePolicy:
    

    threshold_kinds: tuple[str, ...]
    note: str
    natural_thresholds: tuple[float, ...] = ()
    required_context: tuple[str, ...] = ()
    duplicate_of: str | None = None
    automatic_q_search: bool = False

    def as_agent_dict(self) -> dict[str, Any]:

        return {
            "allowed": list(self.threshold_kinds),
            "natural_thresholds": list(self.natural_thresholds),
            "duplicate_of": self.duplicate_of,
            "note": self.note,
        }


def _use_policy(*threshold_kinds: str, note: str,
                natural_thresholds: tuple[float, ...] = (),
                required_context: tuple[str, ...] = (),
                duplicate_of: str | None = None,
                automatic_q_search: bool | None = None) -> FeatureUsePolicy:
    if automatic_q_search is None:
        automatic_q_search = (
            THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE in threshold_kinds
            and not required_context)
    return FeatureUsePolicy(
        threshold_kinds=tuple(threshold_kinds), note=note,
        natural_thresholds=natural_thresholds, required_context=required_context,
        duplicate_of=duplicate_of, automatic_q_search=automatic_q_search)


FEATURE_USE_POLICIES: dict[str, FeatureUsePolicy] = {

    "mid_price": _use_policy(THRESHOLD_EXECUTION_ONLY, note="price level is execution only"),
    "bid_1": _use_policy(THRESHOLD_EXECUTION_ONLY, note="entry posting price/mark price"),
    "ask_1": _use_policy(THRESHOLD_EXECUTION_ONLY, note="entry fill price/mark price"),
    "vamp_bbo": _use_policy(THRESHOLD_EXECUTION_ONLY, note="Raw VAMP is for execution only."),
    "vamp_5": _use_policy(THRESHOLD_EXECUTION_ONLY, note="Raw VAMP is for execution only."),
    "vamp_10": _use_policy(THRESHOLD_EXECUTION_ONLY, note="Raw VAMP is for execution only."),


    "spread_bps": _use_policy(
        THRESHOLD_DERIVED_INPUT_ONLY,
        note="Direct quantile or raw-value comparisons are prohibited. Use as an input to spread_to_round_trip_cost_ratio."),
    "spread_to_round_trip_cost_ratio": _use_policy(
        THRESHOLD_LITERAL,
        note="Only ratios to the fixed round-trip cost allow raw-value comparisons"),
    "spread_ticks": _use_policy(
        THRESHOLD_LITERAL, natural_thresholds=(1.0, 2.0, 3.0),
        note="Absolute number of price ticks. The same tick count has the same interpretation across price levels"),


    "book_imbalance": _use_policy(
        THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE, THRESHOLD_LITERAL,
        note="Preserve raw values. Automatic search uses only quantiles of the preceding 100 ticks for each stock.",
        natural_thresholds=(0.0,)),
    "queue_imbalance_best": _use_policy(
        THRESHOLD_DERIVED_DUPLICATE,
        note="A monotonic transformation of book_imbalance; do not use as a separate axis.",
        duplicate_of="book_imbalance"),
    "microprice_dev_bps": _use_policy(
        THRESHOLD_DERIVED_DUPLICATE,
        note="microprice_dev_bps / spread_bps = book_imbalance / 2; do not use as a separate axis.",
        duplicate_of="book_imbalance"),
    "deep_depth_imbalance_6_10": _use_policy(
        THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE, THRESHOLD_LITERAL,
        note="Preserve raw values. Automatic search uses only quantiles of the preceding 100 ticks for each stock.",
        natural_thresholds=(0.0,)),
    "bid_depth_concentration": _use_policy(
        THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE, THRESHOLD_LITERAL,
        note="Preserve raw values. Automatic search uses only quantiles of the preceding 100 ticks for each stock."),
    "ask_depth_concentration": _use_policy(
        THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE, THRESHOLD_LITERAL,
        note="Preserve raw values. Automatic search uses only quantiles of the preceding 100 ticks for each stock."),


    "ofi_cks_1": _use_policy(THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
                              note="Only quantiles of the preceding 100 ticks for the same stock are allowed."),
    "ofi_depth_5": _use_policy(THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
                                note="Only quantiles of the preceding 100 ticks for the same stock are allowed."),
    "ofi_depth_10": _use_policy(THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
                                 note="Only quantiles of the preceding 100 ticks for the same stock are allowed."),
    "bid_depth_total_5": _use_policy(THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
                                      note="Only quantiles of the preceding 100 ticks for the same stock are allowed."),
    "ask_depth_total_5": _use_policy(THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
                                      note="Only quantiles of the preceding 100 ticks for the same stock are allowed."),
    "bid_depth_total_10": _use_policy(THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
                                       note="Only quantiles of the preceding 100 ticks for the same stock are allowed."),
    "ask_depth_total_10": _use_policy(THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
                                       note="Only quantiles of the preceding 100 ticks for the same stock are allowed."),
    "bid_queue_depth_at_l1": _use_policy(THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
                                          note="Only quantiles of the preceding 100 ticks for the same stock are allowed."),
    "book_slope_bid": _use_policy(THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
                                   note="Only quantiles of the preceding 100 ticks for the same stock are allowed."),
    "book_slope_ask": _use_policy(THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
                                   note="Only quantiles of the preceding 100 ticks for the same stock are allowed."),
    "vol_flow": _use_policy(THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
                             note="Only quantiles of the preceding 100 ticks for the same stock are allowed."),


    "signed_aggr_flow_20": _use_policy(
        THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE, THRESHOLD_LITERAL,
        note="Preserve raw values. Automatic search uses only quantiles of the preceding 100 ticks for each stock.", natural_thresholds=(0.0,)),
    "signed_aggr_flow_100": _use_policy(
        THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE, THRESHOLD_LITERAL,
        note="Preserve raw values. Automatic search uses only quantiles of the preceding 100 ticks for each stock.", natural_thresholds=(0.0,)),
    "book_imbalance_velocity": _use_policy(
        THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
        note="Only quantiles of the preceding 100 ticks for the same stock are allowed."),
    "microprice_velocity": _use_policy(
        THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
        note="Only quantiles of the preceding 100 ticks for the same stock are allowed."),


    "mid_return_5t_bps": _use_policy(
        THRESHOLD_DERIVED_INPUT_ONLY,
        note="Threshold comparisons are prohibited because discrete ticks make quantiles form a staircase. Use mid_return_5t_ticks for conditions."),
    "mid_return_20t_bps": _use_policy(
        THRESHOLD_DERIVED_INPUT_ONLY,
        note="Threshold comparisons are prohibited because discrete ticks make quantiles form a staircase. Use mid_return_20t_ticks for conditions."),
    "mid_return_5t_ticks": _use_policy(
        THRESHOLD_LITERAL, natural_thresholds=(0.0,), note="Absolute price movement in half-tick increments."),
    "mid_return_20t_ticks": _use_policy(
        THRESHOLD_LITERAL, natural_thresholds=(0.0,), note="Absolute price movement in half-tick increments."),
    "mid_return_100t_bps": _use_policy(THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
                                        note="Only quantiles of the preceding 100 ticks for the same stock are allowed."),


    "bid_best_price_drop_count_50t": _use_policy(
        THRESHOLD_LITERAL, THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
        note="Integer counts allow raw-value comparisons. Quantiles require fixed liquidity and time-of-day contexts.",
        required_context=("liquidity_regime", "minute_of_session")),
    "ask_best_price_drop_count_50t": _use_policy(
        THRESHOLD_LITERAL, THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
        note="Integer counts allow raw-value comparisons. Quantiles require fixed liquidity and time-of-day contexts.",
        required_context=("liquidity_regime", "minute_of_session")),
    "minute_of_session": _use_policy(
        THRESHOLD_LITERAL_TIME_RANGE,
        note="A trading-time filter rather than a signal. Only fixed start and end times are allowed."),
    "trade_event_indicator": _use_policy(
        THRESHOLD_BOOLEAN,
        note="Only True or False is allowed."),


    "trade_rate_session": _use_policy(
        THRESHOLD_LITERAL, note="Absolute trade ticks per minute. Rolling quantiles are prohibited because this value accumulates within the session."),
    "spread_ticks_session_mean": _use_policy(
        THRESHOLD_LITERAL, note="Absolute tick count. Rolling quantiles are prohibited because this value accumulates within the session."),
    "mid_range_session_bps": _use_policy(
        THRESHOLD_LITERAL, note="Absolute value in bps. Rolling quantiles are prohibited because this value accumulates within the session."),
    "tick_size_bps": _use_policy(
        THRESHOLD_LITERAL, note="Absolute value in bps; a proxy for price level."),
}


def feature_use_policy(name: str) -> FeatureUsePolicy:
    
    return FEATURE_USE_POLICIES[resolve(str(name))]


def quantile_state_key(feature: str, direction: str) -> tuple[str, str]:
    
    name = resolve(str(feature))
    while FEATURE_USE_POLICIES[name].duplicate_of is not None:
        name = resolve(str(FEATURE_USE_POLICIES[name].duplicate_of))
    return name, str(direction)




@dataclass(frozen=True)
class FeatureAvailability:
    

    feature: str
    available: bool
    reason: str | None = None


def feature_availability(capabilities: DataCapabilities) -> tuple[FeatureAvailability, ...]:
    
    out: list[FeatureAvailability] = []
    for name in sorted(FEATURES):
        spec = FEATURES[name]
        missing = tuple(d for d in spec.dependencies if d not in capabilities.fields)
        if missing:
            out.append(FeatureAvailability(name, False, "No source field: " + ", ".join(missing)))
        elif spec.min_book_depth and capabilities.book_depth < spec.min_book_depth:
            out.append(FeatureAvailability(
                name, False,
                f"quote level depth {spec.min_book_depth} required, data are {capabilities.book_depth}"))
        else:
            out.append(FeatureAvailability(name, True))
    return tuple(out)


def available_features(capabilities: DataCapabilities) -> tuple[str, ...]:
    
    return tuple(a.feature for a in feature_availability(capabilities) if a.available)


def compute_features(names: Iterable[str], book: Book) -> dict[str, np.ndarray]:
    
    usable = set(available_features(book.capabilities))
    out: dict[str, np.ndarray] = {}
    for raw in names:
        name = resolve(str(raw))
        if name not in FEATURES:
            raise KeyError(f"not in the registry feature: {raw}")
        if name not in usable:
            continue
        out[name] = np.asarray(FEATURES[name].compute(book), dtype=float)
    return out


def definition_ids(names: Iterable[str] | None = None) -> dict[str, str]:
    
    return {resolve(str(n)): FEATURES[resolve(str(n))].definition_id
            for n in (list_features() if names is None else names)}




@dataclass(frozen=True)
class Operator:
    

    op: str
    required: tuple[str, ...]
    inputs: Mapping[str, str] = field(default_factory=dict)
    output: Callable[[Mapping[str, TypeInfo], Mapping[str, Any]], TypeInfo] | None = None
    domains: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    thresholds: tuple[str, ...] = ()
    temporal: bool = False
    output_doc: str = ""
    doc: str = ""


def _ratio_type(kids: Mapping[str, TypeInfo], node: Mapping[str, Any]) -> TypeInfo:
    numerator, denominator = kids["numerator"], kids["denominator"]
    if numerator.dimension == denominator.dimension:
        return TypeInfo("numeric", "dimensionless", "ratio")
    return TypeInfo("numeric", f"{numerator.dimension}_per_{denominator.dimension}",
                    f"{numerator.unit}/{denominator.unit}")


def _raw_type(kids: Mapping[str, TypeInfo], node: Mapping[str, Any]) -> TypeInfo:
    field = str(node.get("field") or "")
    if field not in RAW_FIELD_TYPES:
        raise ValueError(f"raw field value: {field!r}")
    if field in {"bid_price", "ask_price", "bid_qty", "ask_qty"}:
        level = node.get("level")
        if not _is_integer(level) or not 1 <= int(level) <= 10:
            raise ValueError("level for a raw quote field must be an integer in 1..10")
    elif "level" in node:
        raise ValueError(f"{field} must not include level")
    return RAW_FIELD_TYPES[field]


def _literal_type(kids: Mapping[str, TypeInfo], node: Mapping[str, Any]) -> TypeInfo:
    value = node["value"]
    if isinstance(value, bool) or not isinstance(value, numbers.Real) or not np.isfinite(float(value)):
        raise ValueError("literal.value must be a finite number")
    return DERIVED_NUMERIC


def _same_or_derived(kids: Mapping[str, TypeInfo], node: Mapping[str, Any]) -> TypeInfo:
    left, right = kids["left"], kids["right"]
    return left if left.dimension == right.dimension else DERIVED_NUMERIC


OPERATORS: dict[str, Operator] = {op.op: op for op in (
    Operator("literal", ("value",), output=_literal_type,
             output_doc="numeric / dimensionless",
             doc="The same finite numeric constant at every tick, e.g. {op: literal, value: 1}. Not a threshold parameter."),
    Operator("primitive", ("primitive_id",),
             output=lambda kids, node: FEATURES[resolve(str(node["primitive_id"]))].type_info,
             output_doc="that feature type", doc="One feature value."),
    Operator("raw", ("field",), output=_raw_type,
             output_doc="source field type", doc="Raw quote-level or trade inputs at the current tick."),
    Operator("compare", ("input", "comparator", "value"),
             inputs={"input": "numeric"},
             output=lambda kids, node: BOOLEAN,
             domains={"comparator": ("<", "<=", "==", ">", ">=")},
             thresholds=("value",),
             output_doc="boolean",
             doc="Return a Boolean comparison with a threshold. Only `value` is a threshold."),
    Operator("compare_values", ("left", "right", "comparator"),
             inputs={"left": "numeric", "right": "numeric"},
             output=lambda kids, node: BOOLEAN,
             domains={"comparator": ("<", "<=", "==", ">", ">=")},
             output_doc="boolean", doc="Direct comparison of two causal expression values"),
    Operator("all", ("args",), inputs={"args": "boolean_list"},
             output=lambda kids, node: BOOLEAN, output_doc="boolean", doc="all true"),
    Operator("any", ("args",), inputs={"args": "boolean_list"},
             output=lambda kids, node: BOOLEAN, output_doc="boolean", doc="any true"),
    Operator("ratio", ("numerator", "denominator", "zero_policy"),
             inputs={"numerator": "numeric", "denominator": "numeric"},
             output=_ratio_type,
             domains={"zero_policy": ("nan", "reject", "zero")},
             output_doc="dimensionless if input dimensions match; a_per_b otherwise", doc="division"),
    Operator("add", ("left", "right"), inputs={"left": "numeric", "right": "numeric"},
             output=_same_or_derived, output_doc="numeric", doc="addition"),
    Operator("subtract", ("left", "right"),
             inputs={"left": "numeric", "right": "numeric"},
             output=_same_or_derived, output_doc="numeric", doc="subtraction"),
    Operator("multiply", ("left", "right"),
             inputs={"left": "numeric", "right": "numeric"},
             output=lambda kids, node: DERIVED_NUMERIC, output_doc="numeric", doc="multiplication"),
    Operator("divide", ("left", "right"),
             inputs={"left": "numeric", "right": "numeric"},
             output=lambda kids, node: DERIVED_NUMERIC, output_doc="numeric", doc="safe division"),
    Operator("absolute", ("input",), inputs={"input": "numeric"},
             output=lambda kids, node: kids["input"], output_doc="numeric", doc="absolute value"),
    Operator("negate", ("input",), inputs={"input": "numeric"},
             output=lambda kids, node: kids["input"], output_doc="numeric", doc="negation"),
    Operator("log1p", ("input",), inputs={"input": "numeric"},
             output=lambda kids, node: DERIVED_NUMERIC, output_doc="numeric", doc="log(1+x)"),
    Operator("difference", ("input", "lag", "time_basis"),
             inputs={"input": "numeric"},
             output=lambda kids, node: kids["input"],
             domains={"time_basis": ("tick", "clock")},
             temporal=True, output_doc="same dimension as the input", doc="Difference from the value `lag` observations earlier."),
    Operator("rolling_zscore", ("input", "window", "min_observations", "time_basis"),
             inputs={"input": "numeric"},
             output=lambda kids, node: ZSCORE,
             domains={"time_basis": ("tick", "clock")},
             temporal=True, output_doc="dimensionless (sigma)",
             doc="Causal z-score. Replaces the three former `zscore(x, n)` features."),
    Operator("rolling_sum", ("input", "window", "time_basis"),
             inputs={"input": "numeric"},
             output=lambda kids, node: kids["input"],
             domains={"time_basis": ("tick", "clock")},
             temporal=True, output_doc="same dimension as the input", doc="rolling sum"),
    Operator("rolling_mean", ("input", "window", "time_basis"),
             inputs={"input": "numeric"}, output=lambda kids, node: kids["input"],
             domains={"time_basis": ("tick",)}, temporal=True,
             output_doc="same dimension as the input", doc="causal rolling mean"),
    Operator("rolling_std", ("input", "window", "time_basis"),
             inputs={"input": "numeric"}, output=lambda kids, node: kids["input"],
             domains={"time_basis": ("tick",)}, temporal=True,
             output_doc="same dimension as the input", doc="causal rolling standard deviation"),
    Operator("rolling_min", ("input", "window", "time_basis"),
             inputs={"input": "numeric"}, output=lambda kids, node: kids["input"],
             domains={"time_basis": ("tick",)}, temporal=True,
             output_doc="same dimension as the input", doc="causal rolling minimum"),
    Operator("rolling_max", ("input", "window", "time_basis"),
             inputs={"input": "numeric"}, output=lambda kids, node: kids["input"],
             domains={"time_basis": ("tick",)}, temporal=True,
             output_doc="same dimension as the input", doc="causal rolling maximum"),
    Operator("crossover", ("input", "threshold", "direction", "equality"),
             inputs={"input": "numeric"},
             output=lambda kids, node: EVENT,
             domains={"direction": ("above", "below"),
                      "equality": ("from_equal", "strict")},
             thresholds=("threshold",),
             temporal=True, output_doc="event (true only on that tick)",
             doc="at the threshold-crossing instant. up/down is above/below alias. inclusive or true must be from_equal, "
                 "false must be strict. from_equal allows equality only at the previous boundary; the current value must cross it"),
    Operator("persistence", ("condition", "window", "min_true", "time_basis"),
             inputs={"condition": "boolean"},
             output=lambda kids, node: BOOLEAN,
             domains={"time_basis": ("tick", "clock")},
             temporal=True, output_doc="boolean",
             doc="condition true at least a specified number of times within the window"),
    Operator("sequence", ("setup", "trigger", "min_lag", "max_lag", "time_basis"),
             inputs={"setup": "boolean", "trigger": "boolean"},
             output=lambda kids, node: EVENT,
             domains={"time_basis": ("tick", "clock")},
             temporal=True, output_doc="event (true only on that tick)",
             doc="A followed by B within the specified interval."),
    Operator("sequence_once", ("setup", "trigger", "min_lag", "max_lag", "time_basis"),
             inputs={"setup": "boolean", "trigger": "boolean"},
             output=lambda kids, node: EVENT,
             domains={"time_basis": ("tick", "clock")},
             temporal=True, output_doc="event (true only on that tick)",
             doc="A followed by B, emitted only once within each consecutive setup interval."),
    Operator("level_aggregate", ("side", "field", "levels", "reducer", "missing_policy"),
             output=lambda kids, node: (TypeInfo("numeric", "price", "KRW")
                                        if str(node["field"]) == "price"
                                        else TypeInfo("numeric", "quantity", "quantity")),
             domains={"side": ("ask", "bid", "both"), "field": ("price", "quantity"),
                      "reducer": ("first", "last", "mean", "sum"),
                      "missing_policy": ("mask", "reject", "zero")},
             output_doc="price for a price field; quantity for a quantity field",
             doc="Aggregate multiple quote levels into one value"),
)}




STRUCTURAL_PARAMS = frozenset({
    "window", "min_observations", "lag", "min_lag", "max_lag", "min_true", "levels", "ddof",
})

UNRESOLVED_PREFIX = "UNRESOLVED:"


class ExpressionError(ValueError):
    pass


def normalize_crossover(node: Mapping[str, Any]) -> dict[str, Any]:
    
    result = dict(node)
    direction = result.get("direction")
    if isinstance(direction, str):
        result["direction"] = {"up": "above", "down": "below"}.get(direction, direction)
    equality = result.get("equality")
    if isinstance(equality, bool):
        result["equality"] = "from_equal" if equality else "strict"
    elif equality == "inclusive":
        result["equality"] = "from_equal"
    return result


def normalize_expression(expression: Any) -> Any:
    
    if isinstance(expression, Mapping):
        node = normalize_crossover(expression) if expression.get("op") == "crossover" else expression
        return {k: normalize_expression(v) for k, v in node.items()}
    if isinstance(expression, list):
        return [normalize_expression(v) for v in expression]
    return expression


def validate_expression(expression: Mapping[str, Any], *, allow_unresolved: bool = False) -> None:
    
    infer_expression_type(expression, allow_unresolved=allow_unresolved)


def infer_expression_type(expression: Mapping[str, Any], *,
                          allow_unresolved: bool = False) -> TypeInfo:
    
    problems: list[str] = []
    info = _infer(expression, "$", problems, allow_unresolved)
    if problems:
        raise ExpressionError("Expression validation failed " + str(len(problems)) + "items:\n  - "
                              + "\n  - ".join(problems))
    assert info is not None
    return info


def _threshold_problem(value: Any, path: str, allow_unresolved: bool) -> str | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return f"{path}: The threshold must be numeric or '{UNRESOLVED_PREFIX}<name>' must be"
    if isinstance(value, str):
        if not value.startswith(UNRESOLVED_PREFIX):
            return f"{path}: The threshold must be numeric or '{UNRESOLVED_PREFIX}<name>' must be"
        if not allow_unresolved:
            return f"{path}: The threshold remains {value} is"
    return None


def _infer(node: Any, path: str, problems: list[str], allow_unresolved: bool) -> TypeInfo | None:
    if not isinstance(node, Mapping):
        problems.append(f"{path}: Not an expression node ({type(node).__name__})")
        return None
    op = node.get("op")
    if op == "crossover":
        node = normalize_crossover(node)
    if op is None:
        problems.append(f"{path}: 'op' value")
        return None
    operator = OPERATORS.get(str(op))
    if operator is None:
        problems.append(f"{path}: Unknown operator '{op}'. available options {sorted(OPERATORS)}")
        return None

    ok = True
    for name in operator.required:
        if name not in node:
            problems.append(f"{path}: '{op}' missing required argument '{name}' is missing")
            ok = False
    for name, allowed in operator.domains.items():
        if name in node and node[name] not in allowed:
            problems.append(f"{path}.{name}: '{node[name]}' is not an allowed value. {list(allowed)}")
            ok = False
    for name in STRUCTURAL_PARAMS:
        if name not in node:
            continue
        value = node[name]
        if isinstance(value, str) and value.startswith(UNRESOLVED_PREFIX):
            problems.append(
                f"{path}.{name}: structural integer UNRESOLVED was set to. A quantile cannot fill it")
            ok = False
        elif name == "levels":
            if (not isinstance(value, (list, tuple)) or len(value) != 2
                    or not all(_is_integer(v) for v in value)):
                problems.append(f"{path}.levels: must be a list of two integers ({value!r})")
                ok = False
        elif (name in {"lag", "min_lag", "max_lag"}
              and str(node.get("time_basis")) == "clock"):
            if (isinstance(value, bool) or not isinstance(value, numbers.Real)
                    or not np.isfinite(float(value))):
                problems.append(f"{path}.{name}: clock The interval must be a finite number ({value!r})")
                ok = False
        elif not _is_integer(value):

            problems.append(f"{path}.{name}: A structural argument must be an integer ({value!r})")
            ok = False
    for name in operator.thresholds:
        if name in node:
            problem = _threshold_problem(node[name], f"{path}.{name}", allow_unresolved)
            if problem:
                problems.append(problem)
                ok = False

    if str(op) == "primitive":
        name = resolve(str(node.get("primitive_id", "")))
        if name not in FEATURES:
            problems.append(f"{path}: not in the registry feature '{node.get('primitive_id')}'")
            return None

    kids: dict[str, TypeInfo] = {}
    for name, want in operator.inputs.items():
        if name not in node:
            ok = False
            continue
        if want == "boolean_list":
            items = node[name]
            if not isinstance(items, list) or not items:
                problems.append(f"{path}.{name}: bool must be a list of expressions")
                ok = False
                continue
            for index, item in enumerate(items):
                info = _infer(item, f"{path}.{name}[{index}]", problems, allow_unresolved)
                if info is None:
                    ok = False
                elif not _is_boolean(info):
                    problems.append(f"{path}.{name}[{index}]: bool requires "
                                    f"{info.value_type}/{info.dimension} is")
                    ok = False
            continue
        info = _infer(node[name], f"{path}.{name}", problems, allow_unresolved)
        if info is None:
            ok = False
        elif want == "numeric" and not _is_numeric(info):
            problems.append(f"{path}.{name}: requires a numeric value "
                            f"{info.value_type}/{info.dimension} is")
            ok = False
        elif want == "boolean" and not _is_boolean(info):
            problems.append(f"{path}.{name}: bool requires "
                            f"{info.value_type}/{info.dimension} is")
            ok = False
        else:
            kids[name] = info

    if not ok or operator.output is None:
        return None
    try:
        return operator.output(kids, node)
    except Exception as error:
        problems.append(f"{path}: Cannot determine the output type ({error})")
        return None





LEGACY_TIME_UNITS = {"ticks": "tick", "tick": "tick", "seconds": "clock", "sec": "clock",
                     "s": "clock", "clock": "clock"}


def migrate_expression(expression: Any) -> tuple[Any, list[dict[str, str]]]:
    
    changes: list[dict[str, str]] = []

    def walk(node: Any, path: str) -> Any:
        if isinstance(node, Mapping):
            out: dict[str, Any] = {}
            for key, value in node.items():
                if key == "primitive_id" and isinstance(value, str) and value in ALIASES:
                    changes.append({"path": f"{path}.{key}", "kind": "feature_alias",
                                    "legacy": value, "canonical": ALIASES[value]})
                    out[key] = ALIASES[value]
                elif (key == "unit" and isinstance(value, str) and "time_basis" not in node
                        and "time_basis" in OPERATORS.get(str(node.get("op")), Operator("", ())).domains):
                    canonical = LEGACY_TIME_UNITS.get(value, "clock")
                    changes.append({"path": f"{path}.unit", "kind": "operator_argument",
                                    "legacy": f"unit={value}", "canonical": f"time_basis={canonical}"})
                    out["time_basis"] = canonical
                else:
                    out[key] = walk(value, f"{path}.{key}")
            return out
        if isinstance(node, list):
            return [walk(item, f"{path}[{index}]") for index, item in enumerate(node)]
        return node

    return walk(expression, "$"), changes




@dataclass(frozen=True)
class FeatureStats:
    

    min: float
    max: float
    p1: float
    p99: float
    observations: int
    cases: int


@dataclass(frozen=True)
class ObservationProfile:
    

    profile_id: str
    catalog_hash: str
    dataset_hash: str
    market: str
    date_range: tuple[str, str]
    symbols: tuple[str, ...]
    stats: Mapping[str, FeatureStats]


def measure_profile(
    cases: Iterable[tuple[str, Book]],
    *,
    profile_id: str,
    dataset_hash: str,
    market: str,
    date_range: tuple[str, str],
    symbols: Sequence[str] = (),
    percentiles: tuple[float, float] = (1.0, 99.0),
) -> ObservationProfile:
    
    collected: dict[str, list[np.ndarray]] = {}
    case_count = 0
    for _, book in cases:
        case_count += 1
        for name, values in compute_features(FEATURES.keys(), book).items():
            finite = values[np.isfinite(values)]
            if len(finite):
                collected.setdefault(name, []).append(finite)
    stats: dict[str, FeatureStats] = {}
    for name, chunks in collected.items():
        vector = np.concatenate(chunks)
        low, high = np.percentile(vector, percentiles)
        stats[name] = FeatureStats(
            min=float(vector.min()), max=float(vector.max()),
            p1=float(low), p99=float(high),
            observations=int(len(vector)), cases=case_count)
    return ObservationProfile(
        profile_id=profile_id, catalog_hash=catalog_hash(), dataset_hash=dataset_hash,
        market=market, date_range=date_range, symbols=tuple(symbols), stats=stats)









DEFAULT_PROFILE_SYMBOLS = (
    "005930", "032820", "003280", "047040", "000660", "090710", "005880", "011930",
    "006910", "039980", "034020", "027360", "005380", "456160", "010170", "005935",
    "009830", "041020", "403870", "322000", "417200", "008350", "001510", "006800",
    "321370", "041910", "010140", "242040", "006340", "187660", "000390", "475150",
    "272210", "047810", "353200", "009150", "000720", "015760", "279570", "007660",
    "357880", "086520", "046120", "042700", "377220", "065170", "024060", "178320",
    "018880", "476830", "038500", "079550", "042660", "035510", "069540", "097230",
    "089030", "393890", "307750", "140410", "000270", "035420", "001440", "085620",
    "067310", "474610", "088350", "012450", "064350", "209640", "402340", "035720",
    "006400", "222800", "412350", "047050", "298380", "048410", "005860", "082920",
    "131970", "004410", "010950", "080220", "263750", "010060", "043260", "095340",
    "105560", "100790", "347700", "003490", "440110", "141080", "003670", "489790",
    "058470", "402490", "098460", "071050", "319660", "006360", "380540", "347850",
    "010820", "247540", "066570", "034220", "278470", "475580", "030530", "357580",
    "004020", "028260", "036930", "217590", "465770", "352820", "076610", "195990",
    "032500", "277880", "051910", "486990", "046890", "001040", "373220", "033160",
    "218410", "078600", "450080", "267270", "096770", "000440", "036170", "052690",
    "425040", "253590", "068270", "277810", "001820", "336260", "017960", "032350",
    "307180", "319400", "222080", "017670", "010120", "004090", "086790", "240810",
    "226950", "025860", "234340", "012330", "105840", "112610", "050890", "007120",
    "011170", "199820", "055550", "007340", "425420", "005490", "306620", "000250",
    "138080", "028670", "066970", "006260", "464080", "087010", "042520", "032830",
    "295310", "282720", "011200", "016360", "368770", "028050", "003160", "083650",
    "290660", "015750", "024740", "329180", "196170", "257720", "178920", "034730",
    "491000", "079950", "490470", "007810", "062040", "053450", "376900", "369370",
    "003530", "316140", "307950", "024850", "080580", "086280", "089970", "058610",
    "018470", "037030", "417500", "226590", "065450", "445680", "356860", "103140",
    "084370", "011780", "432720", "267260", "000150", "327260", "475830", "036540",
    "476060", "439260", "448900", "039200", "095610", "031980", "174900", "103590",
    "005940", "064400", "458350", "338840", "065440", "001550", "213420", "108860",
    "005290", "000990", "039490", "034230", "018000", "452280", "468530", "128940",
    "089230", "298040",
)

DEFAULT_PROFILE = ObservationProfile(
    profile_id="universe250_20260326.v1",
    catalog_hash="6edd7782717dd8a5",
    dataset_hash=sha256_json({
        "universe": "universe250",
        "universe250_sha256": "fa42a9b5795fa4119136a3a68c8edf76032d8c6e66e74a5bdd24f50a90fcc16c",
        "symbols": list(DEFAULT_PROFILE_SYMBOLS),
        "dates": ["20260326"], "session": "regular"})[:16],
    market="KRX",
    date_range=("20260326", "20260326"),
    symbols=DEFAULT_PROFILE_SYMBOLS,
    stats={name: FeatureStats(**values) for name, values in {
        "ask_1": {"min": 183.0, "max": 3075000.0, "p1": 1483.0, "p99": 1224000.0,
                 "observations": 10138894, "cases": 249},
        "ask_best_price_drop_count_50t": {"min": 0.0, "max": 30.0, "p1": 0.0, "p99": 8.0,
                 "observations": 10138894, "cases": 249},
        "ask_depth_concentration": {"min": 6.092130064540026e-07, "max": 1.0, "p1": 0.00033178500331785003, "p99": 0.6557377049180327,
                 "observations": 10138894, "cases": 249},
        "ask_depth_total_10": {"min": 3.0, "max": 1799828.0, "p1": 236.0, "p99": 408101.7700000033,
                 "observations": 10138894, "cases": 249},
        "ask_depth_total_5": {"min": 3.0, "max": 1332522.0, "p1": 103.0, "p99": 202317.2800000012,
                 "observations": 10138894, "cases": 249},
        "bid_1": {"min": 182.0, "max": 3074000.0, "p1": 1479.0, "p99": 1222000.0,
                 "observations": 10138894, "cases": 249},
        "bid_best_price_drop_count_50t": {"min": 0.0, "max": 34.0, "p1": 0.0, "p99": 8.0,
                 "observations": 10138894, "cases": 249},
        "bid_depth_concentration": {"min": 3.804443971002528e-07, "max": 0.9997182304874612, "p1": 0.0001438021282714984, "p99": 0.5426829268292683,
                 "observations": 10138894, "cases": 249},
        "bid_depth_total_10": {"min": 3.0, "max": 2823725.0, "p1": 316.0, "p99": 1105837.0,
                 "observations": 10138894, "cases": 249},
        "bid_depth_total_5": {"min": 3.0, "max": 2005282.0, "p1": 125.0, "p99": 491539.0,
                 "observations": 10138894, "cases": 249},
        "bid_queue_depth_at_l1": {"min": 1.0, "max": 576598.0, "p1": 1.0, "p99": 58426.0700000003,
                 "observations": 10138894, "cases": 249},
        "book_imbalance": {"min": -0.9999921757942547, "max": 0.9999957555268346, "p1": -0.993514915693904, "p99": 0.9932203389830508,
                 "observations": 10138894, "cases": 249},
        "book_imbalance_velocity": {"min": -1.999973955953494, "max": 1.9998860062122448, "p1": -1.3234439369759265, "p99": 1.3123463165088847,
                 "observations": 10138645, "cases": 249},
        "book_slope_ask": {"min": 4.562012577468676e-06, "max": 4800.0, "p1": 0.00010026726245087534, "p99": 23.391812865497077,
                 "observations": 9881016, "cases": 249},
        "book_slope_bid": {"min": 1.99473191301772e-06, "max": 2333.3333333333335, "p1": 4.4497450796676136e-05, "p99": 15.810276679841897,
                 "observations": 9882306, "cases": 249},
        "deep_depth_imbalance_6_10": {"min": -0.9990913496486552, "max": 1.0, "p1": -0.8776875298614429, "p99": 0.9465648854961832,
                 "observations": 9882306, "cases": 249},
        "microprice_dev_bps": {"min": -164.95898368923287, "max": 642.8862180040205, "p1": -16.00510567857213, "p99": 15.978964401294498,
                 "observations": 10138894, "cases": 249},
        "microprice_velocity": {"min": -1306.855549762555, "max": 1751.7315206558235, "p1": -11.079104619044045, "p99": 10.89211299965646,
                 "observations": 10138645, "cases": 249},
        "mid_price": {"min": 182.5, "max": 3074500.0, "p1": 1481.0, "p99": 1223000.0,
                 "observations": 10138894, "cases": 249},
        "mid_return_100t_bps": {"min": -1636.363636363637, "max": 2188.473520249221, "p1": -72.37635705669487, "p99": 75.68886214507602,
                 "observations": 10138894, "cases": 249},
        "mid_return_20t_bps": {"min": -1486.9176770899805, "max": 1728.9719626168232, "p1": -33.395176252318805, "p99": 34.27592116538092,
                 "observations": 10138894, "cases": 249},
        "mid_return_5t_bps": {"min": -1233.2268370607026, "max": 1728.9719626168232, "p1": -20.470829068577334, "p99": 20.24291497975783,
                 "observations": 10138894, "cases": 249},
        "minute_of_session": {"min": 0.0001294666666581179, "max": 389.9999754500001, "p1": 3.7499623333333147, "p99": 385.42763641666664,
                 "observations": 10138894, "cases": 249},
        "ofi_cks_1": {"min": -480104.0, "max": 469262.0, "p1": -1078.0, "p99": 1000.0,
                 "observations": 10138894, "cases": 249},
        "ofi_depth_10": {"min": -3959997.0, "max": 3846655.0, "p1": -23271.0, "p99": 22845.0,
                 "observations": 10138894, "cases": 249},
        "ofi_depth_5": {"min": -2304733.0, "max": 2256914.0, "p1": -9563.0, "p99": 9170.0,
                 "observations": 10138894, "cases": 249},
        "queue_imbalance_best": {"min": 3.91210287265714e-06, "max": 0.9999978777634173, "p1": 0.00324254215304799, "p99": 0.9966101694915255,
                 "observations": 10138894, "cases": 249},
        "signed_aggr_flow_100": {"min": -1.0, "max": 1.0, "p1": -0.9716349541930938, "p99": 0.9441668477080163,
                 "observations": 10138894, "cases": 249},
        "signed_aggr_flow_20": {"min": -1.0, "max": 1.0, "p1": -0.9999999999999983, "p99": 0.9999999999999984,
                 "observations": 10138894, "cases": 249},
        "spread_bps": {"min": 3.252561392096276, "max": 1407.7025232403719, "p1": 5.121638924455826, "p99": 54.794520547945204,
                 "observations": 10138894, "cases": 249},
        "spread_to_round_trip_cost_ratio": {"min": 0.14141571269983808, "max": 61.204457532190084, "p1": 0.22267995323720982, "p99": 2.3823704586063132,
                 "observations": 10138894, "cases": 249},
        "trade_event_indicator": {"min": 0.0, "max": 1.0, "p1": 0.0, "p99": 1.0,
                 "observations": 10138894, "cases": 249},
        "vamp_10": {"min": 182.9616376481957, "max": 3078285.714285714, "p1": 1478.542927865306, "p99": 1225420.9381740713,
                 "observations": 9880437, "cases": 249},
        "vamp_5": {"min": 183.33147982091148, "max": 3074353.982300885, "p1": 1478.1433217435488, "p99": 1224497.4859190984,
                 "observations": 9881016, "cases": 249},
        "vamp_bbo": {"min": 182.43445546839408, "max": 3074312.5, "p1": 1480.897426046869, "p99": 1222893.391902217,
                 "observations": 10138894, "cases": 249},
        "vol_flow": {"min": 0.0, "max": 794280.0, "p1": 0.0, "p99": 21226.0,
                 "observations": 10138894, "cases": 249},

        "trade_rate_session": {"min": 0.0, "max": 409.2665337851994, "p1": 7.55204918975527, "p99": 383.9482307305048,
                 "observations": 9904097, "cases": 249},
        "spread_ticks_session_mean": {"min": 1.0, "max": 22.333333333333332, "p1": 1.002312736512, "p99": 4.701478754222658,
                 "observations": 9904097, "cases": 249},
        "mid_range_session_bps": {"min": 0.0, "max": 3547.773125237914, "p1": 116.56143759106362, "p99": 2550.4377617053674,
                 "observations": 9904097, "cases": 249},
        "tick_size_bps": {"min": 3.252561392096276, "max": 54.794520547945204, "p1": 4.932182490752158, "p99": 24.067388688327316,
                 "observations": 9904097, "cases": 249},

        "spread_ticks": {"min": 0.25, "max": 106.0, "p1": 1.0, "p99": 6.0,
                 "observations": 9904097, "cases": 249},
        "mid_return_5t_ticks": {"min": -96.5, "max": 111.0, "p1": -2.0, "p99": 2.0,
                 "observations": 9904097, "cases": 249},
        "mid_return_20t_ticks": {"min": -116.5, "max": 111.0, "p1": -3.0, "p99": 3.5,
                 "observations": 9904097, "cases": 249},
    }.items()},
)




@dataclass(frozen=True)
class WorkflowPolicy:
    

    hypothesis_visible: frozenset[str]
    grounding_visible: frozenset[str]
    guard_searchable: frozenset[str]
    execution_only: frozenset[str]


def default_policy() -> WorkflowPolicy:
    
    causal = {n for n, f in FEATURES.items() if f.causal}
    visible = {
        n for n in causal
        if not set(feature_use_policy(n).threshold_kinds) & {
            THRESHOLD_EXECUTION_ONLY,
            THRESHOLD_DERIVED_INPUT_ONLY,
            THRESHOLD_DERIVED_DUPLICATE,
        }
    }
    q_searchable = {
        n for n in visible
        if (THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE in feature_use_policy(n).threshold_kinds
            and feature_use_policy(n).automatic_q_search)
    }
    execution_only = {
        n for n in causal
        if THRESHOLD_EXECUTION_ONLY in feature_use_policy(n).threshold_kinds
    }
    return WorkflowPolicy(
        hypothesis_visible=frozenset(visible),
        grounding_visible=frozenset(visible),
        guard_searchable=frozenset(q_searchable),
        execution_only=frozenset(execution_only),
    )


def guard_axes(policy: WorkflowPolicy | None = None) -> tuple[str, ...]:
    
    return tuple(sorted((policy or default_policy()).guard_searchable))






NON_CONDITION_THRESHOLD_KINDS = frozenset({
    THRESHOLD_EXECUTION_ONLY,
    THRESHOLD_DERIVED_DUPLICATE,
    THRESHOLD_DERIVED_INPUT_ONLY,
})




REPRESENTATIONS = ("LEVEL", "PRE_ANCHOR_CHANGE", "PERSISTENCE", "SEQUENCE", "COMPOSITE")





CLAIM_OPS = frozenset({"primitive", "raw", "level_aggregate",
                       "ratio", "add", "subtract", "multiply", "divide",
                       "absolute", "negate", "log1p"})

_TEMPORAL_OPS = frozenset({"difference", "persistence", "sequence", "sequence_once"})


def expression_ops(expression: Any) -> set[str]:
    
    out: set[str] = set()
    stack = [expression]
    while stack:
        node = stack.pop()
        if isinstance(node, Mapping):
            if node.get("op"):
                out.add(str(node["op"]))
            stack.extend(node.values())
        elif isinstance(node, list):
            stack.extend(node)
    return out


def _walk_expression(expression: Any) -> list[Any]:
    
    out: list[Any] = []
    stack = [expression]
    while stack:
        node = stack.pop()
        out.append(node)
        if isinstance(node, Mapping):
            stack.extend(node.values())
        elif isinstance(node, list):
            stack.extend(node)
    return out


def _cut_count(expression: Any) -> int:
    
    return sum(1 for node in _walk_expression(expression)
               if isinstance(node, Mapping) and node.get("op") in {"compare", "crossover"})


def _merges_features(expression: Any) -> bool:
    
    for node in _walk_expression(expression):
        if not isinstance(node, Mapping) or node.get("op") not in {"compare", "crossover"}:
            continue
        target = node.get("input")
        if not isinstance(target, Mapping):
            continue
        names = {str(x["primitive_id"]) for x in _walk_expression(target)
                 if isinstance(x, Mapping) and x.get("op") == "primitive"}
        if len(names) > 1:
            return True
    return False


def representation_matches(representation: str, expression: Any) -> bool:
    
    ops = expression_ops(expression)
    composite = _cut_count(expression) == 1 and _merges_features(expression)
    if representation == "LEVEL":
        return not ops & _TEMPORAL_OPS and not composite
    if representation == "PRE_ANCHOR_CHANGE":
        return "difference" in ops
    if representation == "PERSISTENCE":
        return "persistence" in ops
    if representation == "SEQUENCE":
        return bool(ops & {"sequence", "sequence_once"})
    if representation == "COMPOSITE":
        return composite
    return False


def condition_problem(name: str) -> str | None:
    
    resolved = resolve(str(name))
    if resolved not in FEATURES:
        return None
    policy = feature_use_policy(resolved)
    blocked = set(policy.threshold_kinds) & NON_CONDITION_THRESHOLD_KINDS
    if not blocked:
        return None
    detail = policy.as_agent_dict()
    alternative = detail.get("duplicate_of")
    hint = f" instead {alternative} use." if alternative else ""
    return (f"{resolved} cannot be the target of a threshold comparison ({sorted(blocked)[0]}).{hint} "
            f"rule: {detail.get('note') or 'catalog policy'}. "
            f"May be used as an input to another expression")


def agent_causal_policy() -> WorkflowPolicy:
    
    causal = frozenset(name for name, spec in FEATURES.items() if spec.causal)
    return dataclasses.replace(default_policy(),
                               hypothesis_visible=causal, grounding_visible=causal)


def agent_vocabulary(
    *,
    profile: ObservationProfile | None = None,
    policy: WorkflowPolicy | None = None,
    capabilities: DataCapabilities | None = None,
    visibility: str = "grounding_visible",
) -> dict[str, Any]:
    
    profile = DEFAULT_PROFILE if profile is None else profile
    policy = policy or default_policy()
    visible = getattr(policy, visibility)
    reasons = ({a.feature: a for a in feature_availability(capabilities)}
               if capabilities is not None else {})
    features = []
    for name in sorted(visible):
        spec = FEATURES[name]
        stats = profile.stats.get(name) if profile else None
        availability = reasons.get(name)
        features.append({
            "name": spec.name,
            "definition_id": spec.definition_id,
            "value_type": spec.value_type,
            "dimension": spec.dimension,
            "unit": spec.unit,
            "observable_description": spec.observable_description,
            "economic_interpretation": spec.economic_interpretation,
            "invalid_policy": spec.invalid_policy,
            "dependencies": list(spec.dependencies),
            "time_basis": spec.time_basis,
            "lookback": spec.lookback,
            "current_included": spec.current_included,
            "normalization_scope": spec.normalization_scope,
            "tags": list(spec.tags),
            "threshold_policy": feature_use_policy(name).as_agent_dict(),
            "observed": (None if stats is None else
                         {"min": stats.min, "max": stats.max, "p1": stats.p1, "p99": stats.p99,
                          "observations": stats.observations, "cases": stats.cases}),
            "available": True if availability is None else availability.available,
            "unavailable_reason": None if availability is None else availability.reason,
        })
    for item in features:


        if item.get("available") is True and item.get("unavailable_reason") is None:
            item.pop("available", None)
            item.pop("unavailable_reason", None)
    return {


        "schema": "framework_catalog.v3",
        "observation_profile_id": profile.profile_id if profile else None,
        "features": features,
        "operators": [
            {"op": o.op, "required": list(o.required),
             "inputs": dict(o.inputs),
             "output": o.output_doc,
             "domains": {k: list(v) for k, v in o.domains.items()},
             "thresholds": list(o.thresholds),
             "temporal": o.temporal, "doc": o.doc}
            for o in sorted(OPERATORS.values(), key=lambda x: x.op)
        ],
        "rules": {
            "threshold_placeholder": UNRESOLVED_PREFIX + "<NAME>",
            "threshold_arguments": sorted(
                {f"{o.op}.{name}" for o in OPERATORS.values() for name in o.thresholds}),
            "structural_params_are_literal_integers": sorted(STRUCTURAL_PARAMS),
            "output_units_are_inferred": True,
            "economic_interpretation_is_not_identity":
                "`economic_interpretation` An interpretation rather than the observed quantity itself. "
                "The observable quantity implied by the hypothesis `observable_description` select using",
            "free_form_python": False,
        },
    }




def catalog_hash() -> str:
    
    return sha256_json({
        "round_trip_cost_bps": FEE_BPS,
        "features": [[f.name, f.definition_id, f.value_type, f.dimension, f.unit,
                      list(f.dependencies), f.min_book_depth, f.time_basis, f.lookback,
                      f.current_included, f.causal, f.definition, f.invalid_policy]
                     for f in sorted(FEATURES.values(), key=lambda x: x.name)],
        "operators": [[o.op, list(o.required), dict(o.inputs), o.output_doc,
                       {k: list(v) for k, v in o.domains.items()}, list(o.thresholds)]
                      for o in sorted(OPERATORS.values(), key=lambda x: x.op)],
    })[:16]


def policy_hash(policy: WorkflowPolicy | None = None) -> str:
    policy = policy or default_policy()
    return sha256_json({
        "hypothesis_visible": sorted(policy.hypothesis_visible),
        "grounding_visible": sorted(policy.grounding_visible),
        "guard_searchable": sorted(policy.guard_searchable),
        "execution_only": sorted(policy.execution_only),
        "feature_use_policies": {
            name: FEATURE_USE_POLICIES[name].as_agent_dict()
            for name in sorted(FEATURE_USE_POLICIES)
        },
    })[:16]


def profile_hash(profile: ObservationProfile | None = None) -> str:
    profile = DEFAULT_PROFILE if profile is None else profile
    if profile is None:
        return ""
    return sha256_json({
        "profile_id": profile.profile_id,
        "catalog_hash": profile.catalog_hash,
        "dataset_hash": profile.dataset_hash,
        "market": profile.market,
        "date_range": list(profile.date_range),
        "symbols": list(profile.symbols),
        "stats": {name: [s.min, s.max, s.p1, s.p99, s.observations, s.cases]
                  for name, s in sorted(profile.stats.items())},
    })[:16]


def provenance(profile: ObservationProfile | None = None,
               policy: WorkflowPolicy | None = None) -> dict[str, Any]:
    
    profile = DEFAULT_PROFILE if profile is None else profile
    return {
        "catalog_sha256": catalog_hash(),
        "observation_profile_id": profile.profile_id if profile else None,
        "observation_profile_sha256": profile_hash(profile),
        "workflow_policy_sha256": policy_hash(policy),
    }


def _same_values(left: np.ndarray, right: np.ndarray) -> bool:
    
    a = np.asarray(left, dtype=float)
    b = np.asarray(right, dtype=float)
    if a.shape != b.shape:
        return False
    finite = ~np.isnan(a)
    return bool(np.array_equal(np.isnan(a), np.isnan(b))
                and np.allclose(a[finite], b[finite], rtol=0, atol=1e-12))




def audit(profile: ObservationProfile | None = None,
          policy: WorkflowPolicy | None = None,
          parity_book: Book | None = None) -> dict[str, Any]:
    
    profile = DEFAULT_PROFILE if profile is None else profile
    policy = policy or default_policy()
    problems: list[str] = []

    definition_ids = [f.definition_id for f in FEATURES.values()]
    if len(set(definition_ids)) != len(definition_ids):
        problems.append("definition_id is duplicated")
    for alias, target in ALIASES.items():
        if target not in FEATURES:
            problems.append(f"alias {alias} missing feature {target} refers to")

    missing_policies = sorted(set(FEATURES) - set(FEATURE_USE_POLICIES))
    extra_policies = sorted(set(FEATURE_USE_POLICIES) - set(FEATURES))
    if missing_policies:
        problems.append(f"No usage policy for feature: {missing_policies}")
    if extra_policies:
        problems.append(f"missing feature usage policy: {extra_policies}")
    for name, use in FEATURE_USE_POLICIES.items():
        unknown_kinds = sorted(set(use.threshold_kinds) - FEATURE_THRESHOLD_KINDS)
        if unknown_kinds:
            problems.append(f"{name}: unknown threshold policy {unknown_kinds}")
        if not use.threshold_kinds:
            problems.append(f"{name}: threshold policy is empty")
        if (use.automatic_q_search and THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE
                not in use.threshold_kinds):
            problems.append(f"{name}: automatic q search uses the preceding 100 tick q is not allowed")

    for name, spec in FEATURES.items():
        unknown = [d for d in spec.dependencies if d not in RAW_FIELDS]
        if unknown:
            problems.append(f"{name}: Unknown source field {unknown}")
        if not spec.dependencies:
            problems.append(f"{name}: Source dependencies are empty")
        if spec.min_book_depth is not None and spec.min_book_depth < 1:
            problems.append(f"{name}: min_book_depth is {spec.min_book_depth} types")
        if spec.value_type not in VALUE_TYPES:
            problems.append(f"{name}: unknown value_type {spec.value_type}")
        if spec.dimension not in DIMENSIONS:
            problems.append(f"{name}: unknown dimension {spec.dimension}")
        if spec.time_basis not in TIME_BASES:
            problems.append(f"{name}: unknown time_basis {spec.time_basis}")
        if spec.normalization_scope not in NORMALIZATION_SCOPES:
            problems.append(f"{name}: unknown normalization_scope {spec.normalization_scope}")
        if not spec.observable_description:
            problems.append(f"{name}: observable_description is empty")
        if not spec.invalid_policy:
            problems.append(f"{name}: invalid_policy is empty")
        if spec.definition is not None:
            try:
                info = infer_expression_type(spec.definition)
            except ExpressionError as error:
                problems.append(f"{name}: definition failed validation ({error})")
            else:
                if info != spec.type_info:
                    problems.append(f"{name}: definition type {info} declared as {spec.type_info} does not match")

    for name in sorted(policy.hypothesis_visible | policy.grounding_visible
                       | policy.guard_searchable):
        if name not in FEATURES:
            problems.append(f"No policy for feature {name} is exposed")
        elif not FEATURES[name].causal:
            problems.append(f"{name}: uses future information feature is Agent/search was exposed to")

    for name in sorted(policy.guard_searchable):
        if (name in FEATURES and THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE
                not in feature_use_policy(name).threshold_kinds):
            problems.append(f"{name}: preceding 100 tick q is not allowed but is an automatic guard axis")
    for name in sorted(policy.execution_only):
        if (name in FEATURES and THRESHOLD_EXECUTION_ONLY
                not in feature_use_policy(name).threshold_kinds):
            problems.append(f"{name}: execution_only differs from the policy")

    for operator in OPERATORS.values():
        if operator.output is None:
            problems.append(f"operator {operator.op}: No output-type rule")
        for name in operator.inputs:
            if name not in operator.required:
                problems.append(f"operator {operator.op}: input '{name}' this required is absent from")

    parity = "not_checked"
    if parity_book is not None:
        from .contract import ExpressionRuntime
        runtime = ExpressionRuntime(parity_book.data)
        parity = "checked"
        for name, spec in sorted(FEATURES.items()):
            if spec.definition is None:
                continue
            if not _same_values(spec.compute(parity_book), runtime.evaluate(spec.definition)):
                problems.append(f"{name}: definition and compute produces different values")

    stale_profile = bool(profile) and profile.catalog_hash != catalog_hash()
    if profile:
        for name in profile.stats:
            if name not in FEATURES:
                problems.append(f"profile absent from feature {name} has statistics")

    guard = set(guard_axes(policy))
    return {
        "features": len(FEATURES),
        "grounding_visible": len(policy.grounding_visible),
        "guard_axes": len(guard),
        "needs_trades": sorted(n for n, f in FEATURES.items()
                               if set(f.dependencies) & set(TRADES)),
        "grounding_only": sorted(policy.grounding_visible - guard),
        "execution_only": sorted(policy.execution_only),
        "with_definition": sorted(n for n, f in FEATURES.items() if f.definition is not None),
        "aliases": dict(ALIASES),
        "grid_size": len(guard) * 5 * 2,
        "profile_stale": stale_profile,
        "definition_parity": parity,
        "problems": problems,
        **provenance(profile, policy),
    }





from . import market as _market

_market.apply_to_catalog()
