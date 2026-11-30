"""주문 크기 민감도. 동결 전략을 그대로 쓰고 주문·계좌를 1/N 로 줄여 Final 을 다시 잰다.

주문이 BID1 표시 잔량의 중앙 5.5배(p90 29배)라, 줄 대기 모델이 낙관적이면 결과가 부풀려진다.
계좌도 같은 배율로 줄여 자리 사용률을 같게 둔다 — 그래야 % 수익률이 비교된다.
"""
import copy, json, os, pathlib, time
import pandas as pd
from framework.portfolio import active_inputs
busy = active_inputs()
if busy: raise SystemExit("다른 재생 작업이 돌고 있다:\n  " + "\n  ".join(busy))
from framework.config import sha256_json
from framework.workflows import free_research as F
from framework.Experiments.databento_us_split_20260918 import us, us_research as R

RUN = pathlib.Path(os.environ["RUN"])
DIV = float(os.environ.get("DIVISOR", "10"))
OUT = RUN / f"91_size_div{DIV:g}"
WORKERS = int(os.environ.get("WORKERS", "12"))
units = json.loads((RUN/"04_frozen_strategies.json").read_text())["payload"]["units"]
frozen = {}
for sid, u in units.items():
    f = copy.deepcopy(dict(u))
    p = f["execution_profile"]
    p["portfolio"] = {**p["portfolio"],
                      "initial_cash_krw": p["portfolio"]["initial_cash_krw"] / DIV,
                      "notional_krw": p["portfolio"]["notional_krw"] / DIV}
    p["profile_id"] = f"{p['profile_id']}__DIV{DIV:g}"
    p.pop("profile_sha256", None); p["profile_sha256"] = sha256_json(p)[:16]
    frozen[sid] = f
pf = frozen[list(frozen)[0]]["execution_profile"]["portfolio"]
print(f"동결 {len(frozen)}개 · 계좌 ${pf['initial_cash_krw']:,.0f} · 주문 ${pf['notional_krw']:,.0f}", flush=True)
t0 = time.monotonic()
got = F.replay_variant_batch(frozen, R.STOCKS, list(R.FINAL), OUT, WORKERS, us.SPLIT)
print(f"재생 {(time.monotonic()-t0)/60:.1f}분", flush=True)
rows = []
for sid, s in got.items():
    m = (s.get("metrics") or {}).get("portfolio") or {}
    rows.append({"전략": sid, "순이익": m.get("net_pnl_krw"), "체결": m.get("fills"),
                 "승률": m.get("win_rate"), "MDD": m.get("max_drawdown"),
                 "수익률%": (m.get("net_pnl_krw") or 0)/pf["initial_cash_krw"]*100})
d = pd.DataFrame(rows).sort_values("전략")
print(d.round(4).to_string(index=False))
d.to_csv(OUT/"summary.csv", index=False)
print(f"\n양수 {int((d['순이익']>0).sum())}/{len(d)} · 수익률 중앙 {d['수익률%'].median():.2f}%")
print("저장:", OUT/"summary.csv")
