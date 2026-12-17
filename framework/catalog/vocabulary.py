"""Agent 에게 주는 어휘 — workflow 정책, 표현 형태, 주문 자리, 묶음별 카드."""

from __future__ import annotations

import dataclasses
import numbers
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Mapping, Sequence
import numpy as np
from numba import njit
from ..config import FEE_BPS, sha256_json
from .profile import DEFAULT_PROFILE, ObservationProfile
from .data import DataCapabilities, RAW_FIELD_TYPES, _is_integer
from .features import FEATURES, THRESHOLD_DERIVED_DUPLICATE, THRESHOLD_DERIVED_INPUT_ONLY, THRESHOLD_EXECUTION_ONLY, THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE, feature_availability, feature_use_policy, resolve
from .operators import OPERATORS, STRUCTURAL_PARAMS, UNRESOLVED_PREFIX, normalize_expression


# 우선순위 기본값. 가설이 `priority` 를 안 내면 이 feature 로 신호 강도를 잰다.
# 체결 한 번이 평균 손해인 동안 활발한 종목(trade_rate_session) 을 먼저 태우면 지는 체결만 늘었다.
# 체결 뒤 승패를 가르는 깊은 호가 매수 우위가 고르기 날(03-18·03-26) 과 확인 날(04-02·04-09) 엔진 재생에서
# 모두 무작위 교체보다 덜 잃었다 (priority_rationing_20260914, 발굴 구간).
DEFAULT_PRIORITY_FEATURES: tuple[str, ...] = ("deep_depth_imbalance_6_10",)
# 진입 지정가를 거는 자리 (2026-10-26). 기본은 BID1. 칸은 그 틱 호가단 간격이다.
# 한 칸 아래면 체결이 줄고 체결된 것은 떨어지는 쪽에 치우칠 수 있다. ASK1 은 바로 체결되는 지정가다
ENTRY_PRICE_TICKS: dict[str, int] = {"BID1-2": -2, "BID1-1": -1, "BID1+1": 1}
ENTRY_PRICES: tuple[str, ...] = ("BID1-2", "BID1-1", "BID1", "BID1+1", "ASK1")


# ---- workflow 정책 (정의가 아니다) ---------------------------------------------

@dataclass(frozen=True)
class WorkflowPolicy:
    """어느 단계가 어느 feature 를 쓸 수 있는가. 카탈로그는 이것을 정하지 않는다."""

    hypothesis_visible: frozenset[str]
    grounding_visible: frozenset[str]
    guard_searchable: frozenset[str]
    execution_only: frozenset[str]


def default_policy() -> WorkflowPolicy:
    """Feature 사용 정책에서 유도한 기본 정책.

      · 미래를 보는 feature 는 어디에도 노출하지 않는다
      · `execution_only`·입력 전용·중복 feature 는 Agent/search에서 뺀다
      · 자동 guard 격자는 **직전 100 tick 종목 q**가 허용된 feature만 쓴다
    """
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
    """후보 격자가 자를 수 있는 축. 정책에서 유도한다.

    구 `ledger.FEATURE_COLUMNS` 를 대체한다. 별도 상수로 두면 어휘와 어긋난다.
    """
    return tuple(sorted((policy or default_policy()).guard_searchable))


# ---- Agent 어휘 ---------------------------------------------------------------

# Agent 에게 조건으로 쓰라고 줄 수 없는 임계 종류. 어휘에는 남기되 임계 연산자의
# 직접 입력이 되는 것만 막는다 — 다른 식의 재료로는 쓸 수 있다.
NON_CONDITION_THRESHOLD_KINDS = frozenset({
    THRESHOLD_EXECUTION_ONLY,      # 가격 수준. 조건이 아니라 실행값이다
    THRESHOLD_DERIVED_DUPLICATE,   # 다른 feature 의 단조 변환. 같은 축을 두 번 건다
    THRESHOLD_DERIVED_INPUT_ONLY,  # 절대 원값 조건 금지. 비율 형태를 쓴다
})


# 한 가설을 서로 다른 형태로 표현한 것들. 같은 식을 이름만 바꾼 것(cosmetic rewrite)이
# 아니라 정말 다른 관측 형태여야 한다. 옛 Grounding 의 representation 정의를 그대로 쓴다.
REPRESENTATIONS = ("LEVEL", "PRE_ANCHOR_CHANGE", "PERSISTENCE", "SEQUENCE", "COMPOSITE")

# claim 이 관측을 만들 때 쓸 수 있는 연산. **같은 순간에 feature 를 합치는 것만** 둔다.
# 개별 체결은 틱에 맞춘 중앙값으로 노출한다. 틱 간 변화와 순서 비교는 variant에 둔다.
# 그것까지 claim 으로 내리면 representation 이 뜻을 잃는다.
# 비교 연산도 없다 — claim 은 수량이지 조건이 아니다. 어디서 자를지는 variant 가 정한다.
CLAIM_OPS = frozenset({"rolling_median", "sqrt", "literal", "primitive", "raw", "level_aggregate",
                       "ratio", "add", "subtract", "multiply", "divide",
                       "absolute", "negate", "log1p", "positive_part"})

_TEMPORAL_OPS = frozenset({"lag", "value_when", "difference", "persistence", "sequence", "sequence_once"})


def expression_ops(expression: Any) -> set[str]:
    """식에 쓰인 연산자 이름."""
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
    """식의 모든 노드. `expression_ops` 와 같은 순회다."""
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
    """식 안의 임계 비교 개수."""
    return sum(1 for node in _walk_expression(expression)
               if isinstance(node, Mapping) and node.get("op") in {"compare", "crossover"})


def observation_sources(expression: Any) -> set[str]:
    """실행기가 실제로 읽는 Feature와 원시 필드(호가 단계 포함)."""
    result = set()
    stack = [expression]
    while stack:
        node = stack.pop()
        if isinstance(node, list):
            stack.extend(node)
            continue
        if not isinstance(node, Mapping):
            continue
        op = str(node.get("op"))
        if op == "primitive":
            result.add(resolve(str(node.get("primitive_id", ""))))
        elif op == "rolling_median":
            result.add(f"trade:{node.get('field')}")
        elif op == "raw":
            level = f"[{node['level']}]" if "level" in node else ""
            result.add(f"raw:{node.get('field')}{level}")
        elif op == "level_aggregate":
            levels = node.get("levels")
            if not (isinstance(levels, (list, tuple)) and len(levels) == 2
                    and all(_is_integer(i) for i in levels) and 1 <= levels[0] <= levels[1] <= 10):
                continue  # 잘못된 범위는 validate_expression에서 보고한다.
            start, end = levels
            if node.get("reducer") == "first":
                end = start
            elif node.get("reducer") == "last":
                start = end
            sides = ("bid", "ask") if node.get("side") == "both" else (node.get("side"),)
            field = "qty" if node.get("field") == "quantity" else "price"
            result.update(f"raw:{side}_{field}[{i}]" for side in sides for i in range(start, end + 1))
        elif op in OPERATORS:
            stack.extend(node.get(key) for key in OPERATORS[op].inputs)
    return result


def _merges_features(expression: Any) -> bool:
    """비교 하나의 입력이 feature 둘 이상을 하나의 수량으로 합쳤는가."""
    for node in _walk_expression(expression):
        if not isinstance(node, Mapping) or node.get("op") not in {"compare", "crossover"}:
            continue
        target = node.get("input")
        if not isinstance(target, Mapping):
            continue
        names = {frozenset(observation_sources(x)) for x in _walk_expression(target)
                 if isinstance(x, Mapping) and x.get("op") in ("primitive", "raw", "level_aggregate", "rolling_median")}
        if len(names) > 1:
            return True
    return False


def representation_matches(representation: str, expression: Any) -> bool:
    """선언한 표현 형태가 식과 실제로 맞는가.

    `PRE_ANCHOR_CHANGE` 라고 써놓고 이전 값이나 사건을 전혀 참조하지 않으면 거짓이다. 선언만 바꾼
    variant 를 걸러내려고 기계적으로 확인한다.

    `COMPOSITE` 은 **여러 관측을 하나의 수량으로 합쳐 한 번만 자른 것** 이다. 조건을
    `all` 로 이어붙인 것이 아니다 — 그렇게 두면 COMPOSITE 이 LEVEL 을 통째로 포함해
    두 이름이 같은 식을 가리킨다. 둘은 실제로 다른 질문이다.

      LEVEL      all[ A > a , B < b ]      둘 다 넘어야 한다
      COMPOSITE  A - B > c                 하나가 크면 다른 하나가 모자라도 된다
    """
    ops = expression_ops(expression)
    composite = _cut_count(expression) == 1 and _merges_features(expression)
    if representation == "LEVEL":
        return not ops & _TEMPORAL_OPS and not composite
    if representation == "PRE_ANCHOR_CHANGE":
        return bool(ops & {"difference", "lag", "value_when"})
    if representation == "PERSISTENCE":
        return "persistence" in ops
    if representation == "SEQUENCE":
        return bool(ops & {"sequence", "sequence_once"})
    if representation == "COMPOSITE":
        return composite
    return False


def condition_problem(name: str) -> str | None:
    """이 feature 를 임계 조건의 직접 대상으로 쓸 수 있는가. 못 쓰면 이유와 대안.

    실측으로 확인한 중복이다 (005930 / 20260316 / 193,602틱):
      queue_imbalance_best 는 book_imbalance 와 Spearman 1.000000
      microprice_dev_bps 는 book_imbalance/2 x spread_bps 와 절대오차 0.000000
    """
    resolved = resolve(str(name))
    if resolved not in FEATURES:
        return None
    policy = feature_use_policy(resolved)
    blocked = set(policy.threshold_kinds) & NON_CONDITION_THRESHOLD_KINDS
    if not blocked:
        return None
    detail = policy.as_agent_dict()
    alternative = detail.get("duplicate_of")
    hint = f" 대신 {alternative} 를 쓴다." if alternative else ""
    return (f"{resolved} 는 임계 조건의 대상이 될 수 없다 ({sorted(blocked)[0]}).{hint} "
            f"규칙: {detail.get('note') or '카탈로그 정책'}. "
            f"다른 식의 재료로는 쓸 수 있다")


def agent_causal_policy() -> WorkflowPolicy:
    """Agent 어휘용 정책. causal feature 를 전부 보여준다.

    조건으로 못 쓰는 것도 어휘에 남긴다 — 숨기면 Agent 가 존재를 모르고, 실측상
    Agent 가 조합을 거의 만들지 못하므로(9개 전략 중 3개만) 숨기는 것이 곧 축을
    없애는 일이 된다. 대신 `threshold_policy` 로 규칙을 알려주고 검증이 확인한다.
    """
    causal = frozenset(name for name, spec in FEATURES.items() if spec.causal)
    return dataclasses.replace(default_policy(),
                               hypothesis_visible=causal, grounding_visible=causal)


# 묶음 카드. Agent 가 feature 76개를 평평한 목록이 아니라 "무엇을 보는 묶음인가" 로 먼저 읽게 한다 (2026-10-26).
# 순서가 곧 프롬프트 순서다. 설명은 관측 대상만 말하고 쓰임새를 권하지 않는다.
FAMILY_CARDS: tuple[tuple[str, str], ...] = (
    ("price_spread", "가격·스프레드 — 어디서 사고팔 수 있고 그 비용이 얼마인가. 호가 가격, 마이크로프라이스, 스프레드, "
                     "실제 체결이 치른 유효 스프레드, 호가 한 칸 크기"),
    ("depth", "깊이·불균형 — 1~10호가에 쌓인 잔량이 어느 쪽에 얼마나, 어떤 모양으로 있는가"),
    ("flow", "주문흐름 — 누가 어느 쪽으로 주문을 내고 체결시키는가. OFI, 체결 방향, 최우선 호가의 신규·취소, "
             "체결 크기, 독성(VPIN), 가격 충격, 마지막 사건 뒤 지난 시간, 체결강도"),
    ("dynamics", "가격 움직임·지표 — 최근 가격이 어떻게 움직였나. 수익률, 이동평균·EMA 차이, VWAP 차이, "
                 "장중 위치, 실현 변동성"),
    ("day_context", "하루 맥락 (한국장) — 오늘 장 안에서 지금이 어떤 자리인가. 시각, 전일 대비 등락률, 갭, "
                    "상·하한가와 정적 변동성완화장치까지 거리, 시가 단일가 비중, 호가 단위 경계"),
    ("market_wide", "시장 전체 — 이 종목 밖에서 무슨 일이 일어나나. 지수 ETF 수익률, 시장 폭, 시장 전체 주문흐름, "
                    "시장 대비 순위. 업종은 원본에 없다"),
)


def agent_vocabulary(
    *,
    profile: ObservationProfile | None = None,
    policy: WorkflowPolicy | None = None,
    capabilities: DataCapabilities | None = None,
    visibility: str = "grounding_visible",
) -> dict[str, Any]:
    """Agent 에게 줄 어휘. 카탈로그 + 관측 profile + 정책의 조합이다.

    손으로 적으면 안 된다. 구 구조에서 두 번 다 손으로 적은 목록에서 사고가 났다 —
    실행되지 않는 이름을 줬고, 인자의 허용값을 틀렸다.

    별칭은 싣지 않는다. 실으면 Agent 가 다시 옛 이름을 만들어낸다 — 별칭은 과거 계약을
    읽을 때만 쓴다. 파이썬 구현·내부 함수명·해시도 싣지 않는다.

    `observed` 는 profile 에서 붙인다. 범위를 모르면 Agent 가 임계를 정의역 밖에 두어
    조건이 항상 참이거나 항상 거짓이 된다 (실측: 비율 feature 에 `>= -15`).
    """
    profile = DEFAULT_PROFILE if profile is None else profile
    policy = policy or default_policy()
    visible = getattr(policy, visibility)
    reasons = ({a.feature: a for a in feature_availability(capabilities)}
               if capabilities is not None else {})
    features = []
    rank = {family: i for i, (family, _) in enumerate(FAMILY_CARDS)}
    for name in sorted(visible, key=lambda n: (rank.get(FEATURES[n].family, len(rank)), n)):
        spec = FEATURES[name]
        stats = profile.stats.get(name) if profile else None
        availability = reasons.get(name)
        features.append({
            "name": spec.name,
            "family": spec.family,
            "definition_id": spec.definition_id,
            **({"definition": normalize_expression(spec.definition)} if spec.definition else {}),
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
            "aliases": list(spec.aliases),
            "threshold_policy": feature_use_policy(name).as_agent_dict(),
            "observed": (None if stats is None else
                         {"min": stats.min, "max": stats.max, "p1": stats.p1, "p99": stats.p99,
                          "observations": stats.observations, "cases": stats.cases}),
            "available": True if availability is None else availability.available,
            "unavailable_reason": None if availability is None else availability.reason,
        })
    for item in features:
        # 문제 없는 feature 에 available/unavailable_reason 을 실으면 프롬프트만 키운다.
        # definition_id 는 어휘 계약이라 남긴다 (test_catalog).
        if item.get("available") is True and item.get("unavailable_reason") is None:
            item.pop("available", None)
            item.pop("unavailable_reason", None)
    return {
        # 내부 해시는 싣지 않는다 — Agent 가 쓸 수 없고, run 출처는 `provenance()`
        # 가 manifest 에 따로 남긴다.
        "schema": "framework_catalog.v3",
        "observation_profile_id": profile.profile_id if profile else None,
        "families": [{"family": family, "observes": text,
                      "scope": sorted({item["scope"] for item in ([{"scope": FEATURES[f["name"]].scope} for f in features
                                                                   if f["family"] == family])}),
                      "features": [f["name"] for f in features if f["family"] == family]}
                     for family, text in FAMILY_CARDS],
        "features": features,
        "raw_fields": {name: {"dimension": t.dimension, "unit": t.unit,
                              "level": [1, 10] if name in ("bid_price", "ask_price", "bid_qty", "ask_qty") else None}
                       for name, t in RAW_FIELD_TYPES.items()},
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
                "`economic_interpretation` 은 해석이지 관측의 정체가 아니다. "
                "가설이 뜻하는 관측량은 `observable_description` 으로 고른다",
            "free_form_python": False,
        },
    }
