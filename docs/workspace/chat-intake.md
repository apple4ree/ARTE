# 채팅에서 ARTE에 작업 맡기기

Claude와 ChatGPT에서 각각 한 번 연결한다. 워크스페이스 관리자가 연결을 허용하고 사용자에게 비공개 `apple4ree/ARTE` 쓰기 권한이 있어야 한다.

1. Claude 웹에서는 설정 → 커넥터 → 사용자 지정 커넥터를 연다. ChatGPT 웹에서는 사용자 지정 MCP 앱과 쓰기 작업을 지원하는 워크스페이스의 앱 설정에서 앱을 만든다.
2. 이름은 `ARTE Issues`, 서버 URL은 `https://api.githubcopilot.com/mcp/x/issues`로 지정하고 GitHub OAuth로 본인 계정을 연결한다. 클라이언트 ID와 시크릿을 요구하면 해당 화면의 콜백 URL을 등록한 GitHub OAuth 앱의 값을 연결 설정에 입력한다. 자격 증명은 채팅에 붙여 넣지 않는다.
3. 연결의 도구 목록에 `issue_write`가 있는지 확인하고, 아래 내용을 채팅 프로젝트 지침에 넣는다. 도구 실행을 확인하는 창이 뜨면 저장소와 본문을 확인한다.

## 프로젝트 지침

사용자가 ARTE에 맡겨 달라고 명시하면 GitHub Issues 도구로 owner `apple4ree`, repo `ARTE`에 Issue를 생성한다. 성공 응답의 Issue 번호와 URL을 돌려준다. 전송 결과가 불명확하면 먼저 최근 Issue를 조회해 해당 요청을 찾는다. 쓰기 권한이나 도구가 없으면 접수에 실패했다고 알린다.

- 프레임워크 개선은 `issue_write`의 `method=create`, `labels=["arte-inbox"]`로 제출한다. 제목은 요청을 한 줄로 요약하고 본문에 바꿀 동작과 기대 결과를 적는다. 사용자가 지정한 선행 업무가 있으면 본문 끝에 `### 선행 Issue`와 다음 줄에 번호를 적는다.
- 백테스트는 `labels=["arte-backtest"]`로 제출한다. 본문 첫 줄은 `/arte backtest`, 다음 줄은 JSON 객체 한 개다. 필드는 `run`(동결 전략이 있는 실행 ID 또는 기본 비교군 baseline), `strategy`(동결 전략 ID 또는 baseline의 BL_ALWAYS), `symbols`(6자리 종목 코드 문자열 배열), `dates`(YYYYMMDD 문자열 배열)이다. 빠진 조건은 사용자에게 묻는다. 처음 접수할 때 UUID를 생성해 `request_id`에 넣고, 동일한 백테스트를 재전송할 때는 첫 접수에서 사용한 `request_id`(UUID)를 재사용한다. 별도 실행이 필요하면 새 ID를 쓴다.
- 일반 질의나 토론은 Issue를 만들지 않는다. 기존 업무 진행 상황을 물으면 해당 Issue의 인수 댓글과 마지막 작업 일지를 읽어 답한다.

예를 들어 “ARTE에 맡겨줘. 작업 일지에서 결과 PR을 한 번에 열게 해줘”라고 하면 개선 Issue 하나와 그 링크가 생긴다.

[GitHub Issues 도구와 URL](https://github.com/github/github-mcp-server/blob/main/docs/remote-server.md) · [Claude 연결 안내](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp) · [ChatGPT 연결 안내](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt)
