"""가격·스프레드 — 어디서 사고팔 수 있고 그 비용이 얼마인가."""

from __future__ import annotations

import dataclasses
import numbers
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Mapping, Sequence
import numpy as np
from numba import njit
from ...config import FEE_BPS, sha256_json
from ..data import BOOK_L1, EPS
from ..features import Feature, THRESHOLD_DERIVED_DUPLICATE, THRESHOLD_DERIVED_INPUT_ONLY, THRESHOLD_EXECUTION_ONLY, THRESHOLD_LITERAL, THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE, _use_policy, register
from ..book import Book, _last_trades_sum, _spread_ticks_session_mean, _spread_to_round_trip_cost_ratio, _tick_size_bps, _trade_ticks, _vamp

FAMILY = "price_spread"


# 호가만으로 계산되는 것 ------------------------------------------------------
# 가격 수준과 raw VAMP는 실행 가격이다. 종목의 가격 크기를 진입 신호로 만들지 않는다.
register(Feature(
    "mid_price", 1, "numeric", "price", "KRW", lambda b: b.mid,
    definition={"op": "divide", "left": {"op": "add", "left": {"op": "raw", "field": "bid_price", "level": 1},
                                         "right": {"op": "raw", "field": "ask_price", "level": 1}},
                "right": {"op": "literal", "value": 2}},
    dependencies=("bid_price", "ask_price"), min_book_depth=1,
    invalid_policy="BID1·ASK1 이 유한하고 양수인 틱만 원본에 들어온다 (`data.load` 가 거른다) — NaN 없음",
    observable_description="(BID1+ASK1)/2",
    economic_interpretation="체결 가능한 가격의 중심. 가격 수준 자체라 종목 간 비교는 뜻이 없다",
    normalization_scope="not_comparable", tags=("order_book", "price", "price_level"),
    aliases=("midpoint", "mid price", "중간가", "중간값", "최우선 매수 매도 호가의 단순 산술 평균",
             "arithmetic mean of best bid and best ask prices")), family=FAMILY,
    use_policy=_use_policy(THRESHOLD_EXECUTION_ONLY, note="가격 수준은 execution 전용"))
register(Feature(
    "bid_1", 1, "numeric", "price", "KRW", lambda b: b.bid1,
    definition={"op": "raw", "field": "bid_price", "level": 1},
    dependencies=("bid_price",), min_book_depth=1,
    invalid_policy="BID1 이 유한하고 양수인 틱만 원본에 들어온다 — NaN 없음",
    observable_description="최우선 매수호가",
    economic_interpretation="지정가 매수 진입의 게시가",
    normalization_scope="not_comparable",
    tags=("order_book", "price", "price_level", "execution"),
    aliases=("best bid", "매수 1호가", "BID1")), family=FAMILY,
    use_policy=_use_policy(THRESHOLD_EXECUTION_ONLY, note="진입 게시가/표시가"))
register(Feature(
    "ask_1", 1, "numeric", "price", "KRW", lambda b: b.ask1,
    definition={"op": "raw", "field": "ask_price", "level": 1},
    dependencies=("ask_price",), min_book_depth=1,
    invalid_policy="ASK1 이 유한하고 ASK1>BID1 인 틱만 원본에 들어온다 — NaN 없음",
    observable_description="최우선 매도호가",
    economic_interpretation="taker 매수 진입의 체결가",
    normalization_scope="not_comparable",
    tags=("order_book", "price", "price_level", "execution"),
    aliases=("best ask", "매도 1호가", "ASK1")), family=FAMILY,
    use_policy=_use_policy(THRESHOLD_EXECUTION_ONLY, note="진입 체결가/표시가"))
# spread 자체가 아니라 비용으로 나눈 비율만 원값 조건으로 쓴다.
register(Feature(
    "spread_bps", 1, "numeric", "return", "bps",
    lambda b: np.divide((b.ask1 - b.bid1) * 10_000.0, b.mid, out=b.empty(), where=b.mid > 0),
    dependencies=("bid_price", "ask_price"), min_book_depth=1,
    invalid_policy="mid <= 0 이면 NaN",
    observable_description="(ASK1-BID1)/mid, bps",
    economic_interpretation="taker 로 왕복할 때 즉시 지불하는 비용의 하한",
    tags=("order_book", "liquidity")), family=FAMILY,
    use_policy=_use_policy(
            THRESHOLD_DERIVED_INPUT_ONLY,
            note="절대 q/원값 조건 금지. spread_to_round_trip_cost_ratio의 입력값"))
register(Feature(
    "spread_to_round_trip_cost_ratio", 1, "numeric", "dimensionless", "ratio",
    _spread_to_round_trip_cost_ratio,
    dependencies=("bid_price", "ask_price"), min_book_depth=1,
    invalid_policy="mid <= 0 이면 NaN. 왕복비용은 config.FEE_BPS 의 고정값",
    observable_description="spread_bps / 왕복비용_bps",
    economic_interpretation="현재 한 번의 호가 스프레드가 고정 왕복비용 대비 얼마나 큰지",
    tags=("order_book", "liquidity", "normalized")), family=FAMILY,
    use_policy=_use_policy(
            THRESHOLD_LITERAL,
            note="고정 왕복비용 대비 비율만 원값 조건으로 허용"))
register(Feature(
    "spread_ticks", 1, "numeric", "count", "ticks",
    lambda b: (b.ask1 - b.bid1) / b.tick_won,
    dependencies=("bid_price", "ask_price"), min_book_depth=2,
    invalid_policy="호가 한 칸을 못 재면(양쪽 다 빈 단) NaN",
    observable_description="(ASK1 − BID1) ÷ 호가 한 칸. 호가 한 칸은 인접 호가단 간격의 최솟값",
    economic_interpretation="스프레드가 호가 몇 칸인가. bps 와 달리 가격대가 달라도 같은 칸 수는 같은 뜻이다",
    tags=("order_book", "liquidity", "tick")), family=FAMILY,
    use_policy=_use_policy(
            THRESHOLD_LITERAL, natural_thresholds=(1.0, 2.0, 3.0),
            note="호가 칸 수 절대값. 가격대가 달라도 같은 칸 수는 같은 뜻이다"))
register(Feature(
    "microprice_dev_bps", 1, "numeric", "return", "bps",
    lambda b: np.divide((b.microprice - b.mid) * 10_000.0, b.mid, out=b.empty(), where=b.mid > 0),
    dependencies=BOOK_L1, min_book_depth=1,
    invalid_policy="mid <= 0 이면 NaN. L1 잔량 합이 0 이면 microprice 를 mid 로 둔다",
    observable_description="잔량가중 중간가와 mid 의 차, mid 대비 bps",
    economic_interpretation="다음 체결가가 어느 쪽으로 치우쳐 있는지의 대용치",
    tags=("order_book", "microprice")), family=FAMILY,
    use_policy=_use_policy(
            THRESHOLD_DERIVED_DUPLICATE,
            note="microprice_dev_bps / spread_bps = book_imbalance / 2라 별도 축으로 쓰지 않음",
            duplicate_of="book_imbalance"))
register(Feature(
    "vamp_bbo", 1, "numeric", "price", "KRW", lambda b: b.microprice,
    dependencies=BOOK_L1, min_book_depth=1,
    invalid_policy="L1 양측 잔량 합이 0 이면 mid 로 둔다",
    observable_description="(BID1가격×ASK1잔량 + ASK1가격×BID1잔량) / 양측 잔량 합",
    economic_interpretation="최우선호가 잔량으로 가중한 가격. microprice 와 같은 값",
    normalization_scope="not_comparable", tags=("order_book", "microprice", "price_level")), family=FAMILY,
    use_policy=_use_policy(THRESHOLD_EXECUTION_ONLY, note="raw VAMP는 execution 전용"))
register(Feature(
    "vamp_5", 1, "numeric", "price", "KRW", lambda b: _vamp(b, 5),
    dependencies=BOOK_L1, min_book_depth=5,
    invalid_policy="1~5호가 중 가격이 비유한·0 이하이거나 양측 잔량 합이 0 이면 NaN",
    observable_description="1~5호가에서 BID가격×ASK잔량과 ASK가격×BID잔량의 합을 양측 잔량 합으로 나눈 값",
    economic_interpretation="5단계 호가의 반대편 잔량 가중 가격",
    normalization_scope="not_comparable", tags=("order_book", "microprice", "price_level")), family=FAMILY,
    use_policy=_use_policy(THRESHOLD_EXECUTION_ONLY, note="raw VAMP는 execution 전용"))
register(Feature(
    "vamp_10", 1, "numeric", "price", "KRW", lambda b: _vamp(b, 10),
    dependencies=BOOK_L1, min_book_depth=10,
    invalid_policy="1~10호가 중 가격이 비유한·0 이하이거나 양측 잔량 합이 0 이면 NaN",
    observable_description="1~10호가에서 BID가격×ASK잔량과 ASK가격×BID잔량의 합을 양측 잔량 합으로 나눈 값",
    economic_interpretation="10단계 호가의 반대편 잔량 가중 가격",
    normalization_scope="not_comparable", tags=("order_book", "microprice", "price_level")), family=FAMILY,
    use_policy=_use_policy(THRESHOLD_EXECUTION_ONLY, note="raw VAMP는 execution 전용"))
register(Feature(
    "spread_ticks_session_mean", 1, "numeric", "count", "ticks", _spread_ticks_session_mean,
    dependencies=("bid_price", "ask_price"), min_book_depth=2, time_basis="clock",
    invalid_policy="spread_ticks 가 비유한 틱은 평균에서 뺀다. 유효 틱이 없으면 NaN",
    observable_description="세션 시작부터 지금까지 spread_ticks 의 평균",
    economic_interpretation="넓은 종목인가. 순간 스프레드(spread_ticks)와 달리 종목-일의 성격. bps 와 달리 가격대와 섞이지 않는다",
    tags=("context", "order_book")), family=FAMILY,
    use_policy=_use_policy(
            THRESHOLD_LITERAL, note="호가 칸 수 절대값. 세션 누적이라 rolling q 는 안 된다"))
register(Feature(
    "tick_size_bps", 1, "numeric", "return", "bps", _tick_size_bps,
    dependencies=("bid_price", "ask_price"), min_book_depth=2,
    invalid_policy="인접 호가단 간격의 최솟값. 양쪽 다 빈 단이면 NaN",
    observable_description="호가 단위 ÷ mid, bps",
    economic_interpretation="같은 bps 규칙이 몇 틱인지 정한다. 저가주는 한 틱이 수십 bps",
    tags=("context", "price")), family=FAMILY,
    use_policy=_use_policy(
            THRESHOLD_LITERAL, note="bps 절대값. 가격대의 대리값"))


# ---- 2026-10-26 추가 -----------------------------------------------------------

def _effective_spread_bps(book: Book, k: int = 20) -> np.ndarray:
    ticks, offsets = _trade_ticks(book)
    prices = np.asarray(book.data["trade_prices"], dtype=float)
    prior_mid = np.where(ticks > 0, book.mid[np.maximum(ticks - 1, 0)], np.nan)
    per_trade = np.divide(2.0 * np.abs(prices - prior_mid) * 10_000.0, prior_mid,
                          out=np.full(len(prices), np.nan), where=prior_mid > 0)
    total, count = _last_trades_sum(per_trade, offsets, k)
    return np.divide(total, count, out=book.empty(), where=count > 0)


register(Feature(
    "effective_spread_20tr_bps", 1, "numeric", "return", "bps", _effective_spread_bps,
    dependencies=("bid_price", "ask_price", "trade_offsets", "trade_prices"), min_book_depth=1, lookback=20,
    time_basis="event",
    invalid_policy="첫 체결 전, 직전 호가가 없는 체결은 NaN",
    observable_description="최근 20건 체결의 2×|체결가 − 직전 중간가|/직전 중간가, bps 평균",
    economic_interpretation="실제로 체결된 가격이 치른 비용. 호가 스프레드보다 크면 큰 주문이 여러 단을 먹고 있다",
    tags=("trade", "liquidity", "cost")), family=FAMILY,
    use_policy=_use_policy(THRESHOLD_LITERAL, THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
                           note="bps 라 원값이 종목끼리 같은 뜻. 직전 100 tick q 도 쓸 수 있다"))
