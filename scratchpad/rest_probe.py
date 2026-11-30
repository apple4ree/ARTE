"""진입 주문 대기 설정이 결정 수와 체결률에 미치는 영향. 발굴 구간 1종목-1일."""
import os, pathlib, tempfile, time
import pandas as pd
from framework.portfolio import active_inputs
busy = active_inputs()
if busy: raise SystemExit("다른 재생 작업이 돌고 있다:\n  " + "\n  ".join(busy))
from framework import baselines
from framework.workflows import free_research as F
from framework.Experiments.databento_us_split_20260918 import us

SYM = os.environ.get("PROBE_SYMBOL", "NVDA"); DATE = os.environ.get("PROBE_DATE", "20260817")
Q = float(os.environ.get("PROBE_Q", "0.85"))
CASES = [(10.0, 100), (10.0, 20000), (30.0, 20000)]
out = []
for seconds, ticks in CASES:
    p = us.profile(fee_bps=2.5, cash=1_000_000.0, notional=100_000.0)
    p["entry"] = {**p["entry"], "max_rest_seconds": seconds, "max_rest_ticks": ticks}
    p["profile_id"] += f"_R{seconds:g}S{ticks}T"
    st, _ = F.validate_strategy(baselines.order_flow_imbalance(), require_path_prediction=False)
    frozen = F._frozen_strategy(st, {"ofi_q": Q}, p)
    root = pathlib.Path(tempfile.mkdtemp()); t0 = time.monotonic()
    s = F.replay_variant(frozen, [SYM], [DATE], root, 4, us.SPLIT)
    led = pd.read_parquet(s["ledger"]); m = s["metrics"]["portfolio"]
    filled = int((led["status"] == "FILLED").sum())
    out.append({"대기초": seconds, "틱상한": ticks, "결정": len(led), "체결": filled,
                "체결률%": round(filled / max(1, len(led)) * 100, 3),
                "net": round(m.get("net_pnl_krw", 0), 1),
                "분": round((time.monotonic() - t0) / 60, 1)})
    print(pd.DataFrame(out).to_string(index=False), flush=True)
print(f"\n{SYM} {DATE} · 진입 BL_OFI q={Q} · 수수료 2.5bp")
