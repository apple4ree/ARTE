"""미국장 추적 폭을 쓸어본다. bp 고정 vs 칸 고정.

발굴 구간에서만 돈다. 진입은 비교군(OFI)으로 고정해 — 가설 탐색과 섞이지 않게 한다.
"""
import json, os, pathlib, tempfile, time
import pandas as pd
from framework import baselines
from framework.workflows import free_research as F
from framework.Experiments.databento_us_split_20260918 import us, us_research as R

from framework.portfolio import active_inputs
busy = active_inputs()
if busy:
    raise SystemExit("다른 재생 작업이 돌고 있다. 끝나고 띄워라:\n  " + "\n  ".join(busy))

SYMBOLS = os.environ["SWEEP_SYMBOLS"].split(",")
DATES = R.DISCOVERY[:int(os.environ.get("SWEEP_DAYS", "8"))]
WORKERS = int(os.environ.get("SWEEP_WORKERS", "8"))
# 지금 돌고 있는 값(-20bp)과, 칸 기준 후보들
CASES = [("bp", -20.0), ("bp", -10.0), ("tick", 1), ("tick", 2), ("tick", 3), ("tick", 5), ("tick", 8)]

def build(kind, value):
    p = us.profile(fee_bps=1.0, cash=1_000_000.0, notional=100_000.0)
    if kind == "bp":
        p["exit"]["trailing_drawdown_gross_bps"] = float(value)
        p["exit"].pop("trailing_drawdown_ticks", None)
        p["profile_id"] += f"_TRAIL{abs(value):g}BP"
    else:
        p["exit"]["trailing_drawdown_gross_bps"] = None
        p["exit"]["trailing_drawdown_ticks"] = float(value)
        p["profile_id"] += f"_TRAIL{value:g}TICK"
    return p

out = []
for kind, value in CASES:
    profile = build(kind, value)
    strategy, _ = F.validate_strategy(baselines.order_flow_imbalance(), require_path_prediction=False)
    frozen = F._frozen_strategy(strategy, {"ofi_q": 0.85}, profile)
    root = pathlib.Path(tempfile.mkdtemp()); t = time.monotonic()
    s = F.replay_variant(frozen, SYMBOLS, list(DATES), root, WORKERS, us.SPLIT)
    led = pd.read_parquet(s["ledger"]); f = led[led["status"] == "FILLED"]
    m = s["metrics"]["portfolio"]
    hold = (f["exit_time"] - f["fill_time"]) if {"exit_time", "fill_time"} <= set(f.columns) else None
    trail = f["exit_reason"].astype(str).str.startswith("trailing").mean() * 100 if len(f) else 0.0
    out.append({"기준": f"{value}{'bp' if kind=='bp' else '칸'}", "체결": len(f),
                "net": round(m.get("net_pnl_krw", 0), 1),
                "체결당net": round(m.get("mean_net_pnl_krw", 0), 3),
                "승률%": round(m.get("win_rate", 0) * 100, 1),
                "추적청산%": round(trail, 1),
                "보유중앙s": round(float(hold.median()), 0) if hold is not None and len(f) else None,
                "분": round((time.monotonic() - t) / 60, 1)})
    print(pd.DataFrame(out).to_string(index=False), flush=True)
print("\n종목", len(SYMBOLS), "· 날짜", len(DATES), "· 진입 BL_OFI q=0.85 고정")
