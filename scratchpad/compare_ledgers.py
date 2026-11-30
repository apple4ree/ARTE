"""저장된 새 엔진 원장을 기준 원장과 행 단위로 대조한다.

계약 id 는 경로마다 규칙이 달라서(발굴은 `<이름>__V<변이>`, 직접 재생은 `<이름>`) 그것으로
맞추지 않는다. 대신 **각 원장에서 계약 하나만 남기고** 나머지를 통째로 비교한다.
"""
import json, pathlib, sys
import numpy as np, pandas as pd

OUT = pathlib.Path("scratchpad/diffout")
KEYS = ["symbol", "date", "entry_tick"]
IGNORE = {"contract_id", "order_id"}          # 경로마다 이름 규칙이 다르다

def one_contract(frame, cid=None):
    ids = frame["contract_id"].dropna().unique()
    if cid is not None and cid in set(ids):
        return frame[frame["contract_id"] == cid]
    if len(ids) != 1:
        raise SystemExit(f"계약이 하나가 아니다: {sorted(ids)[:4]}")
    return frame[frame["contract_id"] == ids[0]]

bad_any = False
for meta_path in sorted(OUT.glob("*.json")):
    name = meta_path.stem
    meta = json.loads(meta_path.read_text())
    old = one_contract(pd.read_parquet(meta["reference_ledger"]), meta["reference_contract_id"])
    new = one_contract(pd.read_parquet(OUT / f"{name}.parquet"))
    print(f"\n── {name}  기준 {len(old):,}행 / 새 {len(new):,}행  (재생 {meta['minutes']}분)")
    if len(old) != len(new):
        print("   ❌ 행 수 불일치"); bad_any = True; continue
    old = old.sort_values(KEYS, kind="stable").reset_index(drop=True)
    new = new.sort_values(KEYS, kind="stable").reset_index(drop=True)
    shared = sorted((set(old.columns) & set(new.columns)) - IGNORE)
    bad = []
    for c in shared:
        a, b = old[c], new[c]
        if pd.api.types.is_numeric_dtype(a) and pd.api.types.is_numeric_dtype(b):
            if not np.allclose(a.astype(float).fillna(-9e99), b.astype(float).fillna(-9e99),
                               rtol=1e-9, atol=1e-9):
                d = (a.astype(float).fillna(-9e99) - b.astype(float).fillna(-9e99)).abs()
                bad.append(f"{c}(최대차 {d.max():.3g}, {int((d>1e-9).sum())}행)")
        elif not a.astype(str).equals(b.astype(str)):
            bad.append(f"{c}({int((a.astype(str)!=b.astype(str)).sum())}행)")
    print(f"   대조 {len(shared)}칼럼 · 불일치 {len(bad)}")
    if bad:
        bad_any = True
        for item in bad[:15]: print("     -", item)
    else:
        print("     전부 일치 ✅")
    print(f"   net 합 기준 {old['net_bps'].sum():,.6f} / 새 {new['net_bps'].sum():,.6f}")
    print(f"   체결   기준 {(old['status']=='FILLED').sum():,} / 새 {(new['status']=='FILLED').sum():,}")
print("\n=== 판정:", "❌ 불일치 있음" if bad_any else "✅ 새 엔진이 옛 엔진과 같은 원장을 낸다")
