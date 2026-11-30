# 이탈 기록: 채점 코드 버그 (2026-10-20)

`llm_lob/heldout.py` 의 `score()` 가 `C.MODELS + ("qwen",)` 에서 멈춘다. `C.MODELS` 는 dict 라 튜플과 더할 수 없다
(TypeError). 결과를 보기 전, 채점이 시작되자마자 멈췄다.

동결 파일(체크섬)을 고치지 않는다. 채점은 같은 프로세스 안에서 heldout 모듈이 보는 `C` 만 바꿔
`MODELS = ("gpt", "claude")` 인 튜플로 넘겨 부른다. 뜻은 코드가 의도한 그대로다 (GPT·Claude 다음에 Qwen).
판정 규칙·조건·시작점·요청·통계는 바뀌지 않는다.

    PYTHONPATH=. .venv/bin/python -c "import types, llm_lob.heldout as H; H.C = types.SimpleNamespace(**{k: getattr(H.C, k) for k in dir(H.C) if not k.startswith('__')}); H.C.MODELS = ('gpt', 'claude'); H.score()"
