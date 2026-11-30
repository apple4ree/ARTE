from typing import Any, Sequence

import numpy as np
import pandas as pd


NOTIONAL_KRW = 1_000_000.0


def measure(frame: pd.DataFrame, dates: Sequence[str], *,
            notional_krw: float = NOTIONAL_KRW) -> dict[str, Any]:
    if not np.isfinite(notional_krw) or notional_krw <= 0:
        raise ValueError("Order notional per trade must be positive")
    dates = sorted(set(map(str, dates)))
    filled = frame.loc[frame["status"].eq("FILLED")].copy() if len(frame) else frame.copy()
    if len(filled) and filled["contract_id"].nunique() != 1:
        raise ValueError("A fixed-notional result must contain exactly one contract")
    if len(filled) and not set(filled["date"].astype(str)).issubset(dates):
        raise ValueError("Ledger dates fall outside the evaluation dates")
    bps = filled["net_bps"].to_numpy(dtype=float) if len(filled) else np.array([])
    if not np.isfinite(bps).all():
        raise ValueError("Invalid net return bps")
    pnl = bps * notional_krw / 1e4
    by_date = pd.Series(pnl, index=filled["date"].astype(str) if len(filled) else [], dtype=float)
    daily = by_date.groupby(level=0).sum().reindex(dates, fill_value=0.0)
    cumulative = np.r_[0.0, daily.to_numpy().cumsum()]
    std = float(daily.std(ddof=1)) if len(daily) >= 2 else 0.0
    sharpe = float(daily.mean() / std * np.sqrt(252)) if std > 0 else None
    gains, losses = float(pnl[pnl > 0].sum()), float(-pnl[pnl < 0].sum())
    return {
        "schema": "backtest_amount.v1", "notional_krw": float(notional_krw), "dates": dates,
        "fills": len(pnl), "net_bps_total": float(bps.sum()), "net_pnl_krw": float(pnl.sum()),
        "mean_net_pnl_krw": float(pnl.mean()) if len(pnl) else None,
        "median_net_pnl_krw": float(np.median(pnl)) if len(pnl) else None,
        "mean_net_return": float(bps.mean() / 1e4) if len(bps) else None,
        "win_rate": float((pnl > 0).mean()) if len(pnl) else None,
        "profit_factor": gains / losses if losses > 0 else None,
        "profit_factor_unavailable_reason": None if losses > 0 else "no_losses" if gains > 0 else "no_profit_or_loss",
        "daily_max_drawdown_krw": float((np.maximum.accumulate(cumulative) - cumulative).max()) if dates else None,
        "daily_pnl_sharpe": sharpe, "sharpe_observations": len(daily),
        "sharpe_unavailable_reason": None if sharpe is not None else "fewer_than_two_days" if len(daily) < 2 else "zero_variance",
        "daily_pnl": [{"date": date, "net_pnl_krw": float(value)} for date, value in daily.items()],
        "assumptions": {"fractional_shares": True, "cash_limit": False, "compounding": False,
                        "costs": "included_in_source_net_bps", "drawdown_sampling": "daily_close",
                        "sharpe_basis": "daily_pnl", "annual_trading_days": 252, "risk_free_rate": 0},
        "note": "Profit and loss scaled to a fixed notional per trade. Fractional quantities are allowed, No cash constraints or compounding. "
                "Costs are included in the original net_bps included in. Drawdown uses cumulative net profit at daily close and excludes unrealized profit and loss. "
                "Sharpe uses mean daily net profit, including evaluation dates without trades/sample standard deviation × √252. not an account return.",
    }
