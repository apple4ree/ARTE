"""시장 전체 — 이 종목 밖에서 지금 무슨 일이 일어나고 있는가 (2026-10-26).

값은 `framework.market_wide` 가 날짜마다 한 번 만든 1초 격자에서 읽는다. 틱 시각 t 는 초 ⌊t⌋ 의 값을 읽고,
그 값은 시각 ≤ ⌊t⌋ 인 원본만 쓴다. 업종 분류는 원본에 없어 업종 feature 는 없다.
"""

from __future__ import annotations

import numpy as np

from ..book import Book
from ..features import Feature, THRESHOLD_LITERAL, THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE, _use_policy, register

FAMILY = "market_wide"
_KEYS = ("session_date", "time_s")


def _timeline(book: Book) -> dict[str, np.ndarray]:
    from ... import market_wide
    return market_wide.timeline(str(int(float(np.asarray(book.data["session_date"])))))


def _seconds(book: Book) -> np.ndarray:
    from ... import market_wide
    return market_wide.second_index(book.data["time_s"])


def _own_index_return(book: Book, seconds: int) -> np.ndarray:
    line = _timeline(book)
    mid = line["kosdaq150_mid" if float(np.asarray(book.data["market_kosdaq"])) == 1.0 else "kospi200_mid"]
    s = _seconds(book)
    before = mid[np.maximum(s - seconds, 0)]
    out = np.divide(mid[s] - before, before, out=book.empty(), where=np.isfinite(before) & (before > 0)) * 10_000.0
    return np.where(s >= seconds, out, np.nan)


def _return_rank(book: Book, seconds: int = 300) -> np.ndarray:
    from ... import market_wide
    line = _timeline(book)
    time_s = np.asarray(book.data["time_s"], dtype=float)
    prior = np.searchsorted(time_s, time_s - seconds, side="right") - 1
    before = np.where(prior >= 0, book.mid[np.maximum(prior, 0)], np.nan)
    own = np.divide(book.mid - before, before, out=book.empty(), where=before > 0) * 10_000.0
    rows = line["return_300s_quantiles"][_seconds(book) // market_wide.QUANTILE_STEP].astype(float)
    # 행마다 np.interp(own, row, 0..1) 과 같은 값을 한 번에: 분위 행에서 own 이 들어갈 자리를 세고 그 칸 안에서 선형 보간
    last = rows.shape[1] - 1
    position = (rows <= own[:, None]).sum(axis=1)
    lo, hi = np.clip(position - 1, 0, last), np.clip(position, 0, last)
    take = np.arange(len(own))
    x_lo, x_hi = rows[take, lo], rows[take, hi]
    fraction = np.divide(own - x_lo, x_hi - x_lo, out=np.zeros(len(own)), where=x_hi > x_lo)
    out = (lo + fraction * (hi - lo)) / last
    out = np.where(position == 0, 0.0, np.where(position > last, 1.0, out))
    return np.where(np.isfinite(own) & np.isfinite(rows).all(axis=1), out, np.nan)


register(Feature(
    "own_index_return_60s_bps", 1, "numeric", "return", "bps", lambda b: _own_index_return(b, 60),
    dependencies=_KEYS + ("market_kosdaq",), time_basis="clock", lookback=60,
    invalid_policy="장 시작 60초 전, 지수 ETF 호가가 없으면 NaN",
    observable_description="이 종목 시장 지수 ETF(코스피 → KODEX 200, 코스닥 → KODEX 코스닥150) 중간가의 최근 60초 수익률, bps",
    economic_interpretation="지금 시장 전체가 오르나 내리나. 지수가 개별 종목보다 먼저 움직이는 일이 잦다",
    scope="market", tags=("market", "index")), family=FAMILY,
    use_policy=_use_policy(THRESHOLD_LITERAL, note="bps 라 원값이 종목끼리 같은 뜻", natural_thresholds=(0.0,)))
register(Feature(
    "own_index_return_300s_bps", 1, "numeric", "return", "bps", lambda b: _own_index_return(b, 300),
    dependencies=_KEYS + ("market_kosdaq",), time_basis="clock", lookback=300,
    invalid_policy="장 시작 300초 전, 지수 ETF 호가가 없으면 NaN",
    observable_description="이 종목 시장 지수 ETF 중간가의 최근 300초 수익률, bps",
    economic_interpretation="몇 분 단위 시장 방향",
    scope="market", tags=("market", "index")), family=FAMILY,
    use_policy=_use_policy(THRESHOLD_LITERAL, note="bps 라 원값이 종목끼리 같은 뜻", natural_thresholds=(0.0,)))
register(Feature(
    "market_up_share_300s", 1, "numeric", "dimensionless", "ratio",
    lambda b: _timeline(b)["up_share_300s"][_seconds(b)],
    dependencies=_KEYS, time_basis="clock", lookback=300,
    invalid_policy="장 시작 300초 전은 NaN",
    observable_description="전 보통주 중 중간가가 300초 전보다 오른 종목 비율 (시장 폭). [0, 1]",
    economic_interpretation="오르는 종목이 많은 장인가. 지수와 달리 대형주 몇 개에 끌려가지 않는다",
    scope="market", tags=("market", "breadth")), family=FAMILY,
    use_policy=_use_policy(THRESHOLD_LITERAL, note="[0, 1] 비율", natural_thresholds=(0.5,)))
register(Feature(
    "market_signed_flow_60s", 1, "numeric", "dimensionless", "ratio",
    lambda b: _timeline(b)["signed_flow_60s"][_seconds(b)],
    dependencies=_KEYS, time_basis="clock", lookback=60,
    invalid_policy="60초 안에 체결이 없으면 NaN",
    observable_description="전 보통주 (매수 주도 − 매도 주도) 체결대금 ÷ 합, 최근 60초. [-1, 1]",
    economic_interpretation="시장 전체에서 지금 누가 더 적극적으로 치고 있나",
    scope="market", tags=("market", "flow")), family=FAMILY,
    use_policy=_use_policy(THRESHOLD_LITERAL, THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
                           note="[-1, 1] 비율", natural_thresholds=(0.0,)))
register(Feature(
    "return_rank_300s", 1, "numeric", "dimensionless", "ratio", _return_rank,
    dependencies=_KEYS + ("bid_price", "ask_price"), min_book_depth=1, time_basis="clock", lookback=300,
    invalid_policy="300초 전 중간가가 없거나 시장 분위가 없으면 NaN. 시장 분위는 10초 격자",
    observable_description="이 종목 300초 수익률이 같은 시각 전 보통주 300초 수익률 분포에서 어디인가. 0 = 가장 낮음, 1 = 가장 높음",
    economic_interpretation="시장 대비 강한 종목인가 약한 종목인가 (상대 강도)",
    scope="market", tags=("market", "cross_section")), family=FAMILY,
    use_policy=_use_policy(THRESHOLD_LITERAL, note="[0, 1] 순위", natural_thresholds=(0.5,)))
