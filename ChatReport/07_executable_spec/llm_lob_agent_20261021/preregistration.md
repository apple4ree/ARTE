# 사전등록: 에이전트 작성자 (llm_lob 여덟 번째 등록)

**Frozen at commit:** ad5a1ea73547c965bd3c7b4379fa689f6fc4939e

## 주장하려는 것

감사(첫·세 번째 등록)는 동결 LLM 이 한 번에 쓴 10초 호가가 실제 움직임의 12~21% 만 움직인다는 것을 보였다.
발굴 구간에서 LLM 이 숫자를 직접 쓰되 도구를 쓰는 에이전트(`agent.py` 의 knnq: 지금과 가장 비슷한 창고 순간 50개의
다음 10초 요약 통계를 주는 reference, 초안 검사 check, submit, 최대 5단계, 경로 5개, 5개를 분포의 10·30·50·70·90% 근처에
펼치라는 안내)가 정지 현상을 고치고 kNN-5·큐 반응형보다 예측이 나았다. 이 등록은 그것을 감사 테스트 시작점에서 잰다.

모델마다 (GPT, Claude):

1. T0: 에이전트 움직임 비율의 95% 하한 > 0.5.
2. T1: 에이전트 − A1 쓰기 (exact CRPS, 양측, 예상은 음수).
3. T2: 에이전트 − kNN-5 (양측, 예상은 음수).
4. T3: 에이전트 − 큐 반응형 (양측, 예상은 음수).
5. T4: 에이전트 − kNN-50 분위수 (양측, 예상 방향 없음. 개발 구간에서는 비슷했다).

## 이미 본 것 (공개)

- 앞의 일곱 등록 결과 전부. 이 시작점 300개의 A1 쓰기 응답과 kNN-5 점수 (첫·세 번째 등록에서 채점됨).
- 개발 구간 에이전트 탐색 (`ChatReport/15_llm_lob/agent/`): 30개에서 A1 0.09/0.16 → 5개 동시 → 요약 통계 → 검사 루프 순으로 개선,
  시뮬레이터 도구는 효과 없음. 198개 (`agent/big/`): knnq − kNN-5 exact GPT −0.64, Claude −0.69, knnq − kNN-50q +0.07/+0.04.
  표준 방법 비교 (`standard/`): exact CRPS kNN-50q 4.59, 에이전트 4.63/4.67, 무작위 걸음 5.17, 큐 반응형 5.19, 무작위 주문 5.27,
  과거 표본 5.30, kNN-5 5.33. 개발 약 800개에서 kNN-50 평균과 실제의 상관 0.02~0.06 (천장 근처).
- 새 종목 큐 반응형은 이 등록 직전에 창고 날짜로 보정했다 (imp_scale 조정은 NVDA·MSFT 만, 새 종목은 1).
- 테스트 시작점에서 에이전트 응답·큐 반응형·kNN-50 분위수 점수는 보지 않았다.

## 계약

| 항목 | 값 |
|---|---|
| 코드 | `llm_lob/agent_test.py`, `agent.py` (변형 knnq), 그 밖 아래 체크섬 파일 |
| 시작점 | 첫 등록 테스트 60개 (NVDA·MSFT) + 세 번째 등록 240개 (AAPL·AMZN·GOOGL·TSLA) = 300개, 테스트 10일 |
| 에이전트 | `agent.episode(..., "knnq", big=True)`, 키 `knnq|모델|{id}_{t0}|단계`. 도구 결과는 창고 날짜만 쓴다 |
| 비교 | A1: 같은 시작점의 기존 응답 5개 (첫·세 번째 등록). kNN-5: `baselines.retrieval`. kNN-50 분위수: 가까운 50개 중 10·30·50·70·90% 경로. 큐 반응형: `qr.model` 창고 보정, 20경로, 시드 `[0, 81, 날짜, t0]` |
| 모델 | GPT (codex, effort high) 는 바로. Claude (Claude Code, effort high) 는 사용량 초기화(2026-10-23 06:00 UTC) 뒤 같은 규칙으로 |
| 호출 수 | 300 × 2 × 최대 5 |
| 명령 | `agent_test run --model gpt` → (Claude 뒤) `agent_test run --model claude` → `agent_test score` |

## 판정 변수와 규칙

- 1차 지표: 10초 중간가 변화(틱)의 exact CRPS, 각 방법의 경로 5개를 정해진 집합으로 (큐 반응형은 앞 5경로). fair CRPS 는 보조.
- 움직임 비율 = Σ 시작점별 생성 |변화| 평균 / Σ 실제 |변화|. T0 은 거래일 재표집 95% 하한 > 0.5 → "지지".
- T1~T4: 시작점별 차이를 거래일 평균 10개로 부호 뒤집기 (1,024가지, 양측). Holm 은 모델마다 4개, α = 0.05.
  Holm p < 0.05 → 부호대로 "검출". 그 밖 → "검출 못 함". "차이 없음"·"동등"이라고 쓰지 않는다.
- 구간: 거래일 묶음 재표집 2,000번.
- 보조 (보고만): fair CRPS, 종목별 값, 도구 사용 횟수, 경로를 못 낸 에피소드 수.

## 변경 규칙

- 전송 오류가 재시도 후에도 남아 경로가 없는 에피소드는 그 모델의 비교에서 빠지고 수를 보고한다. Claude 가 사용량 한도로 끝내지
  못하면 남은 시작점은 한도가 풀린 뒤 같은 키로 이어서 부른다 (저장된 응답은 다시 부르지 않는다).
- 결과를 보고 시작점·지표·가설·도구를 바꾸지 않는다. 코드 버그를 고치면 `deviation_*.md` 로 남긴다.
- 주장 전 여덟 등록서 모두 `prereg.sh audit` 을 통과시키고, 원본 데이터부터 다시 돌린 출력을 읽는다.

## 한계

- 같은 테스트 10일, 시작점 300개는 앞 등록에서 이미 쓰였다 (에이전트·큐 반응형·kNN-50q 결과는 새로 본다).
- 에이전트 도구는 창고에서 이웃 50개의 요약 통계를 준다. 숫자는 LLM 이 쓰지만 정보는 검색에서 온다.
- 분포 거리(1초 움직임·잔량)는 이 등록의 검정 대상이 아니다. 개발 구간에서 에이전트는 이 지표에서 실제 조각 방법보다 나빴다.
- GPT 와 Claude 가 다른 날 돌아간다 (Claude 는 사용량 한도 뒤).

## Frozen data checksums

- llm_lob/config.py aae28b805ae3fb7a52165d0794e6a099701f8fed
- llm_lob/prompt.py f523912ddb929f5964b10ff897ae39fb4639a42a
- llm_lob/grid.py e3799d2dbb504429da630f89112ae44749389ed6
- llm_lob/windows.py c448d859b1d6da9350fc9c547cb4d3583f5f31be
- llm_lob/baselines.py ace19a0d7a25988faf5a4596288e741f8ff8fb4e
- llm_lob/repair.py 57706203bb3202a58bd0222200074fe45939a00b
- llm_lob/call.py da5601a553f91f7740f9db38866a0c4420e4fd5a
- llm_lob/run.py 5cd9688e9e7b5af7044a130921906380804db07f
- llm_lob/score.py 181f1ce7114b80fafd34d48797215ce1d4f7258e
- llm_lob/newstock.py 1b1b8e9c43608c11c2839a74f5a8b8e6ce97adf1
- llm_lob/qr.py 27f5af0ee36c30e50dd589df0b807d466d367f73
- llm_lob/agent.py 960d6f69ed7354907884e17afaea066e67b1cbba
- llm_lob/agent_test.py 222ec4387f699ea09280d2530b997d221f3d504d
- llm_lob/data/events/qr_NVDA.json d65da7f8cebeb2b84868dc8e07ec2826be071bae
- llm_lob/data/events/qr_MSFT.json 5cecec7d15e3137340220649ffdebe6120eb9037
- llm_lob/data/events/qr_NVDA_scale.json cf527c6e8faa2beec4706d49190d39bb5baf780b
- llm_lob/data/events/qr_MSFT_scale.json 6a265e89ec65040cb84807f9e95d22dcf1980863
- llm_lob/data/events/qr_AAPL.json fd99ea1a4b59dac56cf73561abcee7720eda08a7
- llm_lob/data/events/qr_AMZN.json 02b9a62735064ba794fc82df293c131d22d9706a
- llm_lob/data/events/qr_GOOGL.json 6eaf947119222d881db0caa0d5b3193609e3a3f8
- llm_lob/data/events/qr_TSLA.json 736f79dcf48c431cfb4547e35e51c61cdab52317
