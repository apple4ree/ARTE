# Canonical tick research framework

현재 정본 연구 경로는 `python -m framework research` 하나다.

`--all-stocks`는 날짜별 stock_batch의 주식(ST)을 사용한다. 파일 부재·유효 호가 부족·
체결 관측 부재는 `universe.json`에 남기며 종목을 수익률로 고르지 않는다.
`--variants-per-hypothesis 4`는 가설마다 서로 다른 진입식 4개를 요구한다.
`--oos2-start YYYYMMDD --oos2-end YYYYMMDD`를 붙이면 Final 뒤에 고정 전략을
NAS 호가 스냅샷으로 추가 평가한다. 결과는 `07_oos2/`, 현재 단계는 `status.json`에 저장한다.
OOS2 신호의 체결량은 잔량 변화 proxy이고 체결 판정에는 관측되지 않은 체결량을 넣지 않는다.
종목 분류는 OOS2 이전의 가용 stock_batch를 쓰며 분류 미확인 코드와 데이터 공백을 따로 기록한다.

현재 Workflow는 옛 FeatureProfile → Evidence → Grounding 단계를 실행하지 않는다.
거래 결과 진단은 `evaluation/diagnose.py`를 직접 사용한다. 옛 정제·검증 경로(`modules/refinement.py`,
`implementation.py`, `executable.py`, `validation.py`, `grounding.py`)는 2026-10-21 지웠다.
논문 그림·초안 생성 스크립트는 `workflows/`에서 제거했다. 비교군 실행과 표 계산은 유지한다.

## 업비트 원화 시장에서 실험하기

`python -m framework.upbit`은 NAS의 10단계 호가를 기존 Market Discovery, 백테스트, 계좌에 연결한다.
한 번에 CSV 또는 Parquet 한 형식만 읽는다. 원본 경로는 서버에서 읽을 수 있는 파일로 지정한다.
기존 한국 주식 연구의 기본 설정은 유지된다.

```bash
run=framework/Experiments/upbit-btc-eth-20261115-00
python -m framework.upbit --input orderbooks_20261115_0000.csv \
  --symbols KRW-BTC KRW-ETH --market-discovery --output "$run"
```

기본 진입 조건은 최우선 매수 잔량이 매도 잔량의 3배를 넘는 순간이다.
다음 호가에서 매수하고 30초 후 처음 받은 호가에서 매도한다. 양쪽 모두 10단계 잔량 안에서 소수 수량으로 계산한다.
초기 자금은 1천만 원(`--cash`), 한 번에 10만 원(`--notional`), 가정한 왕복 비용은 0.1%(`--fee-bps 10`)다.
한국 시각 자정에 날짜를 나눈다. 수신 지연이 5초를 넘는 호가는 제외한다.
청산 전에 날짜가 끝나거나 호가가 5초 넘게 끊기면 해당 거래는 손익에서 제외한다.

같은 호가로 진입식을 바꿀 때는 원본을 다시 복사할 필요가 없다.
`--signal`에는 `contract.json`의 `entry_program.signal`에 해당하는 식을 넣는다. 결과 폴더는 매번 새 경로를 쓴다.

```bash
run=framework/Experiments/upbit-btc-eth-20261115-00
echo '{"op":"compare","input":{"op":"primitive","primitive_id":"book_imbalance"},"comparator":">","value":0.7}' > signal.json
python -m framework.upbit --prepared "$run" --signal signal.json --output "${run}-signal07"
```

`summary.json`은 계좌 요약, `trades.parquet`은 거래 내역, `ledger.parquet`은 진입 판단 기록이다.
`--market-discovery`를 켜면 반복된 호가 변화가 `market_discovery.json`에 남는다.
현재 지원 범위는 호가 기반 모의거래다. 실제 체결 흐름, 지정가 대기열, Agent 자동 정제는 포함하지 않는다.

## 기존 실행 결과 조회

`python -m framework result perf2_ask1_top250_20260421`은 저장된 실행 상태와 Final 전략 계좌의 완료·미완료·오류 건수를 보여준다. 순위는 계좌 손익이 확인된 완료 전략의 순손익 순서다. 새 백테스트는 실행하지 않는다.

`--strategy KS001__D1`을 붙이면 한 전략의 기록된 손익, 미청산 포지션, 오류 또는 입력 누락의 근거를 본다. 과거 실행에 세부 사유가 없으면 미기록으로 표시한다. 서버 Agent는 같은 명령에 `--json`을 붙여 전체 순위와 근거 경로를 받는다. 실행 ID 대신 실행 폴더 경로도 쓸 수 있다.

## 연구 흐름

```text
Knowledge Strategy Agent
  → causal LONG entry expression 검사
  → Discovery 파라미터 격자 전수 탐색
  → Discovery 청산 조건 탐색
  → Discovery 거래 진단 → Feedback → 새 진입식 → Discovery 파라미터 탐색
  → 판정 구간 점수로 다음 정제 라운드의 부모 선택
  → 부모와 실행 가능한 자식 전체 동결
  → Validation 고정 평가
  → Final 고정 평가
```

1. Knowledge Agent는 관측값 카탈로그와 허용된 과거 연구 메모리로 진입식을 만든다.
2. 파라미터와 부모의 청산 조건은 Discovery에서 고른다. 자식은 청산 조건을 따로 제안하지 않으면 부모의 청산을 물려받는다.
3. Feedback은 Discovery 거래 기록만 읽는다. 다음 라운드 부모는 Discovery 체결 30건
   이상인 자식 중 판정 점수로 고른다. 별도 판정일이 없으면 Validation을 쓴다. 판정에 실패한 후보는 제외한다.
4. 부모와 실행 가능한 자식 전체를 보존한다. Final 직전의 Validation 평가로 대상을 줄이지 않는다.
5. Agent 메모리에는 Discovery·Validation을 사용하며, Final·OOS2 결과는 넣지 않는다.

발굴 구간의 첫 진입식 파라미터 탐색에서는 주문·거래 원장과 계좌 요약을 저장한다.
최대 낙폭은 모든 호가에서 계산한다. 이 후보들의 호가별 자산곡선 파일
(`equity.parquet`)도 필요하면 `research` 명령에 `--save-discovery-equity`를 붙인다.
청산 탐색, 정제, Validation·Final·OOS2는 기존 저장 방식을 따른다.

정제 라운드가 끝나면 선택되지 않은 파라미터 조합과 라운드 판정에 쓴 원장·주문·자산곡선을 정리한다. 각 동결 전략이 실제로 선택한 발굴 장부와 공유 원장은 다음 정제 및 성과 조회를 위해 보관한다. 탐색 요약, 최종 Validation·Final 장부는 유지한다. 실행 폴더의 `work_log.md`와 `trajectory.jsonl`에 라운드별 정리 파일 수와 바이트를 남긴다.

`validation_used_for_selection=false`는 최종 평가 대상 선별에 대한 값이다.
`selection_scope=FINAL_EVALUATION_SET`과 `validation_used_during_refinement`를 함께 기록한다.
`frozen_before_validation`은 정제 중 Validation 사용 여부를 반영하며, `frozen_before_final`은 참이다.

`Final`은 이 Workflow의 마지막 날짜 블록이다. 독립적인 terminal OOS나 실거래 수익을
자동으로 뜻하지 않는다.

## v0.2 시연 · 관측에서 전략까지

`--observation-rounds 2`를 주면 Agent가 발굴 구간에서 관측식 두 개와 틱 간격을 고른다.
다음 회차에는 앞서 관측한 구간 수와 패턴 빈도를 보고 관측식이나 간격을 바꾼다.
`--market-discovery`만 주면 v0.1의 고정 지표 방식이 유지된다. 두 옵션을 모두 빼면 기존 진입식 생성으로 시작한다.

아래 예시는 동화약품과 삼성전자를 사용한다. KRX 시세와 Agent 실행 환경이 필요하다.
발굴은 2026/03/16~17, 검증은 03/18, 최종 재생은 03/19다. 시연에서는 청산 탐색과 추가 정제를 껐다.
같은 명령을 다시 실행할 때는 새 출력 폴더를 지정한다. Agent가 만드는 식과 가설은 실행마다 달라질 수 있다.

```bash
run=framework/Experiments/arte-v02-demo
python -m framework research --output "$run" --memory "$run/memory.json" \
  --symbol 000020 --symbol 005930 --discovery-date 20260316 --discovery-date 20260317 \
  --validation-date 20260318 --final-date 20260319 --observation-rounds 2 \
  --strategy-count 1 --variants-per-hypothesis 2 --trials-per-strategy 4 \
  --workers 2 --optuna-processes 1 --no-exit-search --refinement-rounds 0
python -m framework.research_graph --run "$run" --schema ''
```

| 궁금한 점 | 확인할 곳 |
|---|---|
| 무엇을 어떻게 관측했나 | `market_discovery.json`의 `rounds[].plan`과 `patterns` |
| 어떤 해석을 붙였나 | `alpha_schema.json`의 사건, 환경, 성질, 예상 방향, 신호 출력 |
| 어떤 전략으로 구현했나 | `01_knowledge_strategies.json`의 `schema_id`와 `entry_expression` |
| 어떤 평가를 받았나 | `python -m framework.research_graph --run "$run" --strategy 전략ID` |

`--schema` 뒤에 검색어, 가설 ID 또는 패턴 번호를 넣으면 해당 가설과 전략 목록이 나온다.
예를 들어 `R2P6`은 이 실행의 2회차에서 여섯 번째로 나온 패턴이다.
`changes`의 두 숫자는 관측 간격을 k로 둘 때 t−2k에서 t−k까지, t−k에서 t까지의 변화 방향이다.
`[-1, 1]`이면 감소 후 증가했다. 값이 0을 넘었는지는 별도로 봐야 한다.
발생 횟수는 유효한 비중첩 표본 구간에서 센다. 실제 진입식은 각 틱에서 평가하므로 주문 건수와 다를 수 있다.

### 첫 시연에서 실제로 나온 결과

[작업 일지 #20](https://github.com/apple4ree/ARTE/issues/20) · 실행 ID `arte-v02-demo` · 가설 `AS-d448d8f3adfd9eba`

1차는 최우선 호가 잔량과 체결량의 매수·매도 불균형을 3틱 간격으로 관측했다.
2차는 잔량을 1~3호가 합으로 확장하고 체결량 불균형에 5틱 이동평균을 적용했다.
5틱 간격으로 잔량 불균형이 두 번 증가하고 체결 흐름이 감소 후 증가한 패턴 `R2P6`이
유효 표본 33,607개 중 2,198개에서 관측됐다. 이후 가격이 상승할 수 있다는 가설에서 두 진입식을 만들었다.

| 진입식 | 실제 조건 | 2026/03/19 모의 체결 | 계좌 순손익 |
|---|---|---:|---:|
| `KS001__D1` | 잔량 불균형이 두 구간 연속 증가하고 최근 구간 체결 흐름이 증가 | 9건 | −20,450원 |
| `KS001__D2` | 최근 5틱 중 3틱 이상에서 두 지표가 각각 5틱 전보다 증가 | 9건 | −23,188원 |

두 식 모두 체결 흐름의 선행 감소를 필수 조건에서 뺐다. 따라서 이 결과는 각각의 진입식에 해당한다.
이 표만으로 원래 패턴의 수익성을 판단할 수 없다. 두 전략은 각각 초기 현금 1,000만 원으로 재생했고 순손익은 원 단위로 반올림했다.
실행 폴더가 있는 서버에서는 다음 명령으로 관측식, 가설 및 세 단계의 평가를 함께 확인할 수 있다.

```bash
python -m framework.research_graph --run framework/Experiments/arte-v02-demo --strategy KS001__D1
```

### 정제 Agent와 원형 패턴 대조

위 시연 명령에서 새 출력 폴더를 지정하고 `--refinement-rounds 0`을 아래 옵션으로 바꾼다.

```bash
--refinement-rounds 1 --refinement-population ALL_DECISIONS \
  --refinement-max-proposals 1 --refinement-trials-per-strategy 4 --effort low
```

전략별 `summary.json`과 Research Graph의 평가에는 다음 세 결과가 남는다.

| 필드 | 비교 대상 |
|---|---|
| `declared_consistency` | 준비 구간 이후 각 틱에서 선언한 조건의 교집합과 실제 신호 |
| `pattern_alignment` | 관측식과 맥락식의 연속 변화가 원형과 일치하는 진입 판단 수와 그중 체결된 수 |
| `path_alignment` | 전략이 예측한 경로와 거래 후 관측한 경로 |

관측 라운드에서 생성된 전략은 자식에게도 원형을 전달한다. 패턴 번호는 한 실행 안에서만 유효하다.
원장의 `pattern_match`는 체결 여부와 관계없이 진입 판단 틱에서 계산한다. 과거 값이 부족하면 비워 두고
요약의 `unknown`에 센다. 정제 Agent는 발굴 장부에서 `group_ledger_rows`의 `pattern_match`로
그룹을 비교할 수 있다. 세 결과는 정제 근거로 쓰며 선택 점수에 더하지 않는다.

## 계좌와 실행 프로필

연구 CLI 기본은 공용 계좌와 `trailing900` 청산이다. 후보마다 독립 계좌를 두고,
같은 후보의 종목들은 현금을 공유한다. Discovery 탐색과 정제의 다음 부모 선택은
수익 상위 체결 3건을 제외한 `net_pnl_krw_without_top3`를 쓴다. 보고용 순손익은
`net_pnl_krw`에 기록한다. US에서도 이 필드명은 유지하지만 값의 통화는 USD다.
bps는 거래 수익률과 손실 진단용으로 함께 기록한다.
주 탐색에서 계좌 지표가 빠진 결과는 bps 점수로 대체하지 않고 후보 선택에서 제외한다.
반복 실행 요약의 수익 후보 수도 원화 순손익으로 집계한다. Agent 메모리는 새 계좌 결과의
원화 순손익을 저장·정렬하며, 기존 bps 결과가 함께 있으면 단위별로 순위를 나눠 표시한다.

아래 금액·시간·비용은 한국장 설정이다. US는 `FRAMEWORK_MARKET`과 실행 프로필로 바꾼다.

| 항목 | 규칙 |
|---|---|
| 방향 | LONG |
| 자금 | 알고리즘별 초기 1천만원, 같은 알고리즘의 모든 종목이 공유 |
| 주문 | 기본 매번 최대 100만원, 주가로 나눈 수량의 소수점은 버림. 1주 미만이면 주문하지 않음 |
| 시간 | 09:00 이상 15:20 미만. 종가 단일가 구간을 일반 체결로 계산하지 않음 |
| 결정 | 포지션이 없을 때 매 틱 |
| 진입 | BID1 지정가, 최대 10초 또는 100틱 |
| 진입 큐 | 게시 시점 BID1 표시 잔량 뒤에서 대기, 가격 이동만으로 체결하지 않음 |
| 청산 | CLI 기본은 최고 ASK1 대비 -20bp 추적 지정가, 손절 없음. 청산 탐색을 켜면 Discovery에서 선택한 조건 적용 |
| 청산 대기 | CLI 기본은 ASK1을 따라 재게시하며 최대 900초 대기, 이후 시장가 청산 시도 |
| 최대 보유 | 900초에 시장가 청산 시도. 유동성이 부족한 잔여 수량은 다음 호가에서 재시도 |
| 비용 | 실제 BID/ASK 가격에 스프레드 포함, 왕복 명시 비용 23bp를 한 번 차감 |

큐는 스냅샷 데이터로 만든 근사다. 실제 주문 추가·취소와 정확한 큐 순번은 관측하지
못한다.

부분 매수·매도는 모두 1주 단위다. 지정가는 실제 주문 대금과 비용을 예약하며, 시장가는
호가별 가격 차이를 고려해 주문 예산과 비용을 예약한다. 해당 날짜의 마지막 유효 호가에서
청산을 시도하되, 부족한 잔여 수량은 다음 평가일로 넘기고 종료까지 남으면 미완료로 기록한다.
이 방식은 종가 단일가 매매를 재현하지 않는다. 과거 15:30까지의 배열 캐시는 재사용하지 않는다.

## 실행

```bash
python -m framework research \
  --output framework/Experiments/my_run \
  --symbol 005930 \
  --discovery-date 20260316 \
  --validation-date 20260317 \
  --final-date 20260318
```

날짜는 `YYYYMMDD` 형식이어야 하며 `Discovery < Validation < Final` 순서를 지켜야 한다.

Agent 검색 의존성과 고정 revision의 모델을 준비한다. 이 서버에는 설치·다운로드가 끝나 있다.

```bash
python -m pip install -r framework/agents/requirements.txt
python -m framework.agents.retrieval --prepare-models
```

새 `research` 실행의 생성·정제·수정 호출은 카탈로그와 허용된 실험 메모리를 검색한다.
프롬프트에는 전체 feature 목록의 짧은 설명과 operator 규격을 넣고, `search_research`와
`get_research_document`로 상세 정의를 조회한다. Codex는 MCP, HTTP 모델은 Function Calling을 쓴다.
정제에서는 현재 가설·전략식과 관련된 과거 실험 5개를 먼저 검색해 제공한다.
메모리의 기존 날짜 필터와 Final·OOS2 제외 규칙은 검색 전에 적용한다.

검색은 BM25와 다국어 임베딩 검색 순위를 RRF로 합치고 Cross-Encoder로 후보를 재정렬한다.
벡터 검색은 로컬 메모리의 Qdrant를 사용한다. 임베딩은 문서 내용과 모델 revision을 키로
`~/.cache/tick-finance/retrieval/`에 저장한다. `FRAMEWORK_RETRIEVAL_CACHE`로 위치를 바꿀 수 있다.
모델은 ONNX로 CPU에서 실행한다. 모델이나 의존성이 없으면 BM25 순위를 사용하고
검색 결과·호출 기록의 `warnings`에 원인을 남긴다. 런타임에 모델을 자동 다운로드하지 않는다.

생성 시 검색 입력은 `research_access.json`에 저장한다. 입력·모델 설정이 달라지면 저장된
생성 응답을 재사용하지 않는다. 정제는 LangGraph로 실행하며 각 branch의
`agent_checkpoints.sqlite`에 완료한 단계와 응답을 저장한다. 같은 입력으로 재개하면
완료한 Agent 호출을 반복하지 않는다. 실패 기록은 `agent_checkpoints.errors.jsonl`에 남는다.

`strategy_agent_invocation.json`과 정제의 `agent_result.json`에는 호출 시간, 입력·응답 글자 수,
제공된 실제 토큰 사용량, 도구 호출과 검색 문서 ID가 들어간다. 제공되지 않은 usage는
`null`이며, 금액 비용을 추정하지 않는다. HTTP 도구 호출은 최대 8회 왕복 후 최종 응답을
요청하며 전체 호출 시간 제한을 적용한다. 검색 추가로 인한 전략 수익 개선은 측정하지 않았다.

관계 조회는 같은 검색 snapshot을 사용한다. `get_research_relations`는 feature의 원본 데이터
의존성, 실험의 feature 사용, 실행 프로필, 명시된 부모 전략 관계를 돌려준다.
`find_related_experiments`는 지정한 feature를 모두 사용하는 실험을 찾으며 실행 프로필과
Validation 손익 부호로 좁힐 수 있다. 새 메모리에 실행 프로필 해시와 명시된 부모 전략을
보존한다. 설정이 없는 옛 기록은 같은 설정으로 취급하지 않는다. 실행 프로필 일치는
거래일·종목·시장 상황의 일치를 뜻하지 않는다. 관계에서 시장 인과관계를 추론하지 않는다.

새 실행과 재개 실행은 output 바로 아래 `trajectory.jsonl`과 `work_log.md`에 기록을 덧붙인다.
실행·단계·Agent 호출의 시작과 결과, 도구 조회, 관련 실험, 공개된 판단 요약, 정제 선택,
체크포인트 재사용과 오류를 남긴다. 호출 ID와 실행 시도 ID로 연결하며 Markdown은 같은
이벤트를 사람이 읽는 형태로 저장한다. 원본 프롬프트와 내부 사고 원문은 기록하지 않는다.
작업일지는 Agent 검색 대상에 넣지 않는다. 개별 Agent 호출은 기본적으로
`~/.cache/tick-finance/agent-journal/`에 기록하며 `FRAMEWORK_JOURNAL_DIR`로 바꿀 수 있다.

Agent 호출 대신 저장된 JSON을 쓰려면 `--strategy-source`를 추가한다. 주요 탐색 옵션은
`--strategy-count`, `--trials-per-strategy`, `--optuna-processes`,
`--refinement-rounds`, `--refinement-max-proposals`, `--workers`다.

`--portfolio-mode fixed`가 기본이므로 생략해도 고정 금액·원화 순손익으로 실행한다.
`--portfolio-mode compound`는 주문 시점 평가자산의 10%로 수량을 계산한다.

새 `research` 실행은 `--order-latency-ms 100`이 기본이다. 100ms는 실측값이 아닌 고정
시나리오이며 `--order-latency-ms 0`으로 끌 수 있다. 신규 진입·청산·취소·정정은 전송 시각에
지연을 더한 뒤 해당 종목의 첫 관측 호가에서 도착 처리한다. 도착 호가까지의 과거 거래는
새 주문에 사용하지 않는다. 지정가 가격과 수량은 전송 시점에 고정하고 대기 잔량은 도착
시점에 잡는다. 취소·정정이 도착하기 전에는 기존 주문이 체결될 수 있다. 지정가가 도착 시
반대 호가와 교차하면 지정 가격 이내의 잔량만 즉시 체결한다. 데이터가 끝나면 미래 체결을
만들지 않고 미청산 보유를 남긴다. 시세 수신 지연과 체결 통보 지연은 별도로 모사하지 않는다.
직접 지정한 실행 프로필이 우선하며, 기존 프로필에 지연 설정이 없으면 0ms로 처리한다.
각 단계는 초기자금으로 새로 시작하고, 같은 단계 안에서는 날짜가 바뀌어도 자금을 이어간다.
`canonical.run_backtest()`와 `canonical.profile()`의 기본값도 같은 공용 계좌 방식이다.

같은 종목·날짜의 데이터와 지표를 재사용하고 독립 알고리즘 계좌를 병렬 처리한다.
같은 진입식은 직렬화한 해시로 한 번만 계산하고 후보끼리 결과를 공유한다.
한 계좌 안의 종목들은 공용 자금 때문에 시간순으로 처리한다. 기존 실험 결과는 코드를 바꿔도 자동으로 재계산되지 않는다.

전종목 원본 cache만 준비할 때는 별도 명령을 쓴다.

```bash
python -m framework common-stock-cache \
  --stock-batch \
  --date 20260316 \
  --output framework/FeatureProfileExecutionAligned/CommonStockCache/ALL_STOCKS_ASSET_TYPE_ST
```

## 실행 관계와 호가 흐름

새 실행은 `research_graph.sqlite`에 실행·시도·Agent 호출·조회 자료·전략·평가·파일 관계를
저장한다. 각 관계에는 근거 이벤트 ID가 있다. 원본 JSON·Parquet은 그대로 유지한다.
종료하거나 예외로 중단되면 `research_graph.json`과 `monitoring_summary.json`을 내보낸다.
강제 종료로 내보내기가 없더라도 SQLite를 조회하거나 trajectory에서 다시 만들 수 있다.

```bash
python -m framework.research_graph --run framework/Experiments/my_run
python -m framework.research_graph --run framework/Experiments/my_run --strategy KS001__D1__R01__FO01
python -m framework.research_graph --run framework/Experiments/my_run --node 'feature:book_imbalance'
python -m framework.research_graph --run framework/Experiments/my_run --rebuild
```

모니터링 요약은 이벤트·노드 수, 오류, 같은 호출 안의 동일 도구 요청 반복, Agent 소요 시간,
종료 이벤트가 없는 호출을 집계한다. 종료 기록 부재가 프로세스 생존을 뜻하지는 않는다.
반복 조회도 자동으로 오류로 판정하지 않는다. 조회 관계는 실제 참고·판단 개선의 증거와 구분한다.

### 여러 실행의 전략 변경과 검증 결과 찾기

완료·재개한 실행은 출력 폴더 옆 `agent_memory.json`에 실행 이름과 동결 전략 ID를 한 쌍으로 저장한다.
같은 쌍을 다시 모으면 최신 항목으로 교체하므로 별개의 실행에는 서로 다른 폴더 이름을 쓴다.
검색할 때는 Validation에서 체결이 있는 전략만 사용한다. Final·OOS2 평가는 읽지 않는다.

```text
실행 A의 동결 전략 + Validation + Research Graph ─┐
실행 B의 동결 전략 + Validation + Research Graph ─┴→ agent_memory.json
                                                     ↓ 날짜 필터
                                        검색 가능한 과거 전략과 호출 관계
```

기존 실행을 모으려면 아래 예시의 A와 B를 실제 실행 폴더 이름으로 바꾼다.
`04_frozen_strategies.json`과 `05_validation/units/*/summary.json`이 필요하다.
관찰과 변경 근거는 같은 실행의 `research_graph.sqlite`에서 읽으며 DB가 없으면 `trajectory.jsonl`을 쓴다.
둘 다 없어도 기존 전략과 검증 기록은 검색할 수 있다. 메모리에 거래 장부나 자산 곡선을 복사하지 않는다.

```bash
python -m framework memory --experiment framework/Experiments/A --experiment framework/Experiments/B --out framework/Experiments/agent_memory.json
python -m framework experience --feature book_imbalance --changed-field entry_price
python -m framework experience --outcome negative --comparison improved --before 20260401
```

1. `find_experiences`는 CLI와 같은 조건 검색이다. `--feature`를 반복하면 모두 포함하는 진입식을 찾는다.
   `--role`, `--model`, `--tool`은 같은 호출에서 일치해야 한다. `--profile-sha256`은 실행 설정을 제한한다.
   `--limit`은 1~10개, `--offset`은 건너뛸 개수다. 실행 이름과 전략 ID 순으로 반환한다.
2. `summary`는 전체 일치 전략의 Validation 손익 부호, 부모 대비 변화, 경로 예측 적중 수와 측정 수를 집계한다.
   부모가 같은 실행의 조회 가능 목록에 있고 검증일과 손익 단위가 같을 때만 차이를 계산한다.
   금액은 통화도 확인한다. 차이를 구할 수 없으면 `incomparable`이다. 손익을 실행끼리 더하지 않는다.
   여러 전략을 만든 한 호출은 한 번만 센다. 도구 오류·시간·토큰은 연결된 완료 호출 기준이며
   `tokens_known_calls`와 `seconds_known_calls`는 값이 확인된 호출 수다.
3. `search_research(kind="memory")`로 관찰과 가설의 내용을 검색한다. `get_research_document`에
   `memory:A/KS001` 같은 ID를 넣으면 변경 항목, 근거 ID, 반대 설명, 호출 정보를 읽을 수 있다.
   `get_research_relations`에서 `retrieved_for_refinement`는 정제에 자동 제공된 자료,
   `involved_call → consulted`는 도구가 해당 호출에 반환한 자료다. 각각 `retrieved_memories`,
   `consulted_memories`에 중복을 제외한 문서 수를 담는다. 둘 다 실제 채택 여부는 알 수 없다.
4. 새 실행과 날짜가 겹치면 그 항목을 빼고, 한 실행에서 차단일이나 날짜 누락이 발견되면 공유하는 호출 이력도 뺀다.
   `research --memory-past-only`는 이번 실행 첫날보다 앞선 기록으로 제한한다.
   사람이 쓰는 `experience --before YYYYMMDD`도 지정일 당일은 제외한다.

### 전략 하나를 역추적하는 방법

`--strategy`에 실행 내 전략 ID를 넣으면 `refinements`에서 변경 근거와 변경 전후 조건을,
`evaluations`에서 실행 시도별 평가와 예측 결과를 읽는다.

```text
부모 전략 → 관찰 → 가설 → 실제 변경 → 자식 전략 → 평가 시도
              ↓      ↓
            인용한 거래·집계·체결 비교
```

1. 여러 자식을 다음 라운드에 올릴 때 분기 라운드와 순번을 ID와 폴더에 붙인다.
   예를 들어 `__B01_02`는 1라운드에서 두 번째로 선택된 분기다. 분기가 이어지면 경로를 누적한다.
   같은 단계와 전략의 재평가는 이벤트 ID로 구분한다. 이전 SQLite를 처음 열 때 남아 있는
   평가 이벤트로 시도별 노드를 복원한다. 이미 덮어쓴 파일은 원본 이벤트에 남은 범위만 확인할 수 있다.
2. 관찰과 각 가설의 `evidence_ids`는 해당 호출의 도구 반환값과 직전 응답에서 전달된 근거에 대조한다.
   일치한 ID만 `cites`로 연결한다. 인용된 행의 수치와 장부 해시를 저장하고, 확인하지 못한 ID는
   `unverified_evidence_ids`에 남긴다. 인용 확인은 ID의 출처까지다. 장부 요약만 사용한 경우에는
   거래 ID가 비어 있을 수 있다. `changes`에는 실제 동결된 진입식·파라미터·주문 가격·청산 조건의 차이가 담긴다.
3. `prediction_summary`는 기존 경로 예측 6개를 집계한다. `change_prediction_summary`는 가설에 명시한
   계좌 순손익·청산 완료 건수·주문 체결률의 방향(UP/DOWN/SAME)을 같은 구간의 부모와 비교한다.
   단계별·항목별 적중률은 측정 가능한 예측 중 맞은 비율이다. 실측 누락은 `unmeasurable`,
   비교 기록이 없는 평가는 `without_alignment`로 표시한다. 자유 서술은 관찰과 함께 보관한다.
   이 두 요약은 전략 선택에 쓰지 않는다.

정제 Agent는 현재 전략의 발굴 장부에서 `list_ledger_rows`로 주문을 조회하고,
`group_ledger_rows`로 종목·날짜·주문 상태·종료 사유·체결 대기 시간별로 집계한다.
`find_similar_decisions`는 조회한 주문의 ID를 받아 진입 당시 스프레드(틱), 호가 잔량 불균형,
최우선 호가 잔량 불균형, 최근 20틱 중간가 수익률 중 관측된 값의 백분위 차이 평균이 작은 순으로 찾는다.
두 번째 정제 라운드부터 `compare_strategy_fills`는 직전 전략과 현재 전략의 체결을
종목·날짜·진입 틱으로 맞춰 양쪽 손익과 차액을 보여준다. 같은 시점에도 수량과 가격은 다를 수 있다.
조회 결과는 한 번에 최대 20건이며 FILLED_ONLY에서는 체결만 조회한다.

호가 구간은 미체결 최대 2건과 양수·비양수 체결 사례를 합쳐 최대 8건을 연다.
`find_book_episodes`는 이 표본에서 잔량 불균형 변화 방향과 진단
손익으로 찾고, `get_book_episode`는 의사결정 직전 30초를 읽는다. 원본 경로·파일 크기·수정
시각·tick 범위·관측 해시, 4개 시간 창, 최대 16개 시점의 5단계 호가와 잔량을 돌려준다.
관측 수·관측 간격·빈 시간 창도 보존한다. 매 tick을 그래프 노드로 만들지 않는다.

호가 구간과 시간 창은 `전략 → 관측 구간 → 시간 창 → 다음 시간 창`으로 연결되고,
이를 조회한 Agent 호출도 연결된다. 미래 호가는 반환하지 않는다. Discovery 손익은
사후 진단값으로 따로 표시한다. 잔량 감소만으로 취소·체결을 구분할 수 없고, 일부 스냅샷
adapter의 volume은 잔량 감소 proxy이므로 실제 주문흐름으로 단정하지 않는다.

이 구조는 실패 위치와 근거 출처를 추적하고, 같은 조건의 사례를 비교하는 데 쓸 수 있다.
현재 호가 검색은 해당 branch의 제한된 표본에 대한 조건 조회다. 전체 시장·전체 과거 실험의
호가 유사도 검색, Agent 추론 품질 점수, 수익 개선 측정은 구현 범위에 포함되지 않는다.
실행 전체 관계에는 Final 평가도 있으므로 이 DB와 작업일지는 Agent 입력으로 전달하지 않는다.

관계 조회는 반환된 `data:`·`execution:` 노드에서도 이어 갈 수 있다. `direction`은
`incoming`·`outgoing`·`both`이며, `offset`과 `limit`으로 나눠 읽는다. 기본 50개, 최대 100개다.
검색은 정본 ID·이름·관측 정의와 정확히 일치하는 항목을 근사 재정렬보다 우선한다.
일반 검색 결과는 최대 10개, 호가 구간 검색은 최대 8개이며 오류 응답에 잘못된 인자와
허용 범위를 표시한다. `get_book_episode`는 검색이 반환한 `book_episode:<ID>`와
`episode_id` 필드의 ID를 모두 받는다. 일부 구간의 조회 불가는 호출 기록의 `partial_errors`에
남기고 모니터링에서 전체 도구 실패와 따로 집계한다.

`research --trajectory-lookup conditional`은 반복 도구 오류나 허용된 호가 구간의 관측 오류가
발생하면 같은 도구 응답에 관련 과거 Trajectory를 붙인다. 기본값은 `voluntary`다.
`conditional_without_analysis`는 같은 사례를 선택하고, 힌트와 전체 문서에서 분석 요약을 뺀다.
이 옵션은 생성과 정제 호출의 MCP·HTTP 도구 응답에 적용된다.

자동 조회는 현재 접근권 안의 기록만 구조적으로 훑는다. 임베딩·재정렬·도구 재실행은 하지
않는다. 서버 인스턴스마다 최대 2번 조회하고, 힌트는 최대 2개 사례·후속 3단계·JSON 2,000자로
제한한다. 조회 시간은 0.5초의 soft limit이며 초과나 내부 실패 시 원래 응답을 그대로 돌려준다.
서버가 재시작되면 예산도 초기화되므로 호출 기록의 `mcp_instance_id`로 구분한다.

호출 기록은 힌트의 문서 ID(`auto_lookup`)와 전체 문서 노출(`full_trajectory_ids`)을 나눠
남긴다. 전체 문서 노출만으로 Agent가 절차를 올바르게 적용했다고 판단하지 않는다.
과거 구간의 오류·호가 수·결과를 현재 구간의 관측으로 옮겨 적어서는 안 된다.
개발용 `ResearchIndex.search_trace`는 정답 ID가 검색의 어느 단계에서 밀렸는지 보여준다.
정답 ID는 순위 계산에 쓰지 않으며 Agent 도구에는 이 진단 기능을 노출하지 않는다.

관계 DB는 같은 이벤트의 동시 기록·재생을 한 트랜잭션에서 중복 방지하고, 노드와 관계를
같은 읽기 snapshot으로 조회한다. 작업일지의 마지막 줄이 중단됐으면 새 기록을 별도 줄에
쓴다. `--rebuild`는 원본의 손상된 줄을 보존하고 건너뛴 줄 번호를 응답에 표시한다.

## 산출물

```text
00_research_context.json
01_knowledge_strategies.json
02_discovery/discovery_artifact.json
03_refinement/refinement_artifact.json
04_frozen_strategies.json
05_validation/validation_artifact.json
06_final/final_artifact.json
research_run.json
```

각 artifact는 `framework_artifact.v1` 형식이다. `artifact_id`는 kind, 부모 ID, payload로
계산한다. `00_research_context.json`에는 Python·의존성·정본 프로필·실행 소스 SHA-256이
들어간다. 실행 소스 목록은 `RUNTIME_SOURCE_FILES`에 명시한다. 옛 Workflow와 그림 생성 코드는 제외한다.

같은 output을 재개할 때 Agent prompt/model과 Optuna의 날짜·종목·tick root·프로필·코드
identity가 모두 같아야 한다. 다른 연구 입력은 새 output 디렉터리를 사용한다.

`research`는 시작할 때 output에 `run.lock`을 잡는다. 같은 폴더로 두 번째 실행을 걸면
바로 실패하며, `research_run.json`이 이미 있는 완료된 폴더는 덮어쓰지 않는다.
중단된 run을 저장된 Discovery나 동결 전략에서 이어 돌릴 때는 별도 스크립트를 쓴다.

```bash
python -m framework.workflows.resume_research --help
```

원래 단계와 실행 소스는 그대로 두고 이어 간다. 진행 중이던 Refinement는 export가 있으면
완료 후보를 살리고, 없으면 그 라운드를 다시 돈다.

## 코드 위치

`execution/`에는 주문·체결·계좌 재생 구현이, `evaluation/`에는 결과 지표·진단 구현이 있다. 이동한 모듈의 예전 루트 파일은 기존 import를 새 위치로 연결한다.

| 역할 | 파일 |
|---|---|
| CLI | `framework/__main__.py` |
| Workflow | `framework/workflows/free_research.py` |
| 반복 캠페인 | `framework/workflows/free_research_campaign.py` |
| 실행 프로필 | `framework/execution/canonical.py` |
| 임계 보정 | `framework/calibration.py` |
| 계좌·주문·전송 지연 재생 | `framework/execution/portfolio_replay.py` |
| 입력 캐시·병렬 재생·파일 저장 | `framework/execution/portfolio.py` |
| 원장 연결·체결 큐 | `framework/execution/ledger.py`, `framework/execution/fill.py` |
| Feedback 거래 진단 | `framework/evaluation/diagnose.py` |
| 진입식 DSL | `framework/catalog/`, `framework/contract.py` |
| Agent 호출 | `framework/agents/runtime.py`, `framework/agents/refinement.py` |
| 전략 생성·검사·계약 변환 | `framework/agents/strategy.py` |
| artifact | `framework/contracts/artifacts.py` |

## 기능을 추가할 위치

| 변경 내용 | 수정 위치 |
|---|---|
| 관측값·진입식 연산자 | `catalog/`, `contract.py` |
| Feedback에 줄 거래 요약 | `evaluation/diagnose.py` |
| 전략 생성 프롬프트·출력 검사 | `agents/strategy.py` |
| 정제 Agent·모델 호출 | `agents/refinement.py`, `agents/runtime.py` |
| 탐색·정제·평가 순서 | `workflows/free_research.py`; 일반 실행과 재개는 `replay_stage()` 공유 |
| 주문·청산·통신 지연 | `execution/portfolio_replay.py`, `execution/fill.py`, `execution/exits.py` |
| 병렬 실행·입력 캐시·원장 저장 | `execution/portfolio.py` |
| 시장·실행 설정 | `market.py`, `execution/canonical.py` |

기존 `portfolio.Replay`와 `free_research.validate_strategy` 등의 호출 경로는 유지한다.
구현은 위 담당 파일에서 수정한다. 분리한 파일도 실행 소스 해시에 포함된다.

`Experiments/`와 캐시 디렉토리는 실행 산출물이다. 새 기능 코드를 여기에 추가하지 않는다.
기존 중단 실험의 재개는 소스 해시를 확인하므로, 코드 변경 후에는 새 실험 경로를 사용한다.

## 확인

```bash
python -m pytest -q \
  framework/tests/test_free_research.py \
  framework/tests/test_canonical.py \
  framework/tests/test_execution_profile.py
```

테스트 통과는 코드 계약 확인이다. 전략 수익성이나 OOS 성과 확인은 아니다.
