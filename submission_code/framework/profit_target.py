from __future__ import annotations

from typing import Any, Mapping

from . import canonical as K
from .config import sha256_json


SCHEMA_VERSION = "profit_target.v1"
SEARCH_PRIMARY_METRIC = "net_pnl_krw"


def _legacy_target() -> dict[str, Any]:
    
    cost = float(K.CANONICAL["cost"]["explicit_cost_bps"])
    return {
        "schema": SCHEMA_VERSION,
        "population": "FILLED",
        "outcome": "gross_bps_from_actual_fill_to_exit",
        "fill_price_basis": "ACTUAL_BID1_ASK1",
        "spread_mode": "IMPLICIT_IN_FILL_PRICE",
        "explicit_cost_bps_per_fill": cost,
        "hurdle_bps": cost,
        "primary_metric": "net_bps_total",
        "selection_objective": "MAXIMIZE",
        "eligibility_condition": {
            "metric": "mean_gross_bps_per_fill", "operator": ">", "value": cost,
        },
        "success_condition": {
            "metric": "net_bps_total", "operator": ">", "value": 0.0,
        },
    }


def target_hash(target: Mapping[str, Any] | None = None) -> str:
    return sha256_json(dict(target or canonical_target()))[:16]


def portfolio_target() -> dict[str, Any]:
    return {"schema": "portfolio_profit_target.v1", "population": "executed_portfolio",
            "primary_metric": "net_pnl_krw", "selection_objective": "MAXIMIZE",
            "explicit_cost_bps_per_fill": float(K.CANONICAL["cost"]["explicit_cost_bps"]),
            "hurdle_bps": float(K.CANONICAL["cost"]["explicit_cost_bps"]),
            "eligibility_condition": "COMPLETE_AND_ACCOUNTING_IDENTITY_OK",
            "success_condition": {"metric": "net_pnl_krw", "operator": ">", "value": 0.0}}


def canonical_target() -> dict[str, Any]:
    return portfolio_target()


def validate(target: Any) -> dict[str, Any]:
    expected = canonical_target()
    problems: list[str] = []
    if not isinstance(target, Mapping):
        problems.append("profit_target is not an object")
    elif dict(target) not in (expected, _legacy_target()):
        problems.append("profit_target differs from the canonical KRW net-profit contract or previous V9 contract")
    return {"ok": not problems, "problems": problems,
            "expected_sha256": target_hash(expected)}


def require(container: Mapping[str, Any], where: str) -> dict[str, Any]:
    target = container.get("profit_target")
    report = validate(target)
    if not report["ok"]:
        raise ValueError(f"{where}: " + "; ".join(report["problems"]))
    return dict(target)


def evaluate(metrics: Mapping[str, Any]) -> dict[str, Any]:
    
    target = canonical_target()
    if "portfolio" in metrics:
        p = metrics["portfolio"]
        value = K.objective_value(metrics)
        success = value is not None and value > 0 and int(p.get("fills", 0)) > 0
        return {"schema": "portfolio_profit_target_evaluation.v1", "primary_metric": "net_pnl_krw",
                "population_count": int(p.get("fills", 0)), "net_pnl_krw": p.get("net_pnl_krw"),
                "accounting_identity_ok": bool(p.get("accounting_identity_ok")),
                "eligibility_condition_passed": value is not None,
                "primary_condition_passed": success, "success": success,
                "profit_target_sha256": target_hash(portfolio_target())}

    target = _legacy_target()
    fills = int(metrics.get("fills") or 0)
    net = float(metrics.get("net_bps_total") or 0.0)
    gross = float(metrics.get("gross_bps_total") or 0.0)
    cost = float(target["explicit_cost_bps_per_fill"])
    expected_net = gross - cost * fills
    identity_ok = abs(net - expected_net) <= 1e-6
    mean_gross = gross / fills if fills else None
    hurdle_passed = mean_gross is not None and mean_gross > cost
    return {
        "schema": "profit_target_evaluation.v1",
        "profit_target_sha256": target_hash(target),
        "population_count": fills,
        "net_bps_total": net,
        "mean_gross_bps_per_fill": mean_gross,
        "hurdle_bps": cost,
        "eligibility_condition_passed": hurdle_passed,
        "primary_condition_passed": net > 0.0,
        "accounting_identity_ok": identity_ok,
        "success": fills > 0 and identity_ok and hurdle_passed and net > 0.0,
    }
