# ARTE 서버 이전

새 서버에 **[ops/arte-migration](https://github.com/apple4ree/ARTE/tree/ops/arte-migration)** 브랜치를 받는다. 이 브랜치에는 `v0.2-checkpoint.1`의 연구 코드와 이전 도구가 함께 있다. GitHub 개선 요청을 처리하는 Agent는 계속 `main`을 기준으로 작업한다.

## 새 서버의 Codex에 보낼 요청

```text
https://github.com/apple4ree/ARTE 의 ops/arte-migration 브랜치를 새 서버의 빈 폴더에 받아 줘.
docs/workspace/migration.md의 기본 설정과 실제 서버를 대조하고, 필요한 환경을 설치해 줘.
학교 내부망에서 NAS 비밀번호는 내가 터미널에 입력할게. 복구 키는 파일로 전달할게.
기존 서버에는 변경을 가하지 말고, 새 서버에서 스냅샷을 복원한 뒤 Research Graph, 작업 기록,
Atlas 카탈로그가 읽히는지 확인해 줘. 원본 틱 경로와 복원한 스냅샷 ID도 알려 줘.
기존 서버가 계속 요청을 받는 동안에는 enable과 공개 도메인 전환을 보류해 줘.
```

## 기본 설정

| 항목 | 현재 설정과 이전할 때 확인할 내용 |
|---|---|
| 실행 환경 | Linux x86-64, Conda 환경 `arte`, Python 3.10.19. [패키지 명세](https://github.com/apple4ree/ARTE/blob/ops/arte-migration/framework/environment.yml)와 [설치 스크립트](https://github.com/apple4ree/ARTE/blob/ops/arte-migration/framework/workspace/migrate.sh)를 사용한다. |
| NAS | 학교 내부망, SSH 포트 `2024`, 백업 위치 `/volume2/dami_nas_2/ARTE-research/snapshots-v1`. NAS 주소와 계정은 운영자에게 받아 터미널에서 입력한다. |
| 복구 키 | `~/.local/state/arte-workspace/recovery/password` 파일을 새 서버의 같은 위치에 권한 `600`으로 전달한다. NAS 비밀번호와 용도가 다르다. |
| 연구·운영 데이터 | `framework/Experiments/`, `~/.local/state/arte-workspace/worker.sqlite`. 원본 틱 기본 경로는 `~/tick/tickdata_krx`이며 `TICK_ROOT`로 변경한다. |
| 서비스 | 요청함과 백테스트는 매시 00분과 30분, 시스템 점검은 00시 17분, 백업은 18시 15분에 실행한다. 기존 서버는 UTC다. Atlas는 `127.0.0.1:8053`에서 제공한다. |

새 서버에서 `date '+%Z %z'`로 시간대를 확인한다. cron은 서버 시각을 따른다. 기존 서버와 같은 시각에 백업하려면 UTC 18시 15분 또는 한국 시각 03시 15분에 맞춘다.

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

시험 복원에는 기존 스냅샷을 쓴다. 실제 이전 때는 기존 서버에서 진행 중인 작업이 끝나고 ARTE 예약 실행을 멈춘 뒤 아래 명령으로 마지막 백업을 만든다. 목록에서 스냅샷 ID와 날짜를 기록한다. 기존 서버를 사용할 수 없으면 새 서버에서 확인한 마지막 정상 스냅샷을 사용한다.

```bash
python -m framework.workspace.recovery backup
python -m framework.workspace.recovery snapshots
```

매일 서버 시각 18시 15분에 백업만 예약하려면 `bash framework/workspace/migrate.sh schedule-backup`을 한 번 실행한다. 현재 운영 서버는 UTC 기준이므로 한국 시각 다음 날 03시 15분이다. 결과는 상태 폴더의 `backup.log`와 `recovery/last-success.json`에서 확인한다. 후자는 성공한 백업의 기록 시각과 코드 커밋을 담는다.

## 2. 새 서버에 설치

Linux x86-64, Conda, Git, GitHub CLI, Node.js와 npm, OpenSSH, cron, flock, timeout, Restic 0.16.4 호환 버전이 필요하다. JavaScript 검사에 `/usr/bin/node`를 사용한다. 이미 `ops/arte-migration` 브랜치를 받았다면 해당 폴더에서 세 번째 줄부터 시작한다. `env`는 새 Conda 환경을 만든다. Codex CLI가 없으면 사용자 전용으로 설치한다.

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

GitHub에 변경을 올리는 계정에는 ARTE 쓰기 권한이 필요하다. Git 작성자 이름과 이메일은 새 서버에서 설정한다. 확인할 때는 `gh auth status`, `codex login status`, `python -m framework research --help`를 사용한다.

## 3. NAS 연결과 복원

학교 내부망에서 기존 NAS에 접속한다. 설치 스크립트는 NAS에서 `$HOME/.arte-workspace-20261209/rclone`을 실행한다. NAS 로그인 비밀번호와 백업을 열 때 쓰는 Restic 복구 키는 별개다.

1. 새 서버에서 `install -d -m 700 ~/.local/state/arte-workspace/recovery`를 실행한다. 기존 서버의 복구 키를 안전하게 전달받아 같은 상대 경로의 `password` 파일에 권한 600으로 둔다.
2. 아래 명령을 Bash에서 실행한다. 계정과 주소는 `계정@주소` 형식으로 입력한다. 처음 접속할 때는 NAS 호스트 키를 확인한다. 비밀번호는 SSH가 요청할 때 터미널에서만 입력한다.
3. 스냅샷 ID를 고른다. 시험 복원은 아래 마지막 줄 대신 `python -m framework.workspace.recovery restore ~/arte-inspect --snapshot "$SNAPSHOT"`을 실행한다. 이 명령은 아직 없는 폴더에만 복원한다. 실제 이전에는 마지막 줄로 운영 경로에 적용한다.

```bash
read -rp 'NAS 계정@주소 입력 > ' NAS_LOGIN
NAS_PORT=2024
NAS_REPO=/volume2/dami_nas_2/ARTE-research/snapshots-v1
bash framework/workspace/migrate.sh session "$NAS_LOGIN" "$NAS_PORT" "$NAS_REPO"
python -m framework.workspace.recovery snapshots
read -rp '복원할 스냅샷 ID 입력 > ' SNAPSHOT
bash framework/workspace/migrate.sh restore "${SNAPSHOT:?스냅샷 ID 필요}"
```

`session`은 SSH 연결을 백그라운드에 유지한다. 비밀번호를 파일에 저장하지 않으므로 재부팅이나 연결 종료 후에는 같은 명령으로 다시 로그인한다. 직접 접속할 때는 `ssh -p "$NAS_PORT" "$NAS_LOGIN"`을 쓴다. 새 터미널을 열면 위의 변수 세 개부터 다시 설정한다.

NAS에서 rclone 시작이 오래 걸리면 암호화된 저장소를 먼저 내려받아 복원할 수 있다. 아래 명령은 위의 NAS 변수와 새 임시 폴더를 사용한다. 스냅샷 목록 조회도 지연되면 복사 후 아래의 로컬 목록에서 ID를 선택한다. 백업이 진행 중이면 완료 후에 실행한다. 이 방법에서도 같은 복구 키가 필요하다.

```bash
set -o pipefail
repo_copy=$(mktemp -d)
ssh -T -p "$NAS_PORT" "$NAS_LOGIN" "cd '$NAS_REPO' && tar cf - config keys snapshots index data locks" |
  tar --no-same-owner -xf - -C "$repo_copy" &&
  RESTIC_REPOSITORY="$repo_copy" python -m framework.workspace.recovery snapshots &&
  read -rp '복원할 스냅샷 ID 입력 > ' SNAPSHOT &&
  RESTIC_REPOSITORY="$repo_copy" bash framework/workspace/migrate.sh restore "${SNAPSHOT:?스냅샷 ID 필요}"
```

정기 백업을 켜기 전에는 NAS 연결을 확인한다. 관리자가 별도로 백업 전용 키와 강제 명령을 구성한 서버에서는 SSH 별칭 `arte-research-nas`를 지정하고 `session` 대신 최초에 `bash framework/workspace/migrate.sh connect`를 실행한다. 이 선택지는 해당 저장소의 `rclone serve restic --stdio --append-only` 명령으로 제한된 키를 전제로 한다.

시험 복원 후에는 `~/arte-inspect/manifest.json`에서 코드 커밋을 확인할 수 있다. 운영 경로에 기존 실험이나 DB가 있으면 `migrate.sh restore`는 덮어쓰지 않고 중단한다.

## 4. 서비스 전환

1. 새 서버에 틱 원본을 연결하고 `export TICK_ROOT="$HOME/tick/tickdata_krx"`를 실제 경로에 맞게 설정한다. 이 경로는 예약 작업 등록 시 저장된다.
2. `python -m framework.research_graph --run framework/Experiments/arte-v02-alignment --strategy KS001__D1__R01__AD01`로 기존 평가를 읽는다. `~/.local/state/arte-workspace/worker.sqlite`에서 `SELECT COUNT(*) FROM work_journals`로 작업 일지 연결 건수를 확인한다. 테스트용으로 `python -m http.server 8053 --bind 127.0.0.1 --directory docs/project_portal_mockups/hybrid_site`를 실행해 `/strategy-atlas/data/catalog.json` 응답을 확인하고 종료한다.
3. 기존 서버에서 마지막 백업 이후 새 작업이 없고 요청함·백테스트·정기 점검·백업 예약이 멈췄는지 확인한다. GitHub에 같은 요청을 두 서버가 동시에 처리하지 않도록 한다.
4. 새 서버의 `arte` 환경에서 `bash framework/workspace/migrate.sh enable`을 실행한다. 요청함과 백테스트는 30분마다, 시스템 점검은 매일 00시 17분, 백업은 매일 18시 15분에 실행한다. Atlas 정적 서버는 5분마다 실행 여부를 확인한다. 기존 cron 항목과 충돌하면 등록을 중단한다.
5. 기존 Cloudflare 터널에서 `project.damilab.cc/strategy-atlas/`와 `/arte-workspace-reader.html` 경로만 새 서버의 로컬 8053 포트로 연결한다. 다른 포털 경로는 유지한다. Pages 성과 화면과 다음 30분 주기의 `worker.sqlite` 조회 시각을 확인한 뒤 기존 서버를 정리한다.
