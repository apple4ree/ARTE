# 사전등록: 작성자 + 실제 초 단위 질감 (llm_lob 열 번째 등록)

**Frozen at commit:** ffbaebc6717545472b57c0c52ebe530e2adff972

## 주장하려는 것

아홉 번째 등록(`llm_lob_writer_20261021`)에서 에이전트 작성자는 이어붙이기 조종보다 요청을 훨씬 잘 맞췄지만 (희귀 칸 0.73 대 0.34),
판별기로는 실제와 더 쉽게 구분됐다 (섞은 5겹 AUC 0.79 대 0.71). 발굴 구간에서 원인은 체결량·잔량·초 단위 가격이 너무 매끈한 것이었다.
`texture.py` (VERSION 3) 는 LLM 이 정한 10초 칸의 끝 가격·체결 총량·잔량 수준·평균 스프레드는 두고, 칸 안의 초 단위 배분을
체결량·움직임·출렁임이 비슷한 실제 10초 구간의 패턴으로 바꾼다. 이 등록은 아홉 번째 등록의 테스트 작성자 경로에 그것을 입혀
(새 LLM 호출 없음) 요청 달성과 시장다움을 잰다. 시장다움은 이 등록 전에 어떤 판별기에도 쓰지 않은 새 특징 HELD2 로 잰다.

1. X1: 희귀 칸 (요청·종목) 에서 질감 − 조종, 패널 만족률 (양측, 예상은 양수).
2. X2: 전체 칸에서 질감 − 조종 (양측, 예상은 양수).
3. X3: HELD2 판별기 AUC 질감 − 조종 (양측, 예상 방향 없음).
4. X4: HELD2 판별기 AUC 질감 − 작성자 (양측, 예상은 음수 = 질감이 실제와 덜 구분됨).

## 이미 본 것 (공개)

- 앞의 아홉 등록 결과 (아홉 번째의 테스트 작성자·조종 결과 전부 포함, 판별기는 FEATS 로만).
- 질감 개발 (`ChatReport/15_llm_lob/texture/`, 발굴 구간, 여섯 번째 Gemma 요청, NVDA·MSFT 개발 시작점, 패널 Gemma·GPT·Claude):
  v1·v2·v3 를 FEATS 와 HELD_FEATS (writer2) 판별기를 보며 고쳤다. v3 (종목별 기준값 버그 수정 뒤): 패널 0.64 (작성자 0.71, 조종 0.52),
  희귀 0.60 (0.75, 0.38), HELD_FEATS AUC 0.70 (작성자 1.00, 조종 0.75), 전체 특징 0.79 (1.00, 0.77). 그래서 FEATS·HELD_FEATS 는
  이 등록의 시장다움 지표로 쓰지 않는다.
- HELD2 특징은 이 문서를 쓰며 정했고, 개발·테스트 어디서도 판별기에 넣어 보지 않았다.
- 테스트 경로에 질감을 입힌 결과와 HELD2 값은 보지 않았다.

## 계약

| 항목 | 값 |
|---|---|
| 코드 | `llm_lob/texture_test.py`, `texture.py` (VERSION 3), `writer.py`, `writer_test.py`, 그 밖 아래 체크섬 파일 |
| 경로 | 아홉 번째 등록 작성자 경로 288개 (`ChatReport/15_llm_lob/writer_test/episodes_writer.jsonl`, 체크섬 아래). 요청·패널·희귀도도 아홉 번째 등록 그대로 |
| 조건 | writer (그대로, 경로 1개), texture (`texture.apply`, 경로 4개, 시드 `[0, 95, 요청, 종목, t0, 경로]`), steer (아홉 번째 등록과 같은 시드 `[0, 92, ...]`, 경로 4개) |
| HELD2 | zero_run, vol_cluster, spchg_move, vol_spread, half_tick, depth_move (정의는 `texture_test.held2`) |
| 판별기 | HELD2 + 종목 더미, 표준화 + 로지스틱 (balanced), 창고 실제 1분 (60초 간격, 6종목) 대 방법 경로, `StratifiedKFold(5, shuffle=True, random_state=0)` 교차검증 밖 점수로 AUC |
| LLM 호출 | 없음 |
| 명령 | `texture_test` |

## 판정 변수와 규칙

- X1·X2: (요청, 종목) 칸 평균 차이를 요청 평균으로 모아 부호 뒤집기 전수 (양측). X1 은 희귀 칸만 (아홉 번째 등록 rarity.csv 중앙값 이하).
- X3·X4: 교차검증 밖 점수 고정, 요청 묶음 재표집 2,000번으로 AUC 차이, p = 2 × min(차이 ≥ 0 비율, 차이 ≤ 0 비율).
- Holm 4개, α = 0.05. Holm p < 0.05 → 부호대로 "검출". 그 밖 → "검출 못 함". "차이 없음"·"동등"이라고 쓰지 않는다.
- 구간: 요청 묶음 재표집 2,000번 95%.
- 보조 (보고만): 작성자별 만족률, 흔한 칸, HELD2 평균값.

## 변경 규칙

- 결과를 보고 경로·요청·특징·가설·질감 규칙을 바꾸지 않는다. 코드 버그를 고치면 `deviation_*.md` 로 남긴다.
- 주장 전 열 등록서 모두 `prereg.sh audit` 을 통과시키고, 원본 데이터부터 다시 돌린 출력을 읽는다.

## 한계

- 질감 규칙은 발굴 구간에서 FEATS·HELD_FEATS 를 보며 고쳤다. HELD2 는 새 특징이지만 같은 종류의 성질(초 단위 시장다움)이라 완전히 독립은 아니다.
- 질감은 창고의 실제 10초 패턴을 빌린다 (경로가 아니라 칸 안 배분). 끝 가격·총량·수준은 LLM 것이다.
- 작성자 경로는 아홉 번째 등록에서 결과를 이미 본 것이다 (새 것은 질감과 HELD2 판별기뿐).
- GPT 한 모델, 같은 테스트 10일.

## Frozen data checksums

- llm_lob/config.py aae28b805ae3fb7a52165d0794e6a099701f8fed
- llm_lob/grid.py e3799d2dbb504429da630f89112ae44749389ed6
- llm_lob/windows.py c448d859b1d6da9350fc9c547cb4d3583f5f31be
- llm_lob/baselines.py ace19a0d7a25988faf5a4596288e741f8ff8fb4e
- llm_lob/call.py da5601a553f91f7740f9db38866a0c4420e4fd5a
- llm_lob/score.py 181f1ce7114b80fafd34d48797215ce1d4f7258e
- llm_lob/stitch.py 84435b0ea4c6787c562c3034f337b42c0899eb64
- llm_lob/control.py 483dfa8f4f794a1428292ae86d8f0deb773a3d67
- llm_lob/steer.py 50a2ecc7b952bacbbc2616ea3e72e577b6449dd1
- llm_lob/heldout.py 1051bf623daacdf8ec637a4cc155d3258367a53c
- llm_lob/panel.py b9eb34a7d634117ff5ea53fc35c503cff33e09ec
- llm_lob/writer.py 3a215fe5fa981233a48bd7c3fb075c6d4b3af142
- llm_lob/writer_eval.py 00dced00c28a1eda03aa7df3569f9dfc7adcef13
- llm_lob/writer_test.py 5af4aa85fd6007dbd28c0398102d3bf2e3c4ab22
- llm_lob/writer2.py 0a0a6b471f3449a3cb856dd9a0fb12724d98deb6
- llm_lob/texture.py 184052c7b8d183e53e0f56d798c30dda6097f987
- llm_lob/texture_test.py 863a48bee5aa8ac7e24d93edb4a0b00eab6ae5b6
- llm_lob/requests_test6.json b642a032c2a2993a6cbcb24ec03a5cbca46ce95a
- ChatReport/15_llm_lob/writer_test/episodes_writer.jsonl a19294385954e280da1bab0800979fe359267f25
- ChatReport/15_llm_lob/writer_test/rarity.csv 1830cf5e63f0ece0aaa20b98dc7f67bb2c27d520
- llm_lob/data/writer/test_raw.jsonl 087f39be17085321eab1cdbcdc464b6c3f613f16
