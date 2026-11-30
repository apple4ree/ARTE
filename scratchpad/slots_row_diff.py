"""자리 거절 행을 안 만들어도 체결·손익이 같은지 본다. 이전 커밋과 지금을 같은 입력으로 비교."""
import os, pathlib, subprocess, sys, tempfile, time, json
import pandas as pd
from framework.portfolio import active_inputs
busy = active_inputs()
if busy: raise SystemExit("다른 재생 작업이 돌고 있다:\n  " + "\n  ".join(busy))
from framework import baselines, canonical as K
from framework.workflows import free_research as F

MARKET = os.environ.get("FRAMEWORK_MARKET")
if MARKET:
    from framework.Experiments.databento_us_split_20260918 import us
    profile = us.profile(fee_bps=2.5, cash=1_000_000.0, notional=100_000.0,
                         max_open_orders=int(os.environ.get("SLOTS", "2")))
    root = us.SPLIT
else:
    profile = K.trailing900_exit_profile(max_open_orders=int(os.environ.get("SLOTS", "2")))
    from framework.config import TICK_ROOT
    root = pathlib.Path(TICK_ROOT)
SYMBOLS = os.environ["DIFF_SYMBOLS"].split(",")
DATES = os.environ["DIFF_DATES"].split(",")
strategy, _ = F.validate_strategy(baselines.order_flow_imbalance(), require_path_prediction=False)
frozen = F._frozen_strategy(strategy, {"ofi_q": float(os.environ.get("Q", "0.85"))}, profile)
out = pathlib.Path(tempfile.mkdtemp()); t = time.monotonic()
s = F.replay_variant(frozen, SYMBOLS, DATES, out, 6, root)
led = pd.read_parquet(s["ledger"]); m = s["metrics"]["portfolio"]
print(json.dumps({"행": len(led), "체결": int((led["status"]=="FILLED").sum()),
                  "net_pnl": m.get("net_pnl_krw"), "mdd": m.get("max_drawdown"),
                  "승률": m.get("win_rate"), "자리없어놓침": m.get("skipped_slots_full"),
                  "분": round((time.monotonic()-t)/60, 1)}, ensure_ascii=False))
