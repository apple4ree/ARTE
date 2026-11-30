# 수익 발굴 알고리즘 결과 사이트 제품 명세

## 1. 제품 목적

퀀트 연구자가 알고리즘의 성과를 반복적으로 검토하고, 동료 연구자와 외부 방문자에게 같은 사실을 서로 다른 깊이로 공개할 수 있는 결과 사이트를 만든다.

이 제품은 단순 성과 대시보드가 아니다. 사용자가 다음 질문에 답하도록 돕는 것이 목적이다.

1. 이 알고리즘은 어떤 시장 가설을 검증하는가?
2. 수익은 비용 이후에도 남는가?
3. 어떤 국면에서 작동하고 어떤 국면에서 실패하는가?
4. 특정 거래에서 무엇을 보고 언제 진입·추가·청산했는가?
5. 결과는 어떤 데이터와 실행 조건에서 재현되는가?
6. 백테스트, 페이퍼, 실거래 중 무엇을 보고 있는가?

## 2. 주 사용자와 공개 수준

### 1차 사용자

- 본인 및 퀀트 연구자
- 알고리즘을 반복 개선하고 run 간 변화를 비교하는 사용자
- 거래 단위의 체결과 신호를 사후 분석하는 사용자

### 2차 사용자

- 동료 연구자, 잠재 협업자, 투자자, 외부 방문자
- 전문 지표는 이해하지만 전체 연구 환경에는 접근하지 않는 사용자

### 공개 원칙

- 시장 가설, 작동 원리, 진입·청산 규칙, 핵심 파라미터까지 공개할 수 있다.
- 계정, 브로커, API 키, 원천 데이터 라이선스 정보와 실제 주문 식별자는 공개하지 않는다.
- 백테스트·페이퍼·실거래를 항상 시각적으로 구분한다.
- 가상 예시, 추정 비용, 미검증 가정을 지표 가까이에 표시한다.

## 3. 권장 제품 조합

한 시안을 전체 제품으로 쓰기보다 역할별 화면을 조합한다.

| 역할 | 권장 방향 | 이유 |
|---|---|---|
| 공개 진입 | 08 퍼블릭 프로필 | 핵심 성과, 쉬운 설명, 대표 거래와 위험 고지 |
| 연구 기본 화면 | 02 차트 퍼스트 | 성과·낙폭·월간 일관성·거래 분석의 균형 |
| 거래 상세 | 06 거래 리플레이 | 진입 전부터 청산 후까지 의사결정의 시간 변화 |
| 위험 검토 | 09 리스크 감사 | 낙폭 회복, 롤링 품질, 스트레스와 실패 거래 |
| 연구 이력 | 10 실험 노트북 | 버전, ablation, manifest와 재현 조건 |
| 국면 분석 | 11 시장 국면 지도 | 전략이 작동하는 상태 공간과 실패 위치 |

04 운용 보고서는 월·분기 보고서 출력 모드로, 07 알고리즘 비교는 두 개 이상의 전략이 쌓인 뒤 포트폴리오 연구 화면으로 사용한다.

## 4. 정보 구조와 라우팅

```text
/algorithms
  알고리즘 목록, 상태, 모드, 핵심 성과, 최근 업데이트

/algorithms/:algorithmId
  공개 프로필 또는 차트 퍼스트 기본 상세

/algorithms/:algorithmId/methodology
  가설, 규칙, 파라미터, 데이터·비용·검증 조건

/algorithms/:algorithmId/risk
  낙폭 episode, rolling metric, stress scenario, 실패 거래

/algorithms/:algorithmId/regimes
  상태 공간, 국면 전이, 국면별 거래와 성과

/algorithms/:algorithmId/trades
  거래 장부, 필터, 정렬, 검색

/algorithms/:algorithmId/trades/:tradeId
  거래 리플레이와 체결 이벤트

/algorithms/:algorithmId/runs
  버전과 실험 run 이력

/algorithms/:algorithmId/runs/:runId
  manifest, ablation, 결과, 로그와 비교

/compare
  알고리즘 비교와 포트폴리오 후보 선택

/reports/:reportId
  월·분기 운용 보고서 스냅샷
```

공개 모드에서는 허용된 route만 노출하고, 연구 모드에서는 run·ablation·원시 체결 정보를 추가한다.

## 5. 화면 공통 구조

### 상단 내비게이션

- 프레임워크: 시장 가설, 규칙, 파라미터, 데이터와 검증 조건
- 알고리즘: 성과, 위험, 국면, 버전과 비교
- 거래 장부: 거래 목록과 거래 리플레이

### 알고리즘 식별 블록

- 이름과 짧은 코드
- 버전
- 상태
- 결과 모드: BACKTEST / PAPER / LIVE
- 대상 시장과 종목군
- 분석 기간
- 데이터 주기
- Long / Short 여부
- 마지막 업데이트 시각과 시간대
- 3~4줄 설명

### 공통 고지

- 결과가 가상 예시인지 실제 데이터인지
- 비용과 슬리피지 반영 여부
- 벤치마크와 초기 자본
- 연율화 기준과 무위험 수익률
- 알려진 한계

## 6. 데이터 계약

### Algorithm

| 필드 | 형식 | 설명 |
|---|---|---|
| `id` | string | 불변 식별자 |
| `code` | string | 화면용 짧은 코드 |
| `name` | string | 알고리즘 이름 |
| `version` | semver string | 결과를 생성한 버전 |
| `status` | enum | draft, validated, deprecated, live |
| `resultMode` | enum | backtest, paper, live |
| `universe` | string[] | 종목 또는 시장 목록 |
| `period.start/end` | ISO date | 결과 기간 |
| `barInterval` | duration | 입력 데이터 주기 |
| `direction` | enum[] | long, short |
| `updatedAt` | ISO datetime | 갱신 시각 |
| `description` | string | 3~4줄 설명 |
| `hypothesis` | string | 검증할 시장 가설 |
| `rules` | Rule[] | 순서가 있는 의사결정 규칙 |
| `parameters` | Parameter[] | 이름, 값, 단위, 허용 범위 |

### PerformanceSummary

```json
{
  "currency": "USD",
  "initialCapital": 1000000,
  "grossPnl": 713540,
  "fees": 38210,
  "slippage": 27010,
  "netPnl": 648320,
  "cumulativeReturn": 0.64832,
  "cagr": 0.21062,
  "sharpe": 1.77,
  "sortino": 2.67,
  "calmar": 1.78,
  "maxDrawdown": -0.1186,
  "winRate": 0.585,
  "profitFactor": 1.68,
  "annualizedVolatility": 0.083,
  "tradeCount": 241,
  "benchmarkExcessReturn": 0.36432,
  "benchmarkCorrelation": 0.41
}
```

모든 비율은 API에서 소수로 전달하고 화면 계층에서 퍼센트로 포맷한다. PnL은 최소 통화 단위 정수 또는 decimal 문자열로 전달해 부동소수점 오차를 피한다.

### EquityPoint

```json
{
  "timestamp": "2026-08-14T20:00:00Z",
  "netIndex": 164.832,
  "grossIndex": 171.354,
  "benchmarkIndex": 128.400,
  "drawdown": 0.0,
  "exposure": 0.382
}
```

### Trade

| 필드 | 설명 |
|---|---|
| `tradeId` | 공개 가능한 거래 식별자 |
| `symbol`, `side` | 종목과 방향 |
| `openedAt`, `closedAt` | 진입·청산 시각 |
| `entryPrice`, `exitPrice` | 가중 평균 가격 |
| `quantity` | 수량; 공개 모드에서는 비율로 대체 가능 |
| `grossPnl`, `fees`, `slippage`, `netPnl` | 거래별 비용 bridge |
| `return`, `rMultiple`, `mae`, `mfe` | 거래 성과 |
| `entryReason`, `exitReason` | 사람이 읽는 판단 설명 |
| `signalSnapshot` | 당시 신호와 임계값 |
| `events` | 진입, 추가, 부분 청산, 최종 청산, 손절 변경 |
| `contextCandles` | 진입 전과 청산 후를 포함한 가격 구간 |
| `regime` | 당시 시장 상태 |

### TradeEvent

```json
{
  "type": "partial_exit",
  "timestamp": "2026-08-14T14:35:00-04:00",
  "price": 427.64,
  "quantityFraction": 0.4,
  "stopBefore": 419.18,
  "stopAfter": 423.10,
  "reasonCode": "TARGET_065R",
  "reasonText": "0.65R 도달로 위험을 줄이고 추세 참여를 유지"
}
```

### ResearchRun

- run ID와 코드 commit hash
- 알고리즘 버전
- 데이터 snapshot ID와 checksum
- 환경과 의존성 버전
- seed
- 파라미터 snapshot
- 비용 모델
- validation split
- 시작·완료 시각과 상태
- 결과 metric과 artifact URL
- 이전 run 대비 변경점
- promote / keep / reject 판단

## 7. 지표 산식

### 비용 bridge

```text
Net PnL = Gross PnL − Fees − Slippage − Borrow/Funding
```

0이 아닌 비용 항목만 숨기지 말고 모두 표시한다.

### CAGR

```text
CAGR = (Ending NAV / Starting NAV) ^ (1 / elapsedYears) − 1
```

달력 기간을 쓰는지 거래일 수를 쓰는지 명시한다.

### Sharpe

```text
Sharpe = annualized(mean(dailyReturn) − dailyRiskFree) / annualizedStd(dailyReturn)
```

연율화 일수와 무위험 수익률을 숫자 가까이에 둔다.

### Sortino

전체 관측치에 대한 downside deviation convention을 사용하고 목표 수익률을 함께 저장한다.

### Drawdown과 Calmar

```text
Drawdown(t) = NAV(t) / runningPeak(t) − 1
Calmar = CAGR / abs(Max Drawdown)
```

최대 낙폭은 고점, 저점, 회복일과 수중 거래일 수를 함께 보여준다.

### 거래 통계

- 승률 분모는 청산 완료 거래 수다.
- Profit Factor는 gross profit / abs(gross loss)이며 비용 반영 범위를 명시한다.
- Expectancy는 평균 R 또는 거래당 NAV 기여 중 단위를 고정한다.
- 미청산 거래는 별도 집계한다.

## 8. 차트 요구사항

### 누적 성과

- Net, Gross, benchmark를 같은 시작값 100으로 정규화
- 3M / 1Y / ALL 범위
- hover 시 날짜와 각 시리즈 값
- 비용 차이를 gross-net 간격으로 확인 가능

### Drawdown

- 0% 기준선
- 최대 낙폭 episode 강조
- 고점·저점·회복 날짜
- 수중 기간

### 월별 수익 히트맵

- Net 월말값으로 월 수익을 계산
- 누락 월과 부분 월을 구분
- 색상 외 숫자 또는 툴팁 제공
- 표시 월의 복리가 누적 Net과 일치

### 거래 차트

- 진입 전 최소 20~30개 봉, 청산 후 최소 10~20개 봉
- entry, add, partial exit, final exit 마커
- 보유 구간 배경
- 손절가와 목표가
- 신호와 임계값
- 체결 가격과 비용
- keyboard로 거래와 이벤트 이동

### 국면 지도

- 축 정의와 표준화 방법 공개
- 관측 상태와 실제 거래를 시각적으로 구분
- 이익·손실을 색상 외 모양 또는 레이블로도 구분
- 점 선택 시 거래와 상태 설명 동기화
- 점 밀도를 확률로 오해하지 않도록 고지

## 9. 상호작용 요구사항

- 모든 필터는 현재 선택 상태를 텍스트와 `aria-pressed`로 표현한다.
- URL query 또는 hash로 선택한 거래, 기간, 전략을 공유할 수 있다.
- 테마 선택과 비교 후보는 브라우저에 저장한다.
- 필터 변경 후 결과 수를 알려준다.
- 모션 감소 설정에서는 자동 재생과 전환 애니메이션을 끈다.
- 거래 리플레이 자동 재생은 수동 일시정지와 단계 이동을 제공한다.

## 10. 반응형 기준

### 1280px 이상

- 차트와 분석 패널을 나란히 배치
- 고밀도 통계와 거래 목록 동시 노출

### 768~1279px

- 차트 우선, 보조 패널은 다음 행
- 표는 핵심 열 고정 또는 가로 스크롤

### 767px 이하

- 핵심 성과 3~4개 우선
- 거래 필터는 가로 스크롤 또는 동일 너비 버튼
- 차트 최소 높이 260px
- 세부 통계는 disclosure
- sticky header 단순화
- 가로 페이지 overflow 금지

## 11. 접근성

- 모든 차트에 `role="img"`와 목적을 설명하는 레이블
- 색상만으로 수익·손실을 구분하지 않음
- 명도 대비 WCAG AA 목표
- 버튼과 링크에 명확한 접근 가능한 이름
- SVG 거래 점에 keyboard focus와 Enter/Space 선택
- 표에 caption과 header scope
- 수익률 읽기 순서를 DOM에서도 유지
- `prefers-reduced-motion` 지원

## 12. 공개 카피 규칙

- “검증 완료”는 정의된 validation 기준을 통과했을 때만 사용한다.
- “보장”, “안정적 수익”, “시장보다 우월” 같은 표현을 쓰지 않는다.
- 백테스트는 실제 운용 성과처럼 표현하지 않는다.
- 비용이 추정이면 “modeled”라고 표시한다.
- 스트레스·ablation이 예시면 실제 재실행 결과처럼 쓰지 않는다.
- 최적 기간만 선택한 것처럼 보이지 않도록 전체 기간과 OOS를 함께 표시한다.

## 13. 운영과 갱신

- 결과 snapshot은 immutable ID를 가진다.
- 알고리즘 버전이 바뀌면 새 run과 새 결과 snapshot을 만든다.
- 공개 페이지는 승인된 snapshot만 가리킨다.
- 원시 체결 수정은 audit log를 남긴다.
- 집계 metric과 차트 시계열은 같은 snapshot에서 생성한다.
- 데이터 갱신 실패 시 이전 값과 실패 시각을 명확히 표시한다.

## 14. 분석 이벤트

- 알고리즘 상세 열기
- 성과 기간 변경
- 거래 필터 변경
- 거래 선택
- 리플레이 단계 이동과 자동 재생 완료
- 전략 규칙·전체 통계 disclosure 열기
- 비교 후보 추가·해제
- 우선순위 추천 가중치 변경
- 공개 페이지에서 연구 상세로 이동

개인정보나 실제 주문 수량은 분석 이벤트에 포함하지 않는다.

## 15. 단계별 구현 권장

### Phase 1

- 알고리즘 목록
- 퍼블릭 프로필
- 차트 퍼스트 상세
- 거래 장부와 거래 상세
- 공통 데이터 계약과 비용 bridge

### Phase 2

- 리스크 감사
- 운용 보고서 출력
- 알고리즘 비교
- 공개/연구 권한 분리

### Phase 3

- run 이력과 실험 노트북
- ablation artifact
- 시장 국면 지도
- 자동 추천과 포트폴리오 조합

## 16. 출시 수용 기준

- 알고리즘 식별 정보와 공개 고지가 모든 route에 존재한다.
- Gross − 모든 비용 = Net이 통화 최소 단위까지 일치한다.
- 누적 성과, CAGR, 변동성, Sharpe, Sortino, drawdown, Calmar가 원시 시계열 재계산값과 허용 오차 내에서 일치한다.
- 월별 수익의 복리가 누적 Net과 일치한다.
- 승리 거래 수 / 완료 거래 수가 표시 승률과 일치한다.
- 선택한 거래의 차트 마커, 이벤트 목록과 체결 데이터가 일치한다.
- 백테스트·페이퍼·실거래가 색상 이외의 텍스트로 구분된다.
- 390px, 768px, 1024px, 1440px에서 가로 overflow가 없다.
- keyboard만으로 주요 필터, 거래 선택, disclosure와 리플레이를 사용할 수 있다.
- 빈 데이터, 부분 기간, 미회복 drawdown, 미청산 거래, 오류 상태를 처리한다.
- 외부 빌드 실패 시 마지막 승인 snapshot으로 안전하게 되돌릴 수 있다.
