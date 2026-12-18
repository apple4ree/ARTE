# ARTE 작업공간

[서버 이전 · 연구 기록 백업과 서비스 복원](../../docs/workspace/migration.md)

[대시보드](https://apple4ree.github.io/ARTE-workspace/dashboard.html)에서 수집 시각, 실행이 확인된 실험, 백업 성공 시각과 최근 작업을 본다. [Research Graph](https://apple4ree.github.io/ARTE-workspace/research.html)에서는 관측 패턴과 가설을 따라 원본과 정제 전략의 진입 판단 및 체결 일치도를 비교한다. 전략을 선택하고 성과 분석을 열면 같은 전략과 구간이 유지된다.

[성과 분석](https://apple4ree.github.io/ARTE-workspace/)에서 실험과 전략을 선택해 저장된 성과를 바로 확인한다. **이 실험의 작업 일지**를 누르면 해당 실행에 연결된 기록을 볼 수 있다. 개선 요청은 [작업 요청함](https://apple4ree.github.io/ARTE-workspace/mail.html#inbox)에서 제출하고, 진행 과정과 결과는 [작업 일지](https://apple4ree.github.io/ARTE-workspace/mail.html#journal)에서 읽는다.

기존 Issue에 후속 요청을 넣으려면 새 댓글 한 개에 다음 형식으로 쓴다. GitHub 쓰기 도구를 갖춘 채팅에서도 같은 본문으로 Issue나 댓글을 작성할 수 있다.

```text
/arte result 실행ID
```

한 전략을 지정할 때는 실행 ID 뒤에 공백과 전략 ID를 붙인다. 중첩 실행은 `상위폴더/실행ID`로 지정한다. Agent는 GitHub가 돌려준 원문 작성자, 편집 여부, 현재 저장소 쓰기 권한을 확인한다. 접수한 본문을 고치려면 새 댓글에 올린다. 조회는 저장된 실행을 읽고, 개선 업무는 아래의 별도 PR 흐름으로 처리한다.

## 프레임워크 개선 요청

작업 요청함에서 **개선 요청**을 누르고 요청 배경과 원하는 동작을 나눠 적는다. GitHub에서 직접 작성할 때는 열린 Issue에 `arte-inbox` 라벨을 붙인다. 서버는 매시 00분과 30분에 확인해 저장소 쓰기 권한이 있는 작성자의 개선 업무를 오래된 순서로 한 건 맡는다. 앞 작업이 실행 중이면 그 회차는 건너뛴다.

[요청 분석 Agent](https://apple4ree.github.io/ARTE-workspace/system.html#analysis)가 요청 원문과 관련 일지를 읽고 요청 요지, 요청 배경, 원문 근거, 완료 조건, 확인할 점을 정리한다. 원문에 이유가 없으면 미기재로 표시한다. 서버는 인용 구절을 요청 제목·본문과 대조하고 분석 결과를 작업 일지의 ‘작업 정보’에 남긴다. 요청서 원문은 그대로 둔다.

개선 Codex는 GitHub main에서 파일을 고를 때와 수정안을 작성할 때 같은 분석 결과와 요청 원문을 받는다. 해석에 따라 구현이 달라지면 수정 대신 확인 질문을 남기도록 지시한다. 서버는 변경안을 별도 Git 인덱스로 커밋하고 임시 사본에서 관련 pytest와 변경한 JavaScript 문법을 검사한다. 원래 Issue에 인수 기록, 다섯 항목의 작업 일지, 테스트 결과와 PR 링크를 남긴다. 테스트가 실패하면 초안 PR에 실패 기록을 남기며, 반영은 PR 병합으로 결정한다.

이어서 할 업무는 개선 요청의 **선행 Issue** 칸에 `#12, #8`처럼 번호 또는 같은 저장소의 Issue URL을 적는다. GitHub에서 ‘Blocked by’로 연결한 선행 Issue도 읽는다. 인수할 때 현재 Issue와 각 선행 Issue에서 최근 작업 일지를 최대 세 건씩 골라, 코드 선택과 수정 양쪽에 추적 요약·판단 근거·확인 결과·남은 일·근거 링크를 전달한다. 기록이 없는 선행 Issue는 그 사실을 표시한다. 작업 후에는 입력에 사용한 일지 원문 링크를 새 일지에 남긴다.

운영 환경에는 cron에서 찾을 수 있는 로그인된 `codex`, `git`, `gh`와 `~/.local/state/arte-workspace/bin/landrun-linux-amd64` (Landrun v0.2.0)가 필요하다. 테스트 프로세스는 별도 쓰기 공간과 CPU 한 개를 사용한다. Landlock으로 파일 접근을 제한하고 seccomp로 네트워크 소켓을 차단한다.

## Issue에 남는 작업 일지

[작업 경로](https://apple4ree.github.io/ARTE-workspace/mail.html#trace)에서 요청을 선택하면 등록, Agent 인수, 댓글, 일지와 종료 기록을 시간순으로 볼 수 있다. 상단의 단계를 누르면 해당 기록으로 이동한다. 일지에 ARTE 또는 ARTE-workspace의 PR·커밋 링크를 넣으면 해당 단계에서 바로 열 수 있다. 상위 요청에는 하위 작업의 기록도 함께 표시한다. 같은 Issue 안에서 별도로 접수한 요청은 각각의 경로로 나눈다.

개선 요청 본문의 **선행 Issue**에 이전 요청 번호를 적으면 두 작업의 경로를 오갈 수 있다. 예를 들어 [#20 작업 경로](https://apple4ree.github.io/ARTE-workspace/mail.html#trace/20)에서 이전 작업인 #18을 열 수 있다. 경로는 GitHub에 남은 현재 본문과 댓글, 종료 시각으로 구성한다. 기록이 없는 실행 단계는 추정하지 않는다.

요청 원문의 GitHub ID로 업무와 일지를 연결한다. Issue 본문과 각각의 후속 요청은 서로 다른 업무다. SQLite의 `work_requests.event`가 요청의 기본 키이고 `work_journals.request_event`가 이를 참조하는 외래 키다. 한 요청에는 여러 일지를 남길 수 있다. 원문과 첨부는 GitHub에 두고 로컬 색인에는 ID, 업무명과 링크를 보관한다. 기존 Issue도 최초 동기화에서 색인한다.

서버 회신과 수기 기록은 [같은 다섯 항목 양식](pages/journal-template.md)을 쓴다. 기본정보에는 업무명·날짜·태그·요약을, 작업 정보에는 진행 내용·결과물·자료를 적는다. 문제를 겪으면 관찰한 현상, 확인한 원인, 조치, 남은 확인 사항을 나눠 쓴다. AI 활용 기록에는 실제 도구·Skill·Agent 역할·공유 가능한 업무 프롬프트·MCP·라이브러리와 보완·개선 사항을 적는다. **판단과 근거**에는 선택한 범위와 그 이유를 한 문장으로 적는다. 마지막 추적 요약에는 다음 사람이 이어받을 결정, 확인한 결과, 남은 일을 담는다. 쓰지 않은 도구는 ‘미사용’, 알 수 없는 값은 ‘미기록’으로 표시한다.

사람이 작성할 때는 Pages 작업 일지에서 업무를 선택하고 **이 요청의 일지 양식 복사 → GitHub에 일지 작성**을 누른다. 댓글 맨 위의 요청 ID 연결 표시는 그대로 두고 입력란을 채운다. Pages에서 일지를 열면 다섯 항목이 모두 보인다. 이전 일지도 작업 순서에서 바로 읽을 수 있다. 이전 형식의 일지는 기존 본문을 보존한다.

## 운영

- Pages는 공개 저장소 `apple4ree/ARTE-workspace`의 `main:/`에서 배포한다. 공개 트리에는 `pages/`의 HTML·CSS·JavaScript와 `.nojekyll`을 둔다. 제출은 GitHub에서 한다. 공개 이슈와 댓글은 GitHub REST API로 읽는다. 조회에 로그인은 필요 없다. 새 요청과 일지 작성은 GitHub에서 로그인 후 진행한다.
- 화면은 기존 Strategy Atlas의 계보, 성과, 체결 해부, 진입 조건, 부모 비교, 거래 표를 사용한다. '이 실험의 작업 일지'는 실행 ID가 일치하는 요청을 연다. 요청함은 접수 시각순으로 요청서만 보여준다. 후속 요청은 해당 댓글을 별도 요청서로 연다. 배경은 작성자가 쓴 내용을 우선한다. 기존 요청의 보충 설명은 원문 ID에 연결한 `pages/request-backgrounds.json`에서 읽고 ‘기존 기록 요약’으로 구분한다. 작업 일지에서 상세 기록을, 작업 경로에서 인수와 회신 순서를 확인한다. 서버 댓글은 운영 계정 apple4ree와 요청 원문 ID로 연결한다.
- 공개 데이터는 `project.damilab.cc/strategy-atlas/data/`에서 읽는다. Pages의 `workspace.js`와 포털의 `/arte-workspace-reader.html`은 브라우저 메시지로 공개 파일을 전달한다. 포털에 정적으로 설치하는 원본은 `portal/arte-workspace-reader.html`이다. 허용된 Pages 출처에서 요청한 카탈로그·스냅샷·단계별 JSON만 쿠키 없이 읽는다. 실험 데이터 연결이 끊겨도 협업 게시판은 열 수 있다.
- 연구 서버는 `dgu`의 crontab에서 30분마다 저장소 루트로 이동해 `python -m framework.workspace.worker`를 실행한다. GitHub 인증은 이 계정에 설정된 `gh`를 사용한다. 회신 작성자는 해당 GitHub 계정이다. 서버에 외부에서 접속할 주소는 필요 없다.
- 실행 잠금, 회신 SQLite와 로그는 `~/.local/state/arte-workspace/`에 둔다. 결과 본문을 SQLite에 먼저 기록한 뒤 GitHub에 게시한다. 통신이 끊기면 요청의 GitHub ID가 붙은 댓글을 찾아 이어서 처리한다. 사용자별 Pages 요청 ID가 같으면 앞선 회신으로 연결한다.
- 운영 확인은 `crontab -l`, `tail ~/.local/state/arte-workspace/worker.log`와 해당 Issue의 인수·회신 시각을 사용한다. 잠금이 잡힌 동안에는 다음 호출이 바로 종료된다. GitHub에서 서버 회신이 붙은 Issue에는 `arte-journal` 라벨을 둔다. 한 Issue의 여러 요청은 각각 자기 원문과 회신으로 연결된다.

## 채팅 접수와 백테스트

Claude 웹·ChatGPT 웹에서 GitHub Issues의 쓰기 도구로 같은 저장소에 개선 요청이나 백테스트를 접수한다. 개인 계정의 OAuth 연결과 프로젝트 지침은 [채팅 접수 안내](../../docs/workspace/chat-intake.md)에 있다.

[GitHub 백테스트 요청 양식](https://github.com/apple4ree/ARTE/issues/new?template=backtest.md)으로 Issue를 열거나, 채팅에서 `arte-backtest` 라벨과 아래 본문으로 요청한다. 종목과 날짜를 바꾸면 새 실행 결과가 나온다.

```text
/arte backtest
{"run":"baseline","strategy":"BL_ALWAYS","symbols":["000020"],"dates":["20260316"]}
```

`baseline/BL_ALWAYS`는 코어의 고정 비교군이다. 저장된 전략은 `run`에 실행 ID를, `strategy`에 동결 전략 ID를 넣는다. 서버에 해당 실행의 `04_frozen_strategies.json`과 날짜별 시세가 있어야 한다. NAS에만 있는 입력은 필요한 파일을 먼저 복원한다. 날짜별 종목 제한이 동결된 전략은 그 범위를 따른다.

백테스트는 서버에서 `python -m framework.workspace.backtests`를 30분마다 호출한다. 별도 잠금으로 한 번에 한 건을 처리하므로 긴 재생 중에도 개선 요청함을 확인한다. 원래 작성자의 쓰기 권한과 본문을 확인하고 Issue에 인수와 결과 일지를 게시한다. 조건과 결과는 `framework/Experiments/issue-backtest-번호/`에 저장한다. 정산 미완료는 Issue에 따로 표시한다. 같은 작성자가 같은 UUID의 `request_id`를 다시 제출하면 원래 Issue를 연결한다. 중단된 실행은 완료 요약이 있으면 회신을 복구하고 부분 결과만 있으면 확인이 필요한 상태로 남긴다.

개선 Agent는 명시적 선행 Issue와 별도로, 제목·추적 요약·판단·결과물에서 요청과 겹치는 단어로 이전 일지를 찾는다. 흔한 단어의 비중을 낮추고 최대 세 Issue를 고른다. 자동 검색한 댓글은 원문과 현재 작성·편집 권한을 다시 확인하고 근거 링크와 함께 읽는다. 이 입력은 개발 작업에만 사용한다.
