from __future__ import annotations

from typing import Any, Mapping

import numpy as np
import pandas as pd

from .catalog import SESSION_OPEN_SECONDS

BAR_SECONDS = 60


def _session_open(arrays: Mapping[str, Any]) -> float:
    
    return float(arrays.get("session_open_s", SESSION_OPEN_SECONDS))


def minute_bars(arrays: Mapping[str, Any], *, seconds: int = BAR_SECONDS) -> pd.DataFrame:
    
    time_s = np.asarray(arrays["time_s"], dtype=float)
    if len(time_s) == 0:
        return pd.DataFrame(columns=["bar", "start_s", "first_tick", "last_tick", "decision_tick"])
    bid = np.asarray(arrays["bid_price"], dtype=float)[:, 0]
    ask = np.asarray(arrays["ask_price"], dtype=float)[:, 0]
    mid = (bid + ask) / 2.0
    bid_qty = np.asarray(arrays["bid_qty"], dtype=float)[:, 0]
    ask_qty = np.asarray(arrays["ask_qty"], dtype=float)[:, 0]

    index = np.floor((time_s - _session_open(arrays)) / float(seconds)).astype(np.int64)
    order = np.arange(len(time_s))
    frame = pd.DataFrame({
        "bar": index, "tick": order, "time_s": time_s, "mid": mid,
        "spread_bps": np.divide((ask - bid) * 1e4, mid, out=np.full(len(mid), np.nan), where=mid > 0),
        "book_imbalance": np.divide(bid_qty - ask_qty, bid_qty + ask_qty,
                                    out=np.full(len(mid), np.nan), where=(bid_qty + ask_qty) > 0),
    })
    frame = frame.loc[np.isfinite(frame["mid"]) & (frame["mid"] > 0)]
    if frame.empty:
        return pd.DataFrame(columns=["bar", "start_s", "first_tick", "last_tick", "decision_tick"])
    grouped = frame.groupby("bar", sort=True)
    table = pd.DataFrame({
        "bar": grouped["bar"].first().to_numpy(),
        "start_s": grouped["time_s"].first().to_numpy(),
        "end_s": grouped["time_s"].last().to_numpy(),
        "first_tick": grouped["tick"].first().to_numpy(),
        "last_tick": grouped["tick"].last().to_numpy(),
        "ticks": grouped.size().to_numpy(),
        "open": grouped["mid"].first().to_numpy(),
        "high": grouped["mid"].max().to_numpy(),
        "low": grouped["mid"].min().to_numpy(),
        "close": grouped["mid"].last().to_numpy(),
        "mean_spread_bps": grouped["spread_bps"].mean().to_numpy(),
        "mean_book_imbalance": grouped["book_imbalance"].mean().to_numpy(),
    })
    table["traded_volume"] = _bar_volume(arrays, frame, grouped)

    table["decision_tick"] = np.r_[table["first_tick"].to_numpy()[1:], -1]
    table["return_bps"] = np.r_[np.nan, np.diff(table["close"]) / table["close"][:-1] * 1e4]
    return table.reset_index(drop=True)


def _bar_volume(arrays: Mapping[str, Any], frame: pd.DataFrame, grouped) -> np.ndarray:
    
    volumes = arrays.get("trade_volumes")
    offsets = arrays.get("trade_offsets")
    if volumes is None or offsets is None or not len(np.asarray(volumes)):
        return np.zeros(len(grouped), dtype=float)
    volumes = np.asarray(volumes, dtype=float)
    offsets = np.asarray(offsets, dtype=np.int64)

    quote_of_trade = np.clip(np.searchsorted(offsets, np.arange(len(volumes)), side="right") - 1,
                             0, len(arrays["time_s"]) - 1)
    bar_of_tick = pd.Series(frame["bar"].to_numpy(), index=frame["tick"].to_numpy())
    bars_hit = bar_of_tick.reindex(quote_of_trade).to_numpy()
    good = np.isfinite(bars_hit)
    totals = pd.Series(volumes[good]).groupby(bars_hit[good]).sum()
    return totals.reindex(grouped["bar"].first().to_numpy()).fillna(0.0).to_numpy()


def causality_report(table: pd.DataFrame) -> dict[str, Any]:
    
    if table.empty:
        return {"bars": 0, "decision_after_bar": True, "last_bar_has_no_decision": True}
    usable = table.loc[table["decision_tick"] >= 0]
    return {
        "bars": int(len(table)),
        "usable_bars": int(len(usable)),

        "decision_after_bar": bool((usable["decision_tick"] > usable["last_tick"]).all()),
        "last_bar_has_no_decision": bool(table["decision_tick"].iloc[-1] == -1),
        "median_ticks_per_bar": float(table["ticks"].median()),
    }
