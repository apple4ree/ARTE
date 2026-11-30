# 활성 프레임워크 정리 — B·C 흡수/삭제 + conditioned_eval OOS 수정 (설계)

> 2026-07-23. 사용자 승인 완료. 목적: 저장소에 병존하던 3개 평행 "진입→청산 루프"를
> **활성 파이프라인(A) 하나로 수렴**시키고, B·C의 쓸 만한 아이디어만 흡수한 뒤 나머지를 삭제한다.
> 이 문서는 구현 명세이자, "프레임워크가 무엇이 되는가"의 정본(드리프트 방지)이다.

## 배경 — 왜 이 작업인가

코드에 진입/청산 루프가 **세 벌** 병존했다:

- **A (활성)** = `experiment_harness`가 실제로 돌리는 파이프라인: `01_mine`(primitive_combo_memory_miner)
  → `02_conditioned_eval` → (opt-in) `03~08` 청산연구·패키지. **레짐은 진단 컬럼일 뿐 진입 조건이 아님.**
  미팅 페이지(`three-stage-agentic-research-meeting.html`)가 기술하는 게 바로 이것.
- **B (고아)** = `discovery_round` + `candidate_space`·`policy_evaluator`·`policy_selection`.
  A를 더 깨끗·더 좁게 재구현한 것(조합 pair까지·청산 single만). 시범 `.sh`만 실행. **새 알파 없음.**
- **C (고아)** = `walk_forward`·`walk_forward_exit` + `conditioning_search`·`refinement_vocabulary`.
  레짐/시간/스프레드를 **진입 조건**으로 쓰는 유일한 곳. 실측 결과 refinement "무효",
  청산 굴림 +1.73bps(≈본전). **조건화 알파는 null이고, `conditioning_search`는 선택·판정을
  같은 데이터에서 할 수 있는 누수 함정.**

사용자가 A의 진입/청산 프레임워크를 문서화하던 중, 자신이 설계한 적 없는 "시장 상태 진입 조건"이
튀어나와 혼란을 겪음 → 원인은 B·C 잔존. 결정: **B·C에서 아이디어만 뽑아 A에 흡수하고 삭제.**

## 흡수할 아이디어 (감사로 확정)

1. **① 굴림(rolling) walk-forward 검증** (C의 `walk_forward.py` 골격) — A가 못 하는 질문에 답:
   "매 며칠마다 계속 재보정해도 살아남나?" A는 2일에 한 번 동결해 5일을 정적 재생할 뿐.
2. **② PASS 판정 고리 닫기** (B의 `discovery_round` verdict 상태기계) — 현재 A의 패키지
   `evaluator_result.verdict`는 5일 OOS 결과가 되돌아오지 않아 **영원히 UNVALIDATED**. "PASS" 도달 불가.
3. **③ 절대-문턱 시간대·스프레드 필터** (C의 `refinement_vocabulary`) — 적합 없는 순수 달력분·절대 bp 컷.
   **진단 슬라이스로만**(진입 불변) 흡수.

**버림**: 조건화를 알파로 쓰는 `conditioning_search`(null+누수), B의 재구현 코드(중복).
**파킹**: 4중 견고성 게이트 `robustness_gate.py` → `roadmap/`(사용자가 "잠시 치워놓기" 결정).

## 구성 (Part 0~4)

### Part 0 — conditioned_eval를 진짜 5일 OOS 판정으로

**문제**: 표준 파이프라인에서 `02_conditioned_eval`이 평가하는 날짜가 **2일 발굴 창**(`:is_dates_expanded`)이라,
`01_mine`이 이미 둘째 날 수익으로 승격시킨 후보를 **같은 둘째 날에서 재확인** → 동어반복(무엇도 못 기각).

**핵심 근거**: combo 문턱은 `frozen_plan`이 `scope.train_dates`(발굴 첫날)로 동결한다 —
conditioned_eval이 **평가하는 날짜와 무관**. 그리고 활성 77-primitive 경로는 조건(refinement) 선택을
하지 않는다(`_mask_for`가 `"none"` 외 거부). 따라서 평가·판정만 5일 OOS로 옮겨도 인과성은 그대로다.

**변경**:
- `experiment_harness/pipelines.py`: `_conditioned_eval_stage`가 `--oos-dates`에 `:oos_dates_expanded`(5일)
  를 넘긴다(현재 `:is_dates_expanded`).
- `conditioned_eval.judge_specs`: 시간순 반분(`split_dates_for_conditioning`) 후 둘째 절반만 보던 것 →
  **전달된 OOS 날짜 전체에서 판정**. 판정 기준은 현행 유지(`총합>0 & 평균>0`; 4중 게이트는 파킹).
- `conditioned_eval.main`: 가드 추가 — OOS 날짜가 `scope.train_dates ∪ eval_dates`와 서로소이고
  발굴 창보다 뒤(시간순)임을 assert. 봉인 가드는 기존 유지.
- 필드·독스트링: `oos_dates`가 진짜 OOS임을 반영. "둘째 날 확인" 문구 → "5일 순수 OOS 판정".

### Part 1 — ① 굴림 walk-forward 검증 (정식 스테이지, opt-in 플래그 없음)

**신규 모듈** `analysis/strategy_search/walk_forward_validation.py`:
- C의 `walk_forward.run` 골격을 이식하되 **조건화(`search_conditions`) 블록 완전 제거**.
- **A의 활성 queue 실행모델로** 실행 — `_init(..., queue_execution=True)`(v0의 no-queue 아님).
  검증 대상(A)과 체결 의미론을 일치시킨다.
- 매 스텝: `win = dates[i-window:i]`(직전 W일)에서 `build_frozen(pooled=True)`로 문턱 재동결 →
  `test_day = dates[i]`에서 검출·판정. 시간 전진, 봉인 제외. 종목별 분해 + 종목-일 군집 t.
- 산출: JSON — 종목별 {거래수, 거래일, taker평균, bid평균, 양수일/전체}, pooled taker, 군집 t,
  양수날 비율, 창 크기. "재보정 견고성" 보고서.

**하네스 배선** `experiment_harness/pipelines.py`:
- `_walk_forward_validation_stage()` 추가. `id="03_walk_forward_validation"`,
  args: `--results :mine_results_path`, `:universe_symbols_args`, `--out :walk_forward_path`
  (window/stride는 config 기본값; **opt-in 토글 아님**).
- **모든 파이프라인의 `02` 뒤에 상시 스테이지로 삽입**(STRATEGY_SEARCH 및 파생 3종).
- `run_output` 경로 추가: `walk_forward_path = run_output/'walk_forward_validation.json'`.
- 대상 날짜 = `MINING_DATES + OOS_DATES`(봉인 제외), 창 기본 3일.

### Part 2 — ② PASS 판정 고리 닫기

현재: `canonical_pipeline_adapter.build_algorithm_package`이 `verdict = "UNVALIDATED" if entry PROFITABLE
else "FAIL"`로 고정. 5일 OOS 재생(`snapshot_queue_package_backtest`)의 PROFITABLE/UNPROFITABLE은
`oos_evaluation.json`에만 남고 패키지로 돌아오지 않음.

**변경**:
- `snapshot_queue_package_backtest`가 5일 OOS 판정을 계산한 뒤, **패키지의 `evaluator_result.verdict`를
  갱신**: OOS profitable → `"PASS"`, 아니면 `"FAIL"`. 08 실행 안 하면 `"UNVALIDATED"` 유지.
- 갱신된 패키지를 `algorithm_package.final.json`으로 기록(원본 `research.json`은 보존).
- 하네스 `08` 스테이지에 `algorithm_package_final_path` 산출물 등록.

### Part 3 — ③ 시간대·스프레드 진단 슬라이스 (진입 불변)

**신규 소형 모듈** `analysis/strategy_search/diagnostic_slices.py`:
- C의 `refinement_vocabulary`에서 **절대-문턱 상수만** 이식(달력분: 장초30분/코어/마감30분/중반;
  스프레드: ≤20bp/≤10bp/>20bp). 배치 분위수·미래참조 없음.
- `slice_net(rows)` → 각 시간대/스프레드 버킷의 {거래수, taker평균, bid평균, 양수 비율} 분해.

**배선**:
- `conditioned_eval`은 이미 거래별 `minute`·`spread_bps`를 기록 → 출력 JSON에 `diagnostic_slices` 절 추가.
- 패키지 OOS 출력에도 동일 분해 추가.
- **진입 로직 불변 — 순수 리포팅.**

### Part 4 — B·C 삭제 + robustness_gate 파킹

**삭제**(git 이력 보존):
- B: `discovery_round.py`, `candidate_space.py`, `policy_evaluator.py`, `policy_selection.py` + 각 테스트.
- C: `conditioning_search.py`, `walk_forward.py`, `walk_forward_exit.py`, `refinement_vocabulary.py`
  (① ③으로 로직 이식 완료 후) + 각 테스트.
- 시범 스크립트: `exp_discovery_round_trial_20260722.sh`, `exp_queue_on_trial_20260722.sh` 등 세션 `.sh`.

**이동**: `robustness_gate.py` → `analysis/strategy_search/roadmap/robustness_gate.py`
(사용자 파킹 — 되살림 후보; import처였던 B가 사라지므로 고아가 아니라 로드맵 부품으로 명시).

**삭제 전 확인**: 각 파일의 import처가 B·C 내부 또는 테스트뿐임을 재확인(감사에서 확인됨).
활성 파이프라인·`canonical_pipeline_adapter`가 참조하지 않음.

## 인과성 불변식 (반드시 유지)

- Part 0: 문턱은 발굴 창 동결 유지, OOS는 판정에만. OOS ∩ 발굴창 = ∅ 가드.
- Part 1: 창은 test_day를 **엄격히 선행**(`dates[i-window:i]`). 봉인 제외. 조건화 선택 없음(이식 안 함).
- Part 3: 진입 불변, 절대 문턱만(분위수·미래참조 금지).
- 전 구간: 봉인 날짜(`config.SEALED_DATES`)는 어디서도 소비 금지.

## 비목표 (YAGNI)

- 4중 견고성 게이트 배선(파킹).
- 진입+청산 전체 굴림(Part 1은 **진입-레벨만** 먼저).
- 조건화를 진입 알파로 쓰기(폐기).
- Chain 2 / execution 시뮬레이션.

## 테스트 계약

- Part 0: `judge_specs`가 5일 전체를 판정하는지, OOS/발굴창 서로소 가드가 겹칠 때 예외 내는지.
- Part 1: 창이 test_day를 선행하는지(누수 없음), 봉인 제외되는지, queue 실행모델 사용하는지.
- Part 2: OOS profitable→PASS, unprofitable→FAIL, 08 미실행→UNVALIDATED.
- Part 3: 슬라이스 합이 전체와 정합, 진입 거래 수 불변(리포팅만).
- Part 4: 삭제 후 전체 스위트 통과(고아 import 없음), `roadmap/robustness_gate` import 가능.

## 완료 후

미팅 페이지(`three-stage-agentic-research-meeting.html`) 보완/수정 — 3-클러스터 실태 대조 절 추가,
A 단일 수렴 반영, ①②③ 흡수 문서화.
