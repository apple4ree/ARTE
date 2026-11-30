import json, pathlib, tempfile, time
import pandas as pd, numpy as np
from framework.workflows import free_research as F
from framework.Experiments.databento_us_split_20260918 import us

D = pathlib.Path("framework/Experiments/databento_us_split_20260918/research_20260919T114447Z")
units = json.loads((D / "04_frozen_strategies.json").read_text())["payload"]["units"]
dates = sorted(json.loads((D / "launch.json").read_text())["discovery"])
bad_total = {}
for name, unit in list(units.items())[:2]:
    ds = unit["discovery_summary"]
    ref = pd.read_parquet(ds["ledger"])
    cid = ds["ledger_contract_id"]
    old = ref[ref["contract_id"] == cid].reset_index(drop=True)
    symbols = list(unit["symbols_by_date"][dates[0]])
    out = pathlib.Path(tempfile.mkdtemp()); t = time.monotonic()
    s = F.replay_variant(unit, symbols, dates, out, 8, us.SPLIT)
    wall = time.monotonic() - t
    allnew = pd.read_parquet(s["ledger"])
    print(f"\n── {name} · 기준 {cid} {len(old):,}행 · 새 엔진 계약 {sorted(allnew['contract_id'].dropna().unique())[:2]}")
    new = allnew[allnew["contract_id"] == cid].reset_index(drop=True)
    print(f"   새 엔진 {len(new):,}행 · {wall/60:.1f}분")
    if len(old) != len(new):
        print(f"   ❌ 행 수 {len(old)} vs {len(new)}"); bad_total[name] = ["ROW_COUNT"]; continue
    bad = []
    for c in sorted(set(old.columns) & set(new.columns)):
        a, b = old[c], new[c]
        try:
            if pd.api.types.is_numeric_dtype(a) and pd.api.types.is_numeric_dtype(b):
                if not np.allclose(a.astype(float).fillna(-9e99), b.astype(float).fillna(-9e99),
                                   rtol=1e-9, atol=1e-9): bad.append(c)
            elif not a.astype(str).equals(b.astype(str)): bad.append(c)
        except Exception as e:
            bad.append(f"{c}({type(e).__name__})")
    bad_total[name] = bad
    print(f"   대조 {len(set(old.columns)&set(new.columns))}칼럼 · 불일치 {len(bad)} → {bad[:12] if bad else '없음 ✅'}")
    print(f"   net 합 옛 {old['net_bps'].sum():,.6f} / 새 {new['net_bps'].sum():,.6f}")
    print(f"   체결   옛 {(old['status']=='FILLED').sum():,} / 새 {(new['status']=='FILLED').sum():,}")
print("\n=== 최종:", "전부 일치 ✅" if all(not v for v in bad_total.values()) else f"불일치 {bad_total}")
