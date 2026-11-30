# maker-exit Phase 3c — OOS package 실행 청산 maker Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** OOS 동결 패키지 재생(`snapshot_queue_package_backtest`)의 **queue arm 실행 청산**을 taker(bid)에서 maker(ask passive, 규칙 tick과 경주)로 바꾼다. `oos_attempts.parquet`의 `queue_net`이 maker-hybrid가 되어 attribution 입력이 실제로 바뀐다.

**Architecture:** 규칙이 청산 tick `xqi`를 정하면, 진입 체결 tick `fi`부터 ask에 passive 매도를 걸어 `xqi`까지 경주(`_maker_net_curve`와 동일 원리). passive가 `xqi` 전에 체결되면 ask net(스프레드 캡처), 아니면 규칙 tick의 bid net(taker 폴백). no_queue/taker 대조 열(진입 실행 비교)은 그대로 둔다.

**Tech Stack:** Python 3.10, numpy, numba, pytest.

## Global Constraints

- queue arm(`queue_net`)만 maker. `no_queue`/`taker`(진입 실행 대조)는 bid 청산 유지(진단 비교).
- passive: `passive_px = ask[fi]`, `passive_net = (ask[fi]-post_price)/post_price*1e4 - fee`; `passive_net < config.EXIT_MIN_PASSIVE_BPS`면 미게시. 창은 `max_ticks = xqi - fi`로 규칙 tick까지만 경주.
- `p = replay_queue(ask, arr["askq"], arr["buy_v"], arr["buy_maxp"], t, fi, cross_sign=+1, order_qty=0.0, qfrac=config.EXIT_QUEUE_QFRAC, unexplained_fill_fraction=config.EXIT_QUEUE_CANCEL_CREDIT, max_ticks=xqi-fi, max_seconds=1e18).fill_i`. `p>=0`이면 maker, 아니면 taker.
- 인과: forward-only. 전체 테스트 초록.

---

## File Structure
- Modify: `analysis/strategy_search/snapshot_queue_package_backtest.py` (queue arm 청산부, ~325-345) + config import 확인.
- Test: 신규 OOS maker 청산 테스트.

P4(dead code 삭제)는 별도.

---

### Task 1: OOS queue arm 실행 청산을 at-tick maker로

**Files:**
- Modify: `analysis/strategy_search/snapshot_queue_package_backtest.py`
- Test: `tests/` (package/backtest 테스트)

**Interfaces:**
- Consumes: `queue_fill.replay_queue`, `config.EXIT_QUEUE_*`.
- Produces: `queue_net`이 maker-hybrid; maker 체결 시 사유/last가 passive tick.

- [ ] **Step 1: 현재 청산부 확인**

Run: `sed -n '316,346p' analysis/strategy_search/snapshot_queue_package_backtest.py`. 현재: `qnet = (bid[xqi] - post_price)/post_price*1e4 - fee` (taker bid, xqi=규칙 tick).

- [ ] **Step 2: Write failing test — OOS queue_net이 스프레드 캡처(maker)**

```python
# tests/test_oos_maker_exit.py — build_package_oos_rows(또는 해당 공개 함수)를 최소 데이터로 호출,
# 스프레드 캡처 시나리오에서 queue_net이 taker(bid) 대비 스프레드만큼 높은지 단언.
# package backtest의 공개 진입점 시그니처는 파일 상단에서 확인해 최소 호출 구성.
# 핵심 단언: 같은 진입·규칙에서 maker queue_net > 순수 taker bid net.
```
(구현자: 기존 `tests/test_snapshot_queue_package*.py` 패턴을 따라 최소 fixture. 없으면 내부 청산 계산부를 작은 헬퍼로 추출하지 말고, 공개 함수에 합성 arr/candidates 주입 경로로 테스트.)

- [ ] **Step 3: Run → FAIL**.

- [ ] **Step 4: Implement — queue arm 청산부 교체**

현재 (fi·xqi 이후, 구 ~336-343):
```python
                    if xqi is None:
                        qnet = None; last = fi
                    else:
                        qnet = (float(bid[xqi]) - post_price) / post_price * 1e4 - fee
                        last = xqi
```
→ at-tick maker:
```python
                    if xqi is None:
                        qnet = None; last = fi
                    else:
                        passive_net = (float(ask[fi]) - post_price) / post_price * 1e4 - fee
                        p = -1
                        if passive_net >= config.EXIT_MIN_PASSIVE_BPS and int(xqi) > fi:
                            _, _, p = replay_queue(
                                ask, arr["askq"], arr["buy_v"], arr["buy_maxp"], t, fi,
                                cross_sign=+1, order_qty=0.0, qfrac=config.EXIT_QUEUE_QFRAC,
                                unexplained_fill_fraction=config.EXIT_QUEUE_CANCEL_CREDIT,
                                max_ticks=int(xqi) - fi, max_seconds=1e18)
                        if p >= 0:
                            qnet = passive_net; last = int(p)          # maker 체결(ask, 스프레드)
                        else:
                            qnet = (float(bid[xqi]) - post_price) / post_price * 1e4 - fee
                            last = int(xqi)                             # taker 폴백(bid)
```
(`ask`는 이미 `askp = float(ask[si])`로 스코프에 있음. `config` import 없으면 상단에 추가. `arr["askq"]/["buy_v"]/["buy_maxp"]`는 재구성이 항상 제공.)

- [ ] **Step 5: Run 신규 + 전체 초록**

Run: `PYTHONPATH=. python -m pytest tests/ -q`. package 테스트가 특정 queue_net 값을 단언해 깨지면 maker 출력과 일치하게 갱신(값 변화는 의도된 결과). 예상 밖(crash/NaN)이면 STOP.

- [ ] **Step 6: 실데이터 스모크 (선택, 캐시 있으면)**

Run: 실 OOS 캐시가 있으면 작은 종목·일로 재생해 `queue_net`이 유한하고 maker 체결이 일부 발생하는지 확인. 없으면 생략(신규 테스트로 충분).

- [ ] **Step 7: Commit**

```bash
git add analysis/strategy_search/snapshot_queue_package_backtest.py tests/
git commit -m "feat(exit): OOS package queue arm 실행 청산을 at-tick maker로 (queue_net maker-hybrid)"
```

---

## Roadmap 이후
- **P4**: dead code 삭제 — `prepost_queue_strategy_search.py`·`tick_path_opportunity_audit.py`(참조 0) + `snapshot_queue.py` 진입커널(equivalence 게이트를 frozen 스냅샷으로 재작성 후 — 게이트가 구 커널을 비교 참조 중).
- **attribution 후속**: maker에서 `best_before_exit >= net` 깨짐 → capture 스프레드-aware. `net_bps_taker`/`net_bps_taker_exit` 대조로 스프레드 측정.

## Self-Review
- **커버리지**: OOS queue arm maker(Task1) = 스펙 P3(c). no_queue/taker 대조 유지 명시.
- **Placeholder**: 구현 코드 완비. 테스트는 기존 package 테스트 패턴 참조(구현자 최소 구성).
- **범위**: OOS queue_net만. 진입 대조·삭제는 범위 밖. 값 변화는 maker 전환의 의도된 결과.
