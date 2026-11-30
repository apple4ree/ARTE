# 사전등록: 채널별 질감은 과거에 없던 시나리오와 시장다움을 함께 지키나 (llm_lob 열두 번째 등록)

**Frozen at commit:** 829d45f39c10721ad70a89defdd8937547242622

## 주장하려는 것

열한 번째 등록에서 작성자 경로는 과거 부재 칸을 18% 완전 만족했지만 시장답지 않았고 (판별기 AUC 0.86, 테스트 날짜 실제 기준),
질감 (texture.py) 을 입히면 시장다워지는 대신 완전 만족이 1.4% 로 떨어졌다. 발굴 구간 (개발 날짜, NVDA·MSFT, Gemma 요청 24개) 에서
원인은 "과거에 없는 조합은 통째로 빌릴 실제 10초가 없다" 였다. 채널별 질감 (가격·스프레드·잔량은 가격 행동이 비슷한 실제 10초,
체결량은 총량이 비슷한 다른 실제 10초, 체결량 초는 그 구간 자신의 |가격 변화| 순위로 짝) 이 새로움과 시장다움을 함께 지켰다.
질감 검사 작성자 (작성자가 check 에서 채널별 질감을 입힌 결과를 보고 고치며, 그 결과를 그대로 제출) 는 패널 만족을 올렸다.

1. Y1: 과거 부재 칸 완전 만족, channel − texture (양측, 예상 +). 새로움을 지키나.
2. Y2: HELD3 판별기 AUC, writer − channel (양측, 예상 +). 시장다움을 얻나.
3. Y3: 과거 부재 칸 완전 만족, loop − steer (양측, 예상 +). 질감 검사 작성자가 조종이 못 하는 새 시나리오를 만드나.
4. Y4: 전체 칸 패널 만족, loop − writer (양측, 예상 +). 질감 검사가 요청 달성을 올리나.

## 이미 본 것 (공개)

- 앞의 열한 등록 결과 전부. 과거 부재 칸 지도 (history_counts.csv, 열한 번째 등록 산출물) 를 본 적 있다.
- 발굴 구간 결과 (`ChatReport/15_llm_lob/texture2/texture2_dev_summary.csv`, 240 경로): 패널 / 부재 칸 완전 만족 (한 기준표) /
  엄격 / 숨긴 특징 AUC (HELD_FEATS, HELD2, 창고 실제 기준).
  writer 0.705 / 0.20 / 0.18 / 1.00, 0.98. texture (v3) 0.629 / 0.03 / 0 / 0.68, 0.64. channel (v10) 0.702 / 0.16 / 0.10 / 0.75, 0.75.
  channel_keep (v11) 0.710 / 0.17 / 0.16 / 0.83, 0.80. loop (writer3 + v10) 0.771 / 0.13 / 0.02 / 0.67, 0.75.
  발굴 구간 과거 부재 칸 성공은 소수 요청 (gemma208·112·108) 에 몰려 있었다.
- 코드 점검 (새 시작점 하나, AAPL 20260901 t0 6775, 개발 요청 경로 하나를 이 시작점에 얹음) 에서 HELD3 값을 방법마다 1개씩 보았다.
  질감 계열은 side_flip 이 0.05~0.08, 테스트 날짜 실제 1분 (AAPL 하루) 중앙값은 0.48 이었다. 이를 보고 HELD3·질감 코드를 바꾸지 않았다.
- 새 시작점 (시드 2035) 의 작성자·질감 검사 작성자 경로, 그 채점은 아무것도 보지 않았다.

## 계약

| 항목 | 값 |
|---|---|
| 코드 | `llm_lob/novel_test.py` (커밋 c331494), 그 밖 아래 체크섬 파일 |
| 요청·기준표 | 아홉 번째 등록 `requests_test6.json` 24개, 기준표 Gemma·Qwen·Claude |
| 과거 부재 | 열한 번째 등록 `ChatReport/15_llm_lob/novelty/history_counts.csv` 의 real_full == 0 인 (요청, 종목, 기준표) 칸 |
| 시작점 | 6종목 × 테스트 날짜 2개, 시드 [0, 2035, 종목 번호] |
| LLM | GPT (gpt-5.6-luna, Codex SDK, effort high). writer 와 loop 에피소드, 시작점마다 1개 |
| 조건 | writer (1), texture = texture.apply (4), channel = texture2.apply7(vol_key=(0,), couple=True) (4), channel_keep (4, 보고만), loop = writer3 TEX v10 (1), steer = 아홉 번째 등록 GPT 목표값 응답 + steer.generate (4) |
| 완전 만족 | 경로가 그 기준표 모든 항목 만족 |
| 칸 값 | (방법, 요청, 종목, 기준표) 의 경로 평균. 패널은 (방법, 요청, 종목) 의 세 기준표 만족률 평균의 경로 평균 |
| 판별기 | 로그회귀 (표준화, class_weight balanced), 실제 = 테스트 날짜 실제 1분 (6종목, 정규장 칸, 60초 간격), 특징 = HELD3 + 종목 표시, 섞은 5겹 (random_state 0) 교차검증 밖 점수로 AUC |
| HELD3 | depth_lag1 (로그 잔량 변화 1차 자기상관), side_flip (연속 체결 초에서 우세 쪽이 바뀌는 비율), spread_run (스프레드 같은 값 연속 길이 평균), zero5 (5초 칸 중 중간가 변화 0 비율), imb_lead (잔량 불균형과 다음 초 중간가 변화 상관), vol_lead (체결량과 다음 초 \|중간가 변화\| 상관) |

## 판정 변수와 규칙

- Y1·Y3: 과거 부재 칸만, 칸 차이를 요청 평균으로 모아 부호 뒤집기 (요청 수에 맞춘 전수 또는 control.signflip), 양측.
- Y4: 모든 칸 (요청, 종목) 패널 차이, 같은 방식.
- Y2: OOF 점수를 고정하고 요청 묶음 재표집 2,000번 (시드 0). 양측 p = 2 × min(차이 ≥ 0 비율, ≤ 0 비율).
- Holm 4개, α = 0.05. Holm p < 0.05 → 부호대로 "검출". 그 밖 → "검출 못 함". "차이 없음"·"동등" 이라고 쓰지 않는다.
- 보고만: 방법별 부재 칸 완전 만족 (요청 묶음 95% 구간), 엄격 새로움 (세 기준표 모두 부재인 (요청, 종목) 에서 세 기준표 모두 만족한 경로 비율),
  패널, HELD3 AUC, 앞서 쓴 특징 전부 (FEATS + HELD_FEATS + HELD2) AUC, 창고 실제 기준 HELD3 AUC, channel_keep.
- 에피소드가 경로를 못 내면 그 칸은 그 방법에서 빠진다 (수를 보고한다).

## 변경 규칙

- 결과를 보고 질감 규칙·특징·시작점·가설을 바꾸지 않는다. 코드 버그를 고치면 `deviation_*.md` 로 남긴다.
- GPT 호출 실패는 같은 키로 다시 부른다 (기록은 raw.jsonl 에 남는다).
- 주장 전 `prereg.sh audit` 을 통과시키고, 원본 데이터 격자를 다시 만든 뒤 채점을 새로 돌린 출력을 읽는다.

## 한계

- 과거 부재와 완전 만족은 기준표 작성자 해석에 따른다. 과거는 우리 데이터 (15~20일, NASDAQ) 안에서다.
- 판별기는 로그회귀 하나, HELD3 여섯 특징이다. 시장다움의 다른 면은 재지 않는다.
- 요청·기준표·과거 부재 지도는 앞 등록에서 썼다 (새 것은 시작점과 경로). 질감 창고는 창고 날짜다.
- GPT 한 모델. 질감 검사 작성자는 GPT 호출을 더 쓴다 (비용 보고).

## Frozen data checksums

- llm_lob/novel_test.py e499b63bb67e4515e869427e588f043c61133628
- llm_lob/texture2.py 87c1c58d8e8d50b7be46433a388ccb66cec0dd14
- llm_lob/writer3.py 5daa994bcaf5364b6b4488188c5ba93567d223cb
- llm_lob/texture.py 184052c7b8d183e53e0f56d798c30dda6097f987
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
