"""게이트 전 프로파일(NVDA 1종목 1일 = 241초)과 같은 조건으로 다시 잰다."""
import time, tempfile, pathlib
from framework import baselines
from framework.workflows import free_research as F
from framework.Experiments.databento_us_split_20260918 import us

profile = us.profile(fee_bps=1.0, cash=1_000_000.0, notional=100_000.0)
strategy, _ = F.validate_strategy(baselines.order_flow_imbalance(), require_path_prediction=False)
frozen = F._frozen_strategy(strategy, {"ofi_q": 0.85}, profile)
out = pathlib.Path(tempfile.mkdtemp())
t = time.monotonic()
s = F.replay_variant(frozen, ["NVDA"], ["20260817"], out, 1, us.SPLIT)
wall = time.monotonic() - t
m = s["metrics"]
print(f"게이트 후: {wall:.0f}초 (틱당 {wall/2734751*1e6:.1f}us)")
print(f"게이트 전: 241초 (틱당 88.1us)   →  {241/wall:.1f}배")
print(f"신호틱 {m['signal_ticks']:,} · 주문 {m['orders']:,} · 체결 {m['fills']:,}")
