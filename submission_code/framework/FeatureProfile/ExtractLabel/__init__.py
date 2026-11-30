from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable

import pandas as pd

from ... import data as tickdata
from ...config import FEE_BPS, TICK_ROOT
from .extract import (
    PATH_SCHEMA, REGION_SCHEMA, REGION_COLUMNS, STANDARD_HORIZONS, HorizonSpec,
    fill_short_false_gaps, fill_short_false_gaps_dual, find_contiguous_runs,
    packed_time_to_us, path_labels, regions,
)
from .quality import (
    CLEAN_SAFE, OUTCOME_NAMES, QUALITY_REGION_COLUMNS, QUALITY_REGION_SCHEMA,
    QualityContract, classify_outcomes, clean_safe, quality_regions,
)

__all__ = [
    "PATH_SCHEMA", "REGION_SCHEMA", "REGION_COLUMNS", "STANDARD_HORIZONS", "HorizonSpec",
    "DEFAULT_CONTRACT", "fill_short_false_gaps", "fill_short_false_gaps_dual",
    "find_contiguous_runs", "packed_time_to_us", "path_labels", "regions", "extract",
    "QUALITY_REGION_SCHEMA", "QUALITY_REGION_COLUMNS", "OUTCOME_NAMES", "CLEAN_SAFE",
    "QualityContract", "classify_outcomes", "quality_regions", "clean_safe",
    "extract_quality",
]


DEFAULT_CONTRACT = {
    "fee_bps_rt": FEE_BPS,
    "tradeable_edge_bps": 0.0,
    "min_run_ticks": 5,
    "max_gap_ticks": 2,
}


def extract(symbol: str, date: str, *,
            horizons: Iterable[HorizonSpec] = STANDARD_HORIZONS,
            root: Path = TICK_ROOT,
            **contract: Any) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    
    rule = {**DEFAULT_CONTRACT, **contract}
    arrays, path = tickdata.load(symbol, date, root)
    labels = path_labels(arrays, horizons)
    frame, summaries = regions(labels, horizons, **rule)
    return labels, frame, {"symbol": str(symbol), "date": str(date),
                           "source": str(path), "ticks": int(len(labels)),
                           "contract": rule, "horizons": summaries}


def extract_quality(symbol: str, date: str, *,
                    horizons: Iterable[HorizonSpec] = STANDARD_HORIZONS,
                    contract: QualityContract | None = None,
                    apply_clean_safe: bool = True,
                    root: Path = TICK_ROOT
                    ) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    
    rule = contract or QualityContract()
    arrays, path = tickdata.load(symbol, date, root)
    labels = path_labels(arrays, horizons)
    frame, summaries = quality_regions(labels, horizons, rule)
    meta: dict[str, Any] = {"symbol": str(symbol), "date": str(date),
                            "source": str(path), "ticks": int(len(labels)),
                            "contract": rule.as_dict(), "horizons": summaries,
                            "clean_safe": None}
    if apply_clean_safe and len(frame):
        before = len(frame)
        frame = clean_safe(frame.assign(fee_bps_rt=rule.fee_bps_rt))
        meta["clean_safe"] = {"rule": dict(CLEAN_SAFE),
                              "before": before, "after": int(len(frame))}
    return labels, frame, meta
