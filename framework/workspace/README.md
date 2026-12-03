# ARTE 작업 요청함

[작업공간](https://apple4ree.github.io/ARTE-workspace/)에 실행 ID와 선택할 전략 ID를 넣고 GitHub에서 Issue를 제출한다. 저장소에 쓰기 권한이 있는 사람이 제출하면 서버의 `dgu` 계정이 매분 요청을 확인한다. 인수와 조회 결과는 원래 Issue의 댓글에 남는다. [작업 요청함](https://github.com/apple4ree/ARTE/issues?q=is%3Aissue+label%3Aarte-inbox) · [작업 완료 일지](https://github.com/apple4ree/ARTE/issues?q=is%3Aissue+label%3Aarte-journal+sort%3Aupdated-desc)

기존 Issue에 후속 요청을 넣으려면 새 댓글 한 개에 다음 형식으로 쓴다. GitHub 쓰기 도구를 갖춘 채팅에서도 같은 본문으로 Issue나 댓글을 작성할 수 있다.

```text
/arte result 실행ID
```

한 전략을 지정할 때는 실행 ID 뒤에 공백과 전략 ID를 붙인다. 중첩 실행은 `상위폴더/실행ID`로 지정한다. Agent는 GitHub가 돌려준 원문 작성자, 편집 여부, 현재 저장소 쓰기 권한을 확인한다. 접수한 본문을 고치려면 새 댓글에 올린다. 기존 실행 조회만 자동 처리한다.

## 운영

- Pages는 공개 저장소 `apple4ree/ARTE-workspace`의 `main:/`에서 배포한다. 공개 트리에는 `pages/index.html`을 복사한 `index.html`과 `.nojekyll`만 둔다. 로그인과 최종 제출, 비공개 요청함·완료 일지 조회는 GitHub에서 이루어진다.
- 연구 서버는 `dgu`의 crontab에서 매분 저장소 루트로 이동해 `python -m framework.workspace.worker`를 실행한다. GitHub 인증은 이 계정에 설정된 `gh`를 사용한다. 회신 작성자는 해당 GitHub 계정이다. 서버에 외부에서 접속할 주소는 필요 없다.
- 실행 잠금, 회신 SQLite와 로그는 `~/.local/state/arte-workspace/`에 둔다. 결과 본문을 SQLite에 먼저 기록한 뒤 GitHub에 게시한다. 통신이 끊기면 요청의 GitHub ID가 붙은 댓글을 찾아 이어서 처리한다. 사용자별 Pages 요청 ID가 같으면 앞선 회신으로 연결한다.
- 운영 확인은 `crontab -l`, `tail ~/.local/state/arte-workspace/worker.log`와 해당 Issue의 인수·회신 시각을 사용한다. 잠금이 잡힌 동안에는 다음 호출이 바로 종료된다. GitHub에서 서버 회신이 붙은 Issue에는 `arte-journal` 라벨을 둔다. 한 Issue의 여러 요청은 각각 자기 원문과 회신으로 연결된다.
