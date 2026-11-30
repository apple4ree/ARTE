# IASDVA 통합 설계

> **앞 세대 프레임워크 IASDVA(`analysis/iasdva/`)의 문서다. 그 코드는 2026-09-02 에
> 삭제했다.** 현재 정본은 [`../framework/README.md`](../framework/README.md) 다.

> 작성: 2026-08-18 · 대상 브랜치: `feat/tradeable-net-shape`
> 이 문서는 **배선 설계**다. 수익성 주장이 아니고, 검증 계층·승격 권한·게이트를
> 새로 만들자는 제안도 아니다.

## 0. 결론

IASDVA를 "새로 만든다"가 아니라 **"이미 있는 것을 잇는다"** 가 맞다. 실측 결과
부품 대부분이 이미 있고, 심지어 실패원인 라우터도 구현이 끝나 있다.

실제로 없는 것은 넷뿐이다.

| # | 없는 것 | 크기 |
|---|---|---|
| G1 | COPLR의 Parent 소스가 과거 run 하나에 고정 | 작음 (인자화) |
| G2 | **계보가 둘**이고 COPLR은 v2 쪽이 아님 (2026-08-18 정정) | 척추 선택 §7.4 |
| G3 | HETR이 `AlgorithmPackage`를 씀 (계약 계보 밖) | 중간 (축 추가 or 어댑터) |
| G4 | 루프 러너 부재 + `outcome_cohort`가 MHPS 원장에 없음 | 중간 |

---

## 1. 실측한 현재 배선

실선은 지금 실제로 이어져 있는 것, 점선은 끊긴 것이다.

```text
legacy_hypothesis_generation.direct_hypothesis_code_experiment
        ├──────────────────────────┐
        │ code_agent_input.json     │ 상수(날짜·종목)만 제공
        │                           ▼
        │              agentic_hypothesis_code_v2          ← MHPS (별도 계보)
        │                 contracts.build_contract() → hypothesis_contract.v2
        │                 economics.fixed_horizon_replay()      ┐
        │                 net_trailing_exit.dynamic_exit_replay()├→ 원장 parquet
        │                 net_trigger_only_exit.trigger_only_replay()┘
        │                    (+lifecycle 5컬럼 +outcome_cohort, 2026-08-18)
        │                           ╎
        │                           ╎ (끊김 G2 — COPLR 로 가지 않는다)
        ▼
iasdva.alignment.all_runner.run_all(code_run=...)
        │ alignment_report.json + ledger.parquet + compiled_contracts.py
        ▼  (SHA 검증 통과해야 읽힘)
hypothesis_code_refinement.adapter.load_parent_bundle()
        │ frozen Parent bundle
        ├────────────────────────────────┐
        ▼                                ▼
contrastive_lifecycle_refinement      hypothesis_code_refinement
  ledger.build_path_ledger()            (entry_confirmation 축 전용)
    → path_outcome() → outcome_cohort
  selection.branch_decision()   ← ★라우터, 이미 4갈래 전부 구현됨
  selection.entry_candidates() / choose_exit_candidate()
  contracts.materialize_child()  → contrastive_lifecycle_child.v1
        │
        ╎ (끊김 G3)
        ▼
optimal_stopping_exit_lab                         ← HETR
  candidates.build_package() → AlgorithmPackage["exit"]["expression"]
  joint_replay.py

common_evaluation.entry_exit_attribution.analyze_entry_exit_attribution()
        ╎ (끊김 G4 — 아무도 루프에서 호출하지 않음)
```

---

## 2. 이미 서 있는 뼈대 — 새로 만들지 말 것

통합 작업에서 가장 큰 낭비는 "규약을 새로 설계하는 것"이다. 아래 여섯은 이미
정본이 정해져 있다.

### 2.1 후보 계약 — 하나의 계보

```text
hypothesis_contract.v2                    agentic_hypothesis_code_v2/contracts.py:17
   └─ hypothesis_code_refinement_child.v1  iasdva/refinement/contracts.py:11
   └─ contrastive_lifecycle_child.v1       iasdva/coplr/contracts.py:13
```

두 Child 스키마가 **같은 검증기를 공유**한다. COPLR의 `contracts.py`가
`hypothesis_code_refinement.contracts`에서 `assert_parent_link`와
`assert_contract_hash`를 import 한다. 즉 부모-자식 연결과 해시 무결성은 이미
한 곳에 있다. 새 Candidate 스키마를 만들 이유가 없다.

Child의 공통 규율도 이미 계약에 박혀 있다.

- `one_axis_only: True` — 한 번에 한 축만 바꾼다
- `frozen_execution` — ASK1 진입 / BID1 청산 / 23 bps / 동시보유 1
- `provenance.d0_b_seen_when_frozen / d1_seen / d2_seen` — 어떤 구간을 보고
  만들었는지가 계약에 기록된다

### 2.2 가격경로 계산 — 단일 구현

`iasdva/refinement/path_outcome.py:31` `path_outcome()`.
커밋 `4b70518`에서 두 갈래로 포크돼 있던 산술을 하나로 합친 결과물이다.
docstring이 그 의도를 명시한다: *"One post-fill price-path computation shared by
every refinement axis."*

새 축을 붙일 때 경로 계산을 다시 짜면 안 된다. 여기를 부른다.

### 2.3 실패원인 4분류 — 이미 확정

`path_outcome._cohort()` (`path_outcome.py:94`). 서로 배타적인 네 갈래다.

```python
if endpoint_net > 0.0:                                  return NET_RECOVERY
if early_max_net > 0.0:                                 return EARLY_RECOVERY_LATE_REVERSAL
if max_gross > 0.0 and max_gross - fee_bps <= 0.0:      return COST_INSUFFICIENT
                                                        return PERSISTENT_ADVERSE
```

읽는 법:

| cohort | 무슨 일이 있었나 | 누구 잘못 |
|---|---|---|
| `NET_RECOVERY` | 30초 시점에 비용 넘고 플러스 | 아무도 — 성공 |
| `EARLY_RECOVERY_LATE_REVERSAL` | 초반 10초엔 플러스였는데 끝에 마이너스 | **청산** |
| `COST_INSUFFICIENT` | 오르긴 올랐는데 23 bps를 못 넘음 | 실행/필요이동 |
| `PERSISTENT_ADVERSE` | 한 번도 안 올랐음 | **진입** |

### 2.4 라우터 — 이미 구현됨

`iasdva/coplr/selection.py:182` `branch_decision()`.
IASDVA가 필요로 하는 4갈래가 그대로 들어 있다.

```python
available_routes = {
    "PERSISTENT_ADVERSE":                    "ENTRY_CHILD",
    "EARLY_RECOVERY_LATE_REVERSAL":          "EXIT_CHILD",
    "COST_INSUFFICIENT":                     "EXECUTION_OR_REQUIRED_MOVE_RESEARCH",
    "MATERIALLY_DIFFERENT_SUCCESS_MECHANISM":"NEW_HYPOTHESIS_PROPOSAL_NEW_PARENT",
}
primary_route = max(failure_counts, key=failure_counts.get)   # 최다 cohort 승
```

네 번째가 곧 "가설 자체가 틀림 → MHPS로 복귀"다. 다만 지금은
`new_parent_route.status = "NOT_TRIGGERED"`로 하드코딩돼 있다 (§7.2).

`decision_sha256`까지 이미 찍는다. 피드백 계약을 새로 정의할 필요가 없고,
**이 함수의 반환값이 곧 IASDVA의 피드백 스키마**다.

⚠ 배선 전에 알아야 할 것 — **반환값 안에 어휘가 두 개다.**

```python
failure_counts = {"entry": ..., "exit": ..., "execution_required_move": ...}
primary_route  = max(failure_counts, key=failure_counts.get)  # "entry" | "exit" | ...
available_routes = {"PERSISTENT_ADVERSE": "ENTRY_CHILD", ...}  # 키가 cohort 이름
```

`primary_route`는 `{entry, exit, execution_required_move}` 어휘이고
`available_routes`의 키는 cohort 이름이다. 러너가 `available_routes[primary_route]`를
그대로 하면 `KeyError`가 난다. 러너 쪽에 매핑 한 줄이 필요하다.

같이 알아둘 두 가지:

- `max()`는 동점이면 **먼저 삽입된 키**를 준다. 즉 동점은 조용히 `entry`로 간다.
- `NET_RECOVERY`는 `failure_counts`에 없다 (실패가 아니므로 맞다). 그래서 대부분이
  성공한 경우에도 `primary_route`는 여전히 실패 갈래 하나를 가리킨다. 러너는
  "고칠 게 있긴 한가"를 `cohort_counts`로 먼저 봐야 한다.

### 2.5 진입/청산 귀속 진단

`iasdva/common/entry_exit_attribution.py:69` `analyze_entry_exit_attribution()`.
cohort 라우팅이 "몇 건이 어느 갈래냐"라면, 이쪽은 "bps로 얼마냐"를 준다.
`capture`, `missed_before_exit`, `post_exit_opportunity`, horizon별
`entry_edge`/`exit_delta`.

`diagnostic_only: True` / `selection_allowed: False`를 스스로 선언한다. IASDVA에서의
위치는 §7.3에서 정한다.

### 2.6 lifecycle 원장 컬럼 (2026-08-18 추가)

`agentic_hypothesis_code_v2/lifecycle_metrics.py`. MHPS의 세 replay가
`mfe_bps` / `mae_bps` / `best_net_before_exit_bps` / `missed_before_exit_bps` /
`post_exit_opportunity_bps`를 뱉는다. 의미는 `strategy_search/lifecycle_rows.py`를
따랐다. 이걸로 §2.5가 MHPS 원장을 바로 읽는다.

---

## 3. IASDVA 정의

말이 아니라 호출 순서로 적는다. 아래 1~3번은 §7.4의 **안 B**(v2 계보)를 적은
것이다. **안 A**(alignment 계보)를 고르면 1~3번이
`direct_hypothesis_code_experiment → all_runner.run_all → load_parent_bundle`로
바뀌고, 4번 이후는 그대로다.

```text
[발굴 구간 D0-A]
 1. MHPS        contracts.build_contract()            → parent 계약
 2. 정렬        alignment.all_runner.run_all()        → frozen Parent bundle
 3. 백테스트    economics.fixed_horizon_replay()      → 원장(+lifecycle 컬럼)
 4. 경로장부    coplr.ledger.build_path_ledger()      → outcome_cohort 부착
 5. 라우팅      coplr.selection.branch_decision()     → primary_route

 6. 분기
      ENTRY_CHILD  → coplr.selection.entry_candidates()
                     → coplr.contracts.materialize_child(axis="entry_guard")
      EXIT_CHILD   → coplr.selection.choose_exit_candidate()          (1단: 고정 horizon)
                     → 실패 시 HETR (2단: 조건부 전이 규칙)           (§7.1)
      COST_*       → 실행/필요이동 연구 (루프 밖, 사람 판단)
      NEW_PARENT   → 1번으로 복귀                                     (§7.2)

 7. 재백테스트  3번 재실행 (Child 계약으로)
 8. 5~7 반복 (수렴 또는 예산 소진까지)

[검증 구간 D0-B / Val]
 9. Child 동결 후 뒤 구간 replay
10. 결과를 5번에 다시 먹임 → 6~7 가능 (수정 허용 구간)

[OOS]
11. 완전 동결된 후보만 1회 실행
12. 결과는 보고서로만. 어떤 수정에도 입력으로 쓰지 않음
```

`refine_round` 정수를 매 Child 계약과 원장 행에 박는다. 발굴 성과는 반복할수록
반드시 좋아지므로, 나중에 "몇 라운드째부터 개선이 멈췄나"를 읽으려면 이 정수 하나가
필요하다. 게이트가 아니라 기록이다.

---

## 4. 경계 계약 3개 — 정본 확정

모듈 **내부** 계약은 건드리지 않는다. 아래 세 경계만 맞춘다.

### C1. 후보 (Candidate)

- 정본: `hypothesis_contract.v2` (Parent) / `*_child.v1` (Child)
- 필수 키: `contract_id`, `contract_sha256`, `hypothesis_id`, `cluster_id`,
  `parent.{contract_id, contract_sha256}`, `change.axis`, `one_axis_only`,
  `frozen_execution`, `provenance`
- 추가: `refine_round: int`

### C2. 원장 (Ledger)

- 정본 컬럼: `net_bps` + lifecycle 5개(§2.6) + `outcome_cohort`
- `hold_s`, `exit_reason`은 선택 (attribution이 행에 실어주기만 함)
- `exit_reason` 어휘는 **모듈별로 다르게 둔다.** MHPS는
  `NET_STOP_M60`/`HORIZON_CAP`, strategy_search는 `stop`/`timeout`/`maker`.
  attribution은 그룹핑에만 쓰고 도메인 검증을 안 한다. 억지로 합치면
  strategy_search의 `schemas.EXIT_REASON_DOMAIN` 검증과 충돌한다.

### C3. 피드백 (Feedback)

- 정본: `branch_decision()` 반환값 그대로
- `{cluster_id, cohort_counts, available_routes, primary_route, new_parent_route,
  decision_sha256}`
- 새로 정의하지 않는다.

---

## 5. 없는 것 4개 — 이것이 할 일 전부

### G1. Parent 소스가 고정돼 있다

```python
# iasdva/refinement/adapter.py:26
DEFAULT_PARENT_RUN = REPO / "iterations/hypothesis_code_alignment_all_mk_v1"
# iasdva/coplr/pipeline.py:32
CLUSTERS = ("MK01", "MK02", "MK03", "MK04", "MK06", "MK07")
```

루프가 돌려면 **이번 라운드에 MHPS가 만든 계약**이 Parent가 돼야 한다.
`load_parent_bundle(parent_run=...)`은 이미 인자를 받으므로 호출부만 열면 된다.
`CLUSTERS`는 번들에서 유도하도록 바꾼다.

완료 판정: 새 alignment run 디렉터리를 주면 COPLR이 그걸 Parent로 돌아간다.

### G2. 계보가 둘이고, COPLR은 v2 쪽이 아니다 (2026-08-18 정정)

**이 절의 최초 서술은 틀렸다.** "alignment가 MHPS 계약을 COPLR Parent로
변환한다"고 적었으나, 실측하면 alignment는 v2를 전혀 읽지 않는다.

```text
legacy_hypothesis_generation.direct_hypothesis_code_experiment
   ├─ code_agent_input.json 을 씀 (:458)
   │     └→ iasdva.alignment.all_runner.run_all(code_run=...)
   │           └→ Parent bundle → COPLR              ← 실제로 이어진 계보
   └─ 상수(날짜·종목)만 agentic_hypothesis_code_v2 에 제공
         └→ hypothesis_contract.v2 → economics 원장  ← COPLR 로 가지 않음
```

`all_runner`의 import에 `agentic_hypothesis_code_v2`가 없다. COPLR이 v2를
참조하는 곳은 `pipeline.py:38`의 `PROTECTED` 목록 한 줄뿐이고, 그건 "이 디렉터리를
수정하지 말 것"이지 데이터 소스가 아니다.

**두 계약의 표현력이 다르다.** COPLR Parent의 `entry`는 평탄한 술어 목록이다.

```json
{"mode": "observed_state_direct",
 "setup": {"all": [{"feature": "ofi_cks_1", "operator": "<", "value": 0.0}, ...]}}
```

MHPS의 `entry_program.signal`은 중첩 DSL 트리다. 저장된 실제 v2 계약을 훑으면
연산자 분포가 이렇다.

```text
primitive 2951 · compare 2939 · rolling_zscore 1419 · difference 940
all 887 · any 174 · sequence 152 · persistence 4
```

`sequence`(A 뒤에 B가 온다)는 틱별 술어의 평탄한 논리곱으로 **표현할 수 없다.**
따라서 v2 → alignment 모양 투영은 이름 바꾸기가 아니라 **의미를 조용히 바꾸는
손실 변환**이다. 152개 sequence 노드가 그 대상이다.

→ 이 공백은 어댑터 한 개로 닫히지 않는다. 척추를 고르는 결정이다 (§7.4).

### G3. HETR이 계약 계보 밖에 있다

`optimal_stopping_exit_lab/candidates.py:126` `build_package()`는
`package["exit"]["expression"]`을 채운 `AlgorithmPackage`를 만든다. 이건 archived
`strategy_search` 계보의 타입이라 `materialize_child`가 못 받는다.

두 안:

- **(a) 축 추가** — `ALLOWED_AXES`에 `"exit_rule"`을 넣고, HETR의 전이 규칙 식을
  Child 계약의 `change.expression`에 담는다. 계보가 하나로 유지된다.
- **(b) 어댑터** — HETR은 그대로 두고 package ↔ child 변환기를 둔다.

**(a) 권장.** (b)는 타입 두 개를 영구히 유지하게 되고, HETR 산출물이 Child 계약의
`provenance`(어떤 구간을 보고 만들었는지)를 못 갖는다. 그게 없으면 D0-B/Val/OOS
경계 추적이 HETR 쪽에서만 끊긴다.

완료 판정: HETR이 만든 청산 규칙이 `contrastive_lifecycle_child.v1`로 나오고
`validate_child`를 통과한다.

### G4. 루프 러너가 없다 + MHPS 원장에 cohort가 없다

두 개가 한 덩어리다.

- `branch_decision`은 `outcome_cohort` 컬럼을 요구하는데, 그건 COPLR의
  `build_path_ledger`만 만든다. MHPS 원장에는 없다.
  → MHPS replay에서도 `path_outcome()`을 불러 `outcome_cohort`를 붙인다.
    (§2.6에서 lifecycle 컬럼을 붙인 것과 같은 자리, 같은 방식)
- §3의 1~12를 순서대로 부르는 러너가 없다. `scripts/run_iasdva_loop.py` 한 개.

완료 판정: 한 명령으로 발굴→라우팅→Child→재백테스트가 한 바퀴 돈다.

---

## 6. 구현 순서

앞 단계가 뒤 단계의 입력이므로 순서를 바꾸지 않는다.

| 단계 | 내용 | 완료 판정 |
|---|---|---|
| S1 | MHPS 원장에 `outcome_cohort` 부착 (G4 전반) ✅완료 | 원장 하나로 `branch_decision`이 돈다 |
| S2 | `load_parent_bundle` / `CLUSTERS` 인자화 (G1) ✅완료 | 새 run 디렉터리로 COPLR이 돈다 |
| S3 | 평가기 주입 (G2, 안 B) ✅완료 | v2 계약이 손실 없이 ④를 통과한다 |
| S4 | `analysis/iasdva/` 루프 러너 ✅완료 | 한 명령으로 다라운드 |
| S5 | HETR `exit_rule` 축 (G3) | HETR 산출물이 Child 계약으로 나온다 |

S5를 마지막에 두는 이유: EXIT_CHILD 경로는 COPLR의 고정 horizon
(`choose_exit_candidate`, S5/S10/S15/S20)으로 **이미 동작한다**. HETR 없이도 루프가
한 바퀴 돈다. 청산 정제의 정밀도를 올리는 건 그다음 일이다.

---

## 7. 지금 결정해야 할 것

### 7.1 청산 축이 두 개다 — 사다리로 쓴다

COPLR의 `exit_horizon` 축과 HETR은 겹치는 게 아니라 거칠기가 다르다.

```text
1단 COPLR exit_horizon : "무조건 더 일찍 판다"  (S5/S10/S15/S20 중 택1)
2단 HETR   exit_rule   : "조건을 보고 판다"     (보호청산 / 익절 전이 규칙)
```

**제안:** EXIT_CHILD는 항상 1단부터. 고정 horizon이 D0-B에서 버티면 거기서 끝낸다.
버티지 못할 때만 2단으로 올린다. 싼 것부터 쓰고, 안 되면 비싼 걸 쓴다.

### 7.2 MHPS 복귀 경로를 열 것인가

`branch_decision`의 `new_parent_route`가 지금 하드코딩이다.

```python
"status": "NOT_TRIGGERED",
"reason": "This deterministic pass did not cluster success paths into a
           separately identified economic mechanism."
```

즉 "성공한 거래들이 원래 가설과 다른 메커니즘으로 묶이는가"를 아직 아무도 판정하지
않는다. **이걸 이번에 열지 말 것을 제안한다.** 열려면 성공 경로 군집화가 필요하고,
그건 그 자체로 별개 연구다. 루프는 3갈래(ENTRY / EXIT / COST)로 먼저 돌리고,
NEW_PARENT는 사람이 보고 판단한다. 지금 상태 그대로 두면 된다.

### 7.3 attribution을 라우터로 승격할 것인가

`entry_exit_attribution`은 `selection_allowed: False`를 스스로 선언한다. IASDVA는
자동 분기를 요구하므로 그 전제와 부딪힌다.

**제안: 승격하지 않는다.** 분기는 `branch_decision`(cohort 개수 기반)이 하고,
attribution은 그 옆에서 bps 크기를 붙이는 **읽기 전용 계기판**으로 둔다. 이유:

- `branch_decision`은 이미 결정 함수로 설계돼 있고 `decision_sha256`까지 찍는다
- attribution의 `mfe`·`post_exit_opportunity`는 미래정보 기반 oracle 상한이다.
  분기 조건에 넣는 순간 미래정보가 후보 선택에 새어 들어간다

경계 한 줄로 요약: **cohort는 결정, attribution은 설명.**

---

### 7.4 척추를 어느 계보로 둘 것인가 (미결)

§5 G2의 정정에 따라, IASDVA의 백테스트를 어느 계보로 돌릴지가 미결로 남는다.

**안 A — alignment 계보.** `legacy → direct_hypothesis_code_experiment →
all_runner → load_parent_bundle → COPLR`.

- 이미 전부 이어져 있다. `run_pipeline()`이 D0-A 원장 → 라우팅 → Child → D0-B
  재실행을 한 번에 한다. 오늘 한 바퀴가 돈다.
- 대신 루프가 도는 계약은 alignment가 역추출한 `observed_state_contract`다.
  MHPS의 typed DSL·컴파일러는 루프 밖에 남는다.

**안 B — v2 계보를 네이티브로.** COPLR의 `ledger.build_path_ledger`가 계약 모양을
가정하지 말고 **신호 평가 함수를 주입받게** 바꾼다. 지금은 `_partition`이
`parent_signal_from_features(features, contract)`를 직접 부르며 alignment 모양을
전제한다. 여기를 열면 v2의 `ExpressionRuntime`을 그대로 꽂을 수 있다.

- 손실 없이 `sequence`/`persistence`가 살아남는다. MHPS 본체가 루프 안으로 들어온다.
- COPLR 내부를 건드리는 첫 작업이 된다. 앞의 S1~S2보다 크다.

**결정 (2026-08-18): 안 B.** MHPS가 루프의 몸통이어야 한다는 것이 원래 의도이고,
A로 가면 그 부분이 영구히 루프 밖에 남는다.

구현됨: `evaluator.ParentEvaluator`(주입 지점) + `v2_evaluator.V2_EVALUATOR`.
`ledger._partition` / `build_path_ledger` / `pipeline.run_pipeline` 이 이를 받으며,
기본값 `OBSERVED_STATE_EVALUATOR`는 기존 동작 그대로다.

**B가 고치는 범위를 분명히 해 둔다.** ④는 진단과 처방 둘 다 하는데, B는 진단만
고친다.

| ④의 부분 | B 전 (v2 계약 투입 시) | B 후 |
|---|---|---|
| 진입 시점 | 틀림 | **정확** |
| 진입 후 경로 | 정상 (계약 모양과 무관) | 정상 |
| 실패 꼬리표·라우팅 | 다른 전략의 것 | **정확** |
| 처방(자식 규칙) | 순간 조건 1개 | 그대로 순간 조건 1개 |

처방이 제한적인 것은 `entry_candidates`가 `FEATURE_COLUMNS` 11개 × 분위수 5개 ×
부등호 2개 격자에서 단일 부등식을 고르고, `validate_child`가 `>=`/`<=` 만
허용하기 때문이다. 이야기 파라미터(`max_lag`·`window`) 자체를 바꾸는 처방은
`ALLOWED_AXES`에 축을 하나 더 여는 별개 작업이다 (§7.5).

---

## 8. 이 설계가 주장하지 않는 것

- 이 루프가 수익 알고리즘을 찾아낸다는 주장이 아니다. 지금 저장소에는 한 캠페인
  안에서 확인된 23 bps 후 양수 알고리즘 집합이 없다 (`docs/framework-landscape.md`).
- 반복할수록 발굴 구간 성과가 좋아지는 것은 구조상 필연이다. `refine_round`는
  그 사실을 나중에 읽기 위한 기록이지, 그것을 막는 장치가 아니다.
- OOS 결과를 후보 수정에 쓰지 않는다는 것은 계약의 `provenance.d1_seen` /
  `d2_seen` 필드가 이미 기록하는 사항이고, 새 검증 계층을 만들어 강제할 일이 아니다.

---

## 부록 A. 안 B 검증 기록 (2026-08-18)

합성 호가 데이터 위에서 확인한 것.

1. **기본 평가기 = 기존 동작.** `_partition` 기본 경로의 진입틱이
   `common_features_for` + `parent_signal_from_features` 직접 호출과 동일 (217건).
2. **v2 평가기가 이야기를 보존.** `MK01.V2_SETUP_THEN_BOOK_TRIGGER.v2`
   (최상위 `op: sequence`)의 진입틱이 `ExpressionRuntime` 직접 평가와 동일 (67건).
3. **투영이 실제로 다른 전략이 됨.** 같은 데이터에서 이야기 규칙 67건 진입 vs
   체크리스트 규칙 217건 진입.
4. **v2 원장이 라우터에 그대로 들어감.** `branch_decision` 이 `outcome_cohort`
   집계와 함께 갈래를 반환.
5. **feature 스텁은 무해.** `v2_features`(스텁)와 `common_features_for`(실계약)의
   출력 21개 feature가 전부 동일 → 스텁이 전략 의미를 주입하지 않음.

`sequence`가 평탄 술어로 표현 불가능하다는 근거는 저장소의 `dsl._sequence`를
직접 실행해 확인했다. 동일한 feature 값(x=-3)을 갖는 두 틱에서 출력이
달랐다(True/False) — 무기억 술어는 같은 입력에 같은 출력을 내야 하므로 재현 불가.

---

## 부록 B. S4 루프 러너 (2026-08-18)

`analysis/iasdva/loop.py` · CLI `python -m analysis.iasdva --output ... --evaluator v2`

### 형태 두 가지

**원장 하나.** 루프는 별도 백테스트 패스를 돌리지 않는다. 경로 원장이 이미
`net_bps_S{5,10,15,20,30}` 와 `parent_fill` 을 담아 손익과 진단을 같은 행에서
읽는다. v2 의 fixed-horizon·dynamic-exit 원장은 보고·절제용으로 남되 이 경로에
있지 않다. (④/⑤ 중복 로드·중복 신호계산 제거)

**가드는 Child 사슬이 아니라 Parent 에 접힌다.** Child 는 Parent 위의 diff라
다음 라운드의 Parent 로 그대로 넘길 수 없다. `evaluator.with_entry_guards` 로
접으면 라운드 *n* 의 cohort·후보점수·route 가 전부 **지금 시험 중인 후보**를
서술하게 된다.

### 루프 중 발견 — `choose_entry_candidate` 는 부모와 비교하지 않는다

```python
pool = eligible or candidates
chosen = max(pool, key=lambda row: (row["economics"]["bps_per_attempt"], ...))
```

격자 중 최선만 고르고 그것이 Parent 보다 나은지는 보지 않는다. 1라운드 설계에서는
D0-B 가 그 판정을 하므로 문제가 없었다. **루프에서는 다르다** — 부모보다 나쁜
후보를 받아들이고 그 위에서 다시 탐색하면 구조적으로 내리막을 걷는다.
합성 노이즈에서 실측: `-1.46 → -1.51 → -1.58`.

러너에 개선 검사를 넣어 `promised <= current` 이면
`CANDIDATE_DOES_NOT_IMPROVE_DISCOVERY_BLOCK` 로 정지한다. `selection.py` 는
건드리지 않았다 — 1라운드 경로의 기존 의미가 그대로 유지된다.

### 정지 사유

`NO_FAILING_ATTEMPTS` · `NO_SEPARATING_CANDIDATE` ·
`CANDIDATE_DOES_NOT_IMPROVE_DISCOVERY_BLOCK` · `ROUTE_IS_TERMINAL_FOR_THIS_LOOP` ·
`ROUND_BUDGET_EXHAUSTED`

### 검증 기록 (합성 데이터)

**노이즈만 있을 때** — 1라운드에서 `CANDIDATE_DOES_NOT_IMPROVE...` 로 정지,
가드 0개. 없는 엣지를 만들어내지 않는다.

**엣지를 심었을 때** (넓은 스프레드 직후 하락):

```
     가드   현재 bps/attempt   후보 약속   상태
R1      0          -66.4471    -65.3922   계속
R2      1          -65.3922    -60.8421   계속
R3      2          -60.8421    -59.5994   계속
R4      3          -59.5994    -59.8524   정지(개선 없음)

누적 가드: spread_bps<=13.32 → <=11.69 → <=11.58
검증구간: 원래부모 -65.52 → 누적후보 -58.60
```

라운드 *n* 의 실측이 라운드 *n-1* 이 약속한 값과 **소수점까지 일치**한다
(attempts·fills·total_net_bps 전부). 평가기 주입이 후보 탐색의 가정을 정확히
재현한다는 뜻이다.

### 남은 제한

- **exit_horizon 축은 단발.** 청산 초 수는 누적이 아니라 대체이므로 그 라우트가
  나오면 Child 를 기록하고 그 클러스터는 정지한다.
- 처방은 여전히 `FEATURE_COLUMNS` 11개 격자의 단일 부등식 (§7.4 표 참조).

---

## 부록 C. 실데이터 첫 점검 (2026-08-18, MK02)

합성 검증만으로는 알 수 없던 것을 실제 KRX 틱으로 확인한 기록.

### 실행 사실

- 대상: MK02 76종목 · 발굴 2026-03-16~20 · 검증 2026-03-23~27
- 평가기: `OBSERVED_STATE_EVALUATOR` (번들 계약이 alignment 모양이므로)
- 소요: **126초** (원장 3회 빌드 = 발굴 1 + 검증 2, workers=8)
- 파티션 1건 ≈ 0.1초 (load 0.07s + feature 0.02s)

성능은 병목이 아니다. 라운드가 늘어도 클러스터당 분 단위다.

### 실패 원인 분포 — 청산 문제가 거의 없다

```
신호 시도 28,364 → 체결 20,738     bps/attempt -24.80 · bps/fill -33.92

진입 문제 (PERSISTENT_ADVERSE)          19,536   94.2%
비용 못넘음 (COST_INSUFFICIENT)          1,017    4.9%
성공 (NET_RECOVERY)                        164    0.8%
청산 문제 (EARLY_RECOVERY_LATE_REVERSAL)    21    0.1%
```

**S5(HETR) 우선순위에 직결된다.** 이 클러스터에서 청산 정제가 다룰 수 있는 사례는
0.1%다. 청산 규칙을 아무리 정교하게 만들어도 만질 대상이 없다. 진입이 94%다.

### 루프는 1라운드에서 정지했다 — 그리고 그게 맞다

저장된 발굴 원장에서 후보 격자 110개를 직접 재계산한 결과:

```
후보                                  sep    잔존   bps/att   부모대비
spread_bps|<=|13.93               -0.0218   0.90   -24.518    +0.281
spread_bps|<=|8.21                -0.0635   0.25   -24.695    +0.104
spread_bps|<=|12.14               -0.1456   0.75   -24.739    +0.059
spread_bps|<=|10.48               -0.0797   0.50   -24.793    +0.005
ofi_depth_10|>=|-9896.1           +0.0351   0.90   -24.821    -0.022   ← 선택됨
```

부모보다 경제적으로 나은 후보가 **4/110개 있다.** 그런데 넷 다
`separation < 0` 이라 `choose_entry_candidate` 의 적격 필터에서 걸러진다.

```python
eligible = [row for row in candidates if row["separation"] > 0.0 and ...]
```

즉 **경제성과 separation 이 반대 방향을 가리킨다.** 경제적 이득은 스프레드 넓은
거래를 잘라 비용을 줄이는 데서 나오고, `separation`(성공 잔존율 − 실패 잔존율)은
성공 164건이라는 희박한 표본에서 추정된다.

`separation > 0` 게이트는 "비용만 깎지 말고 실제로 승자를 남겨라"는 규율이므로
그 자체가 버그는 아니다. 다만 성공률 0.8% 에서는 그 규율이 사실상 모든 행동을
막는다는 사실이 이번에 드러났다.

feature 별 최고 separation:

```
mid_return_5t_bps 0.2280 · ofi_depth_10 0.1580 · ofi_depth_5 0.1580
spread_bps 0.1454 · microprice_velocity_1t_bps 0.1236 · ofi_cks_1 0.0919
zscore(ofi_depth_10,500) 0.0929 · zscore(ofi_depth_5,500) 0.0813
book_imbalance 0.0575 · zscore(microprice_velocity_1t,500) 0.0409
book_imbalance_velocity 0.0335
```

### v2 평가기 실데이터 확인

`MK01.V2_SETUP_THEN_BOOK_TRIGGER.v2` (최상위 `op: sequence`) 를 MK01 6종목
2026-03-16 실틱에 통과시켰다. 진입 틱이 `ExpressionRuntime` 직접 평가와
**전부 일치**했다 (162 / 92 / 620 / 105 / 1791 / 148건). 6종목 5.9초.

### 이번 점검이 바꾼 것

- 성능 걱정은 접어도 된다.
- **S5(HETR)의 기대 효과가 이 데이터에서는 0.1% 수준이다.** 우선순위를 다시 봐야 한다.
- 다음 개선 후보의 무게중심이 "처방 어휘 확장"보다 **`choose_entry_candidate` 의
  적격 규칙**으로 옮겨간다. 경제적으로 나은 후보가 있는데 규율이 막고 있는 상황이
  실제로 발생했다.

어느 것도 이 클러스터가 수익성이 있다는 뜻이 아니다. bps/attempt −24.80 이고
성공률 0.8% 다.

---

## 부록 D. 실데이터 점검이 드러낸 두 결함과 그 수정 (2026-08-18)

### D-1. 누적 표본 바닥이 없었다

`choose_entry_candidate` 는 `0.02 <= attempt_retention <= 0.95` 로 **한 라운드**의
절단폭을 묶는다. 루프는 그 경계를 **곱한다.** 실측:

```
MK03:  1,675 → 208 → 16 → 2 시도
       4라운드가 거래 2건으로 bps/attempt +323.38 을 "약속"
MK06:  3,697 → 529 → 429 → 51
MK04: 29,620 → 3,846 → 837 → 522
```

검증 구간이 그 결과를 확인해 준다 (7클러스터 4라운드 스윕):

```
        발굴 최종    검증        판정
MK01     -24.52    -24.29     개선
MK03    +323.38    -12.45     발굴 수치가 허구
MK04      -6.13    -34.81     악화
MK05     -11.60    -12.57     개선
MK06      -8.80     -6.70     개선
MK07      -8.25    -12.64     악화
```

**수정:** `analysis/iasdva/loop.py` 에 누적 하한 두 겹.

```python
DEFAULT_MIN_ATTEMPT_FRACTION = 0.10   # 1라운드 시도 대비
DEFAULT_MIN_ATTEMPTS = 200            # 절대
```

걸리면 `CANDIDATE_SHRINKS_SAMPLE_BELOW_FLOOR` 로 정지하고 차단된 후보를 기록한다.
`selection.py` 의 라운드당 규칙은 건드리지 않았다 — 연쇄를 묶는 일이지 한 걸음을
묶는 일이 아니다.

### D-2. 임계값이 종목 전체에 공통이었다

`entry_candidates` 는 클러스터 원장 전체(수십~백 종목 × 5일)의 분위수를 하나 뽑아
모든 종목에 같은 절대값을 적용한다. `ofi_depth_10` 같은 절대 수량은 유동성에
비례하므로 그 하나의 컷이 종목마다 전혀 다른 위치에 놓인다.

MK06 실측 — 1라운드가 고른 `ofi_depth_10 <= -40,181`:

```
100종목 중 통과 신호가 1건이라도 있는 종목:  46개
통과가 0건인 종목:                          54개
상위 5종목이 전체 통과의 73.4% 차지
종목별 ofi_depth_10 중앙값: -68,930 ~ -10,642 (6배 이상 차이)
```

즉 "상태를 거르는 필터"가 아니라 "종목 크기를 거르는 필터"였다.
대조로 `zscore(...)` 계열은 종목별 중앙값이 -3.8 ~ -2.2 로 좁다.

**선행 근거.** 저장소에 이미 3정책 비교 실험이 있다
(`iterations/threshold_arity_comparison_mk01_mk04_mk06_5d5d_20260803`,
MK01·MK04·MK06, 540 패키지):

```
정책                  조건수  양수패키지   시도     bps/attempt
pooled_fixed            3        4      71,933      -1.93
per_symbol_fixed        3        7      65,028      -2.19
prior_day_per_symbol    3       33     148,462      -1.27   ← 최고
prior_day_per_symbol    4        4     154,313      -1.61
```

읽을 점 셋. (1) 종목별+전날이 최고. (2) 시도가 2배로 늘어 — 큰 종목만 걸리던
문제가 실제로 풀린다. (3) **조건 4개에서는 뒤집힌다** (양수 33→4). 조건을 쌓을수록
나빠지는 것은 D-1 의 표본 붕괴와 같은 현상으로 보이며, 라운드를 쌓는 이 루프에
직접적인 경고다.

**수정 방식.** 기존 `strategy_search.build_frozen_thresholds` 는 재사용하지
않았다. COPLR 의 `FEATURE_COLUMNS` 11개 중 그쪽에 같은 이름이 있는 것은 4개뿐이고,
그마저 정의가 같다는 보장이 없다. 임계값과 가드가 서로 다른 코드로 계산되면
정확히 이 저장소가 반복해 경고하는 "두 표준이 조용히 갈라지는" 지점이 된다.
COPLR 자신의 feature 함수로 새로 만들었다.

| 파일 | 변경 |
|---|---|
| `prior_day_thresholds.py` | 신규 — 참조일 해결·분위수·행별 비교 |
| `ledger._partition` | 종목-일별 참조 해결, 행에 임계 컬럼 부착 |
| `selection.entry_candidates_prior_day` | 신규 — 분위수 레벨 후보 (기존 함수 불변) |
| `evaluator.apply_entry_guard` | 두 정책 모두 처리 |
| `contracts.validate_child` | 분위수 표현식 허용 |
| `loop.run_loop` | `threshold_policy` 인자 |

기존 정책의 두 성질을 유지했다: **당일 fallback 없음**(참조 미해결이면 그 종목-일을
건너뜀), **표본 하한**(참조일 관측 200 미만이면 더 과거로).

구조도 하나 정리했다. `with_entry_guards`(평가기에 가드를 접는 방식)를 제거하고
`parent_guards` 로 통일했다. 전날 임계는 종목-일의 성질이므로 평가기가 아니라
`_partition` 에서 풀어야 한다. 두 경로를 두면 또 갈라진다.

**제약.** 2026-03-16 이 저장소 최초 거래일이라 참조일이 없다. 당일 fallback 을
금지했으므로 그날은 건너뛴다. 비교 실행은 발굴을 2026-03-17~20 (4일)로 잡아
첫날을 참조 전용으로 썼다. 5일을 다 쓰려면 발굴 창을 뒤로 미루면 된다
(데이터는 2026-04-27 까지 있다).
