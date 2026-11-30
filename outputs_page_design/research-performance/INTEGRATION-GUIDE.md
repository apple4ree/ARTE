# Dami Lab 성과 아카이브 통합 가이드

## 결론

기존 `project.damilab.cc`는 연구 과정과 상세 보고서의 원본으로 유지하고, 새 페이지는 결과를 빠르게 읽는 별도 입구로 둔다.

```text
project.damilab.cc/                    기존 연구 포털 · 연구 지도와 주차별 기록
project.damilab.cc/performance/        전체 성과와 연구선 상태
project.damilab.cc/performance/abm-04/ 알고리즘 상세
.../abm-04/trades/                     거래 장부와 리플레이
.../abm-04/validation/                 run, OOS, 비용과 재현 조건
project.damilab.cc/about/              연구자 소개, CV, 논문과 연락
```

기존 포털 좌측 사이드바에서 `전략 연구실 · 백테스트` 아래에 `성과 아카이브`를 추가하는 구성이 가장 자연스럽다. 성과 페이지의 `상세 연구 기록` 링크는 다시 기존 보고서로 돌아간다.

## 이번 프로토타입

| 파일 | 실제 역할 |
|---|---|
| `index.html` | 검증된 전체 성과, 전략 상태, 최근 판정 |
| `algorithm.html` | 02 차트 퍼스트를 발전시킨 단일 알고리즘 상세 |
| `trades.html` | 거래 선택, 가격 경로, 체결 이벤트와 판단 맥락 |
| `validation.html` | run 이력, OOS 게이트, 주장 경계와 기존 연구 연결 |
| `profile.html` | 대학원생 연구자 소개와 공개 원칙 |

현재 `../quant-lab/shared/data.js`와 `charts.js`를 재사용한다. 기존 시안은 수정하지 않았다.

## 앞으로 전략을 추가하는 규칙

### 1. 불변 ID

- 알고리즘 ID: `abm-04`
- 버전: `2.4.1`
- 실행 ID: `run-418`
- 데이터 스냅샷: `krx-2026-08-14-a91f...`

표시 이름은 바뀔 수 있지만 ID는 바꾸지 않는다.

### 2. 상태

```text
DRAFT
  아이디어와 실행 코드가 변하는 단계. 전체 성과에 포함하지 않음.

EVIDENCE_BUILDING
  발견·walk-forward 진행 중. 개별 결과는 보여도 합산하지 않음.

OOS_GATED
  독립 OOS를 아직 열지 않았거나 필수 계약 미통과. 합산하지 않음.

VALIDATED_BACKTEST
  동결된 run과 사전 정의된 검증 통과. 백테스트 묶음에만 포함.

PAPER
  paper fill 증거를 백테스트와 별도 시계열로 표시.

LIVE
  브로커 실현값을 PAPER/BACKTEST와 섞지 않고 별도 표시.

REJECTED
  실패 이유와 다음 질문을 보존. 전체 성과에 포함하지 않음.
```

`VALIDATED_BACKTEST`, `PAPER`, `LIVE`도 서로 합치지 않는다. 전체 성과 홈에는 모드별 탭 또는 별도 곡선을 둔다.

## 권장 데이터 파일 구조

```text
performance/
├── index.html
├── assets/
│   ├── site.css
│   └── charts.js
├── data/
│   ├── catalog.json
│   └── algorithms/
│       └── abm-04/
│           ├── metadata.json
│           ├── latest.json
│           ├── runs/run-418.json
│           ├── equity/run-418.json
│           └── trades/run-418.json
└── algorithms/
    └── abm-04/
        ├── index.html
        ├── trades/index.html
        └── validation/index.html
```

`latest.json`은 편의용 포인터이고, 실제 페이지 하단에는 불변 `run_id`와 snapshot checksum을 표시한다.

## 최소 데이터 계약

```json
{
  "algorithm_id": "abm-04",
  "version": "2.4.1",
  "run_id": "run-418",
  "mode": "backtest",
  "status": "validated_backtest",
  "updated_at": "2026-08-22T21:10:00+09:00",
  "period": { "start": "2024-01-02", "end": "2026-08-14" },
  "data_snapshot_id": "demo-snapshot",
  "cost_model_id": "spread-impact-v2",
  "benchmark": "[BENCHMARK_ID]",
  "metrics": {},
  "artifacts": {
    "equity": "equity/run-418.json",
    "trades": "trades/run-418.json",
    "research_note": "https://project.damilab.cc/..."
  }
}
```

API의 비율은 소수로 저장하고 화면에서 퍼센트로 포맷한다. PnL은 정수 최소 통화 단위 또는 decimal 문자열을 쓴다.

## 전체 성과 합산 기준

1. 같은 모드끼리만 합산한다.
2. 각 전략의 실제 자본 배분과 시작일을 반영한다.
3. 단순 수익률 평균이나 PnL 합계를 포트폴리오 곡선으로 사용하지 않는다.
4. 전략 간 중복 노출, 현금, 비용과 환율을 포함한다.
5. 전체 곡선에서 특정 전략을 제외할 수 있게 기여도를 제공한다.
6. 집계되지 않은 연구선의 수와 상태도 함께 표시한다.

전략이 하나뿐일 때는 `포트폴리오 성과`보다 `검증된 전략 성과`라고 부르는 편이 정확하다.

## 대학원생 연구 포트폴리오에 필요한 정보

- 첫 화면: 연구 질문 1문장, 검증 전략 수, 위험, 최근 판정
- 알고리즘: 가설, 규칙, 비용, 성과와 대표 거래
- 검증: 데이터 경계, walk-forward/OOS, ablation, 실패 run
- 연구자: 연구 관심사, 소속, 논문·코드·CV, 연락처
- 모든 페이지: 결과 모드, 기준 시각, 가상/실제 여부, 불변 run ID

과도한 운용사 표현보다 `무엇을 검증했고 무엇을 아직 모르는가`를 앞세운다. 자본 모집처럼 읽힐 수 있는 CTA, 근거 없는 수익 강조와 실시간처럼 보이는 가상 상태 표시는 피한다.

## 실제 연결 순서

1. 이 프로토타입에서 정보 우선순위와 페이지 수를 확정한다.
2. 기존 포털의 공통 사이드바 컴포넌트와 토큰을 새 페이지에 적용한다.
3. 현재 예시 데이터를 실제 run artifact JSON으로 교체한다.
4. 기존 포털에 `/performance/` 링크를 추가한다.
5. 각 성과 페이지에서 관련 기존 연구 보고서 URL을 연결한다.
6. 실제 데이터가 준비될 때까지 사이트 전체를 `PROTOTYPE / SYNTHETIC`으로 유지한다.
7. 390px, 1024px, 1440px와 키보드·스크린리더·인쇄 상태를 검증한다.

## 먼저 결정하면 좋은 실제 정보

- 공개할 이름 또는 연구자 표기
- 학교·과정·연구실 공개 범위
- CV, GitHub, 논문·발표 링크
- 백테스트와 실제/페이퍼 결과의 존재 여부
- 각 알고리즘의 불변 ID와 현재 검증 상태
- 성과 데이터 생성 형식(JSON/CSV/DB)과 갱신 주기
- `project.damilab.cc` 원본 소스 저장소와 배포 방식
