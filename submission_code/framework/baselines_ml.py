from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd

SCHEMA = "framework_ml_baseline.v1"

RIDGE = 1.0

TOP_TERMS = 8

ROBUST_QUANTILES = (0.01, 0.99)



EXCLUDED_SCOPE = "not_comparable"


def default_features() -> list[str]:
    
    from . import catalog as C

    return sorted(name for name, spec in C.FEATURES.items()
                  if getattr(spec, "normalization_scope", None) != EXCLUDED_SCOPE)


def _label(frame: pd.DataFrame) -> np.ndarray:
    
    net = pd.to_numeric(frame.get("net_bps"), errors="coerce").fillna(0.0).to_numpy(float)
    return (net > 0.0).astype(float)


def _design(frame: pd.DataFrame, features: Sequence[str]) -> tuple[np.ndarray, dict[str, tuple[float, float]]]:
    
    columns, scales = [], {}
    for name in features:
        values = pd.to_numeric(frame[name], errors="coerce").to_numpy(float)
        finite = values[np.isfinite(values)]
        if len(finite) < 2:
            columns.append(np.zeros(len(values)))
            scales[name] = (0.0, 1.0)
            continue
        low, high = np.quantile(finite, ROBUST_QUANTILES)
        clipped = np.clip(np.nan_to_num(values, nan=float(np.median(finite))), low, high)
        center = float(np.mean(clipped))
        spread = float(np.std(clipped)) or 1.0
        columns.append((clipped - center) / spread)
        scales[name] = (center, spread)
    return np.column_stack(columns) if columns else np.zeros((len(frame), 0)), scales


def fit(ledger_paths: Sequence[str | Path], *, features: Sequence[str] | None = None,
        ridge: float = RIDGE, top_terms: int = TOP_TERMS) -> dict[str, Any]:
    
    names = list(features or default_features())
    frames = [pd.read_parquet(Path(p)) for p in ledger_paths]
    frame = pd.concat(frames, ignore_index=True) if len(frames) > 1 else frames[0]
    names = [n for n in names if n in frame.columns]
    if not names:
        raise ValueError("The ledger contains no catalog feature features")
    design, scales = _design(frame, names)
    label = _label(frame)
    centered = label - label.mean()


    gram = design.T @ design + ridge * np.eye(design.shape[1])
    weights = np.linalg.solve(gram, design.T @ centered)
    order = np.argsort(-np.abs(weights))[:max(1, int(top_terms))]
    return {
        "schema": SCHEMA,
        "rows": int(len(frame)),
        "positive_rate": float(label.mean()),
        "ridge": float(ridge),
        "terms": [{"feature": names[i], "weight": float(weights[i]),
                   "center": scales[names[i]][0], "spread": scales[names[i]][1]}
                  for i in order],
        "dropped_terms": int(len(names) - len(order)),
    }


def _term(term: Mapping[str, Any]) -> dict[str, Any]:
    
    centred = {"op": "subtract",
               "left": {"op": "primitive", "primitive_id": str(term["feature"])},
               "right": {"op": "literal", "value": float(term["center"])}}
    return {"op": "multiply", "left": centred,
            "right": {"op": "literal", "value": float(term["weight"]) / float(term["spread"] or 1.0)}}


def linear_strategy(model: Mapping[str, Any], *, strategy_id: str = "BL_LINEAR",
                    quantiles: Sequence[float] = (0.7, 0.85, 0.95)) -> dict[str, Any]:
    
    terms = list(model["terms"])
    if not terms:
        raise ValueError("No fitted terms")
    score = _term(terms[0])
    for term in terms[1:]:
        score = {"op": "add", "left": score, "right": _term(term)}
    used = ", ".join(t["feature"] for t in terms)
    return {
        "strategy_id": strategy_id,
        "title": "Learned linear score over the same catalog features",
        "rationale": ("On the Discovery ledger 'whether buying at that tick would have been profitable'a weighted sum fitted by ridge regression to these labels. "
                      f"LLM using the same feature with coefficients fitted from data. terms used: {used}"),
        "baseline_source": "ridge linear probability model on the discovery ledger",
        "entry_expression": {"op": "all", "args": [
            {"op": "compare", "input": score, "comparator": ">",
             "value": "UNRESOLVED:linear_q"}]},
        "parameters": [{"name": "linear_q", "kind": "rolling_quantile", "values": list(quantiles)}],
        "claims": [],
    }


def write_source(model: Mapping[str, Any], path: str | Path, **kwargs) -> Path:
    path = Path(path)
    path.write_text(json.dumps({
        "schema": SCHEMA,
        "why": "same feature linear score trained on. LLM Runs in the same harness as the hypotheses",
        "model": dict(model),
        "strategies": [linear_strategy(model, **kwargs)],
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    return path
