# Tick finance research

현재 실행 코드는 [`framework/`](framework/) 하나다.

```bash
python -m framework research --help
```

연구 흐름, 실행 규칙, 명령, artifact 설명은
[`framework/README.md`](framework/README.md)에 있다.

## ARTE 서버 이전

[설치·NAS 복원·서비스 전환 안내](docs/workspace/migration.md) · [이전 도구가 있는 브랜치](https://github.com/apple4ree/ARTE/tree/ops/arte-migration)

새 서버의 Codex에 아래 요청을 그대로 붙여 넣는다.

```text
https://github.com/apple4ree/ARTE 의 ops/arte-migration 브랜치를 새 서버의 빈 폴더에 받아 줘.
docs/workspace/migration.md를 읽고 실행 환경, 연구 기억, 작업 요청 처리 기록과 Atlas를 복원해 줘.
학교 내부망에서 NAS에 연결할 때 비밀번호는 내가 터미널에서 입력할게. 복구 키는 파일로 전달할게.
기존 서버의 데이터와 예약 작업은 유지해. 복원한 스냅샷과 조회한 전략을 알려 주고,
기존 서버의 자동 작업이 멈춘 걸 확인한 뒤에만 새 서버의 자동 작업과 도메인을 전환해 줘.
```

기존 서버를 정리하기 전에 `~/.local/state/arte-workspace/recovery/password`를 별도 보관한다. 원본 틱과 상세 거래 장부는 별도로 준비한다.

## 자료 찾기

| 찾는 자료 | 위치 |
|---|---|
| 공동 작업공간 · 요청함과 완료 일지 | [AI 채팅 연결 및 복사용 프롬프트](docs/workspace/chat-intake.md) · [명세서](docs/workspace/spec.md) · [디렉터리·GitHub 설계](docs/workspace/design.md) · [화면 시안](docs/workspace/preview.html) |
| 실행 코드·테스트와 비교 실험 | [코어](framework/) · [테스트](framework/tests/) · [비교 실험](baseline/) |
| 실험 결과와 데이터 설명서 | 서버의 `framework/Experiments/<실행 ID>/` · `data/NAS_DATA_USAGE_GUIDE_KO.md` |
| 논문·참고문헌과 그림 | 서버의 `paper/` · `paper/references/` · `image/` |
| 이전 발표·보고서·화면 시안과 실험 자료 | 서버의 `archive/presentations/`, `archive/reports/`, `archive/outputs_page_design/`, `archive/Data_Pair/`. 배포용 ZIP은 `archive/`에 있다. |

## 저장소 경계

| 경로 | 역할 | Git 대상 |
|---|---|---|
| `framework/*.py`, `framework/execution/`, `framework/evaluation/`, `framework/agents/`, `framework/contracts/`, `framework/modules/`, `framework/workflows/` | 현재 소스 | 포함 대상 |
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
