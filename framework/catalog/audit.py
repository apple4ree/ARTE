"""해시·출처·감사."""

from __future__ import annotations

import dataclasses
import numbers
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Mapping, Sequence
import numpy as np
from numba import njit
from ..config import FEE_BPS, sha256_json
from .features import ALIASES, FEATURES, FEATURE_THRESHOLD_KINDS, FEATURE_USE_POLICIES, THRESHOLD_EXECUTION_ONLY, THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE, definition_ids, feature_use_policy
from .book import Book
from .profile import DEFAULT_PROFILE, ObservationProfile
from .data import DIMENSIONS, NORMALIZATION_SCOPES, RAW_FIELDS, TIME_BASES, TRADES, VALUE_TYPES
from .operators import ExpressionError, OPERATORS, infer_expression_type
from .vocabulary import WorkflowPolicy, default_policy, guard_axes


# ---- 해시 ---------------------------------------------------------------------

def catalog_hash() -> str:
    """레지스트리 전체의 해시. **계산 정의가 바뀌면 값이 바뀐다.**

    구 해시는 이름·단위·flag 만 담아서 수식이 바뀌어도 같은 값이 나왔다. 여기에는
    의존·depth·시간 의미·정의 AST 까지 넣는다. 정책과 관측 profile 은 넣지 않는다 —
    그것은 카탈로그가 아니다.
    """
    return sha256_json({
        "round_trip_cost_bps": FEE_BPS,
        "features": [[f.name, f.definition_id, f.value_type, f.dimension, f.unit,
                      list(f.dependencies), f.min_book_depth, f.time_basis, f.lookback,
                      f.current_included, f.causal, f.definition, f.invalid_policy]
                     for f in sorted(FEATURES.values(), key=lambda x: x.name)],
        "operators": [[o.op, list(o.required), dict(o.inputs), o.output_doc,
                       {k: list(v) for k, v in o.domains.items()}, list(o.thresholds)]
                      for o in sorted(OPERATORS.values(), key=lambda x: x.op)],
    })[:16]


def policy_hash(policy: WorkflowPolicy | None = None) -> str:
    policy = policy or default_policy()
    return sha256_json({
        "hypothesis_visible": sorted(policy.hypothesis_visible),
        "grounding_visible": sorted(policy.grounding_visible),
        "guard_searchable": sorted(policy.guard_searchable),
        "execution_only": sorted(policy.execution_only),
        "feature_use_policies": {
            name: FEATURE_USE_POLICIES[name].as_agent_dict()
            for name in sorted(FEATURE_USE_POLICIES)
        },
    })[:16]


def profile_hash(profile: ObservationProfile | None = None) -> str:
    profile = DEFAULT_PROFILE if profile is None else profile
    if profile is None:
        return ""
    return sha256_json({
        "profile_id": profile.profile_id,
        "catalog_hash": profile.catalog_hash,
        "dataset_hash": profile.dataset_hash,
        "market": profile.market,
        "date_range": list(profile.date_range),
        "symbols": list(profile.symbols),
        "stats": {name: [s.min, s.max, s.p1, s.p99, s.observations, s.cases]
                  for name, s in sorted(profile.stats.items())},
    })[:16]


def provenance(profile: ObservationProfile | None = None,
               policy: WorkflowPolicy | None = None) -> dict[str, Any]:
    """run 마다 남길 최소 출처. 어떤 어휘·통계·정책으로 실험했는지."""
    profile = DEFAULT_PROFILE if profile is None else profile
    return {
        "catalog_sha256": catalog_hash(),
        "observation_profile_id": profile.profile_id if profile else None,
        "observation_profile_sha256": profile_hash(profile),
        "workflow_policy_sha256": policy_hash(policy),
    }


def _same_values(left: np.ndarray, right: np.ndarray) -> bool:
    """NaN 자리까지 같은가. NaN != NaN 이라 그냥 비교하면 늘 다르다."""
    a = np.asarray(left, dtype=float)
    b = np.asarray(right, dtype=float)
    if a.shape != b.shape:
        return False
    finite = ~np.isnan(a)
    return bool(np.array_equal(np.isnan(a), np.isnan(b))
                and np.allclose(a[finite], b[finite], rtol=0, atol=1e-12))


# ---- 기동 점검 ----------------------------------------------------------------

def audit(profile: ObservationProfile | None = None,
          policy: WorkflowPolicy | None = None,
          parity_book: Book | None = None) -> dict[str, Any]:
    """레지스트리 정합성 점검. 기동 시 한 번 부른다.

    구 구조에서 조용히 어긋나 있던 것을 여기서 눈에 보이게 한다. `problems` 가 비어
    있지 않으면 카탈로그가 깨진 것이다.

    `parity_book` 을 주면 `definition` 이 있는 feature 에 대해 정의와 구현이 같은
    값을 내는지까지 본다. 데이터가 있어야 하는 검사라 기본은 건너뛴다 — 데이터
    없이 도는 검사와 섞으면 기동이 데이터에 묶인다.
    """
    profile = DEFAULT_PROFILE if profile is None else profile
    policy = policy or default_policy()
    problems: list[str] = []

    definition_ids = [f.definition_id for f in FEATURES.values()]
    if len(set(definition_ids)) != len(definition_ids):
        problems.append("definition_id 가 중복됐다")
    for alias, target in ALIASES.items():
        if target not in FEATURES:
            problems.append(f"별칭 {alias} 이 없는 feature {target} 을 가리킨다")

    missing_policies = sorted(set(FEATURES) - set(FEATURE_USE_POLICIES))
    extra_policies = sorted(set(FEATURE_USE_POLICIES) - set(FEATURES))
    if missing_policies:
        problems.append(f"사용 정책이 없는 feature: {missing_policies}")
    if extra_policies:
        problems.append(f"없는 feature의 사용 정책: {extra_policies}")
    for name, use in FEATURE_USE_POLICIES.items():
        unknown_kinds = sorted(set(use.threshold_kinds) - FEATURE_THRESHOLD_KINDS)
        if unknown_kinds:
            problems.append(f"{name}: 모르는 threshold policy {unknown_kinds}")
        if not use.threshold_kinds:
            problems.append(f"{name}: threshold policy가 비었다")
        if (use.automatic_q_search and THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE
                not in use.threshold_kinds):
            problems.append(f"{name}: 자동 q 탐색인데 직전 100 tick q가 허용되지 않았다")

    for name, spec in FEATURES.items():
        unknown = [d for d in spec.dependencies if d not in RAW_FIELDS]
        if unknown:
            problems.append(f"{name}: 모르는 원본 필드 {unknown}")
        if not spec.dependencies:
            problems.append(f"{name}: 원본 의존이 비어 있다")
        if spec.min_book_depth is not None and spec.min_book_depth < 1:
            problems.append(f"{name}: min_book_depth 가 {spec.min_book_depth} 다")
        if spec.value_type not in VALUE_TYPES:
            problems.append(f"{name}: 모르는 value_type {spec.value_type}")
        if spec.dimension not in DIMENSIONS:
            problems.append(f"{name}: 모르는 dimension {spec.dimension}")
        if spec.time_basis not in TIME_BASES:
            problems.append(f"{name}: 모르는 time_basis {spec.time_basis}")
        if spec.normalization_scope not in NORMALIZATION_SCOPES:
            problems.append(f"{name}: 모르는 normalization_scope {spec.normalization_scope}")
        if not spec.observable_description:
            problems.append(f"{name}: observable_description 이 비었다")
        if not spec.invalid_policy:
            problems.append(f"{name}: invalid_policy 가 비었다")
        if spec.definition is not None:
            try:
                info = infer_expression_type(spec.definition)
            except ExpressionError as error:
                problems.append(f"{name}: definition 이 검증을 통과하지 못한다 ({error})")
            else:
                if info != spec.type_info:
                    problems.append(f"{name}: definition 타입 {info} 이 선언 {spec.type_info} 과 다르다")

    for name in sorted(policy.hypothesis_visible | policy.grounding_visible
                       | policy.guard_searchable):
        if name not in FEATURES:
            problems.append(f"정책이 없는 feature {name} 을 노출한다")
        elif not FEATURES[name].causal:
            problems.append(f"{name}: 미래를 보는 feature 가 Agent/search 에 노출됐다")

    for name in sorted(policy.guard_searchable):
        if (name in FEATURES and THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE
                not in feature_use_policy(name).threshold_kinds):
            problems.append(f"{name}: 직전 100 tick q가 허용되지 않았는데 자동 guard 축이다")
    for name in sorted(policy.execution_only):
        if (name in FEATURES and THRESHOLD_EXECUTION_ONLY
                not in feature_use_policy(name).threshold_kinds):
            problems.append(f"{name}: execution_only 정책과 다르다")

    for operator in OPERATORS.values():
        if operator.output is None:
            problems.append(f"연산자 {operator.op}: 출력 타입 규칙이 없다")
        for name in operator.inputs:
            if name not in operator.required:
                problems.append(f"연산자 {operator.op}: 입력 '{name}' 이 required 에 없다")

    parity = "not_checked"
    if parity_book is not None:
        from ..contract import ExpressionRuntime   # 순환 import 를 피해 여기서 부른다
        runtime = ExpressionRuntime(parity_book.data)
        parity = "checked"
        for name, spec in sorted(FEATURES.items()):
            if spec.definition is None:
                continue
            if not _same_values(spec.compute(parity_book), runtime.evaluate(spec.definition)):
                problems.append(f"{name}: definition 과 compute 가 다른 값을 낸다")

    stale_profile = bool(profile) and profile.catalog_hash != catalog_hash()
    if profile:
        for name in profile.stats:
            if name not in FEATURES:
                problems.append(f"profile 에 없는 feature {name} 의 통계가 있다")

    guard = set(guard_axes(policy))
    return {
        "features": len(FEATURES),
        "grounding_visible": len(policy.grounding_visible),
        "guard_axes": len(guard),
        "needs_trades": sorted(n for n, f in FEATURES.items()
                               if set(f.dependencies) & set(TRADES)),
        "grounding_only": sorted(policy.grounding_visible - guard),
        "execution_only": sorted(policy.execution_only),
        "with_definition": sorted(n for n, f in FEATURES.items() if f.definition is not None),
        "aliases": dict(ALIASES),
        "grid_size": len(guard) * 5 * 2,   # 축 x 분위수 x 부등호
        "profile_stale": stale_profile,
        "definition_parity": parity,
        "problems": problems,
        **provenance(profile, policy),
    }
