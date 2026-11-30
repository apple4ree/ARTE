import os, tempfile, pathlib, time
import pandas as pd
from framework import baselines
from framework.workflows import free_research as F
from framework.Experiments.databento_us_split_20260918 import us

profile = us.profile(fee_bps=1.0, cash=1_000_000.0, notional=100_000.0)
strategy, _ = F.validate_strategy(baselines.order_flow_imbalance(), require_path_prediction=False)
frozen = F._frozen_strategy(strategy, {"ofi_q": 0.85}, profile)
out = pathlib.Path(tempfile.mkdtemp())
t = time.monotonic()
s = F.replay_variant(frozen, ["BMNR"], ["20260817"], out, 1, us.SPLIT)
df = pd.read_parquet(s["ledger"])
f = df[df["status"] == "FILLED"]
tag = "ON " if os.environ.get("FRAMEWORK_KERNEL_GATE", "1") != "0" else "OFF"
print(f"게이트 {tag} · {time.monotonic()-t:.0f}초 · 주문 {s['metrics']['orders']:,} · 체결 {len(f):,}")
if len(f):
    print("  exit_reason:", dict(f["exit_reason"].value_counts()))
    print(f"  보유시간 중앙 {f['holding_seconds'].median():.1f}초 · net합 {f['net_bps'].sum():.2f}")
