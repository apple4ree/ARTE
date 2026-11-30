from __future__ import annotations

import json
import os
from dataclasses import replace
from pathlib import Path
from typing import Any, Mapping

SCHEMA = "framework_market.v1"
ENV = "FRAMEWORK_MARKET"
KRX = {"schema": SCHEMA, "market_id": "KRX", "note": "canonical. spec name used without"}

_applied: dict[str, Any] = {}


def active_path() -> Path | None:
    value = os.environ.get(ENV)
    return Path(value) if value else None


def load(path: str | Path) -> dict[str, Any]:
    spec = json.loads(Path(path).read_text(encoding="utf-8"))
    if spec.get("schema") != SCHEMA:
        raise ValueError(f"market spec schema {SCHEMA} is not: {spec.get('schema')}")
    if not spec.get("market_id"):
        raise ValueError("market spec at market_id value")
    return spec


def active() -> dict[str, Any]:
    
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
    
    return float(active().get("fee_bps", default))


def fee_bps_by_symbol() -> dict[str, float]:
    
    table = active().get("fee_bps_by_symbol") or {}
    return {str(k): float(v) for k, v in table.items()}


def fee_bps_for(symbol, default=None):
    
    return fee_bps_by_symbol().get(str(symbol), default)


def data_root(default):
    root = active().get("data_root")
    return Path(root) if root else default


def apply_to_catalog() -> dict[str, Any]:
    
    spec = active()
    from . import catalog as C

    policies, texts = {}, {}
    for name, values in (spec.get("feature_policies") or {}).items():
        if name not in C.FEATURES:
            raise ValueError(f"market spec missing feature attempts to change the policy: {name}")
        policies[name] = C.FeatureUsePolicy(
            threshold_kinds=tuple(values["threshold_kinds"]), note=str(values["note"]),
            natural_thresholds=tuple(values.get("natural_thresholds") or ()),
            required_context=tuple(values.get("required_context") or ()),
            duplicate_of=values.get("duplicate_of"),
            automatic_q_search=bool(values.get("automatic_q_search", False)))
    for name, fields in (spec.get("feature_text") or {}).items():
        if name not in C.FEATURES:
            raise ValueError(f"market spec missing feature attempts to change the description: {name}")
        texts[name] = replace(C.FEATURES[name], **fields)
    path = spec.get("observation_profile")
    profile = observation_profile(path) if path else None


    C.FEE_BPS = float(spec.get("fee_bps", C.FEE_BPS))
    C.FEATURE_USE_POLICIES.update(policies)
    C.FEATURES.update(texts)
    for old, new in (spec.get("unit_rename") or {}).items():
        for name, feature in list(C.FEATURES.items()):
            if feature.unit == old:
                C.FEATURES[name] = replace(feature, unit=new)
    if profile is not None:
        C.DEFAULT_PROFILE = profile
        C.DEFAULT_PROFILE_SYMBOLS = tuple(profile.symbols)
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
    
    from . import catalog as C
    from .config import sha256_json

    spec = active()
    return {
        "market_id": spec["market_id"],
        "spec_path": spec.get("spec_path"),
        "spec_sha256": sha256_json({k: v for k, v in spec.items() if k != "spec_path"})[:16],
        "fee_bps": float(C.FEE_BPS),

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
