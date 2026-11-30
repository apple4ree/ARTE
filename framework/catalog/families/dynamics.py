"""가격 움직임·지표 — 가격이 최근 어떻게 움직였는가."""

from __future__ import annotations

import dataclasses
import numbers
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Mapping, Sequence
import numpy as np
from numba import njit
from ...config import FEE_BPS, sha256_json
from ..data import BOOK_L1, TRADES
from ..features import Feature, THRESHOLD_DERIVED_INPUT_ONLY, THRESHOLD_LITERAL, THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE, _use_policy, register
from ..book import _INDICATOR_POLICY_NOTE, _MID, _MID_STEP, _clock, _evaluate, _gap_bps, _lagged_change_ticks, _lagged_return_bps, _mid_range_session_bps, _session_range_position, _share, _tick_diff, _vwap_gap_session_bps

FAMILY = "dynamics"


register(Feature(
    "microprice_velocity", 1, "numeric", "return", "bps",
    lambda b: np.divide(_tick_diff(b.microprice, b.n) * 10_000.0, b.mid,
                        out=b.empty(), where=b.mid > 0),
    dependencies=BOOK_L1, min_book_depth=1, lookback=1,
    invalid_policy="mid <= 0 이거나 직전 틱이 없으면 NaN",
    observable_description="microprice 의 직전 틱 대비 차, mid 대비 bps. 첫 틱은 NaN",
    economic_interpretation="잔량가중 가격의 단기 표류",
    tags=("order_book", "microprice", "derived"),
    aliases=("microprice_velocity_1t", "microprice_velocity_1t_bps")), family=FAMILY,
    use_policy=_use_policy(
            THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
            note="종목별 직전 100 tick q만 허용"))
# 5·20틱 가격 변화는 호가 몇 칸으로 끊겨서 bps 의 직전 100 tick q 가 계단이 된다
# (틱이 큰 종목 사분위에서 5틱 q50=q80 이 58%). bps 판은 재료로만 두고 조건은 칸 수로 건다.
register(Feature(
    "mid_return_5t_bps", 1, "numeric", "return", "bps",
    lambda b: _lagged_return_bps(b.mid, 5, b.n),
    dependencies=("bid_price", "ask_price"), min_book_depth=1, lookback=5,
    invalid_policy="5틱 전 mid 가 0 이하이거나 비유한이면 NaN. 앞 5틱은 첫 값 기준으로 채운다",
    observable_description="5틱 전 mid 대비 수익률(bps). 앞 5틱은 첫 값 기준",
    economic_interpretation="아주 짧은 구간의 가격 표류",
    tags=("order_book", "price")), family=FAMILY,
    use_policy=_use_policy(
            THRESHOLD_DERIVED_INPUT_ONLY,
            note="임계 조건 금지. 틱에 걸려 q 가 계단이 된다. 조건은 mid_return_5t_ticks 로"))
register(Feature(
    "mid_return_20t_bps", 1, "numeric", "return", "bps",
    lambda b: _lagged_return_bps(b.mid, 20, b.n),
    dependencies=("bid_price", "ask_price"), min_book_depth=1, lookback=20,
    invalid_policy="20틱 전 mid 가 0 이하이거나 비유한이면 NaN. 앞 20틱은 첫 값 기준으로 채운다",
    observable_description="20틱 전 mid 대비 수익률(bps). 앞 20틱은 첫 값 기준",
    economic_interpretation="짧은 구간의 가격 표류",
    tags=("order_book", "price")), family=FAMILY,
    use_policy=_use_policy(
            THRESHOLD_DERIVED_INPUT_ONLY,
            note="임계 조건 금지. 틱에 걸려 q 가 계단이 된다. 조건은 mid_return_20t_ticks 로"))
register(Feature(
    "mid_return_5t_ticks", 1, "numeric", "count", "ticks",
    lambda b: _lagged_change_ticks(b, 5),
    dependencies=("bid_price", "ask_price"), min_book_depth=2, lookback=5,
    invalid_policy="5틱 전 mid 가 0 이하·비유한이거나 호가 한 칸을 못 재면 NaN. 앞 5틱은 첫 값 기준으로 채운다",
    observable_description="(mid − 5틱 전 mid) ÷ 지금 호가 한 칸. 반 칸 단위로 끊긴다. 앞 5틱은 첫 값 기준",
    economic_interpretation="아주 짧은 구간에 가격이 호가 몇 칸 움직였나",
    tags=("order_book", "price", "tick")), family=FAMILY,
    use_policy=_use_policy(
            THRESHOLD_LITERAL, natural_thresholds=(0.0,), note="호가 칸 수 절대값(반 칸 단위)"))
register(Feature(
    "mid_return_20t_ticks", 1, "numeric", "count", "ticks",
    lambda b: _lagged_change_ticks(b, 20),
    dependencies=("bid_price", "ask_price"), min_book_depth=2, lookback=20,
    invalid_policy="20틱 전 mid 가 0 이하·비유한이거나 호가 한 칸을 못 재면 NaN. 앞 20틱은 첫 값 기준으로 채운다",
    observable_description="(mid − 20틱 전 mid) ÷ 지금 호가 한 칸. 반 칸 단위로 끊긴다. 앞 20틱은 첫 값 기준",
    economic_interpretation="짧은 구간에 가격이 호가 몇 칸 움직였나",
    tags=("order_book", "price", "tick")), family=FAMILY,
    use_policy=_use_policy(
            THRESHOLD_LITERAL, natural_thresholds=(0.0,), note="호가 칸 수 절대값(반 칸 단위)"))
register(Feature(
    "mid_return_100t_bps", 1, "numeric", "return", "bps",
    lambda b: _lagged_return_bps(b.mid, 100, b.n),
    dependencies=("bid_price", "ask_price"), min_book_depth=1, lookback=100,
    invalid_policy="100틱 전 mid 가 0 이하이거나 비유한이면 NaN. 앞 100틱은 첫 값 기준으로 채운다",
    observable_description="100틱 전 mid 대비 수익률(bps). 앞 100틱은 첫 값 기준",
    economic_interpretation="더 긴 구간의 가격 표류",
    tags=("order_book", "price")), family=FAMILY,
    use_policy=_use_policy(THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
                                            note="종목별 직전 100 tick q만 허용"))
register(Feature(
    "mid_range_session_bps", 1, "numeric", "return", "bps", _mid_range_session_bps,
    dependencies=("bid_price", "ask_price"), min_book_depth=1, time_basis="clock",
    invalid_policy="첫 유효 mid 를 기준으로 한다. 유효 mid 가 없으면 NaN",
    observable_description="세션 시작부터 지금까지 mid 의 (최고 − 최저) ÷ 첫 mid, bps",
    economic_interpretation="오늘 얼마나 움직인 종목인가",
    tags=("context", "price")), family=FAMILY,
    use_policy=_use_policy(
            THRESHOLD_LITERAL, note="bps 절대값. 세션 누적이라 rolling q 는 안 된다"))

# 지표 feature. 원값이 종목끼리 같은 뜻이라 리터럴도 된다.
register(Feature(
    "mid_ma_gap_300s_bps", 1, "numeric", "return", "bps",
    lambda b: _gap_bps(b.mid, _evaluate(b, _clock("rolling_mean", _MID, 300))),
    dependencies=("bid_price", "ask_price", "time_s"), min_book_depth=1, time_basis="clock", lookback=300,
    invalid_policy="장 시작 뒤 300초 전에는 NaN",
    observable_description="mid 와 최근 300초 mid 단순 평균의 차이, bps",
    economic_interpretation="5분 이동평균 위인가 아래인가. 추세 추종·평균 회귀 둘 다의 재료",
    tags=("indicator", "price", "trend")), family=FAMILY,
    use_policy=_use_policy(THRESHOLD_LITERAL, THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
                                           note=_INDICATOR_POLICY_NOTE, natural_thresholds=(0.0,)))
register(Feature(
    "mid_ema_gap_60s_600s_bps", 1, "numeric", "return", "bps",
    lambda b: _gap_bps(_evaluate(b, _clock("ema", _MID, 60)), _evaluate(b, _clock("ema", _MID, 600))),
    dependencies=("bid_price", "ask_price", "time_s"), min_book_depth=1, time_basis="clock", lookback=600,
    invalid_policy="장 시작 뒤 600초 전에는 NaN",
    observable_description="시간 상수 60초 EMA 와 600초 EMA 의 차이, bps",
    economic_interpretation="짧은 평균이 긴 평균 위인가. MACD 의 부호와 크기",
    tags=("indicator", "price", "trend")), family=FAMILY,
    use_policy=_use_policy(THRESHOLD_LITERAL, THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
                                                note=_INDICATOR_POLICY_NOTE, natural_thresholds=(0.0,)))
register(Feature(
    "vwap_gap_session_bps", 1, "numeric", "return", "bps", _vwap_gap_session_bps,
    dependencies=("bid_price", "ask_price") + TRADES + ("buy_max_price", "sell_min_price"),
    min_book_depth=1, time_basis="clock",
    invalid_policy="체결이 아직 없으면 NaN. 틱의 체결가는 매수 최고가·매도 최저가로 근사한다",
    observable_description="mid 와 장 시작부터의 거래량 가중 평균가(VWAP 근사)의 차이, bps",
    economic_interpretation="오늘 평균 매입가보다 비싼가 싼가",
    tags=("indicator", "price", "volume", "session")), family=FAMILY,
    use_policy=_use_policy(THRESHOLD_LITERAL, THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
                                            note=_INDICATOR_POLICY_NOTE, natural_thresholds=(0.0,)))
register(Feature(
    "session_range_position", 1, "numeric", "dimensionless", "ratio", _session_range_position,
    dependencies=("bid_price", "ask_price"), min_book_depth=1, time_basis="clock",
    invalid_policy="장 시작 후 mid 최고가가 최저가와 같으면 NaN",
    observable_description="(mid − 장 시작 후 mid 최저) ÷ (최고 − 최저). 0 이면 당일 최저, 1 이면 당일 최고",
    economic_interpretation="오늘 범위의 어디쯤인가. 당일 고가 돌파·저가 반등의 재료",
    tags=("indicator", "price", "session")), family=FAMILY,
    use_policy=_use_policy(
            THRESHOLD_LITERAL, note="0~1 절대값. 세션 누적이라 rolling q 는 안 된다", natural_thresholds=(0.5,)))
register(Feature(
    "mid_high_gap_900s_bps", 1, "numeric", "return", "bps",
    lambda b: _gap_bps(b.mid, _evaluate(b, _clock("rolling_max", _MID, 900))),
    dependencies=("bid_price", "ask_price", "time_s"), min_book_depth=1, time_basis="clock", lookback=900,
    invalid_policy="장 시작 뒤 900초 전에는 NaN. 0 이하이며 0 이면 최근 900초 최고가",
    observable_description="mid 와 최근 900초 mid 최고의 차이, bps",
    economic_interpretation="15분 고가에서 얼마나 내려와 있나. 0 이면 돌파 중",
    tags=("indicator", "price", "breakout")), family=FAMILY,
    use_policy=_use_policy(THRESHOLD_LITERAL, THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
                                             note=_INDICATOR_POLICY_NOTE, natural_thresholds=(0.0,)))
register(Feature(
    "realized_vol_300s_bps", 1, "numeric", "return", "bps",
    lambda b: _share(np.sqrt(_evaluate(b, _clock(
        "rolling_sum", {"op": "multiply", "left": _MID_STEP, "right": _MID_STEP}, 300))), b.mid) * 1e4,
    dependencies=("bid_price", "ask_price", "time_s"), min_book_depth=1, time_basis="clock", lookback=300,
    invalid_policy="장 시작 뒤 300초 전에는 NaN. 300초 동안 mid 가 안 움직였으면 0",
    observable_description="√(최근 300초 틱별 mid 변화 제곱의 합) ÷ mid, bps. 틱 수와 무관한 5분 실현 변동성",
    economic_interpretation="지금 얼마나 출렁이나. 같은 움직임이 큰지 작은지의 기준",
    tags=("indicator", "volatility")), family=FAMILY,
    use_policy=_use_policy(THRESHOLD_LITERAL, THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
                                             note=_INDICATOR_POLICY_NOTE))
register(Feature(
    "up_move_share_300s", 1, "numeric", "dimensionless", "ratio",
    lambda b: _share(_evaluate(b, _clock("rolling_sum", {"op": "positive_part", "input": _MID_STEP}, 300)),
                     _evaluate(b, _clock("rolling_sum", {"op": "absolute", "input": _MID_STEP}, 300))),
    dependencies=("bid_price", "ask_price", "time_s"), min_book_depth=1, time_basis="clock", lookback=300,
    invalid_policy="장 시작 뒤 300초 전이거나 구간 안 mid 변화가 없으면 NaN",
    observable_description="최근 300초 mid 상승분 합 ÷ mid 움직임 절댓값 합. 0~1",
    economic_interpretation="RSI 와 같은 뜻. 0.5 위면 오른 몫이 더 크다",
    tags=("indicator", "price", "momentum")), family=FAMILY,
    use_policy=_use_policy(THRESHOLD_LITERAL, THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
                                          note=_INDICATOR_POLICY_NOTE, natural_thresholds=(0.5,)))
