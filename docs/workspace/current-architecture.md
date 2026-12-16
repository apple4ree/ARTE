# ARTE 현재 시스템 구조도

GitHub의 요청 번호로 채팅, Pages, 서버 Agent의 기록을 연결한다.

## 1. 작업 한 건이 이동하는 경로

```mermaid
flowchart TB
    chat["Claude 웹 · ChatGPT 웹"] -->|사용자 인증 GitHub Issues 도구| issue["비공개 ARTE Issue"]
    pages["Pages 게시판"] -->|GitHub 양식에서 제출| issue
    issue -->|탭의 읽기 토큰| pages
    issue -->|30분마다 개선 요청 인수| worker["서버 Codex"]
    issue -->|선행·관련 작업 일지| worker
    worker -->|테스트와 변경 PR 링크| issue
    issue -->|30분마다 백테스트 인수| replay["동결 전략 · 지정 종목과 날짜 재생"]
    replay -->|실행 ID와 결과 일지| issue
    issue -->|저장 실행 조회 명령| lookup["기존 결과 조회"]
    lookup -->|회신| issue
```

Pages의 [작업 요청함](https://apple4ree.github.io/ARTE-workspace/mail.html#inbox)은 저장소 한정 Issues 읽기 토큰으로 비공개 Issue와 댓글을 직접 읽는다. 요청을 고르면 원문과 회신을 열고, 작업 일지에서는 같은 Issue의 기록을 시간순으로 본다. 하나의 Issue에 후속 요청을 여러 번 보낼 수 있다. 예를 들어 #1에서는 실행 전체의 계좌 상태를 먼저 조회하고, 다음 댓글에서 전략 하나를 지정해 입력 누락까지 확인했다. [운영 화면](https://apple4ree.github.io/ARTE-workspace/) · [실제 Issue #1](https://github.com/apple4ree/ARTE/issues/1)

## 2. 조회 대상이 되는 실행 결과는 어디서 생기나

```mermaid
flowchart TB
    cli["서버에서 새 실험 시작<br/>python -m framework research"]
    memory[("agent_memory.json<br/>과거 동결 전략과 Validation 요약")]
    strategy["코어 내부 Agent<br/>전략 생성과 정제"]
    ticks[("원본 시세 · 공유 캐시")]
    replay["ARTE 코어<br/>Discovery 탐색·정제 → 전략 동결 → Validation·Final 평가"]
    extra["선택한 경우 OOS2 추가 평가"]
    output[("framework/Experiments/실행ID/<br/>요약과 보존 대상 주문·원장·자산곡선")]
    cli --> strategy
    memory -->|허용된 과거 자료 조회| strategy
    strategy -->|전략 후보| replay
    ticks -->|과거 호가 재생| replay
    replay -->|단계별 기록 저장| output
    replay -->|동결 전략과 Validation 요약 갱신| memory
    replay --> extra
    extra --> output
```

두 그림의 연결점은 **실행 폴더**다. 코어가 여기에 결과를 쓰고, GitHub 요청을 받은 서버 Agent가 나중에 같은 폴더를 읽는다. [서버 Agent](../../framework/workspace/worker.py) · [결과 조회](../../framework/evaluation/results.py) · [코어 실행 흐름](../../framework/workflows/free_research.py)

## 3. 작업일지와 Agent 메모리의 현재 범위

| 기록 | 누가 쓰고 읽나 | 현재 용도 |
|---|---|---|
| GitHub Issue와 댓글 | 사용자와 서버 Agent | GitHub로 접수한 작업의 원문·인수·결과·후속 요청을 공유한다. 서버 Agent는 변경된 Issue를 읽어 새 요청과 이미 답한 요청을 구분한다. |
| 서버의 `worker.sqlite` | 서버 Agent | 마지막으로 확인한 시각, 준비한 회신, 게시된 댓글 주소를 기억한다. 통신이 끊기면 게시를 이어간다. |
| 서버의 `agent_memory.json` | 코어 내부의 전략 생성·정제 경로 | 다음 실험에서 참조할 수 있는 과거 전략과 Validation 요약을 보관한다. Final·OOS2 결과와 Issue 토론은 전략 생성 입력에서 제외한다. |

개발 Agent는 명시적 선행 일지와 자동 검색한 관련 일지를 근거로 사용한다. 연결 없는 일반 채팅은 사용자가 접수를 요청하고 쓰기 가능한 GitHub 도구로 제출했을 때 Issue가 된다. [채팅 접수](chat-intake.md) · [작업자와 재생 범위](../../framework/workspace/README.md)
