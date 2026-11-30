"""원본 데이터 칸과 값의 타입. 엔진 입력 배열에 어떤 칸이 있는지 여기서 선언한다."""

from __future__ import annotations

import dataclasses
import numbers
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Mapping, Sequence
import numpy as np
from numba import njit
from ..config import FEE_BPS, sha256_json


EPS = 1.0e-12
DROP_COUNT_WINDOW = 50   # 틱 수. 등간격이 아니므로 초로 환산하지 않는다
SESSION_OPEN_SECONDS = 9 * 60 * 60

# 원본 배열의 어휘. `data.load()` 가 내놓는 키가 전부다.
RAW_FIELDS = frozenset({
    "bid_price", "ask_price", "bid_qty", "ask_qty",
    "time_s", "local_time",
    "buy_volume", "sell_volume", "buy_max_price", "sell_min_price",
    # 개별 체결 (호가 틱 i 의 체결은 trade_*[trade_offsets[i]:trade_offsets[i+1]])
    "trade_offsets", "trade_prices", "trade_volumes", "trade_sides",
    # 하루에 하나인 값 (2026-10-26). 원본의 총매도·총매수 잔량은 10단계 합과 똑같아(전 틱 실측) 읽지 않는다
    "prior_close", "open_price", "opening_volume",
    # 시장 전체 시계열을 찾는 열쇠 (`data.load` 가 넣는다): 날짜 YYYYMMDD, 코스닥이면 1
    "session_date", "market_kosdaq",
})

BOOK_L1 = ("bid_price", "ask_price", "bid_qty", "ask_qty")
TRADES = ("buy_volume", "sell_volume")

VALUE_TYPES = frozenset({"numeric", "boolean", "event"})
DIMENSIONS = frozenset({
    "price", "return", "quantity", "dimensionless", "price_per_quantity", "count", "boolean",
})
TIME_BASES = frozenset({"tick", "event", "clock"})
NORMALIZATION_SCOPES = frozenset({"global", "symbol", "symbol_day", "not_comparable"})


# ---- 타입 ---------------------------------------------------------------------

@dataclass(frozen=True)
class TypeInfo:
    """표현식 한 노드가 내는 값의 종류. 단위는 표시용이고 검사는 차원으로 한다."""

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
    """구조 인자가 정수인가. bool 은 정수가 아니다 — 실수로 넣은 것이다."""
    return isinstance(value, numbers.Integral) and not isinstance(value, bool)


def _is_boolean(info: TypeInfo) -> bool:
    # event 는 순간에만 참인 bool 이다. bool 을 받는 자리에 그대로 들어간다.
    return info.value_type in ("boolean", "event")


# ---- 데이터가 무엇을 담고 있는가 ----------------------------------------------

@dataclass(frozen=True)
class DataCapabilities:
    """이 데이터셋으로 무엇을 계산할 수 있는가. feature 가용성을 여기서 판정한다."""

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
