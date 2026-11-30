"""Final 원장이 나오면 종목별 실제 수수료로 재계산한다."""
import pathlib
import numpy as np, pandas as pd
D = pathlib.Path("framework/Experiments/databento_us_split_20260918/research_20260928T054203Z/90_parent_child_eval")
led = D/"Final/ledger.parquet"
if not led.is_file():
    raise SystemExit("Final 원장 아직 없음")
df = pd.read_parquet(led, columns=["contract_id","symbol","status","executed_quantity",
                                   "exit_value_krw","net_pnl_krw","cost_krw"])
df = df[df["status"]=="FILLED"].copy()
df["s"] = df["contract_id"].str.split("__V").str[0]
sh = df["executed_quantity"].astype(float); sell = df["exit_value_krw"].astype(float)
df["true"] = np.maximum(0.35, sh*0.0035)*2 + sell*0.0000278 + sh*0.000166
df["adj"] = df["net_pnl_krw"] + df["cost_krw"] - df["true"]
g = df.groupby("s").agg(fills=("net_pnl_krw","size"), net25=("net_pnl_krw","sum"),
                        cost25=("cost_krw","sum"), true=("true","sum"), adj=("adj","sum"))
g["ratio"] = g["adj"]/g["true"]*100
print("== Final 4일 · 4/4/4 run")
print(g.sort_values("adj", ascending=False).round(0).to_string())
print(f"\n합계  0.025% ${g['net25'].sum():+,.0f}  →  종목별 실제 ${g['adj'].sum():+,.0f}")
print(f"양수  {int((g['net25']>0).sum())}/{len(g)}  →  {int((g['adj']>0).sum())}/{len(g)}")
