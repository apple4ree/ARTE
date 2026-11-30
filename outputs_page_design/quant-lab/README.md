# Quant Lab 디자인 스터디

수익 발굴 알고리즘 결과를 연구자용이면서 외부 공개에도 적합하게 보여주는 정적 웹 시안 모음이다. 같은 가상 알고리즘과 같은 데이터로 12개의 서로 다른 정보 구조를 비교한다.

## 시작하기

가장 먼저 `index.html`을 연다. 별도 설치나 빌드가 필요하지 않다.

브라우저가 로컬 파일의 일부 기능을 제한하면 이 폴더의 상위 경로에서 간단한 정적 서버를 실행한다.

```bash
python3 -m http.server 4174 --directory outputs
```

그다음 `http://127.0.0.1:4174/quant-lab/`을 연다.

## 시안 목록

| 번호 | 파일 | 방향 | 첫 질문 |
|---|---|---|---|
| 01 | `research-report.html` | 리서치 리포트 | 가설과 검증이 타당한가? |
| 02 | `chart-first.html` | 차트 퍼스트 | 성과와 리스크 경로는 어떤가? |
| 03 | `quant-terminal.html` | 퀀트 터미널 | 지금 무엇을 빠르게 스캔할까? |
| 04 | `fund-report.html` | 운용 보고서 | 보고 기간 결과와 조건은 무엇인가? |
| 05 | `strategy-story.html` | 전략 스토리 | 왜 이 전략이 작동하는가? |
| 06 | `trade-replay.html` | 거래 리플레이 | 그 순간 왜 거래했는가? |
| 07 | `algorithm-compare.html` | 알고리즘 비교 | 어떤 전략을 선택·조합할까? |
| 08 | `public-profile.html` | 퍼블릭 프로필 | 외부 방문자가 더 볼 이유가 있는가? |
| 09 | `risk-audit.html` | 리스크 감사 | 어떻게 실패하는가? |
| 10 | `experiment-notebook.html` | 실험 노트북 | 왜 이 버전인가? |
| 11 | `regime-map.html` | 시장 국면 지도 | 어디서 작동하는가? |
| 12 | `trade-calendar.html` | 거래 캘린더 | 언제 거래하고 언제 쉬는가? |

모든 시안 파일은 `variants/` 아래에 있다.

## 추천 조합

- 연구 기본 화면: 02 차트 퍼스트
- 거래 상세: 06 거래 리플레이
- 공개 진입: 08 퍼블릭 프로필
- 위험 검토: 09 리스크 감사
- 연구 이력: 10 실험 노트북
- 국면 탐색: 11 시장 국면 지도
- 장부 활동 탐색: 12 거래 캘린더

## 평가 자료

- `comparison.html`: 필터, 후보 표시와 우선순위 추천 계산기
- `DESIGN-COMPARISON.md`: 시안별 강점과 트레이드오프
- `EVALUATION-SHEET.md`: 평가 기준, 점수표, 피드백 양식
- `PRODUCT-SPEC.md`: 실제 제품 구현 명세
- `VERIFICATION.md`: 데이터·기능·반응형 검증 기록
- `UI-STATES.md`: 로딩·빈 값·부분 집계·오류·최신성 운영 명세

## 공통 데이터

`shared/data.js`가 모든 시안의 단일 가상 데이터 소스다.

- 알고리즘: ABM-04 Adaptive Breadth Momentum v2.4.1
- 유형: 가상 백테스트
- 기간: 2024-01-02 ~ 2026-08-14
- 초기 자본: $1,000,000
- Net PnL: $648,320
- CAGR: 21.1%
- Sharpe: 1.77
- 최대 낙폭: −11.86%
- 거래 수: 241

표시된 알고리즘, 거래와 성과는 UI 검토용 가상 예시이며 실제 투자 성과가 아니다.

## 파일 구조

```text
quant-lab/
├── index.html
├── comparison.html
├── README.md
├── DESIGN-COMPARISON.md
├── EVALUATION-SHEET.md
├── PRODUCT-SPEC.md
├── VERIFICATION.md
├── UI-STATES.md
├── shared/
│   ├── data.js
│   ├── charts.js
│   └── ...
└── variants/
    ├── research-report.html
    ├── chart-first.html
    └── ... 12개 시안
```

## 실제 데이터로 교체할 때

1. `PRODUCT-SPEC.md`의 데이터 계약을 기준으로 API 응답을 만든다.
2. Gross, 비용, Net과 시계열이 같은 snapshot에서 생성되도록 한다.
3. 거래별 이벤트와 context candle을 연결한다.
4. 백테스트·페이퍼·실거래를 별도 상태로 제공한다.
5. `VERIFICATION.md`의 산식과 수용 기준을 자동 테스트로 옮긴다.

## 검증 스크립트

Node.js가 있으면 다음 명령으로 데이터 산식, 거래일, 월별 복리, 링크, hash와 12개 시안 수를 다시 검사할 수 있다.

```bash
node outputs/quant-lab/verify.mjs
```
