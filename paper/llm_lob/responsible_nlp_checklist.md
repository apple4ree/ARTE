# Responsible NLP checklist: draft answers (ARR / NAACL 2027 Industry)

제출 양식에 그대로 옮길 영어 답변 초안. 섹션 번호는 ARR 체크리스트 순서. 확인이 필요한 곳은 [확인] 표시.

## A. For every submission

- A1 Limitations: Yes. Section "Limitations".
- A2 Potential risks: Yes. Section "Ethical Considerations" (simulators that understate risk can cause financial harm when trusted; generated scenarios are synthetic and must not be read as forecasts).
- A3 Abstract and introduction summarize the claims: Yes. Abstract and Section 1.

## B. Did you use or create scientific artifacts?

Yes.

- B1 Cite creators: Yes. Section 3 (Setup) names the data vendor and models; Section 2 cites prior generators and baselines (queue-reactive model, kNN resampling).
- B2 License or terms: Yes. Market data are licensed from Databento (NASDAQ XNAS) and are not redistributed (Ethical Considerations). Proprietary models were used through their vendors' tools under their terms of service; Gemma 4 31B, Qwen 3.8 27B and Qwen 3.5 9B were run locally under the Apache License 2.0 that ships with their ollama distributions.
- B3 Intended use: Yes. The data are used for research on market simulation, consistent with the vendor licence; our code and records are released for research only.
- B4 Personal or offensive content: Not applicable. The data are anonymous order book snapshots with no personal information; model-written requests are short market scenario descriptions.
- B5 Documentation of artifacts: Yes. The code package README lists modules, studies, commands and data layout; each pre-registration documents its data, code checksums and decisions.
- B6 Data statistics: Yes. Section 3: six stocks, 20 trading days (library 5, development 5 for two stocks, test 10), one-second grid; study sizes are given with each registration (for example 576 paths per method in the fifteenth and seventeenth).

## C. Did you run computational experiments?

Yes.

- C1 Model size and compute: Yes. Renderer 4.9M parameters (larger variant in the sixteenth registration, width 384, 8 layers), trained on one NVIDIA RTX PRO 6000 Blackwell GPU (96 GB) in about one to two hours per model; local LLMs (Gemma 4 31B, Qwen 3.8 27B, Qwen 3.5 9B, all 4-bit Q4_K_M) served by ollama 0.34 on the same GPU. About 44,000 logged LLM calls in total. Per-scenario cost is in Limitations.
- C2 Experimental setup and hyperparameters: Yes. Section 7 (renderer, masking, guidance strength 2, 64 candidates) and the pre-registrations; development-day tuning is disclosed.
- C3 Descriptive statistics: Yes. 95% intervals from request-cluster bootstraps, exact sign-flip tests with Holm correction, discriminator seeds and grouped folds (Appendix tables).
- C4 Existing packages: Yes. PyTorch 2.11, scikit-learn 1.7, NumPy 2.2, pandas 2.3; models through the openai-codex Python SDK 0.1.0b3 with Codex CLI 0.164.0, and Claude Code 2.1.310.

## D. Did you use human annotators or participants?

No. Requests and checklists were written by models (Gemma, Qwen, Claude, GPT); no human annotation.

## E. Did you use AI assistants in research, coding or writing?

(비워 둠: 저자가 나중에 작성)
