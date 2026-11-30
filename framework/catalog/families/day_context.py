"""하루 맥락 — 오늘 장 안에서 지금이 어떤 자리인가."""

from __future__ import annotations

import dataclasses
import numbers
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Mapping, Sequence
import numpy as np
from numba import njit
from ...config import FEE_BPS, sha256_json
from ..features import Feature, THRESHOLD_LITERAL, THRESHOLD_LITERAL_TIME_RANGE, THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE, _use_policy, register
from ..data import SESSION_OPEN_SECONDS, TRADES
from ..book import Book

FAMILY = "day_context"


# 시계 시간이 필요한 것 --------------------------------------------------------
register(Feature(
    "minute_of_session", 1, "numeric", "count", "minute",
    # 장 여는 시각은 시장마다 다르다(KRX 09:00, XNAS 09:30). 로더가 session_open_s 를 주면 그것을 쓴다
    lambda b: (np.asarray(b.data["time_s"], dtype=float)
               - float(b.data.get("session_open_s", SESSION_OPEN_SECONDS))) / 60.0,
    dependencies=("time_s",), time_basis="clock",
    invalid_policy="time_s 는 `data.load` 가 원본 시각에서 만든 초 단위 값이다 — 정규장 밖 값은 로더가 제외한다",
    observable_description="09:00 KST부터 지난 분. 정규장은 대략 0~390",
    economic_interpretation="장 초반·중반·마감처럼 시각에 따른 상태 차이를 나누는 기준",
    tags=("clock",)), family=FAMILY,
    use_policy=_use_policy(
            THRESHOLD_LITERAL_TIME_RANGE,
            note="신호가 아닌 거래 가능 시간 필터. 고정된 시작·끝 시각 범위만 허용"))


# ---- 2026-10-26 추가: 하루 맥락 (한국장) -----------------------------------------
# 단위는 % 다. 등락률·상하한가·변동성완화장치가 % 로 정해지고, 값(10%, 30%)도 그 단위에서 뜻이 바로 읽힌다.
# 가격 수준 값(전일 종가·시가)은 `data.load` 가 그날 원본에서 하나씩 넣는다 — 장 시작 때 이미 아는 값이라 인과적이다.

# KRX 호가 단위 (2023-01-25 개편 뒤, 코스피·코스닥 같다). 가격이 경계 이상이면 다음 단위
KRX_TICK_BANDS: tuple[tuple[float, float], ...] = (
    (2_000, 1), (5_000, 5), (20_000, 10), (50_000, 50), (200_000, 100), (500_000, 500), (float("inf"), 1_000))
PRICE_LIMIT_PCT = 30.0         # 상·하한가: 기준가(전일 종가) ±30%, 호가 단위로 자른다
STATIC_VI_PCT = 10.0           # 정적 변동성완화장치: 기준가(직전 단일가 = 시가) ±10%


def krx_tick_size(price: np.ndarray) -> np.ndarray:
    price = np.asarray(price, dtype=float)
    out = np.full(price.shape, np.nan)
    lower = 0.0
    for bound, tick in KRX_TICK_BANDS:
        out = np.where((price >= lower) & (price < bound), tick, out)
        lower = bound
    return out


def _scalar(book: Book, name: str) -> float:
    value = float(np.asarray(book.data[name]))
    return value if np.isfinite(value) and value > 0 else np.nan


def _pct(value: np.ndarray, reference: np.ndarray | float) -> np.ndarray:
    return (np.asarray(value, dtype=float) / reference - 1.0) * 100.0


def _limit(prior: float, up: bool) -> float:
    raw = prior * (1.0 + (PRICE_LIMIT_PCT if up else -PRICE_LIMIT_PCT) / 100.0)
    tick = float(krx_tick_size(np.array([raw]))[0])
    return float((np.floor if up else np.ceil)(raw / tick) * tick)


def _next_band_distance(book: Book) -> np.ndarray:
    bounds = np.array([b for b, _ in KRX_TICK_BANDS[:-1]])
    index = np.searchsorted(bounds, book.mid, side="right")
    upper = np.where(index < len(bounds), bounds[np.minimum(index, len(bounds) - 1)], np.nan)
    return _pct(upper, book.mid)


def _opening_volume_share(book: Book) -> np.ndarray:
    opening = _scalar(book, "opening_volume")
    traded = np.cumsum(np.nan_to_num(np.asarray(book.data["buy_volume"], dtype=float))
                       + np.nan_to_num(np.asarray(book.data["sell_volume"], dtype=float)))
    return opening / (opening + traded)


_PCT_NOTE = "% 라 원값이 종목끼리 같은 뜻. 원값을 쓴다"
_DAY = ("context", "day", "krx")
register(Feature(
    "day_return_pct", 1, "numeric", "return", "%", lambda b: _pct(b.mid, _scalar(b, "prior_close")),
    dependencies=("bid_price", "ask_price", "prior_close"), min_book_depth=1,
    invalid_policy="전일 종가를 못 구하면(그날 체결 없음) 이 feature 가 없다",
    observable_description="중간가의 전일 종가 대비 등락률, %",
    economic_interpretation="오늘 이 종목이 얼마나 올랐나·내렸나. 상한가·하한가까지 얼마나 남았나와 이어진다",
    tags=_DAY), family=FAMILY, use_policy=_use_policy(THRESHOLD_LITERAL, note=_PCT_NOTE, natural_thresholds=(0.0,)))
register(Feature(
    "open_gap_pct", 1, "numeric", "return", "%",
    lambda b: np.full(b.n, _pct(_scalar(b, "open_price"), _scalar(b, "prior_close"))),
    dependencies=("open_price", "prior_close"),
    invalid_policy="시가나 전일 종가가 없으면 이 feature 가 없다. 하루 내내 같은 값",
    observable_description="시가의 전일 종가 대비 갭, %",
    economic_interpretation="장 시작부터 크게 뜨거나 빠진 날인가",
    tags=_DAY), family=FAMILY, use_policy=_use_policy(THRESHOLD_LITERAL, note=_PCT_NOTE, natural_thresholds=(0.0,)))
register(Feature(
    "return_since_open_pct", 1, "numeric", "return", "%", lambda b: _pct(b.mid, _scalar(b, "open_price")),
    dependencies=("bid_price", "ask_price", "open_price"), min_book_depth=1,
    invalid_policy="시가가 없으면 이 feature 가 없다",
    observable_description="중간가의 시가 대비 수익률, %",
    economic_interpretation="갭을 뺀 장중 움직임. 갭 메우기·갭 이어가기를 가른다",
    tags=_DAY), family=FAMILY, use_policy=_use_policy(THRESHOLD_LITERAL, note=_PCT_NOTE, natural_thresholds=(0.0,)))
register(Feature(
    "limit_up_distance_pct", 1, "numeric", "return", "%",
    lambda b: _pct(_limit(_scalar(b, "prior_close"), True), b.mid),
    dependencies=("bid_price", "ask_price", "prior_close"), min_book_depth=1,
    invalid_policy="전일 종가가 없으면 이 feature 가 없다. 기준가를 전일 종가로 둔다(권리락 등으로 다른 날은 어긋난다)",
    observable_description="상한가(전일 종가 +30%, 호가 단위로 자름)까지 남은 거리, 중간가 대비 %",
    economic_interpretation="상한가에 가까우면 위가 막혀 있고, 상한가 따라붙기 매수가 몰리기도 한다",
    tags=_DAY + ("price_limit",)), family=FAMILY, use_policy=_use_policy(THRESHOLD_LITERAL, note=_PCT_NOTE))
register(Feature(
    "limit_down_distance_pct", 1, "numeric", "return", "%",
    lambda b: (1.0 - _limit(_scalar(b, "prior_close"), False) / b.mid) * 100.0,
    dependencies=("bid_price", "ask_price", "prior_close"), min_book_depth=1,
    invalid_policy="전일 종가가 없으면 이 feature 가 없다. 기준가를 전일 종가로 둔다",
    observable_description="하한가(전일 종가 −30%, 호가 단위로 올림)까지 남은 거리, 중간가 대비 %",
    economic_interpretation="하한가에 가까우면 아래가 막혀 있고 투매가 몰리기도 한다",
    tags=_DAY + ("price_limit",)), family=FAMILY, use_policy=_use_policy(THRESHOLD_LITERAL, note=_PCT_NOTE))
register(Feature(
    "static_vi_up_distance_pct", 1, "numeric", "return", "%",
    lambda b: _pct(_scalar(b, "open_price") * (1.0 + STATIC_VI_PCT / 100.0), b.mid),
    dependencies=("bid_price", "ask_price", "open_price"), min_book_depth=1,
    invalid_policy="시가가 없으면 이 feature 가 없다. 기준가를 시가로 둔다 — 장중에 VI 가 이미 걸렸으면 실제 기준가는 그 단일가로 바뀌어 어긋난다 (원본에 VI 표시가 없다)",
    observable_description="정적 변동성완화장치 상단(시가 +10%)까지 남은 거리, 중간가 대비 %",
    economic_interpretation="닿으면 2분 단일가 매매로 바뀐다. 가까우면 체결 방식이 곧 달라질 수 있다",
    tags=_DAY + ("vi",)), family=FAMILY, use_policy=_use_policy(THRESHOLD_LITERAL, note=_PCT_NOTE))
register(Feature(
    "static_vi_down_distance_pct", 1, "numeric", "return", "%",
    lambda b: (1.0 - _scalar(b, "open_price") * (1.0 - STATIC_VI_PCT / 100.0) / b.mid) * 100.0,
    dependencies=("bid_price", "ask_price", "open_price"), min_book_depth=1,
    invalid_policy="시가가 없으면 이 feature 가 없다. 기준가를 시가로 둔다 (위와 같은 한계)",
    observable_description="정적 변동성완화장치 하단(시가 −10%)까지 남은 거리, 중간가 대비 %",
    economic_interpretation="닿으면 2분 단일가 매매로 바뀐다",
    tags=_DAY + ("vi",)), family=FAMILY, use_policy=_use_policy(THRESHOLD_LITERAL, note=_PCT_NOTE))
register(Feature(
    "opening_volume_share", 1, "numeric", "dimensionless", "ratio", _opening_volume_share,
    dependencies=("opening_volume",) + TRADES,
    invalid_policy="시가 단일가 거래량이 없으면 이 feature 가 없다",
    observable_description="시가 단일가 거래량 ÷ (그것 + 장 시작 뒤 지금까지 체결량). [0, 1]",
    economic_interpretation="오늘 거래가 시가에 몰렸나, 장중에 붙고 있나",
    tags=_DAY + ("session",)), family=FAMILY,
    use_policy=_use_policy(THRESHOLD_LITERAL, note="[0, 1] 비율. 세션 누적이라 rolling q 는 안 된다"))
register(Feature(
    "next_tick_band_distance_pct", 1, "numeric", "return", "%", _next_band_distance,
    dependencies=("bid_price", "ask_price"), min_book_depth=1,
    invalid_policy="50만원 이상은 위 경계가 없어 NaN",
    observable_description="다음 호가 단위 경계(2천·5천·2만·5만·20만·50만원)까지 남은 거리, 중간가 대비 %",
    economic_interpretation="경계를 넘으면 호가 한 칸이 커져 스프레드·체결 방식이 바뀐다. 경계 바로 아래는 매물이 쌓이기 쉽다",
    tags=_DAY + ("tick_band",)), family=FAMILY, use_policy=_use_policy(THRESHOLD_LITERAL, note=_PCT_NOTE))
