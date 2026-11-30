from __future__ import annotations

from copy import deepcopy
from functools import lru_cache
import hashlib
import json
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd

from . import catalog
from .config import sha256_json


ROLLING_QUANTILE_WINDOW = 100
_COMPARATORS = {"<": np.less, "<=": np.less_equal, ">": np.greater,
                ">=": np.greater_equal, "==": np.equal}


@lru_cache(maxsize=8192)
def _serialized_expression_hash(payload: str) -> str:
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _expression_key(expression) -> str:


    try:
        payload = json.dumps(expression, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError):
        return sha256_json(expression)
    return _serialized_expression_hash(payload)


class ExpressionRuntime:
    

    def __init__(self, data: Mapping[str, np.ndarray], *,
                 thresholds: Mapping[str, float | np.ndarray] | None = None,
                 precomputed_expressions: Mapping[str, np.ndarray] | None = None,
                 book: catalog.Book | None = None) -> None:
        if book is not None and book.data is not data:
            raise ValueError("shared Book points to different inputs")
        self.book = book if book is not None else catalog.Book(data)
        self.n = self.book.n

        self.availability = {a.feature: a for a in
                             catalog.feature_availability(self.book.capabilities)}
        self._features: dict[str, np.ndarray] = {}


        self._cache: dict[str, np.ndarray] = {
            str(key): np.asarray(value) for key, value in (precomputed_expressions or {}).items()
        }
        self.thresholds = dict(thresholds or {})

    def feature(self, name: str) -> np.ndarray:
        name = catalog.resolve(str(name))
        if name not in self._features:
            spec = catalog.FEATURES.get(name)
            if spec is None:
                raise KeyError(f"not in the registry feature: {name}")
            state = self.availability[name]
            if not state.available:
                raise KeyError(f"{name} cannot be constructed from this source: {state.reason}")
            self._features[name] = np.asarray(spec.compute(self.book), dtype=float)
        return self._features[name]

    def evaluate(self, expression: Mapping[str, Any]) -> np.ndarray:
        
        catalog.validate_expression(expression, allow_unresolved=bool(self.thresholds))
        key = _expression_key(expression)
        if key not in self._cache:
            result = np.asarray(self._evaluate(expression))
            if result.shape != (self.n,):
                raise ValueError(f"expression {key[:12]} is {result.shape} produced. ({self.n},) must be")
            self._cache[key] = result
        return self._cache[key]


    def _evaluate(self, node: Mapping[str, Any]) -> np.ndarray:
        op = str(node["op"])
        method = getattr(self, f"_op_{op}", None)
        if method is None:
            raise ValueError(f"Operator unknown to the runtime {op}")
        return method(node)

    def _op_literal(self, node):
        return np.full(self.n, float(node["value"]), dtype=float)

    def _op_primitive(self, node):
        return self.feature(node["primitive_id"])

    def _op_raw(self, node):
        field = str(node["field"])
        if field not in self.book.data:
            raise KeyError(f"raw field is absent from this source: {field}")
        values = np.asarray(self.book.data[field], dtype=float)
        if field in {"bid_price", "ask_price", "bid_qty", "ask_qty"}:
            return values[:, int(node["level"]) - 1]
        return values

    def _op_compare(self, node):
        values = np.asarray(self.evaluate(node["input"]), dtype=float)
        threshold = self._threshold(node["value"])
        finite = np.isfinite(values)

        return finite & _COMPARATORS[str(node["comparator"])](values, threshold)

    def _op_compare_values(self, node):
        left = np.asarray(self.evaluate(node["left"]), dtype=float)
        right = np.asarray(self.evaluate(node["right"]), dtype=float)
        finite = np.isfinite(left) & np.isfinite(right)
        return finite & _COMPARATORS[str(node["comparator"])](left, right)

    def _op_all(self, node):
        return np.column_stack([np.asarray(self.evaluate(a), dtype=bool)
                                for a in node["args"]]).all(axis=1)

    def _op_any(self, node):
        return np.column_stack([np.asarray(self.evaluate(a), dtype=bool)
                                for a in node["args"]]).any(axis=1)

    def _op_ratio(self, node):
        numerator = np.asarray(self.evaluate(node["numerator"]), dtype=float)
        denominator = np.asarray(self.evaluate(node["denominator"]), dtype=float)
        policy = str(node["zero_policy"])
        valid = np.isfinite(numerator) & np.isfinite(denominator) & (denominator != 0)
        if policy == "reject" and not valid.all():
            raise ValueError("ratio denominator 0 is zero or missing zero_policy=reject types")
        out = np.zeros(self.n) if policy == "zero" else np.full(self.n, np.nan)
        out[valid] = numerator[valid] / denominator[valid]
        return out

    def _binary(self, node, operation):
        left = np.asarray(self.evaluate(node["left"]), dtype=float)
        right = np.asarray(self.evaluate(node["right"]), dtype=float)
        out = np.full(self.n, np.nan)
        valid = np.isfinite(left) & np.isfinite(right)
        out[valid] = operation(left[valid], right[valid])
        return out

    def _op_add(self, node):
        return self._binary(node, np.add)

    def _op_subtract(self, node):
        return self._binary(node, np.subtract)

    def _op_multiply(self, node):
        return self._binary(node, np.multiply)

    def _op_divide(self, node):
        left = np.asarray(self.evaluate(node["left"]), dtype=float)
        right = np.asarray(self.evaluate(node["right"]), dtype=float)
        out = np.full(self.n, np.nan)
        valid = np.isfinite(left) & np.isfinite(right) & (right != 0)
        out[valid] = left[valid] / right[valid]
        return out

    def _op_absolute(self, node):
        return np.abs(np.asarray(self.evaluate(node["input"]), dtype=float))

    def _op_negate(self, node):
        return -np.asarray(self.evaluate(node["input"]), dtype=float)

    def _op_log1p(self, node):
        values = np.asarray(self.evaluate(node["input"]), dtype=float)
        out = np.full(self.n, np.nan)
        valid = np.isfinite(values) & (values > -1.0)
        out[valid] = np.log1p(values[valid])
        return out

    def _op_difference(self, node):
        source = np.asarray(self.evaluate(node["input"]), dtype=float)
        lag = int(node["lag"])
        if str(node["time_basis"]) == "tick":
            out = np.full(self.n, np.nan)
            if self.n > lag:
                out[lag:] = source[lag:] - source[:-lag]
            return out
        time_s = np.asarray(self.book.data["time_s"], dtype=float)
        prior = np.searchsorted(time_s, time_s - float(lag), side="right") - 1
        out = np.full(self.n, np.nan)
        valid = (prior >= 0) & np.isfinite(source)
        out[valid] = source[valid] - source[prior[valid]]
        return out

    def _op_rolling_zscore(self, node):
        if str(node["time_basis"]) != "tick":
            raise ValueError("clock reference z-score requires an additional extension")
        return _zscore(np.asarray(self.evaluate(node["input"]), dtype=float),
                       window=int(node["window"]),
                       min_observations=int(node["min_observations"]),
                       ddof=int(node.get("ddof", 1)))

    def _op_rolling_sum(self, node):
        if str(node["time_basis"]) != "tick":
            raise ValueError("clock reference rolling sum requires an additional extension")
        return _rolling_sum(np.asarray(self.evaluate(node["input"]), dtype=float),
                            window=int(node["window"]),
                            min_observations=int(node.get("min_observations", node["window"])))

    def _rolling(self, node, operation: str):
        if str(node["time_basis"]) != "tick":
            raise ValueError(f"clock reference {operation} is unsupported")
        values = pd.Series(np.asarray(self.evaluate(node["input"]), dtype=float))
        rolling = values.rolling(
            window=int(node["window"]),
            min_periods=int(node.get("min_observations", node["window"])),
        )
        return np.asarray(getattr(rolling, operation)(), dtype=float)

    def _op_rolling_mean(self, node):
        return self._rolling(node, "mean")

    def _op_rolling_std(self, node):
        return self._rolling(node, "std")

    def _op_rolling_min(self, node):
        return self._rolling(node, "min")

    def _op_rolling_max(self, node):
        return self._rolling(node, "max")

    def _op_crossover(self, node):
        node = catalog.normalize_crossover(node)
        source = np.asarray(self.evaluate(node["input"]), dtype=float)
        threshold = self._threshold(node["threshold"])
        out = np.zeros(self.n, dtype=bool)
        if self.n < 2:
            return out
        strict = str(node["equality"]) == "strict"
        if str(node["direction"]) == "above":
            before = source[:-1] < threshold[:-1] if strict else source[:-1] <= threshold[:-1]
            out[1:] = before & (source[1:] > threshold[1:])
        else:
            before = source[:-1] > threshold[:-1] if strict else source[:-1] >= threshold[:-1]
            out[1:] = before & (source[1:] < threshold[1:])
        return out & np.isfinite(source)

    def _threshold(self, value: Any) -> np.ndarray:
        
        if isinstance(value, str):
            if value not in self.thresholds:
                raise ValueError(f"Threshold unresolved at runtime: {value}")
            value = self.thresholds[value]
        values = np.asarray(value, dtype=float)
        if values.ndim == 0:
            return np.full(self.n, float(values))
        if values.shape != (self.n,):
            raise ValueError(f"Threshold-array shape {values.shape} is. ({self.n},) must be")
        return values

    def _op_persistence(self, node):
        if str(node["time_basis"]) != "tick":
            raise ValueError("clock reference persistence requires an additional extension")
        condition = np.asarray(self.evaluate(node["condition"]), dtype=bool)
        window = int(node["window"])
        counts = _rolling_sum(condition.astype(float), window=window, min_observations=window)
        return np.isfinite(counts) & (counts >= int(node["min_true"]))

    def _op_sequence(self, node):
        
        setup = np.asarray(self.evaluate(node["setup"]), dtype=bool)
        trigger = np.asarray(self.evaluate(node["trigger"]), dtype=bool)
        min_lag, max_lag = float(node["min_lag"]), float(node["max_lag"])
        ticks = str(node["time_basis"]) == "tick"
        time_s = np.asarray(self.book.data["time_s"], dtype=float)
        out = np.zeros(self.n, dtype=bool)
        armed: int | None = None
        for raw in np.flatnonzero(setup | trigger):
            index = int(raw)
            if armed is not None:
                distance = float(index - armed) if ticks else float(time_s[index] - time_s[armed])
                if distance > max_lag:
                    armed = None
                elif min_lag <= distance and trigger[index]:
                    out[index] = True
                    armed = None
                    continue
            if setup[index]:
                armed = index
        return out

    def _op_sequence_once(self, node):
        
        setup = np.asarray(self.evaluate(node["setup"]), dtype=bool)
        sequence = self._op_sequence(node)
        out = np.zeros(self.n, dtype=bool)
        consumed = False
        was_setup = False
        for index in range(self.n):
            if setup[index] and not was_setup:
                consumed = False
            if sequence[index] and not consumed:
                out[index] = True
                consumed = True
            was_setup = bool(setup[index])
        return out

    def _op_level_aggregate(self, node):
        start, end = (int(v) for v in node["levels"])
        field = str(node["field"])
        policy = str(node["missing_policy"])
        reducer = str(node["reducer"])
        sides = ["bid", "ask"] if str(node["side"]) == "both" else [str(node["side"])]
        results = []
        for side in sides:
            key = f"{side}_{'price' if field == 'price' else 'qty'}"
            array = np.asarray(self.book.data[key], dtype=float)[:, start - 1: end]
            valid = np.isfinite(array) & (array > 0 if field == "price" else array >= 0)
            if policy == "reject" and not valid.all():
                raise ValueError("Quote levels are empty missing_policy=reject types")
            filled = np.where(valid, array, 0.0 if policy == "zero" else np.nan)
            results.append({"sum": lambda a: np.nansum(a, axis=1),
                            "mean": lambda a: np.nanmean(a, axis=1),
                            "first": lambda a: a[:, 0],
                            "last": lambda a: a[:, -1]}[reducer](filled))
        return results[0] if len(results) == 1 else np.column_stack(results).sum(axis=1)


def _rolling_sum(values: np.ndarray, *, window: int, min_observations: int) -> np.ndarray:
    valid = np.isfinite(values)
    filled = np.where(valid, values, 0.0)
    prefix = np.concatenate(([0.0], np.cumsum(filled)))
    counts = np.concatenate(([0], np.cumsum(valid.astype(np.int64))))
    indices = np.arange(len(values))
    starts = np.maximum(0, indices - window + 1)
    total = prefix[indices + 1] - prefix[starts]
    count = counts[indices + 1] - counts[starts]
    out = np.full(len(values), np.nan)
    enough = count >= min_observations
    out[enough] = total[enough]
    return out


def _zscore(values: np.ndarray, *, window: int, min_observations: int, ddof: int) -> np.ndarray:
    valid = np.isfinite(values)
    filled = np.where(valid, values, 0.0)
    prefix = np.concatenate(([0.0], np.cumsum(filled)))
    prefix_sq = np.concatenate(([0.0], np.cumsum(filled * filled)))
    counts = np.concatenate(([0], np.cumsum(valid.astype(np.int64))))
    indices = np.arange(len(values))
    starts = np.maximum(0, indices - window + 1)
    count = counts[indices + 1] - counts[starts]
    total = prefix[indices + 1] - prefix[starts]
    total_sq = prefix_sq[indices + 1] - prefix_sq[starts]
    zeros = np.zeros(len(values))
    mean = np.divide(total, count, out=zeros.copy(), where=count > 0)
    centered = total_sq - np.divide(total * total, count, out=zeros.copy(), where=count > 0)
    denominator = count - ddof
    variance = np.maximum(np.divide(centered, denominator, out=zeros.copy(), where=denominator > 0), 0.0)
    usable = valid & (count >= min_observations) & (denominator > 0) & (variance > 1.0e-12)
    out = np.full(len(values), np.nan)
    out[usable] = (values[usable] - mean[usable]) / np.sqrt(variance[usable])
    return out


def prior_tick_quantile(values: np.ndarray, quantile: float, *,
                        method: str = "higher",
                        window: int = ROLLING_QUANTILE_WINDOW) -> np.ndarray:
    
    if window < 1:
        raise ValueError("rolling quantile window must be at least 1")
    if not 0.0 <= float(quantile) < 1.0:
        raise ValueError("rolling quantile q must be 0 at least less than 1")
    return pd.Series(np.asarray(values, dtype=float)).shift(1).rolling(
        window=window, min_periods=window).quantile(float(quantile), interpolation=method).to_numpy()


def prior_tick_quantile_grid(values: np.ndarray, quantiles: Sequence[tuple[float, str]], *,
                             window: int = ROLLING_QUANTILE_WINDOW) -> dict[tuple[float, str], np.ndarray]:
    
    if window < 1:
        raise ValueError("rolling quantile window must be at least 1")
    requests = tuple((float(q), str(method)) for q, method in quantiles)
    for q, method in requests:
        if not 0.0 <= q < 1.0:
            raise ValueError("rolling quantile q must be 0 at least less than 1")
        if method not in {"higher", "lower"}:
            raise ValueError(f"rolling quantile method value: {method}")

    source = np.asarray(values, dtype=float)
    result = {request: np.full(len(source), np.nan) for request in requests}
    if not requests or len(source) <= window:
        return result



    windows = np.lib.stride_tricks.sliding_window_view(source, window_shape=window)[:-1]
    positions = {
        (q, method): (int(np.ceil((window - 1) * q)) if method == "higher"
                      else int(np.floor((window - 1) * q)))
        for q, method in requests
    }
    partitioned = np.partition(windows, kth=sorted(set(positions.values())), axis=1)
    finite = np.isfinite(source).astype(np.int64)
    prefix = np.concatenate(([0], np.cumsum(finite)))
    complete = (prefix[window:len(source)] - prefix[:len(source) - window]) == window
    for request, position in positions.items():
        tail = result[request][window:]
        tail[complete] = partitioned[complete, position]
    return result


def declared_nodes(program: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    
    return list((program.get("declared") or {}).get("claim_nodes") or [])


def _threshold_targets(program: Mapping[str, Any]) -> list[Any]:
    
    return [program["signal"], *declared_nodes(program)]


def _rolling_quantile_bindings(data: Mapping[str, np.ndarray], program: Mapping[str, Any],
                               quantiles: Mapping[str, float]) -> dict[str, np.ndarray]:
    
    runtime = ExpressionRuntime(data)
    bindings: dict[str, np.ndarray] = {}
    for placeholder, node in _unresolved_nodes(_threshold_targets(program)):
        name = placeholder.removeprefix(catalog.UNRESOLVED_PREFIX)
        if name not in quantiles:
            raise ValueError(f"rolling q parameter without: {name}")
        selector = _selector(node)
        lower = selector in {"<", "<=", "below"}
        q = 1.0 - float(quantiles[name]) if lower else float(quantiles[name])
        method = "lower" if lower else "higher"
        values = np.asarray(runtime.evaluate(node["input"]), dtype=float)
        binding = prior_tick_quantile(values, q, method=method)
        if placeholder in bindings and not np.array_equal(bindings[placeholder], binding, equal_nan=True):
            raise ValueError(f"the same parameter {name} refers to different tick references")
        bindings[placeholder] = binding
    return bindings


def rolling_quantile_binding_grid(
    data: Mapping[str, np.ndarray], program: Mapping[str, Any],
    quantile_sets: Sequence[Mapping[str, float]],
    *, cache: dict | None = None, book: catalog.Book | None = None,
) -> tuple[list[dict[str, np.ndarray]], dict[str, np.ndarray]]:
    
    cache = {} if cache is None else cache
    expressions = cache.setdefault("expressions", {})
    saved_cuts = cache.setdefault("cuts", {})
    runtime = ExpressionRuntime(data, precomputed_expressions=expressions, book=book)
    bindings = [{} for _ in quantile_sets]
    expression_cache: dict[str, np.ndarray] = {}
    for placeholder, node in _unresolved_nodes(_threshold_targets(program)):
        name = placeholder.removeprefix(catalog.UNRESOLVED_PREFIX)
        selector = _selector(node)
        lower = selector in {"<", "<=", "below"}
        method = "lower" if lower else "higher"
        values = np.asarray(runtime.evaluate(node["input"]), dtype=float)
        input_key = _expression_key(node["input"])
        expression_cache[input_key] = values
        expressions[input_key] = values
        requests = []
        keys = {}
        for quantiles in quantile_sets:
            if name not in quantiles:
                raise ValueError(f"rolling q parameter without: {name}")
            q = 1.0 - float(quantiles[name]) if lower else float(quantiles[name])
            if not 0.0 <= q < 1.0:
                raise ValueError("rolling quantile q must be 0 at least less than 1")
            requests.append((q, method))
            rank = int(np.floor((ROLLING_QUANTILE_WINDOW - 1) * q) if lower
                       else np.ceil((ROLLING_QUANTILE_WINDOW - 1) * q))
            keys[(q, method)] = _expression_key([node["input"], ROLLING_QUANTILE_WINDOW, rank])
        missing = [request for request in dict.fromkeys(requests) if keys[request] not in saved_cuts]
        if missing:
            for request, cut in prior_tick_quantile_grid(values, missing).items():
                saved_cuts[keys[request]] = cut
        cuts = {request: saved_cuts[keys[request]] for request in requests}
        for index, request in enumerate(requests):
            binding = cuts[request]
            if (placeholder in bindings[index]
                    and not np.array_equal(bindings[index][placeholder], binding, equal_nan=True)):
                raise ValueError(f"the same parameter {name} refers to different tick references")
            bindings[index][placeholder] = binding
    return bindings, expression_cache


def uses_rolling_quantiles(contract: Mapping[str, Any]) -> bool:
    
    kinds = {
        str((item.get("threshold_source") or {}).get("kind"))
        for item in (contract.get("parameter_interface") or {}).values()
    }
    return "rolling_prior_100_ticks_quantile" in kinds


def entry_signal(data: Mapping[str, np.ndarray], contract: Mapping[str, Any], *,
                 rolling_quantiles: Mapping[str, float] | None = None,
                 rolling_thresholds: Mapping[str, np.ndarray] | None = None,
                 precomputed_expressions: Mapping[str, np.ndarray] | None = None,
                 book: catalog.Book | None = None, runtime_sink=None) -> np.ndarray:
    
    runtime, signal = entry_runtime(data, contract, rolling_quantiles=rolling_quantiles,
                                    rolling_thresholds=rolling_thresholds,
                                    precomputed_expressions=precomputed_expressions, book=book)
    if runtime_sink is not None:
        runtime_sink(runtime)
    return signal


def entry_runtime(data: Mapping[str, np.ndarray], contract: Mapping[str, Any], *,
                  rolling_quantiles: Mapping[str, float] | None = None,
                  rolling_thresholds: Mapping[str, np.ndarray] | None = None,
                  precomputed_expressions: Mapping[str, np.ndarray] | None = None,
                  book: catalog.Book | None = None) -> tuple["ExpressionRuntime", np.ndarray]:
    
    program = contract["entry_program"]
    thresholds = (dict(rolling_thresholds) if rolling_thresholds is not None else
                  _rolling_quantile_bindings(data, program, rolling_quantiles or {})
                  if uses_rolling_quantiles(contract) else None)
    runtime = ExpressionRuntime(
        data, thresholds=thresholds, precomputed_expressions=precomputed_expressions, book=book)
    signal = np.asarray(runtime.evaluate(program["signal"]), dtype=bool)
    warmup = int(program.get("warmup_ticks", 0))
    if warmup > 0:
        signal[:min(warmup, len(signal))] = False
    return runtime, signal


def declared_consistency(runtime: "ExpressionRuntime", program: Mapping[str, Any],
                         signal: np.ndarray) -> dict[str, Any] | None:
    
    declared = program.get("declared") or {}
    nodes, states = declared.get("claim_nodes") or [], declared.get("states") or {}
    if not nodes and not states:
        return None
    signal = np.asarray(signal, dtype=bool)
    warmup = min(int(program.get("warmup_ticks", 0)), len(signal))
    live = np.zeros(len(signal), dtype=bool)
    live[warmup:] = True
    out: dict[str, Any] = {"warmup_excluded_ticks": int(warmup)}
    if nodes:
        intended = np.ones(len(signal), dtype=bool)
        for node in nodes:
            intended &= np.asarray(runtime.evaluate(node), dtype=bool)
        actual, intended = signal[live], intended[live]
        out["matrix"] = {"TP": int((intended & actual).sum()), "FP": int((~intended & actual).sum()),
                         "FN": int((intended & ~actual).sum()), "TN": int((~intended & ~actual).sum())}
    if states:
        rows = {}
        for claim_id, state in states.items():
            values = np.asarray(runtime.evaluate(state["expression"]), dtype=float)
            ok = live & np.isfinite(values)
            on, off = values[ok & signal], values[ok & ~signal]
            rows[claim_id] = {
                "direction": str(state["direction"]),
                "n_true": int(len(on)), "sum_true": float(on.sum()), "sumsq_true": float((on * on).sum()),
                "median_true": float(np.median(on)) if len(on) else None,
                "n_false": int(len(off)), "sum_false": float(off.sum()), "sumsq_false": float((off * off).sum()),
                "median_false": float(np.median(off)) if len(off) else None,
            }
        out["states"] = rows
    return out


def aggregate_declared(parts: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    
    items = [p["declared"] for p in parts if p.get("declared")]
    if not items:
        return None
    out: dict[str, Any] = {"symbol_days": len(items)}
    matrices = [x["matrix"] for x in items if x.get("matrix")]
    if matrices:
        out["matrix"] = {k: int(sum(m[k] for m in matrices)) for k in ("TP", "FP", "FN", "TN")}
    claims: dict[str, dict[str, Any]] = {}
    for item in items:
        for claim_id, row in (item.get("states") or {}).items():
            a = claims.setdefault(claim_id, {"direction": row["direction"], "days": 0, "median_agree_days": 0,
                                             "n_true": 0, "sum_true": 0.0, "sumsq_true": 0.0,
                                             "n_false": 0, "sum_false": 0.0, "sumsq_false": 0.0})
            for k in ("n_true", "sum_true", "sumsq_true", "n_false", "sum_false", "sumsq_false"):
                a[k] += row[k]
            if row["median_true"] is not None and row["median_false"] is not None:
                a["days"] += 1
                shift = row["median_true"] - row["median_false"]
                a["median_agree_days"] += int((shift > 0) if row["direction"] == "high" else (shift < 0))
    for claim_id, a in claims.items():
        if a["n_true"] and a["n_false"]:
            mean_true, mean_false = a["sum_true"] / a["n_true"], a["sum_false"] / a["n_false"]
            var_true = max(a["sumsq_true"] / a["n_true"] - mean_true ** 2, 0.0)
            var_false = max(a["sumsq_false"] / a["n_false"] - mean_false ** 2, 0.0)
            pooled = float(np.sqrt((var_true + var_false) / 2))
            shift = mean_true - mean_false
            a["mean_true"], a["mean_false"] = mean_true, mean_false
            a["standardized_mean_diff"] = shift / pooled if pooled > 0 else None
            right = (shift > 0) if a["direction"] == "high" else (shift < 0)
            majority = a["days"] and a["median_agree_days"] * 2 > a["days"]
            a["verdict"] = "PASS" if right and majority else "FAIL"
        else:
            a["verdict"] = "NO_SIGNAL_TICKS"
    if claims:
        out["states"] = claims
    return out


def resolve_thresholds(
    program: Mapping[str, Any],
    cases: Sequence[tuple[str, Mapping[str, np.ndarray]]],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    
    result = deepcopy(dict(program))
    nodes = _unresolved_nodes(result["signal"])
    if not nodes:
        return result, []

    samples: dict[str, list[np.ndarray]] = {name: [] for name, _ in nodes}
    inputs = {name: node["input"] for name, node in nodes}
    ops = {name: str(node["op"]) for name, node in nodes}
    comparators = {name: _selector(node) for name, node in nodes}
    for case_id, data in cases:
        runtime = ExpressionRuntime(data)
        for name, expression in inputs.items():
            try:
                values = np.asarray(runtime.evaluate(expression), dtype=float)
            except Exception:
                continue
            finite = values[np.isfinite(values)]
            if len(finite):
                samples[name].append(finite)

    chosen: dict[str, float] = {}
    rows: list[dict[str, Any]] = []
    for name in sorted(samples):
        usable = [s for s in samples[name] if len(s)]
        if not usable:
            raise ValueError(f"{name} No Discovery observations to resolve")
        vector = np.concatenate(usable)
        quantile = QUANTILE_BY_SELECTOR[comparators[name]]
        value = float(np.quantile(vector, quantile))
        chosen[name] = value
        rows.append({"placeholder": name, "op": ops[name], "comparator": comparators[name],
                     "quantile": quantile, "value": value,
                     "observations": int(len(vector)), "cases": len(usable),
                     "uses_future_returns": False, "uses_oos": False})
    return _substitute(result, chosen), rows



THRESHOLD_ARGUMENTS = {op.op: op.thresholds for op in catalog.OPERATORS.values() if op.thresholds}

QUANTILE_BY_SELECTOR = {"<": 0.25, "<=": 0.25, ">": 0.75, ">=": 0.75, "==": 0.50,
                        "below": 0.25, "above": 0.75}


def _selector(node: Mapping[str, Any]) -> str:
    
    return str(node["direction"] if str(node["op"]) == "crossover" else node["comparator"])


def _unresolved_nodes(node: Any, out: list | None = None) -> list[tuple[str, Mapping[str, Any]]]:
    out = [] if out is None else out
    if isinstance(node, Mapping):
        for name in THRESHOLD_ARGUMENTS.get(str(node.get("op")), ()):
            value = node.get(name)
            if isinstance(value, str) and value.startswith(catalog.UNRESOLVED_PREFIX):
                out.append((value, node))
        for child in node.values():
            _unresolved_nodes(child, out)
    elif isinstance(node, list):
        for child in node:
            _unresolved_nodes(child, out)
    return out


def _substitute(node: Any, chosen: Mapping[str, float]) -> Any:
    if isinstance(node, Mapping):
        return {k: _substitute(v, chosen) for k, v in node.items()}
    if isinstance(node, list):
        return [_substitute(v, chosen) for v in node]
    if isinstance(node, str) and node in chosen:
        return chosen[node]
    return node


def contract_hash(contract: Mapping[str, Any]) -> str:
    


    return sha256_json({k: v for k, v in contract.items()
                        if k not in {"contract_sha256", "created_at"}})
