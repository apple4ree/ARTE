"use strict";

const DATA_URL = document.body.dataset.journey || "prior-day-atlas2-research-journey.json";
const PROGRESS_URL = document.body.dataset.progress || "prior-day-atlas2-cluster-guard-progress.json";
const TAIL_PROGRESS_URL = document.body.dataset.tailProgress || "prior-day-atlas2-tail-quantile-guard-progress.json";
const SECONDARY_PROGRESS_URL = document.body.dataset.secondaryProgress || "prior-day-atlas2-secondary-guard-progress.json";
const CAUSAL_PROGRESS_URL = document.body.dataset.causalProgress || "prior-day-atlas2-causal-refinement-progress.json";
const integer = new Intl.NumberFormat("ko-KR");

const STATUS_KO = {
  COMPLETE: "완료",
  PENDING: "대기",
  SEALED: "동결",
  RUNNING: "진행 중",
  UNOPENED: "미개봉",
  RESUMED: "재개",
  CORRECTED: "정정 완료",
  NO_COVERAGE: "자료 범위 없음",
  PASS: "통과",
  COMPLETE_FAILED_TARGET: "완료 · 목표 미달",
  SEALED_IN_SAMPLE: "표본 내 동결",
  RUNNING_IN_SAMPLE: "표본 내 진행 중",
  COMPLETE_IN_SAMPLE: "표본 내 완료",
  COMPLETE_DESCRIPTIVE: "기술 진단 완료",
  COMPLETE_SCREEN: "선별 완료",
  COMPLETE_DEVELOPMENT_TARGET: "개발 목표 달성",
  NOT_RUN_COVERAGE_FAILED: "자료 범위 부족 · 미실행",
  COMPLETE_WITHOUT_SCORE: "점수 없이 완료",
  COVERAGE_FAILED_NOT_RUN: "자료 범위 부족 · 미실행",
  READY_TO_OPEN: "개봉 준비 완료",
  PENDING_PREFLIGHT: "사전 점검 대기",
};

const STAGE_KO = {
  scope_audit: "연구 범위 감사",
  trade_ledger: "거래 장부",
  infrastructure: "분석 기반 정비",
  loss_feature_analysis: "손실·특성 분석",
  feature_analysis: "특성 분석",
  cluster_feature_analysis: "종목군별 특성 분석",
  cluster_analysis: "종목군 분석",
  agent_design: "에이전트 설계",
  agent_analysis: "에이전트 분석",
  guard_selection: "보호 조건 선택",
  sealed_oos: "봉인 비교",
  coverage_preflight: "자료 범위 사전 점검",
  redesign: "재설계",
  shared_date_replay: "같은 날짜 재생",
  outcome_fitted_development: "결과 적합형 개발",
  exit_policy_diagnostic: "청산 정책 진단",
  runtime_contract_fix: "실행 계약 수정",
  outcome_fitted_redesign: "결과 적합형 재설계",
  artifact_audit: "산출물 감사",
  publication_verification: "공개 검증",
  independent_oos_preflight: "독립 외표본 사전 점검",
  tail_quantile_screen: "꼬리 분위수 선별",
  tail_guard_selection: "꼬리 보호 조건 선택",
  tail_guard_replay: "꼬리 보호 조건 재생",
  secondary_guard_screen: "2차 보호 조건 선별",
  secondary_guard_selection: "2차 보호 조건 선택",
  secondary_guard_replay: "2차 보호 조건 재생",
  causal_threshold_screen: "전일 수치 문턱 선별",
  causal_refinement_selection: "전일 대체 조건 선택",
  causal_refinement_replay: "전일 대체 조건 재생",
  causal_refinement_audit: "전일 대체 결과 감사",
  refinement_audit: "개선 결과 감사",
  independent_oos: "독립 외표본",
};

const SOURCE_KO = {
  study_manifest: "연구 명세서",
  event_log: "연구 사건 기록",
  sweep_summary: "스윕 요약",
  trade_catalog: "거래 장부 목록",
  trade_page: "거래 장부 페이지",
  trade_windows: "거래 구간 자료",
  feature_analysis: "특성 분석",
  feature_followup: "특성 후속 분석",
  cluster_analysis: "종목군 분석",
  agent_run: "에이전트 실행 기록",
  agent_page: "에이전트 분석 페이지",
  guard_contract: "첫 보호 조건 계약",
  guard_consumption: "첫 비교 개봉 기록",
  guard_progress: "첫 비교 진행률",
  guard_summary: "첫 비교 요약",
  tail_screen: "꼬리 분위수 선별",
  tail_contract: "꼬리 조건 계약",
  tail_manifest: "꼬리 조건 명세서",
  tail_consumption: "꼬리 비교 개봉 기록",
  tail_progress: "꼬리 비교 진행률",
  tail_summary: "꼬리 비교 요약",
  secondary_screen: "2차 조건 선별",
  secondary_contract: "2차 조건 계약",
  secondary_manifest: "2차 조건 명세서",
  secondary_consumption: "2차 비교 개봉 기록",
  secondary_progress: "2차 비교 진행률",
  secondary_summary: "2차 비교 요약",
  causal_screen: "전일 수치 문턱 선별",
  causal_contract: "전일 대체 조건 계약",
  causal_manifest: "전일 대체 조건 명세서",
  causal_consumption: "전일 대체 비교 개봉 기록",
  causal_progress: "전일 대체 비교 진행률",
  causal_summary: "전일 대체 비교 요약",
  causal_audit: "전일 대체 결과 감사",
  exit_policy_diagnostic: "청산 정책 기술 진단",
  refinement_audit: "개선 결과 감사",
  independent_oos_preflight: "독립 외표본 사전 점검",
};

const LINK_LABEL_KO = {
  "prior-day-atlas2-trade-ledger.html": "Atlas2 전체 거래 장부",
  "prior-day-atlas2-codex-agent.html": "Atlas2 종목군 에이전트 분석",
  "prior-day-atlas2-cluster-guard-results.html": "Atlas2 첫 보호 조건 결과",
  "prior-day-atlas2-refinement-results.html": "Atlas2 네 사이클 최종 비교",
  "prior-day-atlas2-independent-oos.html": "Atlas2 독립 외표본 사전 점검",
  "prior-day-atlas-codex-agent.html": "기존 54개 에이전트 분석",
  "profile38-entry-guard-research-journey.html": "기존 보호 조건 연구 흐름",
  "index.html": "KRX 포털",
};

const EVENT_TITLE_KO = {
  "scope-audit-001": "범위와 기준 분모 감사",
  "ledger-smoke-002": "거래 장부 시험 실행",
  "ledger-full-003": "전체 거래 장부 구축",
  "pipeline-parameterization-004": "분석 파이프라인 입력 분리",
  "feature-analysis-005": "손실·진입 특성 분석",
  "cluster-analysis-006": "종목군별 특성 분석",
  "agent-schema-007": "에이전트 계약 확장",
  "agent-run-008": "동결 근거 에이전트 분석",
  "guard-seal-009": "첫 보호 조건 동결",
  "guard-oos-open-010": "첫 봉인 비교 개시",
  "later-oos-coverage-011": "후속 외표본 자료 범위 점검",
  "guard-runtime-interrupt-012": "중단된 평가 재개",
  "guard-runtime-duplicate-013": "중복 평가 프로세스 정리",
  "tail-guard-screen-seal-014": "꼬리 분위수 조건 동결",
  "tail-guard-open-015": "꼬리 조건 재생 개시",
  "first-cycle-final-016": "첫 사이클 최종 결과",
  "tail-cycle-final-017": "꼬리 사이클 최종 결과",
  "secondary-guard-seal-018": "2차 조건 동결",
  "secondary-guard-open-019": "2차 조건 재생 개시",
  "exit-policy-diagnostic-020": "청산 정책 기술 진단",
  "secondary-zero-attempt-resume-021": "0회 시도 요약 계약 수정",
  "secondary-cycle-final-022": "2차 사이클 최종 결과",
  "causal-threshold-screen-023": "전일 수치 문턱 재설계",
  "causal-refinement-seal-024": "전일 대체 조건 동결",
  "causal-refinement-final-025": "네 번째 사이클 최종 결과",
  "causal-refinement-audit-026": "원시 장부 기반 결과 감사",
  "four-cycle-publication-027": "네 사이클 결과 공개 검증",
  "independent-oos-preflight-028": "독립 외표본 사전 점검",
  "independent-oos-publication-029": "점수 없는 외표본 점검 공개",
};

const EVENT_COPY_KO = {
  "scope-audit-001": {
    changed: "전략 규칙은 바꾸지 않았다.",
    finding: "완료된 0/54 산출물은 없으며, 양수 0개로 완료된 코호트에는 서로 다른 패키지 63개가 있다.",
    decision: "사후에 54개만 고르지 않고 대상 패키지 63개를 모두 유지하며, 비교 가능한 과반 목표를 32/63으로 기록한다.",
    next_step: "대상 코호트 전체의 거래 장부를 만든다.",
  },
  "ledger-smoke-002": {
    changed: "임시 디렉터리에서 기존 장부 생성기를 Atlas2 패키지 1개와 표시 거래 2건에 시험 실행했다.",
    finding: "기존 산출물 우선 장부 계약은 전략 로직을 바꾸지 않고도 새 대상 코호트에 적용된다.",
    decision: "별도 출력 이름을 사용해 63개 패키지 전체에 생성기를 실행한다.",
    next_step: "모든 거래 카드를 만들고 검증한다.",
  },
  "ledger-full-003": {
    changed: "Atlas2 전용 목록과 페이지를 따로 만들고, 기존 54개 패키지 페이지는 보존했다.",
    finding: "저장된 모든 체결에 가격 구간 카드가 있으며, 공개 페이지에 기준 분모가 드러난다.",
    decision: "이 목록만 Atlas2 연구의 에이전트·특성 분석 거래 원천으로 사용한다.",
    next_step: "전체 코호트와 종목군별 손실·특성 근거를 만든다.",
  },
  "pipeline-parameterization-004": {
    changed: "스윕 페이지 입력, 에이전트 근거 원본, 에이전트 페이지 실행 경로와 종목군 보호 조건 실행기의 선택적 직접 기준선 평가를 매개변수화했다.",
    finding: "이제 Atlas2 분석을 위해 기존 54개 패키지 산출물 경로를 복사하거나 덮어쓸 필요가 없다.",
    decision: "호환성을 위해 기존 기본값은 유지하고, 모든 새 명령에는 Atlas2 경로를 명시한다.",
    next_step: "특성 산출물이 끝나면 범위를 제한한 Atlas2 에이전트 근거 묶음을 동결한다.",
  },
  "feature-analysis-005": {
    changed: "전략 규칙은 바꾸지 않았다. 체결 관측 9,143건을 분류하고 진입 시점 특성 22개를 패키지·종목 안에서 정규화했다.",
    finding: "통합 기준에서 가장 강한 미사용 특성은 vamp_bbo다. 손실 중앙값과 이익 중앙값 차이는 +10.13%p이고 63개 중 60개 패키지의 방향이 같으며, 원시 신호 중복 제거 뒤 차이는 +7.05%p다. 이는 기술 근거일 뿐 아직 보편 보호 조건은 아니다.",
    decision: "통합 후보를 모든 패키지에 적용하지 않는다. MK02·MK05·MK07 안에서 같은 분석을 반복하고, 동결 에이전트가 종목군별 근거를 조정하게 한다.",
    next_step: "종목군별 근거를 완성하고 범위를 제한한 에이전트를 실행한다.",
  },
  "cluster-analysis-006": {
    changed: "같은 22개 특성 분석을 MK02·MK05·MK07 안에서 각각 다시 실행했으며, 외표본 비교 날짜는 열지 않았다.",
    finding: "종목군 분할 결과는 보편적인 통합 보호 조건과 모순된다. MK02와 MK07에는 경제적 방향이 반대인 엄격 후보가 있지만, MK05에는 사전 선언한 모든 기준을 통과한 특성이 없다.",
    decision: "첫 봉인 비교에는 제어기가 순위를 정한 MK02·MK07 후보를 쓰고, MK05 기준선은 적용 보류(ABSTAIN) 비교군으로 명시해 보존한다. 모든 종목군을 억지로 채우려고 기준을 낮추지 않는다.",
    next_step: "범위를 제한한 에이전트 해석을 받고 모든 근거 경로를 감사한 뒤, 비교 날짜를 열기 전에 패키지 해시를 동결한다.",
  },
  "agent-schema-007": {
    changed: "기존 에이전트 계약에 종목군별 근거, 필수 cluster_assessments 출력, 엄격한 JSON 스키마, 읽기 전용 샌드박스, 웹·도구 비활성화와 근거 경로 감사를 추가했다.",
    finding: "기존 단일 실행 에이전트는 이제 종목군 후보를 구분하고, 결정론적 제어기에 후보가 없으면 적용 보류(ABSTAIN)라고 답해야 한다.",
    decision: "에이전트는 근거 판독기로만 실행한다. 선택 기준을 무시하거나 코드를 고치거나 외표본을 열거나 규칙을 승격할 수 없다.",
    next_step: "원본·정규화 응답과 인용 감사를 저장한다.",
  },
  "agent-run-008": {
    changed: "동결된 Atlas2 근거 산출물 5개로 종목군 인식 에이전트를 한 번 실행하고 별도 Atlas2 에이전트 페이지를 공개했다.",
    finding: "에이전트는 통합·패키지별·중복 제거·종목군 근거를 독립적으로 조정해 결정론적 제어기와 같은 결론을 냈다. MK05 규칙을 지어내지 않았고 첫 사이클에서는 큐와 청산 변경을 제외했다.",
    decision: "제어기가 이미 고른 진입 전용 비교만 채택한다. 에이전트 해석은 어떤 규칙도 승격하지 않으며 비교 날짜에서 특성이나 q 선택을 다시 여는 근거가 될 수 없다.",
    next_step: "어떤 비교군도 평가하기 전에 특성·방향·q·패키지 해시·지표·비교 날짜를 동결한다.",
  },
  "guard-seal-009": {
    changed: "비교 블록을 열기 전에 63개 관측 모두의 변경 불가 기준선·종목군 보호 조건 패키지 파일을 만들었다. MK02와 MK07에는 진입 조건 하나를 더했고, MK05 24개에는 적용 보류로 표시한 동일 비교군을 넣었다.",
    finding: "불완전한 MK02 종목 하나를 양쪽 비교군에서 제외한 뒤 자료 범위 사전 점검을 통과했다. 모든 패키지는 완전히 갖춰진 종목이 50개 이상이며 기준선과 보호 조건의 범위가 같다.",
    decision: "2026-04-20~2026-04-24를 다른 곳에서 이미 노출된 고정 코호트의 다음 블록 비교로 취급하며, 독립 확인으로 부르지 않는다. 결과를 보고 특성·방향·q를 다시 고르지 않는다.",
    next_step: "계산 여유를 기다린 뒤 봉인 비교를 한 번만 열고, 부분 진행률은 최종 해석 없이 공개한다.",
  },
  "guard-oos-open-010": {
    changed: "봉인한 2026-04-20~2026-04-24 비교 블록을 한 번 열고 63개 패키지 관측의 저우선순위 순차 평가를 시작했다.",
    finding: "개봉 시점에는 패키지 결과가 하나도 없었으므로 해석하거나 재설계에 쓸 성과 피드백도 없었다.",
    decision: "진행률은 운영 상태로만 공개한다. 부분 성과를 보고 특성·연산자·q·패키지·청산·실행 규칙을 바꾸지 않는다.",
    next_step: "봉인 실행을 끝낸 뒤 사전 선언한 패키지 양수 개수, 쌍별 차이, 시도 유지율, 회피 손실, 포기 이익과 종목군별 결과를 계산한다.",
  },
  "later-oos-coverage-011": {
    changed: "봉인 비교 블록 이후의 날짜 디렉터리와 종목 파일명만 살폈고, 전략 출력이나 부분 비교 손익은 사용하지 않았다.",
    finding: "대상 코호트 종목이 하나라도 포함된 후속 5거래일 블록이 없어 현재 로컬 자료로 두 번째 미사용 확인 사이클을 실행할 수 없다.",
    decision: "결과를 본 뒤 2026-04-20~2026-04-24를 새 외표본처럼 재사용하지 않는다. 같은 날짜 재설계는 노출된 개발로만 표시하며, 새 완전 자료가 오기 전에는 승격할 수 없다.",
    next_step: "이미 연 고정 비교를 마치고 목표 결과를 있는 그대로 보고한다. 이 자료 범위 실패는 이후 확인 주장에 대한 관문으로 남긴다.",
  },
  "guard-runtime-interrupt-012": {
    changed: "저우선순위 평가기가 31/63 패키지 결과 뒤 SIGTERM(종료 코드 143)을 받았다. 같은 봉인 명령을 다시 시작하기 전에 실행 디렉터리를 감사했다.",
    finding: "중단은 원자적으로 저장되는 패키지 결과 사이에서 발생했다. 봉인 패키지는 바뀌지 않았고 삭제하거나 고칠 부분 패키지 산출물도 없었다.",
    decision: "부분 성과를 선택·재설계·매개변수 변경에 쓰지 않고 동일한 명세서와 비교를 재개한다.",
    next_step: "첫 미완료 MK05 적용 보류 패키지부터 이어서 63개 결과를 모두 끝낸다.",
  },
  "guard-runtime-duplicate-013": {
    changed: "재개 뒤 같은 봉인 출력 디렉터리를 대상으로 한 평가 프로세스 2개를 발견했다. 더 새로 시작한 통제 세션을 멈추고 앞서 실행 중이던 동일 프로세스를 유지했다.",
    finding: "두 프로세스 모두 같은 변경 불가 패키지를 사용했지만 비교군 동시 쓰기가 경합할 수 있었다. 멈춘 프로세스는 현재 패키지 결과를 아직 확정하지 않았고, 완료된 원자적 result.json 파일은 모두 읽을 수 있었다.",
    decision: "평가기는 정확히 하나만 유지하고 완료 뒤 전체 패키지·해시·대사 감사를 요구한다.",
    next_step: "선택·날짜·범위·청산·실행·코드 계약을 바꾸지 않고 남긴 프로세스를 계속한다.",
  },
  "tail-guard-screen-seal-014": {
    changed: "재현 가능한 전체 장부 꼬리 분위수 선별을 추가하고 두 번째 진입 전용 후보를 동결했다. MK02·MK05는 vamp_bbo가 q10 미만, MK07은 q20 미만이다.",
    finding: "첫 q50 사이클은 하위 꼬리 구조를 구분하기에 너무 거칠었다. 꼬리 선별은 개발 패키지 관측을 과반 목표 이상 만들지만, MK07은 중복된 단일 거래 관측 의존도가 높고 선별 문턱 자체도 인과적인 전일 문턱이 아니다.",
    decision: "첫 비교가 끝난 뒤에만 동결 조건을 prior_valid_day_per_symbol.v1로 재생한다. 같은 날짜의 2차 개발 비교로 취급하며 독립 외표본이나 실거래 수익 근거로 부르지 않는다.",
    next_step: "첫 사이클을 끝내고 바이트 단위로 같은 기준선 패키지를 재사용한 뒤, 동결한 꼬리 보호 조건만 평가하고 모든 실패를 남긴다.",
  },
  "tail-guard-open-015": {
    changed: "동결한 꼬리 보호 조건 후보 결과를 열고 별도의 저우선순위 순차 재생을 시작했다. 첫 사이클과 바이트 단위로 같은 기준선 비교군만 재사용했으며, 꼬리 비교군은 별도 출력 디렉터리와 공개 진행률 파일을 쓴다.",
    finding: "후보 패키지는 동결 뒤 바뀌지 않았지만 같은 시장 날짜와 첫 사이클의 부분 상태가 이미 노출됐다. 따라서 꼬리 재생이 성공해도 새로운 외표본이라고 할 수 없다.",
    decision: "진행률은 운영 목적으로만 쓴다. 부분 성과 때문에 63개 작업을 멈추거나 바꾸지 않고, 최종 개수에는 같은 날짜 개발이라는 표지를 붙인다.",
    next_step: "두 사이클을 모두 끝내고 기준선 동일성과 모든 손익 대사를 검증한 뒤 63행 통합 결과 페이지를 만든다.",
  },
  "first-cycle-final-016": {
    changed: "63개 엄격 q50·적용 보류 비교를 모두 끝내고, 동일 패키지나 음수 패키지 행을 버리지 않은 첫 사이클 전이·결과 자료를 만들었다.",
    finding: "엄격 q50 보호 조건은 합계 손실을 줄이고 패키지 38개의 순손익을 개선했지만, 비양수 패키지를 양수로 전환한 수는 0개다. 합계 차이 개선은 알고리즘 패키지(AlgorithmPackage) 양수 판정과 같은 결과가 아니다.",
    decision: "6/63을 목표 실패로 기록한다. 이 날짜 결과로 q50을 다시 맞추지 않고, 자체 결과를 열기 전에 따로 동결한 꼬리 후보만 계속한다.",
    next_step: "63개 패키지 꼬리 재생을 끝내고 바이트 단위로 같은 기준선과 비교해 동일한 수익성 규칙을 적용한다.",
  },
  "tail-cycle-final-017": {
    changed: "63개 q10·q20 꼬리 보호 조건 비교를 모두 끝내고 공통 기준선을 검증했으며, 두 사이클 63행 비교 자료를 만들었다.",
    finding: "꼬리 보호 조건은 합계 패키지 관측 순손익을 양수로 만들고 양수 개수를 10개 늘렸지만 16/63에 그쳤다. 기준선에서 양수였던 MK05 패키지 5개를 잃었고, 큰 손실 감소에도 MK02와 MK07의 양수 패키지는 늘지 않았다.",
    decision: "16/63을 외표본 성공이 아닌 같은 날짜 목표 실패로 남긴다. 후속 완전 블록이 없으므로 추가 최적화는 결과에 맞춘 개발 연구라고 명시해야 하며 승격 근거가 될 수 없다.",
    next_step: "완료된 꼬리 시도 장부로 종목군별 두 번째 조건과 청산 정책 후보를 진단한다. 표본 내 경계를 유지하고 MK02·MK07을 실질적으로 개선할 설계일 때만 평가한다.",
  },
  "secondary-guard-seal-018": {
    changed: "완료된 꼬리 비교군 시도에서 미사용 특성 하나를 더 선별하고 63개 관측 모두의 이중 진입 보호 조건 패키지를 동결했다. MK02는 원시 스프레드 q90 초과, MK05는 매도 잔량 q50 초과, MK07은 매도 잔량 q70 초과를 사용한다.",
    finding: "같이 열린 블록 안에서는 남은 꼬리 손실을 특히 MK02에서 잘 분리할 수 있다. 결과에 맞춘 뒤의 강도이므로 전이 근거가 아니다. 정확한 전일 재생은 전체 블록 순위 대용치와 다를 수 있고 대체 시도를 새로 만들 수도 있다.",
    decision: "정확한 인과 문턱 구현 재생은 표본 내 개발로만 실행한다. 꼬리 비교군을 쌍 기준선으로 유지하고, 선택에 비교 결과를 썼음을 명시한다.",
    next_step: "이중 보호 조건 63개를 모두 평가해 모든 실패를 보존하고, 정확 재생 개수를 낙관적인 선별 상한 57/63과 비교한다.",
  },
  "secondary-guard-open-019": {
    changed: "동결한 이중 보호 조건 결과 63개를 열고, 완료된 꼬리 비교군을 바이트 단위로 같은 쌍 기준선으로 삼아 정확한 전일 참조 재생을 시작했다.",
    finding: "이는 개발 적합이므로 소비 기록에는 같은 결과를 이용한 선택이 허용된다고 명시하고 독립 확인은 거짓으로 둔다. 인과 문턱 코드를 썼다는 이유만으로 정확 재생이 잘못 표기되는 일을 막는다.",
    decision: "조건을 더 바꾸거나 조기 중단하지 않고 63개 작업을 모두 끝낸다. 완료 전에는 진행 개수만 공개한다.",
    next_step: "정확 재생과 표본 내 순위 선별을 감사하고, 수치 목표가 개발 전용인지 근거 없음인지 판정한다.",
  },
  "exit-policy-diagnostic-020": {
    changed: "모형상 큐 체결부터 저장된 청산까지만 체결 9,143건의 가격 움직임을 다시 계산했다. 청산 뒤 표시용 120틱은 제외했고 다른 청산을 적합하거나 재생하지 않았다.",
    finding: "MK02와 MK07의 기술적 이익 반납 꼬리는 MK05보다 크다. 다만 반복 신호와 겹치는 패키지 행 때문에 이 개수는 독립 기회 수가 아니다. 거래 중 가격을 관측했다고 그 가격에 실행 가능한 청산이 입증되는 것도 아니다.",
    decision: "세 진입 보호 조건 사이클 모두에서 청산·비용·스냅숏 큐 실행은 바꾸지 않는다. 이 진단은 후보 설계 입력으로만 보존하며, 따로 동결한 재생 없이는 패키지 수익이나 승격 주장으로 바꾸지 않는다.",
    next_step: "깨끗한 종목군별 청산 실험에는 후속 완전 미사용 5일 블록이 필요하지만 현재 로컬 대상 종목 자료에는 없다.",
  },
  "secondary-zero-attempt-resume-021": {
    changed: "정확 보호 조건의 시도가 0회이고 빈 요약에 positive_dates가 없어 2차 재생이 59/63 패키지에서 멈췄다. 필드가 완전한 0회 시도 요약과 방어적 구형 기본값을 추가한 뒤 동일한 봉인 작업 목록을 재개했다.",
    finding: "수익성 계약에서 시도 0회는 유효한 비양수 결과지만, 비어 있는 평가기 요약과 비어 있지 않은 요약의 필드 구성이 달랐다. 이는 전략·문턱 실패가 아니라 결과 직렬화 호환성 버그였다.",
    decision: "빈 요약 스키마를 정규화하고 구형 자료용 대체 읽기를 유지한다. 조건·분위수·종목·날짜·청산·실행이나 확정된 58개 결과는 바꾸지 않는다.",
    next_step: "첫 미확정 작업부터 재개해 63개를 끝낸 뒤, 최종 개수를 공개하기 전에 전체 산출물 감사를 다시 실행한다.",
  },
  "secondary-cycle-final-022": {
    changed: "정확한 전일 참조 2차 보호 조건 63개를 모두 끝내고 0회 시도·음수 행을 보존했으며 전체 산출물 감사를 통과한 뒤 세 사이클 63행 결과 자료를 다시 만들었다.",
    finding: "정확 재생은 꼬리 양수 패키지를 잃지 않으면서 양수 개수를 16개에서 25개로 늘렸지만 과반 목표 32/63에는 못 미쳤다. 같은 결과에 맞춘 순위 선별 상한 57/63은 MK02·MK07에서 전이가 매우 약했고, MK05만 선별 개수 23/24와 일치했다. 양수 패키지 수는 늘었지만 합계 순손익은 조금 줄어, 개수 최적화와 전체 패키지 관측 순손익이 다른 목표임을 보였다.",
    decision: "25/63을 수치 목표 실패이자 표본 내 개발 적합으로만 기록한다. 조건을 승격하거나 재생을 외표본으로 바꾸어 부르거나 실거래 수익을 주장하지 않는다. q50·꼬리·2차 조건·0회 시도 실패·청산 진단·모든 음수 전이를 공개 연구 흐름에 남긴다.",
    next_step: "독립적인 진입·청산 정책 확인 전에 새롭고 완전한 대상 종목 5일 블록을 확보한다. 현재 로컬 자료로는 만들 수 없다.",
  },
  "causal-threshold-screen-023": {
    changed: "실패한 5일 전체 블록 분위수 순위 대용치를 각 저장 시도의 기록된 종목별 전일 수치 문턱을 복원하는 선별로 바꿨다. 첫 직접 실행은 스크립트 진입점이 프로젝트 루트를 sys.path에 넣지 않아 ModuleNotFoundError로 즉시 실패했다. 그 진입점만 고치고 같은 입력을 다시 실행했다.",
    finding: "실제 기록된 전일 문턱을 쓰자 이전 MK02·MK07 선별을 무너뜨린 정규화 불일치가 사라졌다. 다만 이미 열린 시도 장부를 거르는 방식이므로 대체 시도와 전체 큐 일정은 정확 재생 전까지 알 수 없다.",
    decision: "이 선별은 MK02·MK07의 대체 조건을 하나씩 고르는 데만 쓴다. 성공한 MK05 2차 비교군은 바이트 단위로 그대로 보존하고, 패키지 수를 세기 전에 새로 동결한 63개 작업의 정확 재생을 요구한다.",
    next_step: "현재 2차 조건을 쌍 기준선으로 동결하고 MK02·MK07의 마지막 추가 조건 하나만 바꾼 뒤, 표본 내 경계를 명시해 전체 재시도 일정 재생을 연다.",
  },
  "causal-refinement-seal-024": {
    changed: "완료된 2차 비교군을 상대로 63개 쌍 작업을 동결했다. MK02와 MK07은 꼬리 패키지에서 시작해 2차 조건 하나만 바꾸고, MK05 24개 작업은 완료된 2차 패키지를 바이트 단위로 그대로 유지한다.",
    finding: "이 혼합 설계는 남은 개발 문제를 분리한다. MK05의 23/24 결과를 위험에 빠뜨리지 않고 이전 대용치가 실패한 곳에서 마지막 진입 조건 하나만 바꾼다. 수치 문턱 구현은 인과적이지만 조건 선택은 여전히 결과에 맞춰졌다.",
    decision: "재조정이나 조기 중단 없이 63개 작업을 모두 실행한다. 바이트 단위로 같은 완료된 2차 기준선과 MK05 동일 비교군만 재사용하고, MK02·MK07 대체 조건은 모두 정확 재생한다.",
    next_step: "정확 재생을 모두 끝낸 뒤 원시 장부에서 네 가지 양수 판정 조건을 다시 계산하고 서로 다른 시도 장부 해시 수를 따로 센다.",
  },
  "causal-refinement-final-025": {
    changed: "63개 작업의 정확한 재시도 일정 재생을 끝냈다. 전일 대체 조건은 MK02·MK07의 모든 패키지 관측을 양수로 바꿨고, 바이트 단위로 같은 MK05 비교군은 23/24를 유지했다. 유일한 비양수 행은 시도 1회·체결 0회의 MK05 패키지다.",
    finding: "실제 전일 문턱 선별은 전체 블록 순위 대용치보다 훨씬 잘 전이됐고, 전체 재생은 저장 장부 필터가 모형화할 수 없던 대체 시도 360회를 드러냈다. 양수 62개는 서로 다른 시도 장부 27개 위의 패키지 관측이며, 조건은 같은 결과에서 골랐다.",
    decision: "요청한 수치 목표는 표본 내 개발에서만 달성했다고 기록한다. 62개를 독립 알고리즘으로 부르거나 조건을 승격하거나, 새롭고 완전한 미사용 블록 없이 독립 외표본·실거래 수익을 주장하지 않는다.",
    next_step: "원시 장부 산출물 감사를 실행하고 네 사이클 결과와 전체 연구 흐름을 공개하며, 독립 확인은 거짓으로 유지한다.",
  },
  "causal-refinement-audit-026": {
    changed: "모든 봉인 파일, 패키지·결과 연결, 2차 기준선 재사용, 원시 parquet 산술, 정확 재시도 일정 코호트, 동일 비교군과 단일 조건 대체를 감사했다. pandas object dtype FutureWarning을 발견해 큐 순손익 요약과 코호트 산술에 명시적 수치 변환을 적용하고 집중 회귀 검사를 통과한 뒤, FutureWarning을 오류로 취급해 감사를 다시 실행했다.",
    finding: "62/63 개수는 페이지 계산이 아니라 봉인 패키지와 원시 장부가 뒷받침한다. 실행 경고는 현재 수치 차이가 없는 향후 dtype 변환 모호성 하나뿐이었고, 명시적 변환으로 재현성 위험을 없앴다.",
    decision: "감사된 62/63 개발 결과를 서로 다른 장부 27개라는 중복 제거 수치와 같은 결과 사용 경계 옆에 공개한다. 수치 개발 목표와 독립 검증은 분리해 둔다.",
    next_step: "공개 결과·연구 흐름 페이지를 다시 만들고 표시하며 원천 해시와 HTTP 제공을 확인한다. 독립 확인은 사용할 수 없다고 명시한 채 요청된 개발 목표만 완료한다.",
  },
  "four-cycle-publication-027": {
    changed: "결과 자료와 공개 페이지를 네 사이클 비교로 다시 만들고 연구 흐름에 전일 대체 진행률과 감사를 추가했다. 유일한 비양수 패키지를 포함한 63개 행을 모두 공개하고, 13열 장부를 가로로 읽기 쉽게 넓혔다.",
    finding: "공개 페이지는 수치 결과, 중복 제거 장부 수와 표본 내 경계를 한곳에 둔다. 전체 연구 지도는 성공한 끝점만 보여주지 않고 실패한 q50·꼬리·2차 대용치 불일치·0회 시도 실행 수정·인과 재설계·정확 재생·산출물 감사를 모두 보존한다.",
    decision: "요청한 개발 실험과 문서 산출물은 완료로 처리한다. 후속의 완전하고 미사용인 대상 종목 5일 블록이 없으므로 독립 확인과 승격은 거짓으로 유지한다.",
    next_step: "새 완전 5일 블록이 생기면 조건을 다시 고르지 않고 동결 조건을 별도 독립 확인 연구로 재생한다. 이 개발 기록은 수정하지 않는다.",
  },
  "independent-oos-preflight-028": {
    changed: "2026-04-24 선택 종료일보다 엄격히 뒤인 첫 KRX 5거래일을 63개 봉인 패키지 범위와 대조했다. 하루뿐인 부분 재생이나 호가 전용 재생은 거부하고 모든 성과 필드를 null로 저장했다.",
    finding: "동결한 대상 종목·이중 피드 실행 계약을 만족하는 미사용 5일 블록이 없다. 후속 이중 피드 겹침은 하루의 MK07 종목 10개뿐이고 MK02·MK05는 하나도 없어 봉인 코호트의 외표본 성과를 추정할 수 없다.",
    decision: "패키지를 열거나 점수화하지 않는다. 독립 외표본 성과는 0이 아니라 N/A로 기록하고 조건·청산·비용·실행 모형·범위·수익성 규칙을 동결 상태로 둔다.",
    next_step: "175개 대상 종목의 5일 전체에 대해 손실 없는 H0STCNT0 체결과 H0STASP0 10단계 호가 자료를 확보하고 표준 병합 스키마로 변환한다. 사전 점검을 다시 실행해 범위가 완전할 때만 봉인 패키지 63개를 연다.",
  },
  "independent-oos-publication-029": {
    changed: "별도 독립 외표본 자료 범위 페이지를 공개하고 Atlas2 결과·연구 흐름·포털 첫 화면에서 연결했다. 사용할 수 없는 성과 필드는 0으로 바꾸지 않고 N/A로 보이게 유지했다.",
    finding: "공개 페이지는 자료 준비 실패와 시장 성과 부진을 구분하고 누락 입력마다 정확한 분모를 보여준다. 브라우저 표시 내용과 공개 JSON은 로컬 사전 점검과 일치한다.",
    decision: "외표본 점수 없이 이 점검을 닫는다. 완전한 자료 계약을 통과하기 전까지 동결 코호트는 미개봉 상태이며, 이후 독립 실행 자격을 유지한다.",
    next_step: "누락된 5일 이중 피드 블록을 모으는 동안 동결 후보를 다시 맞추거나 바꾸지 않는다. 자료가 생기면 이 사전 점검부터 다시 실행한다.",
  },
};

const KEY_LABELS_KO = {
  older_cohort: "기존 코호트",
  target_cohort: "대상 코호트",
  target_packages_by_cluster: "종목군별 대상 패키지",
  displayed_trades: "표시 거래",
  reference_policy: "참조 정책",
  stored_net_replay: "저장 순손익 재생",
  positive_packages: "양수 패키지",
  non_positive_packages: "비양수 패키지",
  sum_queue_net_bps: "큐 순손익 합계(bp)",
  public_html_status: "공개 HTML 상태",
  public_json_status: "공개 JSON 상태",
  focused_tests: "집중 검사",
  old_default_contract_preserved: "기존 기본 계약 보존",
  custom_source_contract: "사용자 지정 원천 계약",
  adverse_b_loss: "불리한 B형 손실",
  other_loss: "그 밖의 손실",
  raw_signal_keys: "원시 신호 키",
  unanimous_loss_signals: "전부 손실인 신호",
  unanimous_profit_signals: "전부 이익인 신호",
  mixed_outcome_signals_excluded: "제외한 혼합 결과 신호",
  strict_candidate: "엄격 후보",
  strict_candidates: "엄격 후보",
  reasoning_effort: "추론 강도",
  evidence_bytes: "근거 용량(바이트)",
  cluster_candidate_counts: "종목군별 후보 수",
  elapsed_seconds: "실행 시간(초)",
  total_tokens: "전체 토큰",
  unique_citations: "서로 다른 인용",
  invalid_citations: "잘못된 인용",
  citation_corrections: "인용 정정",
  cluster_decisions: "종목군별 결정",
  cluster_rule_variants: "종목군별 규칙 유형 수",
  fallback_variants: "대체 경로 유형 수",
  loss_rows_reaching_50bps_before_stored_exit: "저장 청산 전 +50bp에 도달한 손실 행",
  loss_mfe_p90_bps: "손실 행 최대 유리폭(MFE) 90분위(bp)",
  comparison_dates: "비교 날짜",
  source_to_sealed_symbols: "원천 종목 → 봉인 종목",
  oos_opened: "외표본 개봉 여부",
  exit_changed: "청산 변경 여부",
  execution_changed: "실행 변경 여부",
  opened_at: "개봉 시각",
  initial_progress: "시작 진행률",
  execution_command: "실행 명령",
  selection_on_results_allowed: "결과를 이용한 선택 허용",
  independent_confirmation_claim_allowed: "독립 확인 주장 허용",
  dates_after_20260424: "2026-04-24 이후 날짜",
  files_on_20260427: "2026-04-27 파일 수",
  target_symbol_overlap: "대상 종목 겹침",
  complete_later_five_day_blocks: "후속 완전 5일 블록",
  completed_results_preserved: "보존된 완료 결과",
  partial_result_directories: "부분 결과 디렉터리",
  sealed_package_hash_errors: "봉인 패키지 해시 오류",
  summary_exists: "요약 존재 여부",
  selection_or_code_change: "선택·코드 변경",
  resume_policy: "재개 정책",
  progress_at_detection: "발견 시 진행률",
  retained_process_command: "유지한 프로세스 명령",
  stopped_process_command: "중단한 프로세스 명령",
  temporary_or_partial_paths: "임시·부분 경로",
  sealed_manifest_changed: "봉인 명세 변경",
  development_end: "개발 근거 종료일",
  development_normalization: "개발 정규화",
  development_package_positive: "개발 양수 패키지",
  robust_support: "강건 지지 패키지",
  aggregate_development_net_bps: "개발 순손익 합계(bp)",
  selected_distinct_filled_signals: "선택된 서로 다른 체결 신호",
  duplicate_filled_signal_rows: "중복 체결 신호 행",
  sealed_tasks: "봉인 작업",
  candidate_results_opened: "후보 결과 개봉 여부",
  shared_market_dates_already_opened: "공통 시장 날짜의 기존 개봉 여부",
  researcher_contamination_can_be_excluded: "연구자 오염 배제 가능 여부",
  baseline_hash_matches: "기준선 해시 일치",
  predicates: "조건식",
  first_cycle_partial_state_was_visible_before_open: "개봉 전 첫 사이클 부분 상태 노출",
  baseline_positive: "기준선 양수",
  guard_positive: "보호 조건 양수",
  nonpositive_to_positive: "비양수 → 양수",
  positive_to_nonpositive: "양수 → 비양수",
  cluster_positive: "종목군별 양수",
  sum_queue_net_delta_bps: "큐 순손익 차이(bp)",
  attempt_retention: "시도 유지율",
  packages_improved_net: "순손익 개선 패키지",
  packages_worsened_net: "순손익 악화 패키지",
  packages_unchanged_net: "순손익 동일 패키지",
  avoided_loss_bps: "회피 손실(bp)",
  sacrificed_profit_bps: "포기 이익(bp)",
  added_replacement_profit_bps: "추가·대체 시도의 이익(bp)",
  added_replacement_loss_bps: "추가·대체 시도의 손실(bp)",
  sealed_hash_errors: "봉인 해시 오류",
  result_files: "결과 파일",
  baseline_hash_and_metric_match: "기준선 해시·지표 일치",
  tail_positive: "꼬리 조건 양수",
  net_positive_change: "양수 개수 순변화",
  tail_sum_queue_net_bps: "꼬리 조건 큐 순손익 합계(bp)",
  target_achieved: "목표 달성 여부",
  selection_dates: "선택 날짜",
  selection_uses_same_arm_outcomes: "같은 비교군 결과 사용",
  normalization: "정규화 방식",
  screen_positive_packages: "선별상 양수 패키지",
  screen_aggregate_net_bps: "선별상 순손익 합계(bp)",
  existing_cluster_entry_features_excluded: "기존 종목군 진입 특성 제외",
  paired_baseline: "쌍 기준선",
  baseline_source_arm: "기준선 원천 비교군",
  tail_baseline_byte_match: "꼬리 기준선 바이트 일치",
  oracle_exit_used: "미래 최적 청산 사용",
  hypothetical_exit_pnl_computed: "가상 청산 손익 계산",
  zero_attempt_packages: "시도 0회 패키지",
  zero_fill_packages: "체결 0회 패키지",
  screen_to_exact_positive: "선별 → 정확 재생 양수",
  screen_recreates_attempt_schedule: "선별의 시도 일정 재현 여부",
  reference_feature_requests: "참조 특성 요청",
  reference_feature_resolved: "해결된 참조 특성",
  reference_feature_unresolved: "미해결 참조 특성",
  screen_sum_queue_net_bps: "선별상 큐 순손익 합계(bp)",
  initial_failure: "첫 실행 실패",
  selected: "선택 조건",
  single_predicate_replacements: "단일 조건 대체",
  mk05_identity_tasks: "MK05 동일 작업",
  selection_on_comparison_results_allowed: "비교 결과를 이용한 선택 허용",
  promotion_claim_allowed: "승격 주장 허용",
  development_numeric_target_achieved: "개발 수치 목표 달성",
  independent_target_achieved: "독립 목표 달성",
  unique_attempt_ledgers: "서로 다른 시도 장부",
  removed_attempts: "제거된 시도",
  added_replacement_attempts: "추가·대체 시도",
  mean_queue_net_bps_per_attempt: "시도당 평균 큐 순손익(bp)",
  manifest_unique_tasks: "명세서의 고유 작업",
  raw_ledger_summary_matches: "원시 장부·요약 일치",
  tradeoff_reconciliations: "손익 대사",
  future_warning_as_error_audit: "FutureWarning 오류 처리 감사",
  independent_confirmation_allowed: "독립 확인 허용",
  promotion_allowed: "승격 허용",
  public_http_200: "공개 HTTP 200 확인",
  browser_dom: "브라우저 표시 내용",
  screenshots: "화면 캡처",
  javascript_syntax: "자바스크립트 문법",
  python_compile: "파이썬 컴파일",
  git_diff_check: "Git 변경 검사",
  expected_dates: "예정 날짜",
  required_unique_symbols: "필요한 서로 다른 종목",
  required_symbol_date_cells: "필요한 종목·날짜 칸",
  complete_dates: "완전한 날짜",
  converted_target_symbol_date_cells: "변환된 대상 종목·날짜 칸",
  raw_dual_feed_target_symbol_date_cells: "원시 이중 피드 대상 종목·날짜 칸",
  fully_covered_package_observations: "완전 범위 패키지 관측",
  package_observations_with_any_raw_overlap: "원시 자료와 조금이라도 겹친 패키지 관측",
  collector_failures: "수집기 실패",
  performance_status: "성과 상태",
};

const KEY_TOKEN_KO = {
  added: "추가", aggregate: "합계", algorithms: "알고리즘", arm: "비교군", artifacts: "산출물",
  artifact: "산출물", attempt: "시도", attempts: "시도", audit: "감사", baseline: "기준선",
  bytes: "바이트", candidate: "후보", checks: "검사", cluster: "종목군", completed: "완료",
  complete: "완전", contract: "계약", counts: "개수", dates: "날짜", date: "날짜",
  development: "개발", diagnostic: "진단", distinct: "서로 다른", duplicate: "중복", errors: "오류",
  exact: "정확", existing: "기존", expected: "예정", failed: "실패", failure: "실패",
  failures: "실패", feature: "특성", features: "특성", files: "파일", fill: "체결", filled: "체결",
  fills: "체결", guard: "보호 조건", hash: "해시", hashes: "해시", identity: "동일",
  independent: "독립", loss: "손실", manifest: "명세서", matches: "일치", metric: "지표",
  negative: "음수", net: "순손익", numeric: "수치", opened: "개봉", overall: "전체",
  package: "패키지", packages: "패키지", performance: "성과", positive: "양수", profit: "이익",
  progress: "진행률", public: "공개", raw: "원시", reference: "참조", replacement: "대체",
  required: "필요", result: "결과", results: "결과", retained: "유지", replay: "재생",
  screen: "선별", sealed: "봉인", selection: "선택", signals: "신호", source: "원천",
  status: "상태", summary: "요약", symbol: "종목", symbols: "종목", target: "대상",
  tasks: "작업", total: "전체", trade: "거래", trades: "거래", unique: "서로 다른",
  unresolved: "미해결", updated: "업데이트", warning: "경고", window: "구간", windows: "구간",
  zero: "0회", policy: "정책", ratio: "비율", rate: "비율", count: "개수", row: "행", rows: "행",
  page: "페이지", script: "스크립트", collector: "수집기", converted: "변환", dual: "이중 피드",
  feed: "", overlap: "겹침", path: "경로", paths: "경로", model: "모델", effort: "강도",
  citations: "인용", journey: "연구 흐름", preflight: "사전 점검", screenshots: "화면 캡처",
  combined: "통합", sequence: "변화", secondary: "2차", tail: "꼬리", initial: "첫", selected: "선택",
  rule: "규칙", variants: "유형", fallback: "대체 경로", reaching: "도달", before: "이전",
  stored: "저장", exit: "청산", mfe: "최대 유리폭(MFE)", p90: "90분위",
};

const VALUE_KO = {
  exact: "정확히 일치",
  high: "높음",
  identical: "동일",
  PASS: "통과",
  UNPROFITABLE: "비수익",
  NOT_COMPUTED: "미산출",
  COVERAGE_FAILED_NOT_RUN: "자료 범위 부족 · 미실행",
  "four files required together": "네 파일이 함께 필요",
  "existing result.json files are reused; only pending tasks are evaluated": "기존 result.json은 재사용하고 미완료 작업만 평가",
  "within-package and symbol full-ledger percentile-rank proxy": "패키지·종목 내부 전체 장부 분위수 순위 대용치",
  "within-tail-package and symbol full-block percentile-rank proxy": "꼬리 패키지·종목 내부 전체 블록 분위수 순위 대용치",
  "cluster_guard from tail cycle": "꼬리 사이클의 종목군 보호 조건",
  "completed secondary cluster_guard arm": "완료된 2차 종목군 보호 조건 비교군",
  "ABSTAIN; retain frozen baseline": "적용 보류(ABSTAIN); 동결 기준선 유지",
  "76 to 75 because one symbol lacks complete five-date coverage": "5일 자료가 완전하지 않은 종목 하나를 제외해 76 → 75",
  "40 quote files and zero trade files": "호가 파일 40개, 체결 파일 0개",
  "80 registrations requested versus stated typical limit about 40": "등록 80개를 요청했으나 명시된 일반 한도는 약 40개",
  "6/6 page, JS, JSON, journey page, journey JS, and journey JSON": "페이지·JS·JSON·연구 흐름 페이지·연구 흐름 JS·연구 흐름 JSON 6/6 확인",
  "8/8 checked result, journey, JSON, JS, audit, and progress URLs": "결과·연구 흐름·JSON·JS·감사·진행률 URL 8/8 확인",
  "PRIOR-DAY REPLACEMENT IN-SAMPLE": "표본 내 전일 문턱 대체",
};

function statusKo(value) {
  return STATUS_KO[value] || String(value ?? "-");
}

function keyLabelKo(key) {
  if (KEY_LABELS_KO[key]) return KEY_LABELS_KO[key];
  return String(key).split("_").map((token) => KEY_TOKEN_KO[token] ?? token).filter(Boolean).join(" ");
}

function valueKo(value) {
  const raw = String(value ?? "");
  if (VALUE_KO[raw]) return VALUE_KO[raw];
  if (/^\d+ passed$/.test(raw)) return `${raw.split(" ")[0]}개 통과`;
  if (/^[a-f0-9]{32,}$/.test(raw) || raw.endsWith(".json") || raw.includes("--output-dir")) return raw;
  return raw
    .replace(/^at least /, "최소 ")
    .replace(/^USE /, "사용: ")
    .replace(/^KEEP /, "유지: ")
    .replace(/^original baseline /, "원래 기준선 ")
    .replaceAll("recorded prior-day", "기록된 전일")
    .replaceAll("prior-day", "전일")
    .replaceAll(" identity", " (동일)")
    .replaceAll(" to ", " → ");
}

function localizedEvidence(value) {
  if (value === null) return "없음";
  if (typeof value === "boolean") return value ? "예" : "아니요";
  if (Array.isArray(value)) return value.map(localizedEvidence);
  if (typeof value === "object") {
    return Object.fromEntries(Object.entries(value).map(([key, item]) => [keyLabelKo(key), localizedEvidence(item)]));
  }
  if (typeof value === "string") return valueKo(value);
  return value;
}

function evidenceText(value) {
  const localized = localizedEvidence(value);
  return typeof localized === "object" ? JSON.stringify(localized) : String(localized);
}

function esc(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function evidenceRows(value) {
  return Object.entries(value || {}).map(([key, item]) =>
    `<span><b>${esc(keyLabelKo(key))}</b> ${esc(evidenceText(item))}</span>`
  ).join("");
}

function renderProgress(selector, progress, plannedDates, label, boundary) {
  document.querySelector(selector).innerHTML = progress ? `
    <header><div><span>${esc(label)} · ${esc(statusKo(progress.status))}</span><h3>${esc(plannedDates.join(" · "))}</h3></div><strong>${integer.format(progress.completed_algorithms)} / ${integer.format(progress.total_algorithms)}</strong></header>
    <p>${progress.partial_results_are_not_final ? `부분 결과는 운영 진행률뿐입니다. ${esc(boundary)}` : `평가가 완료되었습니다. ${esc(boundary)}`}</p>
    <div class="context-flow">
      ${Object.entries(progress.by_cluster || {}).map(([key, row]) => `<span><b>${esc(key)}</b>${integer.format(row.completed_algorithms)} / ${integer.format(row.total_algorithms)}</span>`).join("")}
      <span><b>업데이트</b>${esc(progress.updated_at || "-")}</span>
    </div>` : `<p>봉인 비교는 아직 열리지 않았습니다.</p>`;
}

function refreshOne(url, selector, plannedDates, label, boundary) {
  fetch(url, {cache: "no-store"})
    .then((response) => {
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      return response.json();
    })
    .then((progress) => renderProgress(selector, progress, plannedDates, label, boundary))
    .catch(() => {});
}

function refreshProgress(plannedDates) {
  refreshOne(PROGRESS_URL, "#liveProgress", plannedDates, "첫 사이클", "완료 전 양수 수나 손익을 최종 판정하지 않습니다.");
  refreshOne(TAIL_PROGRESS_URL, "#tailProgress", plannedDates, "꼬리 분위수 사이클", "같은 날짜의 2차 개발 비교이며 독립 확인으로 승격하지 않습니다.");
  refreshOne(SECONDARY_PROGRESS_URL, "#secondaryProgress", plannedDates, "표본 내 2차 조건", "같은 결과로 조건을 골랐으므로 구현 재생일 뿐 외표본이나 승격 근거가 아닙니다.");
  refreshOne(CAUSAL_PROGRESS_URL, "#causalProgress", plannedDates, "표본 내 전일 문턱 대체", "실제 전일 문턱과 전체 재시도 일정을 썼지만 조건 선택은 같은 결과에 맞췄으므로 독립 외표본이 아닙니다.");
}

function render(data) {
  const target = data.target;
  const scope = data.scope;
  document.querySelector("#journeyLead").textContent = data.objective.replace("AlgorithmPackage", "알고리즘 패키지(AlgorithmPackage)");
  document.querySelector("#studyContext").innerHTML = `
    <header><div><span>기준 코호트</span><h3>${esc(target.clusters.join(" · "))}</h3></div><strong>${integer.format(target.latest_positive_package_observations)} / ${integer.format(target.package_observations)}</strong></header>
    <p>요청에는 ${esc(target.stated_baseline)} → ${esc(valueKo(target.stated_goal))}로 적혔지만 완료된 0개 양수 코호트는 ${integer.format(target.package_observations)}개입니다. 마지막 9개를 버리지 않고 ${esc(valueKo(target.majority_target))}을 대응 목표로 사용합니다.</p>
    <div class="context-flow">
      <span><b>시도</b>${integer.format(scope.attempts)}</span>
      <span><b>체결</b>${integer.format(scope.filled_trade_observations)}</span>
      <span><b>개발 근거</b>2026-04-17까지</span>
      <span><b>봉인 계획</b>${esc(data.protocol.planned_sealed_dates.join(" · "))}</span>
    </div>`;

  renderProgress("#liveProgress", data.live_progress, data.protocol.planned_sealed_dates, "첫 사이클", "완료 전 양수 수나 손익을 최종 판정하지 않습니다.");
  renderProgress("#tailProgress", data.tail_progress, data.protocol.planned_sealed_dates, "꼬리 분위수 사이클", "같은 날짜의 2차 개발 비교이며 독립 확인으로 승격하지 않습니다.");
  renderProgress("#secondaryProgress", data.secondary_progress, data.protocol.planned_sealed_dates, "표본 내 2차 조건", "같은 결과로 조건을 골랐으므로 구현 재생일 뿐 외표본이나 승격 근거가 아닙니다.");
  renderProgress("#causalProgress", data.causal_progress, data.protocol.planned_sealed_dates, "표본 내 전일 문턱 대체", "실제 전일 문턱과 전체 재시도 일정을 썼지만 조건 선택은 같은 결과에 맞췄으므로 독립 외표본이 아닙니다.");

  document.querySelector("#journeyList").innerHTML = data.events.map((row, index) => {
    const copy = EVENT_COPY_KO[row.event_id] || row;
    return `
    <article class="journey-card" id="${esc(row.event_id)}">
      <div class="step-no">${String(index + 1).padStart(2, "0")}</div>
      <div class="journey-body">
        <header><span>${esc(STAGE_KO[row.stage] || row.stage)} · ${esc(statusKo(row.status))}</span><h3>${esc(EVENT_TITLE_KO[row.event_id] || row.event_id)}</h3><code class="event-id">${esc(row.event_id)}</code></header>
        <div class="change-axis"><b>이번 단계의 고정·변경</b><p>${esc(copy.changed)}</p></div>
        <div class="step-content"><p class="finding">${esc(copy.finding)}</p><div class="metric-strip">${evidenceRows(row.evidence)}</div></div>
        <aside class="decision-box"><b>결정</b><p>${esc(copy.decision)}</p></aside>
        <aside class="next-step"><b>다음</b><span>${esc(copy.next_step)}</span></aside>
      </div>
    </article>`;
  }).join("");

  document.querySelector("#stageGrid").innerHTML = Object.entries(data.stages).map(([key, value]) =>
    `<article><strong>${esc(STAGE_KO[key] || keyLabelKo(key))}</strong><span>${esc(statusKo(value))}</span></article>`
  ).join("");
  document.querySelector("#linkGrid").innerHTML = data.links.map((row) =>
    `<a href="${esc(row.href)}"><strong>${esc(LINK_LABEL_KO[row.href] || row.label)}</strong><span>열기 →</span></a>`
  ).join("");
  document.querySelector("#sourceList").innerHTML = Object.entries(data.sources).map(([key, row]) => {
    const details = row.exists ? [
      `${integer.format(row.bytes || 0)}바이트`,
      row.kind === "directory" ? `파일 ${integer.format(row.files || 0)}개` : "",
      row.sha256 ? esc(row.sha256.slice(0, 12)) : "",
    ].filter(Boolean).join(" · ") : "아직 없음";
    return `<div><b>${esc(SOURCE_KO[key] || keyLabelKo(key))}</b><code>${esc(row.path)}</code><span>${details}</span></div>`;
  }).join("");
  const generated = new Intl.DateTimeFormat("ko-KR", {dateStyle: "medium", timeStyle: "medium", timeZone: "UTC"}).format(new Date(data.generated_at));
  document.querySelector("#generatedAt").textContent = `생성 시각 ${generated} (UTC)`;
}

fetch(DATA_URL, {cache: "no-store"})
  .then((response) => {
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return response.json();
  })
  .then((data) => {
    render(data);
    refreshProgress(data.protocol.planned_sealed_dates);
    window.setInterval(() => refreshProgress(data.protocol.planned_sealed_dates), 30000);
  })
  .catch((error) => {
    document.querySelector("#journeyLead").textContent = `연구 기록을 불러오지 못했습니다: ${error.message}`;
  });
