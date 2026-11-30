from __future__ import annotations

from pathlib import Path
from typing import Any, Sequence

import pandas as pd

from . import catalog
from .config import now_utc, read_json, write_json


STORE = Path(__file__).with_name("FeatureProfile")


OUTCOME_COLUMNS = (

    "best_ask_net_bps", "entry_queue_status", "entry_terminal_tick", "entry_fill_tick",
    "entry_wait_ticks", "entry_wait_seconds", "entry_queue_fraction",
    "entry_oracle_ask_tick", "entry_fill_before_oracle_ask",


    "execution_cohort", "entry_assumption", "exit_profile_id",
    "canonical_exit_net_bps", "canonical_exit_tick", "canonical_exit_reason",
    "holding_seconds", "outcome_observable", "anchor_source",
)
ANCHOR_COLUMNS = ("cohort", "cluster_id", "symbol", "date", "tick",
                  *OUTCOME_COLUMNS, "anchor_id")


def folder(cluster: str, symbol: str, date: str, root: Path = STORE) -> Path:
    
    day = str(date)
    return Path(root) / str(cluster) / str(symbol).zfill(6) / f"{day[4:6]}_{day[6:8]}"


def write(long: pd.DataFrame, anchors: pd.DataFrame, *, config: Any,
          root: Path = STORE, schema: str = "feature_profile_symbol_day.v1",
          metadata: dict[str, Any] | None = None) -> dict[str, Any]:
    
    outcome = anchors.reindex(columns=["anchor_id", *OUTCOME_COLUMNS])
    merged = long.merge(outcome, on="anchor_id", how="left")
    written = []
    for (cluster, symbol, date), part in merged.groupby(
            ["cluster_id", "symbol", "date"], sort=True):
        out = folder(cluster, symbol, date, root)
        out.mkdir(parents=True, exist_ok=True)
        part = part.sort_values(["anchor_id", "relative_time_ms"]).reset_index(drop=True)
        part.to_parquet(out / "profile.parquet", index=False)
        counts = part.drop_duplicates("anchor_id").cohort.value_counts()
        write_json(out / "meta.json", {
            "schema": str(schema),
            "created_at": now_utc(),
            "cluster_id": str(cluster), "symbol": str(symbol), "date": str(date),
            "anchors": int(part.anchor_id.nunique()),
            "cohorts": {str(k): int(v) for k, v in counts.items()},
            "relative_times_ms": sorted(int(v) for v in part.relative_time_ms.unique()),
            "catalog_hash": catalog.catalog_hash(),
            "profiler_config": {k: list(v) if isinstance(v, tuple) else v
                                for k, v in vars(config).items()},
            **dict(metadata or {}),
        })
        written.append({"cluster_id": str(cluster), "symbol": str(symbol),
                        "date": str(date), "rows": int(len(part))})
    manifest(root)
    return {"root": str(root), "written": len(written), "rows": int(len(merged)),
            "entries": written}


def manifest(root: Path = STORE) -> dict[str, Any]:
    
    entries = [dict(read_json(folder(c, s, d, root) / "meta.json"),
                    path=str(folder(c, s, d, root)))
               for c, s, d in available(root)]
    payload = {
        "schema": "feature_profile_store.v1",
        "created_at": now_utc(),
        "catalog_hash": catalog.catalog_hash(),
        "layout": "<stock universe>/<stock>/<MM_DD>",
        "symbol_days": len(entries),
        "clusters": sorted({e["cluster_id"] for e in entries}),
        "symbols": sorted({e["symbol"] for e in entries}),
        "dates": sorted({e["date"] for e in entries}),
        "anchors": sum(int(e["anchors"]) for e in entries),
        "entries": entries,
    }
    write_json(Path(root) / "manifest.json", payload)
    return payload


def available(root: Path = STORE) -> list[tuple[str, str, str]]:
    
    root = Path(root)
    if not root.is_dir():
        return []
    return sorted(
        (cluster.name, symbol.name, str(read_json(day / "meta.json")["date"]))
        for cluster in root.iterdir() if cluster.is_dir()
        for symbol in cluster.iterdir() if symbol.is_dir()
        for day in symbol.iterdir() if (day / "meta.json").exists())


def read(clusters: Sequence[str] | None = None, symbols: Sequence[str] | None = None,
         dates: Sequence[str] | None = None,
         root: Path = STORE) -> tuple[pd.DataFrame, pd.DataFrame]:
    
    keep = available(root)
    if clusters is not None:
        want = {str(c) for c in clusters}
        keep = [t for t in keep if t[0] in want]
    if symbols is not None:
        want = {str(s).zfill(6) for s in symbols}
        keep = [t for t in keep if t[1] in want]
    if dates is not None:
        want = {str(d) for d in dates}
        keep = [t for t in keep if t[2] in want]
    if not keep:
        raise FileNotFoundError(
            f"No matching storage cell: clusters={clusters} symbols={symbols} dates={dates}")
    merged = pd.concat(
        [pd.read_parquet(folder(c, s, d, root) / "profile.parquet") for c, s, d in keep],
        ignore_index=True)
    for column in OUTCOME_COLUMNS:
        if column not in merged:
            merged[column] = pd.NA
    anchors = merged.drop_duplicates("anchor_id")[list(ANCHOR_COLUMNS)].reset_index(drop=True)
    long = merged.drop(columns=[column for column in OUTCOME_COLUMNS if column in merged]).reset_index(drop=True)
    return long, anchors


def feature_columns(long: pd.DataFrame) -> tuple[str, ...]:
    
    return tuple(c for c in long.columns if c in catalog.FEATURES)
