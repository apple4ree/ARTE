# 현재 프레임워크

현재 실행 계약의 정본 문서는 [`../framework/README.md`](../framework/README.md)다.

```text
Agent LONG 진입식
→ Discovery Optuna
→ Discovery 손실 장부 Refinement
→ Validation 전 동결
→ Validation
→ Final
```

FeatureProfile→Evidence→Grounding 문서는 과거 Workflow 설명이다. 현재
`python -m framework research` 실행 경로가 아니다.

현재 CLI 확인:

```bash
python -m framework research --help
```
