# 알고리즘 수익 구조 분석 템플릿

이 템플릿은 동결된 알고리즘의 **설명 → 조건식 → 수익 진입 → 계좌 손익**을 검토한다. 수익일의 빈도나 매일 같은 금액을 버는지를 좋은 알고리즘의 조건으로 삼지 않는다.

핵심 질문은 세 가지다.

1. 알고리즘이 설명하는 상황이 실제 조건식에 구현되어 있는가?
2. 수익 거래가 발생했을 때, 날짜와 기간을 바꿔도 그 조건값과 순서가 반복되는가?
3. 같은 조건을 통과한 수익·손실 거래의 크기와 분포, 계좌 경로는 어떻게 다른가?

## 구성

| 파일 | 역할 |
|---|---|
| `build.py` | 표준 입력 확인, 통계·조건 분포 계산, 휴대 가능한 보고서 생성 |
| `index.html`, `report.css`, `report.js` | 정리된 보고서 화면. 특정 종목·날짜·알고리즘 수·서버 주소를 고정하지 않음 |
| `input.example.json` | 새 분석에 복사할 빈 입력 양식 |
| `INPUT.md` | 표준 입력 규격과 결측·기간 처리 기준 |
| `assessment.md` | 자동 판정을 넣지 않은 알고리즘·프레임워크 총평 양식 |
| `adapters/current_report.py` | 2026-09-08 기존 보고서를 표준 입력으로 변환하는 예시. 기존 실험 구조에 대한 지식은 이 파일에만 있음 |
| `tests/test_build.py` | 날짜 범위, 손익 집계, 결측, 중복 거래의 코드 동작 확인 |

## 실행

저장소 루트에서 실행한다. 원격 환경의 `.venv`에 있는 Python, NumPy, SciPy, pandas, PyArrow, Plotly를 사용한다. 생성된 웹 보고서는 Plotly를 로컬 파일로 포함하므로 외부 CDN이 필요 없다.

```bash
.venv/bin/python framework/analysis_templates/strategy_distribution/build.py \
  --input /absolute/path/input.json \
  --output /absolute/path/report
```

결과는 `index.html`, `report.json`, `report.css`, `report.js`, `plotly.min.js`다. 같은 출력 폴더로 다시 실행하면 이 생성 파일을 갱신한다. 원장·조건식·입력 파일은 수정하지 않는다. HTTP 정적 파일 서버로 열어야 한다.

```bash
.venv/bin/python -m http.server 8061 --bind 127.0.0.1 --directory /absolute/path/report
```

다른 컴퓨터에서 확인할 때는 SSH 포워딩을 사용한다.

```bash
ssh -L 8061:127.0.0.1:8061 pro_6000_dgu
```

브라우저에서 `http://127.0.0.1:8061`을 연다. 이 템플릿에는 포털 게시·미팅 목록 갱신·외부 메시지 전송 기능이 없다.

## 기존 보고서로 다시 만들기

```bash
.venv/bin/python framework/analysis_templates/strategy_distribution/adapters/current_report.py \
  --source framework/Experiments/oos_top10_distribution_20260908 \
  --output framework/Experiments/strategy_distribution_template_example_20260908/input.json

.venv/bin/python framework/analysis_templates/strategy_distribution/build.py \
  --input framework/Experiments/strategy_distribution_template_example_20260908/input.json \
  --output framework/Experiments/strategy_distribution_template_example_20260908/report
```

`--keys 2 12`처럼 일부 알고리즘만 변환할 수도 있다. 새 실험은 과거 보고서 폴더를 흉내 낼 필요 없이 `INPUT.md`의 형식으로 내보내면 된다. 신호 재계산·조건 최적화·모델 재학습은 보고서 생성에 포함되지 않는다.

## 정리된 화면 순서

1. **기간별 계좌 경로** — 발굴·Val·OOS·OOS2 대표선, 날짜별 분리, 시간 구간 손익. 금액과 모양을 전환한다.
2. **수익·손실 통계** — 거래 수, 평균, 중앙값, 표준편차, 분위수, 총손익, 평균 구간, 날짜별 이익·손실, 보유시간.
3. **실제 조건값** — 날짜별 수익 진입, 수익·손실 겹침, 기간별 수익 분포, 조건값 차이, 조건 조합 차이. 일반 Feature는 보조 선택으로 둔다.
4. **총평** — 설명과 식의 의미 정합 / 수익 진입의 반복 / 종합 판단. 프레임워크 총평은 따로 작성한다.

부분 관측일 포함 여부는 **모든 차트와 통계에 공통 적용**한다. 상세 분석 기간은 통계·조건값에 적용하고, 기간별 계좌 경로는 같은 관측 범위를 사용해 여러 기간을 함께 보여준다. 원시 자료가 없어 조건값을 복원하지 못했으면 빈칸으로 표시하고 전체 거래 수와 복원된 값의 수를 분리한다.

## 해석 기준

- **계좌 NET**: 원장에 기록된 비용 차감 후 손익. 보유 중 평가손익을 포함한 장중 경로는 현금만의 곡선과 다르다.
- **수익/손실/본전**: 개별 거래 NET `> 0` / `< 0` / `= 0`. 당일 계좌 총손익과 별개다.
- **발굴**: 최종 채택된 후보의 발굴·정제 기록임을 명시한다. Val/OOS와 평가 성격이 다르다.
- **대표선**: 매일 전일 종가를 0으로 맞춘 뒤 같은 시각의 날짜 평균/중앙값. 1일이면 그 하루의 경로다.
- **모양**: 각 날짜의 최대 절대 NET으로 나눈 경로. 손익 방향은 유지되지만 수익 크기와 투자 수익률을 나타내지 않는다.
- **조건값**: 식이 실제로 사용한 Z·분위 임계·통과 여유·지속 횟수·선행 간격. 현재 값, 지속 조건의 증거 틱, 선행 틱을 구분해 입력한다.
- **평균 구간**: 날짜 전체를 함께 재표집한 2,000회 percentile bootstrap. 개별 거래의 95% 범위가 아니며 날짜 간 의존성을 모두 해결하지 않는다.
- **조건 조합**: 날짜당 수익 거래 10건 이상, 최소 3일. 날짜별 같은 건수로 표집한다. 섞은 날짜의 참고 범위에 들어가도 분포 동일성을 증명하지 않는다.
- **Teacher**: 점수가 같다고 트리 경로가 같다고 보지 않는다. 실제 말단 경로가 없으면 조합 비교를 생략한다.
- **호가 대체 입력**: 체결 입력과 구분해 표시한다. 취소와 거래를 완전히 구분한 자료처럼 해석하지 않는다.
- **실행 모델**: 과거 1주 체결가격의 금액 환산과 수량별 부분 체결·현금 예약을 혼합하지 않는다. 비교에 사용한 모델을 `account_note`와 단계별 메모에 명시한다.

수익 진입의 반복, 수익·손실 구분력, 설명의 의미 정합, 계좌 수익성은 서로 다른 판단이다. 단일 통계로 자동 합격·Decay 판정을 만들지 않는다. 사후 손익으로 나눈 설명 구간은 원래 조건식과 별도 부록으로 취급한다.

## 예시의 자료 범위

2026-09-08 예시에서는 14개 알고리즘의 저장 자료를 사용한다. 발굴·Val은 대부분 1일이고, Teacher의 발굴 매매 원장은 없다. 조건식 복원 자료는 원래 OOS 일부와 OOS2에만 있으므로 발굴·Val의 조건 충족을 새로 확인한 것처럼 표시하지 않는다. OOS2의 전체 18일 중 부분 관측일 2개를 기본 보기에서 제외한다. Teacher의 실제 트리 말단은 변환기가 가져오지 않으므로 조합 비교를 생략한다. 원래 페이지의 4월 확대·사후 설명 구간과 평가 문구는 복사하지 않는다.

코드 확인:

```bash
.venv/bin/python -m unittest discover \
  -s framework/analysis_templates/strategy_distribution/tests -v
```
