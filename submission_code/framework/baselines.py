from __future__ import annotations

import json
from pathlib import Path
from typing import Any

SCHEMA = "framework_baseline_set.v1"


def _p(name: str) -> dict[str, Any]:
    return {"op": "primitive", "primitive_id": name}


def _gt(feature: str, value: Any) -> dict[str, Any]:
    return {"op": "compare", "input": _p(feature), "comparator": ">", "value": value}


def _lt(feature: str, value: Any) -> dict[str, Any]:
    return {"op": "compare", "input": _p(feature), "comparator": "<", "value": value}


def _strategy(strategy_id: str, title: str, rationale: str, source: str,
              expression: dict[str, Any], parameters: list[dict[str, Any]]) -> dict[str, Any]:
    return {"strategy_id": strategy_id, "title": title, "rationale": rationale,
            "baseline_source": source, "entry_expression": expression,
            "parameters": parameters, "claims": []}


def order_flow_imbalance() -> dict[str, Any]:
    
    return _strategy(
        "BL_OFI", "Order flow imbalance turns buy-side",
        "Buy-side order flow across deeper book levels is treated as a sign of remaining short-term upward pressure.",
        "single-feature hypothesis (Cont & De Larrard 2013 of OFI)",
        {"op": "all", "args": [_gt("ofi_depth_10", "UNRESOLVED:ofi_q")]},
        [{"name": "ofi_q", "kind": "rolling_quantile", "values": [0.7, 0.85, 0.95]}])


def book_imbalance() -> dict[str, Any]:
    
    return _strategy(
        "BL_BOOK", "Best-quote book imbalance favours the bid",
        "Greater displayed bid depth than ask depth is treated as a sign that the next tick is more likely to rise.",
        "single-feature hypothesis",
        {"op": "all", "args": [_gt("book_imbalance", "UNRESOLVED:book_q")]},
        [{"name": "book_q", "kind": "rolling_quantile", "values": [0.7, 0.85, 0.95]}])


def spread_only() -> dict[str, Any]:
    
    return _strategy(
        "BL_GATE", "No signal — only the mandatory cost gate",
        "Retain only the spread threshold attached by the framework to every hypothesis. Baseline for measuring the contribution of the hypothesis.",
        "framework cost gate only",
        {"op": "all", "args": [_gt("book_imbalance", -1.1)]},
        [])


def always_enter() -> dict[str, Any]:
    
    return _strategy(
        "BL_ALWAYS", "Enter on every tick a slot is free",
        "Remove the entry condition entirely. Baseline for measuring the contribution of fixed exits and the fill model.",
        "no-signal control",
        {"op": "all", "args": [_gt("book_imbalance", -1.1)]},
        [])


FIXED = (order_flow_imbalance, book_imbalance, spread_only, always_enter)


def strategies() -> list[dict[str, Any]]:
    return [make() for make in FIXED]


def write_source(path: str | Path) -> Path:
    
    path = Path(path)
    path.write_text(json.dumps({
        "schema": SCHEMA,
        "why": "LLM entry conditions generated without. the same tick data·the same fill model·and the same exit rules "
               "so only the generator differs",
        "not_expressible": {
            "grid_trading": "two-sided market making. outside the long-only single-stock entry model",
            "pairs_trading": "simultaneous positions in two stocks + requires short selling",
            "etf_pca_arbitrage": "cross-sectional + requires short selling",
            "dqn_ddpg": "With fixed exits, the only action is 'whether to buy' only — This is not a sequential decision problem",
        },
        "strategies": strategies(),
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    return path
