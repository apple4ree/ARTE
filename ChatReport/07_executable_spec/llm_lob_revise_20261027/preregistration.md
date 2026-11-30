# 사전등록: 조건 작성 에이전트가 렌더 결과를 보고 조건을 고치면 나아지나 (llm_lob 열여덟 번째 등록)

**Frozen at commit:** aa95b76a469568e18921173544a764a3bf602fe3

## 주장하려는 것

열일곱 번째 등록에서 시나리오의 성패는 조건 작성자가 정했다. 이 등록은 조건 작성자를 에이전트로 만든다. LLM 이 조건을 쓰면 가린 렌더러가 그리고,
LLM 은 그 결과의 10초 칸 요약 (조건과 같은 단위) 을 보고 조건을 고친다 (최대 2번, 만족하면 멈춤). 개발 구간 (Gemma 요청 24 × NVDA·MSFT 시작점 10)
에서 0차 → 2차 패널은 GPT +0.015, Claude +0.017 (요청 부호 뒤집기 p 0.048, 0.013), 부재 칸 완전 만족은 +1.4, +2.3 퍼센트포인트였다.

1. J1·J2: 패널 (기준표 항목 충족 비율), 2차 − 0차, GPT·Claude (양측, 예상 +).
2. J3·J4: 과거 부재 칸 완전 만족, 2차 − 0차, GPT·Claude (양측, 예상 +).

## 이미 본 것 (공개)

- 앞의 열일곱 등록 결과 전부. 특히 열일곱 번째 등록의 요청·기준표·시작점·GPT·Claude 조건과 그 렌더 채점 (= 이 등록의 0차) 을 보았다.
- 위 개발 구간 결과 (`ChatReport/15_llm_lob/constraint_agent/agent_dev_*.csv`).
- 1·2차 고침은 이 테스트 자료에서 부른 적이 없다.

## 계약

| 항목 | 값 |
|---|---|
| 코드 | `llm_lob/revise_test.py`, `constraint_agent.py`, 그 밖 아래 체크섬 파일 |
| 자료 | 열일곱 번째 등록 그대로: requests_test8.json (24), 시작점 시드 2038 (24), history_counts.csv, 0차 = constraints_{gpt, claude}.jsonl |
| 고침 | constraint_agent.REVISE 지시, 스키마 (조건 + done), 최대 2번, done 이면 그 뒤로 부르지 않음. 키 cagent\|모델\|final8\|… |
| 렌더러 | renderer2.render_many (masked9, GUIDE 2, 후보 64, 시드 0), 모든 (요청, 시작점) 을 한 번에, 같은 순서 |
| LLM | GPT (gpt-5.6-luna, Codex SDK, effort high), Claude (claude-opus-5-5, Claude Code, effort high) |

## 판정 변수와 규칙

- J1·J2: (요청, 종목) 패널 차이 (2차 − 0차) 를 요청 평균으로 모아 부호 뒤집기 (control.signflip), 양측.
- J3·J4: 부재 칸 (요청, 종목, 기준표) 완전 만족 차이 (2차 − 0차) 를 요청 평균으로 모아 부호 뒤집기, 양측.
- Holm 4개, α = 0.05. Holm p < 0.05 → 부호대로 "검출". 그 밖 → "검출 못 함". "차이 없음"·"동등"이라고 쓰지 않는다.
- 보고만: 1차 값, 조건 수, 멈춘 비율.

## 변경 규칙

- 결과를 보고 지시·차례 수·렌더러·가설을 바꾸지 않는다. 코드 버그는 `deviation_*.md` 로 남긴다. 호출 실패는 같은 키로 다시 부른다.
- 주장 전 `prereg.sh audit` 을 통과시키고, 원본 데이터 격자를 다시 만든 뒤 채점을 새로 돌린 출력을 읽는다 (LLM 응답은 기록에서 읽는다).

## 한계

- 0차가 이미 본 열일곱 번째 등록 결과다 (짝지은 비교라 고침의 효과만 본다). 테스트 날짜·요청은 열일곱 번째 등록과 같다.
- 시장다움 (판별기) 은 재지 않는다 (렌더러가 같다). Claude 는 기준표 작성자이기도 하다.

## Frozen data checksums

- llm_lob/revise_test.py 165d90988fc507bf11b461ac7677d3bf8a8252d7
- llm_lob/constraint_agent.py e62c9d755d20e95b7a5085ad3f5c0d5fa8381be6
- llm_lob/constraint_test.py c4ada016e0f732f59e69f4ae2bedd7cb7b3fc4cc
- llm_lob/constraint.py 226142f742dc051e05f9d4ceab1780b40199eae1
- llm_lob/renderer2.py 6dfa8ee29485c700efa84f639e21c57ebd2c585c
- llm_lob/renderer.py 89962fc47cf4dfe489d7884271e24a4695cd11a7
- llm_lob/heldout.py 1051bf623daacdf8ec637a4cc155d3258367a53c
- llm_lob/control.py 483dfa8f4f794a1428292ae86d8f0deb773a3d67
- llm_lob/call.py da5601a553f91f7740f9db38866a0c4420e4fd5a
- llm_lob/grid.py e3799d2dbb504429da630f89112ae44749389ed6
- llm_lob/windows.py c448d859b1d6da9350fc9c547cb4d3583f5f31be
- llm_lob/config.py aae28b805ae3fb7a52165d0794e6a099701f8fed
- llm_lob/requests_test8.json 6bd225911594119532460fd40b1ff455fc747793
- ChatReport/15_llm_lob/constraint_test/history_counts.csv 6fe3f744e2464a396a7d118b2a8d0ef8e0fa688d
- ChatReport/15_llm_lob/constraint_test/constraints_gpt.jsonl 75144ec3f42898319e235d7539116f2b2ffe594a
- ChatReport/15_llm_lob/constraint_test/constraints_claude.jsonl c948789798b3838655f3ea580a9a7511c8c9ddc5
- llm_lob/data/renderer/masked9/model.pt 3f5a08b2310c81d484df7ffcb57321f5d95fdd9f
- llm_lob/data/renderer/masked9/plan_scale.npy 5e9d1e1686e19ab971e939544a23884bfb869a83
- llm_lob/data/renderer/values.npz cafbe7b4db870c8faa4cb5f6667143d3216ad768
