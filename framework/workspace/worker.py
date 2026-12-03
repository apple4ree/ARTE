"""GitHub의 명시적인 조회 요청을 인수하고 저장된 실행에서 답한다."""
from datetime import datetime, timedelta, timezone
import fcntl
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
from urllib.parse import quote

from ..config import REPO
from ..evaluation.results import display, lookup

REPOSITORY = "apple4ree/ARTE"
API = f"repos/{REPOSITORY}"
ROOT = REPO / "framework/Experiments"
STATE = Path(os.environ.get("ARTE_WORKSPACE_STATE", Path.home() / ".local/state/arte-workspace"))
SEGMENT = r"[A-Za-z0-9_-][A-Za-z0-9._-]*"
COMMAND = re.compile(rf"/arte result ({SEGMENT}(?:/{SEGMENT})*)(?: ({SEGMENT}))?"
                     r"(?:\n\n요청 ID ([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}))?")
FIELDS = "id body author{login} lastEditedAt createdAt url"
ISSUES = """query($after:String,$since:DateTime){
 repository(owner:"apple4ree",name:"ARTE"){
 issues(first:50,after:$after,orderBy:{field:UPDATED_AT,direction:ASC},filterBy:{since:$since}){
 pageInfo{hasNextPage endCursor} nodes{number updatedAt FIELDS}}}}""".replace("FIELDS", FIELDS)
COMMENTS = """query($after:String,$number:Int!){
 repository(owner:"apple4ree",name:"ARTE"){issue(number:$number){
 comments(first:100,after:$after){pageInfo{hasNextPage endCursor} nodes{FIELDS}}}}}""".replace("FIELDS", FIELDS)


def gh(*args, payload=None):
    argv = ["gh", "api", *args]
    if payload is not None:
        argv += ["--input", "-"]
    raw = subprocess.check_output(argv, input=json.dumps(payload) if payload is not None else None,
                                  text=True, timeout=45)
    return json.loads(raw) if raw.strip() else None


def connection(query, keys, **variables):
    cursor = None
    while True:
        data = gh("graphql", payload={"query": query, "variables": {**variables, "after": cursor}})
        page = data["data"]["repository"]
        for key in keys:
            page = page[key]
        yield from page["nodes"]
        if not page["pageInfo"]["hasNextPage"]:
            break
        cursor = page["pageInfo"]["endCursor"]


def parse(event):
    if event["lastEditedAt"] or not event["author"]:
        return None
    body = event["body"].replace("\r\n", "\n").strip()
    match = COMMAND.fullmatch(body)
    if match and len(match[1]) <= 220 and len(match[2] or "") <= 120:
        return match.groups()
    return None


def render(run_id, strategy):
    run = (ROOT / run_id).resolve()
    if not run.is_relative_to(ROOT.resolve()) or not run.is_dir():
        raise ValueError("등록된 실행 폴더를 찾을 수 없습니다.")
    result = lookup(run, strategy)
    return display(result).replace(str(ROOT) + "/", "").replace(str(REPO) + "/", "")


def post(number, body):
    return gh(f"{API}/issues/{number}/comments", payload={"body": body})["html_url"]


def process(db, issue, comments, login):
    number = issue["number"]
    for event in (issue, *comments):
        command = parse(event)
        if not command:
            continue
        author = event["author"]["login"]
        run, strategy, request_id = command
        event_id = event["id"]
        marker = f"<!-- arte-result:{event_id} -->"
        row = db.execute("SELECT body,url FROM replies WHERE event=?", (event_id,)).fetchone()
        if row and row[1]:
            continue
        # GitHub가 보관하는 작성 시점의 본문만 접수하고 현재 저장소 쓰기 권한을 확인한다.
        permission = gh(f"{API}/collaborators/{quote(author, safe='')}/permission")["permission"]
        if permission not in {"admin", "write", "maintain"}:
            continue
        existing = next((c["url"] for c in comments if c["author"] and
                         c["author"]["login"] == login and c["body"].startswith(marker + "\n")), None)
        claim = f"<!-- arte-claim:{event_id} -->"
        if not existing and not any(c["author"] and c["author"]["login"] == login and
                                    c["body"].startswith(claim + "\n") for c in comments):
            gh(f"{API}/issues/{number}/labels", payload={"labels": ["arte-inbox"]})
            post(number, claim + f"\nARTE 서버가 [조회 요청]({event['url']})을 인수했습니다.")
        if row is None:
            previous = None
            if request_id:
                previous = db.execute("SELECT event, run, strategy, url FROM replies WHERE actor=? AND request_id=? ORDER BY rowid LIMIT 1",
                                      (author, request_id)).fetchone()
            if previous:
                if (run, strategy) != (previous[1], previous[2]):
                    answer = "접수 충돌 · 같은 요청 ID에 다른 조회 조건이 들어왔습니다."
                elif previous[3]:
                    answer = "이미 회신한 요청입니다. " + previous[3]
                else:
                    raise RuntimeError("원래 요청의 회신 게시 대기 중")
            else:
                try:
                    answer = "조회 완료\n\n" + render(run, strategy)
                except (ValueError, KeyError, OSError) as error:
                    answer = "조회 실패\n\n" + str(error).replace(str(ROOT), "Experiments")
            body = (f"{marker}\n### ARTE 서버 회신\n\n요청자 `{author}` · 실행 `{run}`\n\n"
                    + answer[:24000] + f"\n\n[접수 원문]({event['url']})")
            with db:
                db.execute("INSERT INTO replies VALUES (?,?,?,?,?,?,NULL)",
                           (event_id, author, request_id, run, strategy, body))
        else:
            body = row[0]
        url = existing or post(number, body)
        with db:
            db.execute("UPDATE replies SET url=? WHERE event=?", (url, event_id))
        print(f"#{number} {event_id} {url}", flush=True)
    # 라벨 적용 중 재시작해도 게시한 답을 재사용한다.
    if any(db.execute("SELECT 1 FROM replies WHERE event=? AND url IS NOT NULL", (e["id"],)).fetchone()
           for e in (issue, *comments)):
        path = f"{API}/issues/{number}/labels"
        labels = {v["name"] for v in gh(path + "?per_page=100")}
        if "arte-journal" not in labels:
            gh(path, payload={"labels": ["arte-journal"]})
        if "arte-inbox" in labels:
            gh("-X", "DELETE", path + "/arte-inbox")


def main():
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (STATE / "worker.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        with sqlite3.connect(STATE / "worker.sqlite") as db:
            db.execute("CREATE TABLE IF NOT EXISTS replies (event TEXT PRIMARY KEY, actor TEXT, request_id TEXT, run TEXT, strategy TEXT, body TEXT, url TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS cursor (id INTEGER PRIMARY KEY, stamp TEXT)")
            row = db.execute("SELECT stamp FROM cursor WHERE id=1").fetchone()
            since = row[0] if row else None
            # 조회 중 우리 댓글이 Issue 정렬 순서를 바꾸기 전에 페이지를 모두 수집한다.
            scan_start = datetime.now(timezone.utc)
            issues = list(connection(ISSUES, ["issues"], since=since))
            login = gh("user")["login"] if issues else None
            failed = False
            for issue in issues:
                try:
                    comments = list(connection(COMMENTS, ["issue", "comments"], number=issue["number"]))
                    process(db, issue, comments, login)
                except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
                    print(f"#{issue['number']} 재시도 대기: {error}", file=sys.stderr)
                    failed = True
            if failed:
                raise SystemExit(1)
            overlap = (scan_start - timedelta(minutes=2)).isoformat()
            with db:
                db.execute("INSERT OR REPLACE INTO cursor VALUES (1,?)", (overlap,))


if __name__ == "__main__":
    main()
