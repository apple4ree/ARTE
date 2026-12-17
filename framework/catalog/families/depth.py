"""깊이·불균형 — 호가에 쌓인 잔량이 어느 쪽에 얼마나 있는가."""

from __future__ import annotations

import dataclasses
import numbers
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Mapping, Sequence
import numpy as np
from numba import njit
from ...config import FEE_BPS, sha256_json
from ..features import Feature, THRESHOLD_DERIVED_DUPLICATE, THRESHOLD_LITERAL, THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE, _use_policy, register
from ..book import _book_slope, _deep_depth_imbalance, _depth_concentration, _depth_total, _l1_imbalance, _tick_diff

FAMILY = "depth"


def _depth_expr(side, start, end):
    return {"op": "level_aggregate", "side": side, "field": "quantity",
            "levels": [start, end], "reducer": "sum", "missing_policy": "zero"}


def _imbalance_expr(start, end):
    bid, ask = _depth_expr("bid", start, end), _depth_expr("ask", start, end)
    return {"op": "divide", "left": {"op": "subtract", "left": bid, "right": ask},
            "right": {"op": "add", "left": bid, "right": ask}}


def _slope_expr(side):
    first = {"op": "raw", "field": side + "_price", "level": 1}
    fifth = {"op": "level_aggregate", "side": side, "field": "price",
             "levels": [5, 5], "reducer": "first", "missing_policy": "mask"}
    left, right = (first, fifth) if side == "bid" else (fifth, first)
    return {"op": "divide", "left": {"op": "subtract", "left": left, "right": right},
            "right": _depth_expr(side, 1, 5)}



register(Feature(
    "bid_depth_total_5", 1, "numeric", "quantity", "quantity",
    lambda b: _depth_total(b, "bid", 5),
    definition=_depth_expr("bid", 1, 5),
    dependencies=("bid_qty",), min_book_depth=5,
    invalid_policy="음수·비유한 잔량은 `Book` 이 0 으로 정리한다 — NaN 없음",
    observable_description="1~5호가 매수 잔량의 합",
    economic_interpretation="가까운 매수측에 게시된 유동성의 총량",
    normalization_scope="symbol", tags=("order_book", "liquidity")), family=FAMILY,
    use_policy=_use_policy(THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
                                          note="종목별 직전 100 tick q만 허용"))
register(Feature(
    "ask_depth_total_5", 1, "numeric", "quantity", "quantity",
    lambda b: _depth_total(b, "ask", 5),
    definition=_depth_expr("ask", 1, 5),
    dependencies=("ask_qty",), min_book_depth=5,
    invalid_policy="음수·비유한 잔량은 `Book` 이 0 으로 정리한다 — NaN 없음",
    observable_description="1~5호가 매도 잔량의 합",
    economic_interpretation="가까운 매도측에 게시된 유동성의 총량",
    normalization_scope="symbol", tags=("order_book", "liquidity")), family=FAMILY,
    use_policy=_use_policy(THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
                                          note="종목별 직전 100 tick q만 허용"))
register(Feature(
    "bid_depth_total_10", 1, "numeric", "quantity", "quantity",
    lambda b: _depth_total(b, "bid", 10),
    definition=_depth_expr("bid", 1, 10),
    dependencies=("bid_qty",), min_book_depth=10,
    invalid_policy="음수·비유한 잔량은 `Book` 이 0 으로 정리한다 — NaN 없음",
    observable_description="1~10호가 매수 잔량의 합",
    economic_interpretation="호가창 전체 매수측에 게시된 유동성의 총량",
    normalization_scope="symbol", tags=("order_book", "liquidity")), family=FAMILY,
    use_policy=_use_policy(THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
                                           note="종목별 직전 100 tick q만 허용"))
register(Feature(
    "ask_depth_total_10", 1, "numeric", "quantity", "quantity",
    lambda b: _depth_total(b, "ask", 10),
    definition=_depth_expr("ask", 1, 10),
    dependencies=("ask_qty",), min_book_depth=10,
    invalid_policy="음수·비유한 잔량은 `Book` 이 0 으로 정리한다 — NaN 없음",
    observable_description="1~10호가 매도 잔량의 합",
    economic_interpretation="호가창 전체 매도측에 게시된 유동성의 총량",
    normalization_scope="symbol", tags=("order_book", "liquidity")), family=FAMILY,
    use_policy=_use_policy(THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
                                           note="종목별 직전 100 tick q만 허용"))
# 같은 L1 비대칭의 두 표현은 하나만 탐색한다.
register(Feature(
    "book_imbalance", 1, "numeric", "dimensionless", "ratio", _l1_imbalance,
    definition=_imbalance_expr(1, 1),
    dependencies=("bid_qty", "ask_qty"), min_book_depth=1,
    invalid_policy="L1 잔량 합이 0 이면 NaN. 음수·비유한 잔량은 `Book` 이 0 으로 정리한다",
    observable_description="(BID1잔량-ASK1잔량)/(합). [-1, 1]",
    economic_interpretation="게시된 매수·매도 유동성의 비대칭. 미게시 주문은 보이지 않는다",
    tags=("order_book", "liquidity")), family=FAMILY,
    use_policy=_use_policy(
            THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE, THRESHOLD_LITERAL,
            note="원값 보존. 자동 탐색은 종목별 직전 100 tick q만 사용",
            natural_thresholds=(0.0,)))
register(Feature(
    "deep_depth_imbalance_6_10", 1, "numeric", "dimensionless", "ratio",
    _deep_depth_imbalance,
    definition=_imbalance_expr(6, 10),
    dependencies=("bid_qty", "ask_qty"), min_book_depth=10,
    invalid_policy="6~10호가 양측 잔량 합이 0 이면 NaN. 음수·비유한 잔량은 `Book` 이 0 으로 정리한다",
    observable_description="6~10호가의 (매수 잔량 합-매도 잔량 합)/(양측 합). [-1, 1]",
    economic_interpretation="최우선호가보다 깊게 게시된 유동성의 방향 비대칭",
    tags=("order_book", "liquidity")), family=FAMILY,
    use_policy=_use_policy(
            THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE, THRESHOLD_LITERAL,
            note="원값 보존. 자동 탐색은 종목별 직전 100 tick q만 사용",
            natural_thresholds=(0.0,)))
register(Feature(
    "bid_depth_concentration", 1, "numeric", "dimensionless", "ratio",
    lambda b: _depth_concentration(b, "bid"),
    definition={"op": "divide", "left": _depth_expr("bid", 1, 1), "right": _depth_expr("bid", 1, 10)},
    dependencies=("bid_qty",), min_book_depth=10,
    invalid_policy="1~10호가 매수 잔량 합이 0 이면 NaN. 음수·비유한 잔량은 `Book` 이 0 으로 정리한다",
    observable_description="BID1 잔량 / 1~10호가 매수 잔량 합. [0, 1]",
    economic_interpretation="매수측 유동성이 최우선호가에 얼마나 몰렸는지",
    tags=("order_book", "liquidity")), family=FAMILY,
    use_policy=_use_policy(
            THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE, THRESHOLD_LITERAL,
            note="원값 보존. 자동 탐색은 종목별 직전 100 tick q만 사용"))
register(Feature(
    "ask_depth_concentration", 1, "numeric", "dimensionless", "ratio",
    lambda b: _depth_concentration(b, "ask"),
    definition={"op": "divide", "left": _depth_expr("ask", 1, 1), "right": _depth_expr("ask", 1, 10)},
    dependencies=("ask_qty",), min_book_depth=10,
    invalid_policy="1~10호가 매도 잔량 합이 0 이면 NaN. 음수·비유한 잔량은 `Book` 이 0 으로 정리한다",
    observable_description="ASK1 잔량 / 1~10호가 매도 잔량 합. [0, 1]",
    economic_interpretation="매도측 유동성이 최우선호가에 얼마나 몰렸는지",
    tags=("order_book", "liquidity")), family=FAMILY,
    use_policy=_use_policy(
            THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE, THRESHOLD_LITERAL,
            note="원값 보존. 자동 탐색은 종목별 직전 100 tick q만 사용"))
register(Feature(
    "book_imbalance_velocity", 1, "numeric", "dimensionless", "ratio",
    lambda b: _tick_diff(_l1_imbalance(b), b.n),
    definition={"op": "difference", "lag": 1, "time_basis": "tick",
                "input": {"op": "primitive", "primitive_id": "book_imbalance"}},
    dependencies=("bid_qty", "ask_qty"), min_book_depth=1, lookback=1,
    invalid_policy="직전 틱이 없거나 양쪽 중 하나가 NaN 이면 NaN",
    observable_description="book_imbalance 의 직전 틱 대비 차. 첫 틱은 NaN",
    economic_interpretation="유동성 비대칭이 어느 쪽으로 움직이는 중인지를 볼 수 있다",
    tags=("order_book", "liquidity", "derived")), family=FAMILY,
    use_policy=_use_policy(
            THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
            note="종목별 직전 100 tick q만 허용"))
register(Feature(
    "book_slope_bid", 1, "numeric", "price_per_quantity", "KRW/quantity",
    lambda b: _book_slope(b, "bid"),
    definition=_slope_expr("bid"),
    dependencies=("bid_price", "bid_qty"), min_book_depth=5,
    invalid_policy="BID5 가격이 0 이하이거나 1~5호가 매수잔량 합이 0 이면 NaN",
    observable_description="(BID1가격-BID5가격) / 1~5호가 매수잔량 합",
    economic_interpretation="매수측 호가창의 가파름. 큰 주문이 가격을 얼마나 밀지의 대용치",
    normalization_scope="symbol", tags=("order_book", "liquidity")), family=FAMILY,
    use_policy=_use_policy(THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
                                       note="종목별 직전 100 tick q만 허용"))
register(Feature(
    "book_slope_ask", 1, "numeric", "price_per_quantity", "KRW/quantity",
    lambda b: _book_slope(b, "ask"),
    definition=_slope_expr("ask"),
    dependencies=("ask_price", "ask_qty"), min_book_depth=5,
    invalid_policy="ASK5 가격이 0 이하이거나 1~5호가 매도잔량 합이 0 이면 NaN",
    observable_description="(ASK5가격-ASK1가격) / 1~5호가 매도잔량 합",
    economic_interpretation="매도측 호가창의 가파름",
    normalization_scope="symbol", tags=("order_book", "liquidity")), family=FAMILY,
    use_policy=_use_policy(THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
                                       note="종목별 직전 100 tick q만 허용"))
register(Feature(
    "queue_imbalance_best", 1, "numeric", "dimensionless", "ratio",
    lambda b: np.divide(b.bid_qty[:, 0], b.l1_total, out=b.empty(), where=b.l1_total > 0),
    definition={"op": "divide", "left": _depth_expr("bid", 1, 1), "right": _depth_expr("both", 1, 1)},
    dependencies=("bid_qty", "ask_qty"), min_book_depth=1,
    invalid_policy="L1 잔량 합이 0 이면 NaN",
    observable_description="BID1잔량 / (BID1+ASK1잔량). [0, 1]",
    economic_interpretation="book_imbalance 의 단조 변환(2q-1)이라 같은 정보를 담는다",
    tags=("order_book", "liquidity")), family=FAMILY,
    use_policy=_use_policy(
            THRESHOLD_DERIVED_DUPLICATE,
            note="book_imbalance의 단조 변환이라 별도 축으로 쓰지 않음",
            duplicate_of="book_imbalance"))
register(Feature(
    "bid_queue_depth_at_l1", 1, "numeric", "quantity", "quantity", lambda b: b.bid_qty[:, 0],
    definition=_depth_expr("bid", 1, 1),
    dependencies=("bid_qty",), min_book_depth=1,
    invalid_policy="음수·비유한 잔량은 `Book` 이 0 으로 정리한다 — NaN 없음",
    observable_description="최우선 매수 게시 잔량",
    economic_interpretation="지정가 매수 큐의 길이. 내 앞에 몇 주가 있는지의 상한",
    normalization_scope="symbol", tags=("order_book", "liquidity")), family=FAMILY,
    use_policy=_use_policy(THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
                                              note="종목별 직전 100 tick q만 허용"))

