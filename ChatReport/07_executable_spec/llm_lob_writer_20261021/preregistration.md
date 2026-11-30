# 사전등록: 에이전트 시나리오 작성자 (llm_lob 아홉 번째 등록)

**Frozen at commit:** d529bf07029dba0050501bc65bda5aa9e8715ca5

## 주장하려는 것

이어붙이기 조종(MarS 계열)은 지금 상태 근처의 과거에 없는 시나리오를 만들지 못한다. 에이전트 작성자(`writer.py`: LLM 이 60초 경로를
초마다 직접 쓰고, reference·check 도구로 고친다)는 그런 희귀 시나리오를 만들면서 시장다움을 지키는가. 모두 GPT (codex, effort high).

1. W1: 희귀 칸 (요청·종목) 에서 작성자 − 조종, 패널 만족률 (양측, 예상은 양수).
2. W2: 전체 칸에서 작성자 − 조종 (양측, 예상은 양수).
3. W3: 판별기 AUC 작성자 − 조종 (양측, 예상은 음수 = 작성자가 실제와 덜 구분됨).
4. W4: 전체 칸에서 작성자 − 렌더러 (LLM 목표 + 단순 확률 렌더러) (양측, 예상은 양수).

## 이미 본 것 (공개)

- 앞의 여덟 등록 결과 (여덟 번째는 GPT 쪽만). 발굴 구간 작성자 탐색 (`ChatReport/15_llm_lob/writer/`, 여섯 번째 Gemma 요청 24개,
  NVDA·MSFT 개발 시작점 5개, 패널 Gemma·GPT·Claude): 패널 만족 작성자 0.71 · 한 번에 쓰기 0.73 · 큐 반응형+LLM 0.61 ·
  렌더러 0.60 · 조종 0.52. 희귀 칸 작성자 0.75 대 조종 0.38. 판별기 AUC 작성자 0.54 · 조종 0.65 · 한 번에 쓰기 0.66 ·
  큐 반응형+LLM 0.74 · 렌더러 0.97. 작성자 1초 변화 첨도 2.0 (실제 5.0).
- 새 요청 24개와 패널 기준표 (`llm_lob/requests_test6.json`, 6b84a23). 코드는 그 전에 커밋 (27a42aa). 패널에서 GPT 를 뺐다
  (모든 조건이 GPT). 테스트 시작점에서 이 실험의 어떤 생성·점수·응답도 보지 않았다.

## 계약

| 항목 | 값 |
|---|---|
| 코드 | `llm_lob/writer_test.py`, `writer.py`, `writer_eval.py`, 그 밖 아래 체크섬 파일 |
| 요청 | 24개. Gemma 4 31B (ollama 11436, seed 5·6) 가 요청+기준표, 앞 등록 요청 96개와 겹치지 않게. Qwen 3.8 27B (ollama) · Claude (CLI 1번) 가 같은 요청에 기준표 (`panel.checklist_prompt`). 세 기준표가 다 있는 요청만 (24개 모두) |
| 패널 | Gemma · Qwen · Claude 기준표 만족률 평균 (모든 항목) |
| 시작점 | 6종목 × 테스트 날짜 2개 (시드 `[0, 2034, 종목 번호]`), 칸 끝 61초 전까지 |
| 조건 | writer (경로 1개), steer (목표값 `steer.TEXT`, 경로 4개), render (같은 목표, 경로 4개), qr_llm (보조, 경로 4개). 난수 시드 `[0, 92, 요청, 종목, t0, 경로]` |
| 희귀도 | (요청, 종목) 칸마다 창고 실제 1분 (60초 간격) 의 패널 만족률. 중앙값 이하 = 희귀 |
| 판별기 | `writer_eval.FEATS` 6개 + 종목 더미, 표준화 + 로지스틱 회귀 (class_weight balanced), 창고 실제 1분 대 그 방법 경로, 5겹 교차검증 밖 점수로 AUC |
| 호출 수 | GPT 목표·매개변수 24 × 6 × 2 = 288, 작성자 288 에피소드 × 최대 5 |
| 명령 | `writer_test llm --workers 12` → `writer_test score` |

## 판정 변수와 규칙

- W1·W2·W4: (요청, 종목) 칸 평균의 차이를 요청 평균으로 모아 부호 뒤집기 전수 (양측). W1 은 희귀 칸만.
- W3: 교차검증 밖 점수를 고정하고 요청 묶음 재표집 2,000번으로 AUC 차이의 분포, p = 2 × min(차이 ≥ 0 비율, 차이 ≤ 0 비율).
- Holm 4개, α = 0.05. Holm p < 0.05 → 부호대로 "검출". 그 밖 → "검출 못 함". "차이 없음"·"동등"이라고 쓰지 않는다.
- 구간: 요청 묶음 재표집 2,000번 95%.
- 보조 (보고만): 작성자별 만족률, 흔한 칸, 시장다움 성질 6개, qr_llm, 경로를 못 낸 에피소드 수, 규칙 어긴 행.

## 변경 규칙

- 전송 오류가 남아 경로가 없는 에피소드는 빠지고 수를 보고한다.
- 결과를 보고 요청·기준표·시작점·지표·가설을 바꾸지 않는다. 코드 버그를 고치면 `deviation_*.md` 로 남긴다.
- 주장 전 아홉 등록서 모두 `prereg.sh audit` 을 통과시키고, 원본 데이터부터 다시 돌린 출력을 읽는다.

## 한계

- GPT 한 모델만 (Claude 사용량 한도). 작성자 경로는 1개, 다른 조건은 4개라 칸 평균의 흔들림이 다르다.
- 작성자 경로는 1호가와 잔량 합만 쓴다 (5단계 모양 없음). 판별기 특징은 이 형식으로 계산되는 것만.
- 희귀도는 창고 5일 기준이다.
- 같은 테스트 10일을 다시 쓴다.

## Frozen data checksums

- llm_lob/config.py aae28b805ae3fb7a52165d0794e6a099701f8fed
- llm_lob/prompt.py f523912ddb929f5964b10ff897ae39fb4639a42a
- llm_lob/grid.py e3799d2dbb504429da630f89112ae44749389ed6
- llm_lob/windows.py c448d859b1d6da9350fc9c547cb4d3583f5f31be
- llm_lob/baselines.py ace19a0d7a25988faf5a4596288e741f8ff8fb4e
- llm_lob/call.py da5601a553f91f7740f9db38866a0c4420e4fd5a
- llm_lob/score.py 181f1ce7114b80fafd34d48797215ce1d4f7258e
- llm_lob/qr.py 27f5af0ee36c30e50dd589df0b807d466d367f73
- llm_lob/stitch.py 84435b0ea4c6787c562c3034f337b42c0899eb64
- llm_lob/control.py 483dfa8f4f794a1428292ae86d8f0deb773a3d67
- llm_lob/steer.py 50a2ecc7b952bacbbc2616ea3e72e577b6449dd1
- llm_lob/heldout.py 1051bf623daacdf8ec637a4cc155d3258367a53c
- llm_lob/panel.py b9eb34a7d634117ff5ea53fc35c503cff33e09ec
- llm_lob/writer.py 3a215fe5fa981233a48bd7c3fb075c6d4b3af142
- llm_lob/writer_eval.py 00dced00c28a1eda03aa7df3569f9dfc7adcef13
- llm_lob/writer_test.py 5af4aa85fd6007dbd28c0398102d3bf2e3c4ab22
- llm_lob/requests_test6.json b642a032c2a2993a6cbcb24ec03a5cbca46ce95a
- llm_lob/data/events/qr_AAPL.json fd99ea1a4b59dac56cf73561abcee7720eda08a7
- llm_lob/data/events/qr_AMZN.json 02b9a62735064ba794fc82df293c131d22d9706a
- llm_lob/data/events/qr_GOOGL.json 6eaf947119222d881db0caa0d5b3193609e3a3f8
- llm_lob/data/events/qr_TSLA.json 736f79dcf48c431cfb4547e35e51c61cdab52317
- llm_lob/data/events/qr_NVDA.json d65da7f8cebeb2b84868dc8e07ec2826be071bae
- llm_lob/data/events/qr_MSFT.json 5cecec7d15e3137340220649ffdebe6120eb9037
