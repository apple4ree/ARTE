# maker-exit Phase 2 — 진입 재연결 + 회귀 게이트 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 활성 진입 체결 호출부 두 곳을 Phase 1의 통일 커널(`queue_fill.replay_queue*`)로 재연결하되, 진입 백테스트 산출이 bit-identical로 보존됨을 강제한다.

**Architecture:** 스왑 전에 **랜덤 equivalence 회귀 테스트**(구 `replay_best_bid_queue_batch` vs 신 `replay_queue_batch(cross_sign=-1)`)를 안전망으로 커밋한 뒤, mining 배치 호출(`queue_combo_engine`)과 OOS 단건 호출(`snapshot_queue_package_backtest`)을 재연결한다. 통일 커널은 진입 파라미터에서 (status, terminal_i, fill_i)를 동일 재현하므로 유도 필드(post_price=bid[i], is_full_fill=fill_i>=0)까지 동일.

**Tech Stack:** Python 3.10, numpy, numba, pytest.

## Global Constraints

- **bit-identical 진입 보존**: 재연결 후 (statuses, terminal_i, fill_i)와 그로부터 유도되는 모든 값(fill 여부·entry price·wait·net)이 재연결 전과 동일해야 한다. 불일치 발견 시 진입은 기존 커널 유지하고 BLOCKED 보고.
- 재현 파라미터: `cross_sign=-1`, `qfrac=1.0`, `order_qty`는 기존 호출이 넘기던 값 그대로(기본 1.0).
- 파라미터명 매핑: 구 `max_entry_ticks/max_entry_seconds` → 신 `max_ticks/max_seconds`.
- 동작만 이관 — 청산/선택/집계 로직은 건드리지 않는다(P3 소관).
- 각 task 후 전체 테스트 `PYTHONPATH=. python -m pytest -q` 초록.

---

## File Structure

- Create: `tests/test_entry_kernel_equivalence.py` — 구/신 진입 배치 커널 랜덤 equivalence 회귀 게이트.
- Modify: `analysis/strategy_search/queue_combo_engine.py:24,382-395` — mining 배치 호출을 `replay_queue_batch`로.
- Modify: `analysis/strategy_search/snapshot_queue_package_backtest.py:41,304-330` — OOS 단건 호출을 `replay_queue`로.

P2 후 `snapshot_queue.py`의 `replay_best_bid_queue*`는 활성 경로에서 미사용이 된다(테스트 비교용으로만 남음) → P4 삭제 후보.

---

### Task 1: 진입 커널 equivalence 회귀 게이트 (스왑 전 안전망)

**Files:**
- Create: `tests/test_entry_kernel_equivalence.py`

**Interfaces:**
- Consumes: `snapshot_queue.replay_best_bid_queue_batch` (구), `queue_fill.replay_queue_batch` (신, Phase 1).

- [ ] **Step 1: Write the failing-then-passing equivalence test**

```python
# tests/test_entry_kernel_equivalence.py
"""구 진입 커널(snapshot_queue)과 통일 커널(queue_fill)이 진입 파라미터에서
(statuses, terminal_i, fill_i)를 bit-identical 재현함을 랜덤으로 강제하는 회귀 게이트.
Phase 2 진입 재연결의 안전망 — 재연결 전후 진입 산출이 동일함을 보장한다."""
import numpy as np
import pytest

from analysis.strategy_search.snapshot_queue import replay_best_bid_queue_batch
from analysis.strategy_search.queue_fill import replay_queue_batch


def _random_book(rng, n):
    # 단일 best-bid 가격의 매수 지정가 시나리오: 가격 고정 구간 + 잔량 변동 + 매도체결
    price = 100.0
    bid = np.full(n, price, dtype=np.float64)
    # 가끔 가격 이동(취소 유발)
    move = rng.random(n) < 0.05
    bid[move] = price + rng.choice([-1.0, 1.0], size=int(move.sum()))
    bidq = np.clip(rng.normal(5.0, 3.0, n), 0.0, None)
    sell_v = np.where(rng.random(n) < 0.4, rng.integers(0, 4, n).astype(float), 0.0)
    sell_minp = np.where(sell_v > 0, price - rng.random(n) * 0.5, 0.0)  # 대개 <= post_price
    t_sec = np.cumsum(rng.random(n) * 0.5)
    return bid, bidq, sell_v, sell_minp, t_sec


@pytest.mark.parametrize("trial", range(300))
def test_unified_kernel_reproduces_entry_kernel_on_random_books(trial):
    rng = np.random.default_rng(1000 + trial)
    n = int(rng.integers(6, 60))
    bid, bidq, sell_v, sell_minp, t_sec = _random_book(rng, n)
    valid = np.flatnonzero(bid[: n - 2] > 0)
    if valid.size == 0:
        pytest.skip("no valid post index")
    idx = valid[rng.random(valid.size) < 0.5]
    if idx.size == 0:
        idx = valid[:1]
    idx = np.ascontiguousarray(idx, dtype=np.int64)

    old = replay_best_bid_queue_batch(
        bid, bidq, sell_v, sell_minp, t_sec, idx,
        order_qty=1.0, unexplained_fill_fraction=1.0, max_entry_ticks=100, max_entry_seconds=10.0)
    new = replay_queue_batch(
        bid, bidq, sell_v, sell_minp, t_sec, idx,
        cross_sign=-1, order_qty=1.0, qfrac=1.0,
        unexplained_fill_fraction=1.0, max_ticks=100, max_seconds=10.0)

    for a, b, name in zip(old, new, ("status", "terminal_i", "fill_i")):
        np.testing.assert_array_equal(np.asarray(a), np.asarray(b), err_msg=f"{name} diverged")
```

- [ ] **Step 2: Run — expect PASS (equivalence already holds from Phase 1)**

Run: `PYTHONPATH=. python -m pytest tests/test_entry_kernel_equivalence.py -q`
Expected: 300 passed. (통일 커널이 이미 동일 재현하므로 이 테스트는 처음부터 초록이다 — 이것은 스왑을 지키는 회귀 게이트이지 신규 기능 TDD가 아니다.) 만약 실패하면 STOP·BLOCKED: 통일 커널이 재현 못 하므로 재연결 금지.

- [ ] **Step 3: Mutation check — 게이트가 실제로 발산을 잡는지 확인**

Run: 임시로 `replay_queue_batch` 호출에서 `unexplained_fill_fraction=0.0`으로 바꿔 한 번 실행 → 다수 trial FAIL 확인(게이트가 살아있음). 그 뒤 원복.
Expected: 원복 전 FAIL, 원복 후 300 passed.

- [ ] **Step 4: Commit**

```bash
git add tests/test_entry_kernel_equivalence.py
git commit -m "test(entry): 구/신 진입 커널 bit-identical equivalence 회귀 게이트 (Phase2 안전망)"
```

---

### Task 2: mining 배치 호출 재연결 (queue_combo_engine)

**Files:**
- Modify: `analysis/strategy_search/queue_combo_engine.py:24` (import), `:382-395` (call)
- Test: 기존 `tests/` 큐/엔진 테스트 + Task 1 게이트

**Interfaces:**
- Consumes: `queue_fill.replay_queue_batch(own_px, own_depth, opp_v, opp_px, t_sec, post_idx, *, cross_sign, order_qty, qfrac, unexplained_fill_fraction, max_ticks, max_seconds) -> (statuses, terminal_i, fill_i)`.
- Produces: `precompute_day_queue_outcomes`의 동작 불변(동일 statuses/terminal_i/fill_i → 동일 exit/net).

- [ ] **Step 1: Baseline — 변경 전 관련 테스트 초록 기록**

Run: `PYTHONPATH=. python -m pytest tests/ -q -k "queue or combo or conditioned or engine"`
Expected: 관련 테스트 PASS. 개수 기록.

- [ ] **Step 2: Re-point import + call**

`queue_combo_engine.py:24` 교체:
```python
from analysis.strategy_search.queue_fill import replay_queue_batch
```
(구 `from analysis.strategy_search.snapshot_queue import replay_best_bid_queue_batch` 제거. `snapshot_queue`에서 다른 심볼도 import 중이면 그 줄만 남기고 이 심볼만 제거.)

`queue_combo_engine.py:382-395` 교체:
```python
    statuses, terminal_i, fill_i = replay_queue_batch(
        bid,
        arr["bidq"],
        arr["sell_v"],
        arr["sell_minp"],
        t_sec,
        idx,
        cross_sign=-1,
        order_qty=float(cfg.get("queue_order_qty", config.QUEUE_ORDER_QTY)),
        qfrac=1.0,
        unexplained_fill_fraction=float(
            cfg.get("queue_unexplained_fill_fraction", config.QUEUE_UNEXPLAINED_FILL_FRACTION)
        ),
        max_ticks=int(cfg.get("queue_max_entry_ticks", config.QUEUE_MAX_ENTRY_TICKS)),
        max_seconds=float(cfg.get("queue_max_entry_seconds", config.QUEUE_MAX_ENTRY_SECONDS)),
    )
```

- [ ] **Step 3: Run gate + related tests + full suite**

Run: `PYTHONPATH=. python -m pytest tests/test_entry_kernel_equivalence.py tests/ -q`
Expected: Step 1과 동일 개수 PASS + 게이트 300 passed, 전체 초록. 실패 시 롤백하고 BLOCKED 보고.

- [ ] **Step 4: Commit**

```bash
git add analysis/strategy_search/queue_combo_engine.py
git commit -m "refactor(entry): mining 큐 precompute를 통일 커널 replay_queue_batch로 재연결"
```

---

### Task 3: OOS package 단건 호출 재연결 (snapshot_queue_package_backtest)

**Files:**
- Modify: `analysis/strategy_search/snapshot_queue_package_backtest.py:41` (import), `:304-330` (call + q.* 유도)
- Test: 기존 package/backtest 테스트 + Task 1 게이트

**Interfaces:**
- Consumes: `queue_fill.replay_queue(own_px, own_depth, opp_v, opp_px, t_sec, post_i, *, cross_sign, order_qty, qfrac, unexplained_fill_fraction, max_ticks, max_seconds) -> (status, terminal_i, fill_i)`.
- Produces: OOS 행의 `filled`·`queue_net` 불변 (fill 여부·entry price 동일).

- [ ] **Step 1: Baseline — package 테스트 초록 기록**

Run: `PYTHONPATH=. python -m pytest tests/ -q -k "package or backtest or oos"`
Expected: PASS. 개수 기록.

- [ ] **Step 2: Re-point import**

`snapshot_queue_package_backtest.py:41` 교체:
```python
from analysis.strategy_search.queue_fill import replay_queue
```
(구 `from analysis.strategy_search.snapshot_queue import replay_best_bid_queue` 제거.)

- [ ] **Step 3: Re-point call + 유도 필드**

`snapshot_queue_package_backtest.py:304-324` 교체:
```python
                status, terminal_i, fill_i = replay_queue(
                    bid, arr["bidq"], arr["sell_v"], arr["sell_minp"], t, si,
                    cross_sign=-1, order_qty=1.0, qfrac=1.0,
                    unexplained_fill_fraction=unexplained_fill_fraction,
                    max_ticks=max_entry_ticks, max_seconds=max_entry_seconds)
                is_full_fill = fill_i >= 0
                if is_full_fill:
                    fi = int(fill_i)
                    post_price = float(bid[si])
                    xqi = _policy_exit_i(
                        bid,
                        t,
                        fi,
                        F,
                        references,
                        exit_policy,
                        fee,
                    )
                    if xqi is None:
                        qnet = None; last = fi
                    else:
                        qnet = (float(bid[xqi]) - post_price) / post_price * 1e4 - fee
                        last = xqi
                else:
                    qnet = None; last = int(terminal_i)
```
그리고 `row` dict의 `"filled": int(q.is_full_fill)` → `"filled": int(is_full_fill)`.
(근거: `q.is_full_fill ⟺ status==FILLED ⟺ fill_i>=0`; `q.post_price == bid[si]`; `q.terminal_i == terminal_i`. bit-identical.)

- [ ] **Step 4: Run gate + package tests + full suite**

Run: `PYTHONPATH=. python -m pytest tests/test_entry_kernel_equivalence.py tests/ -q`
Expected: Step 1 개수 + 게이트 + 전체 초록. `q.` 잔여 참조 없음 확인: `grep -n "q\." analysis/strategy_search/snapshot_queue_package_backtest.py` (없어야).

- [ ] **Step 5: Commit**

```bash
git add analysis/strategy_search/snapshot_queue_package_backtest.py
git commit -m "refactor(entry): OOS package 큐 체결을 통일 커널 replay_queue로 재연결"
```

---

## Roadmap 이후

- P2 완료 시 `snapshot_queue.py`의 `replay_best_bid_queue*`는 활성 경로 미사용(테스트 비교용만) → **P4** 삭제 후보(단, `queue_fill` 테스트가 `_replay_best_bid_queue_core`를 비교 참조하므로 그 테스트를 frozen 스냅샷으로 대체하거나 함께 정리).
- **P3**(maker 청산 배선)의 EXIT_REASON 3곳 동기화 landmine은 설계 스펙에 기록됨.

---

## Self-Review

- **Spec 커버리지**: bit-identical 게이트(Task 1)·mining 재연결(Task 2)·OOS 재연결(Task 3) 모두 Phase 1 스펙 P2 대응. 회귀 불일치 시 BLOCKED 경로 명시.
- **Placeholder**: 각 task 실제 코드·명령·기대출력 포함. 재연결 코드는 실제 호출부에서 추출.
- **타입 일관성**: `replay_queue_batch`→(statuses,terminal_i,fill_i) Task2 소비; `replay_queue`→(status,terminal_i,fill_i) Task3 소비. 파라미터명 `max_ticks/max_seconds`·`cross_sign`·`qfrac` 일관.
- **범위**: 동작 이관만, 청산/선택 미변경. bit-identical 게이트가 안전 보장.
