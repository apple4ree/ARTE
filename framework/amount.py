"""전체 체결에 동일 금액을 투입한 비복리 순손익 환산. 계좌 잔액 제한 없음."""

from typing import Any, Sequence

import numpy as np
import pandas as pd


NOTIONAL_KRW = 1_000_000.0


def measure(frame: pd.DataFrame, dates: Sequence[str], *,
            notional_krw: float = NOTIONAL_KRW) -> dict[str, Any]:
    if not np.isfinite(notional_krw) or notional_krw <= 0:
        raise ValueError("거래당 투입금액은 양수여야 한다")
    dates = sorted(set(map(str, dates)))
    filled = frame.loc[frame["status"].eq("FILLED")].copy() if len(frame) else frame.copy()
    if len(filled) and filled["contract_id"].nunique() != 1:
        raise ValueError("금액 성과 하나에는 계약 하나만 넣어야 한다")
    if len(filled) and not set(filled["date"].astype(str)).issubset(dates):
        raise ValueError("장부 날짜가 평가 날짜 밖에 있다")
    bps = filled["net_bps"].to_numpy(dtype=float) if len(filled) else np.array([])
    if not np.isfinite(bps).all():
        raise ValueError("유효하지 않은 순수익 bps")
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
        "note": "거래마다 같은 금액을 투입한 환산 손익. 소수점 수량 허용, 잔액 제한과 복리 없음. "
                "비용은 원본 net_bps에 포함. 낙폭은 일 마감 누적 순손익 기준이며 보유 중 손익은 제외. "
                "Sharpe는 무거래 평가일을 포함한 일별 순손익의 평균/표본 표준편차 × √252. 계좌 수익률이 아님.",
    }
