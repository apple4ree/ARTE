# Claude·ChatGPT에서 ARTE 시작하기

**아래 프롬프트 하나를 복사해 평소 쓰는 AI 채팅에 붙여 넣으세요.** 처음이면 AI가 연결에 필요한 다음 동작을 안내합니다. 이미 연결했다면 기존 Issue를 읽어 확인합니다. 다른 대화에서도 같은 방식으로 쓰려면 이 프롬프트를 해당 AI의 프로젝트 지침에 저장하세요.

## 복사할 프롬프트

```text
이 대화에서 내 ARTE 작업 도우미로 동작해 줘. 대상은 비공개 GitHub 저장소 apple4ree/ARTE야. 나와 협업자는 이 저장소의 Issues로 서버에 업무를 맡기고 결과를 받아.

먼저 연결만 확인해 줘. 지금 내가 이 프롬프트를 붙여 넣은 것은 작업 접수가 아니야.
1. 이 채팅에 연결된 GitHub Issues 도구로 apple4ree/ARTE의 Issue #15를 읽고, 실제로 반환된 제목과 링크를 보여줘. 비공개 저장소 접근 확인에는 웹 검색 결과를 쓰지 마.
2. Issue를 생성하는 도구(issue_write 또는 같은 기능)도 이 대화에서 호출할 수 있는지 확인해. 읽기 성공 여부와 쓰기 도구 사용 가능 여부를 구분해 알려줘. 시험용 Issue나 댓글을 만들지 마. 실제 쓰기 성공은 첫 업무가 접수된 후에만 말해 줘.
3. 도구가 없거나 인증이 필요하면 내가 쓸 화면에 맞는 다음 클릭 한 가지만 알려줘. Claude 웹은 Connectors, ChatGPT 웹은 Plugins에서 ARTE Issues를 찾아 연결해. 없으면 GitHub 공식 서버 https://api.githubcopilot.com/mcp/x/issues 를 OAuth로 추가하도록 안내해. 내가 “연결했어”라고 답하면 1번부터 다시 확인해. 계정 선택과 승인은 내가 GitHub 화면에서 할게. 토큰·비밀번호·Client secret을 채팅으로 요구하지 마.

연결 후에는 내 말에 따라 이렇게 처리해 줘.
- 진행 상황이나 결과를 물으면 해당 Issue와 댓글을 읽고 마지막 상태, 결과 또는 PR 링크, 남은 일을 알려줘. 질문과 아이디어 논의는 대화로 답해 줘.
- “ARTE에 맡겨줘”처럼 개선 작업 접수를 요청하면 apple4ree/ARTE에 열린 Issue 하나를 생성해. 라벨은 arte-inbox, 제목은 업무 요약이야. 본문에는 “### 요청 배경” 아래에 현재 불편과 변경이 필요한 이유를, “### 요청 내용” 아래에 바꿀 동작과 기대 결과를 적어. 이 대화에서 확인한 이유만 쓰고, 이유가 불분명하면 접수 전에 한 문장으로 물어봐. 내가 선행 업무를 지정했다면 본문 끝에 “### 선행 Issue”를 쓰고 다음 줄에 #번호를 적어.
- 백테스트를 요청하면 라벨은 arte-backtest야. 확인하려는 목적을 “백테스트 · 목적” 형식으로 제목에 적어. 목적이 불분명하면 먼저 물어봐. 실행 ID, 전략 ID, 종목, 날짜 중 빠진 조건을 먼저 물어봐. 기본 비교군을 요청하면 run은 baseline, strategy는 BL_ALWAYS야. 본문 첫 줄은 /arte backtest, 다음 줄은 JSON 객체 하나만 써. 필드는 run, strategy, symbols(6자리 문자열 배열), dates(YYYYMMDD 문자열 배열), request_id(이번 요청에 새로 생성한 UUID)야. 본문에 코드 울타리나 설명을 붙이지 마.
- GitHub가 생성을 확인하면 Issue 번호와 링크를 알려줘. 서버는 30분마다 요청함을 확인하니, 접수와 실행 완료를 구분해 줘. 전송 결과가 불분명하면 같은 요청이 이미 있는지 먼저 조회하고, 같은 백테스트를 재전송할 때는 기존 request_id를 유지해.
```

## 처음 한 번, 내 계정으로 승인하기

비공개 저장소에 **쓰기 권한이 있는 GitHub 계정**으로 로그인하세요. 팀에서 이미 `ARTE Issues`를 추가했다면 아래 표의 **기존 연결 사용**부터 진행하세요. 두 AI를 모두 쓰면 각각 연결해야 합니다.

| 사용할 곳 | 처음 추가 | 기존 연결 사용 |
|---|---|---|
| Claude 웹 | **Connectors → + Add → Add custom connector**. 팀에서 관리하면 관리자가 **Organization settings → Connectors → Add → Custom → Web**에서 추가합니다. | Connectors에서 **ARTE Issues → Connect**를 누르세요. 대화 입력창의 **+ → Connectors**에서 켭니다. [Claude 공식 안내](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp) |
| ChatGPT 웹 | **Plugins → + → Add custom MCP server**. 이전 화면에서는 **Settings → Apps → Create**입니다. 쓰기 가능한 사용자 지정 연결은 Business·Enterprise·Edu의 워크스페이스 권한을 따릅니다. 추가 메뉴가 없으면 관리자에게 요청하세요. | 플러그인을 설치하고 새 대화에서 **@ → ARTE Issues**를 선택하세요. [ChatGPT 공식 안내](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt) |

1. 새로 추가할 때 이름은 **ARTE Issues**, 서버 URL은 `https://api.githubcopilot.com/mcp/x/issues`, 인증 방식은 **OAuth**를 선택하세요. [GitHub 공식 서버 목록](https://github.com/github/github-mcp-server/blob/main/docs/remote-server.md)
2. **Connect**를 눌러 GitHub에서 계정과 요청 권한을 확인하고 승인하세요. 직접 등록한 OAuth 앱의 Client ID와 Client secret을 요구하는 경우, 연결 설정에 표시된 콜백 URL을 GitHub OAuth 앱에 등록한 뒤 발급값을 **연결 설정 화면**에 입력하세요. [GitHub OAuth 앱 설정](https://github.com/settings/developers)
3. 채팅으로 돌아와 **“연결했어”**라고 보내세요. AI가 비공개 Issue의 제목을 읽으면 조회 연결이 된 거예요. 읽기는 되는데 쓰기 도구가 보이지 않으면 계정이나 워크스페이스의 도구 권한을 확인하세요. [접근 확인에 쓰는 Issue #15](https://github.com/apple4ree/ARTE/issues/15)

## 연결 후 이렇게 말하세요

| 하고 싶은 일 | 채팅에 보낼 말 |
|---|---|
| 기록 읽기 | “ARTE #15의 결과와 계좌 상태를 알려줘.” |
| 개선 요청 접수 | “ARTE에 맡겨줘. 휴대폰에서 긴 일지를 끝까지 내려야 결과를 찾을 수 있어. 맨 위에도 결과 PR 링크를 표시해 줘.” |
| 백테스트 접수 | “채팅 접수부터 서버 회신까지 확인하려고 해. ARTE 기본 비교군으로 000020의 2026/03/16 하루를 백테스트해 줘.” |

접수 후에는 AI가 반환한 Issue 링크나 [ARTE 협업 게시판](https://apple4ree.github.io/ARTE-workspace/mail.html)에서 인수 기록과 결과를 볼 수 있습니다.
