# 가설 생성·Grounding 심화 설계 조사

기준일: 2026-08-30
범위: 공개 GitHub 구현 25개와 1차 논문 25개. 이 문서는 `framework/`의
`Evidence → Hypothesis → Grounding → executable specification → V9 replay` 경로만
다룬다. 수익성 주장이 아니다.

## 결론

가장 큰 개선은 모델을 더 많이 토론시키는 것이 아니다. **가설을 먼저 자유 문장으로
만든 뒤 Grounding하는 구조를, 작은 실행 프로그램을 먼저 조립하고 모델이 설명·반증
하도록 바꾸는 것**이다.

```text
현재
Evidence → 자유 가설 → catalog grounding → executable

권장
Evidence + 실행 상태 → 후보 MechanismGraph 조립 →
LLM 설명/반증 → catalog binding → executable → V9 replay
```

`MechanismGraph`는 새 전략 언어가 아니다. 현재의 feature catalog, temporal relation,
V9 BID1/ASK1 실행, `HOLD_THROUGH`/`CANCEL_WHEN_ENTRY_SIGNAL_FALSE`를 한 객체에
묶어 뜻이 중간에 사라지지 않게 하는 계약이다.

## 지금 구조에서 확인된 병목

1. Hypothesis는 실행 상태를 설명할 수 있어도, Grounding과 executable 계약까지
   `pending` 주문의 유지·취소 의미를 항상 전달하지 못한다.
2. 현재 lens는 한 증거 또는 좁은 증거쌍 중심이다. 실제 메커니즘의 최소 단위인
   `사전 상태 + 트리거 + pending 정책`을 하나의 고정 묶음으로 다루기 어렵다.
3. loss ledger의 `PERSISTENT_ADVERSE`/`NET_RECOVERY`는 유용한 다음 질문이지만,
   인과적으로 시점이 맞는 관측 Evidence와 같은 계약이 아니다.
4. 가설, grounding, 구현 사이의 의미 보존을 JSON 검증에 많이 의존한다. 그래프
   노드와 시간 가능성(결정/대기/체결)을 타입으로 고정하면 누락을 더 일찍 잡을 수 있다.

## 가져올 설계 5개

### 1. `MechanismGraph`를 정본 중간 계약으로 둔다

LangGraph의 상태 그래프, DSPy의 선언형 모듈, Pydantic AI의 구조화 출력에서 가져올
부분이다. 가설 문장과 구현 코드를 직접 비교하지 말고, 둘 다 같은 그래프를 읽게 한다.

```text
Observable(feature_id, observed_at)
  └─ Relation(before/within/persistence, clock)
       └─ State(decision | pending | filled)
            └─ Action(place_bid1 | cancel_if_signal_false | hold)
                 └─ Prediction(expected_path, V9 horizon)
```

각 노드는 `evidence_ids`, `available_at`, `catalog_binding`, `source_run_id`를 가진다.
`Prediction`은 미래 label을 읽을 수 있지만 `State`와 `Action`은 그 시점 이전
데이터만 참조한다. 이 한 규칙으로 causal boundary를 코드 수준에서 검사할 수 있다.

### 2. LLM은 후보를 발명하는 사람이 아니라 제한된 그래프의 탐색·설명자다

ReAct, Toolformer, Gorilla, ReWOO의 공통점은 생각과 도구 호출을 분리하거나
연결한다는 점이다. 여기서는 다음처럼 더 좁게 쓴다.

1. 결정 시점에 읽을 수 있는 catalog predicate를 열거한다.
2. 정해진 문법으로 `context → trigger → lifecycle` 후보만 조립한다.
3. Agent는 가격 경로·반례 도구를 호출해 후보를 좁히고, 근거와 반증 조건을 쓴다.
4. Grounding은 새 feature를 찾지 않고 graph node를 catalog ID에 결속한다.

이렇게 하면 "잘 쓴 문장인데 실행 때 context가 사라짐"이 구조적으로 줄어든다.

### 3. pending 주문을 1급 상태로 둔다

Voyager, SWE-agent, OSWorld는 긴 작업에서 환경 상태와 행동의 연결이 핵심임을
보여 준다. 매수 신호 시점만 기록하면 충분하지 않다.

```text
DECISION: 신호가 참이면 BID1 주문
PENDING: 신호가 아직 참인가? 거짓이면 CANCEL
FILLED: V9 exit 계약 적용
CLOSED: 결과와 반증 원장을 기록
```

`PERSISTENT_ADVERSE`와 `NET_RECOVERY`는 이 상태기계의 반례 샘플로만 쓴다.
"체결 뒤 나빴으니 대기 중 취소했어야 했다"를 입력으로 만들면 미래를 본다. 대신
"pending 중 신호가 거짓이 된 즉시 취소"처럼 당시 관측 가능한 정책만 허용한다.

### 4. 반성문 대신 반례 실행을 쓴다

Reflexion/Self-Refine의 자기 피드백은 문장을 매끄럽게 만들지만, 수익 근거가 되지
않는다. 현재 프레임워크에는 다음처럼 결정적 반례 실행이 더 맞다.

* 같은 graph에서 context를 제거한 mutant
* trigger 순서를 뒤집은 mutant
* `HOLD_THROUGH`와 `CANCEL_WHEN_ENTRY_SIGNAL_FALSE`를 바꾼 mutant
* evidence 날짜/종목 하나를 뺀 leave-one-block mutant

모든 mutant는 Discovery 안에서만 비교하고, 선택된 원본과 mutant를 함께 동결한다.
Validation/OOS에서는 하나도 고치지 않는다.

### 5. Agent 품질은 수익률이 아니라 계약 보존률로 측정한다

AgentBench, GAIA, WebArena, OSWorld의 핵심 교훈은 "답변 품질"보다 환경 안에서
재현 가능한 성공 조건을 측정하라는 것이다. 이 프레임워크에는 아래 다섯 지표면
충분하다.

| 지표 | 뜻 | 좋은 방향 |
|---|---|---|
| `valid_graph_rate` | 생성 graph가 타입·시간 규칙을 통과한 비율 | 높음 |
| `causal_input_coverage` | Action 노드가 과거/현재 입력만 쓰는 비율 | 100% |
| `grounding_preservation_rate` | graph node가 catalog binding 뒤에도 남은 비율 | 100% |
| `compile_fidelity_rate` | 구현 AST가 graph의 상태·relation·정책을 보존한 비율 | 100% |
| `independent_replay_yield` | 동결 후보 중 새 날짜 replay까지 간 비율 | 참고만 |

마지막 지표는 수익률이 아니다. 어떤 단계에서 후보가 사라지는지 보는 운영 지표다.

## `framework/`에 넣을 구체적 변경

### A. `MechanismGraph`와 정적 검사기 — 가장 먼저

새 파일 하나로 시작한다: `framework/mechanism_graph.py`.

* 노드: `Observable`, `Relation`, `ExecutionState`, `Action`, `Prediction`
* Action enum: 기존 `HOLD_THROUGH`, `CANCEL_WHEN_ENTRY_SIGNAL_FALSE`만 허용
* 각 Observable의 `available_at`은 `DECISION` 또는 `PENDING`만 허용
* `FILLED`/`CLOSED` 데이터는 prediction 평가·loss 분류만 허용하고 entry action에는 금지
* graph hash와 schema version을 Hypothesis, Grounding, executable 산출물에 기록

이것은 새 feature, 새 진입/청산 규칙, 새 최적화가 아니다. 기존 뜻을 잃지 않게
전달하는 배선이다.

### B. Hypothesis/grounding을 graph 입출력으로 바꾼다

`framework/hypothesis.py`는 자유 텍스트와 함께 제한된 `MechanismGraph` 초안을
출력한다. `framework/grounding.py`는 graph를 받아 feature catalog ID와 relation
구현에 결속한다. grounding은 graph에 노드를 추가하거나 action을 바꿀 수 없다.

필수 불변식:

```text
hypothesis graph hash == grounded graph hash
  (catalog_binding, evidence_refs만 채워지는 변경은 허용)
grounded graph hash == executable graph hash
  (compiler가 추가한 코드 위치 메타데이터만 허용)
```

### C. lens를 `ExecutionBundle`로 한 단계만 확장한다

`framework/modules/mechanism_lenses.py`에서 임의 feature 조합을 풀지 않는다.
다음 세 슬롯만 가진 한정 bundle을 만든다.

```text
context:    결정 전 observable 1개
trigger:    결정 시점 observable/temporal relation 1개
lifecycle:  HOLD_THROUGH | CANCEL_WHEN_ENTRY_SIGNAL_FALSE
```

각 슬롯은 usable Evidence에서만 고르고, Evidence ID와 시간 순서를 고정한다.
Agent는 슬롯을 삭제·축소할 수 있지만 새 슬롯이나 새 feature를 넣지 못한다.

### D. Evidence에 실행시점 provenance를 붙인다

`execution_path_profile.py`(2026-09-02 삭제, `git show ae16a9f^:framework/modules/execution_path_profile.py`)의 상태 데이터를 Evidence 생성에 연결한다. 다만 결과를
entry 근거로 바꾸지 않는다.

| 필드 | 사용 가능한 시점 | 허용 용도 |
|---|---|---|
| `entry_signal_active_at_fill` | 체결 뒤 | loss 분류·반례 |
| `entry_signal_persisted_until_fill` | 체결 뒤 | loss 분류·반례 |
| `signal_is_active_now` | 결정·pending | entry/cancel action |
| `state_changed_at` | 현재까지 | temporal relation |

이 구분을 Evidence schema에 넣으면 Agent prompt가 아니라 validator가 미래 참조를
막는다.

### E. loss ledger를 `RefutationRecord`로 분리한다

loss ledger는 메커니즘을 증명하지 않는다. 유사 graph를 다시 만들 때 피해야 할
반례를 제공한다.

```text
RefutationRecord
  graph_hash, state, observable snapshots available then,
  failure_class, replay_block, original outcome (display-only)
```

검색은 observable와 state로 하고, 순손익이나 미래 가격을 retrieval score에 넣지
않는다. 새 graph가 같은 반례를 피하려면 반드시 현재 시점 predicate 또는 lifecycle
정책의 차이를 명시해야 한다.

## 하지 않을 것

1. `min_effect_strength`, 날짜/종목 합의 문턱을 전역으로 낮추지 않는다. 현재처럼
   usable Evidence가 비는 경우에는 잡음을 더 통과시키기 쉽다.
2. 여러 Agent의 자유 토론·투표를 넣지 않는다. Co-Scientist식 역할 분리는 크고
   비싼 과학 워크플로에 유용하지만, 여기서는 graph validator와 반례 실행이 더 직접적이다.
3. loss ledger의 미래 결과를 feature 선택, lifecycle 선택, prompt ranking에 넣지 않는다.
4. AI Scientist식 자동 논문 작성·코드 변이를 수익 후보 생성기로 쓰지 않는다.
5. V9 비용·BID1/ASK1 큐 모델을 Agent가 바꾸게 하지 않는다.

## 우선순위와 예상 산출물

| 순서 | 작업 | 산출물 | 범위 |
|---|---|---|---|
| 1 | MechanismGraph + 시간 검사 | JSON schema, hash, 단위 테스트 | 의미 보존 |
| 2 | Hypothesis/grounding graph 전달 | graph가 보존된 artifact | 배선 |
| 3 | ExecutionBundle lens | 고정 3-slot candidate | 가설 표현력 |
| 4 | 실행 상태 Evidence provenance | decision/pending/fill 구분 표 | causal boundary |
| 5 | RefutationRecord + mutant replay | 반례 원장과 Discovery 비교 | 반복 학습 |

1~2번이 완료되어야 3번이 안전하다. 그 전의 lens 완화는 context·trigger·실행 정책의
관계가 다시 사라질 위험이 있다.

## 조사한 GitHub 구현 25개

| # | 구현 | 가져올 한 가지 | 이 프레임워크 적용 |
|---:|---|---|---|
| 1 | [LangGraph](https://github.com/langchain-ai/langgraph) | 명시적 상태 그래프 | MechanismGraph 상태 전이 |
| 2 | [AutoGen](https://github.com/microsoft/autogen) | 도구·역할 분리 | 도구 호출 경로를 artifact화 |
| 3 | [Microsoft Agent Framework](https://github.com/microsoft/agent-framework) | 워크플로 orchestration | 단계별 typed hand-off |
| 4 | [Semantic Kernel](https://github.com/microsoft/semantic-kernel) | function/plugin 계약 | price-path/loss 도구 계약 |
| 5 | [CrewAI](https://github.com/crewAIInc/crewAI) | 역할 분담 | 자유 토론은 채택하지 않음 |
| 6 | [smolagents](https://github.com/huggingface/smolagents) | 작은 code-first 도구 | 작고 결정적 도구 우선 |
| 7 | [OpenAI Agents SDK](https://github.com/openai/openai-agents-python) | handoff와 trace | tool provenance trace |
| 8 | [Google ADK](https://github.com/google/adk-python) | agent/workflow 구분 | workflow는 결정적으로 유지 |
| 9 | [Pydantic AI](https://github.com/pydantic/pydantic-ai) | typed output | graph schema 검증 |
| 10 | [Agno](https://github.com/agno-agi/agno) | memory/tool 조합 | memory는 RefutationRecord로 한정 |
| 11 | [Haystack](https://github.com/deepset-ai/haystack) | pipeline component | Evidence producer 분리 |
| 12 | [AgentScope](https://github.com/agentscope-ai/agentscope) | traceable agent runtime | run-level 재현성 |
| 13 | [CAMEL](https://github.com/camel-ai/camel) | role-play agents | 역할 대화는 미채택 |
| 14 | [ChatDev](https://github.com/OpenBMB/ChatDev) | stage artifact | Hypothesis/Grounding hand-off |
| 15 | [MetaGPT](https://github.com/geekan/MetaGPT) | SOP 기반 산출물 | 단계 계약은 채택 |
| 16 | [OpenHands](https://github.com/All-Hands-AI/OpenHands) | action trace | compiler/replay trace |
| 17 | [SWE-agent](https://github.com/princeton-nlp/SWE-agent) | action interface | executable action ABI |
| 18 | [DSPy](https://github.com/stanfordnlp/dspy) | 선언형 LM 모듈 | prompt보다 contract 중심 |
| 19 | [PaperQA](https://github.com/Future-House/paper-qa) | 인용 provenance | evidence reference 고정 |
| 20 | [AI Scientist](https://github.com/SakanaAI/AI-Scientist) | 실험 artifact loop | 자동 변이/논문 작성은 미채택 |
| 21 | [ChemCrow](https://github.com/ur-whitelab/chemcrow-public) | domain tool 제한 | 허용 도구 집합 고정 |
| 22 | [TaskWeaver](https://github.com/microsoft/TaskWeaver) | code planning | 실행 전 plan contract |
| 23 | [BrowserGym](https://github.com/ServiceNow/BrowserGym) | executable task env | replay 기반 평가 관점 |
| 24 | [WebArena](https://github.com/web-arena-x/webarena) | 재현 가능한 task state | block/date 고정 replay |
| 25 | [OSWorld](https://github.com/xlang-ai/OSWorld) | stateful end-to-end 평가 | compile-to-replay fidelity |

모든 저장소 URL은 2026-08-30에 HTTP 200으로 확인했다. 위 목록은 기능 도입
추천 순위가 아니라 설계 참고 목록이다.

## 조사한 논문 25편

| # | 논문 | 핵심 | 여기서의 제한된 사용 |
|---:|---|---|---|
| 1 | [ReAct](https://arxiv.org/abs/2210.03629) | 추론과 행동 교차 | 가격경로 도구 후 graph 축소 |
| 2 | [Toolformer](https://arxiv.org/abs/2302.04761) | 도구 사용 학습 | 도구 출력의 타입화 |
| 3 | [Gorilla](https://arxiv.org/abs/2305.15334) | API 호출 정밀성 | catalog function 호출 검증 |
| 4 | [Reflexion](https://arxiv.org/abs/2303.11366) | 언어 피드백 | 반성문 대신 RefutationRecord |
| 5 | [Self-Refine](https://arxiv.org/abs/2303.17651) | 반복 개선 | 의미 축소만 허용 |
| 6 | [Tree of Thoughts](https://arxiv.org/abs/2305.10601) | 후보 탐색 트리 | 작고 동결된 graph 탐색 |
| 7 | [Graph of Thoughts](https://arxiv.org/abs/2308.09687) | 의존 그래프 | MechanismGraph 직접 근거 |
| 8 | [ReWOO](https://arxiv.org/abs/2305.18323) | 계획/관측 분리 | tool plan을 먼저 고정 |
| 9 | [Plan-and-Solve](https://arxiv.org/abs/2305.04091) | 계획 뒤 실행 | graph → binding 순서 |
| 10 | [Voyager](https://arxiv.org/abs/2305.16291) | 상태·기술 축적 | lifecycle 상태기계 |
| 11 | [Generative Agents](https://arxiv.org/abs/2304.03442) | memory retrieval | 반례 기억만 제한 사용 |
| 12 | [MemGPT](https://arxiv.org/abs/2310.08560) | 계층 memory | artifact/summary 분리 |
| 13 | [DSPy](https://arxiv.org/abs/2310.03714) | 선언형 LM pipeline | contract-first 변환 |
| 14 | [AgentBench](https://arxiv.org/abs/2308.03688) | 환경별 agent 평가 | 계약 보존률 측정 |
| 15 | [ToolLLM/ToolBench](https://arxiv.org/abs/2307.16789) | tool-use 평가 | 도구 성공과 주장 분리 |
| 16 | [GAIA](https://arxiv.org/abs/2311.12983) | 실제 도구 과제 | end-to-end 성공 정의 |
| 17 | [WebArena](https://arxiv.org/abs/2307.13854) | 재현 웹 환경 | 재현 가능한 replay block |
| 18 | [OSWorld](https://arxiv.org/abs/2404.07972) | 실제 컴퓨터 평가 | 상태/행동 grounding 검사 |
| 19 | [Agent Laboratory](https://arxiv.org/abs/2501.04227) | 연구 보조 Agent | 역할보다 artifact 연결 |
| 20 | [The AI Scientist](https://arxiv.org/abs/2408.06292) | 아이디어→실험 loop | 실험 artifact만 참고 |
| 21 | [Co-Scientist](https://arxiv.org/abs/2502.18864) | 다중 연구 역할 | 자유 심사는 미채택 |
| 22 | [ChemCrow](https://arxiv.org/abs/2304.05376) | 과학 도구 묶음 | 허용된 domain tool |
| 23 | [AFlow](https://arxiv.org/abs/2410.10762) | workflow 자동 탐색 | workflow는 소규모만 탐색 |
| 24 | [ADAS](https://arxiv.org/abs/2408.08435) | agent system 설계 탐색 | meta-search는 미채택 |
| 25 | [SWE-agent](https://arxiv.org/abs/2405.15793) | Agent-Computer Interface | action ABI와 trace |

## 근거를 읽는 기준

ReAct는 reasoning/action을 교차해 외부 근거를 추가하는 방식을 제시한다.
AgentBench는 상호작용 환경의 장기 추론·결정·지시 이행 실패를 agent 병목으로
보고한다. OSWorld는 상태가 있는 실제 환경에서 grounding과 운영 지식이 약점임을
보인다. 이는 이 프로젝트에서 "프롬프트를 더 길게"보다 **상태, 도구, 계약을
검사 가능한 객체로 만드는 일**이 먼저라는 근거다.

과학 Agent 쪽에서는 ChemCrow와 Coscientist가 제한된 domain tool로 계획·실행을
연결하고, Co-Scientist는 역할 분리된 연구 과정을 사용한다. 그러나 이 프로젝트의
수익성 검증은 미래 label, 비용, 큐 체결, 날짜 동결 제약이 더 강하므로, 그들의
자율적 아이디어 확장이나 다중 Agent 토론은 그대로 들여오지 않는다.

## 다음 구현 단위

첫 PR은 A만 한다. `MechanismGraph` 타입, graph hash, `available_at` 검사,
Hypothesis/Grounding artifact의 graph 저장까지다. 이 변경이 통과한 뒤 B의 hand-off를
연결한다. V9 실행 규칙과 통계 문턱은 그 단계에서 바꾸지 않는다.
