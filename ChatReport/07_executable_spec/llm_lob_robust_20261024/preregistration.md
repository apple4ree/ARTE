# 사전등록: 모델 일반화·부품 분해·견고성 (llm_lob 열네 번째 등록)

**Frozen at commit:** 5a40a4420ad95121b93285242dba200780963407

## 주장하려는 것

열세 번째 등록에서 GPT 작성자 (writer4) 계획을 학습형 렌더러로 그리면 과거 부재 칸 완전 만족 20.6% (조종 0%), 국소 판별 0.908
(채널별 질감 0.997) 이었다. 이 등록은 그 결론이 (1) 다른 작성자 모델에서도 서는지, (2) LLM 이 칸별 계획을 쓰는 것이
MarS 식 (LLM 은 1분 목표 숫자, 과거 조각 이어붙이기) 계획보다 새로움에 기여하는지, (3) 렌더러 학습 시드와 판별기 종류를 바꿔도
"렌더러가 채널별 질감보다 시장답다" 가 서는지 확인한다.

1. M1: 과거 부재 칸 완전 만족, claude_renderer − steer (양측, 예상 +).
2. M2: 과거 부재 칸 완전 만족, qwen_renderer − steer (양측, 예상 +).
3. A1: 과거 부재 칸 완전 만족, gpt_renderer − steer_renderer (양측, 예상 +). 같은 렌더러, 계획만 다름.
4. R1: 국소 판별 (CNN) AUC, gpt_renderer_seed1 − gpt_channel (양측, 예상 −).
5. R2: 같은 비교, gpt_renderer_seed2 (양측, 예상 −).
6. R3: 국소 판별 (기울기 부스팅) AUC, gpt_renderer − gpt_channel (양측, 예상 −).

## 이미 본 것 (공개)

- 앞의 열세 등록 결과 전부. GPT 작성자 경로·채널별 질감·렌더러 (시드 0, 큰 모델) 결과는 열세 번째 등록에서 보았다 (재사용).
- 발굴 구간: 작은 렌더러, 안내 세기, 심판 고르기, writer5 (렌더러를 검사 안에, 개발 구간에서 나빠짐) 결과.
- 코드 점검: 테스트 요청 2개 (gemma501·502), GPT 경로 (claude·qwen 자리에도 같은 GPT 경로), 실제 2,400초 간격으로 score 를 돌려 보았다.
  부재 칸 완전 만족은 모든 조건 0. 국소 AUC (CNN / GBM): gpt_renderer 0.910 / 0.845, gpt_channel 0.985 / 0.897,
  gpt_renderer_n1 0.894 / 0.770, gpt_renderer_small 0.887 / 0.869, history_renderer 0.589 / 0.620, steer 0.874 / 0.904,
  steer_renderer 0.841 / 0.795. 패널: gpt_renderer 0.727, steer_renderer 0.545, history_renderer 0.421. 이것을 보고 코드·가설을 바꾸지 않았다.
- Claude·Qwen 경로, 시드 1·2 렌더러는 아직 없다 (이 등록 뒤에 만든다).

## 계약

| 항목 | 값 |
|---|---|
| 코드 | `llm_lob/robust_test.py` (커밋 9403780), 그 밖 아래 체크섬 파일 |
| 요청·시작점 | 열세 번째 등록과 같다 (requests_test6.json, 시드 2036, 6종목 × 2) |
| 작성자 | writer4. GPT = 열세 번째 등록 경로. Claude = claude-opus-5-5 (Claude Code CLI, effort high). Qwen = qwen3.8:27b (ollama, 시드 0) |
| 렌더러 | 기본 = 열세 번째 등록 가중치 (model.pt), GUIDE 1, 후보 16, 시드 0. seed1·seed2 = 같은 자료·설정에서 학습 시드만 1·2 (renderer/seed{N}/model.pt, 등록 뒤 학습). small = model_small.pt (폭 128, 4층, CFG 학습) |
| 조건 | {gpt, claude, qwen}_raw, {gpt, claude, qwen}_renderer, gpt_channel, steer (4), steer_renderer (조종 경로 4개를 계획으로), history_renderer (창고 실제 1분 무작위 계획), gpt_renderer_n1, gpt_renderer_small, gpt_renderer_seed1·2 |
| 국소 판별 | CNN = seqdisc.oof_local. GBM = 기울기 부스팅 (HistGradientBoosting, 200회, 균형 가중), 10초 조각 60값 + 종목, 같은 1분은 같은 겹 (묶음 5겹), 1분 점수 = 조각 평균. 실제 = 테스트 날짜 실제 1분 6종목, 120초 간격 |
| 과거 부재 | 열한 번째 등록 history_counts.csv |

## 판정 변수와 규칙

- M1·M2·A1: 부재 칸만, 칸 차이를 요청 평균으로 모아 부호 뒤집기 (control.signflip), 양측.
- R1·R2·R3: OOF 점수 고정, 요청 묶음 재표집 2,000번 (novel_test.auc_diff), 양측.
- Holm 6개, α = 0.05. Holm p < 0.05 → 부호대로 "검출". 그 밖 → "검출 못 함". "차이 없음"·"동등"이라고 쓰지 않는다.
- 보고만: 모든 조건의 부재 칸 완전 만족 (95% 구간), 패널, 국소 AUC (CNN·GBM), 경로 수. 작성자가 경로를 못 내면 그 칸은 빠진다.

## 변경 규칙

- 결과를 보고 가중치·판별기·조건·가설을 바꾸지 않는다. 코드 버그를 고치면 `deviation_*.md` 로 남긴다.
- LLM 호출 실패는 같은 키로 다시 부른다. Claude 사용량이 바닥나면 기다렸다가 이어 부른다 (기록에 남긴다).
- 주장 전 `prereg.sh audit` 을 통과시키고, 원본 데이터 격자를 다시 만든 뒤 채점을 새로 돌린 출력을 읽는다. 시드 1·2 렌더러 가중치는
  학습 직후 체크섬을 `seed_weights.md` 로 남기고 재현 때 같은 파일을 쓴다 (GPU 재학습은 바이트 동일이 아니다).

## 한계

- 요청·기준표·시작점·GPT 경로는 열세 번째 등록과 같다 (새 표본이 아니라 같은 표본에서 조건만 바꿈). M1·M2 의 Claude·Qwen 경로만 새 자료다.
- 판별기는 두 종류, 모두 10초 조각을 본다. 1분 내용의 드묾은 재지 않는다.
- Qwen 은 양자화된 로컬 모델이다 (Q4). Claude 는 기준표 작성자 중 하나이기도 하다 (자기 기준표를 더 잘 맞출 수 있다).

## Frozen data checksums

- llm_lob/robust_test.py 197e4a150a5f719fa41ad17522801523bf675e77
- llm_lob/novel_render.py d33cda5659ce8361a30fef714c0ca94c81ffdd12
- llm_lob/renderer.py 89962fc47cf4dfe489d7884271e24a4695cd11a7
- llm_lob/data/renderer/model.pt c0be45b9130f77476d273ddecc0dfb8c370e012c
- llm_lob/data/renderer/model_small.pt 777289a7597426e1ba9af1f16cb9d53c1ca5b8a0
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
- llm_lob/call.py da5601a553f91f7740f9db38866a0c4420e4fd5a
- llm_lob/requests_test6.json b642a032c2a2993a6cbcb24ec03a5cbca46ce95a
- ChatReport/15_llm_lob/novelty/history_counts.csv 2c4c18629e1af42980f6bde3dbaf6d1ecbcb82e2
- ChatReport/15_llm_lob/novel_render/episodes.jsonl b6dc7ebbafc2caabd3d5e3cca44c77429d3d4f8b
- llm_lob/data/writer/test_raw.jsonl 087f39be17085321eab1cdbcdc464b6c3f613f16
