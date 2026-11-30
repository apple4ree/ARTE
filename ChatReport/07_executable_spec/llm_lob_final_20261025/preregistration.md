# 사전등록: 조건 작성자 + 가린 계획 렌더러는 과거에 없던 시나리오를 실제 조각 이어붙이기만큼 시장답게 만드나 (llm_lob 열다섯 번째 등록)

**Frozen at commit:** f6ff6d35c815e68e97876d112f340a37d54fe1fc

## 주장하려는 것

열세 번째 등록의 방식 (LLM 이 60초 경로를 다 쓰고, 그 요약을 렌더러가 다시 그림) 은 새로움을 지켰지만, 같은 경로 수로 맞추면 조종보다
덜 시장다웠고 (국소 0.91 대 0.83), 1분 전체·내용으로는 쉽게 구별됐다 (0.97, 0.92). 원인은 요청과 상관없는 부분까지 LLM 경로의 이상함을
그대로 옮긴 것이었다. 발굴 구간 (개발 날짜, NVDA·MSFT, Gemma 요청 24개, 240 경로씩, 실제 1분 240개를 같은 조건의 바닥으로) 에서
LLM 이 요청이 요구하는 칸·항목만 조건으로 적고 (constraint.py VERSION 2, 호출 1번), 학습 때 계획 항목을 무작위로 가린 렌더러
(renderer2.py, 9항목, 후보 64, 안내 GUIDE 2) 가 나머지를 실제 분포에서 채우면:
패널 0.77, 부재 칸 완전 만족 16.3% (⑬ 방식 17.4%, 조종 0%), 국소·1분·내용 AUC 0.847·0.872·0.767 (⑬ 방식 0.930·0.948·0.926,
조종 0.857·0.851·0.774, 실제 0.51·0.49·0.51) 였다. 이 등록은 새 요청·새 기준표·새 시작점에서 이것을 확인한다.

1. F1: 과거 부재 칸 완전 만족, method − steer (양측, 예상 +).
2. F2·F3·F4: 국소·1분·내용 AUC, method − w4_renderer (양측, 예상 −).
3. F5·F6·F7: 국소·1분·내용 AUC, method − steer (양측, 방향 예상 없음).
4. F8 (비열등, Holm 밖): 과거 부재 칸 완전 만족, method − w4_renderer, 요청 묶음 95% 하한 > −0.05 이면 "비열등".

## 이미 본 것 (공개)

- 앞의 열네 등록 결과 (열네 번째는 채점 중이며 이 등록서를 얼린 뒤에 본다) 와 위 발굴 구간 결과 (`ChatReport/15_llm_lob/compare_dev/`).
- 새 요청 24개 (requests_test7.json) 의 글과 세 기준표, 과거 부재 지도 (history_counts.csv) 를 보았다. 경로·채점은 보지 않았다.
- 코드 점검: 새 요청 2개, 시작점 6개 (종목마다 첫 시작점) 에 개발 구간 조건·writer4 경로·옛 조종 목표값을 어긋나게 얹고, 가짜 부재 지도로
  score 를 끝까지 돌렸다 (판별 AUC 를 보았으나 요청과 맞지 않는 경로다). 이것을 보고 코드·가설을 바꾸지 않았다.

## 계약

| 항목 | 값 |
|---|---|
| 코드 | `llm_lob/final_test.py` (커밋 f18a1b6), `constraint.py`, `renderer2.py`, 그 밖 아래 체크섬 파일 |
| 요청·기준표 | `llm_lob/requests_test7.json`: Gemma 4 31B 새 요청 24개 (시드 7·8, 앞 등록 요청 모두 제외), 기준표 Gemma·Qwen 3.8 27B·Claude |
| 과거 부재 | `ChatReport/15_llm_lob/final_test/history_counts.csv` (모든 날짜 정규장 5초 간격 1분 창) 의 real_full == 0 인 칸 |
| 시작점 | 6종목 × 테스트 날짜 4개, 시드 [0, 2037, 종목 번호] (24개). 요청 × 시작점 = 576 경로씩 |
| LLM | GPT (gpt-5.6-luna, Codex SDK, effort high) |
| method | constraint.run (VERSION 2) → renderer2.render_many (masked9 가중치, 후보 64, GUIDE 2, 시드 0) |
| w4_renderer | writer4.episode → renderer.render_many (열세 번째 등록 가중치, 후보 16, 시드 0). 경로를 못 낸 에피소드는 빠진다 |
| steer | steer.TEXT 목표값 (종목·요청마다 GPT 1번) → steer.generate, 시작점마다 1개 (시드 [0, 99, i, 종목, t0, 0]) |
| real | 테스트 날짜 실제 1분 (120초 간격, 시작점과 같은 날 61초 안은 뺌) 중 576개 무작위 (시드 0), 판별기 실제 쪽에서 뺀다 |
| 판별기 | 국소 = seqdisc.oof_local (10초 조각, 수준 뺌, CNN). 1분 = seqdisc.oof (60초 전체, CNN). 내용 = 10초 칸 6개 × 6통계 로그회귀. 모두 방법마다 따로, 섞은 5겹 교차검증 밖 점수. 실제 = 위 실제 1분에서 real 576개를 뺀 나머지 |

## 판정 변수와 규칙

- F1: 부재 칸 (요청, 종목, 기준표) 의 완전 만족 비율 차이를 요청 평균으로 모아 부호 뒤집기 (control.signflip), 양측.
- F2~F7: OOF 점수를 고정하고 요청 묶음 재표집 2,000번 (novel_test.auc_diff), 양측.
- Holm 7개 (F1~F7), α = 0.05. Holm p < 0.05 → 부호대로 "검출". 그 밖 → "검출 못 함". "차이 없음"·"동등"이라고 쓰지 않는다.
- F8: 칸 차이 (method − w4_renderer) 의 요청 묶음 재표집 95% 하한 > −0.05 → "비열등".
- 보고만: 방법별 패널, 부재 칸 완전 만족 (한 기준표 / 둘 이상 / 셋 모두), real 의 세 AUC (같은 조건의 바닥), 경로 수.

## 변경 규칙

- 결과를 보고 렌더러 가중치·안내 세기·후보 수·조건 지시·판별기·시작점·가설을 바꾸지 않는다. 코드 버그는 `deviation_*.md` 로 남긴다.
- GPT 호출 실패는 같은 키로 다시 부른다.
- 주장 전 `prereg.sh audit` 을 통과시키고, 원본 데이터 격자를 다시 만든 뒤 (렌더러 가중치는 고정 파일) 채점을 새로 돌린 출력을 읽는다.

## 한계

- 테스트 날짜는 앞 등록과 같다 (데이터가 20일뿐). 새것은 요청·기준표·시작점·경로다. 가린 렌더러와 조건 지시는 개발 날짜 두 종목으로만 다듬었다.
- 판별기는 세 종류, 모두 우리 특징 표현 위에서다. 과거 부재와 완전 만족은 기준표 작성자 해석에 따른다.
- 렌더러 학습은 GPU 라 재학습이 바이트 동일하지 않다 (가중치 파일을 체크섬으로 고정). GPT 한 모델.

## Frozen data checksums

- llm_lob/final_test.py a0a43b85bf3ed0b9d75dd4a26640aaba0b668ea5
- llm_lob/constraint.py 226142f742dc051e05f9d4ceab1780b40199eae1
- llm_lob/renderer2.py 6dfa8ee29485c700efa84f639e21c57ebd2c585c
- llm_lob/renderer.py 89962fc47cf4dfe489d7884271e24a4695cd11a7
- llm_lob/writer4.py ced4fd97c4cf8bc11d3eb42fe64397b2658a38f2
- llm_lob/writer.py 3a215fe5fa981233a48bd7c3fb075c6d4b3af142
- llm_lob/steer.py 50a2ecc7b952bacbbc2616ea3e72e577b6449dd1
- llm_lob/control.py 483dfa8f4f794a1428292ae86d8f0deb773a3d67
- llm_lob/heldout.py 1051bf623daacdf8ec637a4cc155d3258367a53c
- llm_lob/seqdisc.py 0ce501a7a65d3b10e642ddf896f55671683661f9
- llm_lob/novel_test.py e499b63bb67e4515e869427e588f043c61133628
- llm_lob/redteam_checks.py cb144bcfe480bf75d293b8b842cfcd11c37f9fa5
- llm_lob/texture3.py ce4a9367eac2e86b6a8dbacc732d8aa6b71c6b6d
- llm_lob/texture2.py 87c1c58d8e8d50b7be46433a388ccb66cec0dd14
- llm_lob/texture.py 184052c7b8d183e53e0f56d798c30dda6097f987
- llm_lob/grid.py e3799d2dbb504429da630f89112ae44749389ed6
- llm_lob/windows.py c448d859b1d6da9350fc9c547cb4d3583f5f31be
- llm_lob/config.py aae28b805ae3fb7a52165d0794e6a099701f8fed
- llm_lob/call.py da5601a553f91f7740f9db38866a0c4420e4fd5a
- llm_lob/panel.py b9eb34a7d634117ff5ea53fc35c503cff33e09ec
- llm_lob/novelty.py 68b23eda0dc2f85ace3846097a2c58aeff71e85d
- llm_lob/requests_test7.json 8102fe2f56086226602974b4f2096287a921b941
- ChatReport/15_llm_lob/final_test/history_counts.csv 6bc2688705607b2a316277026cdd255f46af090b
- llm_lob/data/renderer/masked9/model.pt 3f5a08b2310c81d484df7ffcb57321f5d95fdd9f
- llm_lob/data/renderer/masked9/plan_scale.npy 5e9d1e1686e19ab971e939544a23884bfb869a83
- llm_lob/data/renderer/model.pt c0be45b9130f77476d273ddecc0dfb8c370e012c
- llm_lob/data/renderer/values.npz cafbe7b4db870c8faa4cb5f6667143d3216ad768
- llm_lob/data/renderer/plan_scale.npy bb8fd8e0db5289fe525c360e728423102bc3154d
