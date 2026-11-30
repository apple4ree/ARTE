# maker-exit Phase 1 — 통일 큐-체결 커널 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 진입·청산이 공유하는 side-파라미터 snapshot-queue 체결 커널과, 그 위에 얹은 maker-청산 커널을 신규 구축한다 (배선 없음).

**Architecture:** 새 모듈 `queue_fill.py`에 side-generic njit 드레인 코어를 두고, `replay_queue()`가 bid(진입)/ask(청산) 어느 쪽이든 `remaining = qfrac*depth + order_qty` 소진식으로 체결 tick을 계산한다. maker-청산은 `replay_queue(ask)`의 passive 체결 tick과 기존 taker `_simulate_exit_core`의 트리거 tick을 **각각 계산해 더 이른 쪽**을 택하는 합성으로 구현한다(코어 재사용, DRY).

**Tech Stack:** Python 3.10, numpy, numba(@njit), pytest. 기존 `analysis/strategy_search/snapshot_queue.py`·`exit_kernel.py` 패턴을 따른다.

## Global Constraints

- 인과성: 큐 소진은 forward-only(미래 체결·깊이만, 전진 적용). 미래 정보 누수 금지.
- 체결 모델 결정(2026-07-22): snapshot 사이 미설명 깊이 감소는 "체결(해소)"로 본다. `unexplained_fill_fraction` 기본 1.0.
- 가격 이동 취소: 내 호가(own side) 가격이 한 번이라도 바뀌면 주문 취소, 우선순위 복구 없음.
- 진입 재현: 통일 커널은 진입 파라미터(cross_sign=-1, qfrac=1.0, order_qty=1.0)에서 기존 `_replay_best_bid_queue_core`의 (status, terminal_i, fill_i)를 **bit-identical**로 재현해야 한다. (P2 진입 재연결의 전제)
- 수수료: `net = (price - entry)/entry*1e4 - fee_bps`. 청산 taker 폴백가는 bid, maker 체결가는 ask.
- numba njit 함수는 Python 객체를 만들지 않는 숫자 tuple/배열만 반환.

---

## File Structure

- Create: `analysis/strategy_search/queue_fill.py` — 통일 큐-체결 커널(`_replay_queue_core`, `replay_queue`, batch) + maker-청산 커널(`simulate_maker_exit`, batch).
- Create: `tests/test_queue_fill.py` — 통일 커널 단위 테스트(진입 재현·청산 드레인·인과·경주·폴백·side 대칭).
- Modify: `analysis/strategy_search/config.py:63-70` — `EXIT_QUEUE_*` 파라미터 추가(값만, 배선은 P3).
- Modify: `analysis/strategy_search/exit_kernel.py:14-19` — `EXIT_REASON[6] = "maker"` 추가.

배선(lifecycle/mining/package)과 진입 재연결은 Phase 2-4(별도 계획).

---

### Task 1: 통일 큐-체결 코어 + 진입 재현

**Files:**
- Create: `analysis/strategy_search/queue_fill.py`
- Test: `tests/test_queue_fill.py`

**Interfaces:**
- Produces: `replay_queue(own_px, own_depth, opp_v, opp_px, t_sec, post_i, *, cross_sign, order_qty=1.0, qfrac=1.0, unexplained_fill_fraction=1.0, max_ticks=100, max_seconds=10.0) -> tuple[int, int, int]` 반환 `(status, terminal_i, fill_i)`. `status`: 1=filled,2=price_changed,3=timeout,4=end_of_data. `fill_i == -1`은 미체결. `cross_sign=-1`이면 `opp_px <= post_price`인 반대측 체결이 큐를 소진(진입=매수, 매도체결), `cross_sign=+1`이면 `opp_px >= post_price`(청산=매도, 매수체결).
- Produces: `replay_queue_batch(...post_idx: np.ndarray...) -> tuple[np.ndarray, np.ndarray, np.ndarray]` (statuses, terminal_i, fill_i).

- [ ] **Step 1: Write the failing test — 진입 파라미터에서 기존 진입 커널과 bit-identical**

```python
# tests/test_queue_fill.py
import numpy as np
import pytest
from analysis.strategy_search.queue_fill import replay_queue
from analysis.strategy_search.snapshot_queue import _replay_best_bid_queue_core


def _entry_arrays():
    # 매수 1호가 100, 앞 잔량이 매도체결로 점점 소진되는 시나리오
    bid = np.array([100., 100., 100., 100., 100., 100.], dtype=np.float64)
    bidq = np.array([5., 4., 2., 1., 0., 0.], dtype=np.float64)
    sell_v = np.array([0., 1., 2., 1., 1., 0.], dtype=np.float64)      # 매도 체결량
    sell_minp = np.array([0., 100., 100., 100., 100., 0.], dtype=np.float64)  # 매도 최저가 <= 100 이면 유효
    t = np.array([0., 1., 2., 3., 4., 5.], dtype=np.float64)
    return bid, bidq, sell_v, sell_minp, t


def test_replay_queue_reproduces_entry_kernel_bit_identical():
    bid, bidq, sell_v, sell_minp, t = _entry_arrays()
    ref = _replay_best_bid_queue_core(bid, bidq, sell_v, sell_minp, t, 0, 1.0, 1.0, 100, 10.0)
    ref_status, ref_terminal, ref_fill = int(ref[0]), int(ref[1]), int(ref[2])

    status, terminal_i, fill_i = replay_queue(
        bid, bidq, sell_v, sell_minp, t, 0,
        cross_sign=-1, order_qty=1.0, qfrac=1.0,
        unexplained_fill_fraction=1.0, max_ticks=100, max_seconds=10.0,
    )
    assert (status, terminal_i, fill_i) == (ref_status, ref_terminal, ref_fill)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=. python -m pytest tests/test_queue_fill.py::test_replay_queue_reproduces_entry_kernel_bit_identical -v`
Expected: FAIL — `ModuleNotFoundError: analysis.strategy_search.queue_fill`

- [ ] **Step 3: Write minimal implementation — side-generic 코어**

```python
# analysis/strategy_search/queue_fill.py
"""진입·청산이 공유하는 side-파라미터 snapshot-queue 체결 커널.

post 가격에 지정가를 걸고, 반대측 체결(cross_sign으로 방향 지정)과 내 호가측
표시깊이의 미설명 감소로 큐를 소진한다. `remaining = qfrac*depth + order_qty`가
소진되면 체결. 내 호가 가격이 바뀌면 취소(우선순위 복구 없음). forward-only(인과).
진입: cross_sign=-1(매도체결이 매수큐 소진). 청산: cross_sign=+1(매수체결이 매도큐 소진).
"""
from __future__ import annotations

import numpy as np
from numba import njit

STATUS_FILLED = 1
STATUS_PRICE_CHANGED = 2
STATUS_TIMEOUT = 3
STATUS_END_OF_DATA = 4


@njit(cache=True)
def _replay_queue_core(own_px, own_depth, opp_v, opp_px, t_sec, post_i,
                       cross_sign, order_qty, qfrac,
                       unexplained_fill_fraction, max_ticks, max_seconds):
    n = own_px.shape[0]
    post_price = own_px[post_i]
    remaining = qfrac * own_depth[post_i] + order_qty   # 내 앞 큐 + 내 주문
    prev_depth = own_depth[post_i]
    deadline = t_sec[post_i] + max_seconds
    end_i = min(n - 1, post_i + max_ticks)
    last_i = post_i
    status = STATUS_TIMEOUT
    fill_i = -1
    for j in range(post_i + 1, end_i + 1):
        if t_sec[j] > deadline:
            break
        last_i = j
        if own_px[j] != post_price:
            status = STATUS_PRICE_CHANGED
            break
        eligible_trade = 0.0
        if opp_v[j] > 0.0 and cross_sign * (opp_px[j] - post_price) >= 0.0:
            eligible_trade = opp_v[j]
        current_depth = own_depth[j] if own_depth[j] > 0.0 else 0.0
        book_residual = current_depth - prev_depth + eligible_trade
        interval_depletion = -book_residual if book_residual < 0.0 else 0.0
        consumption = eligible_trade + unexplained_fill_fraction * interval_depletion
        remaining -= consumption
        prev_depth = current_depth
        if remaining <= 1e-12:
            status = STATUS_FILLED
            fill_i = j
            break
    else:
        if last_i >= n - 1:
            status = STATUS_END_OF_DATA
    if status == STATUS_TIMEOUT and last_i >= n - 1:
        status = STATUS_END_OF_DATA
    return status, last_i, fill_i


def replay_queue(own_px, own_depth, opp_v, opp_px, t_sec, post_i, *,
                 cross_sign, order_qty=1.0, qfrac=1.0,
                 unexplained_fill_fraction=1.0, max_ticks=100, max_seconds=10.0):
    arrs = [np.asarray(a, dtype=np.float64) for a in (own_px, own_depth, opp_v, opp_px, t_sec)]
    n = len(arrs[0])
    if any(a.ndim != 1 or len(a) != n for a in arrs):
        raise ValueError("queue arrays must be 1-D and equal length")
    if not (0 <= int(post_i) < n):
        raise IndexError("post_i outside arrays")
    if cross_sign not in (-1, 1):
        raise ValueError("cross_sign must be -1 (bid/entry) or +1 (ask/exit)")
    if not (0.0 <= unexplained_fill_fraction <= 1.0):
        raise ValueError("unexplained_fill_fraction must be in [0, 1]")
    s, term, fill = _replay_queue_core(
        arrs[0], arrs[1], arrs[2], arrs[3], arrs[4], int(post_i),
        float(cross_sign), float(order_qty), float(qfrac),
        float(unexplained_fill_fraction), int(max_ticks), float(max_seconds),
    )
    return int(s), int(term), int(fill)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `PYTHONPATH=. python -m pytest tests/test_queue_fill.py -v`
Expected: PASS. (진입 코어의 ahead는 절대 증가하지 않으므로 `remaining = initial_ahead + order_qty` 소진식이 fill/terminal/status를 동일 재현한다.)

- [ ] **Step 5: Add exit-side drain test + causality (forward-only) test**

```python
def test_replay_queue_exit_side_fills_at_ask_on_buy_through():
    # 매도 지정가 101 뒤 askq 소진: 매수체결(buy_maxp>=101) + 미설명 감소
    ask = np.array([101., 101., 101., 101.], dtype=np.float64)
    askq = np.array([3., 3., 1., 0.], dtype=np.float64)
    buy_v = np.array([0., 1., 1., 2.], dtype=np.float64)
    buy_maxp = np.array([0., 101., 101., 102.], dtype=np.float64)
    t = np.array([0., 1., 2., 3.], dtype=np.float64)
    status, terminal_i, fill_i = replay_queue(
        ask, askq, buy_v, buy_maxp, t, 0,
        cross_sign=+1, order_qty=0.0, qfrac=1.0,
        unexplained_fill_fraction=1.0, max_ticks=100, max_seconds=10.0,
    )
    assert status == 1 and fill_i >= 1   # 큐(3) 소진되어 체결

def test_replay_queue_cancels_when_own_price_moves():
    ask = np.array([101., 101., 102., 101.], dtype=np.float64)  # tick2에서 가격 이동
    askq = np.array([1., 1., 1., 1.], dtype=np.float64)
    buy_v = np.array([0., 0., 0., 5.], dtype=np.float64)
    buy_maxp = np.array([0., 0., 0., 103.], dtype=np.float64)
    t = np.array([0., 1., 2., 3.], dtype=np.float64)
    status, terminal_i, fill_i = replay_queue(
        ask, askq, buy_v, buy_maxp, t, 0, cross_sign=+1, order_qty=1.0)
    assert status == 2 and fill_i == -1   # price_changed, 미체결 (뒤 체결은 못 봄=인과)
```

- [ ] **Step 6: Run tests + commit**

Run: `PYTHONPATH=. python -m pytest tests/test_queue_fill.py -v`
Expected: PASS (3 tests)

```bash
git add analysis/strategy_search/queue_fill.py tests/test_queue_fill.py
git commit -m "feat(queue_fill): side-parameterized snapshot-queue fill kernel (진입 재현)"
```

---

### Task 2: batch 래퍼

**Files:**
- Modify: `analysis/strategy_search/queue_fill.py`
- Test: `tests/test_queue_fill.py`

**Interfaces:**
- Produces: `replay_queue_batch(own_px, own_depth, opp_v, opp_px, t_sec, post_idx, *, cross_sign, order_qty=1.0, qfrac=1.0, unexplained_fill_fraction=1.0, max_ticks=100, max_seconds=10.0) -> (statuses:int8[], terminal_i:int64[], fill_i:int64[])`.

- [ ] **Step 1: Write failing test**

```python
def test_replay_queue_batch_matches_singles():
    bid, bidq, sell_v, sell_minp, t = _entry_arrays()
    from analysis.strategy_search.queue_fill import replay_queue_batch
    idx = np.array([0, 1], dtype=np.int64)
    st, term, fill = replay_queue_batch(bid, bidq, sell_v, sell_minp, t, idx, cross_sign=-1)
    for k, i in enumerate(idx):
        s, tm, fl = replay_queue(bid, bidq, sell_v, sell_minp, t, int(i), cross_sign=-1)
        assert (int(st[k]), int(term[k]), int(fill[k])) == (s, tm, fl)
```

- [ ] **Step 2: Run → FAIL** (`replay_queue_batch` 없음). Run: `PYTHONPATH=. python -m pytest tests/test_queue_fill.py::test_replay_queue_batch_matches_singles -v`

- [ ] **Step 3: Implement batch core + wrapper**

```python
@njit(cache=True)
def _replay_queue_batch_core(own_px, own_depth, opp_v, opp_px, t_sec, post_idx,
                             cross_sign, order_qty, qfrac,
                             unexplained_fill_fraction, max_ticks, max_seconds):
    m = post_idx.shape[0]
    statuses = np.empty(m, dtype=np.int8)
    terminal_i = np.empty(m, dtype=np.int64)
    fill_i = np.empty(m, dtype=np.int64)
    for k in range(m):
        s, term, fill = _replay_queue_core(
            own_px, own_depth, opp_v, opp_px, t_sec, int(post_idx[k]),
            cross_sign, order_qty, qfrac, unexplained_fill_fraction, max_ticks, max_seconds)
        statuses[k] = s
        terminal_i[k] = term
        fill_i[k] = fill
    return statuses, terminal_i, fill_i


def replay_queue_batch(own_px, own_depth, opp_v, opp_px, t_sec, post_idx, *,
                       cross_sign, order_qty=1.0, qfrac=1.0,
                       unexplained_fill_fraction=1.0, max_ticks=100, max_seconds=10.0):
    arrs = [np.asarray(a, dtype=np.float64) for a in (own_px, own_depth, opp_v, opp_px, t_sec)]
    idx = np.asarray(post_idx, dtype=np.int64)
    n = len(arrs[0])
    if idx.ndim != 1 or (idx.size and (np.any(idx < 0) or np.any(idx >= n))):
        raise IndexError("post_idx outside arrays")
    if cross_sign not in (-1, 1):
        raise ValueError("cross_sign must be -1 or +1")
    return _replay_queue_batch_core(
        arrs[0], arrs[1], arrs[2], arrs[3], arrs[4], idx,
        float(cross_sign), float(order_qty), float(qfrac),
        float(unexplained_fill_fraction), int(max_ticks), float(max_seconds))
```

- [ ] **Step 4: Run → PASS.** Run: `PYTHONPATH=. python -m pytest tests/test_queue_fill.py -v`

- [ ] **Step 5: Commit**

```bash
git add analysis/strategy_search/queue_fill.py tests/test_queue_fill.py
git commit -m "feat(queue_fill): batch 래퍼"
```

---

### Task 3: config 파라미터 + maker 청산 사유 코드

**Files:**
- Modify: `analysis/strategy_search/config.py:66-70`
- Modify: `analysis/strategy_search/exit_kernel.py:14-19`
- Test: `tests/test_queue_fill.py`

**Interfaces:**
- Produces: `config.EXIT_QUEUE_QFRAC`, `config.EXIT_QUEUE_CANCEL_CREDIT`, `config.EXIT_MIN_PASSIVE_BPS`. `exit_kernel.EXIT_REASON[6] == "maker"`.

- [ ] **Step 1: Write failing test**

```python
def test_exit_maker_config_and_reason_exist():
    from analysis.strategy_search import config
    from analysis.strategy_search.exit_kernel import EXIT_REASON
    assert config.EXIT_QUEUE_QFRAC > 0.0
    assert 0.0 <= config.EXIT_QUEUE_CANCEL_CREDIT <= 1.0
    assert EXIT_REASON[6] == "maker"
```

- [ ] **Step 2: Run → FAIL.** Run: `PYTHONPATH=. python -m pytest tests/test_queue_fill.py::test_exit_maker_config_and_reason_exist -v`

- [ ] **Step 3: Add config + reason**

`config.py` (line 70 뒤에 추가):
```python
# ── Exit snapshot queue 체결 근사 (2026-07-26 maker-exit) ───────
# maker 청산: 매도 지정가를 ask에 걸고 스프레드 캡처, 미체결이면 taker(bid) 폴백.
EXIT_QUEUE_QFRAC = 1.0                 # ask 표시잔량 중 내 앞 비율
EXIT_QUEUE_CANCEL_CREDIT = QUEUE_UNEXPLAINED_FILL_FRACTION  # 진입과 정합(1.0)
EXIT_MIN_PASSIVE_BPS = 0.0             # 이 net 미만이면 passive 미게시(즉시 taker)
```

`exit_kernel.py` (`EXIT_REASON` dict에 추가):
```python
EXIT_REASON = {
    2: "target",
    3: "stop",
    4: "trail",
    5: "timeout",
    6: "maker",
}
```

- [ ] **Step 4: Run → PASS.** Run: `PYTHONPATH=. python -m pytest tests/test_queue_fill.py -v`

- [ ] **Step 5: Commit**

```bash
git add analysis/strategy_search/config.py analysis/strategy_search/exit_kernel.py tests/test_queue_fill.py
git commit -m "feat(config): EXIT_QUEUE_* 파라미터 + maker 청산 사유"
```

---

### Task 4: maker-청산 커널 (passive 체결 vs taker 트리거 경주)

**Files:**
- Modify: `analysis/strategy_search/queue_fill.py`
- Test: `tests/test_queue_fill.py`

**Interfaces:**
- Consumes: `replay_queue`(Task 1), `exit_kernel._simulate_exit`(기존, target/stop/trail/timeout taker 청산).
- Produces: `simulate_maker_exit(bid, ask, askq, buy_v, buy_maxp, t_sec, entry_i, fee_bps, *, max_hold_ticks, max_hold_seconds, target_bps, stop_bps, trail_start_bps, trail_giveback_bps, qfrac, cancel_credit, min_passive_bps, entry_price=None) -> (exit_i:int, reason:int, net_bps:float, hold_s:float, maker_filled:bool)`. maker 체결이 taker 트리거보다 이르면 `reason=6`, `net=(ask[entry_i]-entry)/entry*1e4-fee`; 아니면 taker 결과(bid가).

- [ ] **Step 1: Write failing test — passive가 먼저 체결되면 스프레드 캡처**

```python
def test_maker_exit_captures_spread_when_passive_fills_first():
    from analysis.strategy_search.queue_fill import simulate_maker_exit
    # entry bid=100, ask=101. 청산 창에서 매수체결로 ask 큐가 즉시 소진 →
    # taker target/stop/trail 걸리기 전에 ask(101)에 maker 체결.
    n = 8
    bid = np.full(n, 100., dtype=np.float64)
    ask = np.full(n, 101., dtype=np.float64)
    askq = np.array([2., 0., 0., 0., 0., 0., 0., 0.], dtype=np.float64)
    buy_v = np.array([0., 3., 0., 0., 0., 0., 0., 0.], dtype=np.float64)
    buy_maxp = np.array([0., 101., 0., 0., 0., 0., 0., 0.], dtype=np.float64)
    t = np.arange(n, dtype=np.float64)
    exit_i, reason, net, hold_s, maker_filled = simulate_maker_exit(
        bid, ask, askq, buy_v, buy_maxp, t, 0, 10.0,
        max_hold_ticks=100, max_hold_seconds=100.0,
        target_bps=120.0, stop_bps=80.0, trail_start_bps=50.0, trail_giveback_bps=35.0,
        qfrac=1.0, cancel_credit=1.0, min_passive_bps=0.0,
    )
    assert maker_filled is True and reason == 6
    # net = (101-100)/100*1e4 - 10 = 100 - 10 = 90
    assert net == pytest.approx((101. - 100.) / 100. * 1e4 - 10.0)


def test_maker_exit_falls_back_to_taker_when_passive_never_fills():
    from analysis.strategy_search.queue_fill import simulate_maker_exit
    # ask 큐가 안 빠지고, bid가 stop 아래로 → taker stop 폴백(bid가).
    n = 8
    bid = np.array([100., 100., 100., 100., 99.0, 99.0, 99.0, 99.0], dtype=np.float64)
    ask = np.full(n, 101., dtype=np.float64)
    askq = np.full(n, 50., dtype=np.float64)     # 안 빠짐
    buy_v = np.zeros(n, dtype=np.float64)
    buy_maxp = np.zeros(n, dtype=np.float64)
    t = np.arange(n, dtype=np.float64)
    exit_i, reason, net, hold_s, maker_filled = simulate_maker_exit(
        bid, ask, askq, buy_v, buy_maxp, t, 0, 10.0,
        max_hold_ticks=100, max_hold_seconds=100.0,
        target_bps=120.0, stop_bps=80.0, trail_start_bps=50.0, trail_giveback_bps=35.0,
        qfrac=1.0, cancel_credit=1.0, min_passive_bps=0.0,
    )
    assert maker_filled is False and reason == 3   # stop, bid가
```

- [ ] **Step 2: Run → FAIL** (`simulate_maker_exit` 없음). Run: `PYTHONPATH=. python -m pytest tests/test_queue_fill.py -k maker_exit -v`

- [ ] **Step 3: Implement composition (passive fill tick vs taker exit tick)**

```python
# queue_fill.py 에 추가
from analysis.strategy_search.exit_kernel import _simulate_exit


def simulate_maker_exit(bid, ask, askq, buy_v, buy_maxp, t_sec, entry_i, fee_bps, *,
                        max_hold_ticks, max_hold_seconds,
                        target_bps, stop_bps, trail_start_bps, trail_giveback_bps,
                        qfrac, cancel_credit, min_passive_bps, entry_price=None):
    bid = np.asarray(bid, dtype=np.float64)
    ask = np.asarray(ask, dtype=np.float64)
    entry = bid[entry_i] if entry_price is None else float(entry_price)
    # taker 폴백: 기존 커널 그대로 (bid가, target/stop/trail/timeout)
    t_exit_i, t_reason, t_net, t_hold = _simulate_exit(
        bid, t_sec, int(entry_i), float(fee_bps),
        max_hold_ticks=max_hold_ticks, max_hold_seconds=max_hold_seconds,
        target_bps=target_bps, stop_bps=stop_bps,
        trail_start_bps=trail_start_bps, trail_giveback_bps=trail_giveback_bps,
        entry_price=entry)
    # passive 매도: ask[entry_i]에 게시, min_passive_bps 미만이면 미게시
    passive_px = float(ask[entry_i])
    passive_net = (passive_px - entry) / entry * 1e4 - float(fee_bps)
    if passive_net >= float(min_passive_bps):
        _, _, p_fill = replay_queue(
            ask, askq, buy_v, buy_maxp, t_sec, int(entry_i),
            cross_sign=+1, order_qty=0.0, qfrac=float(qfrac),
            unexplained_fill_fraction=float(cancel_credit),
            max_ticks=int(max_hold_ticks), max_seconds=float(max_hold_seconds))
    else:
        p_fill = -1
    # 경주: passive 체결이 taker 트리거보다 이르면(같은 tick 포함) maker
    if p_fill >= 0 and p_fill <= t_exit_i:
        hold = float(t_sec[p_fill] - t_sec[entry_i])
        return int(p_fill), 6, float(passive_net), hold, True
    return int(t_exit_i), int(t_reason), float(t_net), float(t_hold), False
```

- [ ] **Step 4: Run → PASS.** Run: `PYTHONPATH=. python -m pytest tests/test_queue_fill.py -v`
Expected: PASS (전체). 필요시 `_simulate_exit`의 max_hold를 passive와 동일 창으로 맞췄는지 확인.

- [ ] **Step 5: Full suite green**

Run: `PYTHONPATH=. python -m pytest -q`
Expected: 기존 346 + 신규 테스트 모두 PASS.

- [ ] **Step 6: Commit**

```bash
git add analysis/strategy_search/queue_fill.py tests/test_queue_fill.py
git commit -m "feat(queue_fill): maker-청산 커널 (passive-ask vs taker 경주)"
```

---

## Roadmap — Phase 2-4 (도달 시 각각 상세 계획 작성)

각 phase는 대상 파일 내부를 읽어 정확한 코드로 별도 계획을 만든다. 각 phase는 독립 테스트 가능한 산출물.

- **Phase 2 — 진입 재연결 + 회귀 게이트.** `queue_combo_engine`·`snapshot_queue` 사용부를 `replay_queue(cross_sign=-1)`로 재연결. **게이트**: 재연결 전후 진입 백테스트 산출(mine results / conditioned_eval) bit-identical. 불일치 시 진입은 기존 커널 유지(청산만 통일 커널 사용).
- **Phase 3 — maker 청산 배선.** (a) `lifecycle_rows`: 실현 청산을 `simulate_maker_exit`로, `maker_exit_filled`·`taker_exit_net` 열 추가. (b) `queue_combo_engine` precompute + `oracle_exit_rule_miner`/`replay`: maker net 재채점. (c) `snapshot_queue_package_backtest`(OOS): 실행 청산 maker. 각 단계 전체 테스트 초록 + 실 parquet 스모크.
- **Phase 4 — dead code 삭제.** 이식 완료·참조 0 재확인·scratchpad 백업 후 `analysis/prepost_queue_strategy_search.py`, `analysis/tick_path_opportunity_audit.py` 삭제. dead 브랜치는 범위 밖(별도 승인).

---

## Self-Review

- **Spec 커버리지:** 통일 커널(P1)·비대칭 폴백(Task4)·인과(Step5 test)·config/사유(Task3)·roadmap(P2-4) 모두 스펙 대응. maker 체결률 보고·attribution 연동은 P3 배선에서(로드맵에 명시).
- **Placeholder:** P1 각 스텝에 실제 코드·테스트·명령·기대출력 포함. P2-4는 "별도 계획"으로 명시적 분리(placeholder 아닌 범위 경계).
- **타입 일관성:** `replay_queue`(status,terminal_i,fill_i) → Task2 batch, Task4가 fill_i 소비. `simulate_maker_exit` 5-tuple 반환은 P3 lifecycle가 소비(로드맵). `EXIT_REASON[6]="maker"` Task3 정의 → Task4 reason=6 사용. 일치.
- **범위:** Phase 1 단독으로 working·testable(커널+테스트, 미배선). 적정.
