# 연구 일지

정본 [`framework/`](../../framework/) 의 원장·검증을 심화한 기록이다. 관측·기여·정정을
시간순으로 남긴다.

숫자에는 전부 **어디서 잰 것인지**를 붙였다. 대부분은 임의의 스모크 조건으로 잰
배관 확인이지 연구 결과가 아니다. 그 구분을 흐리지 않으려고 매번 범위를 적었다.

---

## 지금 설정 (읽는 사람용)

일지는 시간순이라 중간에 바뀐 것이 많다. **현재 상태는 이렇다.**

```text
원장            Catalog feature 36개 전부 + 경로 분해 + 반사실 + 큐 + 종목-일 성격
                + 계좌 열(order_qty · executed_quantity · notional_krw · net_pnl_krw).
                열 수는 축과 문턱 격자에 따라 달라진다
예측 항목       6개 (v2). bid_move · fill_slippage · fill_rate ·
                fill_spread_selection · fill_opportunity_selection · loss_kind
                bid_move 는 왕복비용 기준 4구간(NEGATIVE/NEUTRAL/UNDER_COST/OVER_COST),
                평균으로 잰다. fill_slippage 는 POSITIVE 를 뺀 2값.
                낙관 지표를 같이 기록한다 (기록만, Agent 에게 안 보인다)
Agent 어휘      catalog.agent_vocabulary(). 조건 금지 9개를 뺀 feature 27개 × 13필드.
                observed 실측 범위(universe250 × 20260326, 249 케이스 · 1,014만 틱, 36개 전부)
                + threshold_policy (required_context·automatic_q_search 는 안 보냄)
검증            causal + DSL + 파라미터 격자 + path_prediction + 임계 규칙
자금·실행       알고리즘마다 초기 1천만원, 같은 알고리즘의 모든 종목이 공유한다.
                기본 fixed 는 매번 최대 100만원이고 주가로 나눈 수량의 소수점은 버린다.
                --portfolio-mode compound 는 주문 시점 평가자산의 10%.
                09:00 이상 15:20 미만. 종가 단일가 구간은 연속 체결로 계산하지 않는다
목적함수        원화 순손익 net_pnl_krw 하나. bps 는 거래 수익률·손실 진단으로만 남긴다.
                정합은 기록이며 선택에 개입하지 않는다
종목            --symbol 나열 또는 --all-stocks (날짜별 stock_batch 의 ST 전체).
                파일 부재·유효 호가 부족·체결 관측 부재는 universe.json 에 남긴다
OOS2            --oos2-start / --oos2-end 를 붙이면 Final 뒤에 동결 전략을 NAS 호가
                스냅샷으로 추가 평가한다. 결과는 07_oos2/
가설 분해       claims(원자 주장) + variants(같은 주장의 다른 표현, 기본 2~3개 강제.
                --variants-per-hypothesis 2|3|4 로 개수를 못 박을 수 있다).
                claim 의 feature 는 Catalog 이름 하나이거나 같은 순간 연산의 조합식.
                가설 하나가 variant 마다 전략 하나로 펼쳐진다. path_prediction 은
                가설 수준이라 variant 들이 공유한다
표현 다섯       LEVEL · PRE_ANCHOR_CHANGE · PERSISTENCE · SEQUENCE · COMPOSITE.
                서로 겹치지 않는다. COMPOSITE 은 여러 관측을 한 수량으로 합쳐 한 번 자른 것
임계 규칙       원시 feature 와 rolling_zscore 로 감싼 것만 절대 숫자를 받는다.
                나머지 가공값은 rolling_quantile 만
스프레드 문턱   설계 조건. 기본으로 항상 켠다 (25,30,40,45,50,60 bps → 비용 대비 비율로 덧댐).
                검증 대상이 아니다. 끄려면 --spread-floor-bps '' 
Optuna          파라미터 격자를 전수로 돈다. --trials-per-strategy 는 격자 상한
모델            gpt-5.6-luna · effort high · 타임아웃 900초 (기본값). gpt-5.4-mini 는 생성이
                900초를 넘겨 --agent-timeout 1800 이 필요하고 luna 보다 느리다 (관측 33)
Agent 메모리    지난 run 의 동결 unit. 항목 = run · unit · hypothesis(title·rationale·claims) ·
                expression · parameters · oos(체결·net·bid_move 예측/실제·적중) · 세 구간 양수 표시.
                출력 옆 agent_memory.json 에 run 마다 쌓이고 생성·정제(식 호출) Agent 가 읽는다.
                항상 켜짐. 이번 run 이 읽는 날을 거친 항목은 글에서 뺀다(파일에는 남음).
                세 구간 양수 unit 은 따로 목록. 계산만, 해석 없음.
                --memory-past-only 를 켜면 이번 run 첫날보다 앞선 항목만 (rolling·등록 run 용)
```

캠페인 다섯을 돌렸다. 1차·2차 `20260316~18`, 3차·4차 `20260323~25`, 5차 `20260330~0401`.
그 뒤 사전등록 2차 6 run (`0410~0427`), mini run (`0402·0403·0422·0423`). 프로필 측정일은 `20260326`.
rolling mini 5창(`0316~0420`, 관측 34)까지 돌려 실거래일 29일을 전부 한 번 이상 읽었다. 프로필 측정일 `0326` 은 R2 의 OOS 날이기도 하다.

코드 지문 `c3f11490` (55 파일), 실행 프로필 `CANONICAL_PORTFOLIO_V1` `d755e897`.
죽은 모듈 39개(12,131줄)를 지웠지만 실행 소스가 아니라 지문은 안 변했다. 그 뒤 계측 ·
`depth_ofi` numba · `mark()` 정리로 `420b9720` → `ea77749e` → `71787e78` → `c3f11490` 으로
바뀌었다 (관측 35). 셋 다 결과는 비트 동일하고 백테스트가 약 16% 빨라졌다.

**관측 34 까지의 run 은 이 지문이 아니다.** 그때는 `37683a73` (53 파일) 이었고,
15:30 까지 계산했으며 선택 점수가 `net_bps_total` 이었다. 계좌·자금, `--all-stocks`,
OOS2, 15:20 마감은 그 뒤에 들어왔다. 지난 결과를 새 코드로 다시 재면 숫자가 달라진다.

---

## 실행 절차 (다른 세션에서 돌릴 때)

모든 run 은 CLI 하나로 돈다. 사전등록 2차 6 run, mini run 전부 이 형태였다. 예외는
9/3 생성 A/B (`ab_split.py`, 프레임워크 함수만 부른 일회성 스크립트, 백테스트 없음).

```bash
cd /home/dgu/tick/proj_claude_tick_finance
python -m pytest framework/tests -q                            # 705 passed

U=ChatReport/07_executable_spec/spread_gate_pipeline_oos_20260903/universe250.json
SYM=$(python3 -c "import json;print(' '.join('--symbol '+s for s in json.load(open('$U'))['symbols']))")

python -m framework research \
  --output framework/Experiments/<이름>_<날짜> $SYM \
  --discovery-date 20260319 --validation-date 20260320 --final-date 20260326 --final-date 20260327 \
  --strategy-count 6 --model gpt-5.6-luna --effort high --agent-timeout 900 \
  --trials-per-strategy 54 --optuna-processes 3 --optuna-seed <시드> \
  --refinement-rounds 1 --refinement-max-proposals 1 --workers 6 \
  > <로그> 2>&1
```

- 안 줘도 되는 것: `--spread-floor-bps` (기본 25,30,40,45,50,60 항상 켬), `--memory`
  (기본 `--output` 옆 `agent_memory.json`, 항상 읽고 덧붙임). rolling 실험·등록 run 은
  `--memory-past-only` 를 켠다 — 이번 run 첫날보다 앞선 항목만 Agent 가 본다. `--trials-per-strategy 54` 는
  격자 상한이고 Agent 에겐 54 ÷ 문턱 6칸 = 9 로 알려준다.
- 250종목을 나열하는 대신 `--all-stocks` 를 주면 날짜별 stock_batch 의 ST 전체를 쓴다.
  고른 종목과 제외 사유는 `--output` 옆 `universe.json` 에 남는다.
- 메모리 씨앗을 새로 만들 때: `python -m framework memory --experiment DIR ... --out PATH`.
- 산출물: `00_research_context.json`(코드 지문·메모리 지문) → `01_knowledge_strategies.json` →
  `02_discovery/units/*/optuna_study.json` → `03_refinement/` → `04_frozen_strategies.json` →
  `05_validation/units/*/summary.json` → `06_final/units/*/summary.json` → `research_run.json`.
- 재개: 같은 `--output` 으로 다시 돌리면 study 신원이 맞는 단계는 건너뛴다. 종목·날짜·프롬프트가
  다르면 거부한다. 시작할 때 `run.lock` 을 잡으므로 같은 폴더로 두 번째 실행을 걸면 바로 실패하고,
  `research_run.json` 이 있는 완료된 폴더는 덮어쓰지 않는다. 중단된 run 을 저장된 Discovery 나
  동결 전략에서 이어 돌릴 때는 `python -m framework.workflows.resume_research`.
- 코드는 도는 run 이 없을 때 고친다 (Optuna 워커가 코드를 다시 읽는다).
  지문이 바뀌면 다음 등록은 새로.
- OOS 확증 주장을 하려면 CLAUDE.md 10번: 사전등록서를 `ChatReport/07_executable_spec/` 에 얼리고
  audit 을 통과시킨 뒤 판정규칙 그대로.

---

## 2026-09-02 · 시작점

정본 프레임워크를 읽고 나온 문제는 하나로 모였다.

> 프레임워크가 물을 수 있는 것이 `net_bps_total > 0` 하나뿐이다.
> 그것은 "벌었나" 이지 "가설이 맞았나" 가 아니다.

원장은 진입 틱의 feature 22개와 실현 손익만 남겼다. 그래서 손익이 어디서 왔는지,
못 산 것들은 어땠는지, 왜 못 샀는지를 물을 재료가 없었다.

### 깔고 가는 정책 세 가지

작업 도중 사용자가 명시했고, 이 일지의 나머지가 여기에 맞춰져 있다.

1. **스프레드 포획은 결함이 아니다.** BID1 지정가 매수 자체가 스프레드를 먹으러
   가는 구조다. 가설이 그것을 노렸거나 수식 조합의 결과가 그렇다면 정합이지
   오염이 아니다.
2. **mid 는 기준선이 아니다.** 아무도 그 가격에 거래하지 않고, 성격이 다른 두 큐를
   뭉갠다. 매수측과 매도측을 따로 봐야 한다. 지정가 전략의 반사실도 taker 가 아니다 —
   틱에서 수익을 내겠다면서 전부 시장가로 체결한다는 것은 성립하지 않는 전략이다.
3. **종목 쏠림은 결함이 아니다.** 같은 수식을 전 종목에 똑같이 적용했으므로 쏠림은
   종목 선택이 아니라 **수식이 잡은 구조**다. 종목별로 파라미터를 맞췄다면 다른 얘기다.

판단 기준은 하나다 — **장부 경로에서 나오는 현상이 가설과 정합하는가.**

### 용어

작업 도중 `축` 을 세 가지 뜻으로 섞어 쓴 적이 있다. 정리한 결과다.

| 말 | 뜻 | 코드 |
|---|---|---|
| **축** | 조건으로 자를 수 있는 feature | `catalog.guard_axes()` |
| **예측 항목** | 가설이 미리 답하는 여섯 질문 | `path_alignment.FIELDS` |
| **갈래** | 문제의 종류 (진입 / 청산 / 비용) | — |

`축` 은 저장소에 원래 있던 말이므로 그 뜻을 유지하고, 새로 만든 것에 다른 이름을
붙였다. 프롬프트의 `axes` 도 `prediction fields` 로 바꿨다 — Agent 가 Catalog 축과
헷갈릴 수 있는 자리였다.

---

## 만든 것

### 1차 — 원장에 기록을 더한다 (실행 의미 불변)

원장 열 **223 → 254**. 진입식·실행 규칙·손익 계산을 건드리지 않아서, 이전에 돌린
실행과 숫자가 그대로 비교된다. e2e 로 확인했다 (아래 관측 8).

| 무엇 | 열 |
|---|---|
| Catalog feature 전체 | 22 → 36 |
| 경로 분해 (매수측·매도측) | `fill_slippage_bps` `bid_move_bps` `ask_move_bps` `entry_spread_bps` `exit_spread_bps` |
| 미체결 반사실 | `counterfactual_net_bps` `_cohort` `_max_favorable_gross_bps` `_max_adverse_gross_bps` |
| 종목-일 성격 | `day_spread_bps_median` `day_tick_size_bps_median` `day_trade_tick_count` `day_mid_range_bps` |
| 진입 큐 상태 | `queue_ahead_at_post` `queue_remaining_at_end` `queue_consumed_share` |
| 호가 단위 | `tick_size_bps` |

`metric_report` 에 종목-일 블록 분포(`blocks`)가 붙었다.

### E — 가설이 경로를 미리 말하고 원장이 채점한다 (실행 의미 변경)

`framework/path_alignment.py`. 가설이 `path_prediction` 여섯 **예측 항목**을 내고,
재생 직후 같은 항목을 원장에서 뽑아 대조한다. 전부 원장 열과 1:1 이라 채점이 기계적이다.

첫 캠페인 뒤 셋을 교체했다 (관측 13). **아래가 현재(v2) 목록이다.**

```text
bid_move_bps                POSITIVE | NEGATIVE | NEUTRAL
fill_slippage_bps           POSITIVE | NEGATIVE | NEUTRAL
fill_rate                   HIGH | LOW
fill_spread_selection       MORE | SAME | LESS      체결 자리 vs 미체결 자리 스프레드
fill_opportunity_selection  MORE | SAME | LESS      체결 후 상승 vs 미체결 반사실
loss_kind                   PERSISTENT_ADVERSE | ROSE_THEN_LOST | MIXED
```

뒤의 셋은 비교형이라 데이터에서 뽑은 임계가 없다. 동률 밴드만 둔다.

임계는 모듈 상수로 고정했다. 결과를 보고 정하면 채점이 아니라 탐색이 된다.
`MOVE_DEAD_ZONE_BPS 1.0` / `SHARE_TIE_BAND 0.05` / `FILL_RATE_HIGH 0.2` /
`ALIGNED>=5` / `CONTRADICTED<=2`.

v1 이었던 `ask_move_bps` · `entry_spread_bps` · `dominant_cohort` 는 예측 항목에서
빠졌다. 원장에는 그대로 기록된다 — 진단에는 여전히 쓴다.

**정합은 선택에 개입하지 않는다.** Discovery 선택은 계속 `net_bps_total` 하나다.
채점이 선택을 바꾸면 무난한 예측을 쓸 이유가 생긴다.

생성 가설과 Refinement 제안 양쪽 모두 예측을 요구한다. Refinement 는 부모의
예측과 그것이 맞았는지를 함께 받는다.

---

## 관측

전부 스모크 조건이다. 연구 결과가 아니라 **새 열이 답을 준다는 증명**으로 읽는다.

### 1. 겉보기 gross 양수가 스프레드에서 왔다 — ⚠️ 폐기된 기준선

> **아래 숫자를 인용하지 않는다.** mid 를 기준선으로 잡은 분해인데, mid 는 아무도
> 거래하지 않는 가격이고 성격이 다른 두 큐를 뭉갠다. A 에서 bid/ask 분해로 교체했다.
>
> **남기는 이유**: 기준선을 잘못 잡으면 관측 자체가 틀린다는 사례다. 여기서
> "방향이 졌다" 고 읽었는데, bid·ask 를 갈라 보면 그 진술은 성립하지 않는다.
> mid 이동은 두 큐 평균의 이동일 뿐 "방향" 이 아니다.

`005930 / 20260316 / book_imbalance > 0.6`, 체결 24건. mid 기준 분해.

```text
gross 합 +18.3 = 방향 -59.6 + 진입 edge +45.6 + 청산 edge +32.3
                 ↑ 폐기된 값
```

방향(mid 이동)은 졌는데 스프레드로 메워 겉보기 gross 가 양수였다. 이 판별이
그전에는 불가능했다. **정책 1 에 따라 이것은 결함이 아니다** — 다만 가설이 방향을
주장했다면 그 가설은 틀린 것이다. 그 구분을 하려고 만든 열이다.

### 2. 반사실 기준을 바꾸니 결론이 뒤집혔다 — ⚠️ 앞선 보고가 틀렸던 사례

> **"미체결이 전부 음수" 라고 한 앞선 보고는 틀렸다.** 기준선이 taker(ASK1) 였고,
> 그러면 스프레드 한 폭을 얹고 시작해 거의 항상 음수가 나온다. 지정가 전략의
> 반사실을 시장가로 물은 것이다 — 아무도 돌리지 않을 전략을 기준선으로 삼았다.
>
> **남기는 이유**: 기준선 하나가 결론을 뒤집은 실측 사례다. 0% 와 6.5% 는 같은
> 원장에서 나온 값이고, 달라진 것은 "만약" 의 내용뿐이다.

3종목 / `20260316`, 미체결 678건. 같은 원장.

```text
ASK1 기준 (taker)      양수 0%     NET_RECOVERY   0건    ← 잘못된 기준선
BID1 기준 (게시가)     양수 6.5%   NET_RECOVERY  44건    ← 현재
```

taker 기준은 스프레드 한 폭을 얹고 시작해 거의 항상 음수가 나온다. 정책 2 대로
"내가 건 가격에 큐가 빠졌다면" 으로 물어야 한다.

### 3. bid/ask 분해 항등식이 성립한다
3종목 / `20260316`, 체결 29건. BID1 지정가 진입 기준.

```text
ASK1 지정가 청산  gross ~= slippage + entry_spread + ask_move   잔차 최대 0.0477 bp
                       ~= slippage + bid_move + exit_spread     잔차 최대 0.0482 bp
BID1 시장가 청산  gross ~= slippage + bid_move                  잔차 최대 0.0057 bp
```

### 4. 같은 bps 규칙이 종목마다 다른 규칙이 된다
5종목 / `20260316`, 중앙값.

```text
종목      가격      1틱bps  추적-30bp  비용23bp  스프레드
005930  186,900     5.35    5.61틱    4.30틱    1.00틱
000050    9,145    10.93    2.74틱    2.10틱    3.00틱
000020    6,085    16.43    1.83틱    1.40틱    2.00틱
005380  505,500    19.55    1.53틱    1.18틱    1.01틱
035420  217,750    22.96    1.31틱    1.00틱    1.00틱
```

추적선이 **1.31틱 ~ 5.61틱, 4.3배 차이**. 035420 은 한 호가만 밀려도 트리거이고
23bp 비용이 정확히 1틱이다. 005930 과 035420 은 가격이 비슷한데 호가 단위 구간
경계를 사이에 두고 100원 vs 500원이라 다른 규칙이 된다.

### 5. 미체결은 시간이 아니라 큐 길이 문제였다
3종목 / `20260316`, 미체결 678건.

```text
종료 사유    전부 cancelled_timeout (10초 만료)
앞 잔량      중앙값 4,355
10초 소진율  중앙값 0.2%
```

종료 사유는 "시간 만료" 인데 그 10초 동안 앞줄이 0.2% 밖에 안 줄었다. 대기 시간을
늘려서 될 문제가 아니다. 그전 원장에는 `cancelled_timeout` 한 단어뿐이라 이 구분을
할 수 없었다.

### 6. 종목 쏠림이 설명된다
5종목 / `20260316`.

```text
종목      그날스프레드  틱크기  체결틱수    체결  net합  체결시스프레드
005930        5.37     5.37   106,783     24   -534       5.37
005380       19.88     9.95    45,123      6   -177      19.76
035420       22.99    22.96    22,301      3   -137      22.88
000020       32.89    16.42       563      2    -79      41.11
000050       32.72    10.91       470      4    -80      43.73
```

005930 쏠림은 그 종목이 **가장 좁고 가장 활발**해서다. 정책 3 대로 이것은 수식이
잡은 구조다. 그리고 000020·000050 은 그날 평균보다 넓은 자리에서 체결되는데
005930·035420 은 평균 그대로다 — 종목마다 성격이 다른 체결이다.

### 7. 정합 채점이 갈라낸다 (v1 항목 기준)
3종목 / `20260316`. **같은 원장**에 두 가설을 대본 것.

> 이때는 v1 예측 항목이었다. 그중 셋이 나중에 죽은 질문으로 밝혀졌으므로(관측 13)
> 아래 점수 자체는 그대로 믿지 않는다. **장치가 갈라낸다** 는 것만 남는다.

```text
원장 관측  bid NEGATIVE · ask NEGATIVE · spread TYPICAL
           slippage NEUTRAL · cohort PERSISTENT_ADVERSE · fill_rate LOW

가설 A "매수 우위면 반등"    3/6  PARTIAL
가설 B "눌린 자리를 산다"    6/6  ALIGNED
```

이 수식의 net 은 음수다. 즉 가설 B 는 `정합 O · 수익 X` 칸이다 — 현상은 맞는데
비용을 못 넘는 경우이고, 그전에는 보이지 않던 칸이다.

**주의**: 가설 B 는 데이터를 보고 쓴 것이다. 실제 흐름에서는 Agent 가 미리 쓴다.
이것은 **대조 장치가 갈라낸다**는 증명이지 Agent 가 잘한다는 증거가 아니다.

### 8. 실행 의미가 안 바뀐 것을 확인했다
CLI 전 구간 e2e, 2종목 × 각 구간 1일.

```text
A~D 적용 전   Validation net -796.8 · Final net -418.7
A~D 적용 후   Validation net -796.8 · Final net -418.7
```

소수점까지 같다. 원장에 기록만 늘었다.

### 9. 총 순이익을 만드는 것은 체결뿐이다
틱상위 500 우주 표본 40종목 / `20260316`.

```text
체결 606건 · net 합 -14,619bp
  이긴 체결  134건    +5,629bp
  진 체결    472건   -20,248bp   평균 -42.9bp · 최악 -153bp
  하위 10%(47건)이 전체 손실의 22%
미체결 10,162건 — 손익 0
```

`FILLED_ONLY` 렌즈가 정당한 이유다. 행 수로는 체결이 5.5% 지만 손익 기여는 100% 다.

### 10. 종목 우주와 처리량
`20260316~18` 공통 ST 종목 2,659개 (`stock_batch` 의 `asset_type == "ST"`, ETF·ETN 제외).

```text
틱 상위 500  전체 틱의 74.2%    1회 재생 37.6분 (worker 8)
틱 상위 250  상위 500의 75.9%   1회 재생 28.6분 추정
무작위 40종목                    종목-일당 0.39초
틱상위 40종목                    종목-일당 4.51초   ← 12배
```

**주의**: 이 추정은 헐거운 조건(`book_imbalance > 0.55`, 40종목에 결정 11,014건)으로
잰 것이라 실제 캠페인보다 훨씬 무겁다. 실제 Agent 전략은 임계가 빡빡해 신호가 적다
(관측 12 참고).

### 11. Agent 가 예측을 설계대로 쓴다
`gpt-5.6-luna` / effort `high` / 프롬프트 14,686자. 단발 프로브 1회, 45초 응답.

```text
KS001 Order-flow continuation     bid POSITIVE · spread TYPICAL · NET_RECOVERY
KS002 Wide-spread supported fade  bid NEUTRAL  · spread WIDER   · COST_INSUFFICIENT
```

두 예측이 서로 다르고 각자의 아이디어와 맞는다. 특히 KS002 는 스프레드 포획 가설이라
`bid_move: NEUTRAL` 을 골랐고, `COST_INSUFFICIENT` 을 스스로 예측했다 — "오르긴 하는데
23bp 를 못 넘을 것" 이라는 불리한 방향의 반증 가능한 주장이다. 프롬프트에 박은
"no preferred answer / capturing the spread is legitimate" 가 실제로 작동했다.

### 12. 첫 캠페인 — 장치가 net 과 중복이 아니다

Agent 를 붙인 첫 전 구간 실행이다. 이 장치를 만든 뒤 처음으로 "Agent 가 실제로
어떻게 쓰는가" 를 본 것이다.

```text
우주   틱상위 250종목 (ST, ETF·ETN 제외)
날짜   D 20260316 · V 20260317 · F 20260318
모델   gpt-5.6-luna · effort high · 타임아웃 600s
탐색   trial 2 · 프로세스 2 · seed 1729
정제   라운드 1 · 제안 1 · population 둘 다
소요   25분 (10:24~10:49). 추정 11시간이 크게 빗나갔다
Agent  호출 9번(생성 1 + 정제 4분기 × 2) 전부 한 번에 통과, repair 0회
결과   FINAL_COMPLETE · 동결 6개(부모 2 + 자식 4) · 거절 0
```

#### Final 구간

```text
후보                        net      체결   미체결   정합
LT001                      -663       74     542   1/6 CONTRADICTED
LT001__R01__AD01        -34,306    1,916   3,057   1/6 CONTRADICTED
LT001__R01__FO01           -376       26       9   1/6 CONTRADICTED
LT002                   -15,084      962   3,670   2/6 CONTRADICTED
LT002__R01__AD01        -55,223    2,467   6,285   2/6 CONTRADICTED
LT002__R01__FO01         -1,480      212     758   4/6 PARTIAL
```

Validation 도 같은 순위와 같은 verdict 다 (`LT002__R01__FO01` 만 3/6 PARTIAL).

#### 판정 기준

**기준 1 — verdict 가 갈리나: 겨우.** 6개 중 5개가 `CONTRADICTED`, 1개가 `PARTIAL`.
갈리긴 했으나 얇다.

**기준 2 — net 과 중복이 아닌가: 그렇다.** 이번 실행의 핵심 결과다.

```text
LT001__R01__FO01    net   -376   1/6 CONTRADICTED
LT002__R01__FO01    net -1,480   4/6 PARTIAL          net 은 4배 나쁜데 정합은 낫다
LT001               net   -663   1/6 CONTRADICTED
```

`net` 순서와 `verdict` 순서가 뒤집힌다. verdict 가 net 의 재탕이 아니라는 직접
증거다. 장치가 정보를 더한다는 뜻이고, `수익 O` 가 하나도 없어도 성립했다.

**기준 3 — 무난한 답으로 도망갔나: 아니다.** 동결 6개 × 6항목 = 36칸 중
`NEUTRAL`/`TYPICAL` 이 8칸, **22%**. 후보당 평균 1.3항목만 무난하고 나머지는 뚜렷한
주장이다. 값 분포는 `POSITIVE` 9 · `NEUTRAL` 7 · `NET_RECOVERY` 4 · `WIDER` 3 ·
`HIGH` 3 · `LOW` 3 · `NEGATIVE` 2 · `NARROWER` 2 · 나머지 3.

**기준 4 — 4분면: 아래 줄만.** net 이 전부 음수라 `수익 O` 칸이 비었다. 예상대로였고,
그래서 기준 2 가 판정을 대신했다.

#### 항목별 적중 — 이번 실행의 실질적 소득

> v1 항목 기준이다. 여섯 중 셋이 죽은 질문이었음을 이 표에서 발견했다 (관측 13).

```text
fill_rate            4/6      ┐
entry_spread_bps     3/6      ├ 체결 환경   7/18 = 39%
fill_slippage_bps    3/6      ┘
bid_move_bps         1/6      ┐
ask_move_bps         0/6      ├ 진입 후 방향 1/18 = 6%
dominant_cohort      0/6      ┘
```

**Agent 는 "어디서 체결될지" 는 어느 정도 맞히고 "그 뒤 가격이 어디로 갈지" 는
못 맞힌다.** 무작위 기준(3지선다 33%, 4지선다 25%)과 견주면 앞쪽은 그럭저럭이고
뒤쪽은 무작위보다도 나쁘다.

`dominant_cohort` 0/6 이 특히 뚜렷하다. 6개 중 4개가 `NET_RECOVERY` 를 예측했는데
실제는 전부 `PERSISTENT_ADVERSE` 였다.

"가설이 틀렸다" 가 아니라 **"가설의 어느 부분이 틀렸다"** 가 나왔다. 이것이
`net` 하나로는 절대 나오지 않는 정보다.

#### 유일한 PARTIAL 이 말하는 것

```text
LT002__R01__FO01   (FILLED_ONLY 렌즈에서 나온 제안)
  bid_move      NEUTRAL       -> NEUTRAL              O
  entry_spread  WIDER         -> WIDER                O
  fill_slippage NEUTRAL       -> NEUTRAL              O
  fill_rate     HIGH          -> HIGH                 O
  ask_move      NEUTRAL       -> NEGATIVE             X
  dominant_cohort NET_RECOVERY -> PERSISTENT_ADVERSE  X
```

체결에 관한 네 항목을 전부 맞히고 진입 후 결과 두 항목을 틀렸다. "넓은 호가에서 자주
체결된다" 는 맞았고 "그래서 회복한다" 가 틀렸다. 항목별 적중이 말하는 패턴이 후보
하나에서 그대로 보인다.

net 이 5개 중 두 번째로 낫지만 체결이 212건이라 규모가 작아서다. 그 자체로는
의미를 두지 않는다.

### 13. 예측 항목 여섯 중 셋이 죽은 질문이었다

관측 12 의 항목별 적중(`ask_move` 0/6, `dominant_cohort` 0/6)이 왜 나왔는지 파고든
결과다. 같은 12개 후보(Validation·Final 각 6)에서 관측이 어떻게 분포하는지 셌다.

```text
                    관측                            상태
ask_move_bps        NEGATIVE 12 / 12                고정
entry_spread_bps    WIDER 11 · TYPICAL 1            거의 고정
dominant_cohort     PERSISTENT_ADVERSE 11 · 1       거의 고정
────────────────────────────────────────────────────────────
bid_move_bps        NEGATIVE 10 · NEUTRAL 2         갈림
fill_slippage_bps   NEUTRAL 8 · NEGATIVE 4          갈림
fill_rate           HIGH 10 · LOW 2                 갈림
```

**고정된 항목은 가설을 구분하지 못한다.** 어떤 진입식을 넣어도 관측이 같은 값이라,
맞혀도 우연이고 틀려도 정보가 아니다. 셋 다 진입식이 아니라 **실행 규칙이 정하는 값**
이었다.

```text
ask_move NEGATIVE      BID1 지정가는 누가 나에게 팔아야 체결된다.
                       체결됐다는 것이 이미 매도 압력을 뜻한다.
entry_spread WIDER     스프레드가 넓으면 큐가 짧아 잘 체결된다.
                       체결됐다는 사실 자체가 넓은 자리를 골라낸다.
cohort PERSISTENT      NET_RECOVERY 최대 28% vs PERSISTENT 평균 52%.
                       최빈이 될 수 없다.
```

`dominant_cohort` 는 한 겹 더 나쁘다. 이기는 가설은 `NET_RECOVERY` 라 답할 수밖에
없는데(“내 전략은 진다” 라고 쓸 수 없으므로) 관측은 거의 확실히 `PERSISTENT_ADVERSE`
다. **정직할수록 반드시 틀리는 질문**이었다. 0/6 은 우연이 아니라 필연이다.

Agent 잘못이 아니라 질문 설계가 틀렸다.

#### 교체 — 비교형으로 (`path_alignment` v2)

임계를 이번 데이터에서 뽑으면 그 데이터에 맞춘 채점이 된다. 발굴 구간에서 임계를
고르는 것과 같은 문제다. 그래서 **전부 비교형**으로 만들었다 — “A 가 B 보다 큰가”
에는 뽑을 임계가 없고 동률 밴드만 있으면 된다.

```text
fill_spread_selection       체결 자리 스프레드 vs 미체결 자리    MORE|SAME|LESS
fill_opportunity_selection  체결 후 최대 상승 vs 미체결 반사실   MORE|SAME|LESS
loss_kind                   진 체결이 한 번도 안 올랐나          PERSISTENT_ADVERSE
                            올랐다 잃었나                        |ROSE_THEN_LOST|MIXED
```

같은 12개 후보로 재보니 여섯 전부 갈린다.

```text
fill_spread_selection       MORE 4 · SAME 6 · LESS 2
fill_opportunity_selection  LESS 7 · SAME 4 · MORE 1
loss_kind                   PERSISTENT 8 · MIXED 3 · ROSE_THEN_LOST 1
```

`fill_opportunity_selection` 이 `LESS` 로 쏠린 것은 **체결된 것이 못 체결한 것보다
덜 올랐다**는 뜻이다. 기회 단위의 역선택이고, `fill_slippage`(체결 시점 가격 이동)와
다른 층위다. 이 항목이 없으면 볼 수 없었다.

#### 만들다 기각한 후보 둘

그럴듯해 보여도 실행 규칙이 정해버리는 값이 많다. 재보고 걸렀다.

```text
"체결 후 스프레드가 벌어지나?"   음수 11/12   → 또 고정
"청산이 지정가로 되나?"          우세 12/12   → 또 고정
```

**질문을 만들 때마다 갈리는지 먼저 재는 절차**가 필요하다는 것이 이번의 소득이다.

#### 주의

이번 캠페인은 항목 설계에 썼다. 그 정합 점수(관측 12)를 판정 근거로 쓰지 않는다.
같은 데이터로 질문을 고르고 그 질문으로 채점하면 발굴 구간에서 임계를 고르는 것과
같은 문제가 된다. 새 항목으로 **다음 캠페인**을 돌려야 채점이다.

### 14. Refinement 효능이 렌즈로 갈린다 (관측 15 에서 정정됨)

1차 캠페인의 Discovery net 으로 자식이 부모보다 나았는지 셌다.

```text
분기                        부모 net      자식 net        차이
LT001::ALL_DECISIONS         -1,233      -37,322     -36,090   악화
LT001::FILLED_ONLY           -1,233         -812        +421   개선
LT002::ALL_DECISIONS        -21,732      -54,929     -33,197   악화
LT002::FILLED_ONLY          -21,732       -4,503     +17,229   개선
```

**개선 2/4 인데 우연이 아니다. 렌즈로 완전히 갈린다.**

> 정정: 표본 4개짜리 결론이었다. 2차 캠페인 11개에서는 재현되지 않았다.
> 관측 15 를 보라.

`net_bps_total` 은 합이라 체결 수에 비례하는데, 두 렌즈가 정반대로 민다.

```text
ALL_DECISIONS   장부의 92%가 미체결 → "체결이 안 되는 것이 문제" 로 읽힘
                자식 체결 64 -> 1,916건 (30배). 건당 손실이 비슷한데 건수가 늘어
                합이 폭발한다.
FILLED_ONLY     장부 100%가 체결   → "산 것들이 왜 졌나" 로 읽힘
                자식 체결 64 -> 26건. 진입이 좁아지고 합이 개선된다.
```

정합도 같은 방향이었다 — 부모 `LT002` 2/6 에서 `FILLED_ONLY` 자식만 4/6 으로 올랐고,
`ALL_DECISIONS` 자식은 그대로였다.

#### 다만 거래 감소와 구분되지 않는다

`LT001::FILLED_ONLY` 는 체결이 64 -> 26건(60% 감소)인데 손실도 34% 줄었다. 프롬프트가
이것을 경쟁 설명으로 경고하고 Agent 도 글에서 인정했지만, **`net_bps_total` 목적함수는
이 구분을 하지 못한다.** 거래를 줄이기만 해도 목적함수가 좋아진다.

관측 12 에서 짚은 목적함수의 약점(총합이라 체결 수에 비례)이 실제로 드러난 자리다.

### 15. 2차 캠페인 — 라운드 2 효과는 확실, 렌즈 갈림은 재현 안 됨

v2 예측 항목으로 처음 채점한 실행이다.

```text
우주   틱상위 250종목 · D 20260316 · V 20260317 · F 20260318
설정   전략 3 · 라운드 2 · 제안 1 · population 둘 다 · trial 2
결과   FINAL_COMPLETE · 동결 14 (부모 3 + 자식 11) · 거절 0
       한 분기(KS002::FILLED_ONLY 라운드 2)가 후보를 못 냈다
소요   약 3시간 (1차 25분). 이번 전략들이 결정을 훨씬 많이 냈다 —
       1차 LT001 결정 397건 vs 2차 KS002 결정 49,019건
```

#### Agent 가 v2 항목에 어떻게 답했나

```text
bid_move_bps                POSITIVE 13 · NEUTRAL 1        <- 예측이 거의 고정
fill_slippage_bps           NEUTRAL 9 · NEGATIVE 3 · POSITIVE 2
fill_rate                   LOW 7 · HIGH 7                 <- 완전히 갈림
fill_spread_selection       SAME 10 · MORE 3 · LESS 1
fill_opportunity_selection  MORE 7 · LESS 7                <- 완전히 갈림
loss_kind                   MIXED 7 · ROSE_THEN_LOST 4 · PERSISTENT 3

무난한 답(NEUTRAL/SAME) 20/84 = 24%  (1차 22%)
```

**다섯은 잘 갈리는데 `bid_move_bps` 가 새 죽은 항목이 됐다.** v1 의 셋과 성격이
다르다 — 그때는 **관측**이 고정이었고 지금은 **예측**이 고정이다. LONG 가설이
"안 오른다" 고 쓸 수는 없기 때문이다. `dominant_cohort` 를 뺀 것과 같은 구조가
다른 항목에서 재발했다.

#### verdict 분포

```text
Final   CONTRADICTED 9 · PARTIAL 4 · NOT_MEASURABLE 1
Val     CONTRADICTED 10 · PARTIAL 3 · NOT_MEASURABLE 1
```

1차(6개 중 1개만 달랐음)보다 분포가 생겼다. `ALIGNED` 는 아직 0개다.
`NOT_MEASURABLE` 은 체결 0건인 후보다.

#### 라운드 2 가 라운드 1 보다 나은가 — 그렇다

```text
라운드 1   후보 6 · 합계 개선 4/6 · 건당 개선 4/6
라운드 2   후보 5 · 합계 개선 5/5 · 건당 개선 3/5

KS001  -44,006 -> R01 -42,220 -> R02  -5,567
KS002  -19,417 -> R01 -31,653 -> R02  -2,070   (R01 악화, R02 회복)
KS003  -29,626 -> R01 -25,368 -> R02  -5,297
```

세 계보 모두 라운드 2 에서 크게 개선했다. 다만 체결도 같이 줄었고(3,246 -> 311)
건당 개선은 3/5 라 합계만큼 명확하지 않다.

#### 관측 14 정정 — 렌즈 갈림이 재현되지 않았다

```text
              합계 개선   건당 개선
ALL_DECISIONS    5/6        3/6
FILLED_ONLY      4/5        4/5

1차(표본 4)   ALL_DECISIONS 0/2 · FILLED_ONLY 2/2
```

**1차의 "렌즈로 완전히 갈린다" 는 표본 4개짜리 결론이었고 11개에서는 사라졌다.**
관측 14 를 그대로 믿으면 안 된다. `FILLED_ONLY` 가 건당 기준으로 약간 나은 경향은
남지만 4/5 vs 3/6 은 표본 차이로 설명 가능한 폭이다.

#### 정합과 건당 손익이 같은 방향으로 움직이는 경향

```text
후보                  Final net   건당    정합
KS003__R01__FO01           -167   -0.2   3/6 PARTIAL
KS002__R02__AD01         -2,070   -6.2   3/6 PARTIAL
KS003__R02__AD01         -5,297   -7.7   3/6 PARTIAL
KS001                   -44,006  -13.6   0/6 CONTRADICTED
```

`KS003__R01__FO01` 은 건당 -0.2bp 로 23bp 비용을 거의 넘길 뻔했다. 상관이 완벽하지는
않다 (`KS003` 은 3/6 인데 건당 -13.0).

**이것을 근거로 주장하지 않는다.** 이번 캠페인은 v2 항목을 고른 데이터와 같은
종목·같은 날짜다. 항목 선택이 이 데이터를 봤으므로 일반성을 말할 수 없다.

### 16. Agent 어휘가 카탈로그의 절반만 전달하고 있었다

2차 캠페인이 도는 동안 Agent 경계를 코드로 뜯어보다 찾았다. 넷이 겹쳐 있었다.

#### 결함 1 — 관측 범위를 안 주면서 숫자를 박으라고 시킨다

`catalog.agent_vocabulary()` 는 feature 마다 실제 관측 범위를 갖고 있고, docstring 에
경고까지 적혀 있다.

> `observed` 는 profile 에서 붙인다. **범위를 모르면 Agent 가 임계를 정의역 밖에 두어
> 조건이 항상 참이거나 항상 거짓이 된다** (실측: 비율 feature 에 `>= -15`).

그런데 `_catalog_context()` 가 `profile=None` 으로 부르고, 남은 것마저 손으로 만든
7필드 목록으로 덮어쓴다. **두 번 버린다.**

실제 영향:

```text
mid_return_20t_bps > 0.5              관측 p1=-40 · p99=+41 → 사실상 "0보다 크면"
book_imbalance_velocity > 0.05        관측 p1=-1.28 · p99=1.27 → 필터 효과 없음
ask_best_price_drop_count_50t > 0.9   정수 count [0,28] → 정수인 줄 알았으면 >=1
```

#### 결함 2 — 생성과 정제가 다른 어휘를 받는다

```text
생성  free_research._catalog_for_agent()   손수 7필드 (키 이름 description)
정제  refinement._catalog_context()        손수 7필드 (키 이름 observable_description)
```

`agent_vocabulary` docstring 이 또 경고한다.

> **손으로 적으면 안 된다.** 구 구조에서 두 번 다 손으로 적은 목록에서 사고가 났다 —
> 실행되지 않는 이름을 줬고, 인자의 허용값을 틀렸다.

지금 두 곳 다 손으로 적고 있다. 같은 사고가 세 번째로 준비된 상태였다.

#### 결함 3 — `threshold_policy` 를 무시한다

카탈로그가 feature 마다 "이 임계 종류만 허용" 을 갖고 있는데 전달되지 않는다.
실측으로 **9개 전략 중 5개가 이 규칙을 어겼다.**

```text
LT001 생성        microprice_dev_bps > UNRESOLVED   derived_duplicate
LT002 생성        spread_bps > UNRESOLVED           derived_input_only
KS003 생성        spread_bps > UNRESOLVED           derived_input_only
LT002__R01__AD01  spread_bps > 0.95 + microprice_dev_bps < 0.0
LT002__R01__FO01  microprice_dev_bps >= 0.5
```

`spread_bps > 0.95` 는 그날 스프레드 중앙값이 종목별 5~33bp 이므로 거의 전부 통과다.
필터라고 걸어놓고 아무것도 안 거른 조건이었다.

#### 정책의 중복 주장은 사실이다 (실측)

005930 / 20260316 / 193,602틱으로 확인했다.

```text
queue_imbalance_best   book_imbalance 와 Spearman 1.000000, 단조 위반 0%
microprice_dev_bps     book_imbalance/2 x spread_bps 와 절대오차 0.000000
spread_to_round_trip_cost_ratio   spread_bps / 23.0, 상관 1.000000
```

#### 결함 4 — Agent 가 연산자를 거의 안 쓴다

9개 전략(생성 5 + 정제 4)의 연산자 사용을 셌다.

```text
primitive 38 · compare 36 · all 10 · persistence 5
compare_values 1 · rolling_mean 1 · sequence 1 · absolute 1

조합 연산자를 쓴 전략 3/9. 그것도 각각 1번씩
```

26개 연산자를 다 줬는데 실제로 쓰는 것은 4~5개다. **`all[ compare(primitive, 숫자) ]`
패턴이 압도적이다.** `rolling_zscore` 를 아무도 안 썼는데, 그것이 "종목마다 스케일이
다르다" 문제의 정공법이다.

짚이는 원인 셋 — 관측 범위를 안 줘서 정규화의 필요를 못 느낌 · 프롬프트의 완성 예시가
단순비교 하나뿐 · 정제는 새 UNRESOLVED 를 못 써서 조합의 스케일을 감 잡기 어려움.

이 때문에 "중복 feature 는 빼도 직접 조합하면 된다" 는 논리가 약해진다. 이론적
가용성이지 실질적 가용성이 아니다.

### 17. 지우려던 코드가 지금 만드는 것의 앞선 구현이었다

정본 `framework/` 의 죽은 코드를 정리하려고 재보니 이랬다.

```text
소스 94개 · 1,986 KB
  CLI 도달        48개 · 1,339 KB
  테스트만 닿음    40개 ·   646 KB  = 33%
  어디서도 안 닿음  6개 ·     1 KB  (__init__.py)
```

646 KB 는 `FeatureProfile → Evidence → Hypothesis → Grounding → Validation` 옛
파이프라인 한 벌이다. 테스트 274개 중 161개(59%)가 그것을 검사한다.

지우기 전에 큰 것 셋을 읽었고, **우리가 지금 만들고 있는 것의 앞선 구현이 나왔다.**

#### `agents/hypothesis.py` — tool 사용을 검증한다

```python
_price_path_tool_usage()               Agent 가 실제로 tool 을 불렀는지 기록
_path_observations_match_tool_reads()  응답에 쓴 관측이 실제로 읽은 경로인지 대조
_loss_ledger_tool_usage()              손실 장부 tool 도 같은 처리
_loss_observations_match_tool_reads()
```

주석: **"실제 MCP 경로 조회만 가설의 경로 관측으로 인정한다"**

거절 사유가 이렇게 나간다 —
`"PROFIT path_observations가 실제 get_price_path MCP 경로가 아니다: {path_id}"`

E6(원장 조회 tool)을 논의하면서 "무엇을 물어봤는지가 남으면 근거를 봤는지 알 수 있다"
고 했는데, 앞선 세대는 거기서 멈추지 않고 **거절 사유로** 만들었다.

#### `grounding.py` — 주장을 종류별로 쪼개고 자기 초안을 감사한다

```text
PASS 1  가설을 atomic claim 으로 분해. 하나의 주장이 관측·해석·예측을 섞으면 안 된다
PASS 2  OBSERVABLE_STATE claim 마다 catalog feature 를 대응. 방향 보존
audit   같은 역할이 자기 초안을 감사한다 ("You are the same role, not a judge")
```

감사 항목이 **오늘 우리가 겪은 것들과 정확히 겹친다.**

```text
"임계·컷·실행 규칙이 끼어들었나"          <- spread_bps > 0.95
"중복 family 를 독립 근거로 썼나"          <- microprice_dev_bps 중복 사용
"한 문장에 관측·해석·예측이 섞였나"        <- rationale 이 자유 문장
"예측을 OBSERVED 로 표시했나"              <- dominant_cohort 를 관측 자리에 넣은 것
"미래 결과 정보로 대응을 골랐나"
"프록시를 직접 관측으로 취급했나"
```

#### 세 층위가 겹치지 않는다

```text
앞선 세대 grounding    말 <-> 식      이 수식이 그 가설을 표현하나      구조
앞선 세대 tool 대조     주장 <-> 조회   봤다는 것을 진짜 봤나            근거
우리 path_alignment    가설 <-> 장부   그 가설이 말한 일이 일어났나      결과
```

#### 현재 파이프라인에는 grounding 이 없다

확인했다 — `framework.grounding` · `agents.grounding` · `stages.grounding_stage` 모두
현재 CLI 경로에서 로드되지 않는다. artifact 종류에도 `grounding_set` 이 없다.

설계 의도이기는 하다. 옛 흐름은 자연어 가설을 실행식으로 옮기는 단계가 필요했지만,
지금은 Agent 가 처음부터 DSL 을 쓴다. `free_research.py` 첫 줄에도 Grounding 이
입력이 아니라고 적혀 있다.

**다만 구멍이 하나 생겼다.** Agent 가 한 응답에 `rationale`(자유 문장)과
`entry_expression`(DSL)을 함께 쓰는데, **둘이 서로 맞는지 아무도 보지 않는다.**
말은 "매도 소진 반등" 인데 식은 매수 우위를 자르고 있어도 통과한다.

`path_prediction` 이 일부를 메운다 — 가설이 "반등한다" 고 했으면 `bid_move: POSITIVE`
를 예측할 것이고 안 그러면 정합이 떨어진다. 그러나 우회 검증이라 약하다. 식이
엉뚱해도 예측이 우연히 맞을 수 있다.

#### 그래서 삭제를 보류했다

오늘만 해도 `agent_vocabulary` 의 경고(손으로 적지 마라 · 관측 범위를 줘라)가 앞선
세대가 남긴 교훈이었고, 우리는 그것을 무시하고 있다가 뒤늦게 발견했다(관측 16).
646 KB 안에 그런 것이 더 있을 수 있다.

**읽고 나서 지워도 늦지 않다.** 남은 것은 `modules/direct_evidence.py`(93 KB) 다.

### 18. 3차 캠페인 — 안 본 날. 항목의 일반성 확인, 양수 하나

어휘·검증 개선(관측 16) 뒤 첫 실행이고, **날짜를 바꾼 첫 실행**이다.

```text
우주   틱상위 250종목 (2차와 동일)
날짜   D 20260323 · V 20260324 · F 20260325   <- v2 항목을 고를 때 안 본 날
설정   전략 3 · 라운드 2 · 제안 1 · trial 2 · luna high (2차와 동일)
결과   FINAL_COMPLETE · 동결 15 (부모 3 + 자식 12) · 거절 0 · 무효 0
       분기 6개가 라운드 1·2 모두 후보를 냄. repair 호출 0회
소요   약 2시간
```

#### v2 예측 항목이 안 본 날에도 갈린다 — 확인

이번 캠페인의 가장 중요한 질문이었다. 관측 13 에서 "항목을 고른 데이터와 채점하는
데이터가 같다" 는 단서를 달아 뒀는데, 그것이 풀렸다.

```text
                            안 본 날(20260324, 15개)   본 날(20260317, 12개)
bid_move_bps                NEG 11 · NEU 4             NEG 10 · NEU 2
fill_slippage_bps           NEU 8 · NEG 7              NEU 8 · NEG 4
fill_rate                   HIGH 8 · LOW 7             HIGH 10 · LOW 2
fill_spread_selection       LESS 8 · SAME 6 · MORE 1   SAME 6 · MORE 4 · LESS 2
fill_opportunity_selection  LESS 9 · SAME 5 · MORE 1   LESS 7 · SAME 4 · MORE 1
loss_kind                   PERSIST 12 · MIXED 3       PERSIST 8 · MIXED 3 · ROSE 1
```

여섯 전부 갈린다. `fill_slippage_bps` 와 `fill_rate` 는 오히려 더 고르게 갈렸다.

`fill_spread_selection` 은 날에 따라 방향이 뒤집혔다(본 날 MORE 쪽, 안 본 날 LESS 쪽).
`fill_opportunity_selection` 은 두 날 모두 LESS 우세다 — **체결된 것이 못 체결한 것보다
덜 오른다**. 기회 단위 역선택이 날짜에 안 흔들리는 구조적 성질일 가능성이 있다.

#### 조합 연산자가 늘었다 — 예시 없이 문제만 서술한 것이 통했다

```text
1·2차   3/9 (33%), 각각 1번씩
3차     생성 2/3, 자식 대부분이 rolling_zscore 를 씀
        + rolling_mean · compare_values · sequence · persistence · crossover
```

`rolling_zscore` 를 아무도 안 쓰던 것이 이번에 주력이 됐다. 그것이 "종목마다 스케일이
다르다" 의 정공법이다.

```text
LT001__R02__FO01  all[book_imbalance > 0.0 ·
                      지속(rolling_zscore(ofi_cks_1) > 0.0, w20) ·
                      rolling_zscore(vol_flow) > 0.0]
LT003__R01__FO01  bid_depth_total_5 > ask_depth_total_5   <- compare_values. 절대 임계가 아니다
LT003__R02__AD01  minute_of_session <= 120                <- 원장 36개 확장으로 어휘에 들어온 feature
```

예시를 주지 않고 문제만 서술한 결정(관측 16 의 6번)이 옳았다는 증거다. 다만 표본이
하나이고, 어휘 개선과 예시 제거를 같이 했으므로 **둘 중 무엇의 효과인지는 못 가른다.**

#### 규칙 위반 0건

생성 3개 · 자식 12개 모두 임계 규칙을 지켰다. 지금까지 9개 중 5개가 어기던 것이다.
`spread_bps` 원값 조건이 사라지고 `spread_to_round_trip_cost_ratio` 가 자리를 잡았다.

#### 말과 식이 여전히 맞는다

생성 3 + 자식 8 을 읽었다. 어긋난 것이 없다. 누적 표본 16개(1·2차 8 + 3차 8)에서 0건이다.

```text
말  "매수측 깊이가 매도측보다 두껍고, 깊은 호가 불균형이 양수이며 microprice 흐름 개선"
식  bid_depth_total_5 > ask_depth_total_5 · deep_depth_imbalance_6_10 > 0.0 ·
    지속(rolling_zscore(microprice_velocity) > 0.0, w5)
```

Grounding 이 없어도 지금 구조에서는 번역 오류가 안 난다는 근거가 하나 더 쌓였다.
사람이 읽은 판정이라는 한계는 그대로다.

#### 결과 — 양수가 하나 나왔다

```text
후보                  Final net    체결    건당    정합
LT002__R01__AD01          +567     392    +1.4   3/6 PARTIAL
LT002__R01__FO01          -210     108    -1.9   3/6 PARTIAL
LT002                     -244      39    -6.2   3/6 PARTIAL
LT002__R02__FO01          -375     312    -1.2   3/6 PARTIAL
LT002__R02__AD01        -1,301     320    -4.1   3/6 PARTIAL
LT003                  -57,046   2,821   -20.2   0/6 CONTRADICTED
LT001__R02__FO01       -66,353   3,218   -20.6   1/6 CONTRADICTED
```

**`LT002__R01__AD01` 이 23bp 차감 후 net +567, 건당 +1.4bp.** 체결 392건.

**이것을 확증 주장으로 쓰지 않는다.** 사전등록을 하지 않았고 재현도 하지 않았다.
Final 한 구간의 값이며, `LT002` 계보는 체결이 39~392건으로 다른 계보(1,000~3,200건)보다
훨씬 얇다.

#### 정합과 손익이 같은 방향으로 움직인다 — 이번이 가장 뚜렷하다

```text
PARTIAL 7개        net +567 ~ -51,837
CONTRADICTED 8개   net -14,712 ~ -66,353

LT002 계보 5개가 전부 PARTIAL 이고 net 이 가장 좋다
LT001·LT003 계보는 대부분 CONTRADICTED 이고 net 이 만 단위 음수다
```

verdict 분포도 개선됐다.

```text
1차   CONTRADICTED 5 · PARTIAL 1   (6개)
2차   CONTRADICTED 9 · PARTIAL 4   (14개)
3차   CONTRADICTED 8 · PARTIAL 7   (15개)
```

#### 항목별 적중 32% — 낙관 편향이 원인이다

```text
fill_slippage_bps            9/15
fill_rate                    8/15
loss_kind                    5/15
bid_move_bps                 3/15
fill_spread_selection        2/15
fill_opportunity_selection   2/15
합계 29/90 = 32%
```

아래 셋이 낮은 이유는 예측 분포가 말한다.

```text
bid_move_bps                예측 POSITIVE 12/15   관측 NEGATIVE 11/15
fill_opportunity_selection  예측 MORE 12/15       관측 LESS 9/15
```

**Agent 가 자기에게 유리한 쪽으로 답한다.** 무난한 답 비율은 오히려 올랐다
(22% -> 24% -> 30%). 도망가는 것이 아니라 **낙관하는** 것이다. 지금 낙관 비율을 재는
지표가 없다.

#### 두 번째로 재현되지 않은 것 — 라운드 효과

```text
       합계 개선   건당 개선
라운드 1   5/6        4/6
라운드 2   3/6        3/6      2차에서는 5/5 였다
```

렌즈도 세 캠페인이 다 다르다.

```text
1차   FILLED_ONLY 2/2 · ALL_DECISIONS 0/2
2차   FILLED_ONLY 4/5 · ALL_DECISIONS 5/6   (비슷)
3차   FILLED_ONLY 3/6 · ALL_DECISIONS 5/6
```

**표본 6개짜리 분기 비교로는 결론이 안 난다.** 관측 14 에 이어 두 번째다.

#### 자식 탐색이 오히려 얇아졌다

```text
격자 1  8개 · 격자 3  1개 · 격자 9  3개   (12개 중 8개가 탐색 없음)
1차 0/4 · 2차 3/5 · 3차 4/12 가 부모 파라미터를 물려받음
```

어휘를 풍부하게 주니 **고정 숫자를 더 자신 있게 박는** 쪽으로 갔다. Optuna 가 자식
단계에서 대부분 헛돈다.

### 19. 롤링 창 100/300/1000 — 바꿀 근거가 없다

관측 18 의 "다음" 첫 항목이었다. 창이 종목마다 12초~149초로 13배 차이가 나는 것을
발견해서(아래) 창 길이를 재봤다.

#### 먼저 — 100틱이 얼마나 긴 시간인가

틱상위 250 중 22종목 / `20260316` 실측.

```text
005930   100틱 = 12초
005380   100틱 = 15초
005290   100틱 = 101초
080580   100틱 = 149초

최소 11.9초 · 중앙값 53초 · 최대 149초 · 배율 13배
```

전종목(2,659개)으로 넓히면 하루 500틱짜리 종목도 있어 100틱이 47분이 된다.
`tick_size_bps` 와 같은 구조다 — **틱으로 적은 값이 종목마다 다른 시간이다.**

#### 분위수 창 스윕

3차 캠페인에서 `rolling_quantile` 을 쓰는 7전략 · 80종목 · `20260325`.
같은 진입식·같은 q 에 모듈 상수만 바꿨다.

```text
창      결정      체결      net       건당
100   15,701   4,466   -67,384    -15.1
300   14,307   4,084   -58,923    -14.4
1000  13,513   3,859   -61,115    -15.8

창 300   net 개선 5/7 · 건당 개선 4/7 · 결정 91%
창 1000  net 개선 5/7 · 건당 개선 2/7 · 결정 86%
```

**창을 10배 늘려도 결정이 14% 밖에 안 줄고 건당은 변화가 없다.** 정상 잡음(iid)에서는
발화율이 9.8% -> 6.7% 로 32% 줄었는데, 실데이터에서는 그 효과가 훨씬 작다. feature 의
자기상관이 강해서 창을 늘려도 최근 100틱이 분포를 지배한다.

반응이 큰 전략이 하나 있었으나 표본이 얇다.

```text
LT002__R01__FO01   창 100 → 300 → 1000
                   건당 +1.5 → +7.9 → +19.6   체결 35 → 33 → 25건
```

**체결 수십 건짜리다.** `LT003` 계열(체결 890~1,039건)은 창에 거의 무반응이다.
"창을 늘리면 좋아진다" 가 아니라 "체결이 적으면 값이 튄다" 로 읽는 것이 맞다.

#### zscore 창 스윕

`LT002__R01__AD01`(3차의 유일한 양수)은 `rolling_quantile` 을 안 쓰고 식 안에
`rolling_zscore(w=100)` 을 세 번 쓴다. 그 창을 바꿨다. `min_observations` 와
`warmup_ticks` 도 비례해서 맞췄다.

```text
창      결정    체결   체결률      net      건당
100     554    121   21.8%     -288    -2.38    <- 제일 낫다
300     552    112   20.3%     -874    -7.81
1000    550     97   17.6%     -341    -3.51
```

**결정 수가 거의 안 변한다(554 -> 550, 0.7%).** 분위수와 다른 이유다 — zscore 는 임계가
중심(0)이라 창을 늘려도 위/아래 비율이 유지된다. 분위수는 순위 기반이라 꼬리가 이동한다.

대신 체결이 20% 줄었다. 신호 수는 같은데 체결이 준다는 것은 **신호가 나는 자리가
달라졌다**는 뜻이다.

#### 부수 발견 — 3차의 양수가 종목 부분집합에 안 견딘다

```text
3차 Final   250종목   net +567 · 체결 392 · 건당 +1.4
이번 스윕    80종목   net -288 · 체결 121 · 건당 -2.4
```

같은 전략·같은 날인데 **상위 80종목만 보면 부호가 뒤집힌다.** 나머지 170종목이 양수를
만들었다는 뜻이다. 관측 18 에서 "얇다" 고 단 단서가 실측으로 확인됐다.

#### 결론 — 창 100 유지

```text
분위수 창   결정 -14% · 건당 변화 없음 · 개선 방향성 없음 (4/7, 2/7)
zscore 창   결정 -0.7% · 건당 악화 · 체결만 -20%
```

**두 방식 모두 창을 늘릴 근거가 측정으로 안 나왔다.** 100 을 유지한다.

#### 남는 의문 — 이 실험이 답하지 못한 것

이번 스윕은 **모든 종목의 창을 함께** 늘렸으므로 종목 간 편차는 그대로였다.

```text
잰 것      100 -> 1000. 005930 12초->120초, 080580 149초->1490초. 13배 편차 유지
안 잰 것   종목마다 다른 틱 수로 같은 시간 창. 편차 제거
```

**편차를 없애는 실험은 하지 않았다.** 그것이 원래 질문인데 시계 기준 창 구현이 필요해
지금 구조로는 잴 수 없다. 창 길이 자체가 결과를 거의 안 바꾼다는 이번 결과가 편차도
덜 중요하다는 뜻은 아니다 — 다른 실험이다.

### 20. 4차 캠페인 — 표현이 갈려도 가설의 성격은 안 갈렸다

`20260323~25`, 틱상위 250종목. 가설 2개, 라운드 1, 정제 제안 1. 1시간 45분.
claims + variants 를 넣고 처음 돌린 캠페인이다. Agent 는 `LT001` 에 표현 3개,
`LT002` 에 표현 2개를 붙였다.

```text
LT001  Aggressive-buy continuation with bid support
       C1 signed_aggr_flow_20 이 높다 · C2 book_imbalance 가 높다
       D1 LEVEL · D2 PRE_ANCHOR_CHANGE · D3 PERSISTENCE

LT002  Sell-pressure exhaustion with resilient bid liquidity
       C1 signed_aggr_flow_100 이 낮다 · C2 book_imbalance 가 높다
       C3 ask_depth_concentration 이 높다
       D1 LEVEL · D2 SEQUENCE
```

세 날 모두 net 은 전부 음수다. **gross 부호가 가설 단위로 갈린다.**

```text
                      발굴 gross   검증 gross   OOS gross
LT001  D1                 +11909      +11993      +11781
       D2                 +14620      +19030      +14149
       D3                  +5340       +2400       +5920
LT002  D1                    -34       -2089       +1492
       D2                    -86       -1961       +1094
```

**LT001 은 세 표현 · 세 날 모두 양수, LT002 는 0 근처에서 흔들린다.** 표현을 바꿔도
가설의 성격이 안 변했다. 이것이 variants 를 넣은 값어치다 — 전 같으면 표현 하나를
보고 "식이 나빴나" 를 되물었을 텐데, 이제 **두 형태가 똑같이 실패했으니 형태가 아니라
가설의 문제** 라고 말할 수 있다.

**표현은 규모를 바꿨다.** 같은 두 주장인데:

```text
D1 LEVEL              주문 24168  체결률 0.095  net/체결 -17.79
D2 PRE_ANCHOR_CHANGE  주문 23813  체결률 0.152  net/체결 -18.95
D3 PERSISTENCE        주문 13750  체결률 0.093  net/체결 -18.82  양수블록 0.149
```

"지금 높다" 대신 "직전보다 올랐다" 로 물으니 체결률이 1.6배가 됐고, 체결당 성과는
나빠졌다. `PERSISTENCE` 는 주문을 절반으로 줄이고 양수 블록 비율이 가장 높았다.
**더 체결된 것과 더 낫게 체결된 것이 반대로 움직인다.**

`ALL_DECISIONS` 가 다섯 중 넷에서 부모보다 나빠졌다. 관측 14·15 의 갈림이 아니라
**한 방향의 실패** 다.

```text
LT001__D1  gross +11909 → -3652   체결률 0.095 → 0.368
LT001__D3  gross  +5340 →  -676   체결률 0.093 → 0.148
LT002__D2  gross    -86 → -13223  체결  438 → 4613
LT002__D1  gross    -34 → +5936   net -9027 → -59131 (체결 7배)
```

**체결률을 밀어올리다 gross 부호를 뒤집는다.** 세 날 모두 같은 방향이라 우연이 아니다.
`LT002__D1` 은 방향은 찾았는데 체결이 7배가 되며 비용이 그만큼 붙었다.

`FILLED_ONLY` 최고는 `LT001__D2__R01__FO01` 이다.

```text
              발굴      검증      OOS
net          -3936     -2578      -824
gross        +8093    +14120    +10883
체결           523       726       509
net/체결      -7.53     -3.55     -1.62
```

체결을 1/7 로 줄이면서 체결당 성과를 -18.95 → -1.62 로 올렸다. **덜 사면서 좋은 것만
남겼다.** 다만 net 은 여전히 음수고 확증 주장이 아니다.

**격자를 거의 안 봤다는 단서를 붙여 읽어야 한다 (관측 22).** 각 표현이 격자 9~27칸 중
1~2점만 본 결과다. "이 표현의 최선" 이 아니다.

### 21. gross 는 방향이 아니라 스프레드다

OOS 원장 208,212행 중 체결 35,404건을 경로 분해했다. 항등식이 청산 종류별로 맞는지
먼저 확인했다 — ASK1 청산은 ASK 식 오차 0.05~0.07bp, BID1 청산은 BID 식 오차 0.02bp다.

```text
체결당 평균 bps
  gross                +4.03
    진입 스프레드      +19.29     ← 전부 여기서 나온다
    체결 슬리피지       -7.22     게시가보다 내려간 뒤 체결됐다
    ask 이동            -3.16
    bid 이동            -0.12     ← 방향은 사실상 0
  net                 -18.97     (왕복 비용 23bp)
```

**두 가설 모두 `bid_move POSITIVE` 를 예측했는데 실제 bid 이동은 -0.12bp다.** 가설이
말한 기전은 없고, 남은 것은 BID1 에 사서 ASK1 에 파는 기계적 스프레드다.

스프레드를 먹는 것 자체는 문제가 아니다. **문제는 가설이 그것을 노렸다고 쓰지 않았다는
것이다.** 스프레드를 노린 가설이라면 `bid_move NEUTRAL`, `entry_spread WIDER` 라고
써야 하고, 그러면 정합이 맞았을 것이다. 지금은 방향을 예측해놓고 스프레드로 벌었다.

이 분해가 없었으면 "gross 양수 = 가설이 맞았다" 로 읽었을 것이다. **1차 묶음의 경로
분해 열이 실제로 판정을 바꾼 첫 사례다.**

### 22. Optuna 가 격자의 2~20% 만 보고 있었다

4차에서 5개 unit 중 3개가 같은 파라미터를 두 번 뽑았다. 이상해서 전 캠페인을 훑었다.

```text
캠페인                        unit   격자  시도  서로다른점   탐색률
free_entry_optuna_005930     KS001   243    50        19      7.8%
                             KS002   729    50        19      2.6%
                             KS004   729    50        17      2.3%   한 점 21회
                             KS006    81    50        15     18.5%   한 점 23회
free_entry_optuna_semantic   KS004   729    50        17      2.3%   한 점 22회
tick250 4차                  각 unit   9~27   2       1~2        —
```

**"50번 최적화했다" 가 사실은 "19군데 찍었다" 였다.** 원인은 TPE 의 성질이다.

```text
처음 10회   무작위        (n_startup_trials 기본 10)
그 다음     좋았던 점 주변을 다시 뽑는다
```

연속 공간이면 "주변" 이 매번 새 점이지만, 우리 탐색 공간은 `suggest_categorical` 로
만든 작은 이산 격자다. **주변이 없어서 같은 점을 계속 되뽑는다.**

**계산은 안 낭비됐다.** `variant_id`(파라미터 해시)로 중복을 걸러 백테스트를 재사용하기
때문이다. 낭비된 것은 계산이 아니라 탐색이다.

고쳤다 (`6107ed3`). `trial_budget = grid_size`, 격자가 있으면 항상 `GridSampler`.
`--trials-per-strategy` 는 시도 수가 아니라 **격자 상한** 이 된다. 상한을 넘는 variant 는
생성 단계에서 거절하고 프롬프트가 그 상한을 알린다. 자식은 부모 파라미터만 물려받고
새 `UNRESOLVED` 를 못 만들어서 격자가 부모보다 커질 수 없다 — 생성에서 한 번 막으면
전 구간이 막힌다.

4차는 바뀌기 전 코드(`dfae456`)로 돌았다. `runtime_identity()` 는 실행 시작 때 한 번만
코드 해시를 뜨므로 실행 중 파일 수정은 영향이 없다.

### 23. `bid_move` 판정이 중앙값이라 예측이 구조적으로 빗나간다

`path_alignment.observe()` 는 이동 항목을 **중앙값** 으로 잰다. OOS 체결 35,404건의
분포는 이렇다.

```text
평균 -0.12   중앙값 -10.08   표준편차 46.12
양수 33.8% · 0 12.8% · 음수 53.4%
분위  5% -50.5   25% -27.89   75% +17.70   95% +81.47
```

**작은 손실이 많고 큰 이익이 적은 모양이다.** 중앙값은 -10, 평균은 0 근처다. 둘 다
사실이지만 뜻이 다르다 — 중앙값은 "보통 거래", 평균은 "돈이 되는 쪽" 이다.

```text
중앙값 기준   OOS 15개 중 NEGATIVE 14 · NEUTRAL 1 · POSITIVE 0   → 적중 0/15
평균 기준     POSITIVE 4 (최대 +9.70)                            → 적중 4/15
```

tick250 캠페인 전체 162건에서도 `bid_move` 관측은 NEGATIVE 122 · NEUTRAL 37 ·
**POSITIVE 0** 이다. Agent 는 거의 항상 POSITIVE 를 예측한다. 지금 이 항목은 예측 쪽도
관측 쪽도 고정돼 있어 **양쪽이 죽은 질문** 이다.

관측 13 에서 지운 세 질문과 다른 점은, 여기서 죽인 것이 항목의 정의가 아니라 **집계
방식** 이라는 것이다. 평균으로 바꾸면 항목이 되살아난다. 다만 평균은 꼬리에 흔들려서
바꾸는 것이 옳은지는 아직 모른다. **바꾸지 않았다.**

다른 항목의 관측 분포도 같이 남긴다 (162건 기준).

```text
fill_rate                    LOW 71 · HIGH 88            갈린다
fill_spread_selection        LESS 99 · SAME 32 · MORE 8  갈린다
fill_opportunity_selection   LESS 74 · SAME 62 · MORE 3  갈린다
fill_slippage_bps            NEUTRAL 106 · NEGATIVE 53   POSITIVE 없음
loss_kind                    PERSISTENT_ADVERSE 111 · MIXED 22 · ROSE_THEN_LOST 6
```

`fill_slippage_bps` 도 POSITIVE 가 한 번도 없다. 게시가보다 올라간 뒤 체결되는 일은
구조적으로 없다 — BID1 지정가는 시장이 내려와야 체결된다. **이 항목은 NEUTRAL 과
NEGATIVE 두 값짜리로 보는 것이 정직하다.**

### 24. variant 를 하나만 내는 것은 요청 개수에 달려 있었다

상한만 두고 하한을 안 두니 `--strategy-count` 가 커질 때 Agent 가 예산을 나눠 썼다.

```text
가설  2개 요청  ->  variant 5개 (3 + 2)
가설 10개 요청  ->  variant 10개 (전부 1개씩)
```

variant 가 하나면 가설과 표현을 가를 수 없어 variants 가 있으나 마나가 된다. 10개
요청한 캠페인을 1시간 30분 만에 죽이고 하한 2를 못 박았다 (`5529302`). 상한은 4에서
3으로 낮췄다 — 4는 실제로 나온 적이 없고, 하한과 함께 두면 캠페인 규모가 예측 가능해진다.

프롬프트에 이유를 같이 적었다. "2개 이상 써라" 만 하면 억지로 채운다.

> Write 2 or 3 variants per hypothesis — not one. A hypothesis with a single form cannot be
> told apart from its encoding: when it loses you cannot say whether the idea was wrong or
> only the way you wrote it.

**효과가 바로 나왔다.** 5차에서 다섯 가설이 전부 `LEVEL` 을 첫 변형으로 깔고 시작했다.
`LEVEL` 은 4차에서 한 번도 안 나온 표현이다 — "지금 이렇다" 대비 "계속 그렇다 / 변했다 /
순서대로다" 가 다섯 가설에 다 생겼다.

같은 자리에서 `AGENT_TIMEOUT_SECONDS` 를 480 -> 900 으로 올렸다. 프롬프트가 51KB 에
effort=high 라 480초로는 모자라 실행할 때마다 손으로 올려 쓰고 있었다.

### 25. 5차 캠페인 — 표현이 규모를 3자릿수로 가른다

`20260330~0401`, 틱상위 250종목. 가설 6 요청 -> 5 통과, 변형 2개씩 10개, 라운드 1.
4시간 55분. 격자 전수(상한 9)로 돈 첫 캠페인이다.

```text
unit             net    gross    체결     주문     률   /체결
KS001__D1     -29088   +15900   1956   13063  0.150  -14.87
KS001__P1        -83      -37      2      11  0.182  -41.40   <- 죽은 표현
KS002__D1      -2757     -940     79     594  0.133  -34.90
KS002__A1       -793     -448     15     147  0.102  -52.86
KS004__D1     -29845    +9232   1699    7349  0.231  -17.57
KS004__S1     -35076   +14489   2155   16244  0.133  -16.28
KS005__D1     -28606   +12311   1779   13029  0.137  -16.08
KS005__A1     -28880    +9944   1688   11937  0.141  -17.11
KS006__D1     -32807   +17724   2197    7088  0.310  -14.93
KS006__S1     -61551   +21065   3592   16505  0.218  -17.14
```

**`KS001` 의 두 표현이 주문 13,063 대 11 로 갈렸다.** 같은 두 주장인데 "계속 그렇다"
(PERSISTENCE)로 물으니 250종목 하루에 11번밖에 안 걸린다. 조건이 죽은 것이 아니라
**그런 일이 거의 일어나지 않는다**는 시장 사실이다. 4차는 표현이 다 비슷한 규모라
(13,750~24,168) 이 그림을 못 봤다.

다섯 가설이 서로 다른 답을 냈다.

```text
KS001  D1 정상 · P1 죽음            표현이 결과를 만든다
KS002  둘 다 gross 음수             가설이 틀렸다
KS004  둘 다 gross 양수 · 체결당 -16~-17   방향은 맞고 비용을 못 넘는다
KS005  둘이 거의 같음 (-17.11 / -16.08)    표현에 둔감한 가설
KS006  D1 이 확실히 나음            표현이 중요하다
```

**검증에서 `KS006__D1` 만 gross 가 안 꺾였다.**

```text
              D gross   V gross   OOS gross
KS006__D1      17,724    18,074      26,463   <- 셋 다 증가
KS001__D1      15,900    10,869      19,841
KS004__S1      14,489     6,228      17,623
KS006__S1      21,065     5,874      24,068   <- 검증에서 72% 빠짐
```

`KS006__D1` 은 세 조건(추세·거래량·매수우위)을 다 걸었고 `S1` 은 거래량을 뺐다.
**거래량 조건이 안 본 날에도 걸러준다.** 발굴에서 보인 것이 검증에서 재현됐다.

OOS net 양수는 `KS001__P1` 하나인데 체결 2건이라 읽을 수 없다. **20개 사실상 전부 음수다.**

정합 최고는 `KS004__S1__R01__FO01` 의 4/6 이다. 부모(1/6, 체결 2,058, -14.44)에서
체결을 3분의 1로 줄이며 정합과 성과를 같이 올렸다 (체결 739, -9.07). **자식이 부모
예측을 베끼지 않고 바꿔서 맞춘 첫 사례다.**

### 26. 어제 넣은 규칙이 정제 제안 10건을 전부 죽였다

5차 정제 분기 20개 중 10개가 자식 없이 끝났다. 사유가 하나였다.

```text
'조합해서 만든 관측(['rolling_zscore'])을 절대 숫자로 자른다: 0.0 / 0.5 / -0.5 / -1.0'
```

`ec76fb7` 의 규칙 — "가공한 값은 rolling_quantile 로만 자른다" — 이 잡았다. **그런데
`rolling_zscore` 는 그 규칙이 막으려는 문제를 이미 푼 연산자다.** 결과가 "그 값의 최근
표준편차 몇 개만큼" 이라 종목 크기와 무관하다. `z > 0.5` 는 250종목에서 같은 뜻이다.

`rolling_zscore` 는 26개 연산자 중 지금껏 한 번도 쓰인 적이 없는 것이었다 (관측 지표에
"진짜 아쉬운 것" 으로 적어둔 넷 중 하나). **정제 Agent 가 처음 손을 뻗은 순간 규칙이
죽였다.**

고쳤다 (`4b1a12f`). 어디에 있느냐가 아니라 **맨 바깥이 무엇이냐** 로 본다 —
`rolling_zscore(difference(x))` 도 스케일이 없다. 부호만 바꾸는 `absolute`·`negate` 는
벗기고 본다.

```text
z(vol_flow)        literal 통과      difference(x)   literal 거절
z(difference(x))   literal 통과      ratio(a,b)      literal 거절
|z(x)|             literal 통과      원시 feature     literal 통과
```

**교훈은 규칙의 방향이 아니라 범위다.** 규칙 자체는 맞았고 (실측 근거가 있었다), 예외를
안 판 것이 틀렸다. 그리고 그 대가가 캠페인 하나의 정제 절반이었다.

### 27. COMPOSITE 이 LEVEL 을 통째로 포함하고 있었다

5차에서 `Wide-spread balanced-book capture` 가설이 거절돼 통째로 빠졌다.

```text
D1 LEVEL      all[ spread_ratio > a , |book_imbalance| < b ]   둘 다 넘어야 한다
C1 COMPOSITE  spread_ratio - |book_imbalance| > c              서로 상쇄된다
```

`C1` 이 `COMPOSITE` 정의에 안 맞는다고 거절됐다. 옛 정의가 `all/any/sequence` 를 쓰는
것이었기 때문이다. **그런데 LEVEL 의 전형이 `all[compare, compare]` 라 두 이름이 같은
식을 가리키고 있었다.** 정작 진짜 합성인 `C1` 은 `all` 이 없어서 안 맞았다. 거꾸로였다.

둘은 실제로 다른 질문이다. 앞은 두 조건을 각각 자르고, 뒤는 하나의 점수로 합쳐 한 번
자른다. 스프레드가 아주 넓으면 균형이 좀 나빠도 통과하는 것이 뒤쪽이다.

고쳤다 (`85f083f`). COMPOSITE = "여러 관측을 하나의 수량으로 합쳐 한 번만 자른 것",
LEVEL 에서 그 경우를 뺀다. 다섯 형태가 서로 겹치지 않게 됐다.

**손실이 컸다.** tick250 33개 전략 중 스프레드를 조건으로 본 것이 5개뿐인데 gross 는
전부 진입 스프레드에서 나온다 (관측 21). **수익원을 대놓고 노린 유일한 가설이 어휘
결함으로 죽었다.**

### 28. 정제가 Agent 에게 주는 것은 손실 장부가 아니라 대조표다

이름이 `loss_ledger` 라 오해를 낳는데 `_loss_ledger_frame` 은 아무것도 거르지 않는다.
Agent 가 받는 것은 원장 행이 아니라 요약이다.

```text
decision_summary            결정·체결·미체결·수익체결·손실체결 개수
diagnostic_cohort_counts    4분류 개수
entry_feature_contrasts     feature 36개 각각에 대해
                              진 것 / 이긴 것의 관측수·중앙값·평균
post_entry_feature_changes  진입 후 feature 변화
path_observation            경로 6항목 실제값
```

**"진 것만 보고 뭐가 나빴나" 가 아니라 "이긴 것과 진 것이 뭐가 달랐나" 를 물을 수 있는
형태다.** 종목명·시각·가격은 안 준다. 그래서 종목이나 시간을 찍어 맞추는 것이 구조적으로
불가능하다.

두 population 은 같은 원장을 다르게 자른 것이다. 백테스트를 두 번 돌리지 않는다.

```text
ALL_DECISIONS   자르지 않음. nonpositive 에 미체결이 섞인다 -> "어떻게 더 살까"
FILLED_ONLY     FILLED 만.   nonpositive 가 손실체결뿐    -> "산 것 중 뭘 걸러낼까"
```

`FILLED_ONLY` 는 미체결과 견주는 세 항목(`fill_rate`·`fill_spread_selection`·
`fill_opportunity_selection`)을 잴 수 없어 `None` 이 된다. 걸러서 100%가 나온 값을
관측인 척하지 않는다.

**OOS 로 재보니 두 렌즈 다 부모보다 낫다.** 발굴·검증에서 `ALL_DECISIONS` 가 나빠 보였던
것을 전체로 일반화했던 것이 성급했다.

```text
              자식   부모보다 개선   체결 배율   체결당 평균 (부모)
AD             22      13/22 59%     1.66배     -14.60 (-16.76)
FILLED_ONLY    21      14/21 67%     0.63배     -11.58 (-15.98)
```

**AD 는 늘리고 FO 는 줄인다.** 개선폭은 FO 가 두 배다(+4.40 vs +2.16). 그래도 AD 를
지우지 않는다 — 미체결을 보는 유일한 렌즈이고, 지우면 예측 항목 셋을 정제가 못 본다.

### 29. 스프레드 문턱 — 관측(3/30~4/1)과 사전등록 1차(4/7~4/9)

**배경.** 관측 21 이 "gross 는 진입 스프레드" 라고 말했고, tick250 33개 전략 중 스프레드를
조건으로 건 것은 5개, 4·5차는 0개였다. 그래서 5차 발굴 부모 10개 전부에 문턱을 손으로
덧댔다: `all[원식, spread_to_round_trip_cost_ratio > UNRESOLVED:spread_floor]`,
literal 격자 25·30·35·40·45·50·60·80 bps ÷ 23, 기존 임계 격자와 함께 전수(672 백테스트),
정제 없음, 5차와 같은 날짜.

**관측 (3/30~4/1).** 체결 100건 이상 unit 7개 전부 세 구간 net 합 양수. 체결당은
−14.9~−17.6 에서 +5.4~+12.4 로. 7개 중 5개가 세 구간 모두 양수. 체결은 7분의 1.

```text
                    문턱 전     문턱 후      (OOS 체결 합산, 체결당 평균 bps)
진입 스프레드        +20.08     +52.35
체결 슬리피지         -6.47      -5.82
ask 이동             -0.42      -7.92
bid 이동             +3.55     +14.25
net                 -14.35      +6.40
```

문턱별 곡선(격자 중앙값)은 25→50b 에서 7개 전부 한 방향으로 올랐고 그 위는 갈렸다.
60b 이상은 체결이 줄어 평균/표준오차가 2 밑이다. **72칸에서 고른 뒤 재생한 것이라
관측이다.** 판정규칙을 이 결과를 본 뒤 정했으므로 그 날짜는 버렸다.

**사전등록 1차 (4/7~4/9).** 문서·전략 10개·종목 250 을 얼리고(`8363fab`, audit PASS)
같은 격자·같은 코드(`bef84723`)로 새 날짜에 돌렸다. 판정규칙: OOS 체결 100건 이상 unit
R, 그중 체결당 net > 0 인 P. R ≥ 5 · P ≥ 5 지지 / P ≤ 2 기각 / 그 외 보류.

```text
unit          문턱  OOS 체결  OOS/체결   판정에 들어가나
KS006__S1     45b     321      +4.62     예
KS006__D1     45b     287      +0.93     예
KS005__A1     40b     206      +0.04     예
KS001__D1     60b      71     +17.20     아니오 (<100)
KS005__D1     60b      43     +18.49     아니오
KS004__D1     80b      38      -1.27     아니오
KS004__S1     80b      24     -22.15     아니오
KS001__P1     40b      15      -2.23     아니오
KS002 둘              1~2                 아니오

R = 3 · P = 3  →  판정: 보류 (표본 부족, R < 5)
```

**얼린 규칙대로 보류다.** 읽을 수 있는 3개가 전부 양수였지만 그것으로 지지라 말하지
않는다. 규칙에 적은 대로 날짜를 더 붙이지 않는다. `--spread-floor-bps` 옵션(`7f4ad83`)은
당시 정본에 옮기지 않았다. 뒤에 `e54743d` 로 반영했고 지금은 기본으로 켜져 있다.

**탐색 (판정과 분리).** 왜 R 이 3 이었나. 4/7 발굴에서 뽑힌 문턱이 40~80b 로 3/30 의
25~60b 보다 높고, 그 문턱에서 4/7 자체 체결이 이미 얇았다 (KS001__D1 98, KS004__D1 51,
KS004__S1 20). 3/30 은 같은 자리에서 222~372 였다. **창이 얇았는지 문턱이 높아서인지는
이 실행으로 못 가른다.** 4/7 격자의 문턱별 곡선은 25→50b 에서 8개 중 7개가 올랐고
(KS001__P1 만 예외), 방향은 3/30 과 같았다. 이것은 관측이며 판정에 넣지 않았다.

**다음 사전등록에 반영할 것.** (1) 읽을 수 있는 unit 기준 100건이 문턱을 건 뒤의 체결
규모와 안 맞았다 — 다음 등록에선 기준을 낮추거나 날짜를 이틀로 잡되, 그 결정을 결과
보기 전에 한다. (2) 문턱 격자 상한 80b 는 표본 붕괴 구간이라 60b 까지로 줄이는 것을
등록 시점에 정한다.

### 30. 생성을 두 호출로 쪼개니 조합이 3 → 41 로 늘었다 (생성만 비교)

한 호출(A, 지금 방식)과 두 호출(B: ① 가설·claims·예측 → ② claims 를 주고 variants 만)을
같은 어휘·같은 규칙 문장·같은 검사로 5회씩 돌렸다. 백테스트는 안 했다. 프레임워크 파일은
안 건드리고 스크래치 스크립트가 프롬프트를 잘라 만들었다.

```text
                     A 한 호출      B 쪼갠 호출
가설 통과            30/30          28/30
variant 통과         84/84          82/84
조합 claim           3              41         (claim 100개 중 41%)
조합 연산 variant    24/84          40/82
연산자 종류          8              14         rolling_zscore 8 · crossover 4 · absolute 12
카탈로그 사용        —              24/36     (안 쓴 12개 중 9개는 조건 금지 feature)
스프레드 스스로      5/30           6/30
예측 분포            같음           같음
벽시계               177초          178초      (② 6개 병렬) · 호출 수 1 vs 7
```

**식을 같이 쓰게 하면 "이름 하나 골라 비교" 로 가고, claims 만 쓰게 하면 합친다.**
`absolute(signed_aggr_flow_20)` ("방향이 아니라 크기"), `subtract(bid_concentration,
ask_concentration)` 같은 관측이 카탈로그 밖에서 만들어졌다. `rolling_zscore` 가 처음
실제로 쓰였다.

B 의 거절 4건: ① 이 없는 feature 이름을 지어냄 1, claim 에 `rolling_std` 1 — 둘 다 ① 프롬프트
문장을 세게 쓰면 되는 것. `add(zscore, zscore)` 를 숫자로 자른 것 2 — **내 예외가 좁다.**
"맨 바깥이 zscore" 만 봐서 z-score 끼리 더한 값은 거절된다. 넓혀야 한다.

말↔식 기계 정합은 90/90. 그러나 **기계 정합 ≠ 의미 정합** — `KS005` 의 C1(5틱 수익률 양수)과
C3(그 절댓값이 작지 않다)은 검사를 통과하지만 같은 관측이다. claim 간 중복은 잡을 장치가 없다.

**잰 것은 산출물의 통과율·다양성·조합이고, 그 식이 더 버는지는 안 쟀다.** "조합이 많으면
좋다" 는 아직 가정이다. 4·5차에 조합 전략이 더 잘 벌었다는 증거는 없다. 캠페인 A/B 는
논문용 ablation 목록에 있다.

### 31. 두 Agent 의 입력에 낡은 것 13건 — 결과를 바꾸는 것은 없고 입력 품질을 깎는 것은 둘

다른 세션이 프롬프트와 주입 입력을 렌더링해 점검했다. 여섯 건을 코드·기록으로 다시 확인했고
전부 맞았다. 다만 "지금 결과를 바꾸는 것" 이라는 제목은 과하다.

```text
#   내용                                             판정   정제 산출물   기록
1   정제 프롬프트 "새 임계는 숫자로" ↔ 검증은 가공값 숫자 거절   ✗    △ 잠재(5차 0건)
2   post_entry_feature_changes 가 항상 []               ✗    ✗ 빈 입력
3   대조표에 조건 금지 feature 9개 (ask_1·vamp·spread_bps…)  ✗    ○ 근거로 지목 22회 (실측)
4   어휘 note "rolling z 금지" 13개 ↔ 본문은 zscore 권함   ✗    △ zscore 사용 1/86
5   observed 13개 null · profile_stale True             ✗    ✗ 임계 97% 가 quantile
6   생성 프롬프트에 v1 칸 이름 (entry_spread · TYPICAL)   ✗    ✗              ○ 정합 점수
```

#3 실측: 정제 분기 58개에서 Agent 가 `microprice_dev_bps` 15회, `spread_bps` 7회를
`evidence_features` 로 지목했다. 식에 넣은 것은 어휘 통일(9/2 13:26) 이전 7건뿐이고 그 뒤 0 —
검증이 막아서다. **근거로 삼았다가 식에는 못 넣는 자리**가 생겨 정제 관찰의 방향을 흐린다.

#2 는 내가 먼저 "비어 있지 않다" 고 했다가 틀렸다. dict 는 있는데 안의 `changes` 가 `[]` 다.

판정규칙은 OOS 장부의 체결당 net 만 보므로 여섯 중 어느 것도 사전등록 판정을 못 바꾼다.
그러나 **이번 6 run 의 정제는 #3 의 영향 아래 돌았다** — 결과를 쓸 때 알려진 한계로 적는다.
고치는 것은 6 run 이 끝난 뒤다. 묶음 B 가 파일을 새로 읽으므로 지금 고치면 등록(코드 지문
`fe8a40e5`)이 무효가 된다.

---

### 32. 사전등록 2차 — 보류(갈리지 않음). 읽을 수 있는 88 중 양수 45 (51%)

등록 `1b750af` (`ChatReport/07_executable_spec/spread_gate_pipeline_oos_20260903/`). 문턱을 켠
파이프라인 전체(생성 → 문턱 덧댐 → 발굴 → 정제 1라운드 → 동결 → 검증 → OOS)를 3창 × 2회,
250종목, 발굴 하루 · 검증 하루 · OOS 이틀로 돌렸다. 코드 지문 `fe8a40e5` (`7bb87b6`). audit PASS.

**편차 둘.** ① W3 창의 OOS 둘째 날 `20260427` 이 합성 데이터(파일 3개)라 W3a·W3b 를 표본에서
뺐다. ② W2b 에서 Agent 가 18개 variant 중 13개에 **같은 rolling_quantile 이름을 두 feature 에**
써서 발굴 시도 792 중 630 이 BACKTEST_ERROR 로 죽었고 13 unit 만 남았다. 검사([2])가 이것을
못 잡던 결함이다. run 은 완주했으므로 표본에 넣었다. 다른 다섯 run 은 0건.

**판정 (규칙 그대로).** 동결 150 unit(4 run) 중 OOS 이틀 체결 100건 이상 R = 88, 체결당 net > 0
P = 45. 0.70 R 에 못 미치고 0.40 R 을 넘어 **보류 — 갈리지 않음**.

```text
run   동결  읽음  수익(체결≥100·net합>0)      창   R / P
W1a    48    29    21                        W1  56 / 35 (63%)
W2a    51    25     8                        W2  32 / 10 (31%)
W1b    38    27    14
W2b    13     7     2
부모 46 중 27 · 자식 42 중 18 · 렌즈 AD 9/22 · FO 9/20
뽑힌 문턱  60b 43 · 50b 20 · 25b 11 · 45b 7 · 30b 4 · 40b 3
```

1차의 관측(3/30~4/1 7/7, 1차 등록 3/3)은 재현되지 않았다. **"문턱만 켜면 과반이 벌어진다"
는 확증되지 않았다.** 창 차이가 판정 차이보다 크다 — W1 은 63%, W2 는 31%. 문턱은 체결당
손실을 없애는 가장 강한 한 수지만, 어느 시장 상태에서 버티는지가 진짜 변수다.

**정합표 (체결 수 필터 없음, 체결 > 0 인 142 unit).** 사용자 지시: 체결 횟수로 가르지 말고
체결된 가격 경로가 가설대로 움직였는지를 본다.

```text
bid_move 예측→실제      OVER  UNDER  NEU  NEG   합
  OVER 예측                1     15    3    5    24
  UNDER 예측               3     84    4   10   101
  NEU 예측                 1     14    0    2    17
실제별 체결당 net>0     OVER 5/5 (체결 중앙값 10) · UNDER 67/113 · NEU 0/7 · NEG 0/17
필드 적중률   bid_move 60% · slippage 53% · fill_rate 55% · spread_sel 24% · opp_sel 46% · loss_kind 41%
적중 5/6 인 11 unit 중 양수 9 (82%). 0~4/6 은 41~57%.
낙관 지표     예측 유리 288/707 (41%) · 실제 유리 276/707 (39%)
체결<100 54 unit  양수 27 (50%) · 실제 NEG 13
```

읽을 것 셋. (1) 방향이 틀린(NEG·NEU) 24 unit 은 **전부 음수**다 — 진입 스프레드가 커도 가격이
안 오르면 못 번다. (2) 비용을 넘게 오른 unit 은 5개뿐이고 체결이 10건 안팎이다 — 문턱 아래
체결이 대부분이고, 그 안에서 67/113 이 양수다. (3) 4차의 낙관 쏠림(POSITIVE 15/15 vs 0/15)은
v2 어휘와 평균 집계에서 사라졌다 — 예측 유리 41% 와 실제 유리 39% 가 거의 같다.

W3b 도 OOS 36 unit 전부 `20260427` 에서 BACKTEST_ERROR. `20260424` 만 다시 재생하는 탐색은 하지 않았다.

### 33. Agent 메모리 · gpt-5.4-mini 한 run · observed 재측정

**메모리.** Agent 호출이 `--ephemeral` 이라 지난 run 을 몰랐다. `framework/memory.py`: run 이 끝나면
동결 unit 을 출력 옆 `agent_memory.json` 에 덧붙이고, 다음 run 의 생성·정제(식 호출) 프롬프트에
글로 넣는다 — 전체 양수 비율, feature 별 사용 unit 수·양수 비율, 실제 bid_move 별 양수 비율,
세 구간 양수 목록(상위 20), OOS net 합 상·하위 8. 항목은 run·unit·hypothesis·expression·
parameters·oos. 외부 리뷰가 잡은 것 셋을 고쳤다: 이번 run 날짜를 거친 항목 제외(OOS 누수),
Agent 가 스스로 건 스프레드 조건은 문턱으로 안 뗌, "prior results 없음"·"142건에서 없었다"
같은 어긋난 문장. 미래 날짜(순서)는 아직 안 가른다 — rolling 실험에서 `과거만` 스위치가 필요하다.
씨앗: 14 run · 276 항목 · 세 구간 양수 66.

**mini run** (`mini_memory_20260904`, gpt-5.4-mini · effort high · 메모리 켬 · 발굴 4/2 · 검증 4/3 ·
OOS 4/22·23 · 250종목 · 가설 6 · 격자 54 · 정제 1라운드). 첫 시도는 생성이 900초를 넘겨 죽었고
1800초로 완주. 6.5시간 중 Agent 대기 3.5시간 — mini 가 luna 보다 느렸다.

```text
알고리즘 36 (부모 12 · 자식 24) · 세 구간 양수 8 (부모 1 · 자식 7) · OOS 만 양수 16
36개 OOS net 합 −14,122 bp (체결 6,356) · 8개 합 +3,705 bp (체결 637, 100건 넘는 것 1)
실제 bid_move  UNDER 27 (양수 13) · NEG 3 (0) · NEU 2 (1) · OVER 2 (2)
```

가설 6개는 축이 다 달랐고(흐름·책 우위·되돌림·지속성·큐 구조·스프레드) 거절 0. S01 의
rationale 이 메모리를 직접 인용했다("OOS 살아남은 run 은 실제 매수 압력이 필요했다"). 부모는
2/12 만 양수, 자식이 14/22 — luna 2차의 반반과 다르다. run 하나라 판단 보류.

**observed 재측정.** 옛 프로필(2026-08-19 · 28종목 × 2일 · 56 케이스)은 feature 10개가 비어
있었다. universe250 × 3/26(안 읽은 날) 249 케이스 · 1,014만 틱으로 다시 재서 갈아끼웠다
(`38f61ec`). ofi_cks_1 p99 1e4 → 1,078, book_slope p99 1.7/3.0 → 15.8/23.4, drop_count p99 13 → 8,
spread_bps p99 74 → 55. **spread 비율 p99 = 2.38 = 55 bps.** 문턱 60 bps 는 틱의 상위 1% 밖이다 —
2차에서 60b 가 제일 많이 뽑힌 것(43/88)은 격자 위쪽이 "거의 안 거래하는 쪽" 으로 밀린 것이다.

같이 한 것: 문턱 기본 켬(`77f1731`), quantile 이름 하나를 두 입력에 쓴 식 거절(`765cdbd`),
Agent 어휘에서 required_context·automatic_q_search 제거(`f2e822c`).

### 34. rolling · gpt-5.4-mini · 메모리 과거만 — 5창 157개 중 세 구간 양수 50, 창 차이가 메모리 효과보다 크다

발굴 1일 · 검증 1일 · OOS 3일을 5일 단위로 잘라 5창(`rolling_mini_20260904/R1~R5`), 순차. 전용 메모리
파일(빈 상태에서 시작) + `--memory-past-only`. 나머지는 mini run 과 같다 (250종목 · 가설 6 · 격자 54 ·
정제 1라운드 · effort high). 생성이 1800초를 넘겨 `--agent-timeout 3600`. R4 는 1차 생성에서 가설 6개 중
5개가 검사([2])에 걸려(claim 에 없는 feature 를 식에 씀 3, claim 조합이 수량 아님 2) 전략 2개만 남아,
데이터를 보기 전 단계라 지우고 다시 생성했다 (1차 시도는 scratchpad 에 보관). 창당 6~7시간, 총 26시간.

```text
창   날짜(발굴/검증/OOS)          메모리  알고  부모  세구간양수(부모)  OOS양수  OOS net합   체결    메모리인용
R1   0316/0317/0318~20              0    26    10      8 (3)          14     +13,795  15,014     0/6
R2   0323/0324/0325~27             26    36    12     16 (7)          24     +23,270  14,476     5/6
R3   0330/0331/0401~03             62    29    10     10 (5)          20     +11,275  14,433     2/6
R4   0407/0408/0409~13             91    30    10     12 (3)          25     +27,233   5,599     3/6
R5   0414/0415/0416~20            121    36    12      4 (2)          15     −14,615  10,502     2/6
합                                      157    54     50 (20)         98     +60,958
```

읽을 것.
1. **창(장세)이 메모리보다 크다.** R2~R4 는 R1 보다 세 구간 양수가 많았지만(8 → 16·10·12), 메모리가
   제일 많이 쌓인 R5 가 4개로 최저이고 전체 net 이 음수다. R5 의 OOS(4/16~20)는 사전등록 2차 W2 창과
   겹치는데 그때도 31% 였다. 메모리는 나쁜 장을 못 피한다.
2. **Agent 는 메모리를 읽었다.** R2 는 6개 모두 rationale 에 R1 결과를 인용했고("정적 책 기울기는 잃었다,
   흐름 + microprice 는 버텼다"), 식은 베끼지 않았다. R3~R5 인용은 2~3개로 줄었다.
3. **가설 축이 굳었다.** R2 가 잡은 여섯 축(flow ignition · 책 압축 · deep-book repricing · 세션 중반 ·
   ask 후퇴 · 넓은 스프레드)을 R3~R5 가 제목만 바꿔 반복했다. R4 의 "Pullback continuation" 하나만 새
   축. 메모리가 "잘된 것 반복" 으로 기울었다. 다양성을 강제할지는 다음 결정.
4. **mini 의 규율.** 생성 시간 23~48분, 검사 거절이 5창에 5건(가설 1 · variant 4) + R4 1차 5건.
   luna 는 같은 크기에서 거절 0~1 이었다.
5. 세 구간 양수 50개 중 부모 20 · 자식 30. 상위: R2 KS001__D1 AD 자식 +3,871 (285건), R4 L1__D1 +4,328
   (385건), R2 KS002__D1 +3,771 (739건), R1 KS006__D2 AD 자식 +8,088 (1,295건).

전용 메모리 157 항목(세 구간 양수 50)을 본 메모리에 합쳤다. 등록 없는 탐색이다.

### 35. 백테스트 시간이 어디 가는지 처음 쟀다 — 계좌 39% · rolling q 28%

연구 결과가 아니라 배관 측정이다. `ledger.py` 에 구간별 초를 남기고(`phase_seconds`)
실전 6종목 × 후보 4개 · 20260320 으로 쟀다. 종목은 universe250 앞에서 뽑았고 틱 59k~180k 다.

```text
구간                        초     비중   무엇
계좌 시뮬레이션            20.9    39%    portfolio.py 의 주문·체결·현금 처리
shared_quantile            14.6    28%    rolling q 사전계산 (후보끼리 공유)
load                        7.7    15%    원본 배열
feature                     7.2    14%    Catalog 36개
partitions                  0.6     1%    계약별 신호·원장
합                         51.0           wall 53s
```

`depth_ofi` 를 numba 로 내렸다. `compute_features` 7.09s 중 4.22s(60%)를 쓰고 있었다.
numpy 판이 레벨마다 마스크 7개 · boolean indexing 16번 · 중첩 where 로 배열을 48번쯤
왕복했고, `depth=1·5·10` 세 번 호출이라 종목당 약 768번이었다. 산술량은 그대로 두고
레벨·tick 을 한 번에 훑었다. 단독 7.75배, feature 구간 1.6배, 전체 약 10%. 실전 10종목
1,105,670틱과 합성 극단값 39건에서 결과가 비트 동일하다 (`5844476`).

읽을 것.

1. **계좌 시뮬레이션 39% 를 열어 봤다.** 아래 별도 절.
2. **성능 표본은 universe250 에서 뽑는다.** 알파벳 앞 20종목으로 재면 틱 중앙값이
   3,897 로 실전(54,192)의 1/14 이다. 그 표본에서 `depth_ofi` 는 18.6%로 보였는데
   실제는 60% 였고, `shared_quantile` 은 86%로 보였는데 실제는 28% 였다. 이 표본 하나로
   세 번 연속 잘못된 결론을 냈다.
3. **벤치를 합성 난수로 짜지 않는다.** 틱 feature 는 4만 틱에 고유값이 11개(0.0%)다.
   `spread_bps` 0.089% · `bid_1` 0.035% · `trade_event_indicator` 0.001%. 36개 중 15개가
   10% 미만이다. 이 성질이 `np.partition` 의 결론을 통째로 뒤집는다 — 아래.
4. **되돌린 시도.** `prior_tick_quantile_grid` 가 `np.partition(kth=[75,80,85,90])` 로
   여러 순위를 한 번에 뽑는다. 이것을 순위마다 따로 부르는 쪽으로 바꿔 봤다. 결과는
   비트 동일했지만 실측 108 배열에서 1.42배 느렸다 (93 대 15로 기존 우세). 값이 거의
   다 같으면 introselect 첫 패스에서 정리가 끝나 인접 순위가 거의 공짜로 따라오는데,
   따로 부르면 매번 원본에서 다시 시작한다. 합성 정규분포(고유값 100%)로 재면 반대
   결론이 나온다. 기존 구현 유지, 회귀 테스트만 남겼다 (`ed515b0`).
5. 계측 자체는 결과를 바꾸지 않지만 `ledger.py`·`catalog.py` 가 실행 소스라 코드 지문이
   바뀌었다. `420b9720` → `ea77749e` → `71787e78`.

#### 계좌 시뮬레이션 39% 안쪽 — `mark()` 가 그 38% 였다

같은 조건으로 `_execute_contract` 만 프로파일했다. 자산곡선에 한 점 찍는 `mark()` 가
누적 18.1s 로 계좌 시간의 38% 다. 하는 일보다 호출 오버헤드가 컸다.

```text
mark() 호출         288,816
reserved 접근     1,162,917    mark 당 4.0회
reservations 크기   중앙값 0 · 최대 3      ← 대부분 빈 딕셔너리를 합산하고 있었다
positions 크기      중앙값 1 · 최대 4
```

`CashAccount.reserved` 가 `sum(self.reservations.values())` 인 property 였다. 예약이 거의
없으니 더하는 일은 공짜인데 property + 제너레이터 + `sum()` 호출이 116만 번이었다.
`mark()` 은 그것을 세 군데서 따로 구했고(`reserved_krw` · `available_krw` · `max_reserved`),
`open_qty` 도 포지션마다 두 번 불렀으며(`equity` · `max_positions`), 6키 dict 을 28만 번
만들어 숫자 5개만 꺼내 쓰고 버렸다.

셋을 고쳤다 — `reserved` 캐시(예약이 바뀔 때만 재합산), `mark()` 안에서 한 번씩만 구하기,
`EquityCurve.write()` 로 dict 없이 바로 쓰기 (`0147bb0`).

  계좌 24.7s → 20.4s (1.21배) · 전체 53.2s → 49.8s (약 6%)

**밟을 뻔한 것.** 처음에 `held = cash` 로 시작해 누적했는데 원본은 `cash + sum(...)` 이다.
`(cash+a)+b` 와 `cash+(a+b)` 는 마지막 자리가 다를 수 있다. `held = 0` 에서 시작해 현금을
마지막에 더하도록 맞추고 20만 케이스로 확인했다. 성능 수정이 원장 숫자를 바꾸는 경로는
대개 이런 결합 순서다.

출력은 비트 동일하다 — 원장 2,931행 84열, 자산곡선 1,771,878행, 주문 6,368행, 계좌
summary 4개. 차이는 출력 경로 문자열뿐이었다.

**남은 것.** `day()` 자체가 11.6s 다. 사건 틱마다 도는 파이썬 루프이고, 줄이려면 캐시나
호출 축소가 아니라 로직을 numba 로 내려야 한다. `check_exit` 32만 회(2.9s),
`fill.advance` 6.5만 회(1.7s)가 그 안에 있다. 성격이 달라 여기서 멈췄다.

## 고친 것

### 버그

| 무엇 | 증상 | 어떻게 발견 |
|---|---|---|
| `block_summary` 의 `net_total_excluding_top3` | 블록 3개 이하면 항상 `0.0`. "상위를 빼도 0" 으로 읽히는 오해 | e2e 결과를 읽다가 |
| `FILLED_ONLY` 의 `fill_rate` | 분모와 분자가 같아져 **항상 100%**. 관측이 아니라 필터가 만든 값인데 Agent 에게 "체결은 잘 되고 있다" 고 알려주고 있었다 | 두 population 을 나란히 재다가 |
| `tick_size_bps` 가 `Book` 을 새로 만듦 | 테스트가 `catalog.Book` 을 대체하는데 새로 만들어 `AttributeError` | 테스트 |
| 호가 없는 원본에서 그룹 전체 중단 | 공유 계산 실패가 종목-일 그룹을 통째로 멈춤 | 테스트 |
| Agent 어휘가 손수 만든 7필드 목록 | `observed`·`threshold_policy` 를 버려 스케일을 모르고 임계를 박음. 생성·정제가 서로 다른 목록 | 코드 해부 (관측 16) |
| 임계 규칙이 검증에 없음 | 9개 전략 중 5개가 `execution_only`/`derived_duplicate`/`derived_input_only` feature 를 조건으로 씀 | 코드 해부 |
| `operators` 가 프롬프트에 두 벌 | 어휘 통일 뒤 중복. 손수 쪽이 더 빈약한데 앞에 나옴 | 어휘 통일 직후 |

### 고친 뒤 — Agent 경계

```text
어휘        catalog.agent_vocabulary() 하나로. feature 36개 x 15필드
            observed(23/36) + threshold_policy 포함
검증        catalog.condition_problem() — 임계 연산자의 직접 입력만 막는다
            compare(spread_bps, 20) 거절 · compare(ratio(spread_bps, x), 3) 허용
            거절할 때 duplicate_of 로 대안을 함께 준다
프롬프트    해법 예시를 넣지 않고 문제만 서술한다
            "raw threshold 는 모든 종목에 같은 숫자가 맞아야 한다는 뜻이다"
            스키마 예시는 "최소 형태이지 따를 템플릿이 아니다" 라고 밝힌다
```

예시를 안 넣은 것은 측정 설계 때문이기도 하다. 지금 어휘와 검증 둘을 바꿨는데
예시까지 넣으면 셋이 섞여 무엇 때문에 달라졌는지 못 가른다. 3차에서 조합
사용률(현재 3/9)이 안 오르면 그때 예시만 넣고 다시 잰다.

### 오판 — 기록해 둘 가치가 있는 것

작업 도중 틀리게 잡았다가 고친 것들이다. 같은 실수를 반복하지 않으려고 남긴다.

**가장 값비쌌던 둘은 관측 1·2 에 남겨 뒀다.** 둘 다 같은 종류다 — 기준선을 잘못
잡으면 관측 자체가 틀리고, 그 틀린 관측을 근거로 다음 판단을 하게 된다. 코드가
멀쩡해도 이런 일이 생긴다는 것이 요점이다.

```text
관측 1   mid 를 기준선으로     → "방향이 졌다" 가 성립하지 않는 진술이었다
관측 2   taker 를 반사실로      → "미체결이 전부 음수" 가 틀린 보고였다
```

두 경우 다 **숫자는 맞고 질문이 틀렸다.** 검산으로는 안 잡힌다.

**mid 를 기준선으로 잡음.** `direction_gross_bps` 를 mid 이동으로 정의하고
"edge 는 기계적, direction 이 진짜" 라는 판단을 열 이름에 박았다. mid 는 아무도
거래하지 않는 가격이고 두 큐를 뭉갠다. bid/ask 다섯 열로 교체했다.

**taker 를 반사실 기준으로 잡음.** 미체결에 "그 틱에 시장가로 샀다면" 을 붙였다.
스프레드 한 폭을 얹고 시작해 거의 항상 음수가 나왔고, 그 결과 "미체결이 전부 음수"
라는 잘못된 관측을 보고했다. BID1 게시가 기준으로 고치니 6.5%가 양수였다.

**종목 쏠림을 경고로 씀.** "한 종목이 38%를 만들면 다음 구간에서 사라진다" 는
종목별로 파라미터를 맞췄을 때의 얘기다. 이 Workflow 는 같은 수식을 전 종목에
똑같이 적용한다.

**`FILLED_ONLY` 를 깎아 말함.** "94%를 버린다" 고 했는데 그것은 **행 수**를 센 것이다.
손익 기여로 보면 미체결은 0 이고 총 순이익을 만드는 것은 체결뿐이다 (관측 9).

**"1~5번은 실행 의미가 안 바뀐다" 고 분류함.** `tick_size_bps` 를 Catalog 에 등록하면
`_catalog_for_agent()` 를 통해 Agent 어휘에 자동으로 들어가 프롬프트가 바뀐다.
진단 전용 열로 돌렸다.

**"프롬프트가 커져서 tool 이 필요하다" 고 함.** 실측하니 가장 큰 `feedback_prompt` 가
30.3 KB 이고 그중 58%가 Catalog 라 tool 로 뺄 수 없는 부분이다. 새 열 31개가 늘었어도
프롬프트는 거의 안 커졌다 — 요약값으로 압축돼 들어가기 때문이다 (`path_observation` 188자).

**"4·5번은 프롬프트 문안 작업" 이라고 분류함.** 프롬프트에 "X 를 보고 판단하라" 고
쓰려면 X 를 프롬프트 안까지 배달하는 코드가 필요하다. 실제로는 데이터를 만드는 곳
1군데, 값을 나르는 곳 3군데, 실패를 복구하는 곳 1군데를 같이 고쳤다.

**"정합 X · 수익 O 가 나와야 장치가 값어치를 한다" 고 함.** 반대쪽 칸
(`정합 O · 수익 X`)도 똑같이 대각선 밖이고, 이 저장소 상황에서는 오히려 더 중요하다.
그리고 `수익 O` 자체가 드물 것이므로 그것을 기준으로 걸면 판정이 불가능해진다.
장치의 값어치는 **verdict 가 net 과 중복이 아닌가**로 봐야 한다.

**처리량 추정이 크게 빗나감.** 헐거운 조건(`book_imbalance > 0.55`)으로 재서
11시간을 예상했는데 실제로는 훨씬 빠르다. 임계가 빡빡한 실제 전략은 신호가 적다.

---

## 지금 모르는 것

- **Refinement 의 feedback 텍스트를 아직 안 읽었다.** Agent 가 부모의 정합 결과를
  보고 무엇을 근거로 삼았는지, 어느 feature 를 못 봐서 막혔는지가 거기 있다. E6(원장 조회
  tool)의 판단 근거다.
- **진입 후 방향 예측이 왜 6% 인가.** 가설이 나쁜 것인지, 그 항목이 이 시장에서
  원래 예측 불가능한 것인지, 아니면 항목의 정의가 잘못된 것인지 구분이 안 된다.
  표본이 6개뿐이다.
- **verdict 가 갈리는 폭이 얇다.** 6개 중 1개만 다른 값이었다. 후보를 늘리면
  분포가 생기는지 봐야 한다.
- **v2 예측 항목이 Agent 예측과 만났을 때도 갈리나.** 관측 13 은 원장 관측만 재본
  것이다. 가설이 실제로 어떤 답을 쓰는지는 다음 캠페인이 답한다.
- ~~**`ALL_DECISIONS` 가 체결 수를 늘리는 방향으로 미는가.**~~ **닫혔다 (관측 20).**
  4차에서 다섯 중 넷이 부모보다 나빠졌고 셋은 gross 부호가 뒤집혔다. 세 날 모두 같은
  방향이다. 남은 질문은 이 렌즈를 고칠지 뺄지다.
- **정합이 다음 라운드를 바꿔야 하는가.** 지금 verdict 는 기록일 뿐이고 Refinement
  라우팅에 쓰이지 않는다. `CONTRADICTED` 면 "진입식을 다듬어라" 가 아니라 "가설을
  다시 써라" 로 가야 한다는 설계는 아직 코드가 아니다.

---

## 다음

- ~~`window=100` 재측정~~ **닫았다 (관측 19).** 100 유지. 두 방식 모두 창을 늘릴 근거가
  측정으로 안 나왔다. 시계 기준 창(종목 간 편차 제거)은 별개 실험으로 남긴다.
- **낙관 편향을 지표로 만든다.** 4차 OOS 에서 `bid_move` 예측 POSITIVE 15/15 에 관측
  POSITIVE 0/15, `fill_opportunity_selection` 예측 MORE 11/15 에 관측 MORE 0/15 다.
  무난한 답 비율만 재고 있는데 낙관 비율이 더 중요하다.
- **생성 단계에 repair 가 없다.** 정제에는 11군데 있는데 생성에는 0이다. 루나는 한 번에
  통과하지만 약한 모델로 바꾸면 캠페인이 통째로 실패할 수 있다. **그리고 variant 하나가
  거절되면 가설이 통째로 빠진다** — 5차에서 그렇게 가설 하나를 잃었다 (관측 27).
- **검사를 늘리는 것의 대가.** 관측 26·27 이 같은 이야기다. 검사가 옳아도 예외를 안 파면
  옳은 식을 죽인다. 5차에서 정제 절반과 가설 하나를 그렇게 잃었다. 새 검사를 넣을 때는
  "이 검사가 지금까지 나온 식 중 몇 개를 죽이는가" 를 먼저 재야 한다.
- **자식 탐색 격자가 대부분 1이다.** 12개 중 8개. 자식은 부모 파라미터만 물려받는다.
  전수로 바뀌어 헛도는 문제는 사라졌지만, 자식이 탐색할 것이 없다는 사실은 그대로다.
- **`bid_move_bps` 를 어떻게 할지.** LONG 가설이 "안 오른다" 고 쓸 수 없어 예측이 고정되고,
  중앙값 집계라 관측도 고정된다 (관측 23). 평균으로 바꾸면 15개 중 4개가 POSITIVE 가 된다.
  꼬리에 흔들리는 대가를 받아들일지 정해야 한다.
- **`fill_slippage_bps` 의 POSITIVE 를 지울지.** BID1 지정가는 시장이 내려와야 체결되므로
  게시가보다 올라간 뒤 체결되는 일이 구조적으로 없다. 162건에서 한 번도 안 나왔다.
- **스프레드를 노린 가설을 Agent 가 쓰게 할지.** 4차의 gross 는 전부 진입 스프레드에서
  나왔는데 (관측 21) 두 가설 다 방향을 예측했다. 프롬프트에 예시가 한 줄 있지만
  실제로 쓴 적이 없다.
- **목적함수.** `net_bps_total` 은 합이라 거래를 줄이면 좋아진다.
- **죽은 코드 646 KB.** `modules/direct_evidence.py` 를 읽고 나서 판단한다 (관측 17).
- **6 run 뒤 고칠 것 (순서).** 코드 지문이 바뀌므로 3차 등록은 이 뒤에.
  → **1~6 과 OPENBLAS 스레드, 날짜 검사는 정본에 반영했다 (`9f8fb9b`). 같은 quantile 이름을 두 입력에
  쓴 식을 검사가 거절한다 (`765cdbd`, 관측 32 편차 ②). 7 은 사용자 결정으로 보류, 8 은 보류.
  새 지문이니 다음 실험은 새 등록.**
  1. #3 대조표에서 조건 금지 feature 제외  2. #6 생성 프롬프트 v1 칸 이름 제거
  3. #4 어휘 note "zscore 금지" 삭제  4. #1 정제 프롬프트를 검증 규칙에 맞춤
  5. #2 빈 `post_entry_feature_changes` 제거 또는 채움  6. zscore 예외를 "z-score 의 산술 결합" 까지
  7. 쪼갠 생성(B)을 `--split-generation` 옵션으로, ① 프롬프트에 "목록 이름만 · 시간 연산 금지" 강화
  8. #5 observed 재측정 (250종목 · 안 읽은 날 하나)
- ~~메모리 `과거만` 스위치~~ **넣었다** (`--memory-past-only`). 6주 데이터라 앞쪽 창은 메모리가
  거의 빈다는 대가는 그대로.
- **메모리와 가설 다양성.** rolling 에서 R3~R5 가 R2 의 여섯 축을 반복했다 (관측 34). 생성 프롬프트에
  "메모리에 있는 축과 다른 것을 최소 N개" 를 넣을지, 아니면 그대로 둘지.
- **문턱 격자 위쪽.** 60 bps 는 spread 비율 p99 밖이다. 격자를 25~50 으로 좁힐지, 아니면 그대로
  두고 60b 가 뽑힐 때 체결이 얇아지는 것을 받아들일지.
- **정본 반영.** ~~지문 `fe8a40e5`~~ → ~~`5e1c7b1f` (52 파일, 문턱 기본 켬 + 검사 넷)~~ →
  지금은 `420b9720` (55 파일). 관측 34 뒤에 계좌·자금, `--all-stocks`, OOS2,
  15:20 마감이 들어갔다. 기존 Experiments 는 이어 돌리지 않는다.
