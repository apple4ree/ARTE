"""발굴에서 나온 부모·자식의 최적 파라미터를 얼려 검증·Final 을 돌린다.

정제가 다 끝나기 전에 run 이 끊겼을 때, 이미 확정된 것만으로 3구간 표를 만든다.
발굴 성적으로 고르지 않는다 — 있는 전략을 **전부** 얼린다.
"""
import json, os, pathlib, time
import pandas as pd
from framework.portfolio import active_inputs
busy = active_inputs()
if busy: raise SystemExit("다른 재생 작업이 돌고 있다:\n  " + "\n  ".join(busy))
from framework.workflows import free_research as F
from framework.Experiments.databento_us_split_20260918 import us, us_research as R

RUN = pathlib.Path(os.environ["RUN"])
OUT = RUN / "90_parent_child_eval"; OUT.mkdir(parents=True, exist_ok=True)
WORKERS = int(os.environ.get("WORKERS", "16"))
profile = json.loads((RUN / "launch.json").read_text())
prof = us.profile(fee_bps=profile["fee_bps"], cash=profile["cash"], notional=profile["notional"])

def best_params(study_path):
    s = json.loads(pathlib.Path(study_path).read_text())
    best = s.get("best_trial_number")
    for t in s.get("trials", []):
        if t["number"] == best and t["state"] == "COMPLETE":
            return t["parameters"], t["value"]
    done = [t for t in s.get("trials", []) if t["state"] == "COMPLETE"]
    if not done: return None, None
    t = max(done, key=lambda x: x["value"]); return t["parameters"], t["value"]

frozen, discovery_value = {}, {}
# 부모
known = json.loads((RUN / "01_knowledge_strategies.json").read_text())
for st in known["payload"]["strategies"] if "payload" in known else known["strategies"]:
    sid = st["strategy_id"]
    sp = RUN / "02_discovery/units" / sid / "optuna_study.json"
    if not sp.is_file(): continue
    params, value = best_params(sp)
    if params is None: continue
    frozen[sid] = F._frozen_strategy(st, params, prof); discovery_value[sid] = value
# 정제 자식 (끝난 것만)
for sp in sorted(RUN.glob("03_refinement/rounds/*/*/*/candidates/*/optuna_study.json")):
    sid = sp.parent.name
    stf = sp.parent / "strategy.json"
    if not stf.is_file(): continue
    params, value = best_params(sp)
    if params is None: continue
    st = json.loads(stf.read_text()); st = st.get("payload", st)
    frozen[sid] = F._frozen_strategy(st, params, prof); discovery_value[sid] = value

print(f"동결 {len(frozen)}개: {', '.join(sorted(frozen))}\n", flush=True)
rows = {}
for stage, dates in (("검증", R.VALIDATION), ("Final", R.FINAL)):
    t0 = time.monotonic()
    got = F.replay_variant_batch(frozen, R.STOCKS, list(dates), OUT / stage, WORKERS, us.SPLIT)
    for sid, s in got.items():
        m = (s.get("metrics") or {}).get("portfolio") or {}
        rows.setdefault(sid, {})[stage] = (m.get("net_pnl_krw"), m.get("fills"), m.get("win_rate"))
    print(f"{stage} 끝 · {(time.monotonic()-t0)/60:.1f}분", flush=True)

out = []
for sid in sorted(rows):
    v = rows[sid]
    out.append({"전략": sid, "발굴net": round(discovery_value.get(sid) or 0, 0),
                "검증net": round(v.get("검증", (0,))[0] or 0, 0), "검증체결": v.get("검증", (0,0))[1],
                "Final_net": round(v.get("Final", (0,))[0] or 0, 0), "Final체결": v.get("Final", (0,0))[1],
                "Final승률": round(v.get("Final", (0,0,0))[2] or 0, 3)})
df = pd.DataFrame(out)
print("\n" + df.to_string(index=False))
df.to_csv(OUT / "summary.csv", index=False)
print(f"\n세 구간 모두 양수: {sum(1 for r in out if r['발굴net']>0 and r['검증net']>0 and r['Final_net']>0)}/{len(out)}")
print(f"Final 양수: {sum(1 for r in out if r['Final_net']>0)}/{len(out)}")
print("저장:", OUT / "summary.csv")
