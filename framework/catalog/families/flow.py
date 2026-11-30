"""주문흐름 — 지금 누가 어느 쪽으로 주문을 내고 체결시키는가."""

from __future__ import annotations

import dataclasses
import numbers
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Mapping, Sequence
import numpy as np
from numba import njit
from ...config import FEE_BPS, sha256_json
from ..data import BOOK_L1, DROP_COUNT_WINDOW, EPS, TRADES
from ..features import Feature, THRESHOLD_BOOLEAN, THRESHOLD_LITERAL, THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE, _use_policy, register
from ..book import Book, _at_last_trade, _last_trades_sum, _trade_ticks, _drop_events, _signed_flow, _trade_rate_session, depth_ofi, rolling_sum

FAMILY = "flow"


# 규모와 흐름은 직전 100 tick 종목 q 하나만 쓴다. rolling z를 동시에 열지 않는다.
register(Feature(
    "ofi_cks_1", 1, "numeric", "quantity", "quantity", lambda b: depth_ofi(b, 1),
    dependencies=BOOK_L1, min_book_depth=1, lookback=1,
    invalid_policy="레벨의 가격이 비유한이거나 0 이하이면 그 레벨 기여는 0. 첫 틱은 0",
    observable_description="최우선호가 잔량·가격 변화의 부호합 (CKS 규약)",
    economic_interpretation="매수측 순주문흐름일 수 있으나, 취소와 신규를 구분하지는 못한다",
    normalization_scope="symbol", tags=("order_book", "flow")), family=FAMILY,
    use_policy=_use_policy(THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
                                  note="종목별 직전 100 tick q만 허용"))
register(Feature(
    "ofi_depth_5", 1, "numeric", "quantity", "quantity", lambda b: depth_ofi(b, 5),
    dependencies=BOOK_L1, min_book_depth=5, lookback=1,
    invalid_policy="레벨의 가격이 비유한이거나 0 이하이면 그 레벨 기여는 0. 첫 틱은 0",
    observable_description="1~5호가 각 레벨의 CKS OFI 합",
    economic_interpretation="더 깊은 구간까지의 순주문흐름일 수 있다",
    normalization_scope="symbol", tags=("order_book", "flow")), family=FAMILY,
    use_policy=_use_policy(THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
                                    note="종목별 직전 100 tick q만 허용"))
register(Feature(
    "ofi_depth_10", 1, "numeric", "quantity", "quantity", lambda b: depth_ofi(b, 10),
    dependencies=BOOK_L1, min_book_depth=10, lookback=1,
    invalid_policy="레벨의 가격이 비유한이거나 0 이하이면 그 레벨 기여는 0. 첫 틱은 0",
    observable_description="1~10호가 각 레벨의 CKS OFI 합",
    economic_interpretation="호가창 전체의 순주문흐름일 수 있다",
    normalization_scope="symbol", tags=("order_book", "flow")), family=FAMILY,
    use_policy=_use_policy(THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
                                     note="종목별 직전 100 tick q만 허용"))
# 사건/시간은 분포의 상하가 아니라 고정된 문법으로만 쓴다.
register(Feature(
    "bid_best_price_drop_count_50t", 1, "numeric", "count", "event count",
    lambda b: rolling_sum(_drop_events(b.bid1), DROP_COUNT_WINDOW),
    dependencies=("bid_price",), min_book_depth=1, lookback=DROP_COUNT_WINDOW,
    invalid_policy="직전 값이 0 이하이면 세지 않는다. 앞 50틱은 있는 만큼만 더한다",
    observable_description="최근 50틱 중 BID1 이 직전 틱보다 내려간 횟수",
    economic_interpretation="매수측 재호가나 큐 소진을 반영할 수 있다. "
                            "큐 소진을 유일하게 식별하지는 않는다",
    tags=("order_book", "event"),
    aliases=("bid_queue_depletion_5s_bps",)), family=FAMILY,
    use_policy=_use_policy(
            THRESHOLD_LITERAL, THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
            note="정수 count 원값만 허용. q는 고정된 유동성·시간대 맥락 안에서만 가능",
            required_context=("liquidity_regime", "minute_of_session")))
register(Feature(
    "ask_best_price_drop_count_50t", 1, "numeric", "count", "event count",
    lambda b: rolling_sum(_drop_events(b.ask1), DROP_COUNT_WINDOW),
    dependencies=("ask_price",), min_book_depth=1, lookback=DROP_COUNT_WINDOW,
    invalid_policy="직전 값이 0 이하이면 세지 않는다. 앞 50틱은 있는 만큼만 더한다",
    observable_description="최근 50틱 중 ASK1 이 직전 틱보다 내려온 횟수",
    economic_interpretation="매도측 재호가나 게시 매도 유동성 변화를 반영할 수 있다. "
                            "신규 매도 주문의 도착을 유일하게 식별하지는 않는다",
    tags=("order_book", "event"),
    aliases=("ask_queue_arrival_count_5s",)), family=FAMILY,
    use_policy=_use_policy(
            THRESHOLD_LITERAL, THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
            note="정수 count 원값만 허용. q는 고정된 유동성·시간대 맥락 안에서만 가능",
            required_context=("liquidity_regime", "minute_of_session")))

# 체결 이벤트가 필요한 것 ------------------------------------------------------
# 방향 비율과 수익률은 종목별 직전 100 tick q로만 비교한다.
register(Feature(
    "signed_aggr_flow_20", 1, "numeric", "dimensionless", "ratio",
    lambda b: _signed_flow(b, 20),
    dependencies=TRADES, lookback=20,
    invalid_policy="구간에 체결이 없으면 분모의 EPS 때문에 0 을 낸다 — '균형' 이 아니라 '관측 없음' 인데 0 으로 나온다는 뜻이다",
    observable_description="최근 20틱 (매수주도-매도주도)/(합) 체결량. [-1, 1]",
    economic_interpretation="공격적 주문의 방향 편향",
    tags=("trade_flow",)), family=FAMILY,
    use_policy=_use_policy(
            THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE, THRESHOLD_LITERAL,
            note="원값 보존. 자동 탐색은 종목별 직전 100 tick q만 사용", natural_thresholds=(0.0,)))
register(Feature(
    "signed_aggr_flow_100", 1, "numeric", "dimensionless", "ratio",
    lambda b: _signed_flow(b, 100),
    dependencies=TRADES, lookback=100,
    invalid_policy="구간에 체결이 없으면 분모의 EPS 때문에 0 을 낸다 — '균형' 이 아니라 '관측 없음' 인데 0 으로 나온다는 뜻이다",
    observable_description="최근 100틱 (매수주도-매도주도)/(합) 체결량. [-1, 1]",
    economic_interpretation="더 긴 구간의 공격적 주문 방향 편향. "
                            "구 `trade_imbalance_signed` 와 계산이 같아 그 이름은 삭제했다",
    tags=("trade_flow",)), family=FAMILY,
    use_policy=_use_policy(
            THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE, THRESHOLD_LITERAL,
            note="원값 보존. 자동 탐색은 종목별 직전 100 tick q만 사용", natural_thresholds=(0.0,)))
register(Feature(
    "vol_flow", 1, "numeric", "quantity", "quantity",
    lambda b: rolling_sum(np.asarray(b.data["buy_volume"], dtype=float), 20)
    + rolling_sum(np.asarray(b.data["sell_volume"], dtype=float), 20),
    dependencies=TRADES, lookback=20,
    invalid_policy="체결 없는 틱은 0. 앞 20틱은 있는 만큼만 더한다",
    observable_description="최근 20틱 총 체결량",
    economic_interpretation="거래 활동성",
    normalization_scope="symbol", tags=("trade_flow",)), family=FAMILY,
    use_policy=_use_policy(THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
                                 note="종목별 직전 100 tick q만 허용"))
register(Feature(
    "trade_event_indicator", 1, "boolean", "boolean", "0/1",
    lambda b: ((np.asarray(b.data["buy_volume"], dtype=float)
                + np.asarray(b.data["sell_volume"], dtype=float)) > 0.0).astype(float),
    dependencies=TRADES,
    invalid_policy="체결량 합이 0 이면 0",
    observable_description="그 틱에 체결이 하나라도 있었는가",
    economic_interpretation="상태가 아니라 표시다. 자를 축이 아니라 조건의 재료다",
    tags=("trade_flow", "event", "event_marker")), family=FAMILY,
    use_policy=_use_policy(
            THRESHOLD_BOOLEAN,
            note="True / False만 허용"))


# 맥락은 세션 누적값이라 직전 100틱 q 가 뜻이 없다(거의 단조). 절대값(literal)만 받는다.
register(Feature(
    "trade_rate_session", 1, "numeric", "count", "per_minute", _trade_rate_session,
    dependencies=TRADES + ("time_s",), time_basis="clock",
    invalid_policy="09:00 부터 1분이 지나기 전엔 분모를 1분으로 둔다. 체결 없는 틱은 0 으로 센다",
    observable_description="세션 시작부터 지금까지 체결이 있었던 틱 수 ÷ 지난 분. 분당 체결 틱",
    economic_interpretation="그 종목이 오늘 얼마나 활발한가. 같은 시각의 종목 간 비교가 뜻을 가진다",
    tags=("context", "trade_flow")), family=FAMILY,
    use_policy=_use_policy(
            THRESHOLD_LITERAL, note="분당 체결 틱 수의 절대값. 세션 누적이라 rolling q 는 안 된다"))


# ---- 2026-10-26 추가 -----------------------------------------------------------
# 체결 방향 코드 (`data.load` 의 askbid_type): 1 = 매도 주도, 2 = 매수 주도
_SELL, _BUY = 1, 2
_TRADE_ARRAYS = ("trade_offsets", "trade_prices", "trade_volumes", "trade_sides")


def _l1_queue_flows(book: Book, side: str) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """최우선 호가 큐의 틱별 (신규, 취소, 체결) 수량.

    같은 가격이면 잔량 변화 + 그 가격 체결 = 신규(+) 또는 취소(−). 더 좋은 가격이 새로 생기면 그 잔량이 신규.
    최우선 단이 사라지면 직전 잔량 − 그 가격 체결이 취소. 스냅샷 사이의 신규와 취소가 서로 상쇄되면
    순변화만 보인다 — 실제 주문 건수가 아니라 스냅샷으로 본 순흐름이다.
    """
    bid = side == "bid"
    price = book.bid1 if bid else book.ask1
    qty = book.bid_qty[:, 0] if bid else book.ask_qty[:, 0]
    ticks, _offsets = _trade_ticks(book)
    trade_prices = np.asarray(book.data["trade_prices"], dtype=float)
    trade_volumes = np.asarray(book.data["trade_volumes"], dtype=float)
    trade_sides = np.asarray(book.data["trade_sides"])
    prev_price = np.r_[np.nan, price[:-1]]
    prev_qty = np.r_[np.nan, qty[:-1]]
    hit = (trade_sides == (_SELL if bid else _BUY)) & (trade_prices == prev_price[ticks])
    executed = np.zeros(book.n)
    np.add.at(executed, ticks[hit], trade_volumes[hit])
    same = price == prev_price
    better = (price > prev_price) if bid else (price < prev_price)
    worse = (price < prev_price) if bid else (price > prev_price)
    flow = qty - prev_qty + executed
    add = np.where(same, np.maximum(flow, 0.0), np.where(better, qty, 0.0))
    cancel = np.where(same, np.maximum(-flow, 0.0), np.where(worse, np.maximum(prev_qty - executed, 0.0), 0.0))
    return np.nan_to_num(add), np.nan_to_num(cancel), executed


def _cancel_share(book: Book, side: str, window: int = 50) -> np.ndarray:
    _add, cancel, executed = _l1_queue_flows(book, side)
    c, e = rolling_sum(cancel, window), rolling_sum(executed, window)
    return np.divide(c, c + e, out=book.empty(), where=(c + e) > 0)


def _net_add(book: Book, side: str, window: int = 50) -> np.ndarray:
    add, cancel, _executed = _l1_queue_flows(book, side)
    qty = book.bid_qty[:, 0] if side == "bid" else book.ask_qty[:, 0]
    depth = rolling_sum(qty, window) / np.minimum(np.arange(1, book.n + 1), window)
    return np.divide(rolling_sum(add, window) - rolling_sum(cancel, window), depth,
                     out=book.empty(), where=depth > 0)


def _prior_median_size(volumes: np.ndarray, window: int = 500) -> np.ndarray:
    """체결마다 그 전 `window` 건 체결 크기의 중앙값 (자기는 빼고). 50건 전에는 NaN."""
    import pandas as pd
    return pd.Series(volumes).shift(1).rolling(window, min_periods=50).median().to_numpy()


def _trade_size_ratio(book: Book, k: int = 20) -> np.ndarray:
    # 체결 크기는 꼬리가 길어 평균이 중앙값의 몇 배가 된다 (삼성전자 08-26: 평균/중앙 약 5). 둘 다 중앙값으로 잰다
    import pandas as pd
    _ticks, offsets = _trade_ticks(book)
    volumes = np.asarray(book.data["trade_volumes"], dtype=float)
    recent = _at_last_trade(pd.Series(volumes).rolling(k, min_periods=k).median().to_numpy(), offsets)
    median = _at_last_trade(_prior_median_size(volumes), offsets)
    return np.divide(recent, median, out=book.empty(), where=np.isfinite(median) & (median > 0))


def _large_trade_imbalance(book: Book, k: int = 100, multiple: float = 5.0) -> np.ndarray:
    _ticks, offsets = _trade_ticks(book)
    volumes = np.asarray(book.data["trade_volumes"], dtype=float)
    sides = np.asarray(book.data["trade_sides"])
    median = _prior_median_size(volumes)
    large = np.isfinite(median) & (volumes >= multiple * median)
    signed = np.where(large, np.where(sides == _BUY, volumes, np.where(sides == _SELL, -volumes, 0.0)), 0.0)
    numerator, _ = _last_trades_sum(signed, offsets, k)
    denominator, count = _last_trades_sum(np.where(np.isfinite(median), volumes, np.nan), offsets, k)
    return np.divide(numerator, denominator, out=book.empty(), where=(count > 0) & (denominator > 0))


@njit(cache=True)
def _vpin_kernel(volumes, sides, buckets, trades_per_bucket):
    out = np.full(len(volumes), np.nan)
    ring = np.zeros(buckets)
    filled, position = 0, 0
    total, count = 0.0, 0
    capacity, inside, buy, sell = 0.0, 0.0, 0.0, 0.0
    for j in range(len(volumes)):
        volume = volumes[j]
        if not np.isfinite(volume) or volume <= 0:
            continue
        total += volume
        count += 1
        if capacity <= 0.0:
            capacity = total / count * trades_per_bucket
        rest = volume
        while rest > 1e-12:
            take = min(rest, capacity - inside)
            if sides[j] == 2:
                buy += take
            elif sides[j] == 1:
                sell += take
            inside += take
            rest -= take
            if inside >= capacity - 1e-9:
                ring[position] = abs(buy - sell) / capacity
                position = (position + 1) % buckets
                filled = min(filled + 1, buckets)
                buy, sell, inside = 0.0, 0.0, 0.0
                capacity = total / count * trades_per_bucket
        if filled >= 10:
            out[j] = ring[:filled].mean()
    return out


def _vpin(book: Book, buckets: int = 50, trades_per_bucket: float = 50.0) -> np.ndarray:
    _ticks, offsets = _trade_ticks(book)
    per_trade = _vpin_kernel(np.asarray(book.data["trade_volumes"], dtype=float),
                             np.asarray(book.data["trade_sides"], dtype=np.int64), buckets, trades_per_bucket)
    return _at_last_trade(per_trade, offsets)


def _price_impact(book: Book, window: int = 100) -> np.ndarray:
    buy = np.nan_to_num(np.asarray(book.data["buy_volume"], dtype=float))
    sell = np.nan_to_num(np.asarray(book.data["sell_volume"], dtype=float))
    notional = rolling_sum((buy + sell) * book.mid, window) / 1e8          # 억원
    before = np.r_[np.full(window, np.nan), book.mid[:-window]] if book.n > window else book.empty()
    move = np.divide(np.abs(book.mid - before) * 10_000.0, before, out=book.empty(), where=before > 0)
    return np.divide(move, notional, out=book.empty(), where=np.isfinite(move) & (notional > 0))


def _seconds_since(book: Book, event: np.ndarray) -> np.ndarray:
    time_s = np.asarray(book.data["time_s"], dtype=float)
    last = np.maximum.accumulate(np.where(event, np.arange(book.n), -1))
    return np.where(last >= 0, time_s - time_s[np.maximum(last, 0)], np.nan)


def _transaction_power(book: Book) -> np.ndarray:
    buy = np.cumsum(np.nan_to_num(np.asarray(book.data["buy_volume"], dtype=float)))
    sell = np.cumsum(np.nan_to_num(np.asarray(book.data["sell_volume"], dtype=float)))
    return np.divide(buy * 100.0, sell, out=book.empty(), where=sell > 0)


_SHARE_NOTE = "[0, 1] 비율이라 원값 그대로 쓸 수 있다. 직전 100 tick q 도 된다"
for _side, _label, _opposite in (("bid", "매수", "매도 주도"), ("ask", "매도", "매수 주도")):
    register(Feature(
        f"{_side}_l1_cancel_share_50t", 1, "numeric", "dimensionless", "ratio",
        (lambda side: lambda b: _cancel_share(b, side))(_side),
        dependencies=BOOK_L1 + _TRADE_ARRAYS, min_book_depth=1, lookback=50,
        invalid_policy="창 안에 취소도 체결도 없으면 NaN",
        observable_description=f"최근 50틱 최우선 {_label}호가에서 줄어든 잔량 중 취소 몫 = 취소/(취소+{_opposite} 체결). 스냅샷 사이 순흐름 기준. [0, 1]",
        economic_interpretation=f"최우선 {_label} 대기 물량이 체결되기 전에 빠지고 있나. 높으면 그 가격을 지키던 쪽이 물러서는 중일 수 있다",
        normalization_scope="symbol", tags=("order_book", "flow", "cancel")), family=FAMILY,
        use_policy=_use_policy(THRESHOLD_LITERAL, THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE, note=_SHARE_NOTE,
                               natural_thresholds=(0.5,)))
    register(Feature(
        f"{_side}_l1_net_add_50t", 1, "numeric", "dimensionless", "queue_multiple",
        (lambda side: lambda b: _net_add(b, side))(_side),
        dependencies=BOOK_L1 + _TRADE_ARRAYS, min_book_depth=1, lookback=50,
        invalid_policy="창 평균 최우선 잔량이 0 이면 NaN",
        observable_description=f"최근 50틱 최우선 {_label}호가의 (신규 − 취소) ÷ 그 창의 평균 최우선 잔량",
        economic_interpretation=f"최우선 {_label} 줄에 물량이 새로 붙고 있나(양수) 빠지고 있나(음수). 체결은 뺀 순수 주문 흐름",
        normalization_scope="symbol", tags=("order_book", "flow", "cancel")), family=FAMILY,
        use_policy=_use_policy(THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE, THRESHOLD_LITERAL,
                               note="평균 잔량의 배수라 원값도 쓸 수 있다", natural_thresholds=(0.0,)))
register(Feature(
    "trade_size_vs_median_20tr", 1, "numeric", "dimensionless", "ratio", _trade_size_ratio,
    dependencies=_TRADE_ARRAYS, lookback=520, time_basis="event",
    invalid_policy="그 전 체결이 50건 미만이면 NaN",
    observable_description="최근 20건 체결 크기 중앙값 ÷ 그 전 500건 체결 크기 중앙값",
    economic_interpretation="평소보다 큰 주문이 들어오고 있나. 큰 체결은 정보를 가진 쪽일 수 있다",
    normalization_scope="symbol", tags=("trade", "size")), family=FAMILY,
    use_policy=_use_policy(THRESHOLD_LITERAL, THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
                           note="평소 대비 배수라 원값 그대로 쓸 수 있다", natural_thresholds=(1.0,)))
register(Feature(
    "large_trade_imbalance_100tr", 1, "numeric", "dimensionless", "ratio", _large_trade_imbalance,
    dependencies=_TRADE_ARRAYS, lookback=600, time_basis="event",
    invalid_policy="그 전 체결이 50건 미만이면 NaN. 큰 체결이 없으면 0",
    observable_description="최근 100건 중 큰 체결(그 전 500건 중앙값의 5배 이상)의 (매수 주도 − 매도 주도) 수량 ÷ 100건 전체 수량. [-1, 1]",
    economic_interpretation="큰손이 어느 쪽으로 치고 있나",
    normalization_scope="symbol", tags=("trade", "size", "flow")), family=FAMILY,
    use_policy=_use_policy(THRESHOLD_LITERAL, THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
                           note="[-1, 1] 비율", natural_thresholds=(0.0,)))
register(Feature(
    "vpin_50b", 1, "numeric", "dimensionless", "ratio", _vpin,
    dependencies=_TRADE_ARRAYS, lookback=1000, time_basis="event",
    invalid_policy="거래량 통이 10개 차기 전은 NaN",
    observable_description="거래량 통(그때까지 평균 체결 크기 × 50) 마다 |매수 주도 − 매도 주도| ÷ 통 크기, 최근 50통 평균. [0, 1]. 통이 작아 하루 50통인 원래 VPIN 보다 값이 크다",
    economic_interpretation="주문 흐름 독성(VPIN). 높으면 한쪽으로 몰린 거래가 이어져 지정가 주문이 불리하게 체결되기 쉽다",
    normalization_scope="symbol", tags=("trade", "flow", "toxicity")), family=FAMILY,
    use_policy=_use_policy(THRESHOLD_LITERAL, THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
                           note="[0, 1] 비율"))
register(Feature(
    "price_impact_bps_per_100m_100t", 1, "numeric", "return", "bps_per_100m_krw", _price_impact,
    dependencies=("bid_price", "ask_price") + TRADES, min_book_depth=1, lookback=100,
    invalid_policy="창 안 거래대금이 0 이면 NaN",
    observable_description="최근 100틱 |중간가 변화| (bps) ÷ 그 사이 거래대금 (억원)",
    economic_interpretation="1억원이 거래될 때 가격이 얼마나 밀리나 (Kyle 람다 비슷한 것). 크면 얇은 시장",
    normalization_scope="symbol", tags=("trade", "liquidity", "impact")), family=FAMILY,
    use_policy=_use_policy(THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE, THRESHOLD_LITERAL,
                           note="거래대금 기준이라 원값도 쓸 수 있지만 종목마다 크게 다르다"))
register(Feature(
    "seconds_since_last_trade", 1, "numeric", "count", "seconds",
    lambda b: _seconds_since(b, (np.nan_to_num(np.asarray(b.data["buy_volume"], dtype=float))
                                 + np.nan_to_num(np.asarray(b.data["sell_volume"], dtype=float))) > 0),
    dependencies=TRADES + ("time_s",), time_basis="clock",
    invalid_policy="첫 체결 전은 NaN",
    observable_description="마지막 체결이 있었던 틱 뒤 지난 초",
    economic_interpretation="거래가 멎었나. 길면 한산하거나 거래가 멈춘 상태(변동성완화장치 단일가 등)일 수 있다",
    tags=("trade", "event_time")), family=FAMILY,
    use_policy=_use_policy(THRESHOLD_LITERAL, note="초 단위 절대값"))
register(Feature(
    "seconds_since_mid_change", 1, "numeric", "count", "seconds",
    lambda b: _seconds_since(b, np.r_[True, b.mid[1:] != b.mid[:-1]]),
    dependencies=("bid_price", "ask_price", "time_s"), min_book_depth=1, time_basis="clock",
    invalid_policy="NaN 없음 (첫 틱을 변화로 센다)",
    observable_description="중간가가 마지막으로 바뀐 뒤 지난 초",
    economic_interpretation="가격이 한 자리에 얼마나 머물러 있었나",
    tags=("order_book", "event_time")), family=FAMILY,
    use_policy=_use_policy(THRESHOLD_LITERAL, note="초 단위 절대값"))
register(Feature(
    "transaction_power_session", 1, "numeric", "dimensionless", "index",
    _transaction_power,
    dependencies=TRADES,
    invalid_policy="매도 주도 체결이 아직 없으면 NaN",
    observable_description="장 시작부터 매수 주도 체결량 ÷ 매도 주도 체결량 × 100 (체결강도)",
    economic_interpretation="오늘 하루 누가 더 적극적으로 샀나. 100 이 균형",
    tags=("trade_flow", "context", "session")), family=FAMILY,
    use_policy=_use_policy(THRESHOLD_LITERAL, note="100 이 균형인 절대값. 세션 누적이라 rolling q 는 안 된다",
                           natural_thresholds=(100.0,)))
