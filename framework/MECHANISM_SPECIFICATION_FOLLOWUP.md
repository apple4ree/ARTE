# 수익 메커니즘 명세: 후속 개선 목표

> 과거 FeatureProfile→Grounding Workflow 설계 기록. 현재
> `python -m framework research` 실행 경로에는 사용되지 않는다.

## 결론

가설을 더 복잡한 수식으로 바로 바꾸는 것이 목표가 아니다. 가설의 **수익 메커니즘**을
관측 상태, 시간 관계, 실행 수익 경로, 기각 조건으로 먼저 고정하고, 그 구조가 실제로
관측·구현 가능한 부분만 전략식으로 내려가게 해야 한다.

## 현재 구조와 확인된 빈칸

```text
Evidence → Hypothesis → Grounding → Executable specification → Code
```

- Hypothesis는 `mechanistic_claim`, `source_of_profit`, 예상 가격 경로와 기각 시험을 쓴다.
- Grounding은 각 문장을 직접 관측, 대용치, 미관측, 미래 검증 대상으로 나눈다. 가설을
  더 그럴듯하게 고치거나 진입식을 만들지는 않는다.
- Executable specification은 Grounding의 검증 target 하나를 선택해 현재는 단일 feature
  임계식으로 내릴 수 있다.
- Code fidelity 검사는 이 축소된 specification과 코드 AST의 feature·방향·side·실행
  결속이 같은지 확인한다.

따라서 AST 수준의 `Grounding → Code` 정합이 통과해도, 원래 가설의 맥락·시간 순서가
specification에서 사라질 수 있다.

### 확인 사례: `192400 / H1`

가설과 Grounding은 아래 순서를 보존했다.

```text
bid_depth_total_10이 먼저 높은 맥락
→ ofi_depth_10이 anchor 부근에서 낮은 trigger
→ 이후 상향 호가 재조정 가능성
```

실행 명세와 코드는 `ofi_depth_10 < q` 하나만 남겼다. `bid_depth_total_10` 맥락과
"먼저 → 나중" 관계는 코드에 없었다. 이때 fidelity 통과는 **축소된 명세와 코드가 같다**는
뜻일 뿐, 전체 수익 메커니즘이 코드에 남았다는 뜻은 아니다.

또한 `S30`은 Feature Profile/예측 검증 라벨 창이고, `CANONICAL_QUEUE_V9`의 실제 청산은
최대 900초다. 둘을 하나의 `evaluation_horizon`으로 뭉뚱그리지 않고 명세에서 분리해
기록해야 한다.

## 목표 구조

```text
Evidence
  → Hypothesis
  → 수익 메커니즘 명세
  → Grounding
  → 전략 골격
  → Executable specification
  → Code / Backtest
```

### 1. 수익 메커니즘 명세

새로운 자유문 가설이나 파라미터를 만들지 않는다. Hypothesis가 이미 쓴 내용을 아래
고정 칸으로 바꾼다.

| 칸 | 기록할 내용 |
|---|---|
| 관측 맥락 | 진입 전 직접 관측된 상태 |
| 관측 trigger | 맥락 뒤에 나타나야 하는 상태 |
| 필요 관계 | 동시 조건인지, 선후 관계인지, 유지 조건인지 |
| 예상 가격 경로 | 진입 뒤 어떤 BID1·ASK1 경로가 나와야 하는지 |
| 실행 수익 경로 | BID1 진입, ASK1 청산, 비용 23bp 뒤에도 남는 원천 |
| 기각 조건 | 어떤 경로가 나오면 메커니즘이 틀린 것인지 |

이 단계의 출력은 코드가 아니라 `mechanism_specification` artifact다. 임계값, q, 보유
시간, 새로운 feature 선택은 여기서 금지한다.

### 2. Grounding의 범위 확대

Grounding은 명세의 **상태뿐 아니라 관계**도 판정한다.

- 상태: Catalog feature로 직접 관측 또는 제한된 대용치인지
- 시간 관계: 개별 anchor에서 관측 가능한 순서인지, 단지 집단 평균의 시간 분리인지
- 가격 경로: 미래 검증 target인지
- 실행 수익 경로: 체결 모델과 비용을 거친 별도 실행 주장인지

집단 통계에서 "-5초 A가 분리되고 -1초 B가 분리됐다"는 사실만으로는 개별 거래의
`A THEN B` helper를 허용하지 않는다. 그 관계가 개별 anchor에서도 정의·검증될 때만
시간 helper를 쓸 수 있다.

### 3. 전략 골격

Grounding 뒤에 코드보다 한 단계 앞선 `strategy_skeleton`을 만든다.

```text
context AND trigger
context THEN trigger WITHIN …
context PERSISTS AND trigger
```

operator/helper는 Agent의 자유 선택 메뉴가 아니다. Grounding에서 직접 또는 파생으로
승인된 관계가 있을 때만 골격에 넣는다. 관계가 미관측이면 단일 feature로 조용히 축소하지
않고 `MECHANISM_NOT_EXECUTABLE`로 남긴다.

### 4. 정합성 검사 범위

현재의 `specification ↔ code` AST 검사는 유지한다. 여기에 아래 전달 검사를 더한다.

```text
mechanism context      → strategy_skeleton context
mechanism trigger      → strategy_skeleton trigger
mechanism 관계         → 허용된 temporal/helper AST
예측 라벨 S30          → validation semantics
실제 청산 최대 900초   → canonical exit semantics
```

누락된 항목은 통과로 처리하지 않는다. "명세에서 제거됨" 또는
`MECHANISM_NOT_EXECUTABLE`로 명시한다.

### 5. 손실 장부 피드백

Entry Refinement Agent는 임의의 helper 조합을 탐색하지 않는다. 손실 장부가 아래 중
무엇을 반박하는지만 수익 메커니즘 명세에 되돌린다.

- 맥락이 실제로 구분되지 않음
- trigger가 너무 이르거나 늦음
- 시간 관계가 개별 체결에서 성립하지 않음
- 예상 가격 경로가 없음
- 가격 경로는 있어도 체결·비용 뒤 수익이 남지 않음

그 뒤 허용된 Catalog 후보 중에서 add/remove/replace 또는 관계 제거 후보를 고르고,
정확 재생 Backtest가 최종 선택한다.

## 구현 순서

1. `mechanism_specification` artifact와 JSON schema 추가
2. Grounding이 상태·관계·실행 경로를 각각 판정하도록 입력·출력 확장
3. `strategy_skeleton` compiler를 추가하고, 승인된 관계만 AST로 변환
4. 기존 fidelity 검사에 mechanism → skeleton → code 전달 검사를 추가
5. 손실 장부 Agent 입력에 mechanism 항목별 반증 결과를 포함

이 순서는 수익 설명을 먼저 코드와 맞추고, 그 다음에 복합 연산자를 쓰게 한다. 따라서
연산자 수를 늘려 과적합시키지 않으면서 가설의 경제적 구조를 잃지 않는다.
