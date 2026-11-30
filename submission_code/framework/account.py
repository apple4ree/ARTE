from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Sequence

import numpy as np
import pandas as pd

from . import data
from .config import TICK_ROOT, write_json


INITIAL_CASH_KRW = 10_000_000.0


def replay(frame: pd.DataFrame, dates: Sequence[str], *, root: Path = TICK_ROOT,
           initial_cash_krw: float = INITIAL_CASH_KRW,
           quote_loader: Callable | None = None,
           equity_fraction: float | None = None,
           notional_krw: float | None = None,
           ) -> tuple[dict[str, Any], pd.DataFrame, pd.DataFrame]:
    
    if not np.isfinite(initial_cash_krw) or initial_cash_krw <= 0:
        raise ValueError("Initial cash must be positive")
    if equity_fraction is not None and (not np.isfinite(equity_fraction) or not 0 < equity_fraction <= 1):
        raise ValueError("The allocation fraction per trade must be 0 greater than 1 and at most")
    if notional_krw is not None and (not np.isfinite(notional_krw) or notional_krw <= 0):
        raise ValueError("Order notional per trade must be positive")
    if equity_fraction is not None and notional_krw is not None:
        raise ValueError("Cannot specify both an equity fraction and a fixed notional")
    if len(frame) and frame["contract_id"].nunique() != 1:
        raise ValueError("An account must contain exactly one contract")
    dates = sorted(set(map(str, dates)))
    if len(frame) and not set(frame["date"].astype(str)).issubset(dates):
        raise ValueError("Ledger dates fall outside the account evaluation dates")
    source = frame.reset_index(drop=True)
    filled = source.loc[source["status"].eq("FILLED")].copy() if len(source) else source.copy()
    cash = float(initial_cash_krw)
    peak = cash
    max_positions = 0
    max_invested = 0.0
    records: list[dict[str, Any]] = []
    curves: list[pd.DataFrame] = []
    daily: list[dict[str, Any]] = []

    for date in dates:
        opening = cash
        day = filled.loc[filled["date"].astype(str).eq(date)] if len(filled) else filled
        paths: dict[str, tuple[np.ndarray, np.ndarray]] = {}
        events = []
        entries: dict[int, dict[str, Any]] = {}
        for symbol, group in day.groupby("symbol") if len(day) else []:
            symbol = str(symbol)
            if quote_loader is None:
                arrays, _ = data.load(symbol, date, root=root)
                times = np.asarray(arrays["local_time"], dtype=np.int64).copy()
                bids = np.asarray(arrays["bid_price"][:, 0], dtype=float).copy()
                del arrays
            else:
                times, bids = quote_loader(symbol, date, root=root)
            paths[symbol] = times, bids
            for row in group.itertuples():
                index = row.Index
                start, end = int(row.fill_tick), int(row.exit_tick)
                entry, gross, net = map(float, (row.entry_price, row.gross_bps, row.net_bps))
                if not (0 <= start <= end < len(times)):
                    raise ValueError(f"ledger/Price-path tick ranges do not match: {symbol}/{date}/{index}")
                if not np.isfinite([entry, gross, net]).all() or entry <= 0 or gross < net:
                    raise ValueError(f"Invalid fill price/profit and loss: {symbol}/{date}/{index}")
                fee = entry * (gross - net) / 1e4
                proceeds = entry * (1 + gross / 1e4)
                if proceeds <= 0:
                    raise ValueError("Exit price must be positive")
                entries[index] = {
                    "source_row": int(index), "contract_id": str(row.contract_id),
                    "date": date, "symbol": symbol, "fill_tick": start, "exit_tick": end,
                    "fill_time": int(times[start]), "exit_time": int(times[end]),
                    "entry_price": entry, "exit_price": proceeds, "cost_krw": fee,
                    "quantity": 1, "net_pnl_krw": entry * net / 1e4,
                }
                events.append((int(times[start]), 2, symbol, index))

                events.append((int(times[end]), 3 if times[end] == times[start] else 1, symbol, index))

        positions: dict[str, int] = {}
        accepted: set[int] = set()
        invested = 0.0
        changes = []
        for time, phase, symbol, index in sorted(events):
            trade = entries[index]
            if phase != 2:
                if index in accepted:
                    cash += trade["exit_price"] * trade["quantity"]
                    invested -= trade["entry_price"] * trade["quantity"]
                    del positions[symbol]
                continue
            if equity_fraction is not None:
                equity_before_entry = cash
                for held_symbol, held_index in positions.items():
                    held = entries[held_index]
                    held_times, held_bids = paths[held_symbol]

                    mark_tick = max(held["fill_tick"], int(np.searchsorted(held_times, time, side="left")) - 1)
                    mark = float(held_bids[mark_tick])
                    if not np.isfinite(mark) or mark <= 0:
                        raise ValueError("Invalid position valuation price at purchase time")
                    equity_before_entry += held["quantity"] * mark
                trade["equity_before_entry_krw"] = equity_before_entry
                trade["quantity"] = max(0.0, equity_before_entry) * equity_fraction / trade["entry_price"]
                trade["cost_krw"] *= trade["quantity"]
                trade["net_pnl_krw"] *= trade["quantity"]
            elif notional_krw is not None:
                trade["quantity"] = notional_krw / trade["entry_price"]
                trade["cost_krw"] *= trade["quantity"]
                trade["net_pnl_krw"] *= trade["quantity"]
            required = trade["entry_price"] * trade["quantity"] + trade["cost_krw"]
            trade["notional_krw"] = trade["entry_price"] * trade["quantity"]
            trade["cash_before_krw"] = cash
            if symbol in positions:
                trade["account_status"] = "SKIPPED_POSITION_LIMIT"
            elif cash < required or trade["quantity"] <= 0:
                trade["account_status"] = "SKIPPED_INSUFFICIENT_CASH"
            else:
                trade["account_status"] = "FILLED"
                accepted.add(index)
                positions[symbol] = index
                cash -= required
                invested += trade["notional_krw"]
                max_positions = max(max_positions, len(positions))
                max_invested = max(max_invested, invested)
                times, bids = paths[symbol]
                start, end = trade["fill_tick"], trade["exit_tick"]
                marks = bids[start:end + 1] * trade["quantity"]
                if not np.isfinite(marks).all() or (marks <= 0).any():
                    raise ValueError(f"Invalid position valuation BID1: {symbol}/{date}")
                delta = np.diff(marks, prepend=required)
                phases = np.zeros(len(delta), dtype=np.int8)
                phases[0] = 2

                phases[times[start:end + 1] == time] = 2
                changes.append((times[start:end + 1], phases, delta))
                changes.append(([trade["exit_time"]],
                                [3 if trade["exit_time"] == time else 1],
                                [trade["exit_price"] * trade["quantity"] - marks[-1]]))
            trade["cash_after_entry_krw"] = cash
            trade["executed_quantity"] = trade["quantity"] if index in accepted else 0
            trade["account_net_pnl_krw"] = trade["net_pnl_krw"] if index in accepted else 0.0
            records.append(trade)

        if positions:
            raise ValueError("Open positions remain at the end of the day")
        if changes:
            change = pd.DataFrame({key: np.concatenate(values) for key, values in zip(
                ("local_time", "phase", "delta"), zip(*changes))}).groupby(
                ["local_time", "phase"], sort=True, as_index=False)["delta"].sum()
            equity = opening + change["delta"].cumsum().to_numpy()
            if not np.isclose(equity[-1], cash, rtol=0, atol=1e-5):
                raise ValueError("Account cash and equity accounting do not reconcile")
            curve = change[["local_time", "phase"]].copy()
            curve["equity_krw"] = equity
        pieces = [pd.DataFrame({"local_time": [data.SESSION_START], "phase": [-1],
                                "equity_krw": [opening]})]
        if changes:
            pieces.append(curve)
        pieces.append(pd.DataFrame({"local_time": [data.SESSION_END], "phase": [4],
                                    "equity_krw": [cash]}))
        curve = pd.concat(pieces, ignore_index=True)
        curve.insert(0, "date", date)
        peaks = np.maximum.accumulate(np.maximum(curve["equity_krw"].to_numpy(), peak))
        curve["drawdown"] = 1 - curve["equity_krw"].to_numpy() / peaks
        peak = float(peaks[-1])
        curves.append(curve)
        daily.append({"date": date, "equity_krw": cash, "return": cash / opening - 1})

    returns = np.asarray([item["return"] for item in daily])
    std = float(returns.std(ddof=1)) if len(returns) >= 2 else 0.0
    sharpe = float(returns.mean() / std * np.sqrt(252)) if std > 0 else None
    curve = pd.concat(curves, ignore_index=True) if curves else pd.DataFrame(
        columns=["date", "local_time", "phase", "equity_krw", "drawdown"])
    trades = pd.DataFrame(records) if records else pd.DataFrame(columns=[
        "source_row", "contract_id", "date", "symbol", "account_status", "executed_quantity",
        "account_net_pnl_krw"])
    statuses = trades["account_status"].value_counts()
    summary = {
        "schema": "backtest_account.v1", "initial_cash_krw": float(initial_cash_krw),
        "shares_per_trade": 1 if equity_fraction is None and notional_krw is None else None,
        "max_shares_per_symbol": 1 if equity_fraction is None and notional_krw is None else None,
        "equity_fraction": equity_fraction, "max_positions_per_symbol": 1, "dates": dates,
        "ending_equity_krw": cash, "net_pnl_krw": cash - initial_cash_krw,
        "total_return": cash / initial_cash_krw - 1,
        "max_drawdown": float(curve["drawdown"].max()) if len(curve) else None,
        "sharpe": sharpe, "sharpe_observations": len(daily),
        "sharpe_unavailable_reason": (None if sharpe is not None else
                                      "fewer_than_two_days" if len(daily) < 2 else "zero_variance"),
        "source_fills": len(filled), "fills": int(statuses.get("FILLED", 0)),
        "skipped_insufficient_cash": int(statuses.get("SKIPPED_INSUFFICIENT_CASH", 0)),
        "skipped_position_limit": int(statuses.get("SKIPPED_POSITION_LIMIT", 0)),
        "max_concurrent_positions": max_positions, "max_invested_krw": max_invested,
        "daily_returns": daily,
        "assumptions": {"valuation": "BID1", "risk_free_rate_annual": 0,
                        "annual_trading_days": 252, "return_interval": "daily",
                        "cost_timing": "round_trip_cost_charged_at_entry",
                        "cash_check": "at_fill", "same_time_order": "exits_then_symbol_code"},
        "note": "existing FILLED account replay from the ledger. Cash reservations for unfilled orders and additional signals after rejections "
                "are not replayed. original per-trade bps aggregated separately. return/drawdown is expressed as a fraction(0.01=1%).",
    }
    if equity_fraction is not None or notional_krw is not None:
        executed = trades.loc[trades["account_status"].eq("FILLED"), "account_net_pnl_krw"]
        summary.update(schema="backtest_compound.v1",
                       mean_net_pnl_krw=float(executed.mean()) if len(executed) else None,
                       median_net_pnl_krw=float(executed.median()) if len(executed) else None,
                       win_rate=float((executed > 0).mean()) if len(executed) else None)
        summary["assumptions"].update(fractional_shares=True, compounding=True,
            sizing_valuation="latest_bid_strictly_before_entry_timestamp_or_held_fill_tick",
            sizing="equity_fraction_before_cost", source_fills_reused=True)
        summary["note"] = ("Each evaluation period starts separately from initial cash. cash and existing positions at purchase time BID1 allocate the specified fraction of equity. "
                           "Fractional quantities are allowed, Round-trip costs are deducted separately, Skip purchases with insufficient cash. "
                           "Size orders using the quote immediately before purchase(For positions purchased at the same time, use the fill tick)use. "
                           "Reuse original fills; quote depth and market impact for the changed quantity, cash reservations for unfilled orders, "
                           "and additional signals after rejections are not replayed. MDD includes unrealized profit and loss, Sharpe uses daily account returns.")
        if notional_krw is not None:
            summary.update(schema="backtest_amount_cash.v1", notional_krw=float(notional_krw))
            summary["assumptions"].update(compounding=False, sizing="fixed_notional_before_cost",
                                          sizing_valuation=None, cash_limit=True)
            summary["note"] = ("Each evaluation period starts separately from initial cash. Allocate the same notional to each purchase "
                               "allow fractional quantities. Deduct round-trip costs separately and skip the purchase if cash cannot cover notional and costs. "
                               "Update cash for gains and losses, while keeping the target notional fixed for subsequent trades. "
                               "Reuse original fills; quote depth and market impact for the changed quantity, cash reservations for unfilled orders, "
                               "and additional signals after rejections are not replayed. MDD includes unrealized profit and loss, Sharpe uses daily account returns.")
    return summary, trades, curve


def write_report(frame: pd.DataFrame, dates: Sequence[str], output: Path, *,
                 root: Path = TICK_ROOT, equity_fraction: float | None = None,
                 notional_krw: float | None = None) -> dict[str, Any]:
    summary, trades, curve = replay(frame, dates, root=root, equity_fraction=equity_fraction,
                                    notional_krw=notional_krw)
    prefix = "amount" if notional_krw is not None else "account" if equity_fraction is None else "compound"
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    trades.to_parquet(output / f"{prefix}_trades.parquet", index=False)
    curve.to_parquet(output / f"{prefix}_equity.parquet", index=False)
    summary["artifacts"] = {"trades": str(output / f"{prefix}_trades.parquet"),
                            "equity": str(output / f"{prefix}_equity.parquet")}
    write_json(output / f"{prefix}_summary.json", summary)
    return summary
