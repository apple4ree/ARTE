# maker-exit Phase 3b — mining maker 일관화 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** mining을 maker-청산 일관으로 만든다. P3a가 miner baseline(`fixed_net`)을 이미 maker로 바꿨으나(life_rows net_bps 우선) 후보/규칙 net은 아직 taker라 반쪽 상태다. entry 후보 precompute와 exit-rule net 곡선을 maker로 맞춘다.

**Architecture:** ① `simulate_maker_exit_batch`(Phase 1 단건의 배치판) 신규 → ② `queue_combo_engine` precompute의 후보 청산을 maker batch로 → ③ `oracle_exit_rule_miner`/`replay`의 hold별 net 곡선을 maker로(진입당 passive 체결 tick `p`를 한 번 구해 `idx>=p`면 ask net, 아니면 bid net).

**Tech Stack:** Python 3.10, numpy, numba, pytest.

## Global Constraints

- maker net 곡선: 진입당 passive-ask 체결 tick `p = replay_queue(ask, askq, buy_v, buy_maxp, t, entry_i, cross_sign=+1, qfrac, unexplained_fill_fraction=cancel_credit, max_ticks, max_seconds).fill_i`. `passive_net = (ask[entry_i]-entry)/entry*1e4 - fee`, `passive_net < min_passive_bps`면 미게시(p=-1). hold h(=idx[h]=entry_i+h)에 대해 `maker_net[h] = passive_net if (p>=0 and idx[h] >= p) else net_bps_at_hold(bid, entry_i, h, fee)`.
- config 파라미터: `EXIT_QUEUE_QFRAC`, `EXIT_QUEUE_CANCEL_CREDIT`, `EXIT_MIN_PASSIVE_BPS`.
- 인과: passive 소진은 forward-only(`replay_queue` 보장).
- 각 task 후 전체 테스트 초록(값 변화는 maker 전환의 의도된 결과 — 커널 출력과 일치 확인).

---

## File Structure

- Modify: `analysis/strategy_search/queue_fill.py` — `simulate_maker_exit_batch` 추가.
- Modify: `analysis/strategy_search/queue_combo_engine.py:396-427` — 후보 청산을 `_simulate_exit_batch`→maker batch.
- Modify: `analysis/strategy_search/oracle_exit_rule_miner.py:98-197` — `build_windows`의 `nets` 곡선을 maker로(ask 배열 로드 + passive tick).
- Test: 신규 maker-net-curve·batch 테스트.

P3c(OOS at-tick maker)·P4(dead code)는 별도.

---

### Task 1: simulate_maker_exit_batch (Phase 1 단건의 배치판)

**Files:**
- Modify: `analysis/strategy_search/queue_fill.py`
- Test: `tests/test_queue_fill.py`

**Interfaces:**
- Consumes: `simulate_maker_exit` (Phase 1, 단건).
- Produces: `simulate_maker_exit_batch(bid, ask, askq, buy_v, buy_maxp, t_sec, entry_idx, fee_bps, *, max_hold_ticks, max_hold_seconds, target_bps, stop_bps, trail_start_bps, trail_giveback_bps, qfrac, cancel_credit, min_passive_bps, entry_prices) -> (exit_i[], reason[], net_bps[], hold_s[], maker_filled[])`. `entry_prices`의 NaN은 bid 진입.

- [ ] **Step 1: Write failing test**

```python
def test_maker_exit_batch_matches_singles():
    import numpy as np
    from analysis.strategy_search.queue_fill import simulate_maker_exit, simulate_maker_exit_batch
    n = 12
    bid = np.full(n, 100.0); ask = np.full(n, 101.0)
    askq = np.array([2.0] + [0.0]*(n-1)); buy_v = np.array([0.0, 3.0] + [0.0]*(n-2))
    buy_maxp = np.array([0.0, 101.0] + [0.0]*(n-2)); t = np.arange(n, dtype=float)
    entry_idx = np.array([0, 3], dtype=np.int64)
    kw = dict(max_hold_ticks=100, max_hold_seconds=100.0, target_bps=120.0, stop_bps=80.0,
              trail_start_bps=50.0, trail_giveback_bps=35.0, qfrac=1.0, cancel_credit=1.0, min_passive_bps=0.0)
    ex, rs, nt, hd, mf = simulate_maker_exit_batch(
        bid, ask, askq, buy_v, buy_maxp, t, entry_idx, 10.0,
        entry_prices=np.array([np.nan, np.nan]), **kw)
    for k, ei in enumerate(entry_idx):
        e_i, r, net, h, m = simulate_maker_exit(bid, ask, askq, buy_v, buy_maxp, t, int(ei), 10.0, **kw)
        assert (int(ex[k]), int(rs[k]), float(nt[k]), bool(mf[k])) == (e_i, r, net, m)
```

- [ ] **Step 2: Run → FAIL** (`simulate_maker_exit_batch` 없음). Run: `PYTHONPATH=. python -m pytest tests/test_queue_fill.py -k maker_exit_batch -v`

- [ ] **Step 3: Implement — 단건을 루프로 감싸는 배치(로직 재구현 없음)**

```python
def simulate_maker_exit_batch(bid, ask, askq, buy_v, buy_maxp, t_sec, entry_idx, fee_bps, *,
                              max_hold_ticks, max_hold_seconds, target_bps, stop_bps,
                              trail_start_bps, trail_giveback_bps, qfrac, cancel_credit,
                              min_passive_bps, entry_prices):
    import numpy as np
    entry_idx = np.asarray(entry_idx, dtype=np.int64)
    entry_prices = np.asarray(entry_prices, dtype=np.float64)
    m = entry_idx.shape[0]
    exit_i = np.empty(m, dtype=np.int64); reason = np.empty(m, dtype=np.int64)
    net = np.empty(m, dtype=np.float64); hold = np.empty(m, dtype=np.float64)
    maker = np.empty(m, dtype=np.bool_)
    for k in range(m):
        ep = None if np.isnan(entry_prices[k]) else float(entry_prices[k])
        e_i, r, nt, hd, mf = simulate_maker_exit(
            bid, ask, askq, buy_v, buy_maxp, t_sec, int(entry_idx[k]), fee_bps,
            max_hold_ticks=max_hold_ticks, max_hold_seconds=max_hold_seconds,
            target_bps=target_bps, stop_bps=stop_bps, trail_start_bps=trail_start_bps,
            trail_giveback_bps=trail_giveback_bps, qfrac=qfrac, cancel_credit=cancel_credit,
            min_passive_bps=min_passive_bps, entry_price=ep)
        exit_i[k]=e_i; reason[k]=r; net[k]=nt; hold[k]=hd; maker[k]=mf
    return exit_i, reason, net, hold, maker
```
(단건 `simulate_maker_exit`은 numba 아님(순수 파이썬 합성)이라 배치도 파이썬 루프로 충분. 로직 재구현 없음.)

- [ ] **Step 4: Run → PASS + full suite**. Run: `PYTHONPATH=. python -m pytest tests/test_queue_fill.py -q`

- [ ] **Step 5: Commit**

```bash
git add analysis/strategy_search/queue_fill.py tests/test_queue_fill.py
git commit -m "feat(queue_fill): simulate_maker_exit_batch (단건 배치판)"
```

---

### Task 2: entry 후보 precompute를 maker로 (queue_combo_engine)

**Files:**
- Modify: `analysis/strategy_search/queue_combo_engine.py:396-427` (+ import, arr 배열)
- Test: `tests/` 엔진 테스트 + 신규

**Interfaces:**
- Consumes: `simulate_maker_exit_batch` (Task 1).
- Produces: `precompute_day_queue_outcomes`의 체결 후보 청산이 maker net. `net_bps`/`exit_i`/`exit_reason` 배열이 maker.

- [ ] **Step 1: 조사 — precompute의 taker 청산부 확인**

Run: `PYTHONPATH=. python -m pytest tests/ -q -k "queue or combo or engine"` (baseline). 그리고 `sed -n '396,427p' analysis/strategy_search/queue_combo_engine.py`로 `_simulate_exit_batch(bid, t_sec, fill_entries, fee, ...)` 호출 확인.

- [ ] **Step 2: Write failing test — precompute가 maker 청산을 냄**

```python
def test_precompute_uses_maker_exit_when_spread_available():
    import numpy as np
    from analysis.strategy_search.queue_combo_engine import precompute_day_queue_outcomes
    from analysis.strategy_search.exit_kernel import EXIT_REASON
    n = 40
    arr = {
        "bid": np.full(n, 100.0), "ask": np.full(n, 101.0),
        "bidq": np.full(n, 1.0), "sell_v": np.full(n, 5.0), "sell_minp": np.full(n, 99.0),
        "askq": np.array([1.0] + [0.0]*(n-1)), "buy_v": np.array([0.0, 5.0] + [0.0]*(n-2)),
        "buy_maxp": np.array([0.0, 101.0] + [0.0]*(n-2)), "t_sec": np.arange(n, dtype=float),
    }
    idx = np.array([0], dtype=np.int64)
    out = precompute_day_queue_outcomes(arr, idx, 10.0, {})
    # 진입 즉시 체결 + 청산 즉시 maker → exit_reason 6("maker")
    assert (out["exit_reason"] == 6).any()
```

- [ ] **Step 3: Implement — maker batch로 교체 + ask 배열**

`queue_combo_engine.py`의 precompute에서 `_simulate_exit_batch(bid, t_sec, fill_entries, fee, tt, ts, tg, sb, tr, tgv, entry_prices)` 호출을(구 412-424 근처) `simulate_maker_exit_batch`로:
```python
from analysis.strategy_search.queue_fill import simulate_maker_exit_batch  # 상단
...
        ex, rs, nt, hd, mf = simulate_maker_exit_batch(
            bid, np.ascontiguousarray(np.asarray(arr["ask"], dtype=np.float64)),
            np.ascontiguousarray(np.asarray(arr["askq"], dtype=np.float64)),
            np.ascontiguousarray(np.asarray(arr["buy_v"], dtype=np.float64)),
            np.ascontiguousarray(np.asarray(arr["buy_maxp"], dtype=np.float64)),
            t_sec, fill_entries, float(fee_bps),
            max_hold_ticks=int(exit_cfg["max_hold_ticks"]), max_hold_seconds=float(exit_cfg["max_hold_seconds"]),
            target_bps=float(exit_cfg["target_bps"]), stop_bps=float(exit_cfg["stop_bps"]),
            trail_start_bps=float(exit_cfg["trail_start_bps"]), trail_giveback_bps=float(exit_cfg["trail_giveback_bps"]),
            qfrac=config.EXIT_QUEUE_QFRAC, cancel_credit=config.EXIT_QUEUE_CANCEL_CREDIT,
            min_passive_bps=config.EXIT_MIN_PASSIVE_BPS, entry_prices=entry_prices)
```
(반환 5-tuple; 기존은 `ex, rs, nt, hd` 4-tuple을 filled_pos에 할당했으니 `mf`는 받아서 버리거나 진단 배열에 추가.)

- [ ] **Step 4: Run 신규 + baseline + full suite**. Run: `PYTHONPATH=. python -m pytest tests/ -q`. 값 변화는 의도된 maker 결과 — 기존 엔진 테스트가 특정 net을 단언해 깨지면 커널 출력과 일치하게 갱신, 예상 밖이면 STOP.

- [ ] **Step 5: Commit**

```bash
git add analysis/strategy_search/queue_combo_engine.py tests/
git commit -m "feat(exit): entry 후보 precompute 청산을 maker batch로"
```

---

### Task 3: exit-rule net 곡선을 maker로 (oracle_exit_rule_miner + replay)

**Files:**
- Modify: `analysis/strategy_search/oracle_exit_rule_miner.py:98-197` (`build_windows`의 `nets`)
- Test: 신규 maker-net-curve 테스트

**Interfaces:**
- Consumes: `queue_fill.replay_queue`, `config.EXIT_QUEUE_*`.
- Produces: `build_windows`의 `nets`(hold별 net 곡선)가 maker. `fixed_net`은 P3a로 이미 maker → 이제 baseline·곡선 모두 maker(일관).

- [ ] **Step 1: Write failing test — maker 곡선은 passive 체결 뒤 ask net으로 평평**

```python
def test_build_windows_net_curve_is_maker(monkeypatch, tmp_path):
    # _load_day가 ask/askq/buy_v/buy_maxp 포함 arr을 주도록 하고,
    # passive 즉시 체결 시나리오에서 nets가 passive_net으로 채워지는지 확인.
    # (fixture 구성은 기존 miner 테스트 패턴 재사용)
    ...
    # 핵심 단언: p 이후 hold의 net == passive_net(ask 스프레드), 그 전 hold == bid net
```
(구현자: 기존 `tests/test_oracle_exit_rule_miner*.py`의 `_load_day` monkeypatch 패턴을 따라 최소 fixture 구성. 없으면 build_windows에 arr을 직접 주입 가능하도록 작은 헬퍼 경로 사용.)

- [ ] **Step 2: Run → FAIL** (nets가 아직 bid). 

- [ ] **Step 3: Implement — build_windows에 maker 곡선**

`oracle_exit_rule_miner.py`: `_load_day`가 주는 arr에서 ask측 배열 로드(있을 때만; 없으면 bid 폴백=구 동작 보존). 구 150줄:
```python
        nets = np.asarray([net_bps_at_hold(bid, entry_i, int(hold), row_fee) for hold in holds], dtype=float)
```
→ maker 곡선:
```python
        bid_nets = np.asarray([net_bps_at_hold(bid, entry_i, int(hold), row_fee) for hold in holds], dtype=float)
        nets = _maker_net_curve(arr, bid, entry_i, holds, idx, bid_nets, row_fee)
```
신규 헬퍼:
```python
def _maker_net_curve(arr, bid, entry_i, holds, idx, bid_nets, fee):
    from analysis.strategy_search.queue_fill import replay_queue
    from analysis.strategy_search import config
    if not all(k in arr for k in ("ask", "askq", "buy_v", "buy_maxp")):
        return bid_nets  # 구 lifecycle/데이터 폴백 — taker 곡선(동작 보존)
    ask = np.asarray(arr["ask"], dtype=float)
    entry = float(bid[entry_i])
    passive_px = float(ask[entry_i]); passive_net = (passive_px - entry) / entry * 1e4 - fee
    if passive_net < config.EXIT_MIN_PASSIVE_BPS:
        return bid_nets
    _, _, p = replay_queue(ask, np.asarray(arr["askq"], float), np.asarray(arr["buy_v"], float),
                           np.asarray(arr["buy_maxp"], float),
                           np.asarray(arr["t_sec"], float), entry_i,
                           cross_sign=+1, order_qty=0.0, qfrac=config.EXIT_QUEUE_QFRAC,
                           unexplained_fill_fraction=config.EXIT_QUEUE_CANCEL_CREDIT,
                           max_ticks=int(holds[-1]), max_seconds=1e18)
    if p < 0:
        return bid_nets
    return np.where(idx >= p, passive_net, bid_nets)
```

- [ ] **Step 4: Run 신규 + full suite**. Run: `PYTHONPATH=. python -m pytest tests/ -q`. oracle_exit_rule_replay는 같은 `build_windows`를 쓰므로 자동 반영 — replay 테스트도 초록 확인.

- [ ] **Step 5: Commit**

```bash
git add analysis/strategy_search/oracle_exit_rule_miner.py tests/
git commit -m "feat(exit): exit-rule net 곡선을 maker로 (miner baseline과 일관, 반쪽상태 해소)"
```

---

## Roadmap 이후
- **P3c**: OOS package 실행 청산 maker. `snapshot_queue_package_backtest`의 `_policy_exit_i`(규칙 first-fire)와 passive-ask 경주 → maker net. 위 `_maker_net_curve`와 동일 원리(passive tick vs 규칙 tick).
- **P4**: dead code 삭제 — `prepost_queue_strategy_search.py`·`tick_path_opportunity_audit.py` + `snapshot_queue.py` 진입커널(equivalence 게이트 재작성 후).
- **attribution 후속**: maker에서 `best_before_exit >= net` 깨짐 → capture 스프레드-aware.

## Self-Review
- **커버리지**: batch 커널(T1)·precompute maker(T2)·rule net 곡선 maker(T3) = P3a에서 재발한 반쪽상태(baseline maker/rule taker) 해소.
- **Placeholder**: T1·T2 실제 코드. T3는 헬퍼 코드 완비, fixture는 기존 패턴 참조(구현자 최소 구성).
- **타입 일관성**: `simulate_maker_exit_batch` 5-tuple → T2 소비; `replay_queue`(status,terminal_i,fill_i)→ T3의 p=fill_i 사용.
- **범위**: mining만(precompute+rule net). OOS·삭제는 P3c/P4. 값 변화는 maker 전환의 의도된 결과.
