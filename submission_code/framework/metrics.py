from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd

from .ledger import CENSORED, FILLED, UNFILLED


TIE = 1e-9


@dataclass(frozen=True)
class Metrics:
    

    decisions: int
    scorable: int
    fills: int
    censored: int
    unfilled: int
    blocked_ticks: int
    signal_ticks: int
    episodes: int
    total_net_bps: float
    total_gross_bps: float
    days: int
    symbols: int


    fill_bps_std: float = 0.0
    fill_bps_cluster_se: float = 0.0
    clusters: int = 0
    exact: bool = True


    @staticmethod
    def _ratio(numerator: float, denominator: int) -> float | None:
        
        return float(numerator) / denominator if denominator else None

    @property
    def bps_per_decision(self) -> float | None:
        
        return self._ratio(self.total_net_bps, self.scorable)

    @property
    def bps_per_fill(self) -> float | None:
        
        return self._ratio(self.total_net_bps, self.fills)

    @property
    def bps_per_day(self) -> float | None:
        
        return self._ratio(self.total_net_bps, self.days)

    @property
    def fill_bps_t(self) -> float | None:
        
        if not self.fills or self.fill_bps_cluster_se <= 0.0:
            return None
        return float((self.bps_per_fill or 0.0) / self.fill_bps_cluster_se)

    @property
    def legacy_bps_per_attempt(self) -> float | None:
        
        return self._ratio(self.total_net_bps, self.signal_ticks)

    @property
    def decisions_per_episode(self) -> float | None:
        
        return self._ratio(self.decisions, self.episodes)

    @property
    def blocked_ratio(self) -> float | None:
        
        return self._ratio(self.blocked_ticks, self.signal_ticks)

    @property
    def positive(self) -> bool:
        
        return bool(self.scorable and self.total_net_bps > 0.0
                    and (self.bps_per_decision or 0.0) > 0.0)

    def as_dict(self) -> dict[str, Any]:
        
        return {
            **asdict(self),
            "bps_per_decision": self.bps_per_decision,
            "bps_per_fill": self.bps_per_fill,
            "bps_per_day": self.bps_per_day,
            "fill_bps_t": self.fill_bps_t,
            "legacy_bps_per_attempt": self.legacy_bps_per_attempt,
            "decisions_per_episode": self.decisions_per_episode,
            "blocked_ratio": self.blocked_ratio,
            "positive": self.positive,
        }


EMPTY = Metrics(0, 0, 0, 0, 0, 0, 0, 0, 0.0, 0.0, 0, 0)


def _partition_totals(manifest: Mapping[str, Any], contract_id: str | None,
                      keys: set[tuple[str, str]] | None = None) -> dict[str, int]:
    
    out = {"raw_signal_ticks": 0, "signal_episodes": 0, "blocked_signal_ticks": 0}
    for part in manifest.get("by_partition", []):
        if contract_id is not None and part["contract_id"] != contract_id:
            continue
        if keys is not None and (part["symbol"], part["date"]) not in keys:
            continue
        for key in out:
            out[key] += int(part.get(key, 0))
    return out


def measure(frame: pd.DataFrame, manifest: Mapping[str, Any],
            contract_id: str | None = None) -> Metrics:
    
    if contract_id is not None and len(frame):
        frame = frame.loc[frame["contract_id"].eq(contract_id)]
    if not len(frame):
        return Metrics(**{**asdict(EMPTY), **_totals_to_fields(_partition_totals(manifest, contract_id))})

    status = frame["status"].to_numpy()
    filled = status == FILLED
    net = pd.to_numeric(frame.get("net_bps"), errors="coerce").to_numpy(dtype=float) \
        if "net_bps" in frame.columns else np.zeros(len(frame))
    gross = pd.to_numeric(frame.get("gross_bps"), errors="coerce").to_numpy(dtype=float) \
        if "gross_bps" in frame.columns else np.zeros(len(frame))
    totals = _partition_totals(manifest, contract_id)
    return Metrics(
        decisions=int(len(frame)),
        scorable=int((filled | (status == UNFILLED)).sum()),
        fills=int(filled.sum()),
        censored=int((status == CENSORED).sum()),
        unfilled=int((status == UNFILLED).sum()),
        blocked_ticks=totals["blocked_signal_ticks"],
        signal_ticks=totals["raw_signal_ticks"],
        episodes=totals["signal_episodes"],
        total_net_bps=float(np.nansum(net[filled])),
        total_gross_bps=float(np.nansum(gross[filled])),
        days=int(frame["date"].nunique()),
        symbols=int(frame["symbol"].nunique()),
        **_fill_dispersion(frame, filled, net),
    )


def _fill_dispersion(frame: pd.DataFrame, filled: np.ndarray,
                     net: np.ndarray) -> dict[str, float | int]:
    
    values = net[filled]
    good = np.isfinite(values)
    if good.sum() < 2:
        return {"fill_bps_std": 0.0, "fill_bps_cluster_se": 0.0, "clusters": int(good.sum())}
    rows = frame.loc[filled].loc[good]
    groups = rows.groupby(["symbol", "date"], observed=True)["net_bps"]
    means, sizes = groups.mean().to_numpy(dtype=float), groups.size().to_numpy(dtype=float)
    clusters = len(means)
    if clusters < 2:
        return {"fill_bps_std": float(values[good].std(ddof=1)),
                "fill_bps_cluster_se": 0.0, "clusters": clusters}

    weights = sizes / sizes.sum()
    overall = float(np.average(means, weights=weights))
    variance = float(np.sum((weights ** 2) * ((means - overall) ** 2))) * clusters / (clusters - 1)
    return {"fill_bps_std": float(values[good].std(ddof=1)),
            "fill_bps_cluster_se": float(np.sqrt(max(variance, 0.0))),
            "clusters": clusters}


def _totals_to_fields(totals: Mapping[str, int]) -> dict[str, int]:
    return {"blocked_ticks": totals["blocked_signal_ticks"],
            "signal_ticks": totals["raw_signal_ticks"],
            "episodes": totals["signal_episodes"]}


def measure_masked(frame: pd.DataFrame, keep: np.ndarray,
                   manifest: Mapping[str, Any], contract_id: str | None = None) -> Metrics:
    
    if contract_id is not None and len(frame):
        mask = frame["contract_id"].eq(contract_id).to_numpy()
        frame, keep = frame.loc[mask], np.asarray(keep, dtype=bool)[mask]
    keep = np.asarray(keep, dtype=bool)
    if not len(frame):
        return Metrics(**{**asdict(EMPTY), **_totals_to_fields(_partition_totals(manifest, contract_id)),
                          "exact": False})

    ordered = frame.assign(_keep=keep).sort_values(["symbol", "date", "entry_tick"])
    kept = ordered.loc[ordered["_keep"]]
    if not len(kept):
        return Metrics(**{**asdict(EMPTY), **_totals_to_fields(_partition_totals(manifest, contract_id)),
                          "exact": False})


    partition = pd.factorize(pd.MultiIndex.from_frame(kept[["symbol", "date"]]), sort=False)[0]
    entry = kept["entry_tick"].to_numpy(dtype=np.int64)
    exit_tick = kept["exit_tick"].to_numpy(dtype=np.int64)
    status = kept["status"].to_numpy()
    net = pd.to_numeric(kept["net_bps"], errors="coerce").to_numpy(dtype=float)
    gross = pd.to_numeric(kept["gross_bps"], errors="coerce").to_numpy(dtype=float)

    decisions = fills = censored = 0
    total_net = total_gross = 0.0
    current, available = -1, -1
    for index in range(len(kept)):
        if partition[index] != current:
            current, available = int(partition[index]), -1
        if entry[index] < available:
            continue
        decisions += 1
        if status[index] == FILLED and np.isfinite(net[index]):
            fills += 1
            total_net += float(net[index])
            total_gross += float(gross[index]) if np.isfinite(gross[index]) else 0.0
            available = int(exit_tick[index]) + 1
        else:
            censored += 1
    totals = _partition_totals(manifest, contract_id)
    return Metrics(
        decisions=decisions, scorable=fills, fills=fills, censored=censored, unfilled=0,
        blocked_ticks=totals["blocked_signal_ticks"],
        signal_ticks=int(keep.sum()),
        episodes=int(kept["episode_index"].nunique()),
        total_net_bps=total_net, total_gross_bps=total_gross,
        days=int(kept["date"].nunique()), symbols=int(kept["symbol"].nunique()),
        exact=False)


def measure_masked_screening(frame: pd.DataFrame, keep: np.ndarray,
                             manifest: Mapping[str, Any], contract_id: str | None = None) -> Metrics:
    
    return measure_masked(frame, keep, manifest, contract_id)


def compare(left: Metrics, right: Metrics, *, denominator: str = "scorable") -> dict[str, Any]:
    
    a, b = int(getattr(left, denominator)), int(getattr(right, denominator))
    if not a or not b:
        return {"comparable": False, "reason": f"{denominator} is 0 some have this state"}
    numerator = (left.total_net_bps - right.total_net_bps) / a
    denom = right.total_net_bps * (1.0 / a - 1.0 / b)
    magnitude = abs(numerator) + abs(denom)
    return {
        "comparable": True,
        "denominator": denominator,
        "score_gap": left.total_net_bps / a - right.total_net_bps / b,
        "numerator_effect": numerator,
        "denominator_effect": denom,
        "denominator_share": abs(denom) / magnitude if magnitude > 0 else None,
        "left_denominator": a, "right_denominator": b,
        "left_net_bps": left.total_net_bps, "right_net_bps": right.total_net_bps,
    }


def top_set(candidates: Mapping[str, Metrics], metric: str = "bps_per_decision") -> set[str]:
    
    scored = {key: getattr(value, metric) for key, value in candidates.items()}
    scored = {k: float(v) for k, v in scored.items() if v is not None}
    if not scored:
        return set()
    best = max(scored.values())
    return {k for k, v in scored.items() if v >= best - TIE * max(abs(best), 1.0)}


def rank(candidates: Mapping[str, Metrics], metric: str = "bps_per_decision") -> dict[str, int]:
    
    scored = {k: getattr(v, metric) for k, v in candidates.items()}
    scored = {k: float(v) for k, v in scored.items() if v is not None}
    return {key: sum(1 for other in scored.values()
                     if other > value + TIE * max(abs(value), 1.0)) + 1
            for key, value in scored.items()}
