"""feature 정의(`Feature`)·레지스트리·사용 규칙. 등록은 `families/` 가 한다."""

from __future__ import annotations

import dataclasses
import numbers
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Mapping, Sequence
import numpy as np
from numba import njit
from ..config import FEE_BPS, sha256_json
from .book import Book
from .data import DataCapabilities, TypeInfo


# ---- feature 레지스트리 -------------------------------------------------------

@dataclass(frozen=True)
class Feature:
    """feature 하나. 이 객체가 없으면 그 이름은 어디에서도 쓸 수 없다.

    `compute` 는 빠른 구현이고 `definition` 은 뜻의 정본이다. 둘 다 있으면 같은 값을
    내야 하며 그것을 테스트가 확인한다.
    """

    # 정체
    name: str
    version: int

    # 값의 뜻
    value_type: str
    dimension: str
    unit: str

    # 계산
    compute: Callable[[Book], np.ndarray]
    definition: Mapping[str, Any] | None = None
    # 0 나눗셈·비유한 호가·기록 부족을 무엇으로 내는가. 계산 정의의 일부라
    # 여기가 바뀌면 `version` 을 올린다.
    invalid_policy: str = ""

    # 원본 데이터 요구
    dependencies: tuple[str, ...] = ()
    min_book_depth: int | None = None

    # 시간 의미
    time_basis: str = "tick"
    lookback: int | float = 0
    current_included: bool = True
    causal: bool = True

    # 설명 — 관측 사실과 해석을 섞지 않는다
    observable_description: str = ""
    economic_interpretation: str | None = None

    # 정리
    normalization_scope: str = "global"
    tags: tuple[str, ...] = ()
    aliases: tuple[str, ...] = ()
    # 묶음(`families/` 의 파일 이름)과 범위. symbol = 그 종목 배열만으로 계산, market = 시장 시계열이 필요
    family: str = ""
    scope: str = "symbol"

    @property
    def definition_id(self) -> str:
        """계산 의미의 버전. 수식·윈도우·결측정책이 바뀌면 `version` 을 올린다."""
        return f"{self.name}.v{self.version}"

    @property
    def type_info(self) -> TypeInfo:
        return TypeInfo(self.value_type, self.dimension, self.unit)


FEATURES: dict[str, Feature] = {}
ALIASES: dict[str, str] = {}


def register(feature: Feature, *, family: str = "", use_policy: "FeatureUsePolicy | None" = None) -> Feature:
    """레지스트리에 넣는다. 같은 이름을 두 번 넣으면 예외. 묶음과 사용 규칙도 여기서 같이 넣는다."""
    if family:
        feature = dataclasses.replace(feature, family=family)
    if feature.name in FEATURES or feature.name in ALIASES:
        raise ValueError(f"feature {feature.name} 이 이미 등록돼 있다")
    for alias in feature.aliases:
        if alias in ALIASES or alias in FEATURES:
            raise ValueError(f"별칭 {alias} 이 이미 쓰이고 있다")
        ALIASES[alias] = feature.name
    FEATURES[feature.name] = feature
    if use_policy is not None:
        FEATURE_USE_POLICIES[feature.name] = use_policy
    return feature


def resolve(name: str) -> str:
    """별칭을 정본 이름으로. 모르는 이름이면 그대로 돌려준다 (검증이 잡는다)."""
    return ALIASES.get(name, name)


def get_feature(name: str) -> Feature:
    """정본 이름으로 조회. 별칭은 받지 않는다."""
    return FEATURES[name]


def resolve_feature(name: str) -> Feature:
    """별칭을 포함해 조회."""
    return FEATURES[resolve(str(name))]


def list_features() -> tuple[str, ...]:
    return tuple(sorted(FEATURES))


# ---- feature 사용 정책 ---------------------------------------------------------

# 이름은 실행 명세의 threshold source와 맞춘다. 나머지는 "어떤 조건 형태만 허용하는가"를
# 나타내는 Catalog 정책값이다.
SEARCHABLE = "SEARCHABLE"          # 값이 달라져도 같은 가설이다
THRESHOLD_LITERAL = "literal"
THRESHOLD_PRIOR_VALID_DAY_SYMBOL_QUANTILE = "prior_valid_day_symbol_quantile"
THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE = "rolling_prior_100_ticks_quantile"
THRESHOLD_LITERAL_TIME_RANGE = "literal_time_range"
THRESHOLD_BOOLEAN = "boolean"
THRESHOLD_EXECUTION_ONLY = "execution_only"
THRESHOLD_DERIVED_INPUT_ONLY = "derived_input_only"
THRESHOLD_DERIVED_DUPLICATE = "derived_duplicate"
FEATURE_THRESHOLD_KINDS = frozenset({
    THRESHOLD_LITERAL,
    THRESHOLD_PRIOR_VALID_DAY_SYMBOL_QUANTILE,
    THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
    THRESHOLD_LITERAL_TIME_RANGE,
    THRESHOLD_BOOLEAN,
    THRESHOLD_EXECUTION_ONLY,
    THRESHOLD_DERIVED_INPUT_ONLY,
    THRESHOLD_DERIVED_DUPLICATE,
})


@dataclass(frozen=True)
class FeatureUsePolicy:
    """한 feature를 조건으로 쓰는 방법.

    계산값은 그대로 두고, 같은 의미를 원값·q·rolling z로 중복 탐색하지 않도록
    사용 방법만 제한한다. 현재 framework의 자동 탐색은 종목별 직전 100 tick q만
    구현하므로 OFI·잔량·queue·slope·vol_flow는 그 한 방법으로 고정한다.
    """

    threshold_kinds: tuple[str, ...]
    note: str
    natural_thresholds: tuple[float, ...] = ()
    required_context: tuple[str, ...] = ()
    duplicate_of: str | None = None
    automatic_q_search: bool = False

    def as_agent_dict(self) -> dict[str, Any]:
        # required_context 와 automatic_q_search 는 검사 쪽 내부 정책이라 Agent 에게는 안 보낸다.
        return {
            "allowed": list(self.threshold_kinds),
            "natural_thresholds": list(self.natural_thresholds),
            "duplicate_of": self.duplicate_of,
            "note": self.note,
        }


def _use_policy(*threshold_kinds: str, note: str,
                natural_thresholds: tuple[float, ...] = (),
                required_context: tuple[str, ...] = (),
                duplicate_of: str | None = None,
                automatic_q_search: bool | None = None) -> FeatureUsePolicy:
    if automatic_q_search is None:
        automatic_q_search = (
            THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE in threshold_kinds
            and not required_context)
    return FeatureUsePolicy(
        threshold_kinds=tuple(threshold_kinds), note=note,
        natural_thresholds=natural_thresholds, required_context=required_context,
        duplicate_of=duplicate_of, automatic_q_search=automatic_q_search)


# 사용 규칙은 feature 등록과 같은 자리에서 넣는다 (`register(..., use_policy=...)`). market spec 이 이 dict 를 고친다.
FEATURE_USE_POLICIES: dict[str, FeatureUsePolicy] = {}


def feature_use_policy(name: str) -> FeatureUsePolicy:
    """별칭까지 정본 feature의 사용 정책을 돌려준다."""
    return FEATURE_USE_POLICIES[resolve(str(name))]


def quantile_state_key(feature: str, direction: str) -> tuple[str, str]:
    """단조 중복 feature를 같은 직전 100 tick 분위수 상태로 묶는다."""
    name = resolve(str(feature))
    while FEATURE_USE_POLICIES[name].duplicate_of is not None:
        name = resolve(str(FEATURE_USE_POLICIES[name].duplicate_of))
    return name, str(direction)


# ---- 데이터셋 가용성 -----------------------------------------------------------

@dataclass(frozen=True)
class FeatureAvailability:
    """이 데이터셋에서 계산 가능한가. 불가능하면 왜 그런가.

    조용히 빼면 Agent 는 자기가 쓴 어휘가 왜 사라졌는지 알 수 없다.
    """

    feature: str
    available: bool
    reason: str | None = None


def feature_availability(capabilities: DataCapabilities) -> tuple[FeatureAvailability, ...]:
    """모든 feature 의 가용성과 이유."""
    out: list[FeatureAvailability] = []
    for name in sorted(FEATURES):
        spec = FEATURES[name]
        missing = tuple(d for d in spec.dependencies if d not in capabilities.fields)
        if missing:
            out.append(FeatureAvailability(name, False, "원본 필드 없음: " + ", ".join(missing)))
        elif spec.min_book_depth and capabilities.book_depth < spec.min_book_depth:
            out.append(FeatureAvailability(
                name, False,
                f"호가 depth {spec.min_book_depth} 필요, 데이터는 {capabilities.book_depth}"))
        else:
            out.append(FeatureAvailability(name, True))
    return tuple(out)


def available_features(capabilities: DataCapabilities) -> tuple[str, ...]:
    """이 데이터셋에서 실제로 계산되는 feature 이름."""
    return tuple(a.feature for a in feature_availability(capabilities) if a.available)


def compute_features(names: Iterable[str], book: Book) -> dict[str, np.ndarray]:
    """요청한 feature 를 계산한다. 이 데이터셋에서 못 만드는 것은 뺀다.

    0 으로 채우지 않는다 — 0 은 "매도 압력이 없었다" 는 관측을 지어내는 것이다.
    무엇이 왜 빠졌는지는 `feature_availability()` 로 본다.
    """
    usable = set(available_features(book.capabilities))
    out: dict[str, np.ndarray] = {}
    for raw in names:
        name = resolve(str(raw))
        if name not in FEATURES:
            raise KeyError(f"레지스트리에 없는 feature: {raw}")
        if name not in usable:
            continue
        out[name] = np.asarray(FEATURES[name].compute(book), dtype=float)
    return out


def definition_ids(names: Iterable[str] | None = None) -> dict[str, str]:
    """이름 -> definition_id. 원장 컬럼을 계산 정의에 잇는 고리다.

    원장 한 행의 `book_imbalance` 값이 **어느 정의로 계산된 값인지** 를 나중에
    말할 수 있어야 가설 → feature → 시장 증거 → 판단이 이어진다.
    """
    return {resolve(str(n)): FEATURES[resolve(str(n))].definition_id
            for n in (list_features() if names is None else names)}
