from framework import canonical as K, market
from framework.config import sha256_json

CLOSE_GUARD = {"entry_cutoff": "15:55:00", "flatten_start": "15:57:00", "flatten_market": "15:59:00"}
ENTRY_MAX_REST_TICKS_US = 20_000
FEE_BPS_US = 0.59375
CASH_USD = 1_000_000.0
NOTIONAL_USD = 100_000.0
SESSION = {"open": "09:30:00", "close": "16:00:00", "timezone": "America/New_York"}

def profile(*, fee_bps: float = FEE_BPS_US, cash: float = CASH_USD, notional: float = NOTIONAL_USD,
            max_open_orders: int = 10, close_guard: bool = True):
    
    result = K.trailing900_exit_profile(max_open_orders=max_open_orders,
                                        close_guard=CLOSE_GUARD if close_guard else None)











    result["entry"] = {**result["entry"], "max_rest_ticks": ENTRY_MAX_REST_TICKS_US,
                       "timeout_note": "Clock time takes priority. The tick limit is only a safeguard — US ticks are dense"
                                       " canonical 100 so the upper limit is reached first"}
    result["profile_id"] = f"US_XNAS_TRAILING900_V2_FEE{fee_bps:g}BP"
    result["portfolio"].update({"initial_cash_krw": float(cash), "notional_krw": float(notional),
                                "fee_bps": float(fee_bps)})


    table = market.fee_bps_by_symbol()
    if table:
        result["portfolio"]["fee_bps_by_symbol"] = table
    result["portfolio"]["currency"] = "USD"
    result["portfolio"]["currency_note"] = "field name krw is retained for compatibility. Values are in USD"
    result["cost"] = {**result.get("cost", {}), "explicit_cost_bps": float(fee_bps),
                      "note": "US fees are fixed per share, so order notional changes bps the value. Here, fixed bps is used as an approximation"}
    result["session"] = {**(result.get("session") or {}), "market": "XNAS", **SESSION,

                         "start": SESSION["open"], "end_exclusive": SESSION["close"],
                         "closing_auction": "excluded", **({"close_guard": CLOSE_GUARD} if close_guard else {})}
    result.pop("profile_sha256", None)
    result["profile_sha256"] = sha256_json(result)[:16]
    return result
