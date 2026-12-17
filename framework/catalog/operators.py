"""표현식 연산자·타입 추론·정규화·검사."""

from __future__ import annotations

import dataclasses
import numbers
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Mapping, Sequence
import numpy as np
from numba import njit
from ..config import FEE_BPS, sha256_json
from .features import ALIASES, FEATURES, resolve
from .data import BOOLEAN, DERIVED_NUMERIC, EVENT, RAW_FIELD_TYPES, TypeInfo, ZSCORE, _is_boolean, _is_integer, _is_numeric


# ---- 연산자 -------------------------------------------------------------------

@dataclass(frozen=True)
class Operator:
    """표현식 트리에 쓸 수 있는 연산자.

    `inputs` 가 어느 인자가 하위 표현식이고 무슨 타입이어야 하는지를 정한다.
    `output` 은 입력 타입에서 출력 타입을 만든다 — Agent 가 단위를 적지 않는다.
    """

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
    if denominator.dimension == "dimensionless" and numerator.dimension != "dimensionless":
        return numerator
    if numerator.dimension == "price_times_quantity" and denominator.dimension in ("price", "quantity"):
        return RAW_FIELD_TYPES["bid_price" if denominator.dimension == "quantity" else "bid_qty"]
    if numerator.dimension == denominator.dimension:
        return TypeInfo("numeric", "dimensionless", "ratio")
    return TypeInfo("numeric", f"{numerator.dimension}_per_{denominator.dimension}",
                    f"{numerator.unit}/{denominator.unit}")


def _product_type(kids: Mapping[str, TypeInfo], node: Mapping[str, Any]) -> TypeInfo:
    left, right = kids["left"], kids["right"]
    if left.dimension == "dimensionless":
        return right
    if right.dimension == "dimensionless":
        return left
    if {left.dimension, right.dimension} == {"price", "return"}:
        return left if left.dimension == "price" else right
    if {left.dimension, right.dimension} == {"price", "quantity"}:
        return TypeInfo("numeric", "price_times_quantity", f"{RAW_FIELD_TYPES['bid_price'].unit}×quantity")
    if left == right:
        return TypeInfo("numeric", left.dimension + "_squared", left.unit + "²")
    return DERIVED_NUMERIC


def _compatible(kids: Mapping[str, TypeInfo], node: Mapping[str, Any]) -> TypeInfo:
    left, right = kids["left"], kids["right"]
    if node["left"]["op"] == "literal":
        return right
    if node["right"]["op"] == "literal":
        return left
    if left.dimension != right.dimension:
        raise ValueError(f"차원이 다른 값이다: {left.dimension}, {right.dimension}")
    if left.dimension in {"price", "return", "count"} and left.unit != right.unit:
        raise ValueError(f"단위가 다른 값이다: {left.unit}, {right.unit}")
    return left


def _sqrt_type(kids: Mapping[str, TypeInfo], node: Mapping[str, Any]) -> TypeInfo:
    arg = kids["input"]
    if arg.dimension.endswith("_squared"):
        return TypeInfo("numeric", arg.dimension.removesuffix("_squared"), arg.unit.removesuffix("²"))
    if arg.dimension == "dimensionless":
        return DERIVED_NUMERIC
    return TypeInfo("numeric", f"sqrt_{arg.dimension}", f"√({arg.unit})")


def _raw_type(kids: Mapping[str, TypeInfo], node: Mapping[str, Any]) -> TypeInfo:
    field = str(node.get("field") or "")
    if field not in RAW_FIELD_TYPES:
        raise ValueError(f"raw field가 없다: {field!r}")
    if field in {"bid_price", "ask_price", "bid_qty", "ask_qty"}:
        level = node.get("level")
        if not _is_integer(level) or not 1 <= int(level) <= 10:
            raise ValueError("호가 raw field의 level은 1..10 정수여야 한다")
    elif "level" in node:
        raise ValueError(f"{field}에는 level을 붙이지 않는다")
    return RAW_FIELD_TYPES[field]


def _literal_type(kids: Mapping[str, TypeInfo], node: Mapping[str, Any]) -> TypeInfo:
    value = node["value"]
    if isinstance(value, bool) or not isinstance(value, numbers.Real) or not np.isfinite(float(value)):
        raise ValueError("literal.value는 유한한 숫자여야 한다")
    return DERIVED_NUMERIC


# volume (2026-10-26): window 는 거래대금(백만원)이다. 구간은 지금까지 체결된 대금의 마지막 window 백만원 —
# 거래가 몰리면 짧아지고 한산하면 길어지는 "거래량 시계". 체결이 없는 데이터에서는 계산하지 않는다.
_VOLUME_WINDOW_DOC = " volume 이면 window 는 거래대금(백만원)이고 구간은 최근 그만큼 체결된 틱들이다."
_CLOCK_WINDOW_DOC = (" clock 이면 window 는 초이고 구간은 (t−window, t] 다. 장 시작 뒤 window 초가 "
                     "지나야 값이 나온다. tick 창은 종목마다 다른 시간이 된다 (100틱 = 1분~36분)")

OPERATORS: dict[str, Operator] = {op.op: op for op in (
    Operator("literal", ("value",), output=_literal_type,
             output_doc="numeric / dimensionless",
             doc="모든 tick에 같은 유한한 숫자 상수. 예: {op: literal, value: 1}. 임계 파라미터가 아니다"),
    Operator("primitive", ("primitive_id",),
             output=lambda kids, node: FEATURES[resolve(str(node["primitive_id"]))].type_info,
             output_doc="그 feature 의 타입", doc="feature 값 하나"),
    Operator("raw", ("field",), output=_raw_type,
             output_doc="원본 field 타입", doc="현재 tick의 raw 호가·체결 입력"),
    Operator("compare", ("input", "comparator", "value"),
             inputs={"input": "numeric"},
             output=lambda kids, node: BOOLEAN,
             domains={"comparator": ("<", "<=", "==", ">", ">=")},
             thresholds=("value",),
             output_doc="boolean",
             doc="값을 임계와 비교해 bool 로. `value` 만이 임계다"),
    Operator("compare_values", ("left", "right", "comparator"),
             inputs={"left": "numeric", "right": "numeric"},
             output=lambda kids, node: BOOLEAN,
             domains={"comparator": ("<", "<=", "==", ">", ">=")},
             output_doc="boolean", doc="두 인과적 표현식 값을 직접 비교"),
    Operator("all", ("args",), inputs={"args": "boolean_list"},
             output=lambda kids, node: BOOLEAN, output_doc="boolean", doc="전부 참"),
    Operator("any", ("args",), inputs={"args": "boolean_list"},
             output=lambda kids, node: BOOLEAN, output_doc="boolean", doc="하나라도 참"),
    Operator("ratio", ("numerator", "denominator", "zero_policy"),
             inputs={"numerator": "numeric", "denominator": "numeric"},
             output=_ratio_type,
             domains={"zero_policy": ("nan", "reject", "zero")},
             output_doc="차원이 같으면 dimensionless, 다르면 a_per_b", doc="나눗셈"),
    Operator("add", ("left", "right"), inputs={"left": "numeric", "right": "numeric"},
             output=_compatible, output_doc="numeric", doc="덧셈"),
    Operator("subtract", ("left", "right"),
             inputs={"left": "numeric", "right": "numeric"},
             output=_compatible, output_doc="numeric", doc="뺄셈"),
    Operator("multiply", ("left", "right"),
             inputs={"left": "numeric", "right": "numeric"},
             output=_product_type, output_doc="스칼라 배율은 차원 유지, 가격×수량은 거래대금", doc="곱셈"),
    Operator("divide", ("left", "right"),
             inputs={"left": "numeric", "right": "numeric"},
             output=lambda kids, node: _ratio_type({"numerator": kids["left"], "denominator": kids["right"]}, node),
             output_doc="같은 차원은 비율, 스칼라로 나누면 차원 유지", doc="안전 나눗셈"),
    Operator("absolute", ("input",), inputs={"input": "numeric"},
             output=lambda kids, node: kids["input"], output_doc="numeric", doc="절댓값"),
    Operator("negate", ("input",), inputs={"input": "numeric"},
             output=lambda kids, node: kids["input"], output_doc="numeric", doc="부호 반전"),
    Operator("log1p", ("input",), inputs={"input": "numeric"},
             output=lambda kids, node: DERIVED_NUMERIC, output_doc="numeric", doc="log(1+x)"),
    Operator("sqrt", ("input",), inputs={"input": "numeric"}, output=_sqrt_type,
             output_doc="제곱한 입력은 원래 차원", doc="제곱근. 음수와 비유한 값은 결측"),
    Operator("where", ("condition", "left", "right"),
             inputs={"condition": "boolean", "left": "numeric", "right": "numeric"},
             output=_compatible, output_doc="같은 차원의 두 값 중 하나",
             doc="조건이 참이면 left, 거짓이면 right. 두 식 모두 평가한다"),
    Operator("lag", ("input", "lag", "time_basis"), inputs={"input": "numeric"},
             output=lambda kids, node: kids["input"], domains={"time_basis": ("tick", "clock")},
             temporal=True, output_doc="입력과 같은 차원",
             doc="양수 N틱 전 값 또는 N초 전까지의 마지막 값. 과거가 부족하면 결측"),
    Operator("value_when", ("condition", "input"),
             inputs={"condition": "boolean", "input": "numeric"},
             output=lambda kids, node: kids["input"], temporal=True, output_doc="입력과 같은 차원",
             doc="현재까지 조건이 참이었던 마지막 틱의 입력값. 첫 사건 전은 결측"),
    Operator("rolling_median", ("field", "window", "time_basis"),
             domains={"field": ("trade_prices", "trade_volumes"), "time_basis": ("trade",)},
             output=lambda kids, node: RAW_FIELD_TYPES["bid_price" if node["field"] == "trade_prices" else "bid_qty"],
             temporal=True, output_doc="체결가 또는 체결 수량",
             doc="현재 틱까지 최근 window건의 개별 체결 중앙값. min_observations 기본값은 window, 개별 체결 배열 필요"),
    Operator("difference", ("input", "lag", "time_basis"),
             inputs={"input": "numeric"},
             output=lambda kids, node: kids["input"],
             domains={"time_basis": ("tick", "clock")},
             temporal=True, output_doc="입력과 같은 차원", doc="`lag` 만큼 전과의 차"),
    Operator("rolling_zscore", ("input", "window", "min_observations", "time_basis"),
             inputs={"input": "numeric"},
             output=lambda kids, node: ZSCORE,
             domains={"time_basis": ("tick", "clock", "volume")},
             temporal=True, output_doc="dimensionless (sigma)",
             doc="인과적 z-score. 구 `zscore(x, n)` feature 3개를 대체한다." + _CLOCK_WINDOW_DOC),
    Operator("rolling_sum", ("input", "window", "time_basis"),
             inputs={"input": "numeric"},
             output=lambda kids, node: kids["input"],
             domains={"time_basis": ("tick", "clock", "volume")},
             temporal=True, output_doc="입력과 같은 차원", doc="구간 합." + _CLOCK_WINDOW_DOC),
    Operator("rolling_mean", ("input", "window", "time_basis"),
             inputs={"input": "numeric"}, output=lambda kids, node: kids["input"],
             domains={"time_basis": ("tick", "clock", "volume")}, temporal=True,
             output_doc="입력과 같은 차원", doc="인과적 구간 평균 (단순 이동평균)." + _CLOCK_WINDOW_DOC),
    Operator("rolling_std", ("input", "window", "time_basis"),
             inputs={"input": "numeric"}, output=lambda kids, node: kids["input"],
             domains={"time_basis": ("tick", "clock", "volume")}, temporal=True,
             output_doc="입력과 같은 차원", doc="인과적 구간 표준편차." + _CLOCK_WINDOW_DOC),
    Operator("rolling_min", ("input", "window", "time_basis"),
             inputs={"input": "numeric"}, output=lambda kids, node: kids["input"],
             domains={"time_basis": ("tick", "clock", "volume")}, temporal=True,
             output_doc="입력과 같은 차원", doc="인과적 구간 최솟값." + _CLOCK_WINDOW_DOC),
    Operator("rolling_max", ("input", "window", "time_basis"),
             inputs={"input": "numeric"}, output=lambda kids, node: kids["input"],
             domains={"time_basis": ("tick", "clock", "volume")}, temporal=True,
             output_doc="입력과 같은 차원", doc="인과적 구간 최댓값." + _CLOCK_WINDOW_DOC),
    Operator("ema", ("input", "window", "time_basis"),
             inputs={"input": "numeric"}, output=lambda kids, node: kids["input"],
             domains={"time_basis": ("tick", "clock")}, temporal=True,
             output_doc="입력과 같은 차원",
             doc="지수 이동평균. tick 이면 α=2/(window+1), clock 이면 시간 상수 window 초. "
                 "tick 은 관측 window 개, clock 은 장 시작 뒤 window 초가 지나야 값이 나온다"),
    Operator("cumulative", ("input", "reducer"),
             inputs={"input": "numeric"}, output=lambda kids, node: kids["input"],
             domains={"reducer": ("sum", "max", "min")}, temporal=True,
             output_doc="입력과 같은 차원",
             doc="장 시작(그 종목-일 첫 틱)부터 지금까지의 합·최댓값·최솟값. 비유한 값은 건너뛴다"),
    Operator("positive_part", ("input",), inputs={"input": "numeric"},
             output=lambda kids, node: kids["input"], output_doc="입력과 같은 차원",
             doc="max(x, 0). 0 아래는 0 으로. 하락분만 남기려면 negate 를 먼저 씌운다"),
    Operator("crossover", ("input", "threshold", "direction", "equality"),
             inputs={"input": "numeric"},
             output=lambda kids, node: EVENT,
             domains={"direction": ("above", "below"),
                      "equality": ("from_equal", "strict")},
             thresholds=("threshold",),
             temporal=True, output_doc="event (그 틱에만 참)",
             doc="임계를 넘는 순간. up/down은 above/below 별칭. inclusive 또는 true는 from_equal, "
                 "false는 strict. from_equal은 이전 값의 경계 일치만 허용하며 현재 값은 반드시 넘어야 한다"),
    Operator("persistence", ("condition", "window", "min_true", "time_basis"),
             inputs={"condition": "boolean"},
             output=lambda kids, node: BOOLEAN,
             domains={"time_basis": ("tick", "clock", "volume")},
             temporal=True, output_doc="boolean",
             doc="구간 안에서 조건이 몇 번 이상 참." + _CLOCK_WINDOW_DOC),
    Operator("sequence", ("setup", "trigger", "min_lag", "max_lag", "time_basis"),
             inputs={"setup": "boolean", "trigger": "boolean"},
             output=lambda kids, node: EVENT,
             domains={"time_basis": ("tick", "clock")},
             temporal=True, output_doc="event (그 틱에만 참)",
             doc="A 다음 B 가 그 간격 안에"),
    Operator("sequence_once", ("setup", "trigger", "min_lag", "max_lag", "time_basis"),
             inputs={"setup": "boolean", "trigger": "boolean"},
             output=lambda kids, node: EVENT,
             domains={"time_basis": ("tick", "clock")},
             temporal=True, output_doc="event (그 틱에만 참)",
             doc="한 setup 연속 구간에서 A 다음 B 를 한 번만"),
    Operator("time_since", ("condition",),
             inputs={"condition": "boolean"},
             output=lambda kids, node: TypeInfo("numeric", "count", "seconds"),
             temporal=True, output_doc="초 (조건이 지금 참이면 0, 아직 한 번도 참이 아니었으면 NaN)",
             doc="조건이 마지막으로 참이었던 뒤 지난 초. 사건 기준 시간 (예: 마지막 체결 뒤, 매수호가가 마지막으로 내려간 뒤)"),
    Operator("hysteresis", ("on", "off"),
             inputs={"on": "boolean", "off": "boolean"},
             output=lambda kids, node: BOOLEAN,
             temporal=True, output_doc="boolean",
             doc="on 이 참이 되면 켜지고 off 가 참이 될 때까지 켜져 있다. 같은 틱에 둘 다 참이면 꺼진다"),
    Operator("level_aggregate", ("side", "field", "levels", "reducer", "missing_policy"),
             output=lambda kids, node: (TypeInfo("numeric", "price", "KRW")
                                        if str(node["field"]) == "price"
                                        else TypeInfo("numeric", "quantity", "quantity")),
             domains={"side": ("ask", "bid", "both"), "field": ("price", "quantity"),
                      "reducer": ("first", "last", "mean", "sum"),
                      "missing_policy": ("mask", "reject", "zero")},
             output_doc="field 가 price 면 price, quantity 면 quantity",
             doc="여러 호가 레벨을 하나로"),
)}

# 임계가 아니라 구조를 정하는 정수. 분위수로 채울 수 없다 —
# "몇 틱" 에 대한 분포는 존재하지 않는다. 어느 것이 search 대상인지는 카탈로그가
# 정하지 않는다 — 그것은 Grounded Specification 의 몫이다.
STRUCTURAL_PARAMS = frozenset({
    "window", "min_observations", "lag", "min_lag", "max_lag", "min_true", "levels", "ddof",
})

UNRESOLVED_PREFIX = "UNRESOLVED:"


class ExpressionError(ValueError):
    """표현식이 실행 전 검사를 통과하지 못했다. 모든 이유를 한 번에 담는다."""


def normalize_crossover(node: Mapping[str, Any]) -> dict[str, Any]:
    """inclusive/true는 이전 값의 경계 일치를 허용한다. 현재 값은 반드시 넘어야 한다."""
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


def _normalize_levels(node: Mapping[str, Any]) -> Mapping[str, Any]:
    """`levels` 를 레벨 전부로 적은 것(`[6,7,8,9,10]`, `[1]`)을 정본 `[처음, 끝]` 으로.

    생성 Agent 가 자주 이렇게 쓴다 (10-23 생성 시험: 탈락 9개 중 7개). 이어진 정수일 때만
    바꾼다 — 뜻이 같다. 띄엄띄엄한 목록은 그대로 두어 검사가 거절하게 한다.
    """
    levels = node.get("levels")
    if (isinstance(levels, list) and len(levels) != 2 and levels
            and all(_is_integer(v) for v in levels)
            and [int(v) for v in levels] == list(range(int(levels[0]), int(levels[0]) + len(levels)))):
        return {**node, "levels": [int(levels[0]), int(levels[-1])]}
    return node


def normalize_expression(expression: Any) -> Any:
    """입력 별칭을 저장·실행에 쓰는 기존 표기로 통일한다."""
    if isinstance(expression, Mapping):
        node = normalize_crossover(expression) if expression.get("op") == "crossover" else expression
        if node.get("op") == "level_aggregate":
            node = _normalize_levels(node)
        return {k: normalize_expression(v) for k, v in node.items()}
    if isinstance(expression, list):
        return [normalize_expression(v) for v in expression]
    return expression


def validate_expression(expression: Mapping[str, Any], *, allow_unresolved: bool = False) -> None:
    """표현식 트리를 실행 전에 검사한다. 통과하지 못하면 예외.

    문법·허용값뿐 아니라 타입도 본다. `all(mid_price, ...)` 처럼 뜻이 안 되는 것은
    데이터를 읽기 전에 결정적으로 실패한다.

    통과 못 할 이유를 전부 모아 한 번에 보고한다. 하나씩 던지면 Agent 가 왕복만 한다.
    """
    infer_expression_type(expression, allow_unresolved=allow_unresolved)


def infer_expression_type(expression: Mapping[str, Any], *,
                          allow_unresolved: bool = False) -> TypeInfo:
    """표현식이 내는 값의 타입. 검사에 실패하면 `ExpressionError`."""
    problems: list[str] = []
    info = _infer(expression, "$", problems, allow_unresolved)
    if problems:
        raise ExpressionError("표현식 검증 실패 " + str(len(problems)) + "건:\n  - "
                              + "\n  - ".join(problems))
    assert info is not None   # problems 가 비었으면 타입이 나온다
    return info


def _threshold_problem(value: Any, path: str, allow_unresolved: bool) -> str | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return f"{path}: 임계는 숫자이거나 '{UNRESOLVED_PREFIX}<이름>' 이어야 한다"
    if isinstance(value, str):
        if not value.startswith(UNRESOLVED_PREFIX):
            return f"{path}: 임계는 숫자이거나 '{UNRESOLVED_PREFIX}<이름>' 이어야 한다"
        if not allow_unresolved:
            return f"{path}: 임계가 아직 {value} 이다"
    return None


def _infer(node: Any, path: str, problems: list[str], allow_unresolved: bool) -> TypeInfo | None:
    if not isinstance(node, Mapping):
        problems.append(f"{path}: 표현식 노드가 아니다 ({type(node).__name__})")
        return None
    op = node.get("op")
    if op == "crossover":
        node = normalize_crossover(node)
    if op is None:
        problems.append(f"{path}: 'op' 가 없다")
        return None
    operator = OPERATORS.get(str(op))
    if operator is None:
        problems.append(f"{path}: 모르는 연산자 '{op}'. 쓸 수 있는 것 {sorted(OPERATORS)}")
        return None

    ok = True
    for name in operator.required:
        if name not in node:
            problems.append(f"{path}: '{op}' 에 필수 인자 '{name}' 이 없다")
            ok = False
    for name, allowed in operator.domains.items():
        if name in node and node[name] not in allowed:
            problems.append(f"{path}.{name}: '{node[name]}' 는 허용값이 아니다. {list(allowed)}")
            ok = False
    for name in STRUCTURAL_PARAMS:
        if name not in node:
            continue
        value = node[name]
        if isinstance(value, str) and value.startswith(UNRESOLVED_PREFIX):
            problems.append(
                f"{path}.{name}: 구조 정수를 UNRESOLVED 로 뒀다. 분위수가 채울 수 없다")
            ok = False
        elif name == "levels":
            if (not isinstance(value, (list, tuple)) or len(value) != 2
                    or not all(_is_integer(v) for v in value)):
                problems.append(f"{path}.levels: 정수 두 개의 목록이어야 한다 ({value!r})")
                ok = False
            elif not 1 <= value[0] <= value[1] <= 10:
                problems.append(f"{path}.levels: 1 <= 시작 <= 끝 <= 10 이어야 한다")
                ok = False
        elif (name in {"lag", "min_lag", "max_lag"}
              and str(node.get("time_basis")) == "clock"):
            if (isinstance(value, bool) or not isinstance(value, numbers.Real)
                    or not np.isfinite(float(value))):
                problems.append(f"{path}.{name}: clock 간격은 유한한 숫자여야 한다 ({value!r})")
                ok = False
        elif not _is_integer(value):
            # 실행기가 `int(...)` 로 조용히 잘라내면 계약이 뜻과 다르게 돈다.
            problems.append(f"{path}.{name}: 구조 인자는 정수여야 한다 ({value!r})")
            ok = False
    if ok and op in ("lag", "difference") and node["lag"] <= 0:
        problems.append(f"{path}.lag: 과거 간격은 0보다 커야 한다")
        ok = False
    if ok and op == "rolling_median" and not 1 <= node.get("min_observations", node["window"]) <= node["window"]:
        problems.append(f"{path}: 1 <= min_observations <= window 여야 한다")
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
            problems.append(f"{path}: 레지스트리에 없는 feature '{node.get('primitive_id')}'")
            return None

    kids: dict[str, TypeInfo] = {}
    for name, want in operator.inputs.items():
        if name not in node:
            ok = False
            continue
        if want == "boolean_list":
            items = node[name]
            if not isinstance(items, list) or not items:
                problems.append(f"{path}.{name}: bool 표현식 목록이어야 한다")
                ok = False
                continue
            for index, item in enumerate(items):
                info = _infer(item, f"{path}.{name}[{index}]", problems, allow_unresolved)
                if info is None:
                    ok = False
                elif not _is_boolean(info):
                    problems.append(f"{path}.{name}[{index}]: bool 이 필요한데 "
                                    f"{info.value_type}/{info.dimension} 이다")
                    ok = False
            continue
        info = _infer(node[name], f"{path}.{name}", problems, allow_unresolved)
        if info is None:
            ok = False
        elif want == "numeric" and not _is_numeric(info):
            problems.append(f"{path}.{name}: 수치가 필요한데 "
                            f"{info.value_type}/{info.dimension} 이다")
            ok = False
        elif want == "boolean" and not _is_boolean(info):
            problems.append(f"{path}.{name}: bool 이 필요한데 "
                            f"{info.value_type}/{info.dimension} 이다")
            ok = False
        else:
            kids[name] = info

    if not ok or operator.output is None:
        return None
    try:
        if op == "compare_values":
            _compatible(kids, node)
        return operator.output(kids, node)
    except Exception as error:                          # pragma: no cover - 방어
        problems.append(f"{path}: 출력 타입을 정할 수 없다 ({error})")
        return None


# ---- 구 계약 읽기 --------------------------------------------------------------

# 구 계약이 쓰던 시간 인자. `unit` 은 출력 단위가 아니라 시간 기준이었다.
LEGACY_TIME_UNITS = {"ticks": "tick", "tick": "tick", "seconds": "clock", "sec": "clock",
                     "s": "clock", "clock": "clock"}


def migrate_expression(expression: Any) -> tuple[Any, list[dict[str, str]]]:
    """구 계약을 정본 어휘로 옮긴다. **무엇을 바꿨는지 함께 돌려준다.**

    `resolve()` 는 조용히 바꾼다 — 실행 경로라 그래야 한다. 하지만 과거 계약을 읽어
    다시 저장할 때 조용히 바꾸면, 그 계약이 원래 무엇이라고 쓰여 있었는지가 사라진다.
    돌려받은 기록은 run metadata 나 migration log 에 남긴다.

    새 계약에는 구 이름을 쓰지 않는다 — 옮긴 결과만 저장한다.
    """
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
