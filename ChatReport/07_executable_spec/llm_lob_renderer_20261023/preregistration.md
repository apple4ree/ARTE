# 사전등록: 학습형 렌더러는 과거에 없던 시나리오를 지키면서 더 시장답게 그리나 (llm_lob 열세 번째 등록)

**Frozen at commit:** 69762b5bb1c9a952175d57de103195b64a6d0820

## 주장하려는 것

열두 번째 등록 뒤 발굴 구간 (개발 날짜, NVDA·MSFT, Gemma 요청 24개, 240 경로) 에서 확인한 것:
원 시계열 국소 판별기 (seqdisc.oof_local) 가 읽는 것은 초 단위 채널 사이 결합이다. 실제 1분 계획에 빌린 질감을 입히면
채널별로 빌릴 때 0.997, 함께 빌릴 때 0.797 (실제 그대로 0.62). LLM 계획에 함께 빌리면 국소 0.93~0.95 이지만 새로움 3~6% 로 떨어진다.
창고 날짜로 학습한 렌더러 (renderer.py: 계획 → 초 단위 6채널 인과 트랜스포머, 큰 모델, 안내 없음 γ = 1, 후보 16개 중 계획에 가장 가까운 것)
는 실제 계획에서 국소 0.74, writer4 계획에서 패널 0.763, 새로움 18.7% (원래 경로 19.6%), 국소 0.928 (채널별 질감 0.997, 조종 0.887).

1. Z1: 국소 판별 AUC, renderer − channel (양측, 예상 −). 렌더러가 채널별 질감보다 시장답나.
2. Z2: 과거 부재 칸 완전 만족, renderer − steer (양측, 예상 +). 렌더러로 그려도 조종이 못 하는 새 시나리오가 남나.
3. Z4: 국소 판별 AUC, renderer − steer (양측, 방향 예상 없음; 발굴 구간 0.928 대 0.887).
4. Z3 (비열등): 과거 부재 칸 완전 만족, renderer − raw. 요청 묶음 재표집 95% 하한 > −0.05 이면 "비열등".

## 이미 본 것 (공개)

- 앞의 열두 등록 결과 전부와 위 발굴 구간 결과 (`ChatReport/15_llm_lob/texture3/`, `renderer/` 요약, 대화 기록).
- 코드 점검: 개발 구간 writer4 경로를 새 시작점 (시드 2036) 에 요청과 어긋나게 얹고, 테스트 날짜 실제 1분 (1,200초 간격) 을 실제로 써서
  score 를 끝까지 돌렸다. 국소 AUC 를 보았다: renderer 0.921, channel 0.998, raw 1.000, steer 0.908 (요청 4개, 경로가 요청과 맞지 않음).
  완전 만족은 의미 없는 값 (모두 0) 이었다. 이것을 보고 코드·가설을 바꾸지 않았다.
- 새 시작점의 writer4 경로와 그 채점은 보지 않았다.

## 계약

| 항목 | 값 |
|---|---|
| 코드 | `llm_lob/novel_render.py` (커밋 9c1aa59), 그 밖 아래 체크섬 파일 |
| 렌더러 | 가중치 `llm_lob/data/renderer/model.pt` (폭 256, 6층, 8헤드, 12에폭, 창고 날짜 6종목, CFG 학습 P_DROP 0.1), 생성 GUIDE 1.0, N_CAND 16, 시드 0 |
| 요청·기준표 | 아홉 번째 등록 `requests_test6.json` 24개, 기준표 Gemma·Qwen·Claude |
| 과거 부재 | 열한 번째 등록 `history_counts.csv` 의 real_full == 0 인 (요청, 종목, 기준표) 칸 |
| 시작점 | 6종목 × 테스트 날짜 2개, 시드 [0, 2036, 종목 번호] |
| 작성자 | writer4 (GPT gpt-5.6-luna, check 에 질감 apply8 exact + 칸별 고르지 않음), 시작점마다 1개 |
| 조건 | raw (writer4 경로 그대로), channel (writer4.render), renderer (renderer.render_many), steer (아홉 번째 등록 GPT 목표값, 4개) |
| 국소 판별 | seqdisc.oof_local: 5초 간격 10초 조각 11개 (조각 안 수준·기울기 뺌), 1차원 CNN, 같은 1분 조각은 같은 겹 (묶음 5겹), 1분 점수 = 조각 평균. 실제 = 테스트 날짜 실제 1분 6종목, 정규장 칸, 120초 간격 |

## 판정 변수와 규칙

- Z1·Z4: OOF 점수를 고정하고 요청 묶음 재표집 2,000번 (novel_test.auc_diff). 양측 p = 2 × min(차이 ≥ 0 비율, ≤ 0 비율).
- Z2: 과거 부재 칸만, 칸 차이를 요청 평균으로 모아 부호 뒤집기 (control.signflip), 양측.
- Holm (Z1, Z2, Z4), α = 0.05. Holm p < 0.05 → 부호대로 "검출". 그 밖 → "검출 못 함". "차이 없음"·"동등"이라고 쓰지 않는다.
- Z3: 칸 차이 (renderer − raw) 의 요청 묶음 재표집 95% 구간 하한 > −0.05 → "비열등", 아니면 "비열등 못 보임".
- 보고만: 방법별 부재 칸 완전 만족 (95% 구간), 엄격 새로움, 패널, 국소 AUC.

## 변경 규칙

- 결과를 보고 렌더러 가중치·안내 세기·후보 수·판별기·시작점·가설을 바꾸지 않는다. 코드 버그를 고치면 `deviation_*.md` 로 남긴다.
- GPT 호출 실패는 같은 키로 다시 부른다.
- 주장 전 `prereg.sh audit` 을 통과시키고, 원본 데이터 격자를 다시 만든 뒤 (렌더러 가중치는 고정 파일) 채점을 새로 돌린 출력을 읽는다.

## 한계

- 렌더러는 창고 5일로 학습했다. 계획이 학습 범위를 많이 벗어나면 평범한 쪽으로 끌릴 수 있다 (발굴 구간에서 작은 모델이 그랬다).
- 국소 판별기 하나 (CNN, 10초 조각) 로 시장다움을 잰다. 1분 전체의 내용이 드문 것은 재지 않는다 (새 시나리오는 정의상 드물다).
- 요청·기준표·과거 부재 지도는 앞 등록에서 썼다. GPT 한 모델. 렌더러 학습은 GPU 라 재학습은 바이트 동일이 아니다 (가중치 파일을 고정).

## Frozen data checksums

- llm_lob/novel_render.py d33cda5659ce8361a30fef714c0ca94c81ffdd12
- llm_lob/renderer.py 89962fc47cf4dfe489d7884271e24a4695cd11a7
- llm_lob/data/renderer/model.pt c0be45b9130f77476d273ddecc0dfb8c370e012c
- llm_lob/data/renderer/values.npz cafbe7b4db870c8faa4cb5f6667143d3216ad768
- llm_lob/data/renderer/plan_scale.npy bb8fd8e0db5289fe525c360e728423102bc3154d
- llm_lob/writer4.py ced4fd97c4cf8bc11d3eb42fe64397b2658a38f2
- llm_lob/texture3.py ce4a9367eac2e86b6a8dbacc732d8aa6b71c6b6d
- llm_lob/texture2.py 87c1c58d8e8d50b7be46433a388ccb66cec0dd14
- llm_lob/seqdisc.py 0ce501a7a65d3b10e642ddf896f55671683661f9
- llm_lob/novel_test.py e499b63bb67e4515e869427e588f043c61133628
- llm_lob/writer.py 3a215fe5fa981233a48bd7c3fb075c6d4b3af142
- llm_lob/writer_test.py 5af4aa85fd6007dbd28c0398102d3bf2e3c4ab22
- llm_lob/heldout.py 1051bf623daacdf8ec637a4cc155d3258367a53c
- llm_lob/steer.py 50a2ecc7b952bacbbc2616ea3e72e577b6449dd1
- llm_lob/control.py 483dfa8f4f794a1428292ae86d8f0deb773a3d67
- llm_lob/grid.py e3799d2dbb504429da630f89112ae44749389ed6
- llm_lob/windows.py c448d859b1d6da9350fc9c547cb4d3583f5f31be
- llm_lob/config.py aae28b805ae3fb7a52165d0794e6a099701f8fed
- llm_lob/requests_test6.json b642a032c2a2993a6cbcb24ec03a5cbca46ce95a
- ChatReport/15_llm_lob/novelty/history_counts.csv 2c4c18629e1af42980f6bde3dbaf6d1ecbcb82e2
- llm_lob/data/writer/test_raw.jsonl 087f39be17085321eab1cdbcdc464b6c3f613f16
