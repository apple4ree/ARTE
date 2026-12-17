#!/usr/bin/env bash
# 새 서버 전용 복원과 기존 서버의 백업 예약을 분리한다.
set -euo pipefail
umask 077
cd "$(dirname "$0")/../.."
root=$PWD
state=${ARTE_WORKSPACE_STATE:-$HOME/.local/state/arte-workspace}
private=$state/recovery
review=$state/system-review-code
site=$root/docs/project_portal_mockups/hybrid_site
export PATH="$state/tools/bin:$HOME/.npm-global/bin:$PATH"
mkdir -p "$private/bin"

case ${1:-} in
  env)
    (cd framework && PYTHONNOUSERSITE=1 conda env create -f environment.yml)
    if ! command -v codex >/dev/null; then
      npm install --prefix "$state/tools" @openai/codex@0.178.0
      ln -s node_modules/.bin "$state/tools/bin"
    fi
    conda run -n arte python -s -m pip check
    conda run -n arte python -s -m framework research --help >/dev/null
    exit ;;
  session)
    # 암호는 SSH가 터미널에서 직접 받는다. 연결 소켓만 백업 작업에 공유한다.
    host=${2:?NAS 로그인 주소 필요}
    port=${3:?SSH 포트 필요}
    repo=${4:?NAS 백업 경로 필요}
    [[ $host =~ ^[a-zA-Z0-9_.]+@[a-zA-Z0-9_.-]+$ && $port =~ ^[0-9]+$ && $repo =~ ^/[a-zA-Z0-9_./-]+$ ]] || exit 2
    socket=$private/nas.sock
    if [[ -e $private/bin/nas ]] && ! grep -qx '# ARTE NAS session' "$private/bin/nas"; then
      echo '기존 NAS 연결 설정을 유지합니다.' >&2
      exit 1
    fi
    if ! ssh -S "$socket" -O check "$host" 2>/dev/null; then
      ssh -M -S "$socket" -fNT -p "$port" -o ServerAliveInterval=30 -o ServerAliveCountMax=3 "$host"
    fi
    ssh -S "$socket" -O check "$host"
    cat > "$private/bin/nas" <<'EOF'
#!/bin/sh
# ARTE NAS session
set -eu
socket="$(dirname "$0")/../nas.sock"
EOF
    printf '%s\n' "exec ssh -T -S \"\$socket\" -o ProxyCommand=false -o BatchMode=yes $host 'umask 077; exec \"\$HOME/.arte-workspace-20261209/rclone\" serve restic --stdio --append-only $repo'" >> "$private/bin/nas"
    chmod 700 "$private/bin/nas"
    exit ;;
  connect)
    # SSH 별칭은 새 서버에서 준비한다. NAS의 전용 키가 강제 명령을 실행한다.
    (set -C; cat > "$private/bin/nas" <<'EOF'
#!/bin/sh
exec ssh -T -o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=15 -o ServerAliveInterval=30 arte-research-nas
EOF
    )
    chmod 700 "$private/bin/nas"
    exit ;;
  restore)
    # 새 호스트에만 적용한다. 기존 기록이 있으면 덮어쓰지 않는다.
    for path in framework/Experiments "$site" "$state/worker.sqlite" "$state/bin/landrun-linux-amd64" "$state/system-review-16.json"; do
      if [[ -e $path || -L $path ]]; then echo "이미 존재함 · $path" >&2; exit 1; fi
    done
    tmp=$(mktemp -d "$private/import.XXXXXXXX")
    python -m framework.workspace.recovery restore "$tmp/files" --snapshot "${2:-latest}"
    cd "$tmp/files"
    echo '2738aa171a83246d98a24ef8afa756512b1f013b6ca7dcc95313276f8d41a8d6  state/bin/landrun-linux-amd64' | sha256sum -c -
    mkdir -p "$state/bin" "$(dirname "$site")"
    mv project/framework/Experiments "$root/framework/"
    mv project/docs/project_portal_mockups/hybrid_site "$site"
    mv state/bin/landrun-linux-amd64 "$state/bin/"
    mv state/worker.sqlite "$state/"
    if [[ -f state/system-review-16.json ]]; then mv state/system-review-16.json "$state/"; fi
    exit ;;
  schedule-backup|enable) ;;
  *) echo "사용법 · bash framework/workspace/migrate.sh env|session USER@HOST PORT PATH|connect|restore [snapshot]|schedule-backup|enable" >&2; exit 2 ;;
esac

# cron의 명령문에 사용하므로 셸 메타 문자와 %가 든 경로는 거부한다.
py=$(command -v python)
ticks=${TICK_ROOT:-$HOME/tick/tickdata_krx}
path="$state/tools/bin:$HOME/.npm-global/bin:/usr/local/bin:/usr/bin:/bin"
for p in "$root" "$state" "$py" "$ticks" "$HOME"; do
  [[ $p =~ ^/[a-zA-Z0-9_./-]+$ ]] || { echo "cron 경로 확인 · $p" >&2; exit 1; }
done
[[ -s $private/password && -x $private/bin/nas ]] || { echo "NAS 연결과 복구 키 확인 필요" >&2; exit 1; }
[[ -x $private/bin/restic ]] || PATH="$path" command -v restic >/dev/null
old=$(mktemp "$private/crontab.XXXXXXXX")
if ! LC_ALL=C crontab -l >"$old" 2>"$old.err"; then
  grep -q '^no crontab for ' "$old.err" || { cat "$old.err" >&2; exit 1; }
fi
base="umask 077 && export PATH=$path ARTE_WORKSPACE_STATE=$state TICK_ROOT=$ticks &&"
jobs=()
jobs+=("15 18 * * * cd $root && $base /usr/bin/timeout 6h $py -m framework.workspace.recovery backup >> $state/backup.log 2>&1")
if [[ $1 == enable ]]; then
  [[ -f $state/worker.sqlite && -x $state/bin/landrun-linux-amd64 && -d $ticks && -f $site/strategy-atlas/data/catalog.json ]]
  PATH="$path" gh api repos/apple4ree/ARTE --jq '.permissions.push' | grep -qx true
  PATH="$path" codex login status
  [[ -x /usr/bin/node ]]
  [[ -z $(find "$site" -type l -print -quit) ]]
  [[ -z $(find "$site" -mindepth 1 -maxdepth 1 ! -name strategy-atlas ! -name arte-workspace-reader.html -print -quit) ]] || { echo "전용 Atlas 디렉토리 필요" >&2; exit 1; }
  if [[ ! -d $review ]]; then
    git fetch origin ops/continuous-workspace-review
    git worktree add --detach "$review" fcbe6536ce8dd4ad1be6cdceee10f40f98db02a9
  fi
  [[ -f $review/framework/workspace/system_review.py ]]
  jobs+=("*/30 * * * * cd $root && $base $py -m framework.workspace.worker >> $state/worker.log 2>&1")
  jobs+=("*/30 * * * * cd $root && $base $py -m framework.workspace.backtests >> $state/backtest.log 2>&1")
  jobs+=("17 0 * * * cd $review && $base /usr/bin/timeout 12m $py -m framework.workspace.system_review --checkout $root --issue 16 > $state/system-review.log 2>&1")
  jobs+=("*/5 * * * * /usr/bin/flock -n $state/atlas.lock $py -m http.server 8053 --bind 127.0.0.1 --directory $site >> $state/atlas.log 2>&1")
fi
cp "$old" "$old.new"
for line in "${jobs[@]}"; do
  grep -Fxq "$line" "$old.new" && continue
  module=${line#* -m }; module=${module%% *}
  if grep -vE '^\s*#' "$old.new" | grep -F " -m $module " >/dev/null; then
    echo "기존 예약 확인 필요 · $module" >&2; exit 1
  fi
  echo "$line" >> "$old.new"
done
if ! cmp -s "$old" "$old.new"; then
  crontab "$old.new"
  echo "기존 예약 보관 · $old"
else
  rm "$old"
fi
rm "$old.new" "$old.err"
