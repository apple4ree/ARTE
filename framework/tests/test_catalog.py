"""카탈로그가 지켜야 할 것. 데이터 없이 도는 합성 호가로 검사한다.

여기서 보는 것은 카탈로그의 **계약**이지 어떤 feature 가 좋은가가 아니다.
"""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from framework import catalog
from framework.config import FEE_BPS, QUANTILES
from framework.contract import ExpressionRuntime


LEVELS = 10


@pytest.mark.parametrize("window", [1, 5, 100])
@pytest.mark.parametrize("length", [0, 4, 101, 320])
def test_quantile_grid_matches_sorted_prior_windows(window, length):
    from framework.contract import prior_tick_quantile_grid

    values = np.random.default_rng(1729).integers(-5, 6, size=length).astype(float)
    for index, value in ((15, np.nan), (100, np.inf), (202, -np.inf), (220, -0.0)):
        if index < length:
            values[index] = value
    requests = [(q, method) for q in (0.0, 0.1, 0.101, 0.5, 0.9, 0.999)
                for method in ("lower", "higher")]
    actual = prior_tick_quantile_grid(values, requests, window=window)
    for q, method in requests:
        expected = np.full(length, np.nan)
        rank = int((np.floor if method == "lower" else np.ceil)((window - 1) * q))
        for tick in range(window, length):
            history = values[tick - window:tick]
            if np.isfinite(history).all():
                expected[tick] = np.sort(history)[rank]
        np.testing.assert_array_equal(actual[q, method], expected)
        np.testing.assert_array_equal(values > actual[q, method], values > expected)
        np.testing.assert_array_equal(values < actual[q, method], values < expected)
TICK = 10.0


def arrays(n: int = 400, seed: int = 0, levels: int = LEVELS, trades: bool = True):
    """합성 호가-체결. 실데이터가 없어도 도는 최소 격자."""
    rng = np.random.default_rng(seed)
    walk = np.cumsum(rng.integers(-1, 2, size=n))
    bid1 = 10_000.0 + walk * TICK
    ask1 = bid1 + TICK * rng.integers(1, 3, size=n)
    ladder = TICK * np.arange(levels, dtype=float)[None, :]
    data = {
        "bid_price": bid1[:, None] - ladder,
        "ask_price": ask1[:, None] + ladder,
        "bid_qty": rng.integers(1, 500, size=(n, levels)).astype(float),
        "ask_qty": rng.integers(1, 500, size=(n, levels)).astype(float),
        "local_time": np.arange(n, dtype=np.int64) * 100_000 + 90_000_000_000,
        "time_s": np.arange(n, dtype=float) * 0.1,
    }
    if trades:
        data["buy_volume"] = rng.integers(0, 50, size=n).astype(float)
        data["sell_volume"] = rng.integers(0, 50, size=n).astype(float)
    return data


def book(**kwargs) -> catalog.Book:
    return catalog.Book(arrays(**kwargs))


def same(a: np.ndarray, b: np.ndarray) -> bool:
    """NaN 자리까지 같은가. NaN != NaN 이라 그냥 비교하면 늘 다르다."""
    a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    return a.shape == b.shape and bool(
        np.array_equal(np.isnan(a), np.isnan(b))
        and np.allclose(a[~np.isnan(a)], b[~np.isnan(b)], rtol=0, atol=1e-12))


# ---- 정체 --------------------------------------------------------------------

def test_registry_names_and_aliases_are_unique():
    assert len(catalog.FEATURES) == len(set(catalog.FEATURES))
    assert not set(catalog.ALIASES) & set(catalog.FEATURES)
    ids = [f.definition_id for f in catalog.FEATURES.values()]
    assert len(ids) == len(set(ids))


def test_aliases_resolve_to_canonical_names():
    assert catalog.resolve("bid_queue_depletion_5s_bps") == "bid_best_price_drop_count_50t"
    assert catalog.resolve("ask_queue_arrival_count_5s") == "ask_best_price_drop_count_50t"
    assert catalog.resolve("microprice_velocity_1t") == "microprice_velocity"
    assert catalog.resolve_feature("microprice_velocity_1t_bps").name == "microprice_velocity"


def test_agent_vocabulary_hides_aliases_and_implementation():
    vocabulary = catalog.agent_vocabulary()
    names = {f["name"] for f in vocabulary["features"]}
    assert not names & set(catalog.ALIASES)
    for entry in vocabulary["features"]:
        assert "compute" not in entry
        assert entry["observable_description"]
        assert "definition_id" in entry and "dimension" in entry
        assert entry["threshold_policy"]["allowed"]


def test_audit_reports_no_problems():
    assert catalog.audit()["problems"] == []


# ---- 타입 --------------------------------------------------------------------

def primitive(name: str) -> dict:
    return {"op": "primitive", "primitive_id": name}


def condition(name: str, value: float = 0.0) -> dict:
    return {"op": "compare", "input": primitive(name), "comparator": ">", "value": value}


def test_operator_infers_output_unit():
    zscore = {"op": "rolling_zscore", "input": primitive("mid_price"),
              "window": 50, "min_observations": 20, "time_basis": "tick"}
    assert catalog.infer_expression_type(zscore) == catalog.ZSCORE

    difference = {"op": "difference", "input": primitive("mid_price"),
                  "lag": 1, "time_basis": "tick"}
    assert catalog.infer_expression_type(difference).dimension == "price"

    total = {"op": "rolling_sum", "input": primitive("vol_flow"),
             "window": 10, "time_basis": "tick"}
    assert catalog.infer_expression_type(total).dimension == "quantity"

    assert catalog.infer_expression_type(condition("book_imbalance")) == catalog.BOOLEAN


@pytest.mark.parametrize("value", [0, 1, -2, 0.5])
def test_literal_composes_with_numeric_expressions(value):
    runtime = ExpressionRuntime(arrays())
    literal = {"op": "literal", "value": value}
    assert catalog.infer_expression_type(literal) == catalog.DERIVED_NUMERIC
    np.testing.assert_array_equal(runtime.evaluate(literal), np.full(400, value))
    expression = {"op": "add", "left": primitive("mid_return_5t_bps"), "right": literal}
    np.testing.assert_allclose(runtime.evaluate(expression), runtime.feature("mid_return_5t_bps") + value,
                               equal_nan=True)
    comparison = {"op": "compare", "input": expression, "comparator": ">", "value": 0}
    assert catalog.infer_expression_type(comparison) == catalog.BOOLEAN
    np.testing.assert_array_equal(runtime.evaluate(comparison), runtime.evaluate(expression) > 0)


@pytest.mark.parametrize("value", [True, None, "1", "UNRESOLVED:q", float("nan"), float("inf"), float("-inf")])
def test_literal_rejects_nonfinite_or_nonnumeric_values(value):
    with pytest.raises(catalog.ExpressionError, match="유한한 숫자"):
        catalog.infer_expression_type({"op": "literal", "value": value}, allow_unresolved=True)


@pytest.mark.parametrize("direction,canonical_direction", [("up", "above"), ("down", "below")])
@pytest.mark.parametrize("equality,canonical_equality", [("inclusive", "from_equal"), (True, "from_equal"), (False, "strict")])
def test_crossover_aliases_preserve_boundary_behavior(direction, canonical_direction, equality, canonical_equality):
    data = arrays(n=7)
    data["buy_volume"] = np.array([-1., 0., 1., 0., -1., 1., -1.])
    runtime = ExpressionRuntime(data)
    node = {"op": "crossover", "input": {"op": "raw", "field": "buy_volume"},
            "threshold": 0, "direction": direction, "equality": equality}
    canonical = {**node, "direction": canonical_direction, "equality": canonical_equality}
    assert catalog.normalize_expression(node) == canonical
    assert catalog.infer_expression_type(node) == catalog.EVENT
    expected = ([False, False, True, False, False, True, False] if canonical_equality == "from_equal"
                else [False, False, False, False, False, True, False]) if direction == "up" else (
                [False, False, False, False, True, False, True] if canonical_equality == "from_equal"
                else [False, False, False, False, False, False, True])
    np.testing.assert_array_equal(runtime.evaluate(node), expected)
    np.testing.assert_array_equal(runtime.evaluate(node), runtime.evaluate(canonical))


def test_operators_take_no_free_form_unit():
    for operator in catalog.OPERATORS.values():
        assert "unit" not in operator.required
    with pytest.raises(catalog.ExpressionError):
        catalog.validate_expression({"op": "difference", "input": primitive("mid_price"),
                                     "lag": 1, "unit": "ticks"})


def test_type_mismatch_fails_before_execution():
    with pytest.raises(catalog.ExpressionError):
        catalog.validate_expression({"op": "all", "args": [primitive("mid_price"),
                                                           condition("book_imbalance")]})
    with pytest.raises(catalog.ExpressionError):
        catalog.validate_expression({"op": "sequence", "setup": primitive("mid_price"),
                                     "trigger": primitive("book_imbalance"),
                                     "min_lag": 1, "max_lag": 8, "time_basis": "tick"})
    with pytest.raises(catalog.ExpressionError):
        catalog.validate_expression({"op": "compare", "input": condition("book_imbalance"),
                                     "comparator": ">", "value": 0.5})


def test_unknown_feature_and_operator_fail():
    with pytest.raises(catalog.ExpressionError):
        catalog.validate_expression(primitive("queue_arrival_rate"))
    with pytest.raises(catalog.ExpressionError):
        catalog.validate_expression({"op": "smooth", "input": primitive("mid_price")})


def test_thresholds_and_structural_params_are_separate():
    unresolved = {"op": "compare", "input": primitive("book_imbalance"),
                  "comparator": ">", "value": "UNRESOLVED:pressure"}
    catalog.validate_expression(unresolved, allow_unresolved=True)
    with pytest.raises(catalog.ExpressionError):
        catalog.validate_expression(unresolved)
    with pytest.raises(catalog.ExpressionError):
        catalog.validate_expression(
            {"op": "persistence", "condition": condition("book_imbalance"),
             "window": "UNRESOLVED:window", "min_true": 3, "time_basis": "tick"},
            allow_unresolved=True)


# ---- 데이터 의존 --------------------------------------------------------------

def test_shallow_book_hides_deep_features():
    capabilities = catalog.DataCapabilities.from_arrays(arrays(levels=5))
    available = catalog.available_features(capabilities)
    assert "ofi_depth_5" in available
    assert "ofi_depth_10" not in available
    reason = {a.feature: a for a in catalog.feature_availability(capabilities)}["ofi_depth_10"]
    assert not reason.available and "depth" in reason.reason


def test_missing_trades_are_reported_not_silently_dropped():
    quote_only = book(trades=False)
    reasons = {a.feature: a for a in catalog.feature_availability(quote_only.capabilities)}
    assert not reasons["signed_aggr_flow_20"].available
    assert "buy_volume" in reasons["signed_aggr_flow_20"].reason
    assert "signed_aggr_flow_20" not in catalog.compute_features(catalog.list_features(), quote_only)
    assert "book_imbalance" in catalog.compute_features(catalog.list_features(), quote_only)


# ---- 인과성 ------------------------------------------------------------------

def test_future_ticks_do_not_change_past_values():
    base = arrays(n=400, seed=3)
    tampered = {k: np.array(v, copy=True) for k, v in base.items()}
    cut = 300
    tampered["bid_price"][cut:] += 500.0
    tampered["ask_price"][cut:] += 500.0
    tampered["bid_qty"][cut:] = 1.0
    tampered["ask_qty"][cut:] = 999.0
    tampered["buy_volume"][cut:] = 0.0
    tampered["sell_volume"][cut:] = 1000.0

    before = catalog.compute_features(catalog.list_features(), catalog.Book(base))
    after = catalog.compute_features(catalog.list_features(), catalog.Book(tampered))
    assert set(before) == set(after)
    for name, values in before.items():
        assert same(values[:cut], after[name][:cut]), name


def test_every_agent_visible_feature_is_causal():
    policy = catalog.default_policy()
    exposed = policy.hypothesis_visible | policy.grounding_visible | policy.guard_searchable
    assert all(catalog.FEATURES[name].causal for name in exposed)


# ---- 정의와 구현 --------------------------------------------------------------

def test_definition_matches_optimized_compute():
    data = arrays(n=300, seed=5)
    runtime = ExpressionRuntime(data)
    subject = catalog.Book(data)
    defined = [f for f in catalog.FEATURES.values() if f.definition is not None]
    assert defined, "definition 을 가진 feature 가 하나도 없다"
    for spec in defined:
        assert same(spec.compute(subject), runtime.evaluate(spec.definition)), spec.name
        assert catalog.infer_expression_type(spec.definition) == spec.type_info


# ---- 해시와 정책 --------------------------------------------------------------

@pytest.mark.parametrize('comparator,operation', [('<', np.less), ('<=', np.less_equal),
    ('>', np.greater), ('>=', np.greater_equal), ('==', np.equal)])
@pytest.mark.parametrize('pair', [False, True])
def test_comparison_keeps_nonfinite_and_equality_rules(comparator, operation, pair):
    data = arrays(n=6)
    left = np.array([-np.inf, np.nan, 0., 1., 2., np.inf])
    right = np.array([0., 1., np.inf, 1., np.nan, 2.]) if pair else np.ones(6)
    data['bid_price'][:, 0] = left
    data['ask_price'][:, 0] = right
    expression = {'op': 'raw', 'field': 'bid_price', 'level': 1}
    node = ({'op': 'compare_values', 'left': expression,
             'right': {'op': 'raw', 'field': 'ask_price', 'level': 1}, 'comparator': comparator}
            if pair else {'op': 'compare', 'input': expression, 'value': 1., 'comparator': comparator})
    expected = np.isfinite(left) & operation(left, right)
    if pair:
        expected &= np.isfinite(right)
    assert np.array_equal(ExpressionRuntime(data).evaluate(node), expected)


def test_expression_key_preserves_canonical_hash_and_tracks_mutation():
    from framework.contract import _expression_key
    from framework.config import sha256_json
    node = {'op': 'compare', 'input': primitive('book_imbalance'), 'comparator': '>', 'value': .5}
    for value in [.5, np.float64(.7), np.int64(2), float('nan'), 'UNRESOLVED:임계']:
        node['value'] = value
        assert _expression_key(node) == sha256_json(node)
    data = arrays(n=6)
    runtime = ExpressionRuntime(data)
    node['value'] = -2.
    assert runtime.evaluate(node).all()
    node['value'] = 2.
    assert not runtime.evaluate(node).any()


def test_shared_book_cannot_use_another_inputs_prices():
    data = arrays(n=6)
    shared = catalog.Book(data)
    runtime = ExpressionRuntime(data, book=shared)
    assert runtime.book is shared
    with pytest.raises(ValueError, match='다른 입력'):
        ExpressionRuntime(arrays(n=6, seed=1), book=shared)

def test_catalog_hash_detects_definition_change():
    before = catalog.catalog_hash()
    original = catalog.FEATURES["book_imbalance"]
    catalog.FEATURES["book_imbalance"] = replace(original, lookback=7)
    try:
        assert catalog.catalog_hash() != before
    finally:
        catalog.FEATURES["book_imbalance"] = original
    assert catalog.catalog_hash() == before


def test_policy_is_not_part_of_catalog_hash():
    before = catalog.catalog_hash()
    narrow = replace(catalog.default_policy(), guard_searchable=frozenset({"book_imbalance"}))
    assert catalog.guard_axes(narrow) == ("book_imbalance",)
    assert catalog.policy_hash(narrow) != catalog.policy_hash()
    assert catalog.catalog_hash() == before


def test_guard_axes_follow_feature_use_policy():
    axes = set(catalog.guard_axes())
    assert not axes & {"mid_price", "bid_1", "ask_1", "trade_event_indicator",
                       "spread_bps", "spread_to_round_trip_cost_ratio",
                       "microprice_dev_bps", "queue_imbalance_best"}
    assert "book_imbalance" in axes and "ofi_cks_1" in axes


def test_feature_use_policy_keeps_one_axis_for_l1_imbalance():
    microprice = catalog.feature_use_policy("microprice_dev_bps")
    queue = catalog.feature_use_policy("queue_imbalance_best")
    names = {f["name"] for f in catalog.agent_vocabulary()["features"]}
    assert microprice.duplicate_of == queue.duplicate_of == "book_imbalance"
    assert "book_imbalance" in names
    assert not {"microprice_dev_bps", "queue_imbalance_best"} & names


def test_spread_cost_ratio_uses_the_configured_round_trip_cost():
    subject = book(seed=14)
    values = catalog.compute_features(
        ("spread_bps", "spread_to_round_trip_cost_ratio"), subject)
    assert same(values["spread_to_round_trip_cost_ratio"], values["spread_bps"] / FEE_BPS)


def test_quintile_boundaries_are_available_for_prior_day_guards():
    assert {0.20, 0.40, 0.80} <= set(QUANTILES)


# ---- 관측 profile -------------------------------------------------------------

def measured(seed: int, dataset_hash: str) -> catalog.ObservationProfile:
    return catalog.measure_profile(
        [("A/1", book(seed=seed))],
        profile_id=f"synthetic_{seed}", dataset_hash=dataset_hash,
        market="TEST", date_range=("20260101", "20260101"), symbols=("A",))


def test_same_catalog_different_dataset_changes_only_the_profile():
    first, second = measured(11, "d1"), measured(12, "d2")
    assert first.catalog_hash == second.catalog_hash == catalog.catalog_hash()
    assert catalog.profile_hash(first) != catalog.profile_hash(second)


def test_same_dataset_reproduces_the_same_profile():
    assert catalog.profile_hash(measured(11, "d1")) == catalog.profile_hash(measured(11, "d1"))


def test_profile_carries_statistics_not_definitions():
    profile = measured(11, "d1")
    assert set(profile.stats) <= set(catalog.FEATURES)
    assert all(not hasattr(f, "observed_range") for f in catalog.FEATURES.values())
    stats = profile.stats["book_imbalance"]
    assert stats.min <= stats.p1 <= stats.p99 <= stats.max
    assert stats.observations > 0


def test_structural_arguments_must_be_literal_integers():
    """실행기가 `int(...)` 로 조용히 잘라내기 전에 잡아야 한다."""
    def total(window):
        return {"op": "rolling_sum", "input": primitive("mid_price"),
                "window": window, "time_basis": "tick"}
    catalog.validate_expression(total(10))
    for bad in (2.5, "8", True, None):
        with pytest.raises(catalog.ExpressionError):
            catalog.validate_expression(total(bad))
    with pytest.raises(catalog.ExpressionError):
        catalog.validate_expression(
            {"op": "level_aggregate", "side": "bid", "field": "quantity",
             "levels": [1, 2, 3], "reducer": "sum", "missing_policy": "mask"})
    catalog.validate_expression(
        {"op": "level_aggregate", "side": "bid", "field": "quantity",
         "levels": [1, 5], "reducer": "sum", "missing_policy": "mask"})


def test_every_feature_states_its_invalid_value_policy():
    assert all(f.invalid_policy for f in catalog.FEATURES.values())
    before = catalog.catalog_hash()
    original = catalog.FEATURES["book_imbalance"]
    catalog.FEATURES["book_imbalance"] = replace(original, invalid_policy="0 으로 채운다")
    try:
        assert catalog.catalog_hash() != before   # 결측 정책은 계산 정의의 일부다
    finally:
        catalog.FEATURES["book_imbalance"] = original


def test_legacy_contract_migrates_with_a_record():
    legacy = {"op": "all", "args": [
        {"op": "compare", "input": primitive("ask_queue_arrival_count_5s"),
         "comparator": ">", "value": 3},
        {"op": "compare", "comparator": "<", "value": 0.0, "input":
            {"op": "difference", "input": primitive("microprice_velocity_1t_bps"),
             "lag": 1, "unit": "ticks"}}]}
    migrated, changes = catalog.migrate_expression(legacy)
    catalog.validate_expression(migrated)          # 옮긴 결과는 그대로 실행 가능
    assert {c["legacy"] for c in changes} == {
        "ask_queue_arrival_count_5s", "microprice_velocity_1t_bps", "unit=ticks"}
    text = repr(migrated)
    assert "ask_queue_arrival_count_5s" not in text and "unit" not in text


def test_audit_can_check_definition_against_compute():
    clean = catalog.audit(parity_book=book(seed=9))
    assert clean["definition_parity"] == "checked" and clean["problems"] == []
    original = catalog.FEATURES["book_imbalance_velocity"]
    catalog.FEATURES["book_imbalance_velocity"] = replace(
        original, definition={"op": "difference", "lag": 2, "time_basis": "tick",
                              "input": primitive("book_imbalance")})
    try:
        broken = catalog.audit(parity_book=book(seed=9))
        assert any("definition 과 compute" in p for p in broken["problems"])
    finally:
        catalog.FEATURES["book_imbalance_velocity"] = original


def test_ledger_columns_can_be_traced_to_a_definition():
    ids = catalog.definition_ids(catalog.guard_axes())
    assert set(ids) == set(catalog.guard_axes())
    assert ids["book_imbalance"] == "book_imbalance.v1"


def test_agent_vocabulary_carries_no_internal_hashes():
    v = catalog.agent_vocabulary()
    assert not [k for k in v if "sha" in k]
    assert all(f["invalid_policy"] for f in v["features"])


def test_provenance_names_catalog_profile_and_policy():
    keys = set(catalog.provenance())
    assert keys == {"catalog_sha256", "observation_profile_id",
                    "observation_profile_sha256", "workflow_policy_sha256"}


def test_context_features_are_causal_session_aggregates():
    n = 6
    data = {
        "time_s": catalog.SESSION_OPEN_SECONDS + np.array([0.0, 60.0, 120.0, 180.0, 240.0, 300.0]),
        "bid_price": np.tile([[1000.0, 995.0, 990.0]], (n, 1)),
        "ask_price": np.tile([[1005.0, 1010.0, 1015.0]], (n, 1)),
        "bid_qty": np.ones((n, 3)), "ask_qty": np.ones((n, 3)),
        "buy_volume": np.array([0.0, 10.0, 0.0, 10.0, 10.0, 0.0]),
        "sell_volume": np.zeros(n),
    }
    data["ask_price"][3:] = [1015.0, 1020.0, 1025.0]      # 4번째 틱부터 스프레드가 벌어진다
    book = catalog.Book(data)
    f = catalog.compute_features(["trade_rate_session", "spread_ticks_session_mean",
                                  "mid_range_session_bps", "tick_size_bps",
                                  "spread_ticks", "mid_return_5t_ticks"], book)
    # 분당 체결 틱: 틱 1(1분) 1건 → 1.0, 틱 3(3분) 2건 → 0.667, 틱 4(4분) 3건 → 0.75
    assert f["trade_rate_session"][1] == pytest.approx(1.0)
    assert f["trade_rate_session"][3] == pytest.approx(2 / 3)
    assert f["trade_rate_session"][4] == pytest.approx(0.75)
    # 스프레드 누적 평균은 벌어진 뒤에만 오른다 (앞 틱의 값은 안 바뀐다 = 인과)
    assert f["spread_ticks_session_mean"][2] == pytest.approx(f["spread_ticks_session_mean"][0])
    assert f["spread_ticks_session_mean"][5] == pytest.approx(2.0)     # 1,1,1,3,3,3 칸의 평균
    # 칸 수: 호가 한 칸 5원. 스프레드 5원 → 1칸, 15원 → 3칸. mid 5원 상승 → 1칸
    np.testing.assert_allclose(f["spread_ticks"], [1, 1, 1, 3, 3, 3])
    np.testing.assert_allclose(f["mid_return_5t_ticks"], [0, 0, 0, 1, 1, 1])
    # mid 범위: 앞 3틱은 0, 스프레드가 벌어져 mid 가 오르면 양수
    assert f["mid_range_session_bps"][2] == 0.0 and f["mid_range_session_bps"][3] > 0.0
    # 틱 크기: 호가단 간격 5원 / mid 1002.5
    assert f["tick_size_bps"][0] == pytest.approx(5.0 / 1002.5 * 1e4)


def test_context_features_are_visible_to_the_agent_with_literal_thresholds():
    names = {f["name"]: f for f in catalog.agent_vocabulary()["features"]}
    for name in ("trade_rate_session", "spread_ticks_session_mean", "mid_range_session_bps", "tick_size_bps",
                 "spread_ticks", "mid_return_5t_ticks", "mid_return_20t_ticks"):
        assert name in names
        assert names[name]["threshold_policy"]["allowed"] == ["literal"]
        assert catalog.condition_problem(name) is None
    # bps 판 5·20틱 가격 변화는 재료로만 남고 임계 조건으로는 막힌다
    assert catalog.condition_problem("mid_return_5t_bps") and catalog.condition_problem("mid_return_20t_bps")
    assert len(catalog.list_features()) == 76   # 지표 feature 일곱 (2026-10-23), 묶음 정리와 새 feature 26개 (2026-10-26)
    assert catalog.audit()["problems"] == []


MID = {"op": "primitive", "primitive_id": "mid_price"}


def _uneven(n: int = 600, seed: int = 3):
    """틱 간격이 들쭉날쭉한 하루. clock 창이 tick 창과 달라지게 한다."""
    data = arrays(n=n, seed=seed)
    data["time_s"] = np.cumsum(np.random.default_rng(seed).exponential(0.5, size=n))
    return data


@pytest.mark.parametrize("op", ["rolling_mean", "rolling_std", "rolling_min", "rolling_max", "rolling_sum"])
def test_clock_window_equals_brute_force_and_waits_for_a_full_window(op):
    data = _uneven()
    runtime = ExpressionRuntime(data)
    out = runtime.evaluate({"op": op, "input": MID, "window": 20, "time_basis": "clock"})
    t, x = data["time_s"], runtime.evaluate(MID)
    reduce = {"rolling_mean": np.mean, "rolling_std": lambda v: np.std(v, ddof=1),
              "rolling_min": np.min, "rolling_max": np.max, "rolling_sum": np.sum}[op]
    for i in range(len(t)):
        if t[i] - t[0] < 20:
            assert np.isnan(out[i])
        else:
            assert out[i] == pytest.approx(reduce(x[(t > t[i] - 20) & (t <= t[i])]), rel=1e-12)


@pytest.mark.parametrize("node", [
    {"op": "rolling_mean", "input": MID, "window": 20, "time_basis": "clock"},
    {"op": "rolling_max", "input": MID, "window": 20, "time_basis": "clock"},
    {"op": "rolling_zscore", "input": MID, "window": 20, "min_observations": 5, "time_basis": "clock"},
    {"op": "ema", "input": MID, "window": 10, "time_basis": "clock"},
    {"op": "ema", "input": MID, "window": 10, "time_basis": "tick"},
    {"op": "cumulative", "input": MID, "reducer": "max"},
    {"op": "persistence", "condition": {"op": "compare", "input": MID, "comparator": ">", "value": 10_000.0},
     "window": 20, "min_true": 3, "time_basis": "clock"},
])
def test_new_window_operators_never_read_the_future(node):
    data = _uneven()
    cut = 300
    changed = {k: (v.copy() if isinstance(v, np.ndarray) else v) for k, v in data.items()}
    changed["bid_price"][cut:] += 500.0
    changed["ask_price"][cut:] += 500.0
    before = ExpressionRuntime(data).evaluate(node)
    after = ExpressionRuntime(changed).evaluate(node)
    assert same(before[:cut], after[:cut])
    assert not same(before, after)


def test_tick_ema_matches_pandas_and_waits_for_window_observations():
    data = arrays()
    out = ExpressionRuntime(data).evaluate({"op": "ema", "input": MID, "window": 10, "time_basis": "tick"})
    mid = (data["bid_price"][:, 0] + data["ask_price"][:, 0]) / 2
    expected = pd.Series(mid).ewm(alpha=2 / 11, adjust=False).mean().to_numpy()
    assert np.isnan(out[:9]).all()
    assert np.allclose(out[9:], expected[9:], rtol=0, atol=1e-9)


def test_cumulative_and_positive_part():
    data = arrays(n=5)
    data["buy_volume"] = np.array([1.0, np.nan, 3.0, 2.0, 5.0])
    runtime = ExpressionRuntime(data)
    flow = {"op": "raw", "field": "buy_volume"}
    assert same(runtime.evaluate({"op": "cumulative", "input": flow, "reducer": "sum"}), [1, 1, 4, 6, 11])
    assert same(runtime.evaluate({"op": "cumulative", "input": flow, "reducer": "max"}), [1, 1, 3, 3, 5])
    step = {"op": "difference", "input": flow, "lag": 1, "time_basis": "tick"}
    assert same(runtime.evaluate({"op": "positive_part", "input": step}), [np.nan, np.nan, np.nan, 0, 3])


@pytest.mark.parametrize("given,expected", [([6, 7, 8, 9, 10], [6, 10]), ([1], [1, 1]), ([1, 5], [1, 5]), ([1, 3, 5], [1, 3, 5])])
def test_level_lists_written_out_are_normalized_only_when_contiguous(given, expected):
    node = {"op": "level_aggregate", "side": "bid", "field": "quantity", "levels": given,
            "reducer": "sum", "missing_policy": "zero"}
    assert catalog.normalize_expression(node)["levels"] == expected


# ---- 2026-10-26: 체결 배열·하루 맥락·새 연산자 --------------------------------

def trade_arrays(n: int = 400, seed: int = 0) -> dict:
    """`arrays()` 에 개별 체결(trade_*)과 하루 값(전일 종가·시가·시가 거래량)을 붙인다."""
    rng = np.random.default_rng(seed)
    data = arrays(n=n, seed=seed)
    counts = rng.integers(0, 3, size=n)
    ticks = np.repeat(np.arange(n), counts)
    sides = rng.integers(1, 3, size=len(ticks))
    prior = np.maximum(ticks - 1, 0)
    prices = np.where(sides == 1, data["bid_price"][prior, 0], data["ask_price"][prior, 0])
    volumes = rng.integers(1, 40, size=len(ticks)).astype(float)
    data["trade_offsets"] = np.searchsorted(ticks, np.arange(n + 1), side="left")
    data["trade_prices"], data["trade_volumes"], data["trade_sides"] = prices, volumes, sides
    data["buy_volume"] = np.bincount(ticks, weights=np.where(sides == 2, volumes, 0.0), minlength=n)
    data["sell_volume"] = np.bincount(ticks, weights=np.where(sides == 1, volumes, 0.0), minlength=n)
    data.update(prior_close=9_900.0, open_price=9_950.0, opening_volume=1_000.0)
    return data


def test_new_symbol_features_ignore_future_quotes_and_trades():
    base = trade_arrays(seed=5)
    tampered = {k: np.array(v, copy=True) for k, v in base.items()}
    cut = 300
    first_future_trade = int(base["trade_offsets"][cut])
    tampered["bid_price"][cut:] += 500.0
    tampered["ask_price"][cut:] += 500.0
    tampered["bid_qty"][cut:] = 1.0
    tampered["trade_volumes"][first_future_trade:] = 999.0
    tampered["trade_sides"][first_future_trade:] = 1
    tampered["sell_volume"][cut:] = 1000.0
    tampered["buy_volume"][cut:] = 0.0
    names = [n for n, f in catalog.FEATURES.items() if f.scope == "symbol"]
    before = catalog.compute_features(names, catalog.Book(base))
    after = catalog.compute_features(names, catalog.Book(tampered))
    new = {"effective_spread_20tr_bps", "bid_l1_cancel_share_50t", "ask_l1_net_add_50t", "vpin_50b",
           "trade_size_vs_median_20tr", "large_trade_imbalance_100tr", "day_return_pct", "opening_volume_share"}
    assert new <= set(before)
    for name, values in before.items():
        assert same(values[:cut], after[name][:cut]), name


def test_l1_queue_split_tells_cancels_from_executions():
    from framework.catalog.families.flow import _l1_queue_flows
    n = 4
    data = {"bid_price": np.full((n, 1), 100.0), "ask_price": np.full((n, 1), 101.0),
            "bid_qty": np.array([[10.0], [6.0], [3.0], [8.0]]), "ask_qty": np.full((n, 1), 5.0),
            "time_s": np.arange(n, dtype=float), "local_time": np.arange(n, dtype=np.int64),
            # 1틱째 BID1 100 에 매도 주도 4주. 2틱째는 체결 없이 3주가 빠진다
            "trade_offsets": np.array([0, 0, 1, 1, 1]), "trade_prices": np.array([100.0]),
            "trade_volumes": np.array([4.0]), "trade_sides": np.array([1])}
    add, cancel, executed = _l1_queue_flows(catalog.Book(data), "bid")
    assert executed.tolist() == [0, 4, 0, 0]
    assert cancel.tolist() == [0, 0, 3, 0]
    assert add.tolist() == [0, 0, 0, 5]


def test_day_context_uses_krx_limits_and_tick_bands():
    from framework.catalog.families.day_context import _limit
    assert catalog.krx_tick_size(np.array([1_999, 2_000, 4_999, 5_000, 49_999, 50_000, 500_000])).tolist() == \
        [1, 5, 5, 10, 50, 100, 1_000]
    assert _limit(10_000.0, True) == 13_000.0 and _limit(10_000.0, False) == 7_000.0
    assert _limit(7_770.0, True) == 10_100.0          # 10,101 → 호가 10원 단위로 내림
    data = trade_arrays()
    up = catalog.FEATURES["limit_up_distance_pct"].compute(catalog.Book(data))
    mid = (data["bid_price"][:, 0] + data["ask_price"][:, 0]) / 2
    assert np.allclose(up, (_limit(9_900.0, True) / mid - 1) * 100)


def test_time_since_hysteresis_and_volume_windows():
    from framework.contract import ExpressionRuntime
    n = 6
    data = {"bid_price": np.array([[100.0], [100], [101], [101], [100], [100]]),
            "ask_price": np.array([[101.0], [101], [102], [102], [101], [101]]),
            "bid_qty": np.ones((n, 1)), "ask_qty": np.ones((n, 1)),
            "time_s": np.array([0.0, 1, 3, 6, 10, 15]), "local_time": np.arange(n, dtype=np.int64),
            "buy_volume": np.array([0.0, 10_000, 0, 0, 10_000, 0]), "sell_volume": np.zeros(n)}
    runtime = ExpressionRuntime(data)
    mid = {"op": "primitive", "primitive_id": "mid_price"}
    up = {"op": "compare_values", "left": mid, "right": {"op": "literal", "value": 100.6}, "comparator": ">"}
    down = {"op": "compare_values", "left": mid, "right": {"op": "literal", "value": 100.6}, "comparator": "<"}
    since = runtime.evaluate({"op": "time_since", "condition": up})
    assert np.isnan(since[:2]).all() and since[2:].tolist() == [0.0, 0.0, 4.0, 9.0]
    hold = runtime.evaluate({"op": "hysteresis", "on": up, "off": down})
    assert hold.tolist() == [False, False, True, True, False, False]
    # 거래대금 1백만원 창 = 마지막 체결 틱 하나 (10,000주 × 100.5원 = 1.005백만원). 1백만원이 차기 전은 NaN
    total = np.asarray(runtime.evaluate({"op": "rolling_sum", "input": {"op": "raw", "field": "buy_volume"},
                                         "window": 1, "time_basis": "volume"}))
    assert np.isnan(total[0]) and total[1:].tolist() == [10_000.0] * 5
    catalog.validate_expression({"op": "rolling_mean", "input": mid, "window": 5, "time_basis": "volume"})
    with pytest.raises(catalog.ExpressionError):
        catalog.validate_expression({"op": "ema", "input": mid, "window": 5, "time_basis": "volume"})


def test_time_since_can_be_cut_at_a_plain_number_of_seconds():
    from framework.workflows import free_research as F
    from framework.tests.test_free_research import strategy
    flow = {"op": "compare", "input": {"op": "primitive", "primitive_id": "signed_aggr_flow_20"},
            "comparator": ">", "value": "UNRESOLVED:imbalance_q"}
    raw = {**strategy(), "entry_expression": {"op": "compare", "input": {"op": "time_since", "condition": flow},
                                              "comparator": "<", "value": 30.0}}
    assert not F.validate_strategy(raw)[1]
