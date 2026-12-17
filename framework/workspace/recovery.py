"""ARTE 연구 기록과 운영 상태를 전용 Restic 저장소에 백업하고 빈 경로에 복원한다."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
STATE = Path(os.environ.get("ARTE_WORKSPACE_STATE", Path.home() / ".local/state/arte-workspace")).resolve()
CONFIG = STATE / "recovery"
TAG = "arte-research-v1"
ATLAS = Path("docs/project_portal_mockups/hybrid_site/strategy-atlas")


def restic(*args, cwd=None):
    binary = CONFIG / "bin/restic"
    command = [str(binary) if binary.exists() else "restic", "-p", str(CONFIG / "password")]
    if "RESTIC_REPOSITORY" not in os.environ:
        command += ["-r", "rclone:arte", "-o", f"rclone.program={CONFIG}/bin/nas",
                    "-o", "rclone.connections=2", "-o", "rclone.timeout=10m"]
    subprocess.run([*command, *args], check=True, cwd=cwd)


def copy_file(src, dst):
    if src.is_symlink() or not src.is_file():
        raise ValueError(f"일반 파일만 복사 가능 · {src}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    if src.suffix == ".sqlite":
        # WAL을 포함하여 일관된 시점의 DB를 복사한다.
        with closing(sqlite3.connect(src.as_uri() + "?mode=ro", uri=True)) as source, \
                closing(sqlite3.connect(dst)) as target:
            source.backup(target)
    else:
        shutil.copy2(src, dst)


def stage(folder):
    experiments = ROOT / "framework/Experiments"
    if not experiments.is_dir():
        raise FileNotFoundError(experiments)
    for src in experiments.rglob("*"):
        if src.suffix in {".json", ".jsonl", ".sqlite", ".md"} and src.is_file():
            copy_file(src, folder / "project" / src.relative_to(ROOT))
    for name in ("worker.sqlite", "bin/landrun-linux-amd64", "system-review-16.json"):
        if name == "system-review-16.json" and not (STATE / name).exists():
            continue
        copy_file(STATE / name, folder / "state" / name)
    portal = ROOT / ATLAS
    if not (portal / "data/catalog.json").is_file():
        raise FileNotFoundError(portal / "data/catalog.json")
    for src in portal.rglob("*"):
        if src.suffix in {".json", ".gz", ".html", ".js", ".css"} and src.is_file():
            copy_file(src, folder / "project" / src.relative_to(ROOT))
    copy_file(ROOT / "framework/workspace/portal/arte-workspace-reader.html",
              folder / "project" / ATLAS.parent / "arte-workspace-reader.html")
    info = {"format": TAG, "utc": datetime.now(timezone.utc).isoformat(),
            "commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()}
    (folder / "manifest.json").write_text(json.dumps(info) + "\n")


def backup():
    with tempfile.TemporaryDirectory(dir=CONFIG) as temp:
        folder = Path(temp)
        stage(folder)
        restic("backup", "--tag", TAG, "--host", "arte", "--group-by", "host,tags", ".", cwd=folder)
        (CONFIG / "last-success.json").write_text((folder / "manifest.json").read_text())


def restore(snapshot, folder):
    # 복원본은 항상 새 폴더에만 둔다. 운영 경로에 적용하는 작업은 별도로 수행한다.
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    restic("restore", snapshot, "--tag", TAG, "--verify", "--target", str(folder))
    info = json.loads((folder / "manifest.json").read_text())
    if info["format"] != TAG or not (folder / "state/worker.sqlite").is_file():
        raise ValueError("ARTE 백업 형식을 확인하세요")
    for db in folder.rglob("*.sqlite"):
        with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
            if conn.execute("PRAGMA quick_check").fetchone() != ("ok",):
                raise ValueError(f"DB 확인 실패 · {db}")
    print(info)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("backup")
    commands.add_parser("snapshots")
    command = commands.add_parser("restore")
    command.add_argument("target", type=Path)
    command.add_argument("--snapshot", default="latest")
    args = parser.parse_args()
    os.umask(0o077)
    CONFIG.mkdir(parents=True, exist_ok=True)
    with (CONFIG / "recovery.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.command == "restore":
            restore(args.snapshot, args.target.resolve())
        elif args.command == "backup":
            backup()
        else:
            restic("snapshots", "--tag", TAG)


if __name__ == "__main__":
    main()
