# 사전등록: 세 작성자 기준표 채점 (llm_lob 일곱 번째 등록)

**Frozen at commit:** d7fd524bcb51ebeed7dff2937f71121b829eb268

## 주장하려는 것

여섯 번째 등록(`llm_lob_heldout_20261020`, freeze 387be5d)은 Gemma 한 모델이 쓴 기준표의 숨긴 통계 항목으로 채점했고,
검정 7개 모두 검출하지 못했다. 그 뒤 조사(발굴 구간 탐색)에서 같은 경로를 GPT·Claude 가 쓴 기준표로 다시 채점하자
LLM 대 규칙 차이는 세 기준표 모두에서 컸고 (0.46~0.59 대 0.34~0.35), 목표값 대 손잡이 순위는 작성자에 따라 뒤집혔다.
이 등록은 한 작성자의 해석에 기대지 않도록, 새 요청마다 세 모델(Gemma·GPT·Claude)이 각각 쓴 기준표의 만족 비율을 평균해 채점한다.

모델마다 (GPT, Claude) 두 검정 (세 기준표 평균 만족 비율, 모든 항목):

1. P1: 목표값 LLM − 강화 시간 규칙 (양측, 예상은 양수).
2. P2: 목표값 LLM − 손잡이 LLM 1회 (양측, 예상은 양수).

## 이미 본 것 (공개)

- 앞의 여섯 등록 결과 전부.
- 범위 목표 탐색 (`bounds.py`, 개발 날짜 NVDA·MSFT, 연구자 개발 요청 + 여섯 번째 Gemma 요청): 범위 목표는 점 목표보다 낫지 않았다
  (Claude 0.79 대 0.82, Gemma 요청 0.47 대 0.47). LLM 은 범위를 Gemma 기준과 같거나 더 느슨하게 둔다. 후보 1000개도 0.47→0.48.
  강화 시간 규칙 (`bounds.rule_time`: 글자 숫자, early·middle·end 를 읽고 범위 생성기로): 개발 요청 0.66, Gemma 요청 0.40
  (예전 시간 규칙 0.69·0.36).
- 기준표 작성자 비교 (`checks.py agreement`, 여섯 번째 등록 경로): Gemma 기준표 목표값 0.47 · 손잡이 0.46~0.48 · 시간 규칙 0.35,
  GPT 기준표 0.50~0.51 · 0.46~0.47 · 0.34, Claude 기준표 0.59/0.55 · 0.49~0.51 · 0.35. 요청 단위 상관 GPT↔Claude 0.86, Gemma↔둘 0.67~0.68.
- 새 요청 24개와 세 기준표 (`llm_lob/requests_test5.json`, 588bf50). 코드는 그 전에 커밋했다 (5d6b1ed).
  Gemma 첫 호출은 문맥 8192 서버(11434)에서 응답이 잘려 버리고, 문맥 65536 서버(11436)로 다시 불렀다 (요청 내용은 보지 않고 버림).
  새 시작점에서 이 실험의 어떤 생성·점수·제어기 응답도 보지 않았다.

## 계약

| 항목 | 값 |
|---|---|
| 코드 | `llm_lob/panel.py`, `bounds.py`, `steer.py`, `control.py`, `heldout.py`, 그 밖 아래 체크섬 파일 |
| 요청 | `requests_test5.json` 24개. Gemma 4 31B (ollama 11436, seed 3·4) 가 요청+기준표를 12개씩 두 번, 앞 등록 요청 72개와 겹치지 않게. GPT·Claude 는 같은 24개 요청에 기준표만 한 번 호출로 (`checklist_prompt`, 여섯 번째 등록과 같은 통계 14개, 숨긴 통계 2개 이상, 창 5초 단위). 세 기준표가 다 있는 요청만 (24개 모두) |
| 종목 | NVDA·MSFT·AAPL·AMZN·GOOGL·TSLA |
| 시작점 | 종목마다 테스트 10일에서 20개, 시드 `[0, 2033, 종목 번호]`, 경로 5개씩 |
| 조건 | 목표 없음 · 강화 시간 규칙 (범위 생성기) · 예전 시간 규칙 (목표값 생성기) · GPT·Claude 목표값 1회 (`steer.TEXT`) · GPT·Claude 손잡이 1회 (`control.TEXT`) |
| 모델 | 앞 등록과 같음 (CLI, effort high) |
| 호출 수 | 24 × 6 × 2 × 2 = 576 |
| 명령 | `panel llm --workers 12` → `panel score` |

## 판정 변수와 규칙

- 경로마다 작성자별 만족 비율 = 그 작성자 기준표 항목 중 만족한 수 / 항목 수. 패널 점수 = 세 작성자 값의 평균.
  (요청, 종목, 조건) 값 = 시작점 20 × 경로 5 평균.
- 차이는 (요청, 종목) 마다 구하고, 요청 평균(종목 6개 평균) 24개로 검정한다.
- 검정: 부호 뒤집기 전수 (2^24), 양측. 검정 4개 (P1·P2 × 모델 2) 에 Holm, α = 0.05.
  Holm p < 0.05 → 부호대로 "검출". 그 밖 → "검출 못 함". "차이 없음"·"동등"이라고 쓰지 않는다.
- 구간: 요청 묶음 재표집 2,000번 95%.
- 보조 (보고만): 작성자별 값, 숨긴 통계 항목만, 자기 기준표 편애 (작성자 × 제어기 모델), 시간 순서 나눔, 이음매.

## 변경 규칙

- 전송 오류가 재시도 후에도 남으면 그 응답은 목표 없음(목표값판) 또는 손잡이 0(손잡이판)으로 채점하고 수를 보고한다.
- 결과를 보고 요청·기준표·종목·시작점·지표·가설을 바꾸지 않는다. 코드 버그를 고치면 `deviation_*.md` 로 남긴다.
- 주장 전 일곱 등록서 모두 `prereg.sh audit` 을 통과시키고, 원본 데이터부터 다시 돌린 출력을 읽는다.

## 한계

- GPT·Claude 는 기준표 작성자이면서 제어기다. 패널 평균 안에 자기 기준표가 1/3 들어간다. 보조로 작성자별 값을 함께 보고한다.
- 강화 시간 규칙은 개발 구간 요청(앞 Gemma 요청 포함)을 보고 만들었다.
- 같은 테스트 10일이다. 요청이 단위이고 시작점은 고정이라 날짜 사이 변동은 검정에 들어가지 않는다.

## Frozen data checksums

- llm_lob/config.py aae28b805ae3fb7a52165d0794e6a099701f8fed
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
- llm_lob/bounds.py 7bed0e0ba2fff3378033a801f99e434efbfd0dd9
- llm_lob/panel.py b9eb34a7d634117ff5ea53fc35c503cff33e09ec
- llm_lob/requests_test5.json c71a7e7d12db7620b4a1636445c08682191eec7c
