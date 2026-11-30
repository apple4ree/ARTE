# 활성 코드 감사 교정 (Tier 1~4) 구현 계획

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:subagent-driven-development. Steps use `- [ ]`.

**Goal:** 2026-07-23 활성 코드 전수 감사가 찾은 문제를 티어별로 교정 — Tier1 수수료 이원화(활성 회귀 위험), Tier2 빈-입력 크래시 견고성, Tier3 봉인 방어 이중화, Tier4 진단 품질·robustness.

**Architecture:** 결정론 strategy_search 파이프라인. 인과성 핵심(문턱 발굴창 동결·regime asof·선택/판정 분리)은 감사에서 검증됨 — 이 교정은 그걸 깨지 않는다.

**Tech Stack:** Python 3.10, numpy/pandas/numba, pytest. venv `.venv/` (`.venv/bin/pytest`, `.venv/bin/python`).

## Global Constraints
- **인과성 불변**: 어떤 교정도 문턱 동결 창(mining), 선택/판정 분리, regime 직전분 asof, 청산 lookback 후방을 바꾸지 않는다.
- **행동 보존**: Tier1 수수료 통일은 표준 실행에서 **동일 결과**여야 한다(config.FEE_BPS=23/ETF_FEE_BPS=3 = 기존 기본값). 값이 달라지면 중단·질문.
- **표적 스테이징**: `git add -A` 금지. 각 태스크가 건드린 파일만 stage. `analysis/ai_report_monitor/*`·`analysis/common_evaluation_agent/*` 등 다른 프로세스 dirty 파일 절대 stage 금지.
- 테스트는 실제 assert(빈 테스트 금지). 각 태스크 종료 시 전체 스위트 green 유지(현재 기준 ~430 passed).

---

### Task 1: Tier 1 — 수수료 단일 정본으로 통일

**Files:**
- Modify: `analysis/strategy_search/template_miner.py` (`load_days`, ~line 102 `fee_for`)
- Modify: `analysis/strategy_search/no_queue_discovery_loop.py` (~line 238 `fee_for`)
- Test: `tests/test_fee_source_unified.py` (신규)

**문제**: 활성 `01_mine`은 `template_miner.load_days → fee_for`(probe04의 ETF 리스트)를, `02_conditioned_eval`은 `causal.fees.fee_bps_for_path`(config.ETF_BRANDS)를 사용. ETF 판별 리스트가 두 파일(둘 다 동일하나 별도 관리). config에만 ETF 추가 시 채굴 23bps vs 검증 3bps 불일치 → 승격 게이트 붕괴.

- [ ] **Step 1: 활성 caller가 cfg 수수료를 오버라이드하는지 확인** — `grep -rn "stock_fee_bps\|etf_fee_bps" analysis/strategy_search/` 로 활성 경로(primitive_combo_memory_miner가 넘기는 cfg)가 23/3 외 값을 쓰는지 확인. 기본값만 쓰면 causal.fees로 통일해도 행동 불변. 다른 값을 쓰는 활성 경로가 있으면 **중단하고 controller에 보고**(그땐 causal.fees에 optional override를 추가하는 설계 필요).

- [ ] **Step 2: 실패 테스트 작성** — `tests/test_fee_source_unified.py`: 알려진 ETF 파일명(예: `..._KODEX_...`)과 주식 파일명(예: `..._삼성전자_...` 또는 브랜드 없는 이름)에 대해 `template_miner`의 fee(= load_days가 쓰는 경로)와 `causal.fees.fee_bps_for_path`가 **같은 값**을 내는지 assert. (load_days 전체를 부르기 어려우면, template_miner가 fee를 얻는 함수를 직접 호출하거나 `causal.fees.is_etf_path`와 `fee_bps_for_path`가 config.ETF_BRANDS 전 항목에서 일관됨을 assert.) RED: 현재 template_miner는 `fee_for`(probe04 리스트)라 리스트가 갈라지면 다른 값 — 리스트 불일치를 주입해 RED 재현하거나, "두 함수가 같은 config.ETF_BRANDS를 참조함"을 구조적으로 assert.

- [ ] **Step 3: template_miner.load_days 를 causal.fees로 교체** — `fee_bps=fee_for(path, cfg.get("stock_fee_bps",23), cfg.get("etf_fee_bps",3))` → `fee_bps=fee_bps_for_path(path)` (`from analysis.strategy_search.causal.fees import fee_bps_for_path`). 설명 주석: "수수료는 causal.fees 단일 정본 — 채굴/검증 회계 일치(2026-07-23 감사 Tier1). 구 fee_for(probe04 리스트)는 이원화 위험이라 폐기." `fee_for` import가 다른 데서 안 쓰이면 import에서 제거.

- [ ] **Step 4: no_queue_discovery_loop 동일 교체** — line 238 `fee_for(...)` → `fee_bps_for_path(path)`. (no_queue의 `_simulate_exit` 커널 자체는 fee를 인자로 받으므로, 여기서 fee를 구하는 지점만 통일.)

- [ ] **Step 5: 테스트 + 전체 스위트** — `.venv/bin/pytest tests/test_fee_source_unified.py tests/ -q`. 표준 M026 류 산출물이 있으면 fee가 23으로 동일함을 육안 확인(전 종목 주식이라 3bps ETF 케이스는 값 불변).

- [ ] **Step 6: Commit** — `git commit -m "fix(fees): 채굴 수수료를 causal.fees 단일정본으로 통일 (template_miner·no_queue의 fee_for 이원화 제거 — 감사 Tier1)"`

---

### Task 2: Tier 2 — 빈-입력 크래시 견고성

**Files:**
- Modify: `analysis/strategy_search/primitive_combo_memory_miner.py` (`mine_combos` 빈 eval/predicate 가드)
- Modify: `analysis/strategy_search/oracle_exit_rule_miner.py` + `oracle_exit_rule_replay.py` (빈 lifecycle rows 가드)
- Modify: `analysis/strategy_search/snapshot_queue_package_backtest.py` (빈 symbol scope 가드)
- Test: `tests/test_empty_input_guards.py` (신규)

**문제**: 특정 빈 상황에서 암호 같은 크래시(방금 고친 walk_forward empty-case와 동류). 표준 실행 미도달이나 데이터갭·수동·엣지에서 발생.

- [ ] **Step 1: 실패 테스트 작성** — `tests/test_empty_input_guards.py`:
  - `mine_combos` 계열: 빈 eval_df(train 있음)일 때 **깔끔한 빈 결과 또는 명확한 예외**(KeyError 아님). 빈 predicate 목록일 때도.
  - 05/06: 빈 lifecycle rows(0-row parquet)일 때 `KeyError('date')` 대신 명확한 메시지/빈 산출물.
  - 08 `backtest_package`: 빈 `scope.symbols`일 때 `Pool(0) ValueError` 대신 명확한 예외/빈 결과.
  (실제 함수 시그니처는 구현자가 각 파일을 읽어 확인. tmp fixture로 최소 재현.)

- [ ] **Step 2: miner 가드** — `mine_combos` 진입부에서 `if train_df.empty or eval_df.empty:` → 잘 형성된 빈 결과 반환(하류가 기대하는 키 포함) 또는 명확한 예외. `_mine_queue_combos`(또는 predicate 사용처)에서 `if not predicates:` → 명확한 예외/빈 결과(기존 `resolve_feature_space` 가드 스타일 모방). 설명 주석 병기.

- [ ] **Step 3: 05/06 lifecycle 가드** — `oracle_exit_rule_miner`·`oracle_exit_rule_replay`가 `pd.read_parquet(lifecycle) ` 직후 `if rows.empty or "date" not in rows.columns:` → "청산 채굴/재생할 lifecycle rows 없음" 명확 메시지로 종료(0-row 산출물 또는 clean exit). (lifecycle_rows가 빈 프레임을 컬럼 없이 쓰는 게 근본 원인이면, 그쪽에서 컬럼 있는 빈 프레임을 쓰게 하는 것도 허용 — 구현자 판단, 단 소비자 크래시 제거가 목표.)

- [ ] **Step 4: 08 scope 가드** — `snapshot_queue_package_backtest.backtest_package`에서 `syms` 계산 직후 `if not syms:` → 명확한 예외(또는 attempts=0 빈 결과). `Pool(min(len(syms),22))`가 0을 받지 않도록.

- [ ] **Step 5: 테스트 + 스위트** — `.venv/bin/pytest tests/test_empty_input_guards.py tests/ -q` green.

- [ ] **Step 6: Commit** — `git commit -m "fix(robustness): 빈 eval/predicate/lifecycle/scope에서 암호 크래시→명확 처리 (감사 Tier2)"`

---

### Task 3: Tier 3 — 봉인(sealed) 방어 이중화

**Files:**
- Modify: `analysis/strategy_search/build_frozen_thresholds.py` (`main`에 freeze-dates 봉인 가드)
- Modify: `analysis/strategy_search/snapshot_queue_package_backtest.py` (`--freeze-dates`도 봉인 검사)
- Modify: `analysis/strategy_search/oracle_exit_rule_miner.py` + `oracle_exit_rule_replay.py` (freeze-dates 봉인/중복 검사)
- Modify: `analysis/strategy_search/conditioned_eval.py` (scope 없을 때 OOS 가드가 조용히 no-op → 명시 처리)
- Test: `tests/test_sealed_freeze_guard.py` (신규)

**문제**: `--freeze-dates`가 봉인일과 겹쳐도 안 막힘(지금은 `--dates`/`--oos-dates`만 검사). config 주석은 "봉인 상시 차단"이라 문서-코드 불일치. conditioned_eval의 OOS/mining 가드는 scope 없으면 조용히 통과.

- [ ] **Step 1: 실패 테스트 작성** — `tests/test_sealed_freeze_guard.py`: `build_frozen_thresholds.main`·`snapshot_queue_package_backtest.main`에 봉인일이 포함된 `--freeze-dates`를 주면 `SystemExit`(또는 명확 예외). conditioned_eval: scope가 없거나 malformed일 때 OOS 가드가 조용히 통과하지 않고 명시적으로 처리됨.

- [ ] **Step 2: build_frozen_thresholds 봉인 가드** — `main`에서 freeze_dates 계산 직후 `assert_no_sealed_overlap(freeze_dates, load_sealed_dates(config.SEALED_SPLIT_PATH))` (conditioned_eval의 기존 패턴 재사용, `--allow-sealed` 있으면 예외). 설명 주석.

- [ ] **Step 3: package_backtest 봉인 가드 확장** — 기존 `assert_no_sealed_overlap(args.dates, ...)`를 `assert_no_sealed_overlap([*args.dates, *(args.freeze_dates or [])], ...)`로. (sibling `run_setup_trigger_package_experiment.py`가 이미 이 통합 패턴.)

- [ ] **Step 4: exit miner/replay 봉인·중복 가드** — `oracle_exit_rule_miner`·`oracle_exit_rule_replay`에서 `--freeze-dates`(percentile 참조)가 봉인과 겹치는지 검사, 그리고 replay의 `assert_replay_dates_disjoint`가 `--dates` 생략 시 조용히 통과하던 것(감사 C1)을 **`--dates`가 비면 명확히 거부**하도록(rules에 row_dates 있으면 required). 설명 주석.

- [ ] **Step 5: conditioned_eval scope-없음 가드** — OOS∩mining 가드가 `scope`/`train_dates`/`eval_dates` 없을 때 조용히 no-op하지 않게: scope가 없으면 명확히 경고/거부하거나, `--frozen-thresholds` 파일 경로면 그 파일의 기록된 `freeze_dates`를 읽어 `--oos-dates`와 비교. 설명 주석.

- [ ] **Step 6: 테스트 + 스위트** — green.

- [ ] **Step 7: Commit** — `git commit -m "fix(sealed): --freeze-dates·replay --dates 생략·scope-없음의 봉인/누수 방어 이중화 (감사 Tier3)"`

---

### Task 4: Tier 4 — 진단 품질·robustness

**Files:**
- Modify: `analysis/strategy_search/lifecycle_rows.py` (MFE/MAE 진입틱 net 계산, entry_ask 일관성)
- Modify: `analysis/strategy_search/causal/regime.py` (asof SIDE 기본값 커버리지)
- Modify: `analysis/strategy_search/algorithm_package.py` (`from_dict` 방어)
- Modify: `analysis/strategy_search/walk_forward_validation.py` (missing-scope·date-sort·queue-execution 방어)
- Modify: `analysis/strategy_search/causal/thresholds.py` (threshold_key 정밀도), `templates.py` (wait_ticks≥1)
- Test: `tests/test_tier4_diagnostics.py` (신규)

**문제**: 거래 net엔 무영향이나 진단 지표·robustness 흠. (감사 Tier4.)

- [ ] **Step 1: 실패 테스트 작성** — `tests/test_tier4_diagnostics.py`: (a) queue 거래(entry_price≠bid[entry_i])에서 MFE/MAE가 진입틱 실제 net을 반영(하드코딩 -fee 아님), (b) `algorithm_package.from_dict`가 `evaluator_result` 없는 dict에 명확한 예외, (c) `walk_forward_validation.run`이 scope 없을 때 명확한 예외 + 정렬 안 된 dates에 방어, (d) `threshold_key`가 근접 분위(0.121 vs 0.124)를 구분, (e) `templates.template_from_obj`가 `wait_ticks=0`을 거부/경고.

- [ ] **Step 2: lifecycle MFE/MAE 교정** — `peak`/`trough` 초기값을 하드코딩 `-fee_bps` 대신 `_net_at_bid(bid, entry, entry_i, fee_bps)`로 계산(또는 스캔 범위에 entry_i 포함). `entry_ask`를 `ask[decision_i]`로(mid/spread와 일치). 설명 주석: "queue 거래는 post≠fill이라 진입틱 net을 실제 계산해야 편향 없음."

- [ ] **Step 3: regime asof 커버리지** — `asof_regime`이 직전 분 없을 때 SIDE 기본으로 조용히 떨어지는 대신, **가장 가까운 이전 존재 분**으로 폴백하거나 최소한 폴백 발동 횟수를 카운트/노출. 인과(직전 완료 분만) 불변 유지. 설명 주석.

- [ ] **Step 4: from_dict 방어 + walk_forward robustness** — `algorithm_package.from_dict`: 필수 키 없을 때 명확한 ValueError. `walk_forward_validation.run`: `results.get("scope",{}).get("symbols")` + 없으면 명확 예외; `dates`가 정렬됐는지 assert(또는 방어적 정렬); queue_execution을 conditioned_eval처럼 `execution_label` 확인 후 결정(하드코딩 True 제거). 설명 주석.

- [ ] **Step 5: 미세 교정** — `threshold_key` 포맷 정밀도 상향(예: `.4f`) 또는 raw float 키; `templates.template_from_obj`에 `wait_ticks>=1` 검증. 설명 주석.

- [ ] **Step 6: 테스트 + 스위트** — green.

- [ ] **Step 7: Commit** — `git commit -m "fix(diagnostics): MFE/MAE queue편향·regime 커버리지·from_dict·walk_forward robustness·미세교정 (감사 Tier4)"`

---

## Self-Review 메모
- Tier1은 **행동 보존**이 핵심 — 표준(23/3)에서 값 불변이어야. Step1에서 오버라이드 caller 확인이 하드 게이트.
- Task 순서: Tier1→2→3→4 순차(파일 겹침 있으므로 병렬 금지). 각 태스크 커밋 후 다음이 이어받음.
- 인과성 핵심은 안 건드림 — 교정은 방어·진단·회계일치에 국한.
- 감사에서 강등된 snapshot_queue bidq NaN(방어용)은 이 계획에 미포함(원하면 Tier2에 방어 가드 추가 가능).
