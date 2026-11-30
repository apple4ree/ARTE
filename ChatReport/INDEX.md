# ChatReport

작업에서 나온 **결과 보고서**를 파이프라인 단계로 분류해 모은다.

`iterations/` 는 `.gitignore` 대상이라 거기 있는 보고서는 버전관리 밖이었다. 여기가
읽고 남기는 곳이고, parquet·json 같은 데이터 산출물은 원래 run 디렉터리에 그대로 둔다.
각 보고서 안의 데이터 링크는 원본 경로를 가리킨다.

```
ChatReport/<단계>/<run>/<보고서>.md      읽을 것 (추적됨)
ChatReport/<단계>/<run>/*.csv            결과물 — 표로 열어 훑을 것 (추적됨)
iterations/<run>/                        원본 parquet·json (gitignore)
```

보고서는 **읽는 것**이고 CSV 는 **훑는 것**이다. 원본 parquet/json 을 그대로 두지 않고
열 이름을 우리말로 펴고 자릿수를 정리해 둔다 — 정렬하고 걸러 보면서 온보딩할 수 있게.

모든 보고서는 **맨 앞에 `## 실험 환경` 절**을 고정으로 둔다 — 어떤 종목군·몇 개 종목·어떤
기간·어떤 세션에서 나온 숫자인지. `framework/capability.py` 의
`experiment_environment()` 가 코드에서 만들어 손으로 적어 어긋나는 일이 없게 한다.

---

## 00_data — 입력 데이터 감사

| 보고서 | 무엇을 말하는가 |
|---|---|
| [KRX_TICK_DATA_AUDIT](00_data/krx_tick_data_audit_v1/KRX_TICK_DATA_AUDIT.md) | 틱 데이터는 주문 로그가 아니라 **0.1초 호가 스냅샷**. L1 잔량 감소의 49.4%만 체결로 설명됨. 실데이터 29일, `20260427` 은 합성 |

데이터: `iterations/krx_tick_data_audit_v1/`

---

## 01_outcome — 수익/손실 구간 추출

| 보고서 | 무엇을 말하는가 |
|---|---|
| [README](01_outcome/outcome_profile_audit_20260819_v1/README.md) | 판정 **C. PROFILE REDESIGN**. outcome 은 유효, feature profile 은 부적합 |
| [OUTCOME_EXTRACTION_AUDIT](01_outcome/outcome_profile_audit_20260819_v1/OUTCOME_EXTRACTION_AUDIT.md) | event 정의·가격·비용·검열·중복·집중·민감도. `profit.regions()` 의 34.7% 가 1틱 blip |
| [FEATURE_PROFILE_AUDIT](01_outcome/outcome_profile_audit_20260819_v1/FEATURE_PROFILE_AUDIT.md) | 구 profile 88개 중 71개가 실행 불가. `near_miss` 의 97.2% 가 수익 구간 안 |
| [representative_events](01_outcome/outcome_profile_audit_20260819_v1/representative_events.md) | 대표 사례 30개. 가격 경로 + feature 궤적 |

데이터: `iterations/outcome_profile_audit_20260819_v1/`

---

## 02_evidence — Canonical Evidence Profiler

| 보고서 | 무엇을 말하는가 |
|---|---|
| [PROFILE_VALIDATION](02_evidence/canonical_evidence_v1/PROFILE_VALIDATION.md) | v1. Catalog v2 정본 20개, PROFIT/LOSS/BACKGROUND, clock 정렬 시간 증거 |
| [JOINT_EVIDENCE_VALIDATION](02_evidence/canonical_evidence_v1_1/JOINT_EVIDENCE_VALIDATION.md) | v1.1. 같은 anchor 공동 증거 21쌍 — **전부 NOT_SUPPORTED** |

데이터: `iterations/canonical_evidence_v1/`, `iterations/canonical_evidence_v1_1/`

---

## 03_hypothesis — Hypothesis Generation Agent

| 보고서 | 무엇을 말하는가 |
|---|---|
| [hypotheses (v1)](03_hypothesis/hypothesis_generation_v1/hypotheses.md) | marginal 증거만 봤을 때. H1 1개, confidence `LOW` |
| [hypotheses (v1.1)](03_hypothesis/hypothesis_generation_v1_1/hypotheses.md) | 공동 증거 추가 후. **`NO_HYPOTHESIS`** (`MECHANISM_UNOBSERVABLE`) |
| [AGENT_RERUN_COMPARISON](03_hypothesis/hypothesis_generation_v1_1/AGENT_RERUN_COMPARISON.md) | 같은 Agent·같은 프롬프트, 증거만 교체. `unsupported_joint_claim_count` 15 → 0 |
| [hypotheses (relation-aware)](03_hypothesis/hypothesis_generation_relation_v1_1/hypotheses_relation_v1_1.md) | 역할·관계를 받은 뒤. **`CONTEXT_TRIGGER` 구조로 가설 생성** (confidence LOW) |
| [relation_generation_comparison](03_hypothesis/hypothesis_generation_relation_v1_1/relation_generation_comparison.md) | v1 / joint-only / relation-aware 3열 비교. 관계 정책 지표 전부 0 |
| [hypothesis_agent_v1_2_report](03_hypothesis/hypothesis_agent_v1_2/hypothesis_agent_v1_2_report.md) | 데이터 인식 생성 + 검증 기반 수정. 환경을 알려줬는데 가설 1개 → **2개** (둘 다 `REDUCED_FORM_TESTABLE`). 데이터 인식·수정 규율 지표 전부 0 |
| [hypothesis_revision](03_hypothesis/hypothesis_agent_v1_2/hypothesis_revision.md) | H1 최소 수정. `CONTEXT_TRIGGER` → **`SINGLE_MECHANISM`**. 맥락 제거·`BLOCKED` 3건 강등·새 주장 0. `REVISED_UNVALIDATED` |

데이터: `iterations/hypothesis_generation_v1/`, `iterations/hypothesis_generation_v1_1/`, `iterations/hypothesis_generation_relation_v1_1/`, `iterations/hypothesis_agent_v1_2/`

---

## 04_diagnosis — 교차 진단

| 보고서 | 무엇을 말하는가 |
|---|---|
| [JOINT_FAILURE_ANALYSIS](04_diagnosis/joint_failure_analysis_v1/JOINT_FAILURE_ANALYSIS.md) | **21쌍 × 원인 한 줄 표**. 직접 원인 21/21 `EXCESS_BELOW_MARGIN`, 사분면 21/21 `HIGH_CO/LOW_INT` |
| [h1_postmortem](04_diagnosis/joint_failure_analysis_v1/h1_postmortem.md) | H1 의 15쌍: 공동발생 15/15, 상호작용 0/15. `DROP_REASON_CORRECT_BUT_LABEL_TOO_COARSE` |
| [NEXT_STEP_RECOMMENDATION](04_diagnosis/joint_failure_analysis_v1/NEXT_STEP_RECOMMENDATION.md) | 우선순위 **B → D → 증거층 결함 수정 → A** |
| [TEMPORAL_ROLE_ANALYSIS](04_diagnosis/temporal_role_analysis_v1/TEMPORAL_ROLE_ANALYSIS.md) | 증거의 **역할** 구분. 맥락 2 · 방아쇠 3 · 형성 1 · 중복 1. `CONTEXT_TRIGGER` 6쌍 (날짜 4/4~5/5 반복) |
| [H1_REINTERPRETATION](04_diagnosis/temporal_role_analysis_v1/H1_REINTERPRETATION.md) | H1 을 역할 구조로 다시 읽기. 결합 주장은 여전히 무효, 맥락+독립방아쇠 구조는 유효 |

데이터: `iterations/joint_failure_analysis_v1/`, `iterations/temporal_role_analysis_v1/`

---

## 05_grounding — 가설을 데이터에 정렬

| 보고서 | 무엇을 말하는가 |
|---|---|
| [grounded_hypotheses](05_grounding/grounding_v1/grounded_hypotheses.md) | H1 을 13개 atomic claim 으로 분해. 직접관측 2 · 유도 2 · 검증대상 4 · 미해결 메커니즘 2 · 관측불가 2 · **매핑 무효 1**. readiness `PARTIALLY_GROUNDED` |

데이터: `iterations/grounding_v1/`

---

## 06_validation — 숨겨 둔 미래에서 검증

| 보고서 | 무엇을 말하는가 |
|---|---|
| [mechanism_validation_report](06_validation/mechanism_validation_v2/mechanism_validation_report.md) | 한 번도 열지 않은 홀드아웃에서 H1 검증. §0 에 평가 방법(모집단·응답·통계량·귀무값·판정규칙·매칭·축 합성). trigger 기여 **지지**, 맥락 기여 **반대 방향**. 판정 `HYPOTHESIS_REVISE` |
| [h1r1_validation_report](06_validation/mechanism_validation_h1r1/h1r1_validation_report.md) | 수정본 H1-R1 을 새 날짜(`0407~0413`)에서 재검증. 살아남은 주장 3개 전부 재현, 뺀 맥락은 세 번째 구간에서도 반대 방향. 판정 **`REDUCED_FORM_SUPPORTED`** · 강도 `REPEATED_HOLDOUT_SUPPORTED`. 실행 전 estimand 계약으로 v1 결함 두 개를 막는다 |

결과물(CSV): [environment](06_validation/mechanism_validation_h1r1/environment.csv) 종목군 · [summary](06_validation/mechanism_validation_h1r1/summary.csv) 한 장 요약 · [results](06_validation/mechanism_validation_h1r1/results.csv) target별 · [results_by_date](06_validation/mechanism_validation_h1r1/results_by_date.csv) 날짜별 안정성 · [audit](06_validation/mechanism_validation_h1r1/audit.csv) 지표 21개 · [data_ledger](06_validation/mechanism_validation_h1r1/data_ledger.csv) 날짜 29일 용도

데이터: `iterations/mechanism_validation_v1/` (통계 결함, 보존), `iterations/mechanism_validation_v2/`, `iterations/mechanism_validation_h1r1/`

---

## 07_executable_spec — 검증된 가설 → 실행 계약

| 보고서 | 무엇을 말하는가 |
|---|---|
| [executable_specification](07_executable_spec/executable_spec_h1r1/executable_specification.md) | H1-R1 의 **어디까지 바꿔도 같은 가설인가**를 잠근다. 고정: `book_imbalance` · HIGHER · LONG · S30 · ASK1 진입 · 30초 결정 격자. 열린 탐색 축은 **임계 하나뿐**. 충실도 `FIDELITY_PRESERVED`, 준비도 `READY_FOR_IMPLEMENTATION` |

결과물(CSV): [summary](07_executable_spec/executable_spec_h1r1/summary.csv) 한 장 요약 · [semantic_invariants](07_executable_spec/executable_spec_h1r1/semantic_invariants.csv) 항목별 상태·이유 · [searchable_parameters](07_executable_spec/executable_spec_h1r1/searchable_parameters.csv) 열린 축 · [forbidden_transformations](07_executable_spec/executable_spec_h1r1/forbidden_transformations.csv) 닫힌 축·금지 feature · [audit](07_executable_spec/executable_spec_h1r1/audit.csv) 지표 7개

데이터: `iterations/executable_spec_h1r1/`

---

## 08_implementation — 계약 구현과 의미 보존 검사

| 보고서 | 무엇을 말하는가 |
|---|---|
| [implementation_report](08_implementation/contract_impl_h1r1/implementation_report.md) | 명세를 프레임워크가 읽는 계약으로 컴파일. 일부러 틀린 계약 **9개를 만들어 전부 잡히는지** 확인. 합성 픽스처로 실행 점검(손익 계산 없음). 관문 `READY_FOR_PARAMETER_SEARCH` — 그런데 `theta_book_imbalance` 는 **여전히 미결정** |

결과물(CSV): [summary](08_implementation/contract_impl_h1r1/summary.csv) 한 장 요약 · [contract_fields](08_implementation/contract_impl_h1r1/contract_fields.csv) 계약 필드·출처 · [fidelity_check](08_implementation/contract_impl_h1r1/fidelity_check.csv) 명세 대 구현 10항목 · [mutation_tests](08_implementation/contract_impl_h1r1/mutation_tests.csv) 변형 9개 · [parameter_interface](08_implementation/contract_impl_h1r1/parameter_interface.csv) 열린 축 1개 · [audit](08_implementation/contract_impl_h1r1/audit.csv) 지표 17개

데이터: `iterations/contract_impl_h1r1/`

---

## 09_backtest — 백테스트 모듈 실태

| 보고서 | 무엇을 말하는가 |
|---|---|
| [backtest_audit](09_backtest/backtest_audit_v1/backtest_audit.md) | **돈다. 오류도 없다. 그런데 계약의 실행 결속을 읽지 않는다.** 같은 계약을 taker/지정가로 돌리면 체결률 99.3% vs 13.3% — 다른 전략이다. 백테스트 경로 1,745줄에 테스트 0개. 불변식 검사가 못 막는 것 2건. Parameter Search 전에 할 일 5가지 |

결과물(CSV): [summary](09_backtest/backtest_audit_v1/summary.csv) 한 장 요약 · [execution_comparison](09_backtest/backtest_audit_v1/execution_comparison.csv) taker 대 지정가 · [test_coverage](09_backtest/backtest_audit_v1/test_coverage.csv) 모듈별 테스트 수 · [invariant_probes](09_backtest/backtest_audit_v1/invariant_probes.csv) 불변식 찔러보기 · [hidden_constants](09_backtest/backtest_audit_v1/hidden_constants.csv) 설정에 박힌 값 10개

| [backtest_tests (정본)](09_backtest/canonical_backtest_v1/backtest_tests.md) | **측정 장비를 하나로 고정** (`CANONICAL_QUEUE_V3`). 스프레드는 실제 BID/ASK 체결가격에 이미 포함 — 따로 안 뺀다 (`gross-net` 어긋남 **0.0**). 진입·청산 같은 큐 커널. 결정은 **매 틱**(보유 중 차단). 손절 `gross -30`. 숨은 상수 11개를 프로필로. 불변식 구멍 2개 메움. 백테스트 테스트 **0 → 52개** |

결과물(CSV): [summary](09_backtest/canonical_backtest_v1/summary.csv) · [execution_rules](09_backtest/canonical_backtest_v1/execution_rules.csv) 실행 규칙 · [queue_rules](09_backtest/canonical_backtest_v1/queue_rules.csv) 큐 규칙·한계 · [cost_rules](09_backtest/canonical_backtest_v1/cost_rules.csv) 비용 · [metric_definitions](09_backtest/canonical_backtest_v1/metric_definitions.csv) 지표 분모 · [invariant_tests](09_backtest/canonical_backtest_v1/invariant_tests.csv) 관문 조건 · [hidden_constants](09_backtest/canonical_backtest_v1/hidden_constants.csv) 상수 이동 · [audit](09_backtest/canonical_backtest_v1/audit.csv)

데이터: `iterations/backtest_audit_v1/`, `iterations/canonical_backtest_v1/`

---

## 10_parameter_search — 남은 값 하나 정하기

| 보고서 | 무엇을 말하는가 |
|---|---|
| [parameter_search_report](10_parameter_search/parameter_search_v1/parameter_search_report.md) | 원값 임계 → **전일 종목별 분위**로 매개화 (탐색 차원은 그대로 1개). 응답 곡선이 단조 증가하고 **격자 끝 q=0.95 가 이겼다** — 우위 0.642 대신 신호 비율 5.7%. 새 데이터에서 `PARAMETER_CONFIRMED` (0.656). `PARAMETER_LOCKED`. terminal 구간 미개봉 |

결과물(CSV): [summary](10_parameter_search/parameter_search_v1/summary.csv) 한 장 요약 · [response_curve](10_parameter_search/parameter_search_v1/response_curve.csv) q 6개 곡선 전체 · [selection](10_parameter_search/parameter_search_v1/selection.csv) 고르는 규칙 · [confirmation](10_parameter_search/parameter_search_v1/confirmation.csv) 새 데이터 확인 · [audit](10_parameter_search/parameter_search_v1/audit.csv) 지표 16개 · [data_ledger](10_parameter_search/parameter_search_v1/data_ledger.csv) 날짜 용도 · [search_grid](10_parameter_search/parameter_search_v1/search_grid.csv) 격자

데이터: `iterations/parameter_search_v1/`

---

## 11_locked_backtest — 잠긴 파라미터를 실제 체결 위에서

| 보고서 | 무엇을 말하는가 |
|---|---|
| [locked_backtest_report](11_locked_backtest/locked_backtest_v1/locked_backtest_report.md) | q=0.95 를 정본 백테스트(`V3` · 매 틱 · 손절 -30gross)에서 실행. **수수료 반영 net 손실** — 합계 -159,947bps · 결정당 -1.73 · 체결당 -24.84, 양수 8.7%. 결정 92,765 · 체결 6,438(**6.9%**). 청산 절반이 ASK1 에 팔려 스프레드를 받는데도 net -10.92 — **스프레드 중앙 15.96 < 수수료 23** 이 근본이다 |

결과물(CSV): [summary](11_locked_backtest/locked_backtest_v1/summary.csv) · [metrics](11_locked_backtest/locked_backtest_v1/metrics.csv) 분모별 지표 · [by_date](11_locked_backtest/locked_backtest_v1/by_date.csv) · [by_symbol](11_locked_backtest/locked_backtest_v1/by_symbol.csv) · [cohorts](11_locked_backtest/locked_backtest_v1/cohorts.csv) · [thresholds](11_locked_backtest/locked_backtest_v1/thresholds.csv) 종목-일 임계 633개

데이터: `iterations/locked_backtest_v1/`

---

## 12_framework_audit — 코드 기준 실태 복원

문서가 아니라 **코드의 호출 관계·스키마·실행 동작**을 정본으로 삼아 복원했다. 이 감사는 코드를 고치지 않았다.

| 보고서 | 무엇을 말하는가 |
|---|---|
| [CURRENT_FRAMEWORK_ARCHITECTURE](12_framework_audit/framework_audit_v1/CURRENT_FRAMEWORK_ARCHITECTURE.md) | 13단계 파이프라인 · 모듈 26개 분류(ACTIVE/LEGACY/SCAFFOLDING). LLM 을 부르는 단계는 **둘뿐** |
| [EXECUTION_SEMANTICS](12_framework_audit/framework_audit_v1/EXECUTION_SEMANTICS.md) | signal → metrics 12단계를 함수 단위로. 진입 **BID1 passive**, 청산 **ASK1**, 손익 식, probe 7개 |
| [EXIT_PATH_AUDIT](12_framework_audit/framework_audit_v1/EXIT_PATH_AUDIT.md) | **청산 주문은 진입 체결 즉시 생성된다.** 청산 규칙이 `exits.py` 와 `ledger` 인라인 두 곳에 있고 정본은 인라인만 쓴다. 가설 스키마에 exit 어휘 **0개** |
| [INTERVAL_AND_OPPORTUNITY_AUDIT](12_framework_audit/framework_audit_v1/INTERVAL_AND_OPPORTUNITY_AUDIT.md) | 시간·틱 규칙 14개. **분석용 표본이 실행 규칙으로 샌 곳 2건** — 하나는 수정됨, 하나(평가 창→강제청산) 미수정 |
| [HIDDEN_POLICY_AUDIT](12_framework_audit/framework_audit_v1/HIDDEN_POLICY_AUDIT.md) | 상수 19개를 5종류로 분류. `STRATEGY_PARAMETER` 넷이 계약·탐색에 노출 안 됨 |
| [EXIT_EXTENSION_RECOMMENDATION](12_framework_audit/framework_audit_v1/EXIT_EXTENSION_RECOMMENDATION.md) | **새 subsystem 불필요.** 가설에 `invalidation_conditions`·`exit_thesis` 둘만 추가하면 기존 workflow 재사용. 백테스트만 수정 필요. 어긋난 것 7건 |

결과물(CSV): [workflow](12_framework_audit/framework_audit_v1/workflow.csv) · [modules](12_framework_audit/framework_audit_v1/modules.csv) · [execution_flow](12_framework_audit/framework_audit_v1/execution_flow.csv) · [intervals](12_framework_audit/framework_audit_v1/intervals.csv) · [hidden_constants](12_framework_audit/framework_audit_v1/hidden_constants.csv) · [status_vocabulary](12_framework_audit/framework_audit_v1/status_vocabulary.csv) · [mismatches](12_framework_audit/framework_audit_v1/mismatches.csv) · [hidden_restrictions](12_framework_audit/framework_audit_v1/hidden_restrictions.csv) · [probes](12_framework_audit/framework_audit_v1/probes.csv)

데이터: `iterations/framework_audit_v1/`

---

## 13_campaign_sweep — 종목군마다 Feature Profile 하나로 전 구간

| 보고서 | 무엇 |
|---|---|
| [campaign_sweep_v1](13_campaign_sweep/campaign_sweep_v1/campaign_sweep_v1.md) | 종목군 6개에 각각 다른 Feature Profile(무작위 10종목 묶음)을 넣어 **증거 → 가설 → grounding → 검증 → 명세 → 계약 → 탐색 → 백테스트** 전 구간. 5/6 완주, 1개는 `INSUFFICIENT_CONTRAST`. **종목군마다 다른 가설·다른 feature 가 코드 수정 없이 통과**했다. net 은 5개 전부 음수(결정당 −3.33 ~ −5.18bps, 평균 −4.22). H1 이름이 박혀 있던 자리 11곳을 제거 |

결과물(CSV): [profile_results](13_campaign_sweep/campaign_sweep_v1/profile_results.csv) 종목군별 도달 칸과 손익 · [hypotheses_by_cluster](13_campaign_sweep/campaign_sweep_v1/hypotheses_by_cluster.csv) 종목군마다 나온 가설 · [search_candidates](13_campaign_sweep/campaign_sweep_v1/search_candidates.csv) 분위 격자 응답 곡선과 판정 이유

데이터: `iterations/campaign_sweep_v1/`

---

## 14_us_market — 미국장(NASDAQ) 10종목 전 구간

| 보고서 | 무엇 |
|---|---|
| [us_split_20261003](14_us_market/us_split_20261003/us_split_20261003.md) | 미국장 10종목에서 **가설 생성 → 발굴 → 청산 탐색 → 정제 2라운드 → 검증 → OOS** 를 완주. 동결 20개(부모 4 + 자식 8 + 손자 8) 전부 세 구간 양수, OOS 중앙 +35.81%. 세 가지가 나왔다 — ① **추적 폭은 좁을수록 낫다**(0.3%→0.05% 에서 체결 10배, 4/4 가 격자 최솟값을 고름. 규칙 비교군 둘도 독립적으로 0.1% 로 수렴) ② **집행 품질이 결과를 지배한다**(주문·계좌를 1/10 로 줄이면 같은 전략의 넓은 폭 구간이 음수→양수로 뒤집힘) ③ **정제는 발굴에서만 이기고 OOS 에서는 부모를 못 넘긴다**(부모 중앙 +36.92% vs 자식 +35.81%). +37% 는 체결당 1.3bp 를 3만 5천 번 쌓은 것이라 성과로 주장하지 않는다. 학습 비교군(LSTM·PatchTST·DQN·DDPG·AlphaForge·AlphaQCM)은 20분 주기·상위 1~5종목이라 5일 거래 상한이 485건으로, 공정한 비교가 아님을 명시 |

결과물(CSV): [results](14_us_market/us_split_20261003/results.csv) 알고리즘 20개 × 세 구간 · [exit_search](14_us_market/us_split_20261003/exit_search.csv) 추적 폭별 순이익과 체결 수(0.2% 칸은 기준과 일치하는 자체 점검) · [capacity](14_us_market/us_split_20261003/capacity.csv) 주문 크기별 거래대금 점유율 · [baselines](14_us_market/us_split_20261003/baselines.csv) 비교군 8개와 판단 주기 · [results_matched_100k](14_us_market/us_split_20261003/results_matched_100k.csv) 주문 $10만 대조군 · [results_by_date](14_us_market/us_split_20261003/results_by_date.csv) 날짜별 누적 · [audit](14_us_market/us_split_20261003/audit.csv) 지표 + 기준 + 주의 · [data_ledger](14_us_market/us_split_20261003/data_ledger.csv) 어느 데이터를 무엇에 썼는가

데이터: `framework/Experiments/databento_us_split_20260918/research_20261003T025620Z/`

## 16_latency_100ms — 실주문 지연(100ms) 기준 전종목 1층·2층

| 보고서 | 무엇 |
|---|---|
| [latency100_20261025](16_latency_100ms/latency100_20261025/latency100_20261025.md) | 한투 실주문 지연 실측 뒤 **100ms 를 기준**으로 다시 본 결과. 0ms 로 고른 규칙 24개는 0ms 에서 Final 18개가 양수였지만 100ms 로 재면 0개. 100ms 로 고른 run 두 개(84개)는 네 구간 모두 양수가 1개뿐이고, 그것도 상위 3건을 빼면 모든 구간 적자인 넓은 스프레드 복권. 지표 feature 를 주면 Agent 는 쓰지만(생성 시험 0/18 → 11/20) 지표 쓴 규칙 26개는 Final·OOS2 양수 0. 같은 규칙을 **60분 보유**로 다시 재면 손실이 절반 가까이 줄고(거래 수 감소와 체결당 개선이 섞임), **시장가 진입**은 넓은 스프레드 문턱 때문에 손실이 4배. 보완 계획: 고르는 방식(체결 적은 칸 배제) → Discovery 날짜 늘리기 → 60분 보유 1층 run → 스프레드 문턱 영향 순. 확증 주장 아님 |

결과물(CSV): [summary](16_latency_100ms/latency100_20261025/summary.csv) run 네 개 요약 · [results](16_latency_100ms/latency100_20261025/results.csv) 규칙×구간 · [relatency_100ms](16_latency_100ms/latency100_20261025/relatency_100ms.csv) 147개 100ms 재평가 · [trace_pairs](16_latency_100ms/latency100_20261025/trace_pairs.csv) 양수 규칙 쌍의 상관·충돌 · [lottery_rule](16_latency_100ms/latency100_20261025/lottery_rule.csv) 네 구간 양수 규칙 해부 · [one_change_summary](16_latency_100ms/latency100_20261025/one_change_summary.csv)·[one_change](16_latency_100ms/latency100_20261025/one_change.csv) 60분 보유·시장가 · [generation_test](16_latency_100ms/latency100_20261025/generation_test.csv) · [environment](16_latency_100ms/latency100_20261025/environment.csv) · [data_ledger](16_latency_100ms/latency100_20261025/data_ledger.csv)

데이터: `framework/Experiments/` 의 lat25_20261019T083633Z · lat100_20261023T022206Z · lat100_ind_20261023T163600Z · compose_pool147_lat100_20261024T154335Z · onechange_hold3600_market_20261024 · generation_test_indicators_20261023. 만드는 스크립트: `scratchpad/report_latency100_20261025.py`

---

## 규칙

- 새 결과 보고서(`.md`)는 해당 단계 폴더에 `<run>/` 을 만들어 넣는다.
- 데이터 산출물(parquet·json)은 옮기지 않는다. 원래 run 디렉터리에 둔다.
- 이 표에 한 줄씩 추가한다. 제목이 아니라 **무엇을 말하는가**를 적는다.
- 단계가 늘어나면 번호를 이어 붙인다 (`05_grounding`, `06_contract` …).
