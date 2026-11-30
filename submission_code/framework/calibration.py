from __future__ import annotations

import dataclasses
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd

from . import capability as C, catalog, contract, data as tickdata
from .config import TICK_ROOT, sha256_json


THRESHOLD_KINDS = (catalog.THRESHOLD_LITERAL,
                   catalog.THRESHOLD_PRIOR_VALID_DAY_SYMBOL_QUANTILE,
                   catalog.THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE)


PARAMETER_LOCKED = "PARAMETER_LOCKED"


PARAMETER_LOCKED_SINGLE_DAY = "PARAMETER_LOCKED_SINGLE_DAY"


PARAMETER_LOCK_STATUSES = (PARAMETER_LOCKED, PARAMETER_LOCKED_SINGLE_DAY)



@dataclass(frozen=True)
class SearchConfig:
    

    parameter: str | None = None
    feature: str = "book_imbalance"
    threshold_kind: str = catalog.THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE

    grid: tuple[float, ...] = (0.50, 0.60, 0.70, 0.80, 0.90, 0.95)

    min_calibration_obs: int = 100

    quantile_method: str = "higher"
    calibration_scope: str = "SYMBOL"
    calibration_reference: str = "PREVIOUS_100_TICKS_SAME_SYMBOL_DAY"

    min_pairs: int = 100
    bootstrap: int = 1000
    seed: int = 0
    null_value: float = 0.5
    primary_metric: str = "MATCHED_FUTURE_PATH_ADVANTAGE"
    response: str = "max_net_bps_s30"

    controls: tuple[str, ...] = ("vol_flow", "spread_bps", "pre_move_bps")

    direction: str = "HIGHER"


    state_definitions: tuple[tuple[str, str, str], ...] = ()

    expression: Mapping[str, Any] | None = None

    def __post_init__(self) -> None:
        if self.parameter is None:
            prefix = "q" if self.is_quantile else "literal"
            object.__setattr__(self, "parameter", f"{prefix}_{self.feature}")
        if self.threshold_kind not in THRESHOLD_KINDS:
            raise ValueError(f"Unknown threshold source: {self.threshold_kind!r}")
        if not self.grid:
            raise ValueError("threshold grid is empty")
        if not all(math.isfinite(float(value)) for value in self.grid):
            raise ValueError("threshold grid must contain only finite numbers")
        if self.is_quantile and not all(0.0 <= float(value) < 1.0 for value in self.grid):
            raise ValueError("quantile q must be 0 at least less than 1")
        states = self.state_definitions or ((str(self.feature), str(self.direction),
                                             str(self.parameter)),)
        if len({name for _feature, _direction, name in states}) != len(states):
            raise ValueError("composite Search parameter Duplicate name")
        if any(feature not in catalog.FEATURES or direction not in ("HIGHER", "LOWER")
               or not name for feature, direction, name in states):
            raise ValueError("composite Search state Invalid definition")

    @property
    def is_quantile(self) -> bool:
        return self.threshold_kind in {
            catalog.THRESHOLD_PRIOR_VALID_DAY_SYMBOL_QUANTILE,
            catalog.THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
        }

    @property
    def is_rolling_quantile(self) -> bool:
        return self.threshold_kind == catalog.THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE

    @property
    def lower(self) -> bool:
        return str(self.direction).upper() == "LOWER"

    @property
    def states(self) -> tuple[tuple[str, str, str], ...]:
        return self.state_definitions or ((str(self.feature), str(self.direction),
                                           str(self.parameter)),)

    @property
    def independent_state_quantiles(self) -> bool:
        
        return False

    def candidate_id(self, value: float) -> str:
        
        return f"q_{float(value):.2f}"

    def tail(self, quantile: float) -> float:
        
        if not self.is_quantile:
            raise ValueError("literal threshold contains quantile tail is missing")
        return (1.0 - float(quantile)) if self.lower else float(quantile)

    @property
    def max_quantile(self) -> float:
        return max(self.grid)

    def derived_min_obs(self) -> int:
        
        if not self.is_quantile:
            return 0
        if self.is_rolling_quantile:
            return contract.ROLLING_QUANTILE_WINDOW
        return int(math.ceil(10 / (1 - self.max_quantile)))


def threshold_column(value: float, config: SearchConfig, parameter: str | None = None) -> str:
    
    base = f"q{float(value):.2f}" if config.is_quantile else f"literal_{float(value):.12g}"

    if parameter is not None and len(config.states) > 1:
        return f"{parameter}__{base}"
    return base


def config_for(spec: Mapping[str, Any],
               base: "SearchConfig | None" = None) -> "SearchConfig":
    
    base = base or SearchConfig()
    allowed = list((spec.get("search_boundary") or {}).get("allowed_parameters") or [])
    invariants = spec.get("semantic_invariants") or {}
    if len(allowed) > 1 or invariants.get("operational_expression") is not None:
        states = []
        for item in allowed:
            features = list(item.get("features") or [item.get("feature")])
            if len(features) != 1 or features[0] not in catalog.FEATURES:
                raise ValueError("Search each threshold must be Catalog feature must correspond to exactly one")
            direction = str(item.get("direction") or invariants.get("direction") or "")
            states.append((str(features[0]), direction, str(item.get("name") or "")))
        source = dict(allowed[0].get("threshold_source") or {})
        if any((item.get("threshold_source") or {}).get("kind", source.get("kind")) !=
               source.get("kind") for item in allowed):
            raise ValueError("Search must be threshold source can share only one")
        kind = str(source.get("kind") or base.threshold_kind)
        grid = tuple(float(value) for value in source.get("grid") or base.grid)
        features = {feature for feature, _direction, _parameter in states}
        context = invariants.get("context_feature") or invariants.get("rejected_context_feature")
        controls = [c for c in (context, "spread_bps", "pre_move_bps")
                    if c and c not in features]
        return dataclasses.replace(base, parameter=states[0][2], feature=states[0][0],
                                   direction=states[0][1], threshold_kind=kind, grid=grid,
                                   controls=tuple(dict.fromkeys(controls)),
                                   state_definitions=(tuple(states) if len(states) > 1 else ()),
                                   expression=dict(spec.get("signal_template") or {}))
    feature = invariants.get("canonical_feature")
    if not feature:
        node = (spec.get("signal_template") or {}).get("input") or {}
        feature = node.get("primitive_id")
    if not feature:
        return base
    context = (invariants.get("context_feature")
               or invariants.get("rejected_context_feature"))


    controls = [c for c in (context, "spread_bps", "pre_move_bps")
                if c and c != feature]
    source = ((spec.get("signal_template") or {}).get("_parameter") or
              {}).get("threshold_source") or {}
    kind = str(source.get("kind") or base.threshold_kind)
    grid = tuple(float(value) for value in source.get("grid") or base.grid)
    parameter_prefix = "q" if kind in {
        catalog.THRESHOLD_PRIOR_VALID_DAY_SYMBOL_QUANTILE,
        catalog.THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE,
    } else "literal"
    return dataclasses.replace(base, parameter=f"{parameter_prefix}_{feature}", feature=str(feature),
                               threshold_kind=kind, grid=grid,
                               controls=tuple(dict.fromkeys(controls)),
                               direction=str(invariants.get("direction") or "HIGHER"))


def previous_real_trading_day(date: str, calendar: Sequence[str]) -> str | None:
    
    earlier = [d for d in calendar if d < date]
    return max(earlier) if earlier else None


def trading_calendar(root: Path = TICK_ROOT) -> list[str]:
    return [d for d in tickdata.available_dates(root) if d not in C.NOT_REAL_DATES]


def calibrate(symbol: str, date: str, config: SearchConfig,
              calendar: Sequence[str], root: Path = TICK_ROOT) -> dict[str, Any]:
    
    prior = previous_real_trading_day(date, calendar) if (
        config.is_quantile and not config.is_rolling_quantile) else None
    row: dict[str, Any] = {"symbol": symbol, "date": date, "reference_date": prior,
                           "eligible": False, "reason": None, "observations": 0,
                           "window_ticks": (contract.ROLLING_QUANTILE_WINDOW
                                            if config.is_rolling_quantile else None)}
    for value in config.grid:
        row[threshold_column(value, config)] = float("nan")
    if not config.is_quantile:
        row["eligible"] = True
        for value in config.grid:
            row[threshold_column(value, config)] = float(value)
        return row
    if config.is_rolling_quantile:
        try:
            arrays, _ = tickdata.load(symbol, date, root)
        except (FileNotFoundError, tickdata.InsufficientQuoteData) as error:
            row["reason"] = f"current day tick cannot be read: {error}"
            return row
        book = catalog.Book(arrays)
        values = catalog.compute_features((config.feature,), book).get(config.feature)
        if values is None:
            availability = {item.feature: item for item in catalog.feature_availability(book.capabilities)}
            detail = availability.get(config.feature)
            row["reason"] = ((detail.reason if detail is not None else None)
                             or f"feature cannot be computed: {config.feature}")
            return row
        values = np.asarray(values, dtype=float)
        row["observations"] = int(np.isfinite(values).sum())



        window = contract.ROLLING_QUANTILE_WINDOW
        valid = np.isfinite(values)
        consecutive = (np.convolve(valid.astype(np.int16), np.ones(window, dtype=np.int16),
                                   mode="valid") if len(values) >= window else np.array([], dtype=np.int16))
        if len(values) <= window or not np.any(consecutive[:-1] == window):
            row["reason"] = f"preceding {contract.ROLLING_QUANTILE_WINDOW} tick consecutive observations are unavailable"
            return row
        row["eligible"] = True

        for quantile in config.grid:
            row[threshold_column(quantile, config)] = float(quantile)
        return row
    if prior is None:
        row["reason"] = "The preceding trading day is absent from the dataset"
        return row
    try:
        arrays, _ = tickdata.load(symbol, prior, root)
    except (FileNotFoundError, tickdata.InsufficientQuoteData) as error:
        row["reason"] = f"Cannot read the previous day: {error}"
        return row

    values = catalog.FEATURES[config.feature].compute(catalog.Book(arrays))
    finite = np.asarray(values, dtype=float)
    finite = finite[np.isfinite(finite)]
    row["observations"] = int(len(finite))
    if len(finite) < config.min_calibration_obs:
        row["reason"] = (f"Previous-day observations {len(finite)} count "
                         f"{config.min_calibration_obs} below")
        return row

    row["eligible"] = True
    method = "lower" if config.lower else config.quantile_method
    for quantile in config.grid:
        row[threshold_column(quantile, config)] = float(
            np.quantile(finite, config.tail(quantile), method=method))
    return row


def _state_config(config: SearchConfig, state: tuple[str, str, str]) -> SearchConfig:
    
    feature, direction, parameter = state
    return dataclasses.replace(config, feature=feature, direction=direction,
                               parameter=parameter, state_definitions=(), expression=None)


def calibration_table(symbols: Sequence[str], dates: Sequence[str],
                      config: SearchConfig, root: Path = TICK_ROOT,
                      anchor_cache_root: Path | None = None) -> pd.DataFrame:
    
    if len(config.states) > 1:
        tables: list[pd.DataFrame] = []
        for state in config.states:
            feature, _direction, parameter = state
            part = calibration_table(symbols, dates, _state_config(config, state), root,
                                     anchor_cache_root=anchor_cache_root)
            rename = {threshold_column(q, config): threshold_column(q, config, parameter)
                      for q in config.grid}
            part = part.rename(columns=rename).rename(columns={
                "eligible": f"eligible__{parameter}",
                "reason": f"reason__{parameter}",
                "observations": f"observations__{parameter}",
            })
            tables.append(part)
        keys = ["symbol", "date", "reference_date"]
        merged = tables[0]
        for part in tables[1:]:
            merged = merged.merge(part, on=keys, how="outer", validate="one_to_one")
        eligible_columns = [f"eligible__{parameter}" for _feature, _direction, parameter in config.states]
        reason_columns = [f"reason__{parameter}" for _feature, _direction, parameter in config.states]
        merged["eligible"] = merged[eligible_columns].fillna(False).all(axis=1)
        merged["reason"] = merged.apply(
            lambda row: "; ".join(
                str(row[name]) for name in reason_columns
                if pd.notna(row.get(name)) and str(row.get(name)).strip()), axis=1)
        merged.loc[merged["reason"] == "", "reason"] = None
        merged["observations"] = merged[[f"observations__{p}" for _f, _d, p in config.states]].min(axis=1)
        return merged
    if config.is_rolling_quantile and anchor_cache_root is not None:
        from .modules import search_anchor_cache
        return search_anchor_cache.calibration(anchor_cache_root, dates, symbols, config)
    calendar = trading_calendar(root)
    rows = [calibrate(symbol, date, config, calendar, root)
            for date in dates for symbol in symbols]
    return pd.DataFrame(rows)


def parameter_values_for_table(table: pd.DataFrame, quantile: float,
                               config: SearchConfig) -> dict[str, dict[str, float]]:
    
    values: dict[str, dict[str, float]] = {}
    usable = table.loc[table["eligible"].astype(bool)]
    for _, row in usable.iterrows():
        state_values = ({parameter: float(quantile)
                         for _feature, _direction, parameter in config.states}
                        if config.is_rolling_quantile else {
                            parameter: float(row[threshold_column(quantile, config, parameter)])
                            for _feature, _direction, parameter in config.states})
        values[f"{row['symbol']}:{row['date']}"] = state_values
    return values


def threshold_source(config: SearchConfig, value: float | None = None) -> dict[str, Any]:
    
    source: dict[str, Any] = {"kind": config.threshold_kind}
    if value is not None:
        source["q" if config.is_quantile else "value"] = float(value)
    return source


def amend_specification(spec: Mapping[str, Any],
                        config: SearchConfig = SearchConfig()) -> dict[str, Any]:
    
    amended = {k: v for k, v in spec.items() if k != "specification_sha256"}



    if len(config.states) > 1 or (spec.get("semantic_invariants") or {}).get("operational_expression") is not None:
        boundary = {k: v for k, v in spec["search_boundary"].items()}
        sources = {name: threshold_source(config) for _feature, _direction, name in config.states}
        boundary["allowed_parameters"] = [{**dict(item), "threshold_source": sources[str(item["name"])]}
                                          for item in boundary.get("allowed_parameters") or []]
        amended["search_boundary"] = boundary
        amended["parameterization"] = {
            "changed_from": "unresolved joint thresholds",
            "changed_to": ("state-local prior-100-tick percentile with one shared q"
                           if config.is_rolling_quantile else
                           "state-local previous-day percentile with one shared q"),
            "why": ("each feature uses the current tick excluding its current observation, using its preceding 100 tick distribution for calibration, "
                    "one q select only to fix a shared extremity level for the composite expression"
                    if config.is_rolling_quantile else
                    "each feature is calibrated on its own previous-day distribution, one q select only for the composite expression "
                    "fix a shared extremity level"),
            "search_dimension": 1,
            "joint_parameters": [name for _feature, _direction, name in config.states],
            "note": "feature per q Do not open a combination grid. This would increase the search dimension even within the same Grounding AST within "
                    "the search dimension increases",
        }
        amended["specification_sha256"] = sha256_json(
            {k: v for k, v in amended.items() if k != "created_at"})[:16]
        return amended
    template = dict(spec["signal_template"])
    parameter = dict(template["_parameter"])
    template["value"] = f"{catalog.UNRESOLVED_PREFIX}{config.parameter}"
    source = threshold_source(config)
    if config.is_quantile:
        parameter_type = "percentile"
        meaning = (f"for that stock **current tick excluding the current observation, the preceding 100 tick** {config.feature} distribution "
                   "quantile cutoff above which 'high' is defined"
                   if config.is_rolling_quantile else
                   "for that stock **previous day** quantile cutoff in the distribution 'high' is defined. "
                   "Even if the value changes 'higher values imply a better subsequent execution path' the claim remains unchanged")
        runtime_value = (f"theta(symbol, date, tick) = preceding 100 tick {config.feature} of q quantile"
                         if config.is_rolling_quantile else
                         f"theta(symbol, date) = previous day {config.feature} of q quantile")
    else:
        parameter_type = "literal"
        meaning = "all stocks·use the same raw value across dates 'high' the cutoff called"
        runtime_value = "theta(symbol, date) = locked literal value"
    parameter.update({
        "name": config.parameter,
        "type": parameter_type,
        "threshold_source": source,
        "meaning": meaning,
        "derived_runtime_value": runtime_value,
    })
    template["_parameter"] = parameter
    amended["signal_template"] = template

    boundary = {k: v for k, v in spec["search_boundary"].items()}
    boundary["allowed_parameters"] = [{
        "name": config.parameter, "status": catalog.SEARCHABLE,
        "feature": config.feature, "meaning": parameter["meaning"],
        "threshold_source": source}]
    forbidden = list(boundary["forbidden_parameters"])
    if config.is_quantile:
        forbidden += [
            {"axis": "raw-value threshold", "why": "Searching both quantile and raw-value thresholds and choosing the better "
                                        "also searches the parameterization itself"},
            {"axis": "calibration period", "why": ("preceding 100 tick Keep the window fixed. longer·or shorter windows "
                                        "Do not change after seeing results" if config.is_rolling_quantile else
                                       "Skip if the previous day is unavailable. Falling back to an older date "
                                       "stock-would change the calibration period across stock-days")},
            {"axis": "quantile computation method", "why": "Changing interpolation after seeing results also constitutes search"},
        ]
    else:
        forbidden += [
            {"axis": "quantile calibration", "why": "Searching both fixed values and quantiles and choosing the better "
                                      "when selecting threshold source also searches this itself"},
        ]
    boundary["forbidden_parameters"] = forbidden
    amended["search_boundary"] = boundary
    amended["parameterization"] = (
        {"changed_from": "raw numeric threshold",
         "changed_to": ("symbol-local prior-100-tick percentile"
                        if config.is_rolling_quantile else "symbol-local previous-day percentile"),
         "why": "The same raw value has different meanings across stocks. filters stock size rather than market state "
                "becomes a filter",
         "search_dimension": 1,
         "note": "Quantile transformation does not eliminate overfitting. A coarse grid·a ban on expanding the search·"
                 "and checks on new data address that"}
        if config.is_quantile else
        {"changed_from": "unresolved threshold",
         "changed_to": "fixed literal",
         "why": "Select one raw-value candidate and use it on all stocks·and dates unchanged",
         "search_dimension": 1,
         "note": "Fixed values and previous-day quantiles are different threshold source types. within the same comparison "
                 "Do not evaluate both"})
    amended["specification_sha256"] = sha256_json(
        {k: v for k, v in amended.items() if k != "created_at"})[:16]
    return amended
