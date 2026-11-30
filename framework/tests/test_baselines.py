"""비교군 진입 조건이 두 시장 모두에서 실제로 실행 가능한지 본다.

비교군은 실험 직전에야 처음 돌리게 되는 코드다. 그때 카탈로그 규칙에 걸려 전부 거절되면
비교표가 통째로 비게 된다 (실측: 한국 카탈로그 규칙 때문에 처음 작성한 8개 중 2개가 거절됐다).
"""
from __future__ import annotations

import json
import subprocess
import sys

import pytest

from framework import baselines
from framework.config import REPO
from framework.workflows import free_research as F


def test_every_baseline_is_executable_under_the_default_catalog():
    problems = {}
    for strategy in baselines.strategies():
        candidate, issues = F.validate_strategy(strategy, require_path_prediction=False)
        if candidate is None:
            problems[strategy["strategy_id"]] = issues
    assert not problems, problems


def test_every_baseline_is_executable_under_a_market_spec(tmp_path):
    """시장 spec 을 갈아끼워도 같은 비교군이 돌아야 한다. 안 그러면 시장 간 비교가 깨진다."""
    spec = REPO / "framework/Experiments/databento_us_split_20260918/us_market.json"
    if not spec.is_file():
        pytest.skip("US 시장 spec 이 없다")
    code = (
        "import json;"
        "from framework import baselines;"
        "from framework.workflows import free_research as F;"
        "print(json.dumps({s['strategy_id']: F.validate_strategy(s, require_path_prediction=False)[1]"
        " for s in baselines.strategies()}))"
    )
    import os

    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True,
                         cwd=str(REPO), env={**os.environ, "FRAMEWORK_MARKET": str(spec)})
    issues = json.loads(out.stdout.strip().splitlines()[-1])
    assert not {k: v for k, v in issues.items() if v}, issues


def test_grid_stays_small_enough_for_the_gate_multiplier():
    """문턱 격자가 곱해져도 한 unit 예산 안에 들어가야 한다.

    프레임워크가 모든 식에 비용 게이트를 덧대므로 Agent 격자에 그 칸 수가 곱해진다.
    자체 격자가 너무 크면 곱한 뒤 상한을 넘겨 거절된다.
    """
    for strategy in baselines.strategies():
        candidate, _ = F.validate_strategy(strategy, require_path_prediction=False)
        assert candidate is not None, strategy["strategy_id"]
        assert F._grid_size(candidate) <= 8, (strategy["strategy_id"], F._grid_size(candidate))


def test_only_single_feature_and_no_signal_rows_remain():
    """추세·역추세 계열은 뺐다. 이 연구의 질문은 '어떤 고전 전략이 좋은가' 가 아니다."""
    assert {s["strategy_id"] for s in baselines.strategies()} == {
        "BL_OFI", "BL_BOOK", "BL_GATE", "BL_ALWAYS"}


def test_single_feature_rows_use_exactly_one_feature():
    """단일 feature 가설은 feature 하나에 문턱 하나여야 한다 — 표현 복잡도의 바닥."""
    from framework import memory as M

    for name in ("BL_OFI", "BL_BOOK"):
        strategy = next(s for s in baselines.strategies() if s["strategy_id"] == name)
        candidate, _ = F.validate_strategy(strategy, require_path_prediction=False)
        assert len(M._features(candidate["entry_expression"])) == 1
        assert len(strategy["parameters"]) == 1


def test_the_two_no_signal_controls_have_no_free_parameter():
    """게이트만·항상진입은 탐색할 값이 없어야 한다. 있으면 '신호 없음'이 아니다."""
    for name in ("BL_GATE", "BL_ALWAYS"):
        strategy = next(s for s in baselines.strategies() if s["strategy_id"] == name)
        assert strategy["parameters"] == []
        candidate, _ = F.validate_strategy(strategy, require_path_prediction=False)
        assert F._grid_size(candidate) == 1


def test_source_file_round_trips(tmp_path):
    path = baselines.write_source(tmp_path / "baselines.json")
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw["schema"] == baselines.SCHEMA
    assert len(raw["strategies"]) == len(baselines.FIXED)
    # 표현할 수 없는 것은 조용히 빠지는 게 아니라 이유와 함께 남는다
    assert set(raw["not_expressible"]) >= {"grid_trading", "pairs_trading", "dqn_ddpg"}
