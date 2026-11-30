from __future__ import annotations

from typing import Any, Callable, Mapping, Sequence

import numpy as np
import pandas as pd

SCHEMA = "external_signal_replay.v1"


def signal_from_bars(arrays: Mapping[str, Any], table: pd.DataFrame,
                     enter: Sequence[bool] | np.ndarray) -> np.ndarray:
    
    length = len(np.asarray(arrays["time_s"]))
    signal = np.zeros(length, dtype=bool)
    if table.empty:
        return signal
    enter = np.asarray(enter, dtype=bool)
    if len(enter) != len(table):
        raise ValueError(f"decision count {len(enter)} and bar count {len(table)} differ")
    ticks = table["decision_tick"].to_numpy()
    usable = (ticks >= 0) & enter
    signal[ticks[usable].astype(int)] = True
    return signal


def _job(profile: Mapping[str, Any]) -> dict[str, Any]:
    
    entry, exit_rule = profile.get("entry") or {}, profile.get("exit") or {}
    return {
        "limit_entry": entry.get("model") == "BEST_QUOTE_QUEUE",
        "limit_exit": exit_rule.get("model") == "BEST_QUOTE_QUEUE",
        "entry_max_rest_seconds": entry.get("max_rest_seconds"),
        "entry_max_rest_ticks": entry.get("max_rest_ticks"),
        "cancel_when_entry_signal_false": False,
        "horizon_seconds": exit_rule.get("max_holding_seconds"),
        "stop_gross_bps": exit_rule.get("stop_gross_bps"),
        "trailing_drawdown_gross_bps": exit_rule.get("trailing_drawdown_gross_bps"),

        "exit_trailing_ticks": exit_rule.get("trailing_drawdown_ticks"),
        "trailing_limit_rest_seconds": exit_rule.get("limit_rest_seconds"),
        "follow_seconds": exit_rule.get("follow_seconds"),
    }


def replay(signals: Mapping[str, Mapping[str, tuple[Mapping[str, Any], np.ndarray]]],
           profile: Mapping[str, Any], *, contract_id: str = "EXTERNAL") -> dict[str, Any]:
    
    from .portfolio import Replay

    settings = {**(profile.get("portfolio") or {}), "exit": profile.get("exit"),
                "entry": profile.get("entry"), "session": profile.get("session")}
    engine = Replay(contract_id, settings)
    job = _job(profile)
    dates = sorted(signals)
    for date in dates:
        prepared = {}
        for symbol, (arrays, signal) in sorted(signals[date].items()):
            flags = np.asarray(signal, dtype=bool)
            if len(flags) != len(np.asarray(arrays["time_s"])):
                raise ValueError(f"{symbol} {date}: Signal length differs from tick count")
            prepared[symbol] = {"arrays": arrays, "signal": flags, "entry_condition": flags,
                                "job": dict(job), "blocked": 0, "features": {}}
        engine.day(date, prepared)
    summary = engine.summary(dates)
    return {"schema": SCHEMA, "contract_id": contract_id, "dates": dates,
            "profile_id": profile.get("profile_id"), "portfolio": summary}


def bar_model_signals(load: Callable[[str, str], Mapping[str, Any]],
                      decide: Callable[[Mapping[str, Any], pd.DataFrame], np.ndarray],
                      symbols: Sequence[str], dates: Sequence[str]) -> dict[str, dict[str, tuple]]:
    
    from . import bars

    out: dict[str, dict[str, tuple]] = {}
    for date in dates:
        for symbol in symbols:
            arrays = load(symbol, date)
            table = bars.minute_bars(arrays)
            signal = signal_from_bars(arrays, table, decide(arrays, table))
            out.setdefault(str(date), {})[str(symbol)] = (arrays, signal)
    return out
