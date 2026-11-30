# 진입→청산 + walk-forward Loop 프레임워크 — 설계 (2026-07-22)

## 1. 목표와 스코프

R&D 순서의 **① 진입 정책 발굴 → 공용 Evaluator → 진입 동결 → ② 청산 정책 발굴 → 공용 Evaluator → 진입+청산 AlgorithmPackage 완성** 까지를, **한 라운드**의 walk-forward loop으로 구현한다.

- **핵심 산출**: 완결된 `AlgorithmPackage`(진입+청산 정책 카드) + 종목별 성과 기록.
- **시범 운행**: microstructure 클러스터 **3개**(서로 다른 성격 — 예: 고변동/중간/저변동)로 한 라운드씩.

### 스코프 밖 (다음 단계)
- **③ feedback 루프(↺)**: 이번 설계는 그 루프의 **한 라운드**. 진단→후보공간 강화 되먹임은 시범 운행 후 얹는다.
- **Agent 배치**: 보완·고도화 단계에서 고려. 이번 실행 경로에 LLM 없음(프로젝트 규율).
- **③ ActivationPolicy(시장상태지도)**: 검증된 패키지 목록을 입력받는 별도 단계. 미배선.

## 2. 아키텍처 — 세 겹

```
╔═══ ③ feedback 루프 (↺) ── 다음 단계 ═════════════════════════════╗
║   ┌─ ② 이번 설계 = 한 라운드 ──────────────────────────────┐    ║
║   │  진입 후보 ─▶[① walk-forward Evaluator]─▶ 동결 진입      │    ║
║   │  청산 후보 ─▶[① walk-forward Evaluator]─▶ 동결 청산      │    ║
║   │                 AlgorithmPackage ─▶ 봉인 검증           │    ║
║   └──────────────────────┬───────────────────────────────────┘    ║
║            진단 ─▶ refinement 어휘/후보공간 강화 ─── ↺ ──────────╝
```
- **① walk-forward Evaluator** (가장 안쪽): 후보를 forward 성과로 채점. *이번에 통합.*
- **② 발굴→동결→패키지** (이번 설계): 한 라운드에 진입·청산 정책 완성. *이번에 배선.*
- **③ feedback (↺)** (바깥): 진단 되먹임 반복. *다음 단계.*

## 3. 구성요소 현황 (있는 것 → 재사용 / 없는 것 → 신규)

| 구성요소 | 현재 구현 | 판단 | 필요 작업 |
|---|---|---|---|
| 진입 후보 공간 | `primitive_combo_memory_miner` + 활성 `template_miner` | ✅ 핵심 재사용 | roadmap/precursor·formula는 미배선 연구도구 — 필요 시 연결 |
| 청산 후보 공간 | lifecycle → `oracle_exit_rule_miner` → replay | ⚠️ 부분 재사용 | 고정 청산 baseline·시행수 장부·공용 게이트 연결 |
| 진입→청산 체이닝 | `strategy_search_exit_research` 파이프라인 | ✅ 이미 연결 | 정책 **동결·해시·패키지 조립**만 추가 |
| 공용 Evaluator | 실행 커널·`conditioned_eval`·`robustness_gate`·exit replay | ⚠️ 통합 필요 | 공통 입력·출력 계약 **신설** |
| 선택·deflation | 진입 경로 `robustness_gate`+`trial_ledger` | ⚠️ 진입에만 | 청산·시장상태 선택에도 동일 deflation |
| 시장상태 선택 | `roadmap/primitive_regime_selector_miner` | ⚠️ 미배선 | (③) 검증된 패키지 목록 입력 — 다음 단계 |
| 봉인 검증 | `sealed_split.json` + 일부 차단 | ⚠️ 부분 | 최종 패키지 1회 사용 + 소비 기록 |
| 단계별 스키마 | results·conditioned_yield·exit_rules·exit_replay | ✅ 있음 | 정책 카드·통합 패키지 스키마 추가 |
| **AlgorithmPackage** | 없음 | 🆕 신규 | EntryPolicy+ExitPolicy+provenance+evaluator 결과 |

→ **엔진(발굴·평가·게이트·deflation·봉인)은 다 있고, 신규는 3개: 카드 스키마 · 통합 Evaluator · ①→② 글루.**

## 4. 신규 ① — AlgorithmPackage 스키마 (데이터 카드, JSON)

```
AlgorithmPackage
├─ id · created_at · hash                    # 정책 내용 해시(재현·식별)
├─ scope { cluster_id, symbols[] }
├─ EntryPolicy   ★①에서 동결★
│   ├─ structure        : [[feature, op, quantile], ...] (combo) | template 상태기계
│   ├─ threshold_policy : "trailing_Nday_frozen_quantile"   # 재보정 규칙(동결)
│   ├─ refinement       : [regime_side, ...]  (refinement 어휘)
│   └─ entry_semantics  : "first_fire"
├─ ExitPolicy    ★②에서 동결★
│   ├─ rule             : [[feature, op, quantile], ...] (예: deep_imb < q05)
│   ├─ threshold_policy : "trailing_Nday_frozen"
│   └─ fallback         : fixed(target/stop/trail/timeout)  # 미발동 시 baseline
├─ refit         { window_days, step_days, cooldown }
├─ provenance                                  # 감사·deflation
│   ├─ candidate_space_size { entry, exit }     # deflation N
│   ├─ selection { metric, deflated_t, chosen_rank }
│   ├─ discovery_dates · evaluator_version · ledger_ref · engine_commit
└─ evaluator_result                            # 성과(종목별 기본)
    ├─ walk_forward : per_symbol{taker,bid,n,days,pos_days} + cluster_t
    ├─ sealed       : {taker, ...} | null       # 최종 검증(선택에 안 쓴 데이터)
    └─ verdict      : PASS / FAIL / UNVALIDATED
```

**설계 결정**: (a) 정책 = *구조 + 재보정 규칙*(문턱값 아님)을 동결 — walk-forward가 규칙대로 forward 재보정. (b) provenance에 candidate_space_size+deflated_t — 선택편향을 카드가 스스로 기록. (c) evaluator_result 종목별 기본 — pooled 착시 방지.

## 5. 신규 ② — 공용 Evaluator 인터페이스

```
evaluate(candidates, dates, frozen_entry=None) -> EvalResult
  입력:  candidates(①=진입 정책들 / ②=청산 정책들), dates, frozen_entry(②만)
  처리:  walk-forward 한 패스 — 매 스텝 창에서 정책 규칙대로 재보정 → 다음 날 "전 후보 일괄" 적용 → 누적
  출력:  per_candidate → per_symbol{taker,bid,n,days,pos_days}+cluster_t, candidate_space_size(deflation N)
```
- ①②가 동일 함수 사용. 흩어진 평가(커널·conditioned_eval·gate·replay)를 이 계약으로 통합.
- **비용 규율**: 후보마다 walk-forward 따로가 아니라 **한 패스에서 전 후보 일괄 채점**(채굴 엔진의 배치 평가 재사용).

## 6. 신규 ③ — ①→② 글루 (한 라운드)

```
run_round(cluster, train_dates, sealed_dates):
   ① cands = 진입후보열거(cluster)                        # combo miner 재사용
     r1 = evaluate(cands, train_dates)
     entry_policy = 최선선택(r1, deflation) → 동결·해시
   ② cands = 청산후보열거()                               # exit rule miner 재사용
     r2 = evaluate(cands, train_dates, frozen_entry=entry_policy)
     exit_policy = 최선선택(r2, deflation) → 동결·해시
   package = AlgorithmPackage(entry_policy, exit_policy, provenance, r2)
   package.sealed = evaluate([package], sealed_dates)      # 1회, 봉인 소비 기록
   return package
```

## 7. 불변 규율 (설계에 박힘)

- **인과성**: 문턱은 과거 창 동결(trailing/frozen). 순서 뒤섞기 금지. 국면 라벨은 과거만.
- **선택편향**: 전수 중 최선 선택 → deflated-t로 보정 + **봉인 기간(선택 미사용)** 최종 검증. 진입·청산 **양쪽** 적용.
- **정직성**: 성과는 **종목별** 기본(pooled/군집은 참고). no-queue 전제, PASS≠수익 병기.

## 8. 시범 운행 (설계 검증)

- microstructure 클러스터 3개 × `run_round` 1회씩 → 각 AlgorithmPackage 산출.
- 성과는 종목별 표. 봉인 검증 포함.
- 목적: **loop 골격이 실제로 돈다**를 확인(성과 유무보다 배관 검증 우선). 잘 돌면 그 위에 ③ feedback(↺) 얹기.

## 9. 재사용 모듈 요약

- 진입 발굴: `primitive_combo_memory_miner`, `template_miner`
- 청산 발굴: `oracle_exit_rule_miner`, `lifecycle_rows`, `oracle_exit_rule_replay`
- 평가/게이트: `no_queue_discovery_loop._simulate_exit`, `conditioned_eval`, `robustness_gate`, `walk_forward{,_exit}.py`
- deflation/봉인: `robustness_gate._deflated_threshold`, `trial_ledger`, `sealed_split.json`
- refinement: `refinement_vocabulary.py`
- 참고 패턴: `roadmap/primitive_precursor_fixed_eval.py`(동결 카드 평가), `roadmap/primitive_regime_selector_miner.py`(③용)
