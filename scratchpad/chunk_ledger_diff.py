"""날짜를 나눠 돌린 결과가 한꺼번에 돌린 결과와 같은지 91칼럼 전수 대조."""
import os, pathlib, tempfile, time
import numpy as np, pandas as pd
from framework import baselines
from framework.workflows import free_research as F
from framework.Experiments.databento_us_split_20260918 import us

SYMBOLS = os.environ.get("DIFF_SYMBOLS", "BMNR,PLTR,ASML").split(",")
DATES = os.environ.get("DIFF_DATES", "20260817,20260818,20260819,20260820").split(",")
WORKERS = int(os.environ.get("DIFF_WORKERS", "4"))
profile = us.profile(fee_bps=1.0, cash=1_000_000.0, notional=100_000.0)
strategy, _ = F.validate_strategy(baselines.order_flow_imbalance(), require_path_prediction=False)
frozen = F._frozen_strategy(strategy, {"ofi_q": 0.85}, profile)

def run(chunk):
    os.environ["FRAMEWORK_DATE_CHUNK"] = str(chunk)
    out = pathlib.Path(tempfile.mkdtemp()); t = time.monotonic()
    s = F.replay_variant(frozen, SYMBOLS, DATES, out, WORKERS, us.SPLIT)
    return pd.read_parquet(s["ledger"]), time.monotonic() - t, s

whole, t_w, s_w = run(0)
split, t_s, s_s = run(1)
print(f"종목 {len(SYMBOLS)} · 날짜 {len(DATES)} · 워커 {WORKERS}")
print(f"한꺼번에 {t_w/60:.1f}분 · {len(whole):,}행 · 체결 {(whole['status']=='FILLED').sum():,}")
print(f"하루씩   {t_s/60:.1f}분 · {len(split):,}행 · 체결 {(split['status']=='FILLED').sum():,}\n")
if len(whole) != len(split):
    raise SystemExit(f"❌ 행 수 {len(whole)} vs {len(split)}")
keys = ["symbol", "date", "entry_tick"]
whole = whole.sort_values(keys, kind="stable").reset_index(drop=True)
split = split.sort_values(keys, kind="stable").reset_index(drop=True)
bad = []
for c in sorted(set(whole.columns) & set(split.columns)):
    a, b = whole[c], split[c]
    if pd.api.types.is_numeric_dtype(a) and pd.api.types.is_numeric_dtype(b):
        x, y = a.astype(float).fillna(-9e99), b.astype(float).fillna(-9e99)
        if not np.allclose(x, y, rtol=1e-12, atol=1e-12):
            bad.append(f"{c}(최대차 {(x-y).abs().max():.3g}, {int(((x-y).abs()>1e-12).sum())}행)")
    elif not a.astype(str).equals(b.astype(str)):
        bad.append(f"{c}({int((a.astype(str)!=b.astype(str)).sum())}행)")
print(f"대조 {len(set(whole.columns)&set(split.columns))}칼럼 · 불일치 {len(bad)}")
for item in bad[:15]: print("  -", item)
print("\n계좌 요약 대조")
for k in ("net_pnl_krw", "max_drawdown", "fills", "win_rate", "mean_net_pnl_krw", "ending_equity_krw"):
    a, b = s_w["metrics"]["portfolio"].get(k), s_s["metrics"]["portfolio"].get(k)
    print(f"  {'✅' if a == b else '❌'} {k:20s} {a} / {b}")
print("\n=== 판정:", "❌ 불일치" if bad else "✅ 원장·계좌가 완전히 같다")
