# 사전등록: 렌더러를 키우면 시장다움 차이가 줄어드나 (llm_lob 열여섯 번째 등록, LLM 호출 없음)

**Frozen at commit:** 0a1a523bc5ff439301b5a0f8fbebf6245cc9ca00

## 주장하려는 것

열다섯 번째 등록의 보조 분석 (탐색, 시작점 묶음 판별) 에서, 조건 작성 + 가린 렌더러는 LLM 이 쓴 경로보다 시장다웠지만 조종보다
덜 시장다웠다 (국소·분·내용 +0.07·+0.085·+0.073). 같은 렌더러에 조종 경로를 넣어도 0.86·0.89·0.73 으로, 남은 차이는 렌더러 쪽이었다.
렌더러는 창고 5일로만 학습했다. 이 등록은 학습 자료를 늘린 렌더러 (renderer3: 창고 6종목 + 개발 날짜 NVDA·MSFT, 127,440 표본,
큰 크기: 폭 384, 8층, 8헤드) 로 열다섯 번째 등록의 조건을 그대로 다시 그려, 차이가 줄어드는지 본다.

1. G1·G2·G3: 국소·1분·내용 AUC, method_v3 − method (양측, 예상 −).
2. G4·G5·G6: 국소·1분·내용 AUC, method_v3 − steer (양측, 방향 예상 없음).
3. G7 (비열등, Holm 밖): 과거 부재 칸 완전 만족, method_v3 − method, 요청 묶음 95% 하한 > −0.05.

## 이미 본 것 (공개)

- 열다섯 번째 등록 결과와 보조 분석 (`ChatReport/15_llm_lob/final_checks/`) 전부: 같은 요청·기준표·시작점·조건이다. 이 등록의 새것은 렌더러뿐이다.
- 렌더러 v3 의 크기는 테스트를 보기 전 학습 자료 안에서 떼어 둔 5% 의 검증 손실로 골랐다: base (폭 256, 6층) 1.4187, big (폭 384, 8층) 1.1858 → big.
  테스트 경로를 v3 로 그려 본 적은 없다 (코드 점검으로 NVDA 시작점 하나에 후보 8개를 그려 끝 중간가 변화만 보았다).
- 개발 날짜가 학습에 들어가서, 개발 구간 비교는 하지 않았다.

## 계약

| 항목 | 값 |
|---|---|
| 코드 | `llm_lob/render_test.py`, `renderer3.py`, 그 밖 아래 체크섬 파일 |
| 조건·시작점·요청 | 열다섯 번째 등록 그대로 (constraints_final_gpt_v2.jsonl, 시드 2037 시작점 24, requests_test7.json, history_counts.csv) |
| method_v3 | renderer3.render_many ("big", 안내 GUIDE 2, 후보 64, 시드 0) |
| method | renderer2.render_many (열다섯 번째 등록 그대로) |
| steer | 열다섯 번째 등록 조종 (시작점마다 1개) |
| steer_v3 (보고만) | 조종 경로 요약 9항목 전부 → renderer3 |
| real | 열다섯 번째 등록과 같은 뽑기의 실제 1분 576개, 판별기 실제 쪽에서 뺀다 |
| 판별기 | final_checks.oof_grouped: 국소·1분 (CNN)·내용 (로그회귀), 생성은 시작점 묶음, 실제는 1분마다 묶음, 묶음 5겹 (random_state 0) |
| 차이 검정 | final_checks.two_way: 생성 쪽 요청·시작점을 따로 재표집 1,000번 (시드 0), 양측 p = 2 × min(차이 ≥ 0 비율, ≤ 0 비율) |

## 판정 변수와 규칙

- G1~G6: two_way, Holm 6개, α = 0.05. Holm p < 0.05 → 부호대로 "검출". 그 밖 → "검출 못 함". "차이 없음"·"동등"이라고 쓰지 않는다.
- G7: 칸 차이 (method_v3 − method) 의 요청 묶음 재표집 95% 하한 > −0.05 → "비열등".
- 보고만: 방법별 패널, 부재 칸 완전 만족, real 의 세 AUC, steer_v3.

## 변경 규칙

- 결과를 보고 렌더러 크기·가중치·안내·후보 수·판별기·가설을 바꾸지 않는다. 코드 버그는 `deviation_*.md` 로 남긴다.
- 주장 전 `prereg.sh audit` 을 통과시키고, 원본 데이터 격자를 다시 만든 뒤 (가중치는 고정 파일) 채점을 새로 돌린 출력을 읽는다.

## 한계

- 같은 테스트 날짜·요청·조건을 다시 쓴다 (렌더러만 새것). 개발 날짜가 학습에 들어가 개발 구간 확인이 없다.
- 개발 날짜는 두 종목뿐이라 학습 자료가 종목마다 고르지 않다. GPU 학습은 바이트 재현이 아니다 (가중치 체크섬으로 고정).

## Frozen data checksums

- llm_lob/render_test.py 56451a8332d4915dfd2fd7eb7abe0673dc970198
- llm_lob/renderer3.py 4b046975ed928c232c0a8cc4ea61c40834238333
- llm_lob/renderer2.py 6dfa8ee29485c700efa84f639e21c57ebd2c585c
- llm_lob/renderer.py 89962fc47cf4dfe489d7884271e24a4695cd11a7
- llm_lob/final_checks.py c3e69600c86e6326ff8527b258de2230c40a9fb8
- llm_lob/final_test.py a0a43b85bf3ed0b9d75dd4a26640aaba0b668ea5
- llm_lob/constraint.py 226142f742dc051e05f9d4ceab1780b40199eae1
- llm_lob/seqdisc.py 0ce501a7a65d3b10e642ddf896f55671683661f9
- llm_lob/heldout.py 1051bf623daacdf8ec637a4cc155d3258367a53c
- llm_lob/steer.py 50a2ecc7b952bacbbc2616ea3e72e577b6449dd1
- llm_lob/control.py 483dfa8f4f794a1428292ae86d8f0deb773a3d67
- llm_lob/grid.py e3799d2dbb504429da630f89112ae44749389ed6
- llm_lob/windows.py c448d859b1d6da9350fc9c547cb4d3583f5f31be
- llm_lob/config.py aae28b805ae3fb7a52165d0794e6a099701f8fed
- llm_lob/requests_test7.json 8102fe2f56086226602974b4f2096287a921b941
- ChatReport/15_llm_lob/final_test/history_counts.csv 6bc2688705607b2a316277026cdd255f46af090b
- ChatReport/15_llm_lob/constraint/constraints_final_gpt_v2.jsonl aec32d72db6a654f4cc00e524ea44b59ae098b33
- llm_lob/data/renderer/masked10_big/model.pt ddb69a3343db1b73a22b76b346f08404c801ecf8
- llm_lob/data/renderer/masked10_big/plan_scale.npy a68d6c7a69dd70d3fd5a414413a5837a9796ec41
- llm_lob/data/renderer/masked9/model.pt 3f5a08b2310c81d484df7ffcb57321f5d95fdd9f
- llm_lob/data/renderer/masked9/plan_scale.npy 5e9d1e1686e19ab971e939544a23884bfb869a83
- llm_lob/data/renderer/values.npz cafbe7b4db870c8faa4cb5f6667143d3216ad768
