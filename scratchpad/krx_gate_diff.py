"""커널 청산 게이트를 한국 데이터로 켜고 끈 결과 대조. 원장 전 칼럼."""
import os, pathlib, tempfile, time
import numpy as np, pandas as pd
from framework.portfolio import active_inputs
busy = active_inputs()
if busy: raise SystemExit("다른 재생 작업이 돌고 있다:\n  " + "\n  ".join(busy))
from framework import baselines, canonical as K
from framework.config import TICK_ROOT
from framework.workflows import free_research as F

SYMBOLS = os.environ.get("KRX_SYMBOLS", "005930,000660,005380").split(",")
DATES = os.environ.get("KRX_DATES", "20260423,20260424").split(",")
profile = K.trailing900_exit_profile(max_open_orders=10)
strategy, _ = F.validate_strategy(baselines.order_flow_imbalance(), require_path_prediction=False)
frozen = F._frozen_strategy(strategy, {"ofi_q": 0.85}, profile)

def run(gate):
    os.environ["FRAMEWORK_KERNEL_GATE"] = gate
    out = pathlib.Path(tempfile.mkdtemp()); t = time.monotonic()
    s = F.replay_variant(frozen, SYMBOLS, DATES, out, 6, pathlib.Path(TICK_ROOT))
    return pd.read_parquet(s["ledger"]), time.monotonic() - t, s

off, t_off, s_off = run("0")
on,  t_on,  s_on  = run("1")
print(f"한국 {len(SYMBOLS)}종목 × {len(DATES)}일 · 수수료 {profile['portfolio']['fee_bps']}bp")
print(f"게이트 OFF {t_off/60:.1f}분 · {len(off):,}행 · 체결 {(off['status']=='FILLED').sum():,}")
print(f"게이트 ON  {t_on/60:.1f}분 · {len(on):,}행 · 체결 {(on['status']=='FILLED').sum():,}  → {t_off/max(t_on,1e-9):.1f}배\n")
if len(off) != len(on): raise SystemExit(f"❌ 행 수 {len(off)} vs {len(on)}")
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
for i in bad[:10]: print("  -", i)
print("\n계좌 요약")
for k in ("net_pnl_krw","max_drawdown","fills","win_rate","mean_net_pnl_krw","ending_equity_krw"):
    a, b = s_off["metrics"]["portfolio"].get(k), s_on["metrics"]["portfolio"].get(k)
    print(f"  {'✅' if a==b else '❌'} {k:20s} {a} / {b}")
print("\n=== 판정:", "❌ 불일치" if bad else "✅ 한국장에서도 완전히 같다")
