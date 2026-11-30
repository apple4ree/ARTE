"""추적 폭 -20bp vs 2칸: 실제로 발동하는지 청산 사유로 본다."""
import os, pathlib, tempfile, time
import pandas as pd
from framework.portfolio import active_inputs
busy = active_inputs()
if busy: raise SystemExit("다른 재생 작업이 돌고 있다:\n  " + "\n  ".join(busy))
from framework import baselines
from framework.workflows import free_research as F
from framework.Experiments.databento_us_split_20260918 import us

SYMS = os.environ.get("SYMS", "ASML,NVDA,IREN,BMNR").split(",")
DATES = os.environ.get("DATES", "20260817").split(",")
rows = []
for label, patch in (("-20bp", {"trailing_drawdown_gross_bps": -20.0, "trailing_drawdown_ticks": None}),
                     ("2칸",  {"trailing_drawdown_gross_bps": None, "trailing_drawdown_ticks": 2.0})):
    p = us.profile(fee_bps=2.5, cash=1_000_000.0, notional=100_000.0)
    p["exit"] = {**p["exit"], **patch}; p["profile_id"] += "_" + label
    st, _ = F.validate_strategy(baselines.order_flow_imbalance(), require_path_prediction=False)
    frozen = F._frozen_strategy(st, {"ofi_q": 0.85}, p)
    out = pathlib.Path(tempfile.mkdtemp()); t0 = time.monotonic()
    s = F.replay_variant(frozen, SYMS, DATES, out, 6, us.SPLIT)
    led = pd.read_parquet(s["ledger"]); f = led[led["status"] == "FILLED"]
    m = s["metrics"]["portfolio"]
    hold = f["exit_time"] - f["fill_time"]
    for sym, gr in f.groupby("symbol"):
        h = gr["exit_time"] - gr["fill_time"]
        rows.append({"설정": label, "종목": sym, "체결": len(gr),
                     "추적청산%": round(gr["exit_reason"].astype(str).str.startswith("trailing").mean()*100, 1),
                     "보유중앙s": round(float(h.median()), 1),
                     "net": round(float(gr["net_pnl_krw"].sum()), 1)})
    rows.append({"설정": label, "종목": "— 전체", "체결": len(f),
                 "추적청산%": round(f["exit_reason"].astype(str).str.startswith("trailing").mean()*100, 1),
                 "보유중앙s": round(float(hold.median()), 1), "net": round(m.get("net_pnl_krw", 0), 1)})
    print(pd.DataFrame(rows).to_string(index=False), flush=True)
    print(f"  ({label} {(time.monotonic()-t0)/60:.1f}분)\n", flush=True)
