# ARTE 서버 이전

현재 연구 코드는 `v0.2-checkpoint.1`에서 이어진다. 이 안내와 설치 도구는 `ops/arte-migration`에 있다. 서버가 GitHub 개선 요청을 받을 때 사용하는 기준 브랜치는 계속 `main`이다.

## AI에 보낼 요청

> apple4ree/ARTE의 ops/arte-migration 브랜치를 새 Linux 서버의 빈 폴더에 받아 docs/workspace/migration.md 순서로 복원해 줘. 기존 서버의 작업과 데이터는 유지해. GitHub와 Codex 인증, NAS 접속 경로, Restic 복구 키, TICK_ROOT 준비 여부를 먼저 확인해. NAS 비밀번호는 사용자가 터미널에서 직접 입력하도록 해. 인증값은 채팅이나 저장소에 기록하지 마. 새 서버에서 연구 기록과 Atlas를 읽어 본 뒤 기존 서버의 예약 작업이 중지된 것을 확인할 때까지 enable과 공개 도메인 전환은 보류해. 마지막으로 복원한 스냅샷과 다음 확인 시간을 알려줘.

## 백업 범위

| 대상 | 보존 내용 |
|---|---|
| 연구 | `framework/Experiments` 아래 JSON, JSONL, SQLite, Markdown. 실험별 기억, 전략, 평가 요약, Research Graph와 Agent 체크포인트 포함 |
| 서버 | 요청 처리 이력과 마지막 조회 시점이 담긴 `worker.sqlite`, 정기 점검 진행 상태, Linux x86-64용 Landrun |
| 성과 화면 | Strategy Atlas의 정적 화면·카탈로그·실험 데이터와 Pages 연결용 HTML |
| 별도 준비 | 원본 틱, 상세 장부·주문·자산 곡선 Parquet, 캐시, 이전 포털의 다른 페이지, 인증정보, 터널 설정 |

과거 상세 거래를 다시 읽는 작업에는 해당 장부가 필요하다. 기존 NAS 보관본에서 필요한 실행만 가져온다. 원본 데이터와 백업은 기존 위치에 남는다. 백업 스크립트는 기존 스냅샷을 삭제하지 않는다.

## 1. 기존 서버에서 보관할 것

백업은 Restic으로 암호화한다. 복구 키는 운영 계정의 `~/.local/state/arte-workspace/recovery/password`에 있다. 서버를 정리하기 전에 키를 별도의 비밀번호 관리 도구에 보관한다. 키를 잃으면 백업을 열 수 없다. GitHub, 이슈, 채팅에 키를 붙여 넣지 않는다.

기존 서버에서 마지막 실행이 끝난 뒤 아래 명령으로 한 번 더 백업한다. 여러 DB와 파일이 모두 같은 시점이어야 할 때는 먼저 ARTE 연구와 예약 실행을 멈춘다. 실행 중인 SQLite는 DB별 온라인 백업을 사용한다.

```bash
python -m framework.workspace.recovery backup
python -m framework.workspace.recovery snapshots
```

매일 서버 시각 18시 15분에 실행하려면 `bash framework/workspace/migrate.sh schedule-backup`을 한 번 실행한다. 현재 운영 서버는 UTC 기준이므로 한국 시각 다음 날 03시 15분이다. 결과는 상태 폴더의 `backup.log`와 `recovery/last-success.json`에서 확인한다. 후자는 성공한 백업의 기록 시각과 코드 커밋을 담는다.

## 2. 새 서버에 설치

Linux x86-64, Conda, Git, GitHub CLI, Node.js와 npm, OpenSSH, cron, flock, timeout, Restic 0.16.4 호환 버전이 필요하다. JavaScript 검사에 `/usr/bin/node`를 사용한다. 아래 명령은 기존 환경을 변경하지 않고 새 Conda 환경을 만든다. Codex CLI가 없으면 사용자 전용으로 설치한다.

```bash
git clone --branch ops/arte-migration https://github.com/apple4ree/ARTE.git
cd ARTE
bash framework/workspace/migrate.sh env
conda activate arte
export PATH="$HOME/.local/state/arte-workspace/tools/bin:$HOME/.npm-global/bin:$PATH"
gh auth login
gh auth setup-git
codex login
```

Git 작성자 이름과 이메일은 새 서버에서 설정한다. 확인할 때는 `gh auth status`, `codex login status`, `python -m framework research --help`를 사용한다.

## 3. NAS 연결과 복원

학교 내부망에서 기존 NAS에 접속한다. 아래는 이전에 사용하던 NAS의 rclone 설치 경로를 그대로 쓰는 방법이다. NAS 로그인 비밀번호와 백업을 열 때 쓰는 Restic 복구 키는 별개다.

1. 새 서버에서 `install -d -m 700 ~/.local/state/arte-workspace/recovery`를 실행한다. 기존 서버의 복구 키를 안전하게 전달받아 같은 상대 경로의 `password` 파일에 권한 600으로 둔다.
2. 아래의 계정, 주소, 포트와 NAS 백업 디렉토리를 학교에서 사용하는 값으로 바꾼다. 처음 접속할 때는 NAS 호스트 키를 확인한다. 비밀번호는 SSH가 요청할 때 터미널에서만 입력한다.
3. 스냅샷 목록을 확인한 뒤 비어 있는 새 서버에 적용한다.

```bash
bash framework/workspace/migrate.sh session USER@NAS_HOST PORT /path/to/ARTE-research/snapshots-v1
python -m framework.workspace.recovery snapshots
bash framework/workspace/migrate.sh restore
```

`session`은 SSH 연결을 백그라운드에 유지한다. 비밀번호를 파일에 저장하지 않으므로 재부팅이나 연결 종료 후에는 같은 명령으로 다시 로그인한다. 단순히 SSH 셸로 접속할 때는 `ssh -p PORT USER@NAS_HOST`를 쓴다.

NAS에서 rclone 시작이 오래 걸리면 암호화된 저장소를 먼저 내려받아 복원할 수 있다. 아래 명령은 새 임시 폴더를 사용한다. 백업이 진행 중이면 완료 후에 실행한다. 이 방법에서도 같은 복구 키가 필요하다.

```bash
set -o pipefail
repo_copy=$(mktemp -d)
ssh -T -p PORT USER@NAS_HOST 'cd /path/to/ARTE-research/snapshots-v1 && tar cf - config keys snapshots index data locks' |
  tar --no-same-owner -xf - -C "$repo_copy" &&
  RESTIC_REPOSITORY="$repo_copy" bash framework/workspace/migrate.sh restore
```

정기 백업을 켜기 전에는 NAS 연결을 확인한다. 관리자가 별도로 백업 전용 키와 강제 명령을 구성한 서버에서는 SSH 별칭 `arte-research-nas`를 지정하고 `session` 대신 최초에 `bash framework/workspace/migrate.sh connect`를 실행한다. 이 선택지는 해당 저장소의 `rclone serve restic --stdio --append-only` 명령으로 제한된 키를 전제로 한다.

기본 복원 대상은 최신 스냅샷이다. 특정 시점은 `restore` 뒤에 스냅샷 ID를 붙인다. 기존 실험이나 운영 DB가 있으면 적용을 중단한다. 내용만 확인할 때는 `python -m framework.workspace.recovery restore ~/arte-inspect`처럼 아직 없는 폴더를 지정한다. 복원 후에는 `manifest.json`의 코드 커밋을 참고한다.

## 4. 서비스 전환

1. 새 서버에 틱 원본을 연결하고 `export TICK_ROOT="$HOME/tick/tickdata_krx"`를 실제 경로에 맞게 설정한다. 이 경로는 예약 작업 등록 시 저장된다.
2. `python -m framework.research_graph --run framework/Experiments/arte-v02-alignment --strategy KS001__D1__R01__AD01`로 기존 평가를 읽는다. 테스트용으로 `python -m http.server 8053 --bind 127.0.0.1 --directory docs/project_portal_mockups/hybrid_site`를 실행해 `/strategy-atlas/data/catalog.json` 응답을 확인하고 종료한다.
3. 기존 서버에서 마지막 백업 이후 새 작업이 없고 요청함·백테스트·정기 점검·백업 예약이 멈췄는지 확인한다. GitHub에 같은 요청을 두 서버가 동시에 처리하지 않도록 한다.
4. 새 서버의 `arte` 환경에서 `bash framework/workspace/migrate.sh enable`을 실행한다. 요청함과 백테스트는 30분마다, 시스템 점검은 매일 00시 17분, 백업은 매일 18시 15분에 실행한다. Atlas 정적 서버는 5분마다 실행 여부를 확인한다. 기존 cron 항목과 충돌하면 등록을 중단한다.
5. 기존 터널에서 사용한 Atlas와 연결 HTML 경로만 새 서버의 로컬 8053 포트로 연결한다. 다른 포털 경로는 유지한다. Pages 성과 화면과 다음 30분 주기의 `worker.sqlite` 조회 시각을 확인한 뒤 기존 서버를 정리한다.
