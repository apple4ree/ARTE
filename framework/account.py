"""기존 체결 장부를 종목당 1주, 공용 현금 계좌로 시간순 재생한다.

체결 시점에 현금을 확인한다. 미체결 주문의 증거금 예약이나 현금 거절 뒤의
추가 진입 신호는 재생하지 않는다. 원본 장부의 거래별 bps와 계좌 성과는 별개다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Sequence

import numpy as np
import pandas as pd

from . import data, market
from .config import TICK_ROOT, write_json


INITIAL_CASH_KRW = 10_000_000.0


def replay(frame: pd.DataFrame, dates: Sequence[str], *, root: Path = TICK_ROOT,
           initial_cash_krw: float = INITIAL_CASH_KRW,
           quote_loader: Callable | None = None,
           equity_fraction: float | None = None,
           notional_krw: float | None = None,
           ) -> tuple[dict[str, Any], pd.DataFrame, pd.DataFrame]:
    """계약 하나의 계좌 요약, 체결/거절 장부, 틱 평가금액을 반환한다.

    왕복 비용은 진입 때 전액 차감하며 BID1으로 평가한다. 같은 시각이면 기존
    보유분 청산 후 종목 코드 순서로 매수한다. 일별 Sharpe는 무위험수익률 0,
    표본 표준편차(ddof=1), 연 252일(업비트 365일)을 사용한다.
    """
    if not np.isfinite(initial_cash_krw) or initial_cash_krw <= 0:
        raise ValueError("초기 자금은 양수여야 한다")
    if equity_fraction is not None and (not np.isfinite(equity_fraction) or not 0 < equity_fraction <= 1):
        raise ValueError("거래당 평가금액 비율은 0 초과 1 이하여야 한다")
    if notional_krw is not None and (not np.isfinite(notional_krw) or notional_krw <= 0):
        raise ValueError("거래당 투입금액은 양수여야 한다")
    if equity_fraction is not None and notional_krw is not None:
        raise ValueError("복리 비율과 고정 금액은 동시에 지정할 수 없다")
    if len(frame) and frame["contract_id"].nunique() != 1:
        raise ValueError("계좌 하나에는 계약 하나만 넣어야 한다")
    dates = sorted(set(map(str, dates)))
    upbit = market.active()["market_id"] == "UPBIT_KRW"
    annual_days = 365 if upbit else 252
    start_clock, end_clock = (0, 235959999999) if upbit else (data.SESSION_START, data.SESSION_END)
    if len(frame) and not set(frame["date"].astype(str)).issubset(dates):
        raise ValueError("장부 날짜가 계좌 평가 날짜 밖에 있다")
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
                    raise ValueError(f"장부/가격 경로의 틱 범위 불일치: {symbol}/{date}/{index}")
                if not np.isfinite([entry, gross, net]).all() or entry <= 0 or gross < net:
                    raise ValueError(f"유효하지 않은 체결 가격/손익: {symbol}/{date}/{index}")
                fee = entry * (gross - net) / 1e4
                proceeds = entry * (1 + gross / 1e4)
                if proceeds <= 0:
                    raise ValueError("청산 가격은 양수여야 한다")
                entries[index] = {
                    "source_row": int(index), "contract_id": str(row.contract_id),
                    "date": date, "symbol": symbol, "fill_tick": start, "exit_tick": end,
                    "fill_time": int(times[start]), "exit_time": int(times[end]),
                    "entry_price": entry, "exit_price": proceeds, "cost_krw": fee,
                    "quantity": 1, "net_pnl_krw": entry * net / 1e4,
                }
                events.append((int(times[start]), 2, symbol, index))
                # 같은 시각에 왕복해도 매수 전에 매도 대금을 쓰지 않는다.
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
                    # 같은 타임스탬프 안의 나중 호가를 진입 크기에 쓰지 않는다.
                    mark_tick = max(held["fill_tick"], int(np.searchsorted(held_times, time, side="left")) - 1)
                    mark = float(held_bids[mark_tick])
                    if not np.isfinite(mark) or mark <= 0:
                        raise ValueError("매수 시점 보유분 평가 가격이 유효하지 않다")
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
                    raise ValueError(f"유효하지 않은 보유 중 BID1: {symbol}/{date}")
                delta = np.diff(marks, prepend=required)
                phases = np.zeros(len(delta), dtype=np.int8)
                phases[0] = 2
                # 체결 시각이 같은 연속 호가는 최초 체결 이후에 평가한다.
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
            raise ValueError("일말 미청산 포지션이 남았다")
        if changes:
            change = pd.DataFrame({key: np.concatenate(values) for key, values in zip(
                ("local_time", "phase", "delta"), zip(*changes))}).groupby(
                ["local_time", "phase"], sort=True, as_index=False)["delta"].sum()
            equity = opening + change["delta"].cumsum().to_numpy()
            if not np.isclose(equity[-1], cash, rtol=0, atol=1e-5):
                raise ValueError("계좌 현금과 평가손익이 일치하지 않는다")
            curve = change[["local_time", "phase"]].copy()
            curve["equity_krw"] = equity
        pieces = [pd.DataFrame({"local_time": [start_clock], "phase": [-1],
                                "equity_krw": [opening]})]
        if changes:
            pieces.append(curve)
        pieces.append(pd.DataFrame({"local_time": [end_clock], "phase": [4],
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
    sharpe = float(returns.mean() / std * np.sqrt(annual_days)) if std > 0 else None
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
                        "annual_trading_days": annual_days, "return_interval": "daily",
                        "cost_timing": "round_trip_cost_charged_at_entry",
                        "cash_check": "at_fill", "same_time_order": "exits_then_symbol_code"},
        "note": "기존 FILLED 장부의 계좌 재생. 미체결 주문의 현금 예약과 거절 후 추가 신호는 "
                "재생하지 않음. 원본 거래별 bps와 별도 집계. 수익률/낙폭 단위는 소수(0.01=1%).",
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
        summary["note"] = ("초기자금에서 구간별 별도 시작. 매수 시점 현금과 보유분 BID1 평가금액의 지정 비율을 투입. "
                           "소수점 수량 허용, 왕복 비용 별도 차감, 현금 부족 시 매수 제외. "
                           "크기 산정은 매수 시각 직전 호가(같은 시각에 매수한 보유분은 체결 틱)를 사용. "
                           "원본 체결을 재사용하며 변경 수량의 호가 잔량과 시장 충격, 미체결 주문의 현금 예약, "
                           "거절 후 추가 신호는 재생하지 않음. MDD는 보유 중 평가손익 포함, Sharpe는 일별 계좌 수익률 기준.")
        if notional_krw is not None:
            summary.update(schema="backtest_amount_cash.v1", notional_krw=float(notional_krw))
            summary["assumptions"].update(compounding=False, sizing="fixed_notional_before_cost",
                                          sizing_valuation=None, cash_limit=True)
            summary["note"] = ("초기자금에서 구간별 별도 시작. 매수마다 같은 금액을 투입하고 "
                               "소수점 수량을 허용. 왕복 비용은 별도 차감하며 투자금과 비용이 부족하면 매수 전체 제외. "
                               "수익과 손실은 잔액에 반영하되 다음 거래의 목표 투자금은 고정. "
                               "원본 체결을 재사용하며 변경 수량의 호가 잔량과 시장 충격, 미체결 주문의 현금 예약, "
                               "거절 후 추가 신호는 재생하지 않음. MDD는 보유 중 평가손익 포함, Sharpe는 일별 계좌 수익률 기준.")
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
