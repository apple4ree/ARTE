# Tick finance research

현재 실행 코드는 [`framework/`](framework/) 하나다.

```bash
python -m framework research --help
```

연구 흐름, 실행 규칙, 명령, artifact 설명은
[`framework/README.md`](framework/README.md)에 있다.

## 저장소 경계

| 경로 | 역할 | Git 대상 |
|---|---|---|
| `framework/*.py`, `framework/agents/`, `framework/contracts/`, `framework/modules/`, `framework/workflows/` | 현재 소스 | 포함 대상 |
| `framework/stages/`, `framework/FeatureProfile/ExtractLabel/` | 과거 artifact 호환 코드 | 포함 대상 |
| `framework/tests/` | 현재 코드 테스트 | 포함 대상 |
| `framework/Experiments/`, cache·Profile·Replay 디렉터리 | 실행 산출물 | 제외 대상 |
| [연구 기록](docs/research/) | 관측·기여·정정 기록과 H01–H09 가설 후보 국문·영문본 | 포함 대상 |
| `iterations/`, `Sandbox_*`, `SandBox/`, `runs/` | 과거·실험 작업공간 | 제외 대상 |
| `baseline/` | 프레임워크 비교 실험에서 사용하는 코드와 종목 목록 | 포함 대상 |
| `docs/project_portal_mockups/`, `scratchpad/`, `submission_code/`, `paper/` | 포털 표시 자료, 임시 실험, 제출용 사본, 원고 | 제외 대상 |

옛 FeatureProfile→Grounding Workflow 파일은 과거 artifact 호환용이다. 현재 CLI 연구
경로로 해석하지 않는다.

## 현재 실행 계약

- LONG 진입식만 탐색
- Discovery, Validation, Final 날짜 분리
- `CANONICAL_QUEUE_V9` 고정
- BID1 진입 큐와 ASK1 추적 청산
- 실제 호가 스프레드 + 왕복 명시 비용 23bp
- Validation 전에 전략 동결

`Final` 결과는 독립 terminal OOS나 실거래 수익을 자동으로 뜻하지 않는다.
