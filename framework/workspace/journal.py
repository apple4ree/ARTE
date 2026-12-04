"""GitHub 요청과 작업 일지의 관계를 로컬 SQLite에 색인한다."""
from pathlib import Path
import re
from string import Template

TEMPLATE = Template((Path(__file__).parent / "pages/journal-template.md").read_text(encoding="utf-8"))
MANUAL_LINK = re.compile(r"^<!-- arte-request:([^\s>]+) -->$", re.MULTILINE)
RESULT = re.compile(r"^<!-- arte-result:([^\s>]+) -->\n")


def task_name(issue, event, command):
    if issue["id"] == event["id"]:
        return issue["title"]
    run, strategy, _ = command
    return f"{run} / {strategy or '실험 전체'} 조회"


def create_index(db):
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("""CREATE TABLE IF NOT EXISTS work_requests (
        event TEXT PRIMARY KEY, issue_number INTEGER NOT NULL, name TEXT NOT NULL, url TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS work_journals (
        event TEXT PRIMARY KEY, request_event TEXT NOT NULL REFERENCES work_requests(event)
        ON DELETE CASCADE, url TEXT NOT NULL)""")
    db.execute("CREATE INDEX IF NOT EXISTS work_requests_issue ON work_requests(issue_number)")
    db.execute("CREATE INDEX IF NOT EXISTS work_journals_request ON work_journals(request_event)")


def index_thread(db, issue, comments, login, command_pattern):
    """원문을 복제하지 않고 Issue 한 건의 현재 연결만 원자적으로 교체한다."""
    root = issue["id"]
    labeled = any(label["name"] in {"arte-inbox", "arte-journal"} for label in issue["labels"]["nodes"])
    requests = {}
    journals = []
    latest = None
    for event in (issue, *comments):
        body = (event["body"] or "").replace("\r\n", "\n").strip()
        match = command_pattern.fullmatch(body)
        target = None
        if match or (event is issue and labeled):
            latest = event["id"]
            requests[latest] = (latest, issue["number"], task_name(issue, event, match.groups() if match else None), event["url"])
        elif body.startswith("### 작업 일지\n"):
            link = MANUAL_LINK.search(body)
            target = link[1] if link else root if root in requests else latest
        elif (result := RESULT.match(body)) and (event["author"] or {}).get("login") == login:
            target = result[1]
        if target in requests:
            journals.append((event["id"], target, event["url"]))
    with db:
        db.execute("DELETE FROM work_requests WHERE issue_number=?", (issue["number"],))
        db.executemany("INSERT INTO work_requests VALUES (?,?,?,?)", requests.values())
        db.executemany("INSERT INTO work_journals VALUES (?,?,?)", journals)
