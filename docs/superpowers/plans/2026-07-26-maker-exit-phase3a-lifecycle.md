# maker-exit Phase 3a — lifecycle maker 청산 배선 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** lifecycle 행 생성의 실현 청산을 taker(`_simulate_exit`)에서 maker(`simulate_maker_exit`)로 바꾸고, EXIT_REASON "maker" landmine을 먼저 닫는다. 이것이 백테스트 숫자가 처음 바뀌는 단계 — 범위는 lifecycle(life_rows)만.

**Architecture:** 먼저 `"maker"` 청산 사유를 스키마 도메인 3곳에 동기화(안전, 무동작변화). 그다음 `_simulate_lifecycle`에 ask측 배열(askq/buy_v/buy_maxp)을 통과시키고 실현 청산 호출을 `simulate_maker_exit`(Phase 1)로 교체, `maker_exit_filled`·`net_bps_taker_exit`(순수 taker 청산 대조) 열을 추가한다.

**Tech Stack:** Python 3.10, numpy, numba, pytest.

## Global Constraints

- **landmine 먼저**: `simulate_maker_exit`이 `EXIT_REASON[6]="maker"`를 낼 수 있으므로, life_rows가 maker 행을 내기 전에 `lifecycle_rows.EXIT_REASON`과 `schemas.EXIT_REASON_DOMAIN`에 "maker"를 추가해야 함(안 하면 "unknown" 매핑 + 스키마 검증 실패).
- maker 청산 커널 인자: `qfrac=config.EXIT_QUEUE_QFRAC`, `cancel_credit=config.EXIT_QUEUE_CANCEL_CREDIT`, `min_passive_bps=config.EXIT_MIN_PASSIVE_BPS`. 필요 배열: bid, ask, askq, buy_v, buy_maxp, t_sec.
- **semantic 주의**: maker net(ask가)이 bid-path `best_net_before_exit_bps`(=MFE peak)를 넘을 수 있음 → 기존 attribution 불변식 `best_before_exit >= net`이 maker에서 깨짐. 이는 버그가 아니라 "maker가 bid-path가 못 보여준 스프레드를 캡처"한 것. MFE/MAE/best_before_exit/post_exit는 **bid-path 진단 그대로 유지**(의미 불변), net_bps만 maker.
- **상호작용 검증(Task 3)**: life_rows의 `net_bps`가 oracle_exit_rule_miner의 baseline(`fixed_net`)로 흘러들어 mining까지 바뀌는지 확인. 흘러들면 그 사실을 명시(P3b에서 다룸)하되 P3a는 lifecycle 산출 자체만 책임진다.
- 각 task 후 전체 테스트 초록(변경으로 값이 바뀌는 lifecycle 테스트는 함께 갱신).

---

## File Structure

- Modify: `analysis/strategy_search/schemas.py:127` — `EXIT_REASON_DOMAIN`에 `"maker"`.
- Modify: `analysis/strategy_search/lifecycle_rows.py:43` — `EXIT_REASON`에 `6: "maker"`.
- Modify: `analysis/strategy_search/lifecycle_rows.py:138-237,346-358,381-392` — ask측 배열 통과 + `simulate_maker_exit` 배선 + 신규 열.
- Test: 기존 lifecycle 테스트 갱신 + 신규 maker-lifecycle 테스트.

P3b(mining maker 재채점)·P3c(OOS maker 실행)는 별도 계획.

---

### Task 1: EXIT_REASON "maker" 도메인 동기화 (landmine, 안전)

**Files:**
- Modify: `analysis/strategy_search/schemas.py:127`
- Modify: `analysis/strategy_search/lifecycle_rows.py:43`
- Test: `tests/` (기존 schema/lifecycle 테스트가 있으면 거기, 없으면 신규 작은 테스트)

**Interfaces:**
- Produces: `schemas.EXIT_REASON_DOMAIN ⊇ {"maker"}`, `lifecycle_rows.EXIT_REASON[6] == "maker"`.

- [ ] **Step 1: Write failing test**

```python
# tests/test_exit_reason_maker_domain.py
from analysis.strategy_search import schemas
from analysis.strategy_search.lifecycle_rows import EXIT_REASON as LIFECYCLE_EXIT_REASON


def test_maker_is_a_recognized_exit_reason_everywhere():
    assert "maker" in schemas.EXIT_REASON_DOMAIN
    assert LIFECYCLE_EXIT_REASON[6] == "maker"
    # exit_kernel already has it (Phase 1) — the three must agree on "maker"
    from analysis.strategy_search.exit_kernel import EXIT_REASON as KERNEL_EXIT_REASON
    assert KERNEL_EXIT_REASON[6] == "maker"
```

- [ ] **Step 2: Run → FAIL** (`"maker" not in EXIT_REASON_DOMAIN`). Run: `PYTHONPATH=. python -m pytest tests/test_exit_reason_maker_domain.py -v`

- [ ] **Step 3: Add "maker" to both**

`schemas.py:127`:
```python
EXIT_REASON_DOMAIN = {"target", "stop", "trail", "timeout", "maker", "unknown"}
```
`lifecycle_rows.py:43`:
```python
EXIT_REASON = {2: "target", 3: "stop", 4: "trail", 5: "timeout", 6: "maker"}
```

- [ ] **Step 4: Run → PASS** + full suite green. Run: `PYTHONPATH=. python -m pytest tests/test_exit_reason_maker_domain.py tests/ -q`

- [ ] **Step 5: Commit**

```bash
git add analysis/strategy_search/schemas.py analysis/strategy_search/lifecycle_rows.py tests/test_exit_reason_maker_domain.py
git commit -m "fix(exit): EXIT_REASON 'maker' 도메인 3곳 동기화 (P3 landmine)"
```

---

### Task 2: lifecycle 실현 청산을 maker로 (ask 배열 통과 + simulate_maker_exit)

**Files:**
- Modify: `analysis/strategy_search/lifecycle_rows.py` (import, `_simulate_lifecycle` 시그니처/본문, 두 호출부)
- Test: `tests/` lifecycle 테스트 갱신 + 신규 maker 동작 테스트

**Interfaces:**
- Consumes: `queue_fill.simulate_maker_exit(bid, ask, askq, buy_v, buy_maxp, t_sec, entry_i, fee_bps, *, max_hold_ticks, max_hold_seconds, target_bps, stop_bps, trail_start_bps, trail_giveback_bps, qfrac, cancel_credit, min_passive_bps, entry_price=None) -> (exit_i, reason, net_bps, hold_s, maker_filled)`.
- Produces: life_rows에 `maker_exit_filled`(bool), `net_bps_taker_exit`(순수 taker 청산 net) 열 추가; `net_bps`는 maker-hybrid.

- [ ] **Step 1: Write failing test — maker 청산이 스프레드를 캡처하고 열이 생긴다**

```python
# tests/test_lifecycle_maker_exit.py
import numpy as np
from analysis.strategy_search.lifecycle_rows import _simulate_lifecycle


def _spread_capture_arrays(n=12):
    bid = np.full(n, 100.0); ask = np.full(n, 101.0)
    askq = np.array([2.0] + [0.0]*(n-1))         # 청산창에서 즉시 소진
    buy_v = np.array([0.0, 3.0] + [0.0]*(n-2))
    buy_maxp = np.array([0.0, 101.0] + [0.0]*(n-2))
    t = np.arange(n, dtype=float)
    return bid, ask, askq, buy_v, buy_maxp, t


def test_lifecycle_maker_exit_captures_spread_and_flags_fill():
    bid, ask, askq, buy_v, buy_maxp, t = _spread_capture_arrays()
    life = _simulate_lifecycle(
        bid, ask, askq, buy_v, buy_maxp, t, 0, 10.0,
        tick_horizons=(1, 5), second_horizons=(1.0,),
        post_exit_ticks=5, post_exit_seconds=100.0,
        max_hold_ticks=100, max_hold_seconds=100.0,
        target_bps=120.0, stop_bps=80.0, trail_start_bps=50.0, trail_giveback_bps=35.0,
    )
    assert life["maker_exit_filled"] is True
    assert life["exit_reason"] == "maker"
    # maker net = ask 스프레드; taker 청산 대조는 bid 기준(스프레드만큼 낮음)
    assert life["net_bps"] > life["net_bps_taker_exit"]
    assert life["net_bps"] == (101.0 - 100.0) / 100.0 * 1e4 - 10.0
```

- [ ] **Step 2: Run → FAIL** (시그니처가 askq/buy_v/buy_maxp를 안 받음 / 열 없음). Run: `PYTHONPATH=. python -m pytest tests/test_lifecycle_maker_exit.py -v`

- [ ] **Step 3: Implement — import, 시그니처, 청산 교체, 신규 열**

`lifecycle_rows.py` import 추가:
```python
from analysis.strategy_search.queue_fill import simulate_maker_exit  # noqa: E402
from analysis.strategy_search import config  # 이미 import돼 있으면 생략
```

`_simulate_lifecycle` 시그니처에 배열 3개 추가(양의 순서 유지):
```python
def _simulate_lifecycle(
    bid, ask, askq, buy_v, buy_maxp, t_sec, entry_i, fee_bps, *,
    tick_horizons, second_horizons, post_exit_ticks, post_exit_seconds,
    max_hold_ticks, max_hold_seconds, target_bps, stop_bps,
    trail_start_bps, trail_giveback_bps, entry_price=None,
):
```

본문 청산부(구 167-181) 교체 — maker 실현 + taker 대조:
```python
    _exit_kw = dict(
        max_hold_ticks=max_hold_ticks, max_hold_seconds=max_hold_seconds,
        target_bps=target_bps, stop_bps=stop_bps,
        trail_start_bps=trail_start_bps, trail_giveback_bps=trail_giveback_bps,
    )
    exit_i, reason, exit_net, hold_s, maker_filled = simulate_maker_exit(
        bid, ask, askq, buy_v, buy_maxp, t_sec, entry_i, fee_bps,
        qfrac=config.EXIT_QUEUE_QFRAC,
        cancel_credit=config.EXIT_QUEUE_CANCEL_CREDIT,
        min_passive_bps=config.EXIT_MIN_PASSIVE_BPS,
        entry_price=entry, **_exit_kw,
    )
    # 순수 taker 청산 대조(같은 진입·창) — maker가 캡처한 스프레드를 측정 가능하게
    from analysis.strategy_search.exit_kernel import _simulate_exit
    _, _, exit_net_taker_exit, _ = _simulate_exit(
        bid, t_sec, entry_i, fee_bps, entry_price=entry, **_exit_kw
    )
    # 기존 net_bps_taker(진입=ask 대조)는 유지
    if entry_price is None:
        _, _, exit_net_taker, _, _ = simulate_maker_exit(
            bid, ask, askq, buy_v, buy_maxp, t_sec, entry_i, fee_bps,
            qfrac=config.EXIT_QUEUE_QFRAC, cancel_credit=config.EXIT_QUEUE_CANCEL_CREDIT,
            min_passive_bps=config.EXIT_MIN_PASSIVE_BPS,
            entry_price=float(ask[entry_i]), **_exit_kw,
        )
    else:
        exit_net_taker = float("nan")
```

`out` dict에 열 추가(구 213-214 근처):
```python
        "net_bps": float(exit_net),
        "net_bps_taker": float(exit_net_taker),
        "net_bps_taker_exit": float(exit_net_taker_exit),  # 순수 taker 청산 대조(스프레드 측정)
        "maker_exit_filled": bool(maker_filled),
```
(MFE/MAE/best_before_exit/post_exit 스캔부는 그대로 — bid-path 진단. exit_i는 maker가 낸 값을 사용해 [entry_i, exit_i] 스캔.)

두 호출부(구 346-358, 381-392): `arr`에서 배열 꺼내 넘김. 루프 초입(bid=arr["bid"] 근처)에 추가:
```python
        askq = arr["askq"].astype(float)
        buy_v = arr["buy_v"].astype(float)
        buy_maxp = arr["buy_maxp"].astype(float)
```
그리고 두 `_simulate_lifecycle(bid, ask, tsec, <i>, fee, ...)` 호출을 `_simulate_lifecycle(bid, ask, askq, buy_v, buy_maxp, tsec, <i>, fee, ...)`로.

- [ ] **Step 4: Run 신규 테스트 → PASS**. Run: `PYTHONPATH=. python -m pytest tests/test_lifecycle_maker_exit.py -v`

- [ ] **Step 5: 기존 lifecycle 테스트 갱신 + 전체 초록**

Run: `PYTHONPATH=. python -m pytest tests/ -q`. 기존 lifecycle 테스트가 `_simulate_lifecycle` 호출 시그니처나 특정 net_bps 값을 단언해 실패하면: (a) 호출부에 새 배열 인자 추가, (b) net_bps 값 변화는 maker 전환의 **의도된 결과**이므로 기대값을 maker 기준으로 갱신(단, 단언이 "실제 계산과 무관한 임의값"이 아니라 커널 출력과 일치하는지 확인). 실패가 시그니처 불일치가 아닌 **예상 밖 동작**이면 STOP·보고.

- [ ] **Step 6: Commit**

```bash
git add analysis/strategy_search/lifecycle_rows.py tests/test_lifecycle_maker_exit.py
git commit -m "feat(exit): lifecycle 실현 청산을 maker로 (maker_exit_filled·net_bps_taker_exit 열)"
```

---

### Task 3: 상호작용 확인 — life_rows net_bps가 mining baseline에 흐르나 (조사·문서)

**Files:**
- 조사만 (코드 변경 없거나, 발견에 따라 문서/주석)

- [ ] **Step 1: 조사**

`analysis/strategy_search/oracle_exit_rule_miner.py`와 `oracle_tick_anchor_search.py`에서 청산 규칙 채굴의 baseline(`fixed_net`)이 어디서 오는지 확인:
- life_rows의 `net_bps` 컬럼을 읽는가, 아니면 bid path에서 `net_bps_at_hold`로 재계산하는가?
Run: `grep -n "fixed_net\|net_bps\|net_bps_at_hold\|life\b\|lifecycle" analysis/strategy_search/oracle_exit_rule_miner.py`

- [ ] **Step 2: 판정·기록**

- 재계산이면(bid path 독립): P3a는 mining과 격리됨 → progress/스펙에 "lifecycle net_bps 변경은 mining에 영향 없음" 기록.
- life_rows net_bps를 baseline으로 쓰면: P3a가 mining baseline을 maker로 이미 바꾼 것 → **P3b 계획에 명시**(규칙이 부분적으로 maker baseline에 선택됨). 이 경우 코드 변경 없이 사실만 정확히 기록하고, P3b에서 일관되게 처리.

- [ ] **Step 3: Commit (문서/주석 변경 시)**

```bash
git add -A && git commit -m "docs(exit): P3a lifecycle-mining 상호작용 조사 결과 기록"
```
(코드 변경 없으면 커밋 생략, progress ledger에만 기록.)

---

## Roadmap 이후

- **P3b**: mining(queue_combo_engine precompute + oracle_exit_rule_miner/replay)을 maker net으로. `simulate_maker_exit_batch` 신규 필요(Phase1 #10). Task 3 결과에 따라 baseline 처리.
- **P3c**: OOS package 실행 청산 maker(규칙 first-fire와 passive-ask 경주 — "at-tick" 합성).
- **attribution 후속**: maker에서 `best_before_exit >= net` 깨짐 → `capture` 정의를 스프레드-aware로, 또는 best_before_exit를 ask-path 포함으로.

---

## Self-Review

- **Spec 커버리지**: landmine(Task1)·lifecycle maker(Task2)·상호작용 조사(Task3) = 스펙 P3(a) + P3 전제조건 대응.
- **Placeholder**: 각 step 실제 코드·명령. Task2 기존-테스트-갱신은 "값 변화는 의도된 결과, 커널 출력과 일치 확인"으로 구체화.
- **타입 일관성**: `simulate_maker_exit` 5-tuple → Task2 소비; `EXIT_REASON[6]="maker"` Task1 정의 → Task2 exit_reason="maker" 사용.
- **범위**: lifecycle만. mining/OOS 미변경(P3b/c). semantic 불변식 깨짐은 attribution 후속으로 명시.
