# ARTE 작업 요청함

[작업공간](https://apple4ree.github.io/ARTE-workspace/)에서 실험과 전략을 고르고 **조회 요청**을 눌러 비공개 GitHub Issue를 제출한다. 계보에 없는 실행은 **실행 ID 직접 입력**으로 조회한다. 저장소에 쓰기 권한이 있는 사람이 제출하면 서버의 `dgu` 계정이 매분 요청을 확인한다. 인수와 조회 결과는 원래 Issue의 댓글에 남는다. [작업 요청함](https://apple4ree.github.io/ARTE-workspace/mail.html#inbox) · [작업 일지](https://apple4ree.github.io/ARTE-workspace/mail.html#journal)

기존 Issue에 후속 요청을 넣으려면 새 댓글 한 개에 다음 형식으로 쓴다. GitHub 쓰기 도구를 갖춘 채팅에서도 같은 본문으로 Issue나 댓글을 작성할 수 있다.

```text
/arte result 실행ID
```

한 전략을 지정할 때는 실행 ID 뒤에 공백과 전략 ID를 붙인다. 중첩 실행은 `상위폴더/실행ID`로 지정한다. Agent는 GitHub가 돌려준 원문 작성자, 편집 여부, 현재 저장소 쓰기 권한을 확인한다. 접수한 본문을 고치려면 새 댓글에 올린다. 기존 실행 조회만 자동 처리한다.

## Issue에 남는 작업 일지

인수 댓글에는 요청자, 접수 시각, 담당 Agent와 조회 범위를 적는다. 회신에는 처리 시작·종료 시각과 작업 요약을 남긴다. 조회에 성공하면 확인한 실행 상태 파일, Final 기록 또는 입력 기록과 결과를 적는다. 조회에 실패하면 원인과 다시 확인할 대상을 적는다. 같은 요청을 다시 받으면 기존 회신으로 연결한다. Pages의 작업 일지에서 요약을 읽고 해당 GitHub 댓글을 바로 열 수 있다.

코드나 화면 변경을 사람이 기록할 때는 같은 Issue에 `### 작업 일지`로 시작하는 댓글을 쓴다. `**작업 요약** · 한 줄 설명` 아래에 변경 내용, 확인한 결과와 커밋을 적으면 Pages에도 요약이 보인다.

## 운영

- Pages는 공개 저장소 `apple4ree/ARTE-workspace`의 `main:/`에서 배포한다. 공개 트리에는 `pages/`의 HTML·CSS·JavaScript와 `.nojekyll`을 둔다. 제출은 GitHub에서 한다. 요청함에서는 ARTE 한 곳과 Issues 읽기 권한을 선택해 만든 fine-grained 토큰으로 GitHub GraphQL API를 직접 읽는다. 토큰과 비공개 응답은 탭 메모리에만 두며 페이지를 떠나면 지운다.
- 화면은 기존 Strategy Atlas의 계보, 성과, 체결 해부, 진입 조건, 부모 비교, 거래 표를 사용한다. 실험·전략을 바꾸면 요청 대상도 바뀐다. '이 실험의 작업 일지'는 실행 ID가 일치하는 요청을 연다. 요청함은 후속 요청마다 별도 행을 두고, 선택하면 원문과 인수·회신을 보여준다. 작업 일지는 같은 Issue의 요청과 댓글을 GitHub 작성 시각순으로 표시한다. 서버 댓글은 운영 계정 apple4ree와 요청 원문 ID로 연결한다.
- 공개 데이터는 `project.damilab.cc/strategy-atlas/data/`에서 읽는다. Pages의 `workspace.js`와 포털의 `/arte-workspace-reader.html`은 브라우저 메시지로 공개 파일을 전달한다. 포털에 정적으로 설치하는 원본은 `portal/arte-workspace-reader.html`이다. 허용된 Pages 출처에서 요청한 카탈로그·스냅샷·단계별 JSON만 쿠키 없이 읽는다. 데이터 제공이 중단돼도 직접 입력과 GitHub 링크는 사용할 수 있다.
- 연구 서버는 `dgu`의 crontab에서 매분 저장소 루트로 이동해 `python -m framework.workspace.worker`를 실행한다. GitHub 인증은 이 계정에 설정된 `gh`를 사용한다. 회신 작성자는 해당 GitHub 계정이다. 서버에 외부에서 접속할 주소는 필요 없다.
- 실행 잠금, 회신 SQLite와 로그는 `~/.local/state/arte-workspace/`에 둔다. 결과 본문을 SQLite에 먼저 기록한 뒤 GitHub에 게시한다. 통신이 끊기면 요청의 GitHub ID가 붙은 댓글을 찾아 이어서 처리한다. 사용자별 Pages 요청 ID가 같으면 앞선 회신으로 연결한다.
- 운영 확인은 `crontab -l`, `tail ~/.local/state/arte-workspace/worker.log`와 해당 Issue의 인수·회신 시각을 사용한다. 잠금이 잡힌 동안에는 다음 호출이 바로 종료된다. GitHub에서 서버 회신이 붙은 Issue에는 `arte-journal` 라벨을 둔다. 한 Issue의 여러 요청은 각각 자기 원문과 회신으로 연결된다.
