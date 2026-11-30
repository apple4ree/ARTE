# 사전등록: 조건을 LLM 이 써야 하나 — 규칙 대 LLM 조건 작성자 (llm_lob 열일곱 번째 등록)

**Frozen at commit:** e84a000cbdca341f4bd1aa4f0d32cacdaf89db2e

## 주장하려는 것

열다섯 번째 등록의 처방은 "LLM 은 시나리오의 조건만 쓰고, 학습된 가린 렌더러가 나머지를 그린다" 였다. 레드팀은 그 조건을 키워드 규칙으로도
쓸 수 있지 않느냐고 물었다. 이 등록은 렌더러를 고정하고 (renderer2, 열다섯 번째 등록 그대로) 조건 작성자만 바꿔, 자연어 요청을 조건으로
옮기는 일에 LLM 이 필요한지, 어떤 LLM 이 그 일을 잘하는지 새 요청·새 기준표·새 시작점에서 본다.

1. H1·H2·H3: 과거 부재 칸 완전 만족, {gpt, claude, small} − rule (양측, 예상 +).
2. H4·H5·H6: 패널 (기준표 항목 충족 비율), {gpt, claude, small} − rule (양측, 예상 +).

## 이미 본 것 (공개)

- 앞의 열여섯 등록 결과 전부.
- 규칙 (`llm_lob/rule_constraint.py`) 은 이 등록의 요청을 만들기 전에 커밋했다 (f722c21). 규칙을 만들며 개발 구간 Gemma 요청 6개 (writer.requests 앞 6개) 로
  국면 나눔과 조건 수를 확인했고, 쉼표 국면 나눔을 한 번 더했다. 테스트 요청 (requests_test8.json) 으로 규칙을 고친 적은 없다.
- 새 요청 24개의 글, 세 기준표, 과거 부재 지도 (256/432 칸, 세 기준표 모두 부재인 쌍 60개) 를 보았다.
- 코드 점검: 작은 모델 (qwen3.5:9b) 을 첫 요청·NVDA 첫 시작점에 한 번 불러 응답 형식과 시간 (30초) 을 보았다 (렌더·채점 없음, 기록은 등록 밖 파일).
- 조건 작성자의 렌더 경로·채점은 보지 않았다.

## 계약

| 항목 | 값 |
|---|---|
| 코드 | `llm_lob/constraint_test.py`, `rule_constraint.py`, `constraint.py`, `renderer2.py`, 그 밖 아래 체크섬 파일 |
| 요청·기준표 | `llm_lob/requests_test8.json`: Gemma 4 31B 새 요청 24 (시드 9·10, 앞 등록 요청 모두 제외), 기준표 Gemma·Qwen 3.8 27B·Claude |
| 과거 부재 | `ChatReport/15_llm_lob/constraint_test/history_counts.csv` (모든 날짜 정규장 5초 간격 1분 창) 의 real_full == 0 인 칸 |
| 시작점 | 6종목 × 테스트 날짜 4개, 시드 [0, 2038, 종목 번호] (24개). 요청 × 시작점 = 576 경로씩 |
| 조건 작성자 | rule = rule_constraint.constraints. gpt = gpt-5.6-luna (Codex SDK, effort high). claude = claude-opus-5-5 (Claude Code, effort high). small = qwen3.5:9b (ollama, 생각 끔, 시드 0). LLM 셋은 constraint.py VERSION 2 의 같은 지시·스키마, 요청·시작점마다 호출 1번 |
| 렌더러 | renderer2.render_many (masked9, GUIDE 2, 후보 64, 시드 0), 열다섯 번째 등록 그대로 |
| 판별기 (보고만) | final_checks.oof_grouped 국소·1분·내용, 시작점 묶음, 실제 = 테스트 날짜 실제 1분 (열다섯 번째 등록과 같은 뽑기에서 576개를 뺀 나머지) |

## 판정 변수와 규칙

- H1~H3: 부재 칸 (요청, 종목, 기준표) 의 완전 만족 비율 차이를 요청 평균으로 모아 부호 뒤집기 (control.signflip), 양측.
- H4~H6: (요청, 종목) 패널 평균 차이를 요청 평균으로 모아 부호 뒤집기, 양측.
- Holm 6개, α = 0.05. Holm p < 0.05 → 부호대로 "검출". 그 밖 → "검출 못 함". "차이 없음"·"동등"이라고 쓰지 않는다.
- 보고만: 작성자별 조건 수·빈 응답 비율, 기준표 작성자별 새로움, LLM 끼리 차이 (gpt−claude, gpt−small, claude−small), 판별 AUC.
- 응답을 읽을 수 없으면 조건 없음으로 렌더한다 (빈 응답 비율을 보고한다).

## 변경 규칙

- 결과를 보고 규칙·지시·렌더러·가설을 바꾸지 않는다. 코드 버그는 `deviation_*.md` 로 남긴다. 호출 실패는 같은 키로 다시 부른다.
- 주장 전 `prereg.sh audit` 을 통과시키고, 원본 데이터 격자를 다시 만든 뒤 채점을 새로 돌린 출력을 읽는다.

## 한계

- 테스트 날짜는 앞 등록과 같다 (데이터 20일). 새것은 요청·기준표·시작점·조건이다.
- Claude 는 기준표 작성자이기도 하다 (자기 기준표를 더 잘 맞출 수 있다). 규칙은 우리가 쓴 하나의 기준선일 뿐 가장 좋은 규칙은 아니다.
- 렌더러는 열다섯 번째 등록 것 (창고 5일 학습).

## Frozen data checksums

- llm_lob/constraint_test.py c4ada016e0f732f59e69f4ae2bedd7cb7b3fc4cc
- llm_lob/rule_constraint.py c0bf95df52e7a11fd69b9277b47a58d1a60bfc4d
- llm_lob/constraint.py 226142f742dc051e05f9d4ceab1780b40199eae1
- llm_lob/renderer2.py 6dfa8ee29485c700efa84f639e21c57ebd2c585c
- llm_lob/renderer.py 89962fc47cf4dfe489d7884271e24a4695cd11a7
- llm_lob/final_checks.py c3e69600c86e6326ff8527b258de2230c40a9fb8
- llm_lob/final_test.py a0a43b85bf3ed0b9d75dd4a26640aaba0b668ea5
- llm_lob/seqdisc.py 0ce501a7a65d3b10e642ddf896f55671683661f9
- llm_lob/heldout.py 1051bf623daacdf8ec637a4cc155d3258367a53c
- llm_lob/control.py 483dfa8f4f794a1428292ae86d8f0deb773a3d67
- llm_lob/call.py da5601a553f91f7740f9db38866a0c4420e4fd5a
- llm_lob/grid.py e3799d2dbb504429da630f89112ae44749389ed6
- llm_lob/windows.py c448d859b1d6da9350fc9c547cb4d3583f5f31be
- llm_lob/config.py aae28b805ae3fb7a52165d0794e6a099701f8fed
- llm_lob/requests_test8.json 6bd225911594119532460fd40b1ff455fc747793
- ChatReport/15_llm_lob/constraint_test/history_counts.csv 6fe3f744e2464a396a7d118b2a8d0ef8e0fa688d
- llm_lob/data/renderer/masked9/model.pt 3f5a08b2310c81d484df7ffcb57321f5d95fdd9f
- llm_lob/data/renderer/masked9/plan_scale.npy 5e9d1e1686e19ab971e939544a23884bfb869a83
- llm_lob/data/renderer/values.npz cafbe7b4db870c8faa4cb5f6667143d3216ad768
