"""게이트 ON/OFF 로 같은 원장이 나오는지 91칼럼 전수 대조. 같은 프로세스에서 둘 다 돌린다."""
import os, pathlib, tempfile, time
import numpy as np, pandas as pd
from framework import baselines
from framework.workflows import free_research as F
from framework.Experiments.databento_us_split_20260918 import us

SYMBOLS = os.environ.get("DIFF_SYMBOLS", "NVDA,INTC,AAPL,GOOGL,MU,PLTR,ASML,BMNR").split(",")
DATES = ["20260817", "20260818"]
profile = us.profile(fee_bps=1.0, cash=1_000_000.0, notional=100_000.0)
strategy, _ = F.validate_strategy(baselines.order_flow_imbalance(), require_path_prediction=False)
frozen = F._frozen_strategy(strategy, {"ofi_q": 0.85}, profile)

def run(gate):
    os.environ["FRAMEWORK_KERNEL_GATE"] = gate
    out = pathlib.Path(tempfile.mkdtemp()); t = time.monotonic()
    s = F.replay_variant(frozen, SYMBOLS, DATES, out, 8, us.SPLIT)
    return pd.read_parquet(s["ledger"]), time.monotonic() - t, s

off, t_off, s_off = run("0")
on,  t_on,  s_on  = run("1")
print(f"종목 {len(SYMBOLS)} · 날짜 {len(DATES)}")
print(f"게이트 OFF {t_off/60:.1f}분 · {len(off):,}행 · 체결 {(off['status']=='FILLED').sum():,}")
print(f"게이트 ON  {t_on/60:.1f}분 · {len(on):,}행 · 체결 {(on['status']=='FILLED').sum():,}  → {t_off/t_on:.1f}배\n")
if len(off) != len(on):
    raise SystemExit(f"❌ 행 수 {len(off)} vs {len(on)}")
keys = ["symbol", "date", "entry_tick"]
off = off.sort_values(keys, kind="stable").reset_index(drop=True)
on = on.sort_values(keys, kind="stable").reset_index(drop=True)
bad = []
for c in sorted(set(off.columns) & set(on.columns)):
    a, b = off[c], on[c]
    if pd.api.types.is_numeric_dtype(a) and pd.api.types.is_numeric_dtype(b):
        x, y = a.astype(float).fillna(-9e99), b.astype(float).fillna(-9e99)
        if not np.allclose(x, y, rtol=1e-12, atol=1e-12):
            bad.append(f"{c}(최대차 {(x-y).abs().max():.3g}, {int(((x-y).abs()>1e-12).sum())}행)")
    elif not a.astype(str).equals(b.astype(str)):
        bad.append(f"{c}({int((a.astype(str)!=b.astype(str)).sum())}행)")
print(f"대조 {len(set(off.columns)&set(on.columns))}칼럼 · 불일치 {len(bad)}")
for item in bad[:15]: print("  -", item)
print("\n계좌 요약 대조")
for k in ("net_pnl_krw", "max_drawdown", "fills", "win_rate", "mean_net_pnl_krw", "ending_equity_krw"):
    a, b = s_off["metrics"]["portfolio"].get(k), s_on["metrics"]["portfolio"].get(k)
    mark = "✅" if a == b else "❌"
    print(f"  {mark} {k:20s} {a} / {b}")
print("\n=== 판정:", "❌ 불일치" if bad else "✅ 원장·계좌가 완전히 같다")
