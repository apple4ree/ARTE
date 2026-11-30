from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd

from . import catalog, config as cfg, contract as contract_runtime, fill, ledger, metrics
from .config import now_utc, sha256_json, write_json


SCHEMA_VERSION = "canonical_backtest_profile.v9"
PROFILE_ID = "CANONICAL_PORTFOLIO_V1"
V8_900_COMPARISON_PROFILE_ID = "CANONICAL_QUEUE_V8_900_COMPARISON"


READY_FOR_CANONICAL_BACKTEST_SEARCH = "READY_FOR_CANONICAL_BACKTEST_SEARCH"

PROFILE_CHANGELOG = {
    "portfolio_v1": "Sandbox 17 promotion: shared cash·integer quantities·partial fills·net profit and loss in KRW, Exclude the closing-auction period",
    "v2": "Add a stop loss — gross reference. entry 10 second expiry·Retain the market exit at the end of the evaluation window",
    "v5": "stop loss BID1 at market, take profit only ASK1 use a limit order separately",
    "v6": "trigger **symmetric**using — stop loss -20bps · take profit +20bps. Use equal distances above and below "
          "without prespecifying which side is favorable",
    "v7": "entry price -10bps Immediate market stop loss and highest BID1 relative to -10bps trailing limit exit. "
          "The trailing limit order ASK1 repost at the new best quote when it changes ASK1 repost at",
    "v8": "Change the trailing-exit reference from the highest BID1 to the highest ASK1 change to. current ASK1 below its highest price "
          "-10bps Start trailing liquidation only after a drop",
    "v9": "actual exit gross -120bps stop loss, highest ASK1 relative to -30bps trailing exit, maximum 900 change the maximum holding time in seconds. "
          "Feature Profile of S30 Do not change labels",
    "v4": "Use trigger-based exits. Immediately upon entry ASK1 remove posting gross -30/+20 at "
          "when reached ASK1 limit order(maximum 60 seconds). if unfilled BID1 market order. "
          "evaluation window 30 seconds remain only as the maximum trigger-wait time",
    "v3": "Remove the decision interval — 30 From a second-based grid to every tick. The grid was an evaluation **measurement design**rather than "
          "a trading rule. Position blocking alone prevents overlap, so the interval "
          "only discarded opportunities",
}
BACKTEST_PROTOCOL_AMBIGUOUS = "BACKTEST_PROTOCOL_AMBIGUOUS"
BACKTEST_INVARIANT_FAILURE = "BACKTEST_INVARIANT_FAILURE"
ACCOUNTING_FAILURE = "ACCOUNTING_FAILURE"


SPREAD_DOUBLE_COUNT = "SPREAD_DOUBLE_COUNT"
COST_DUPLICATION = "COST_DUPLICATION"
UNKNOWN_LEDGER_STATUS = "UNKNOWN_LEDGER_STATUS"


CANONICAL_BACKTEST_SPEC_CHANGE_REQUIRED = "CANONICAL_BACKTEST_SPEC_CHANGE_REQUIRED"


IMPLICIT_IN_FILL_PRICE = "IMPLICIT_IN_FILL_PRICE"




def profile(*, portfolio: bool = True) -> dict[str, Any]:
    
    if portfolio:
        return portfolio_profile()
    body = {
        "schema": SCHEMA_VERSION,
        "profile_id": "CANONICAL_QUEUE_V9",
        "decision": {
            "basis": "EVERY_TICK",
            "interval_seconds": None,
            "why": "The backtest asks what could actually have been done. Observe continuously and buy when the condition "
                   "holds and there is no position. Intervals discard opportunities that could have been taken",
            "blocked_while_holding": True,
            "why_blocked": "Signal ticks during an open position are not new decisions. "
                           "Including them in the denominator makes performance depend on signal duration. "
                           "Position blocking is sufficient to prevent overlap — No interval is needed",
            "not_the_validation_grid":
                "Evaluation used 30 a second-based grid anchor sampled. That was **to obtain statistics from nonoverlapping windows "
                "measure** a measurement design rather than a trading rule. Using it directly in the backtest "
                "opportunities 70% discards them without reason",
        },
        "entry": {
            "model": "BEST_QUOTE_QUEUE",
            "post_price": "BID1",
            "max_rest_seconds": cfg.ENTRY_ORDER_MAX_SECONDS,
            "max_rest_ticks": cfg.ENTRY_ORDER_MAX_TICKS,
            "timeout_basis": "CLOCK",
            "timeout_note": "Clock time takes priority. The tick limit is only a safeguard — If they conflict "
                            "stop at whichever limit is reached first",
        },
        "exit": {
            "model": "BEST_QUOTE_QUEUE",
            "post_price": "ASK1",
            "stop_gross_bps": cfg.STOP_GROSS_BPS,
            "trailing_drawdown_gross_bps": cfg.TRAILING_DRAWDOWN_GROSS_BPS,
            "stop_basis": "GROSS",
            "trailing_mark": "RUNNING_HIGHEST_ASK1_SINCE_ENTRY",
            "stop_action": "that point **BID1 market order**. exit unconditionally",
            "trailing_action": (
                f"highest ASK1 relative to {cfg.TRAILING_DRAWDOWN_GROSS_BPS:g}bps from ASK1 post a limit order"),
            "reprice_on_best_ask_change": True,
            "reprice_action": "existing ASK1 Cancel the limit order and repost at the new ASK1 repost at",
            "why_stop_is_market":
                "A stop loss is intended to exit. Using a limit order means 'wanting to exit but only at a favorable "
                "price' which may prevent exit when the market moves away",
            "limit_rest_seconds": cfg.EXIT_LIMIT_REST_SECONDS,
            "limit_timeout_action": "BID1 market order",
            "posted_at_entry": False,
            "why_not_posted_at_entry":
                "Immediately upon entry ASK1 Posting at that quote fixes target profit to 'the current spread' fixed at. "
                "That is spread capture rather than a directional prediction hypothesis. Hold until the price "
                "has actually moved before exiting",
            "why_gross": "net if defined using BID1 at purchase, it already starts at -fees, so "
                         "the remaining margin is smaller by that amount. The stop-loss boundary measures price movement",
            "stop_vs_trailing": (
                f"entry price {cfg.STOP_GROSS_BPS:g}bps A market stop loss takes precedence over a resting trailing limit order"),
            "max_holding_seconds": cfg.EXIT_MAX_HOLD_SECONDS,
            "no_trigger_fallback": "end of the maximum holding time BID1 market order",
            "why_fallback": "Excluding unsold trades from statistics removes only unfavorable cases",
            "note": (
                f"Actual liquidation waits up to {cfg.EXIT_MAX_HOLD_SECONDS:g} seconds for the stop loss·or trailing exit. "
                "S30 is Feature Profile its future-label window"),
        },
        "queue": {
            "eligible_trade_volume": "PRICE_FILTERED_OPPOSITE_TRADES",
            "hold_through": not fill.CANCEL_ON_PRICE_CHANGE,
            "cancel_on_price_change": fill.CANCEL_ON_PRICE_CHANGE,
            "why_hold_through": "Withdrawing an order when prices become unfavorable avoids adverse selection for free "
                                "and net inflates the result",
            "order_qty": fill.DEFAULT_ORDER_QTY,
            "queue_fraction": fill.DEFAULT_QFRAC,
            "unexplained_fill_fraction": fill.DEFAULT_UNEXPLAINED_FILL_FRACTION,
            "price_move_alone_does_not_fill": True,
            "limits": [
                "order additions·cancellations·and modifications are absent from these data. Depth reductions cannot be separated into fills and cancellations "
                "directly",
                "Queue position is unobservable. Assume placement behind the displayed best-quote depth at posting",
                "A consistent conservative approximation, rather than an exact exchange simulation",
            ],
        },
        "cost": {
            "spread_mode": IMPLICIT_IN_FILL_PRICE,
            "spread_deduction_bps": 0.0,
            "why": "entry·Actual exit fill prices come from BID/ASK so the spread is already in "
                   "profit and loss. Deducting it again charges it twice",
            "explicit_cost_bps": cfg.FEE_BPS,
            "explicit_cost_note": "round-trip fees·taxes. only charges not embedded in fill prices",
        },
        "horizon": {
            "primary_seconds": cfg.PRIMARY_HORIZON_SECONDS,
            "note": "A performance-measurement window. not an exit rule",
        },
        "not_searchable": [
            "queue model", "fill assumptions", "costs", "decision rule", "entry-order policy",
            "exit-order policy", "order lifetime", "unexplained-depth fill fraction",
        ],
    }
    body["profile_sha256"] = sha256_json(body)[:16]
    return body




def fixed_amount_profile(notional_krw: float = 1_000_000.0) -> dict[str, Any]:
    
    return portfolio_profile(notional_krw=notional_krw)


def _clock_seconds(text: str) -> float:
    
    hours, minutes, seconds = (int(x) for x in str(text).split(":"))
    return float(hours * 3600 + minutes * 60 + seconds)







CLOSE_GUARD: dict[str, str] = {"entry_cutoff": "15:15:00", "flatten_start": "15:17:00", "flatten_market": "15:19:00"}


def portfolio_profile(*, initial_cash_krw: float = 10_000_000,
                      notional_krw: float = 1_000_000,
                      equity_fraction: float | None = None,
                      max_open_orders: int | None = None,
                      close_guard: Mapping[str, str] | None = None) -> dict[str, Any]:
    
    from .portfolio import Replay
    settings = {"initial_cash_krw": float(initial_cash_krw), "notional_krw": float(notional_krw),
                "equity_fraction": float(equity_fraction) if equity_fraction is not None else None,
                "fee_bps": float(cfg.FEE_BPS),
                "fractional_shares": False, "quantity_rounding": "floor",
                "max_open_orders": (None if max_open_orders is None else int(max_open_orders))}
    if close_guard is not None:
        settings["close_guard"] = {f"{key}_s": _clock_seconds(close_guard[key])
                                   for key in ("entry_cutoff", "flatten_start", "flatten_market")}
    Replay("validate", settings)
    result = profile(portfolio=False)
    result["schema"] = "canonical_portfolio_profile.v1"
    result["profile_id"] = PROFILE_ID
    result["portfolio"] = settings
    result["queue"]["order_qty"] = None
    result["queue"]["order_notional_krw"] = settings["notional_krw"] if equity_fraction is None else None
    result["objective"] = {"metric": "net_pnl_krw", "direction": "maximize", "population": "executed_portfolio"}
    result["priority"] = {
        "enabled": max_open_orders is not None,
        "rule": ("Post same-tick signals in strength order, Replace a weaker pending order to enter when slots are full"
                 if max_open_orders is not None else "first come, first served (Cash is the only constraint)"),
        "score": "contract priority_features using the observed range(p1~p99)to 0~1 normalize and average",
        "default_features": list(catalog.DEFAULT_PRIORITY_FEATURES),
    }
    result["session"] = {"start": "09:00:00", "end_exclusive": "15:20:00",
                         "closing_auction": "excluded", "end_action": "bid_depth_then_carry_remainder"}
    if close_guard is not None:
        result["session"]["close_guard"] = {
            **{key: str(close_guard[key]) for key in ("entry_cutoff", "flatten_start", "flatten_market")},
            "rule": "entry_cutoff No new entries after, flatten_start Cancel pending buys and start limit liquidation at(following the quote "
                    "flatten_market until), flatten_market Sell remaining quantity at market on each tick from"}
    result["exit"]["stop_action"] = "BID1 Start depth-consuming market stop-loss execution at. Retry remaining quantity on the next quote"
    result["exit"]["limit_timeout_action"] = "BID1 Start partial market liquidation at, Retry remaining quantity"
    result["exit"]["no_trigger_fallback"] = "Partial market liquidation at the end of maximum holding time, Retry remaining quantity"
    result["not_searchable"] += ["initial cash", "order notional", "integer quantities", "trading hours"]
    result.pop("profile_sha256", None)
    result["profile_sha256"] = sha256_json(result)[:16]
    return result


ASK1_EXIT_PROFILE_ID = "CANONICAL_PORTFOLIO_ASK1_V1"


def ask1_exit_profile(**portfolio_kwargs: Any) -> dict[str, Any]:
    
    result = portfolio_profile(**portfolio_kwargs)
    result["profile_id"] = ASK1_EXIT_PROFILE_ID
    exit_rule = result["exit"]
    exit_rule["posted_at_entry"] = True
    exit_rule["trailing_drawdown_gross_bps"] = None
    exit_rule["trailing_mark"] = None
    exit_rule["trailing_action"] = "none. At the tick when the entry order terminates ASK1 immediately post a limit sell"
    exit_rule["reprice_on_best_ask_change"] = False
    exit_rule["reprice_action"] = "fixed posting price. ASK1 Do not repost when it changes"
    exit_rule["limit_rest_seconds"] = cfg.EXIT_MAX_HOLD_SECONDS
    exit_rule["why_posted_at_entry"] = (
        "Target profit is fixed to the spread at the fill. Spread capture rather than directional prediction "
        "the hypothesis measured by this exit")
    exit_rule.pop("why_not_posted_at_entry", None)
    exit_rule["stop_vs_trailing"] = f"entry price {cfg.STOP_GROSS_BPS:g}bps A market stop loss takes precedence over a resting limit sell"
    result.pop("profile_sha256", None)
    result["profile_sha256"] = sha256_json(result)[:16]
    return result


TRAILING900_EXIT_PROFILE_ID = "CANONICAL_PORTFOLIO_TRAILING900_V2"
TRAILING900_DRAWDOWN_GROSS_BPS = -20.0
TRAILING900_FOLLOW_SECONDS = 300.0


def trailing900_exit_profile(**portfolio_kwargs: Any) -> dict[str, Any]:
    
    result = portfolio_profile(**portfolio_kwargs)
    result["profile_id"] = TRAILING900_EXIT_PROFILE_ID
    exit_rule = result["exit"]
    exit_rule["stop_gross_bps"] = None
    exit_rule["stop_action"] = "none. Do not impose a price stop loss"
    exit_rule.pop("why_stop_is_market", None)
    exit_rule["why_no_stop"] = (
        "A market stop loss executes against BID1 giving up the spread and realizing the loss. the limit order ASK1 follows the quote at "
        "per fill gross has increased. Unsold trades are closed at market at the end of maximum holding time")
    exit_rule["trailing_drawdown_gross_bps"] = TRAILING900_DRAWDOWN_GROSS_BPS
    exit_rule["trailing_action"] = f"highest ASK1 relative to {TRAILING900_DRAWDOWN_GROSS_BPS:g}bps from ASK1 post a limit order"
    exit_rule["limit_rest_seconds"] = cfg.EXIT_MAX_HOLD_SECONDS
    exit_rule["lower_follow_seconds"] = TRAILING900_FOLLOW_SECONDS
    exit_rule["lower_follow_emergency_multiple"] = None
    exit_rule["limit_timeout_action"] = (
        f"end of the maximum holding time ASK1 Post a limit sell at {TRAILING900_FOLLOW_SECONDS:g} follow for seconds BID1 then use market orders from, Retry remaining quantity")
    exit_rule["stop_vs_trailing"] = "no stop loss. Maintain the trailing limit order until maximum holding time, at expiry ASK1 follow"
    result.pop("profile_sha256", None)
    result["profile_sha256"] = sha256_json(result)[:16]
    return result


CANONICAL = profile()


def objective_value(metrics: Mapping[str, Any]) -> float | None:
    
    if "portfolio" in metrics:
        p = metrics["portfolio"]
        if p.get("state") != "COMPLETE" or not p.get("accounting_identity_ok"):
            return None
        value = p.get("net_pnl_krw")
    else:
        value = metrics.get("net_bps_total", metrics.get("total_net_bps"))
    return float(value) if value is not None and np.isfinite(float(value)) else None


def v8_900_comparison_profile() -> dict[str, Any]:
    
    comparison = profile()
    comparison["schema"] = "canonical_backtest_profile.v8_900_comparison"
    comparison["profile_id"] = V8_900_COMPARISON_PROFILE_ID
    comparison["exit"] = {
        **comparison["exit"],
        "stop_gross_bps": -10.0,
        "trailing_drawdown_gross_bps": -10.0,
        "trailing_action": "highest ASK1 relative to -10bps from ASK1 post a limit order",
        "stop_vs_trailing": "entry price -10bps A market stop loss takes precedence over a resting trailing limit order",
        "max_holding_seconds": cfg.EXIT_MAX_HOLD_SECONDS,
        "no_trigger_fallback": "end of the maximum holding time BID1 market order",
        "note": (
            f"V8 of  -10bp stop loss·Maintain the trailing boundary up to {cfg.EXIT_MAX_HOLD_SECONDS:g} seconds "
            "A comparison-only monitoring profile. V9 is entry·q Replay separately only after selecting"),
    }
    comparison["comparison_only"] = {
        "selection_profile_id": PROFILE_ID,
        "selection_profile_sha256": CANONICAL["profile_sha256"],
        "role": "V9 is entry·q and decide promotion, V8-900 Use only for exit comparisons",
        "promotion_authority": False,
    }
    comparison.pop("profile_sha256", None)
    comparison["profile_sha256"] = sha256_json(comparison)[:16]
    return comparison


V8_900_COMPARISON = v8_900_comparison_profile()


def profile_hash() -> str:
    return CANONICAL["profile_sha256"]




def decision_grid(time_s: np.ndarray, interval_seconds: float) -> np.ndarray:
    
    time_s = np.asarray(time_s, dtype=float)
    if not len(time_s):
        return np.zeros(0, dtype=bool)
    edges = np.arange(time_s[0], time_s[-1] + interval_seconds, interval_seconds)
    ticks = np.searchsorted(time_s, edges, side="left")
    ticks = ticks[ticks < len(time_s)]
    mask = np.zeros(len(time_s), dtype=bool)
    mask[np.unique(ticks)] = True
    return mask




def check_contract(contract_template: Mapping[str, Any],
                   canonical: Mapping[str, Any] | None = None) -> dict[str, Any]:
    
    canonical = CANONICAL if canonical is None else canonical
    binding = contract_template.get("execution_binding") or {}
    problems: list[str] = []
    if not binding:
        return {"ok": True, "problems": [], "declared": {}, "note": "The contract does not declare execution "
                "does not declare. The canonical profile specifies it"}

    checks = [
        ("decision_opportunity", canonical["decision"]["basis"],
         binding.get("decision_opportunity")),
        ("decision_spacing_seconds", canonical["decision"]["interval_seconds"],
         binding.get("decision_spacing_seconds")),
        ("evaluation_horizon", f"S{int(canonical['horizon']['primary_seconds'])}",
         binding.get("evaluation_horizon")),
    ]
    for name, expected, actual in checks:
        if actual is not None and actual != expected:
            problems.append(f"{name}: The contract {actual!r} declares this, while the canonical profile {expected!r} types")

    mode = binding.get("entry_execution")
    if mode and mode != canonical["entry"]["model"]:
        problems.append(
            f"entry_execution: The contract {mode!r} declares this, while the canonical profile "
            f"{canonical['entry']['model']!r} types. Execution behavior is not determined by the hypothesis")
    return {"ok": not problems, "problems": problems, "declared": dict(binding),
            "profile_sha256": canonical["profile_sha256"]}




def run_backtest(contracts: Mapping[str, Mapping[str, Any]],
                 members: Mapping[str, Sequence[str]], dates: Sequence[str],
                 output: Path, *, canonical: Mapping[str, Any] | None = None,
                 parameter_table: Mapping[str, Mapping[str, float]] | None = None,
                 workers: int = 8, root: Path = cfg.TICK_ROOT,
                 reference_dates: Sequence[str] = (),
                 strict_contract: bool = True, frame_sink=None,
                 exit_overrides: Mapping[str, Mapping[str, Any]] | None = None) -> dict[str, Any]:
    
    canonical = CANONICAL if canonical is None else canonical
    if strict_contract:
        for name, template in contracts.items():
            check = check_contract(template, canonical)
            if not check["ok"]:
                raise RuntimeError(
                    f"{CANONICAL_BACKTEST_SPEC_CHANGE_REQUIRED}: contract {name} differs from the canonical profile "
                    "requires different execution. Do not silently reconcile it:\n  "
                    + "\n  ".join(check["problems"]))

    manifest = ledger.build_ledger(
        contracts=contracts, members=members, dates=dates, output=Path(output),
        workers=workers, root=root,

        limit_entry=canonical["entry"]["model"] == "BEST_QUOTE_QUEUE",
        limit_exit=canonical["exit"]["model"] == "BEST_QUOTE_QUEUE",
        order_qty=canonical["queue"].get("order_qty") or fill.DEFAULT_ORDER_QTY,
        portfolio=canonical.get("portfolio"),
        input_format=canonical.get("input_format", "raw_tick"),
        order_notional_krw=canonical["queue"].get("order_notional_krw"),
        decision_grid_seconds=canonical["decision"]["interval_seconds"],
        entry_max_rest_seconds=canonical["entry"].get("max_rest_seconds", cfg.ENTRY_ORDER_MAX_SECONDS),
        entry_max_rest_ticks=canonical["entry"].get("max_rest_ticks", cfg.ENTRY_ORDER_MAX_TICKS),
        stop_gross_bps=canonical["exit"].get("stop_gross_bps"),
        trailing_drawdown_gross_bps=canonical["exit"].get("trailing_drawdown_gross_bps"),
        exit_limit_rest_seconds=canonical["exit"].get("limit_rest_seconds"),
        horizon_seconds=canonical["exit"].get("max_holding_seconds"),
        exit_posted_at_entry=bool(canonical["exit"].get("posted_at_entry", False)),
        exit_reprice_on_best_ask_change=bool(canonical["exit"].get("reprice_on_best_ask_change", True)),
        exit_target_gross_bps=canonical["exit"].get("target_gross_bps"),
        exit_lower_follow_seconds=canonical["exit"].get("lower_follow_seconds"),
        exit_trailing_ticks=canonical["exit"].get("trailing_drawdown_ticks"),
        exit_stop_spread_multiple=canonical["exit"].get("stop_spread_multiple"),
        exit_stop_min_ticks=canonical["exit"].get("stop_min_ticks"),
        exit_follow_emergency_multiple=canonical["exit"].get("lower_follow_emergency_multiple"),
        exit_overrides=exit_overrides,
        parameter_table=parameter_table, reference_dates=reference_dates, frame_sink=frame_sink)
    manifest["canonical_backtest_profile_id"] = canonical["profile_id"]
    manifest["canonical_backtest_profile_hash"] = canonical["profile_sha256"]
    manifest["contract_sha256"] = {
        name: contract_runtime.contract_hash(template)
        for name, template in sorted(contracts.items())
    }
    manifest["contracts_sha256"] = sha256_json(manifest["contract_sha256"])
    write_json(Path(output).with_name(Path(output).stem + "_manifest.json"), manifest)
    return manifest




def spread_accounting_audit(frame: pd.DataFrame, manifest: Mapping[str, Any],
                            canonical: Mapping[str, Any] | None = None
                            ) -> dict[str, Any]:
    
    canonical = CANONICAL if canonical is None else canonical
    problems: list[str] = []
    fee = float(canonical["cost"]["explicit_cost_bps"])

    if canonical["cost"]["spread_mode"] != IMPLICIT_IN_FILL_PRICE:
        problems.append(f"{SPREAD_DOUBLE_COUNT}: Spread accounting differs from the canonical profile")
    if float(canonical["cost"].get("spread_deduction_bps", 0.0)) != 0.0:
        problems.append(f"{SPREAD_DOUBLE_COUNT}: The spread is deducted again despite using actual fill prices")

    filled = frame.loc[frame["status"].eq(ledger.FILLED)] if len(frame) else frame
    identity_gap = None
    if len(filled) and {"gross_bps", "net_bps"} <= set(filled.columns):
        gap = (filled["gross_bps"].to_numpy(float)
               - filled["net_bps"].to_numpy(float))
        identity_gap = float(np.nanmax(np.abs(gap - fee))) if len(gap) else 0.0
        if identity_gap > 1e-6:
            problems.append(
                f"{COST_DUPLICATION}: gross - net differs from the fee {fee} does not match "
                f"(maximum discrepancy {identity_gap:.6f} bps). Costs were deducted twice or "
                "different values were mixed")
    return {"schema": "backtest_accounting_audit.v1", "created_at": now_utc(),
            "ok": not problems, "problems": problems,
            "spread_mode": canonical["cost"]["spread_mode"],
            "spread_deduction_bps": canonical["cost"]["spread_deduction_bps"],
            "explicit_cost_bps": fee,
            "gross_minus_net_max_gap_bps": identity_gap,
            "checked_fills": int(len(filled)),
            "why": "Fill prices come from actual BID/ASK so the spread is already included in profit and loss. "
                   "Deducting it separately is duplication"}




METRIC_DENOMINATORS = {
    "bps_per_decision": "scorable decisions (scorable = FILLED + UNFILLED)",
    "bps_per_fill": "actual fills",
    "bps_per_day": "trading dates",
    "fill_rate": "fills relative to decisions",
    "signal_rate": "signal ticks relative to all ticks (diagnostic only)",
}

FORBIDDEN_METRIC_NAMES = ("bps_per_attempt", "attempts", "attempt_rate")


def block_summary(frame: pd.DataFrame) -> dict[str, Any] | None:
    
    if not len(frame) or "net_bps" not in frame.columns:
        return None
    filled = (frame.loc[frame["status"].eq(ledger.FILLED)]
              if "status" in frame.columns else frame)
    net = pd.to_numeric(filled.get("net_bps"), errors="coerce")
    net = net.loc[net.notna()]
    if not len(net):
        return None
    rows = filled.loc[net.index]
    blocks = net.groupby([rows["symbol"], rows["date"]]).sum()
    by_symbol = net.groupby(rows["symbol"]).sum()
    absolute = by_symbol.abs().sum()
    top = by_symbol.abs().idxmax()
    return {
        "definition": ("block = (stock, date). filled rows net_bps sum. "
                       "Concentration may reflect expression structure rather than a defect — "
                       "ledger day_* columns provide a comparison with the characteristics of that stock"),
        "count": int(len(blocks)),
        "positive_share": float((blocks > 0.0).mean()),
        "net_median": float(blocks.median()),


        "net_total_excluding_top3": (float(blocks.sum() - blocks.nlargest(3).sum())
                                     if len(blocks) > 3 else None),
        "top_symbol": str(top),
        "top_symbol_net": float(by_symbol.loc[top]),
        "top_symbol_abs_share": (float(abs(by_symbol.loc[top]) / absolute)
                                 if absolute > 0.0 else None),
    }


def metric_report(frame: pd.DataFrame, manifest: Mapping[str, Any], *,
                  account_output: Path | None = None, dates: Sequence[str] = (),
                  root: Path = cfg.TICK_ROOT) -> dict[str, Any]:
    
    measured = metrics.measure(frame, manifest)
    report = {"schema": "backtest_metrics.v1", "created_at": now_utc(),
            "eligible_decisions": measured.decisions,
            "scorable": measured.scorable,
            "orders": measured.decisions,
            "fills": measured.fills,
            "unfilled": measured.unfilled,
            "censored": measured.censored,
            "blocked_ticks": measured.blocked_ticks,
            "signal_ticks": measured.signal_ticks,
            "fill_rate": (measured.fills / measured.decisions
                          if measured.decisions else None),
            "net_bps_total": measured.total_net_bps,
            "gross_bps_total": measured.total_gross_bps,
            "net_bps_per_decision": measured.bps_per_decision,
            "net_bps_per_fill": measured.bps_per_fill,


            "net_bps_per_fill_cluster_se": measured.fill_bps_cluster_se or None,
            "net_bps_per_fill_t": measured.fill_bps_t,
            "fill_clusters": measured.clusters,
            "net_bps_per_day": measured.bps_per_day,
            "blocks": block_summary(frame),
            "denominators": METRIC_DENOMINATORS,
            "note": "Fill rates may differ across candidates. When profit improves, both measures are needed to distinguish better signals "
                    "from more selective fills"}
    if "portfolio" in manifest:
        ids = list(frame["contract_id"].unique()) if len(frame) else list(manifest.get("contracts", []))
        if len(ids) != 1 or ids[0] not in manifest["portfolio"]:
            raise ValueError("Account metrics must use one contract manifest for calculation")
        report["portfolio"] = manifest["portfolio"][ids[0]]
        report["objective"] = report["portfolio"]["objective"]
        return report
    if account_output is not None:
        from . import account, amount
        report["amount"] = account.write_report(frame, dates, account_output, root=root,
                                                notional_krw=amount.NOTIONAL_KRW)
        report["account"] = account.write_report(frame, dates, account_output, root=root)
        report["compound"] = account.write_report(frame, dates, account_output, root=root, equity_fraction=0.1)
    return report




def hidden_constants(canonical: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
    
    canonical = CANONICAL if canonical is None else canonical
    return [
        {"constant": "LIMIT_ENTRY", "was": cfg.LIMIT_ENTRY, "location": "config.py",
         "now": f"profile.entry.model = {canonical['entry']['model']}"},
        {"constant": "LIMIT_EXIT", "was": cfg.LIMIT_EXIT, "location": "config.py",
         "now": f"profile.exit.model = {canonical['exit']['model']}"},
        {"constant": "ENTRY_ORDER_MAX_SECONDS", "was": cfg.ENTRY_ORDER_MAX_SECONDS,
         "location": "config.py", "now": "profile.entry.max_rest_seconds"},
        {"constant": "ENTRY_ORDER_MAX_TICKS", "was": cfg.ENTRY_ORDER_MAX_TICKS,
         "location": "config.py", "now": "profile.entry.max_rest_ticks (safeguard)"},
        {"constant": "EXIT_ORDER_RESTS_TO_HORIZON", "was": cfg.EXIT_ORDER_RESTS_TO_HORIZON,
         "location": "config.py", "now": "profile.exit.rests_to_horizon"},
        {"constant": "FEE_BPS", "was": cfg.FEE_BPS, "location": "config.py",
         "now": "profile.cost.explicit_cost_bps"},
        {"constant": "PRIMARY_HORIZON_SECONDS", "was": cfg.PRIMARY_HORIZON_SECONDS,
         "location": "config.py", "now": "profile.horizon.primary_seconds"},
        {"constant": "DEFAULT_QFRAC", "was": fill.DEFAULT_QFRAC, "location": "fill.py",
         "now": "profile.queue.queue_fraction"},
        {"constant": "DEFAULT_UNEXPLAINED_FILL_FRACTION",
         "was": fill.DEFAULT_UNEXPLAINED_FILL_FRACTION, "location": "fill.py",
         "now": "profile.queue.unexplained_fill_fraction"},
        {"constant": "CANCEL_ON_PRICE_CHANGE", "was": fill.CANCEL_ON_PRICE_CHANGE,
         "location": "fill.py", "now": "profile.queue.cancel_on_price_change"},
        {"constant": "decision cadence", "was": "every signal tick (flat if )",
         "location": "ledger.py implicit",
         "now": f"profile.decision.basis = {PROFILE_ID and 'EVERY_TICK'} — explicitly on every tick"},
    ]




def readiness_gate(accounting: Mapping[str, Any], invariants_ok: bool,
                   tests_ok: bool, contract_check: Mapping[str, Any] | None = None,
                   canonical: Mapping[str, Any] | None = None) -> dict[str, Any]:
    
    canonical = CANONICAL if canonical is None else canonical
    profile_defined = bool(canonical.get("profile_sha256"))
    contract_ok = True if contract_check is None else bool(contract_check.get("ok"))
    denominators_ok = all(name not in METRIC_DENOMINATORS
                          for name in FORBIDDEN_METRIC_NAMES)

    if not profile_defined or not contract_ok:
        status, why = BACKTEST_PROTOCOL_AMBIGUOUS, "The canonical profile is missing or differs from the contract"
    elif not accounting.get("ok"):
        status, why = ACCOUNTING_FAILURE, "spread·Cost accounting does not reconcile"
    elif not invariants_ok or not tests_ok:
        status, why = BACKTEST_INVARIANT_FAILURE, "Ledger invariants or tests do not pass"
    else:
        status, why = READY_FOR_CANONICAL_BACKTEST_SEARCH, "All five conditions are satisfied"

    return {"status": status, "why": why,
            "CANONICAL_BACKTEST_PROFILE_DEFINED": profile_defined,
            "BACKTEST_TESTS_PASS": bool(tests_ok),
            "LEDGER_INVARIANTS_PASS": bool(invariants_ok),
            "SPREAD_ACCOUNTING_PASS": bool(accounting.get("ok")),
            "METRIC_DENOMINATORS_PASS": denominators_ok,
            "CONTRACT_MATCHES_PROFILE": contract_ok,
            "profile_sha256": canonical["profile_sha256"],
            "note": "Different profile hashes imply different evaluation environments"}
