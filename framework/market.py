"""시장 설정. 한국장이 정본이고, 다른 시장은 spec 파일 하나로 갈아끼운다.

**왜 이 모듈이 있나.** 전에는 실험 스크립트가 `catalog.FEE_BPS = 1.0` 처럼 전역을 손으로 바꿨다.
그 방식은 같은 프로세스 안에서만 맞고 경계를 넘으면 조용히 사라진다. 실측한 사고가 넷이다.

  · 워커를 `spawn` 으로 띄우면 카탈로그가 한국 것으로 돌아간다 (fork 일 때만 우연히 맞았다)
  · 재개(`resume_research`)는 새 프로세스라 시장을 잃는다
  · run 산출물에 어느 시장이었는지가 안 남아 나중에 확인할 수 없다
  · 기본 인자에 굳은 `DEFAULT_PROFILE` 은 갈아끼워도 안 바뀐다

그래서 설정을 **파일에 적고**, 환경변수 `FRAMEWORK_MARKET` 로 그 경로를 넘긴다. `config` 와
`catalog` 가 import 될 때 스스로 읽어 적용하므로 fork·spawn 어느 쪽이든 같은 값이 된다.
적용 결과는 `identity()` 로 run 산출물에 남는다.

환경변수가 없으면 아무 일도 일어나지 않는다 — 한국장 정본 그대로다.

    FRAMEWORK_MARKET=/경로/us_market.json .venv/bin/python -m ...
"""
from __future__ import annotations

import json
import os
from dataclasses import replace
from pathlib import Path
from typing import Any, Mapping

SCHEMA = "framework_market.v1"
ENV = "FRAMEWORK_MARKET"
KRX = {"schema": SCHEMA, "market_id": "KRX", "note": "정본. spec 없이 돌 때의 이름"}

_applied: dict[str, Any] = {}


def active_path() -> Path | None:
    value = os.environ.get(ENV)
    return Path(value) if value else None


def load(path: str | Path) -> dict[str, Any]:
    spec = json.loads(Path(path).read_text(encoding="utf-8"))
    if spec.get("schema") != SCHEMA:
        raise ValueError(f"시장 spec 스키마가 {SCHEMA} 가 아니다: {spec.get('schema')}")
    if not spec.get("market_id"):
        raise ValueError("시장 spec 에 market_id 가 없다")
    return spec


def active() -> dict[str, Any]:
    """이 프로세스에 적용된 spec. 없으면 한국장."""
    if _applied:
        return _applied
    path = active_path()
    if path is None:
        return dict(KRX)
    spec = load(path)
    spec["spec_path"] = str(Path(path).resolve())
    _applied.update(spec)
    return _applied


def fee_bps(default: float) -> float:
    """config 가 부른다. 카탈로그를 아직 못 읽는 시점이라 spec 의 숫자만 본다."""
    return float(active().get("fee_bps", default))


def fee_bps_by_symbol() -> dict[str, float]:
    """종목별 왕복 수수료(bp). 주당 정액 수수료가 있는 시장에서는 종목마다 다르다.

    비어 있으면 계좌 단위 `fee_bps` 하나를 쓴다 — 한국처럼 비용이 거래대금 비례인 시장이다.
    """
    table = active().get("fee_bps_by_symbol") or {}
    return {str(k): float(v) for k, v in table.items()}


def fee_bps_for(symbol, default=None):
    """그 종목의 왕복 수수료(bp). 표에 없으면 `default`."""
    return fee_bps_by_symbol().get(str(symbol), default)


def data_root(default):
    root = active().get("data_root")
    return Path(root) if root else default


def apply_to_catalog() -> dict[str, Any]:
    """카탈로그가 다 만들어진 뒤 자기 모듈 끝에서 부른다. 두 번 불러도 같은 결과다.

    **전부 검사한 뒤에 바꾼다.** 반쯤 바꾸다 실패하면 한국장도 미국장도 아닌 카탈로그가
    남아서 다음 실험이 조용히 틀린 값으로 돈다 (실측: 오타 하나가 수수료만 바꿔 놓았다).
    """
    spec = active()
    from . import catalog as C

    policies, texts = {}, {}
    for name, values in (spec.get("feature_policies") or {}).items():
        if name not in C.FEATURES:
            raise ValueError(f"시장 spec 이 없는 feature 의 정책을 바꾸려 한다: {name}")
        policies[name] = C.FeatureUsePolicy(
            threshold_kinds=tuple(values["threshold_kinds"]), note=str(values["note"]),
            natural_thresholds=tuple(values.get("natural_thresholds") or ()),
            required_context=tuple(values.get("required_context") or ()),
            duplicate_of=values.get("duplicate_of"),
            automatic_q_search=bool(values.get("automatic_q_search", False)))
    for name, fields in (spec.get("feature_text") or {}).items():
        if name not in C.FEATURES:
            raise ValueError(f"시장 spec 이 없는 feature 의 설명을 바꾸려 한다: {name}")
        texts[name] = replace(C.FEATURES[name], **fields)
    path = spec.get("observation_profile")
    profile = observation_profile(path) if path else None

    # 여기서부터는 실패하지 않는다
    C._set_shared("FEE_BPS", float(spec.get("fee_bps", C.FEE_BPS)))
    C.FEATURE_USE_POLICIES.update(policies)
    C.FEATURES.update(texts)
    for old, new in (spec.get("unit_rename") or {}).items():
        for name, feature in list(C.FEATURES.items()):
            if feature.unit == old:
                C.FEATURES[name] = replace(feature, unit=new)
    if profile is not None:
        C._set_shared("DEFAULT_PROFILE", profile)
        C._set_shared("DEFAULT_PROFILE_SYMBOLS", tuple(profile.symbols))
    elif spec["market_id"] == "UPBIT_KRW":
        # 원화 코인에는 한국 주식 250종목의 관측 범위를 적용하지 않는다.
        C._set_shared("DEFAULT_PROFILE", None)
        C._set_shared("DEFAULT_PROFILE_SYMBOLS", ())
    return identity()


def observation_profile(path: str | Path):
    from . import catalog as C

    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    return C.ObservationProfile(
        profile_id=raw["profile_id"], catalog_hash=raw["catalog_hash"],
        dataset_hash=raw["dataset_hash"], market=raw["market"],
        date_range=tuple(raw["date_range"]), symbols=tuple(raw["symbols"]),
        stats={name: C.FeatureStats(**values) for name, values in raw["stats"].items()})


def write_observation_profile(profile, path: str | Path) -> Path:
    path = Path(path)
    path.write_text(json.dumps({
        "profile_id": profile.profile_id, "catalog_hash": profile.catalog_hash,
        "dataset_hash": profile.dataset_hash, "market": profile.market,
        "date_range": list(profile.date_range), "symbols": list(profile.symbols),
        "stats": {name: {"min": s.min, "max": s.max, "p1": s.p1, "p99": s.p99,
                         "observations": s.observations, "cases": s.cases}
                  for name, s in profile.stats.items()},
    }, ensure_ascii=False), encoding="utf-8")
    return path


def identity() -> dict[str, Any]:
    """run 산출물에 남길 시장 신원. 이것만 보면 어느 설정으로 돌았는지 안다."""
    from . import catalog as C
    from .config import sha256_json

    spec = active()
    return {
        "market_id": spec["market_id"],
        "spec_path": spec.get("spec_path"),
        "spec_sha256": sha256_json({k: v for k, v in spec.items() if k != "spec_path"})[:16],
        "fee_bps": float(C.FEE_BPS),
        # 종목별 비용은 표 전체가 아니라 요약만 남긴다. 표는 spec 해시에 이미 들어 있다
        "fee_bps_by_symbol": (lambda t: {"symbols": len(t), "min": min(t.values()), "max": max(t.values())}
                              if t else None)(fee_bps_by_symbol()),
        "data_root": spec.get("data_root"),
        **C.provenance(),
    }


def write_spec(spec: Mapping[str, Any], path: str | Path) -> Path:
    path = Path(path)
    path.write_text(json.dumps({"schema": SCHEMA, **spec}, ensure_ascii=False, indent=1),
                    encoding="utf-8")
    return path
