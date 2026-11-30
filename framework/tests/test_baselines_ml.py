"""학습 비교군 — 같은 feature 로 배운 선형 점수가 우리 하네스에서 그대로 도는지 본다."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from framework import baselines_ml as ML, catalog as C
from framework.workflows import free_research as F


def _ledger(rows=4000, seed=0):
    """book_imbalance 가 높을 때만 이익이 나는 가짜 원장."""
    rng = np.random.default_rng(seed)
    frame = pd.DataFrame({name: rng.normal(size=rows) for name in ML.default_features()})
    frame["mid_price"] = rng.normal(400, 50, rows)      # 비교 불가 feature 도 넣어 둔다
    frame["status"] = "UNFILLED"
    win = frame["book_imbalance"] > 1.0
    frame["net_bps"] = np.where(win, 5.0, -1.0)
    frame.loc[~win, "net_bps"] = np.nan                  # 미체결은 결측 → 0 으로 센다
    return frame


def test_price_level_features_are_excluded():
    """가격 수준을 넣으면 모델이 신호 대신 종목을 외운다. 카탈로그가 표시해 둔 것을 쓴다."""
    excluded = {n for n, f in C.FEATURES.items()
                if getattr(f, "normalization_scope", None) == ML.EXCLUDED_SCOPE}
    assert excluded == {"ask_1", "bid_1", "mid_price", "vamp_10", "vamp_5", "vamp_bbo"}
    assert not (set(ML.default_features()) & excluded)


def test_fit_finds_the_feature_that_actually_pays(tmp_path):
    path = tmp_path / "ledger.parquet"
    _ledger().to_parquet(path)
    model = ML.fit([path])
    top = [t["feature"] for t in model["terms"]]
    assert top[0] == "book_imbalance", top
    assert model["terms"][0]["weight"] > 0
    assert 0.0 < model["positive_rate"] < 1.0


def test_learned_strategy_is_executable_in_the_harness(tmp_path):
    path = tmp_path / "ledger.parquet"
    _ledger().to_parquet(path)
    strategy = ML.linear_strategy(ML.fit([path]))
    candidate, problems = F.validate_strategy(strategy, require_path_prediction=False)
    assert candidate is not None, problems
    # 가중합은 가공한 값이라 분위로만 자를 수 있다. 격자는 문턱 하나뿐
    assert F._grid_size(candidate) == 3
    assert strategy["parameters"][0]["kind"] == "rolling_quantile"


def test_term_count_is_bounded(tmp_path):
    path = tmp_path / "ledger.parquet"
    _ledger().to_parquet(path)
    model = ML.fit([path], top_terms=3)
    assert len(model["terms"]) == 3
    assert model["dropped_terms"] == len(ML.default_features()) - 3


def test_source_file_round_trips(tmp_path):
    path = tmp_path / "ledger.parquet"
    _ledger().to_parquet(path)
    out = ML.write_source(ML.fit([path]), tmp_path / "ml.json")
    import json

    raw = json.loads(out.read_text(encoding="utf-8"))
    assert raw["schema"] == ML.SCHEMA and len(raw["strategies"]) == 1
    assert raw["model"]["terms"]


def test_fit_refuses_a_ledger_without_catalog_features(tmp_path):
    path = tmp_path / "empty.parquet"
    pd.DataFrame({"status": ["UNFILLED"], "net_bps": [np.nan]}).to_parquet(path)
    with pytest.raises(ValueError, match="feature"):
        ML.fit([path])
