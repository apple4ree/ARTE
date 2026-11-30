from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Sequence

import pandas as pd

from .. import evidence, featureprofile, profit
from ..config import PROFIT_CACHE, TICK_ROOT


@dataclass(frozen=True)
class ProfileSelection:
    clusters: tuple[str, ...]
    symbols: tuple[str, ...] = ()
    dates: tuple[str, ...] = ()
    store: Path = featureprofile.STORE
    discovery_profit_root: Path | None = None
    profile_kind: str = "legacy_oracle"

    def as_input(self) -> dict[str, Any]:
        value = asdict(self)
        value["store"] = str(self.store)
        value["discovery_profit_root"] = (
            str(self.discovery_profit_root) if self.discovery_profit_root is not None else None)
        return value


def load(selection: ProfileSelection) -> tuple[pd.DataFrame, pd.DataFrame]:
    
    if not selection.clusters:
        raise ValueError("at least one cluster must be specified")
    return featureprofile.read(
        clusters=selection.clusters,
        symbols=selection.symbols or None,
        dates=selection.dates or None,
        root=Path(selection.store),
    )


def materialize_execution_aligned(selection: ProfileSelection, output: Path, *,
                                    root: Path = TICK_ROOT, config: Any = None) -> dict[str, Any]:
    
    if len(selection.clusters) != 1 or not selection.symbols or not selection.dates:
        raise ValueError("execution-aligned Profile is cluster one and symbols/dates must be specified")
    from .. import execution_profile
    active = execution_profile.ExecutionProfileConfig() if config is None else config
    result = execution_profile.materialize(
        str(selection.clusters[0]), selection.symbols, selection.dates, Path(output),
        config=active, root=Path(root))
    return {**result, "selection": selection.as_input()}


def materialize(selection: ProfileSelection, output: Path, *, root: Path = TICK_ROOT,
                profit_root: Path = PROFIT_CACHE,
                config: evidence.ProfilerConfig = evidence.ProfilerConfig()) -> dict[str, Any]:
    
    if str(selection.profile_kind) == "execution_aligned":
        return materialize_execution_aligned(selection, output, root=Path(root))
    if str(selection.profile_kind) != "legacy_oracle":
        raise ValueError(f"Unknown profile_kind: {selection.profile_kind}")
    if len(selection.clusters) != 1 or not selection.symbols or not selection.dates:
        raise ValueError("experiment Profile is cluster one and stocks·Specify Discovery dates")
    cluster = str(selection.clusters[0])
    symbols = tuple(str(symbol).zfill(6) for symbol in selection.symbols)
    dates = tuple(str(date) for date in selection.dates)
    for symbol in symbols:
        for date in dates:
            profit.materialize(cluster, symbol, date, root=Path(profit_root), tick_root=Path(root))
    anchors, notes = evidence.build_anchors(
        config, clusters=(cluster,), symbols=symbols, dates=dates, root=Path(root),
        profit_root=Path(profit_root))
    found = {(str(symbol), str(date)) for symbol, date in
             anchors[["symbol", "date"]].drop_duplicates().to_numpy()}
    expected = {(symbol, date) for symbol in symbols for date in dates}
    missing = sorted(expected - found)
    if missing:
        raise ValueError(f"quality discovery sample central stock without-days: {missing}")
    long = evidence.profile_anchors(anchors, config, root=Path(root))
    result = featureprofile.write(long, anchors, config=config, root=Path(output))
    return {**result, "anchors": int(len(anchors)), "notes": notes,
            "selection": selection.as_input(), "profit_root": str(profit_root)}
