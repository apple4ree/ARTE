"""폭주한 Agent 가설을 그대로 재현해 틱 상한의 효과를 잰다."""
import json, os, pathlib, tempfile, time
import pandas as pd
from framework.portfolio import active_inputs
busy = active_inputs()
if busy: raise SystemExit("다른 재생 작업이 돌고 있다:\n  " + "\n  ".join(busy))
from framework.workflows import free_research as F
from framework.Experiments.databento_us_split_20260918 import us

RUN = pathlib.Path(os.environ["BLOWUP_RUN"])
SYMS = os.environ.get("PROBE_SYMBOLS", "NVDA,INTC,AAPL,MU").split(",")
DATES = os.environ.get("PROBE_DATES", "20260817").split(",")
resp = json.loads((RUN / "strategy_agent_response.json").read_text())
hyp = resp["strategies"][0]; var = hyp["variants"][0]
# validate_strategy 는 방향 하나를 평평한 형태로 받는다
strategy = {"strategy_id": f'{hyp["strategy_id"]}__{var["variant_id"]}',
            "title": hyp.get("title", ""), "rationale": hyp.get("rationale", ""),
            "entry_expression": var["entry_expression"],
            "parameters": var.get("parameters", []), "claims": hyp.get("claims", [])}
params = {"C1_LEVEL_Q": 0.6, "C2_LEVEL_Q": 0.6}   # 죽었던 시도 #1 (스프레드 게이트는 프레임워크가 따로 붙이므로 여기선 뺀다)
out = []
for slots in (10, 2, 1):
    ticks = 20000
    p = us.profile(fee_bps=2.5, cash=1_000_000.0, notional=100_000.0, max_open_orders=slots)
    p["entry"] = {**p["entry"], "max_rest_ticks": ticks}
    p["profile_id"] += f"_T{ticks}_S{slots}"
    cand, issues = F.validate_strategy(strategy, require_path_prediction=False)
    if cand is None: raise SystemExit(f"후보 거절: {issues}")
    frozen = F._frozen_strategy(cand, params, p)
    root = pathlib.Path(tempfile.mkdtemp()); t0 = time.monotonic()
    s = F.replay_variant(frozen, SYMS, DATES, root, 8, us.SPLIT)
    led = pd.read_parquet(s["ledger"])
    man = json.loads(pathlib.Path(str(s["ledger"]).replace(".parquet", "_manifest.json")).read_text()) \
        if pathlib.Path(str(s["ledger"]).replace(".parquet", "_manifest.json")).exists() else {}
    tot = man.get("totals", {})
    filled = int((led["status"] == "FILLED").sum())
    out.append({"칸": slots, "신호틱": tot.get("raw_signal_ticks"), "차단": tot.get("blocked_signal_ticks"),
                "결정": len(led), "체결": filled,
                "체결률%": round(filled / max(1, len(led)) * 100, 3),
                "분": round((time.monotonic() - t0) / 60, 1)})
    print(pd.DataFrame(out).to_string(index=False), flush=True)
print(f"\n{len(SYMS)}종목 × {len(DATES)}일 · KS001 D1 · C1=C2=0.6 · 틱상한 20000 · 동시 주문 칸 효과")
