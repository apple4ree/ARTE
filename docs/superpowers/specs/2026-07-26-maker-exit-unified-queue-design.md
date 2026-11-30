# maker-exit 전면 교체 + 통일 큐-체결 커널 — 설계

작성일: 2026-07-26

## 목표

청산 실행을 taker(즉시 bid 체결)에서 **maker(ask에 지정가, 스프레드 캡처)**로 전면 교체한다. 진입은 이미 snapshot-queue maker 체결을 쓰므로, 진입·청산이 **하나의 side-파라미터 큐-체결 커널**을 공유하도록 통일하고, 그 과정에서 죽은 백테스트 코드를 정리한다.

## 배경 (현재 상태)

- `config.ENTRY_EXECUTION_MODEL = "snapshot_queue_maker_entry_taker_exit"` — 진입만 maker 큐, 청산은 taker.
- 진입 체결: `snapshot_queue.py` — bid에 매수 지정가, 표시 bid 깊이 뒤에 서서 매도체결+미설명 감소분으로 소진, 큐 비면 bid가 체결. 가격이동 취소, TTL.
- 청산 체결: `exit_kernel.py` — target/stop/trail/timeout 트리거, 가격은 **항상 bid**(taker), 즉시.
- **방치된 레퍼런스**: `analysis/prepost_queue_strategy_search.py::simulate_rule_queue_replay`가 인과적 ask측 passive 큐 청산을 이미 완전 구현(2026-07-03 이후 미사용, 활성 트리 참조 0). `analysis/tick_path_opportunity_audit.py`는 비인과 opportunity 렌즈(참조 0).

## 핵심 설계: 통일 큐-체결 커널

side로 매개된 snapshot-queue 체결 primitive. 진입·청산이 동일 드레인 로직을 공유한다.

```
queue_fill(side, ...):   # side = bid(매수/진입) | ask(매도/청산)
  post_px   = bid[i]  (side=bid) | ask[i]  (side=ask)
  queue     = max(1, depth[i] * qfrac)     # depth = bidq | askq
  각 tick 전진:
    through   = 반대측 체결량 (sell_through: sell_minp<=post_px | buy_through: buy_maxp>=post_px)
    unexplained = max(0, depth_drop - through)
    queue -= through (+ cancel_credit * min(unexplained, queue))
    가격 이동(post_px 변화) → 취소
    queue <= 0 → 체결(post_px에, 스프레드 캡처)
```

### 진입/청산 비대칭 (유일한 구조적 차이)

- **진입 미체결 = 거래 안 함** (포지션 없음, 손해 0 — 공짜 옵션). fill-or-skip.
- **청산 미체결 = 이미 포지션에 갇힘 → bid로 강제 청산(taker 폴백).** fill-or-taker-fallback.

따라서 청산 커널 = `queue_fill(side=ask)` **+ target/stop/trail/timeout(at bid) 경주**. 먼저 발생한 쪽이 청산. 진입 커널은 폴백 없음(TTL→skip).

### 타이밍 = 레퍼런스형 (진입부터 상시 게시)

진입 tick부터 ask에 passive 매도를 계속 게시하고, passive 체결이 stop/target/trail/timeout과 경주한다. maker 체결이 앞서면 ask가(스프레드+), 아니면 bid 폴백. `simulate_rule_queue_replay`의 청산부 의미 그대로.

### 인과성 불변식

큐 소진은 **forward-only**(미래 체결·깊이만, 전진 적용). 미래 정보 누수 없음. 비인과 opportunity 렌즈(`tick_path_opportunity_audit`)는 이식하지 않는다.

## 단계별 구현 (각 단계 후 전체 테스트 초록)

- **P1 — 통일 커널 + TDD.** side-파라미터 `queue_fill` primitive와 maker-exit 커널(queue_fill(ask)+taker 폴백 경주) 신규. 테스트: 인과성, passive-vs-taker 경주, 폴백, bid/ask side 대칭, 미체결 처리. 배선 없음.
- **P2 — 진입 재연결 + 회귀 게이트.** 진입 체결을 통일 커널로 재연결. **회귀 불변식**: 재연결 전후 진입 백테스트 산출이 bit-identical(또는 명시 허용오차 내). 최대 리스크 지점.
- **P3 — maker 청산 배선.** (a) `lifecycle_rows`: 실현 청산을 maker로, `maker_exit_filled` 플래그 + `taker_exit_net` 대조 열 추가. (b) `queue_combo_engine` precompute + `oracle_exit_rule_miner`/`replay`: maker net으로 재채점 — 규칙이 maker 세계에 맞게 선택됨. (c) `snapshot_queue_package_backtest`(OOS): 실행 청산 maker, `oos_attempts.parquet`의 `queue_net`이 maker-hybrid.
  - **⚠️ P3 전제조건 (Phase 1 최종리뷰 #6 — 잊으면 OOS 스키마 검증 조용히 깨짐):** `"maker"` 청산 사유가 지금은 `exit_kernel.EXIT_REASON`에만 있음. `lifecycle_rows`를 maker로 배선하기 전에 **`schemas.py`의 `EXIT_REASON_DOMAIN`(현재 target/stop/trail/timeout/unknown)과 `lifecycle_rows.py`의 로컬 `EXIT_REASON` dict에도 `"maker"`(코드 6)를 추가**해야 함. 안 하면 maker 행이 `unknown`으로 매핑되고 `schemas.py` 검증에서 실패.
  - **P3(a) 필수 산출:** maker 체결률 + `taker_exit_net` 대조 열을 반드시 보고 — 동일-tick 타이에서 maker가 이기는 낙관(스프레드 캡처)이 백테스트를 부풀릴 수 있으므로 측정 가능해야 함.
- **P4 — dead code 삭제.** 이식 완료 + 참조 0 재확인 + scratchpad 백업 후 `prepost_queue_strategy_search.py`, `tick_path_opportunity_audit.py` 삭제.

## config / 스키마 변경

- `ENTRY_EXECUTION_MODEL = "snapshot_queue_maker_entry_maker_exit"` (문자열 갱신)
- 신규 파라미터: `EXIT_QUEUE_QFRAC`, `EXIT_QUEUE_CANCEL_CREDIT`, `EXIT_MIN_PASSIVE_BPS` (진입 파라미터 미러; cancel_credit 기본은 진입의 `QUEUE_UNEXPLAINED_FILL_FRACTION`과 정합)
- `EXIT_REASON[6] = "maker"` (passive ask 체결)

## attribution 연동

`net_bps`·`queue_net`이 maker-hybrid가 된다. `maker_exit_filled` 비율을 노출하고, `taker_exit_net` 대조 열로 "maker가 캡처한 스프레드"를 직접 측정 가능. `analyze_entry_exit_attribution`의 capture·exit_delta는 maker 청산을 반영(별도 코드 변경 불필요하나, taker 대조가 있으면 진단이 풍부해짐).

## 정직한 경계 / 리스크

- **체결 불확실성**: 모든 청산이 maker로 체결되진 않음 — taker 폴백이 나머지를 잡는다. **maker 체결률**을 필수 지표로 보고.
- **규칙 선점**: passive 체결이 자주 앞서면 mined feature 규칙 일부가 무용해진다(수용됨). P3에서 mining을 maker net으로 재채점해 그 세계에 맞는 규칙을 뽑는다.
- **P2 진입 회귀**: 통일 커널이 진입을 건드리므로 회귀 게이트로 숫자 불변을 강제.
- **maker-maker 왕복**: 진입 maker + 청산 maker = 양다리 스프레드 캡처(마켓메이킹 자세), 양다리 체결 위험.

## 범위 밖 (이번에 안 함)

- dead **브랜치** 제거(미너 non-queue 폴백 경로, parked robustness 게이트 등)는 의미 변화가 있어 케이스별 증거+승인 후 별도로. "전부 한 번에" 삭제 금지.
- 과적합 방어 게이트 실경로 연결(별도 논의된 항목) — 이번 범위 아님.

## 테스트 전략

TDD(P1 커널). P2에 진입 회귀 게이트. 각 단계 후 `python -m pytest -q` 전체 초록. P3/P4는 실 `life_rows`·OOS parquet 스모크로 산출 확인.
