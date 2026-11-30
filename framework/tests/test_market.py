"""시장 설정이 프로세스 경계를 넘어도 살아남는지 본다.

이 파일이 막는 사고는 실제로 난 것들이다. 미국 run 이 한국 카탈로그(수수료 23bp·한국 관측
범위·한국 feature 정책)로 조용히 돌아가는 일이 재개와 spawn 워커에서 두 번 있었다.
"""
from __future__ import annotations

import json
import multiprocessing as mp
import subprocess
import sys
import textwrap

import pytest

from framework import catalog, market
from framework.config import REPO

US_SPEC = {
    "schema": market.SCHEMA,
    "market_id": "TESTMKT",
    "fee_bps": 1.0,
    "data_root": "/tmp/testmkt",
    "feature_policies": {
        "spread_ticks": {
            "threshold_kinds": ["literal", "rolling_prior_100_ticks_quantile"],
            "natural_thresholds": [1.0, 2.0],
            "note": "호가 한 칸이 고정이라 칸 수가 종목마다 다른 bp 다",
        },
    },
    "feature_text": {"minute_of_session": {"observable_description": "09:30 ET부터 지난 분"}},
    "unit_rename": {"KRW": "USD"},
}

PROBE = textwrap.dedent("""
    import json
    from framework import catalog, market
    print(json.dumps({
        "market_id": market.active()["market_id"],
        "fee_bps": catalog.FEE_BPS,
        "spread_ticks": list(catalog.feature_use_policy("spread_ticks").threshold_kinds),
        "mid_price_unit": catalog.FEATURES["mid_price"].unit,
        "minute_text": catalog.FEATURES["minute_of_session"].observable_description,
        "catalog_sha256": catalog.catalog_hash(),
    }))
""")


def run_probe(env, tmp_path):
    # 스크립트를 경로로 실행하면 sys.path 에 스크립트 폴더만 들어간다. 저장소를 직접 얹는다
    env = {**env, "PYTHONPATH": str(REPO)}
    script = tmp_path / "probe.py"
    script.write_text(PROBE, encoding="utf-8")
    out = subprocess.run([sys.executable, str(script)], capture_output=True, text=True,
                         env=env, cwd=str(REPO), check=True)
    return json.loads(out.stdout.strip().splitlines()[-1])


@pytest.fixture
def spec_path(tmp_path):
    path = tmp_path / "market.json"
    path.write_text(json.dumps(US_SPEC), encoding="utf-8")
    return path


def test_default_process_is_krx():
    """spec 을 안 주면 한국장 정본 그대로다. 이 테스트가 깨지면 정본이 오염된 것이다."""
    assert market.active()["market_id"] == "KRX"
    assert catalog.FEE_BPS == 23.0
    assert catalog.DEFAULT_PROFILE.market == "KRX"
    assert catalog.feature_use_policy("spread_ticks").threshold_kinds == ("literal",)
    assert catalog.FEATURES["mid_price"].unit == "KRW"


def test_spec_applies_in_a_fresh_process(spec_path, tmp_path):
    import os

    env = {**os.environ, market.ENV: str(spec_path)}
    result = run_probe(env, tmp_path)
    assert result["market_id"] == "TESTMKT"
    assert result["fee_bps"] == 1.0
    assert result["spread_ticks"] == ["literal", "rolling_prior_100_ticks_quantile"]
    assert result["mid_price_unit"] == "USD"
    assert result["minute_text"].startswith("09:30 ET")


def test_spec_changes_the_catalog_hash(spec_path, tmp_path):
    """시장이 다르면 카탈로그 신원도 달라야 한다. 같으면 산출물이 두 실험을 구분하지 못한다."""
    import os

    krx = run_probe({**os.environ, **{k: v for k, v in os.environ.items()}}, tmp_path)
    us = run_probe({**os.environ, market.ENV: str(spec_path)}, tmp_path)
    assert krx["catalog_sha256"] != us["catalog_sha256"]


def _child(_):
    from framework import catalog as C, market as M
    return M.active()["market_id"], C.FEE_BPS, C.FEATURES["mid_price"].unit


@pytest.mark.parametrize("start_method", ["fork", "spawn"])
def test_workers_inherit_the_market(spec_path, start_method, monkeypatch):
    """fork 는 전역을 물려받고 spawn 은 새로 import 한다. 두 경우 모두 같은 시장이어야 한다."""
    if start_method not in mp.get_all_start_methods():
        pytest.skip(f"{start_method} 미지원")
    monkeypatch.setenv(market.ENV, str(spec_path))
    code = textwrap.dedent(f"""
        import json, multiprocessing as mp
        from framework.tests.test_market import _child
        if __name__ == "__main__":
            with mp.get_context("{start_method}").Pool(1) as pool:
                print(json.dumps(pool.map(_child, [0])[0]))
    """)
    import os

    script = spec_path.parent / f"worker_{start_method}.py"
    script.write_text(code, encoding="utf-8")
    out = subprocess.run([sys.executable, str(script)], capture_output=True, text=True,
                         env={**os.environ, market.ENV: str(spec_path),
                              "PYTHONPATH": str(REPO)},
                         cwd=str(REPO), check=True)
    market_id, fee, unit = json.loads(out.stdout.strip().splitlines()[-1])
    assert (market_id, fee, unit) == ("TESTMKT", 1.0, "USD")


def test_identity_names_the_market_and_its_hashes():
    identity = market.identity()
    for key in ("market_id", "spec_sha256", "fee_bps", "catalog_sha256",
                "observation_profile_id", "workflow_policy_sha256"):
        assert key in identity, key
    assert identity["market_id"] == "KRX"


def test_unknown_feature_in_spec_is_refused(tmp_path, monkeypatch):
    """오타 난 feature 이름을 조용히 무시하면 정책이 안 걸린 채로 돌아간다."""
    path = tmp_path / "bad.json"
    path.write_text(json.dumps({**US_SPEC, "feature_policies": {
        "spread_tick": {"threshold_kinds": ["literal"], "note": "오타"}}}), encoding="utf-8")
    monkeypatch.setattr(market, "_applied", {})
    monkeypatch.setenv(market.ENV, str(path))
    with pytest.raises(ValueError, match="없는 feature"):
        market.apply_to_catalog()
    monkeypatch.setattr(market, "_applied", {})
