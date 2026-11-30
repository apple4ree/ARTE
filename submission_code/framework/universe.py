from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence

from .config import read_json, sha256_file


MEMBERS_PATH = Path(__file__).with_name("microstructure_cluster_core_members.json")
MEMBERS_SCHEMA = "microstructure_cluster_core_members.v1"


CACHED_MEMBERS_SHA256 = "1dc3b0cf996a94ccab92b1434813dbcd5292efb4c1af11bf1d8a18c6f3704b20"


@dataclass(frozen=True)
class Cluster:
    

    key: str
    label: str
    universe_size: int
    doc: str
    spread_bps: float
    ask_l1_depth: float
    rv_20t_bps: float





CLUSTERS: dict[str, Cluster] = {
    c.key: c for c in (
        Cluster("MK01", "high activity·high liquidity", 411,
                "fills·Many quote events and easier order handling. Low round-trip friction",
                spread_bps=9.64, ask_l1_depth=703.0, rv_20t_bps=8.75),
        Cluster("MK02", "fragile ask liquidity·low liquidity", 378,
                "sell 1 Thin quotes are sensitive to depletion. Low liquidity and activity",
                spread_bps=16.26, ask_l1_depth=84.25, rv_20t_bps=18.27),
        Cluster("MK03", "extreme volatility·extreme costs", 174,
                "Large short-term price moves and round-trip friction",
                spread_bps=51.98, ask_l1_depth=158.25, rv_20t_bps=66.38),
        Cluster("MK04", "low quote movement·moderate activity", 846,
                "Quote prices rarely move. activity·Liquidity is slightly above average",
                spread_bps=17.07, ask_l1_depth=243.5, rv_20t_bps=17.95),
        Cluster("MK05", "extreme quote movement·high activity", 85,
                "Quote prices are repriced very frequently. Deep displayed liquidity and high activity",
                spread_bps=8.88, ask_l1_depth=3576.0, rv_20t_bps=7.25),
        Cluster("MK06", "high costs·high volatility", 610,
                "High round-trip friction and short-term volatility. Frequent quote repricing",
                spread_bps=31.46, ask_l1_depth=148.75, rv_20t_bps=34.44),
        Cluster("MK07", "high liquidity·low quote movement", 164,
                "Easier order handling and infrequent quote-price movement",
                spread_bps=12.43, ask_l1_depth=1496.5, rv_20t_bps=8.33),
    )
}


def _groups() -> dict[str, list[str]]:
    payload = read_json(MEMBERS_PATH)
    if payload.get("schema") != MEMBERS_SCHEMA:
        raise ValueError(f"Universe-list schema differs: {payload.get('schema')}")
    return {str(key): [str(s) for s in value] for key, value in payload["groups"].items()}


def members(
    per_cluster: int | None = None,
    *,
    clusters: Sequence[str] | None = None,
) -> dict[str, list[str]]:
    
    groups = _groups()
    unknown = set(clusters or ()) - set(groups)
    if unknown:
        raise KeyError(f"Cluster absent from the list: {sorted(unknown)}")
    return {
        key: (list(value) if per_cluster is None else list(value)[: int(per_cluster)])
        for key, value in groups.items()
        if not clusters or key in clusters
    }


def symbols(
    per_cluster: int | None = None,
    *,
    clusters: Sequence[str] | None = None,
) -> tuple[str, ...]:
    
    flat: list[str] = []
    for value in members(per_cluster, clusters=clusters).values():
        flat.extend(value)
    return tuple(flat)


def cluster_of(symbol: str) -> str | None:
    
    for key, value in _groups().items():
        if str(symbol) in value:
            return key
    return None


def members_sha256() -> str:
    return sha256_file(MEMBERS_PATH)


def agent_vocabulary(clusters: Iterable[str] | None = None) -> list[dict[str, Any]]:
    
    counts = {key: len(value) for key, value in _groups().items()}
    return [
        {"cluster_id": c.key, "label": c.label, "doc": c.doc,
         "core_symbols": counts.get(c.key, 0), "universe_size": c.universe_size,
         "median_spread_bps": c.spread_bps, "median_ask_l1_depth": c.ask_l1_depth,
         "median_rv_20t_bps": c.rv_20t_bps}
        for c in sorted(CLUSTERS.values(), key=lambda x: x.key)
        if clusters is None or c.key in set(clusters)
    ]


def audit() -> dict[str, Any]:
    
    groups = _groups()
    digest = members_sha256()
    return {
        "clusters": sorted(groups),
        "core_symbols": {key: len(value) for key, value in sorted(groups.items())},
        "total_core_symbols": sum(len(value) for value in groups.values()),
        "described_only": sorted(set(CLUSTERS) - set(groups)),
        "listed_only": sorted(set(groups) - set(CLUSTERS)),
        "duplicate_symbols": sorted(
            symbol for symbol in {s for value in groups.values() for s in value}
            if sum(value.count(symbol) for value in groups.values()) > 1
        ),
        "members_sha256": digest,
        "matches_cache": digest == CACHED_MEMBERS_SHA256,
    }
