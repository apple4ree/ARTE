"""청산 규칙. 고정 평가 창 대신 조건부로 나가는 축.

진입은 그대로 두고 청산만 바꾸므로 **모든 청산 후보의 decision 수가 같다.** 진입 축과
달리 여기서는 분모 왜곡이 원리적으로 생기지 않는다 — 지표를 전 단계에 하나로 통일할
이유가 없다는 근거가 이것이다.

고정 horizon("무조건 더 일찍 판다")은 조건을 보지 않아 같은 이유로 진 거래와 아닌
거래를 구분하지 못한다. 그래서 규칙은 조건부여야 한다.

## 축이 넷이고 서로를 대신하지 못한다

  stop / take   손익 레벨. "얼마 잃었나 / 벌었나"
  trail         경로 의존. 고점에서 얼마나 반락했나 — 같은 net 이라도 고점이 다르면 답이 다르다
  state         시장 상태. "샀던 이유가 아직 유효한가". 손익을 보지 않는다

## 사전계산

각 수준에 처음 닿은 틱과 그때의 net 을 원장에 컬럼으로 남긴다. 후보마다 가격 경로를
다시 읽으면 격자 채점이 원장 재생성 비용이 된다 (후보 65개 × 종목-일 50개).
`trail` 은 경로 의존이라 쌍마다 따로 계산해야 한다.
"""

from __future__ import annotations

from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd

from ..config import FEE_BPS, PRIMARY_HORIZON_SECONDS, sha256_json
from ..evaluation.outcome import net_path


SCHEMA = "framework_exit_rule.v1"

STOP_LEVELS_BPS: tuple[float, ...] = (-80.0, -60.0, -40.0, -30.0, -20.0)
TAKE_LEVELS_BPS: tuple[float, ...] = (10.0, 20.0, 30.0, 50.0)
TRAIL_SPECS: tuple[tuple[float, float], ...] = (
    (10.0, 5.0), (10.0, 10.0), (20.0, 5.0), (20.0, 10.0), (30.0, 10.0), (30.0, 15.0),
)
# 진입 근거가 사라졌다고 볼 상태들. 손익이 아니라 시장을 본다.
STATE_EXITS: tuple[dict[str, Any], ...] = (
    {"feature": "signed_aggr_flow_20", "operator": "<=", "threshold": -0.30},   # 매도 압력 재증가
    {"feature": "queue_imbalance_best", "operator": "<=", "threshold": 0.40},   # 매수 보충 소멸
    {"feature": "bid_queue_depletion_5s_bps", "operator": ">=", "threshold": 5.0},
)

REASON_STOP = "stop"
REASON_TAKE = "take_profit"
REASON_TRAIL = "trail"
REASON_STATE = "state"
REASON_CAP = "horizon_cap"


def rule(stop_net_bps: float | None = None, take_net_bps: float | None = None,
         *, trail: tuple[float, float] | None = None,
         state_exit: Sequence[Mapping[str, Any]] = (),
         cap_seconds: int = PRIMARY_HORIZON_SECONDS) -> dict[str, Any]:
    """청산 규칙 하나를 표현식으로."""
    return {
        "schema": SCHEMA,
        "stop_net_bps": None if stop_net_bps is None else float(stop_net_bps),
        "take_net_bps": None if take_net_bps is None else float(take_net_bps),
        "trail_start_bps": None if trail is None else float(trail[0]),
        "trail_giveback_bps": None if trail is None else float(trail[1]),
        "state_exit": [dict(c) for c in state_exit],
        "cap_seconds": int(cap_seconds),
        "decision_time": "first_tick_at_or_after_entry_meeting_a_level",
        "uses_current_or_past_only": True,
    }


def rule_id(expression: Mapping[str, Any]) -> str:
    """같은 규칙이면 같은 id."""
    parts = []
    if expression.get("stop_net_bps") is not None:
        parts.append(f"stop{float(expression['stop_net_bps']):g}")
    if expression.get("take_net_bps") is not None:
        parts.append(f"take{float(expression['take_net_bps']):g}")
    if expression.get("trail_start_bps") is not None:
        parts.append(f"trail{float(expression['trail_start_bps']):g}"
                     f"-{float(expression['trail_giveback_bps']):g}")
    if expression.get("state_exit"):
        parts.append(f"state{len(expression['state_exit'])}")
    return "exit|" + ("+".join(parts) or "none")


def candidates(stop_levels: Sequence[float] = STOP_LEVELS_BPS,
               take_levels: Sequence[float] = TAKE_LEVELS_BPS,
               trails: Sequence[tuple[float, float]] = TRAIL_SPECS) -> list[dict[str, Any]]:
    """시험할 규칙 격자. 손절만·익절만·트레일만을 조합과 따로 두어, 어느 쪽이
    일했는지 읽을 수 있게 한다.

    격자를 넓히면 그만큼 발굴 구간 최댓값이 낙관적이 된다. 넓힐 때는 이유를 남긴다.
    """
    out = [rule(stop_net_bps=s) for s in stop_levels]
    out += [rule(take_net_bps=t) for t in take_levels]
    out += [rule(trail=t) for t in trails]
    for stop in stop_levels:
        out += [rule(stop_net_bps=stop, take_net_bps=t) for t in take_levels]
        out += [rule(stop_net_bps=stop, trail=t) for t in trails]
    return out


def level_stems() -> list[tuple[str, float, str]]:
    """선언된 모든 수준을 `(컬럼 접두, 수준, 종류)` 로."""
    out = [(f"xstop{level:g}", float(level), "stop") for level in STOP_LEVELS_BPS]
    out += [(f"xtake{level:g}", float(level), "take") for level in TAKE_LEVELS_BPS]
    return out


def trail_stem(start: float, giveback: float) -> str:
    return f"xtrail{float(start):g}_{float(giveback):g}"


def crossing_columns() -> list[str]:
    """원장에 들어갈 crossing 컬럼 이름 전부. 원장 스키마가 이것을 따른다."""
    stems = [s for s, _l, _k in level_stems()] + [trail_stem(a, b) for a, b in TRAIL_SPECS]
    return ["cap:tick", "cap:net"] + [f"{s}:{k}" for s in stems for k in ("tick", "net")]


def _trail_mask(path: np.ndarray, start: float | None, giveback: float | None) -> np.ndarray | None:
    """이익이 `start` 에 닿은 뒤 고점에서 `giveback` 이상 반락한 틱.

    경로 의존이다 — 같은 net 이라도 그때까지의 고점이 다르면 답이 다르다.
    """
    if start is None or giveback is None:
        return None
    running = np.maximum.accumulate(np.where(np.isfinite(path), path, -np.inf))
    return np.isfinite(path) & (running >= float(start)) & (path <= running - float(giveback))


def state_exit_mask(features: Mapping[str, np.ndarray], start: int, end: int,
                    conditions: Sequence[Mapping[str, Any]]) -> np.ndarray | None:
    """진입 근거가 사라진 틱. 조건 중 하나라도 걸리면 참."""
    if not conditions:
        return None
    fired = np.zeros(max(int(end) - int(start) + 1, 0), dtype=bool)
    for condition in conditions:
        values = features.get(str(condition["feature"]))
        if values is None:
            continue
        window = np.asarray(values, dtype=float)[int(start): int(end) + 1]
        threshold = float(condition["threshold"])
        usable = np.isfinite(window)
        fired |= usable & ((window <= threshold) if str(condition["operator"]) == "<="
                           else (window >= threshold))
    return fired


def first_crossings(bid1: np.ndarray, entry_tick: int, cap_tick: int, entry_price: float,
                    *, fee_bps: float = FEE_BPS) -> dict[str, float]:
    """각 수준에 처음 닿은 틱과 그때의 net. 원장을 쓸 때 체결마다 한 번 계산한다.

    `<stem>:tick` 이 NaN 이면 평가 창 안에 그 수준에 닿지 않은 것이고, 그때는
    `cap:net`(평가 창 끝 net)으로 떨어진다.
    """
    stems = [s for s, _l, _k in level_stems()] + [trail_stem(a, b) for a, b in TRAIL_SPECS]
    out: dict[str, float] = {}
    if not np.isfinite(entry_price) or entry_price <= 0.0 or cap_tick <= entry_tick:
        out["cap:tick"] = out["cap:net"] = float("nan")
        for stem in stems:
            out[f"{stem}:tick"] = out[f"{stem}:net"] = float("nan")
        return out

    path = net_path(bid1, float(entry_price), int(entry_tick), int(cap_tick), fee_bps)
    out["cap:tick"] = float(cap_tick)
    out["cap:net"] = float(path[-1])

    def record(stem: str, hit: np.ndarray | None) -> None:
        where = np.flatnonzero(hit) if hit is not None else np.empty(0, dtype=int)
        if len(where):
            offset = int(where[0])
            out[f"{stem}:tick"] = float(int(entry_tick) + offset)
            out[f"{stem}:net"] = float(path[offset])
        else:
            out[f"{stem}:tick"] = out[f"{stem}:net"] = float("nan")

    for stem, level, kind in level_stems():
        record(stem, np.isfinite(path) & ((path <= level) if kind == "stop" else (path >= level)))
    for start, giveback in TRAIL_SPECS:
        record(trail_stem(start, giveback), _trail_mask(path, start, giveback))
    return out


def realised_net(frame: pd.DataFrame, expression: Mapping[str, Any]) -> np.ndarray:
    """규칙 하나가 각 체결에서 실현한 net(bps). 원장 컬럼만 읽는다.

    **먼저 닿은 수준이 이긴다.** 나중 틱의 정보로 되돌아가 고르지 않는다.
    어느 것도 닿지 않으면 평가 창 끝 시장가(`cap:net`).
    """
    stems: list[str] = []
    for level, kind in ((expression.get("stop_net_bps"), "stop"),
                        (expression.get("take_net_bps"), "take")):
        if level is not None:
            stems.append(f"x{kind}{float(level):g}")
    if expression.get("trail_start_bps") is not None:
        stems.append(trail_stem(expression["trail_start_bps"], expression["trail_giveback_bps"]))

    cap = pd.to_numeric(frame["cap:net"], errors="coerce").to_numpy(dtype=float)
    if not stems:
        return cap
    ticks = np.vstack([pd.to_numeric(frame[f"{s}:tick"], errors="coerce").to_numpy(dtype=float)
                       for s in stems])
    nets = np.vstack([pd.to_numeric(frame[f"{s}:net"], errors="coerce").to_numpy(dtype=float)
                      for s in stems])
    hit = np.any(np.isfinite(ticks), axis=0)
    winner = np.argmin(np.where(np.isfinite(ticks), ticks, np.inf), axis=0)
    chosen = nets[winner, np.arange(nets.shape[1])]
    return np.where(hit, chosen, cap)


def apply(bid1: np.ndarray, entry_tick: int, cap_tick: int, entry_price: float,
          expression: Mapping[str, Any], *, fee_bps: float = FEE_BPS,
          features: Mapping[str, np.ndarray] | None = None) -> tuple[int, float, str]:
    """규칙을 한 체결에 실제로 적용한다. `(청산 틱, net, 사유)`.

    진입 틱 자체부터 훑는다 — 진입 시점에 이미 수준을 넘긴 포지션은 평가 창 끝까지 들고
    가지 않고 즉시 나간다.

    `state_exit` 은 사전계산할 수 없으므로(feature 배열이 필요) 여기서만 쓴다.
    """
    if not np.isfinite(entry_price) or entry_price <= 0.0 or cap_tick <= entry_tick:
        return int(cap_tick), float("nan"), REASON_CAP
    path = net_path(bid1, float(entry_price), int(entry_tick), int(cap_tick), fee_bps)
    stop, take = expression.get("stop_net_bps"), expression.get("take_net_bps")
    hits = {
        REASON_STOP: np.isfinite(path) & (path <= float(stop)) if stop is not None else None,
        REASON_TAKE: np.isfinite(path) & (path >= float(take)) if take is not None else None,
        REASON_TRAIL: _trail_mask(path, expression.get("trail_start_bps"),
                                  expression.get("trail_giveback_bps")),
        REASON_STATE: (state_exit_mask(features, entry_tick, cap_tick, expression["state_exit"])
                       if features is not None and expression.get("state_exit") else None),
    }
    fired = np.zeros(len(path), dtype=bool)
    for mask in hits.values():
        if mask is not None:
            fired |= mask
    where = np.flatnonzero(fired)
    if not len(where):
        return int(cap_tick), float(path[-1]), REASON_CAP
    offset = int(where[0])
    reason = next((name for name, mask in hits.items() if mask is not None and mask[offset]),
                  REASON_CAP)
    return int(entry_tick) + offset, float(path[offset]), reason


# ---- 청산 카탈로그 — 상한 × 하한 ------------------------------------------------
#
# 위 규칙(stop/take/trail/state)은 전부 BID1 시장가로 나가는 분석용 축이다. 아래는
# 정본 계좌 엔진(`portfolio.py`)이 실제로 읽는 프로필 칸을 상한·하한으로 나눠 이름 붙인
# 것이다. 진입 카탈로그가 Agent 어휘이듯, 이것은 청산 어휘다.
#
#   상한(이익 쪽)  ASK1_FIXED  체결 즉시 그 틱 ASK1 에 고정 게시                        파라미터 없음
#                  TRAILING    최고 ASK1 에서 n틱 내려오면 ASK1 게시, ASK1 바뀌면 재게시    n (틱) · 지정가 대기 R (초)
#                  TARGET      진입가×(1+p%) 에 지정가, 호가 눈금 올림                     p (%)
#   하한(손실 쪽)  PRICE_STOP  BID1 이 진입가 − max(m×진입 순간 스프레드, 2틱) 이하이면    m (배)  없음 가능
#                  TIME_STOP   보유 N초를 넘기면                                           N (초)  항상 켬
#   하한 실행      MARKET      하한·지정가 만료를 BID1 부터 시장가로
#                  ASK1_FOLLOW 먼저 ASK1 에 지정가, ASK1 이 바뀌면 따라가 다시 게시, W초 뒤 시장가.
#                              따라가는 동안 진입가 − 2×(손절 폭) 에 닿으면 비상 손절(시장가)
#
# 폭을 bp 로 두지 않는다. 같은 30bp 가 7만원 종목엔 2틱, 1,500원 종목엔 5틱이라 종목마다 다른
# 규칙이 된다. 추적은 호가 칸 수(틱)로, 손절은 그 종목 스프레드의 배수로 둔다. 엔진이 첫 체결
# 순간 그 종목의 호가 한 칸과 스프레드를 재서 포지션마다 가격으로 바꾼다.
# 최대 보유는 MARKET 이면 TIME_STOP, ASK1_FOLLOW 면 TIME_STOP + W 다.
#
# 격자 근거 — 전부 ask1 run(perf2_ask1_top250_20260421) 원장에서 쟀다:
#   이긴 거래 보유 중앙값 10초 · 진 거래 57초 (TIME_STOP), 정본 trailing 보유 중앙값 27초
#   (TRAILING 은 180·900초만), −2× 스프레드 손절이 −120bp 와 같은 자리 (PRICE_STOP), TARGET 0.5% 는
#   체결의 60~72% 에서 ASK1 이하라 뺐다, ASK1_FOLLOW 300초가 60초보다 모든 비교에서 나았다.
#   넓힐 때는 이유를 남긴다.
# v3 (2026-09-15) — 손절을 없음·3배·5배로 넓히고, trailing 지정가 대기에 900초를 더한다:
#   emergency_stop_20260915 (09-09 동결 unit 37개 × 03-18·03-26·04-02, 기본 계좌): 시장가 손절은 세 날 모두
#   넓힐수록 덜 잃었다(손절 없음 대비 −100bp −4,079만 · −300bp −1,091만 · −500bp −313만). 스프레드 1~2배는
#   그 종목들 체결 중앙값으로 62~124bp 라 손해가 컸던 구간이다. 3배는 약 186bp, 5배는 약 310bp.
#   exit_probe_20260912: trailing 지정가를 900초 기다리면 60초보다 체결 건당 gross 가 +10bp 안팎 높았다.
# 정본 프로필(`canonical.portfolio_profile`·`ask1_exit_profile`)은 bp 기준 기준선이라 이 카탈로그 밖이다.

EXIT_CATALOG_SCHEMA = "framework_exit_catalog.v3"

UPPER_ASK1_FIXED = "ASK1_FIXED"
UPPER_TRAILING = "TRAILING"
UPPER_TARGET = "TARGET"
UPPER_KINDS: tuple[str, ...] = (UPPER_ASK1_FIXED, UPPER_TRAILING, UPPER_TARGET)

# 6·10 은 2026-10-26 에 열었다. 거래당 gross 가 −7~+13bp 로 비용 23bp 에 못 미쳐, 더 큰 움직임을 끝까지 따라가게 한다.
TRAILING_TICKS: tuple[int, ...] = (1, 2, 3, 4, 6, 10)
# 추적 폭을 재는 축. 시장이 고른다 (`market` spec 의 `trailing_axis`).
#
# 한국은 호가 단위가 가격대별 계단이라 한 칸이 가격의 0.033~0.61%(중앙 0.126%)에 머문다.
# 그 크기가 단기 변동과 비슷해서 "몇 칸" 이 의미 있는 눈금이 된다 — 실제로 한국 청산 탐색은
# 동결 24개 중 12개에서 1칸을 골랐다.
#
# 미국은 호가 단위가 $0.01 고정이라 한 칸이 0.0005%(ASML) ~ 0.055%(BMNR) 로 100배 벌어진다.
# 1~4칸은 고가주에서 단기 변동보다 훨씬 작아 사자마자 팔게 된다 — 실측으로 2칸이면 NVDA 가
# 보유 1.9초에 4,195번 청산되고 순이익이 −$54,934 였다. 그래서 % 축을 따로 둔다.
# 0.05·0.075·0.15 는 9/29 청산 탐색이 격자 최솟값 0.1 을 네 부모 전부에서 고르면서 넣었다.
# 그 run 에서 0.1 은 $55,737 · 0.2 는 $10,690 · 0.3 은 −$10,694 로 단조였다. 최솟값이 뽑혔으니 아래를 연다.
TRAILING_PCT: tuple[float, ...] = (0.05, 0.075, 0.1, 0.15, 0.2, 0.3, 0.5, 0.75, 1.0, 1.5, 2.0, 3.0)
# 한국 기본 (2026-10-27): 청산 거리는 최소 0.5% (사용자 결정). 칸 축은 1칸이 중앙 0.13% 라 그보다 좁아져
# % 축으로 바꿨다 — 예전 −20bp 추적은 평소 흔들림(스프레드 중앙 약 25bp)에 팔려, 미래를 아는 신호도 보유 9초에 졌다.
KRX_TRAILING_PCT: tuple[float, ...] = (0.5, 0.75, 1.0, 1.5, 2.0, 3.0)
EXIT_MIN_DISTANCE_PCT = 0.5
TRAILING_AXIS_TICK, TRAILING_AXIS_PCT = "tick", "pct"


def upper_kinds() -> tuple[str, ...]:
    """이 시장에서 쓸 상한(익절) 종류. spec 의 `exit_upper_kinds` 가 정하고, 없으면 셋 다.

    미국은 TRAILING 만 쓴다. ASK1_FIXED 는 진입 순간 스프레드를 목표로 고정하는 것이라
    스프레드가 1센트에 붙은 종목에서는 목표가 사실상 한 칸이 된다. TARGET(1~3%)은 보유
    중앙 54초짜리 거래에서 거의 닿지 않는다. 둘을 빼면 216칸이 96칸으로 줄어, 같은 예산으로
    추적 폭·손절·보유 시간을 더 촘촘히 볼 수 있다.
    """
    from .. import market
    value = market.active().get("exit_upper_kinds")
    if not value:
        # 한국 기본은 TRAILING·TARGET (2026-10-27). ASK1_FIXED 는 목표가 진입 순간 스프레드(중앙 약 0.25%)라 최소 거리 0.5% 보다 좁다
        return (UPPER_TRAILING, UPPER_TARGET)
    out = tuple(str(x) for x in value)
    unknown = [x for x in out if x not in UPPER_KINDS]
    if unknown:
        raise ValueError(f"exit_upper_kinds 에 모르는 상한이 있다: {unknown}")
    return out


def price_stop_multiples() -> tuple:
    """이 시장에서 쓸 가격 손절 축. spec 의 `exit_price_stop_multiples`, 없으면 전체.

    한국 청산 탐색은 동결 24개 **전부** 가 손절 없음을 골랐다. 그 축을 그대로 두면 칸 수가
    세 배가 되면서 이미 답이 나온 것을 다시 뒤진다.
    """
    from .. import market
    value = market.active().get("exit_price_stop_multiples")
    if value is None:
        return PRICE_STOP_SPREAD_MULTIPLES
    out = tuple(None if x is None else float(x) for x in value)
    unknown = [x for x in out if x not in PRICE_STOP_SPREAD_MULTIPLES]
    if unknown:
        raise ValueError(f"exit_price_stop_multiples 에 격자 밖 값이 있다: {unknown}")
    return out


def lower_executions() -> tuple[str, ...]:
    """이 시장에서 쓸 하한 실행. spec 의 `exit_lower_executions`, 없으면 둘 다.

    한국 동결 24개 전부가 ASK1_FOLLOW 를 골랐다.
    """
    from .. import market
    value = market.active().get("exit_lower_executions")
    if not value:
        return LOWER_EXECUTIONS
    out = tuple(str(x) for x in value)
    unknown = [x for x in out if x not in LOWER_EXECUTIONS]
    if unknown:
        raise ValueError(f"exit_lower_executions 에 모르는 값이 있다: {unknown}")
    return out


def trailing_axis() -> str:
    """추적 축. spec 에 없으면 % (2026-10-27 부터 한국 기본. 그 전에는 칸)."""
    from .. import market
    value = str(market.active().get("trailing_axis") or TRAILING_AXIS_PCT)
    if value not in (TRAILING_AXIS_TICK, TRAILING_AXIS_PCT):
        raise ValueError(f"trailing_axis 는 tick 또는 pct 여야 한다: {value}")
    return value


def trailing_values() -> tuple[float, ...]:
    """지금 시장의 추적 격자. spec 의 `exit_trailing_pct` 가 % 축에서 부분집합을 고른다."""
    from .. import market
    if trailing_axis() != TRAILING_AXIS_PCT:
        return tuple(float(x) for x in TRAILING_TICKS)
    value = market.active().get("exit_trailing_pct")
    if not value:
        return KRX_TRAILING_PCT
    out = tuple(float(x) for x in value)
    unknown = [x for x in out if x not in TRAILING_PCT]
    if unknown:
        raise ValueError(f"exit_trailing_pct 에 격자 밖 값이 있다: {unknown}")
    return out


def exit_min_distance_pct() -> float:
    """손절까지의 최소 거리(%). 시장 spec 의 `exit_min_distance_pct`, 없으면 한국 0.5 · 그 밖 0."""
    from .. import market
    spec = market.active()
    return float(spec.get("exit_min_distance_pct", EXIT_MIN_DISTANCE_PCT if spec.get("market_id") == "KRX" else 0.0))


def trailing_rest_values() -> tuple[float, ...]:
    """TRAILING 지정가 대기 격자. spec 의 `exit_trailing_rest_seconds`, 없으면 전체.

    9/29 탐색에서 60초와 900초의 순이익 차이가 네 부모 모두 0.1% 미만이었다. 죽은 축이라 닫는다.
    """
    return _spec_subset("exit_trailing_rest_seconds", TRAILING_REST_SECONDS)


def trailing_time_stop_values() -> tuple[float, ...]:
    """TRAILING 보유 상한 격자. spec 의 `exit_trailing_time_stop_seconds`, 없으면 전체."""
    return _spec_subset("exit_trailing_time_stop_seconds", TRAILING_TIME_STOP_SECONDS)


def _spec_subset(key: str, grid: tuple[float, ...]) -> tuple[float, ...]:
    from .. import market
    value = market.active().get(key)
    if not value:
        return grid
    out = tuple(float(x) for x in value)
    unknown = [x for x in out if x not in grid]
    if unknown:
        raise ValueError(f"{key} 에 격자 밖 값이 있다: {unknown}")
    return out
# 진입가 대비 목표 수익률(%, gross). 비용 23bp 를 빼면 net 은 p − 0.23%.
# 목표는 % 로만 둔다. 비용(23bp)이 거래 금액의 % 로 붙어서, 목표가 비용을 넘는지가 종목과 무관하게 같은 뜻이 된다.
# 칸 단위 목표는 2026-10-26 에 넣었다가 뺐다 — 한 칸이 가격의 0.03~0.6% 라 +n칸이 종목마다 다른 규칙이 되고,
# 중앙 종목의 1칸(약 13bp)은 맞혀도 비용을 못 넘으며, 큰 칸 수는 % 목표와 겹친다.
TARGET_PCT: tuple[float, ...] = (1.0, 1.5, 2.0, 3.0, 5.0)
# None 은 가격 손절 없음. TIME_STOP 만 포지션을 끝낸다.
PRICE_STOP_SPREAD_MULTIPLES: tuple[float | None, ...] = (None, 3.0, 5.0)
PRICE_STOP_MIN_TICKS = 2.0
# 1800·3600 은 2026-10-25 에 열었다. 같은 동결 규칙을 보유 3600초로 다시 재면 V·F 손실이 절반 가까이 줄었다
# (onechange_hold3600_market_20261024). 장 마감 규칙이 그 전에 끝내는 포지션은 그대로 끝난다.
# 7200·10800·23400 은 2026-10-26 에 열었다 — 거래당 gross 가 비용 23bp 에 못 미쳐(−7~+13bp) 보유를 늘려
# 움직임을 키운다. 23400(6.5시간)은 정규장 전체라, 장 마감 규칙이 정리할 때까지 들고 간다는 뜻이다.
TIME_STOP_SECONDS: tuple[float, ...] = (30.0, 60.0, 180.0, 900.0, 1800.0, 3600.0, 7200.0, 10800.0, 23400.0)
TRAILING_TIME_STOP_SECONDS: tuple[float, ...] = (180.0, 900.0, 1800.0, 3600.0, 7200.0, 10800.0, 23400.0)

LOWER_MARKET = "MARKET"
LOWER_ASK1_FOLLOW = "ASK1_FOLLOW"
LOWER_EXECUTIONS: tuple[str, ...] = (LOWER_MARKET, LOWER_ASK1_FOLLOW)
FOLLOW_SECONDS: tuple[float, ...] = (300.0,)
FOLLOW_EMERGENCY_STOP_MULTIPLE = 2.0

# TRAILING 지정가 대기. 이 시간 안에 못 팔면 하한 실행. 900초면 사실상 TIME_STOP 까지 기다린다.
# 나머지 상한은 TIME_STOP 이 끝낸다.
TRAILING_REST_SECONDS: tuple[float, ...] = (60.0, 900.0)
# 엔진이 아직 못 읽는 상한. 지금은 없다 — 셋 다 `portfolio.py` 가 읽는다.
UPPER_NOT_YET_EXECUTABLE: frozenset[str] = frozenset()


# 생성·정제 Agent 에게 주는 비용 사실 (2026-10-26). 숫자는 100ms 지연 run 두 개(04월 213618Z·8~9월 054729Z)
# 발굴·정제 체결 원장에서 쟀다 — 규칙 40개, 체결 400~14,600건씩.
COST_NOTE = (f"A round trip costs {FEE_BPS:g} bps. In recent runs at 100 ms latency, rules that filled at BID1 made\n"
             "-7 to +13 bps gross per trade (most +2 to +6) and lost 10 to 30 bps net. The direction was often\n"
             f"right; the move was too small. A rule is profitable only if its average gross move per trade is\n"
             f"above {FEE_BPS:g} bps, so aim at setups whose expected move is several times the cost (a longer\n"
             "hold, a wider trail or target, rarer and bigger events), not at more frequent small edges.")


# 생성·정제 Agent 에게 주는 되밀림 사실 (2026-10-27, 10-28 에 실제 체결로 고침). 발굴 구간 08-18~24 와 판정일
# 08-25~27 의 전 보통주 사건: 종목-일 첫 사건 한 번, 100ms 뒤 ASK1 매수, 30분 뒤 BID1 매도, 비용 23bp.
# 처음엔 중간가로 쟀다가 급락 쪽이 부풀었다 — 급락한 종목은 호가가 비어 스프레드가 넓고, 몇 종목의 중간가 반등이
# 평균을 끌어올렸다(중간가 +2.7% → 실제 −0.7%). 검증·Final·10월 날짜는 보지 않았다.
MOVE_NOTE = ("Event counts, executed (buy at ASK1 100 ms after the first event of the day, sell at BID1 30 minutes\n"
             "later, 23 bps cost), 08-18 to 08-24, all common stocks: buying after a stock first rose 10% above the\n"
             "prior close lost 3.1% per trade (28% won); after a first +5% rise -1.9%; near the upper static\n"
             "volatility-interruption band -2.8%. All five days were negative. Buying after a first 10% drop\n"
             "returned -0.7% on 08-18 to 08-24 and +0.8% on 08-25 to 08-27, swinging with the day's market: not a\n"
             "stable rebound. In the latest runs, rules that bought into strength (index impulse, relative strength,\n"
             "breakouts, breadth thrust) lost 1.8% per trade if held to the close, and more than half of their\n"
             "trades hit the stop within minutes. Mid-price moves around such events overstate what can be traded:\n"
             "spreads there are 0.3% to 0.8% and wider.")


def exit_catalog() -> dict[str, Any]:
    """청산 어휘 전부. 기록·프롬프트용이며 값은 여기 하나에서만 나온다."""
    return {
        "schema": EXIT_CATALOG_SCHEMA,
        "upper": {kind: spec for kind, spec in {
            UPPER_ASK1_FIXED: {"parameter": None,
                               "action": "매수 주문이 끝나는 틱의 ASK1 에 매도 지정가를 고정 게시"},
            UPPER_TRAILING: {"parameter": "trailing_ticks", "values": list(trailing_values()),
                             "unit": "%" if trailing_axis() == TRAILING_AXIS_PCT else "tick",
                             "axis": trailing_axis(),
                             "time_stop_seconds": list(trailing_time_stop_values()),
                             "rest_parameter": "trailing_rest_seconds", "rest_seconds": list(trailing_rest_values()),
                             "action": ("최고 ASK1 에서 " + ("n% 내려오면" if trailing_axis() == TRAILING_AXIS_PCT
                                                            else "n틱 내려오면")
                                        + " ASK1 지정가, ASK1 이 바뀌면 재게시, R초 안에 못 팔면 하한 실행. "
                                          "값 이름은 trailing_ticks 그대로지만 단위는 unit 칸을 따른다")},
            UPPER_TARGET: {"parameter": "target_pct", "values": list(TARGET_PCT), "unit": "%",
                           "action": "진입가×(1+p%) 를 호가 눈금으로 올린 가격에 매도 지정가 고정 게시 (gross)",
                           "executable": UPPER_TARGET not in UPPER_NOT_YET_EXECUTABLE},
        }.items() if kind in upper_kinds()},
        "lower": {
            "PRICE_STOP": {"parameter": "price_stop_spread", "values": list(PRICE_STOP_SPREAD_MULTIPLES),
                           "unit": "진입 순간 스프레드의 배수", "min_ticks": PRICE_STOP_MIN_TICKS,
                           "min_distance_pct": exit_min_distance_pct(),
                           "action": "BID1 이 진입가 − max(m×스프레드, 2틱) 이하이면 하한 실행. 없음이면 가격 손절을 걸지 않는다"},
            "TIME_STOP": {"parameter": "time_stop_seconds", "values": list(TIME_STOP_SECONDS),
                          "action": "보유 N초를 넘기면 하한 실행"},
            "EXECUTION": {
                LOWER_MARKET: {"parameter": None, "action": "BID1 부터 시장가"},
                LOWER_ASK1_FOLLOW: {"parameter": "follow_seconds", "values": list(FOLLOW_SECONDS),
                                    "emergency_stop_multiple": FOLLOW_EMERGENCY_STOP_MULTIPLE,
                                    "action": "그 순간 ASK1 에 매도 지정가, ASK1 이 바뀌면 새 ASK1 로 다시 게시, "
                                              "W초 안에 못 팔면 시장가. 따라가는 동안 진입가 − 2×(손절 폭) 에 "
                                              "닿으면 비상 손절. 손절이 없으면 비상 손절도 없다"},
            },
        },
        "always_on": ["TIME_STOP"],
        "max_holding": "MARKET 은 TIME_STOP, ASK1_FOLLOW 는 TIME_STOP + W",
        "grid_size": len(exit_grid()),
        # 신호 무효화는 카탈로그 칸이 아니라 전략의 `state_exit_expression` 으로 쓴다 (2026-10-26)
        "not_in_catalog": ["따라 올리기", "호가 손절", "흐름 손절", "부분 청산"],
    }


def exit_choice(upper: str, *, trailing_ticks: int | None = None, target_pct: float | None = None,
                trailing_rest_seconds: float | None = None,
                price_stop_spread: float | None, time_stop_seconds: float,
                lower_execution: str = LOWER_MARKET, follow_seconds: float | None = None) -> dict[str, Any]:
    """카탈로그에서 고른 청산 하나. 값은 격자에 있어야 한다. price_stop_spread=None 은 가격 손절 없음."""
    if upper not in upper_kinds():
        raise ValueError(f"상한 종류가 이 시장 카탈로그에 없다: {upper} (허용 {list(upper_kinds())})")
    stop = None if price_stop_spread is None else float(price_stop_spread)
    if stop not in PRICE_STOP_SPREAD_MULTIPLES:
        raise ValueError(f"PRICE_STOP 스프레드 배수가 격자에 없다: {price_stop_spread}")
    times = trailing_time_stop_values() if upper == UPPER_TRAILING else TIME_STOP_SECONDS
    if float(time_stop_seconds) not in times:
        raise ValueError(f"{upper} 의 TIME_STOP 값이 격자에 없다: {time_stop_seconds}")
    choice: dict[str, Any] = {"schema": EXIT_CATALOG_SCHEMA, "upper": upper,
                              "price_stop_spread": stop,
                              "time_stop_seconds": float(time_stop_seconds)}
    if upper == UPPER_TRAILING:
        grid = trailing_values()
        if trailing_ticks is None or float(trailing_ticks) not in grid:
            raise ValueError(f"TRAILING 값이 격자에 없다: {trailing_ticks} (격자 {grid}, 축 {trailing_axis()})")
        # 인자 이름은 그대로 둔다 — 축이 % 면 값의 뜻만 % 가 된다
        choice["trailing_axis"] = trailing_axis()
        choice["trailing_ticks"] = (float(trailing_ticks) if trailing_axis() == TRAILING_AXIS_PCT
                                    else int(trailing_ticks))
        if trailing_rest_seconds is None or float(trailing_rest_seconds) not in trailing_rest_values():
            raise ValueError(f"TRAILING 지정가 대기 초가 격자에 없다: {trailing_rest_seconds}")
        choice["trailing_rest_seconds"] = float(trailing_rest_seconds)
    elif upper == UPPER_TARGET:
        if target_pct is None or float(target_pct) not in TARGET_PCT:
            raise ValueError(f"TARGET 값(%)이 격자에 없다: {target_pct}")
        choice["target_pct"] = float(target_pct)
    if trailing_ticks is not None and upper != UPPER_TRAILING:
        raise ValueError(f"{upper} 은 trailing_ticks 를 받지 않는다")
    if target_pct is not None and upper != UPPER_TARGET:
        raise ValueError(f"{upper} 은 target_pct 를 받지 않는다")
    if trailing_rest_seconds is not None and upper != UPPER_TRAILING:
        raise ValueError(f"{upper} 은 trailing_rest_seconds 를 받지 않는다")
    if lower_execution not in LOWER_EXECUTIONS:
        raise ValueError(f"하한 실행 방식이 카탈로그에 없다: {lower_execution}")
    if lower_execution == LOWER_ASK1_FOLLOW:
        if follow_seconds is None or float(follow_seconds) not in FOLLOW_SECONDS:
            raise ValueError(f"ASK1_FOLLOW 대기 초가 격자에 없다: {follow_seconds}")
        choice["lower_execution"] = LOWER_ASK1_FOLLOW
        choice["follow_seconds"] = float(follow_seconds)
    elif follow_seconds is not None:
        raise ValueError("MARKET 은 follow_seconds 를 받지 않는다")
    return choice


def exit_choice_id(choice: Mapping[str, Any]) -> str:
    """같은 선택이면 같은 id. 예: TRAILING2T__R900__SNONE__T900__F300, ASK1_FIXED__S3X__T60."""
    upper = str(choice["upper"])
    if upper == UPPER_TRAILING:
        unit = "PCT" if choice.get("trailing_axis") == TRAILING_AXIS_PCT else "T"
        upper += f"{float(choice['trailing_ticks']):g}{unit}__R{float(choice['trailing_rest_seconds']):g}"
    elif upper == UPPER_TARGET:
        upper += f"{float(choice['target_pct']):g}PCT"
    stop = choice["price_stop_spread"]
    stop_text = "NONE" if stop is None else f"{float(stop):g}X"
    base = f"{upper}__S{stop_text}__T{float(choice['time_stop_seconds']):g}"
    if choice.get("lower_execution") == LOWER_ASK1_FOLLOW:
        base += f"__F{float(choice['follow_seconds']):g}"
    return base


def exit_grid() -> list[dict[str, Any]]:
    """ASK1_FIXED 손절 3×시간 9 + TRAILING 틱 6×대기 2×손절 3×시간 7 + TARGET 5×3×9 = 414, × 하한 실행 2 = 828."""
    kinds = upper_kinds()
    uppers: list[tuple[str, dict[str, float], tuple[float, ...]]] = []
    if UPPER_ASK1_FIXED in kinds:
        uppers.append((UPPER_ASK1_FIXED, {}, TIME_STOP_SECONDS))
    if UPPER_TRAILING in kinds:
        uppers += [(UPPER_TRAILING, {"trailing_ticks": k, "trailing_rest_seconds": r}, trailing_time_stop_values())
                   for k in trailing_values() for r in trailing_rest_values()]
    if UPPER_TARGET in kinds:
        uppers += [(UPPER_TARGET, {"target_pct": t}, TIME_STOP_SECONDS) for t in TARGET_PCT]
    kinds_lower = lower_executions()
    lowers: list[dict[str, Any]] = []
    if LOWER_MARKET in kinds_lower:
        lowers.append({"lower_execution": LOWER_MARKET})
    if LOWER_ASK1_FOLLOW in kinds_lower:
        lowers += [{"lower_execution": LOWER_ASK1_FOLLOW, "follow_seconds": w} for w in FOLLOW_SECONDS]
    return [exit_choice(upper, **extra, price_stop_spread=s, time_stop_seconds=n, **lower)
            for upper, extra, times in uppers for s in price_stop_multiples() for n in times
            for lower in lowers]


def profile_exit_fields(choice: Mapping[str, Any]) -> dict[str, Any]:
    """선택 하나를 프로필 `exit` 칸 값으로. 엔진이 읽는 키만 낸다.

    bp 칸(`stop_gross_bps`·`trailing_drawdown_gross_bps`)은 비운다. 엔진이 첫 체결 순간 그 종목의
    호가 한 칸과 스프레드로 포지션마다 가격을 만든다.
    """
    upper = str(choice["upper"])
    if upper in UPPER_NOT_YET_EXECUTABLE:
        raise ValueError(f"{upper} 은 아직 엔진이 못 읽는다. portfolio.post_exit 에 게시가 지정이 먼저다")
    follow = choice.get("lower_execution") == LOWER_ASK1_FOLLOW
    stop = choice["price_stop_spread"]
    fields: dict[str, Any] = {
        "stop_gross_bps": None,
        "stop_spread_multiple": None if stop is None else float(stop),
        "stop_min_ticks": None if stop is None else PRICE_STOP_MIN_TICKS,
        # 손절 거리는 max(m×스프레드, 2칸, 이 값). 스프레드가 좁은 종목에서 3배가 0.12% 까지 좁아졌다 (2026-10-27)
        "stop_min_bps": None if stop is None else exit_min_distance_pct() * 100.0,
        "max_holding_seconds": float(choice["time_stop_seconds"]),
        "lower_follow_seconds": float(choice["follow_seconds"]) if follow else None,
        "lower_follow_emergency_multiple": FOLLOW_EMERGENCY_STOP_MULTIPLE if follow and stop is not None else None,
        "trailing_drawdown_gross_bps": None,
        "trailing_drawdown_ticks": None,
        "target_gross_bps": None,
        "exit_catalog_choice": exit_choice_id(choice),
    }
    if upper == UPPER_ASK1_FIXED:
        fields.update(posted_at_entry=True, reprice_on_best_ask_change=False,
                      limit_rest_seconds=float(choice["time_stop_seconds"]))
    elif upper == UPPER_TRAILING:
        # % 축이면 엔진의 bp 칸으로, 칸 축이면 틱 칸으로 넣는다
        if choice.get("trailing_axis") == TRAILING_AXIS_PCT:
            fields.update(posted_at_entry=False, reprice_on_best_ask_change=True,
                          trailing_drawdown_gross_bps=-round(abs(float(choice["trailing_ticks"])) * 100.0, 6),
                          limit_rest_seconds=float(choice["trailing_rest_seconds"]))
        else:
            fields.update(posted_at_entry=False, trailing_drawdown_ticks=float(choice["trailing_ticks"]),
                          reprice_on_best_ask_change=True, limit_rest_seconds=float(choice["trailing_rest_seconds"]))
    elif upper == UPPER_TARGET:
        fields.update(posted_at_entry=True, reprice_on_best_ask_change=False,
                      # 카탈로그는 %, 엔진은 bps 로 읽는다. 부동소수 꼬리를 자른다.
                      target_gross_bps=round(abs(float(choice["target_pct"])) * 100.0, 6),
                      limit_rest_seconds=float(choice["time_stop_seconds"]))
    return fields


def apply_exit_choice(profile: Mapping[str, Any], choice: Mapping[str, Any]) -> dict[str, Any]:
    """프로필의 청산 칸만 카탈로그 선택으로 바꾼 새 프로필. 해시를 다시 찍는다."""
    import copy
    out = copy.deepcopy(dict(profile))
    out["exit"] = {**out["exit"], **profile_exit_fields(choice)}
    out["profile_id"] = f"{profile['profile_id']}__{exit_choice_id(choice)}"
    out.pop("profile_sha256", None)
    out["profile_sha256"] = sha256_json(out)[:16]
    return out
