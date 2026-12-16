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

from .journal import TEMPLATE, create_index, index_thread, task_name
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
 pageInfo{hasNextPage endCursor} nodes{number title labels(first:100){nodes{name}} updatedAt FIELDS}}}}""".replace("FIELDS", FIELDS)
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


def lookup_report(run_id, strategy):
    run = (ROOT / run_id).resolve()
    if not run.is_relative_to(ROOT.resolve()) or not run.is_dir():
        raise ValueError("등록된 실행 폴더를 찾을 수 없습니다.")
    result = lookup(run, strategy)
    counts = result["final_accounts"]
    if strategy:
        summary = f"전략 `{strategy}`의 Final 계좌 상태는 `{result['strategy']['account_state']}`입니다."
    elif counts is None:
        summary = "실행 상태를 확인했습니다. 저장된 Final 계좌 집계가 없습니다."
    else:
        summary = (f"Final 계좌 {counts['total']}개의 상태를 확인했습니다. "
                   f"완료 {counts['COMPLETE']}개, 미완료 {counts['INCOMPLETE']}개, "
                   f"오류 {counts['ERROR']}개, 상태 미기록 {counts['UNKNOWN']}개입니다.")
    sources = [str(run / result["state_source"])] if result["state_source"] else []
    if result["final_source"]:
        sources.append(result["final_source"])
    manifest = result.get("strategy", {}).get("input_evidence", {}).get("source")
    if manifest:
        sources.append(manifest)
    evidence = "\n".join(f"- `{Path(source).relative_to(ROOT)}`" for source in sources)
    if result["updated_at"]:
        evidence += f"\n- 실행 상태 기록 시각 · `{result['updated_at']}`"
    details = display(result).replace(str(ROOT) + "/", "").replace(str(REPO) + "/", "")
    findings = "\n".join(f"- {line}" for line in details.splitlines() if line)
    symptom, cause, followup = "조회 중 확인된 문제 없음", "해당 없음", "추가 확인 요청 없음"
    detail = result.get("strategy") or {}
    if detail and detail["account_state"] != "COMPLETE":
        symptom = f"대상 전략의 Final 계좌 상태 · {detail['account_state']}"
        reasons = detail.get("errors") or detail.get("incomplete_reasons")
        cause = f"원본에 기록된 사유 · {reasons}" if reasons else "원본에서 원인 미확인"
        followup = "조회 결과의 전략별 저장 장부와 입력 기록 확인"
    elif counts is None or (not detail and counts["COMPLETE"] < counts["total"]):
        symptom = "Final 계좌 집계 없음" if counts is None else "완료 상태가 아닌 Final 계좌가 있음"
        cause = "실험 전체 집계에서 개별 사유 미확인"
        followup = "실행 상태를 확인하고 필요한 전략의 Final 기록을 개별 조회"
    return summary, findings, evidence, (symptom, cause, followup)


def render(run_id, strategy):
    """저장된 실행의 결과를 텍스트로 조회한다."""
    return lookup_report(run_id, strategy)[1]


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
        claim = f"<!-- arte-claim:{event_id} -->"
        by_worker = {c["body"].partition("\n")[0]: c for c in comments
                     if c["author"] and c["author"]["login"] == login}
        existing = by_worker.get(marker)
        if existing:
            # GitHub에 이미 올라간 일지를 그대로 복원한다. 이전 결과를 다시 조회하지 않는다.
            with db:
                db.execute("INSERT OR REPLACE INTO replies VALUES (?,?,?,?,?,?,?)",
                           (event_id, author, request_id, run, strategy, existing["body"], existing["url"]))
            continue
        scope = f"전략 `{strategy}`" if strategy else "실험 전체"
        origin = f"[요청 원문]({event['url']})"
        claim_url = by_worker[claim]["url"] if claim in by_worker else None
        if not claim_url:
            if event is issue:
                gh(f"{API}/issues/{number}/labels", payload={"labels": ["arte-inbox"]})
            claim_url = post(number, f"{claim}\n### ARTE 서버 인수\n\n"
                             f"- 요청자 · `{author}` ({origin})\n"
                             f"- 접수 시각 · {event['createdAt']}\n"
                             f"- 조회 범위 · `{run}` / {scope}\n"
                             f"- 담당 · ARTE 서버 (`{login}`)\n"
                             "- 작업 · 저장된 실행 상태와 Final 기록 조회")
        if row is None:
            started = datetime.now(timezone.utc)
            previous = None
            symptom = cause = "해당 없음"
            followup = "추가 확인 요청 없음"
            evidence = ""
            tools = "`gh api`, SQLite"
            libraries = "Python 표준 라이브러리 sqlite3, subprocess, datetime"
            if request_id:
                previous = db.execute("SELECT event, run, strategy, url FROM replies WHERE actor=? AND request_id=? ORDER BY rowid LIMIT 1",
                                      (author, request_id)).fetchone()
            if previous:
                if (run, strategy) != (previous[1], previous[2]):
                    outcome = "접수 충돌 · 같은 요청 ID에 다른 조회 조건이 들어왔습니다."
                    summary = "요청 ID가 앞선 요청과 겹쳐 새 조회를 실행하지 않았습니다."
                    symptom = "동일한 요청 ID에 서로 다른 조회 범위가 제출됨"
                    cause = "기존 요청의 실행 또는 전략 ID와 다름"
                    action = "기존 접수 조건과 대조하고 추가 조회를 중단함"
                    followup = "조건을 변경하려면 새 요청 ID로 제출"
                    details = summary
                elif previous[3]:
                    outcome = "이미 회신한 요청입니다."
                    summary = "같은 요청 ID와 조회 범위를 확인해 기존 회신을 연결했습니다."
                    action = "기존 요청의 작성자·요청 ID·조회 조건을 대조함"
                    details = summary
                    evidence = f"- [기존 회신]({previous[3]})"
                else:
                    raise RuntimeError("원래 요청의 회신 게시 대기 중")
            else:
                try:
                    tools += ", ARTE 결과 조회"
                    summary, details, evidence, observations = lookup_report(run, strategy)
                    libraries += ", framework.evaluation.results"
                    symptom, cause, followup = observations
                    action = "대상 실행에서 저장된 상태와 Final 기록 유무를 확인하고 조회 결과를 정리함"
                    outcome = "조회 완료"
                except (ValueError, KeyError, OSError) as error:
                    outcome = "조회 실패"
                    summary = str(error).replace(str(ROOT), "Experiments")
                    symptom = f"{scope}의 결과를 반환하지 못함"
                    cause = f"조회 함수가 보고한 오류 · {summary}"
                    action = "오류를 기록하고 조회를 종료함"
                    followup = "실행 ID, 전략 ID와 해당 실행의 저장 기록을 확인한 뒤 후속 댓글로 재요청"
                    details = "결과 미생성"
            ended = datetime.now(timezone.utc)
            labels = [label["name"] for label in issue["labels"]["nodes"]
                      if label["name"] not in {"arte-inbox", "arte-journal"}]
            code = f"https://github.com/{REPOSITORY}/blob/main/framework"
            refs = [f"- [인수 기록]({claim_url})", f"- [서버 Agent 코드]({code}/workspace/worker.py)"]
            if previous is None:
                refs.append(f"- [결과 조회 코드]({code}/evaluation/results.py)")
            if evidence:
                refs.append(evidence)
            command_text = event["body"].splitlines()[0].strip()
            report = TEMPLATE.substitute(
                date=ended.date(), task=task_name(issue, event, command),
                origin=event["url"], tags=", ".join(["결과 조회", *labels]),
                actors=f"`{author}` / ARTE 서버 (`{login}`)", summary=summary[:1000],
                category=f"저장 실험 조회 / {scope}",
                progress=f"{started:%Y-%m-%d %H:%M:%S} → {ended:%Y-%m-%d %H:%M:%S} UTC · {action}",
                output="\n\n" + details[:24000], references="\n".join(refs),
                symptom=symptom, cause=cause[:1500], action=action, followup=followup,
                tools=tools, skills="미사용", agents="서버 worker 1개가 인수·처리·회신. LLM 호출 없음",
                prompt=f"LLM 프롬프트 미사용. 요청 명령 · `{command_text}`",
                decision=action,
                mcp="미사용", libraries=libraries,
                gap="이번 조회에서 평가하지 않음", improvement="이번 조회에서 평가하지 않음",
                trace=f"{origin} → {action} → {outcome} · {summary[:1000]} → {followup}",
            )
            body = f"{marker}\n### ARTE 서버 회신\n\n{outcome}\n\n{report}"
            with db:
                db.execute("INSERT INTO replies VALUES (?,?,?,?,?,?,NULL)",
                           (event_id, author, request_id, run, strategy, body))
        else:
            body = row[0]
        url = post(number, body)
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
        if "arte-inbox" in labels and parse(issue):
            gh("-X", "DELETE", path + "/arte-inbox")


def main():
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (STATE / "worker.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        with sqlite3.connect(STATE / "worker.sqlite") as db:
            create_index(db)
            db.execute("CREATE TABLE IF NOT EXISTS replies (event TEXT PRIMARY KEY, actor TEXT, request_id TEXT, run TEXT, strategy TEXT, body TEXT, url TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS cursor (id INTEGER PRIMARY KEY, stamp TEXT)")
            row = db.execute("SELECT stamp FROM cursor WHERE id=1").fetchone()
            since = row[0] if row else None
            # 조회 중 우리 댓글이 Issue 정렬 순서를 바꾸기 전에 페이지를 모두 수집한다.
            scan_start = datetime.now(timezone.utc)
            indexed = db.execute("SELECT 1 FROM cursor WHERE id=3").fetchone()
            issues = list(connection(ISSUES, ["issues"], since=since if indexed else None))
            login = gh("user")["login"] if issues else None
            failed = False
            for issue in issues:
                try:
                    comments = list(connection(COMMENTS, ["issue", "comments"], number=issue["number"]))
                    index_thread(db, issue, comments, login, COMMAND)
                    if indexed or not since or datetime.fromisoformat(issue["updatedAt"].replace("Z", "+00:00")) >= datetime.fromisoformat(since):
                        process(db, issue, comments, login)
                except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
                    print(f"#{issue['number']} 재시도 대기: {error}", file=sys.stderr)
                    failed = True
            from .improvements import poll
            poll(db, gh, REPOSITORY, connection, post, STATE)
            if failed:
                raise SystemExit(1)
            overlap = (scan_start - timedelta(minutes=2)).isoformat()
            with db:
                db.executemany("INSERT OR REPLACE INTO cursor VALUES (?,?)", [(1, overlap), (2, overlap), (3, overlap)])


if __name__ == "__main__":
    main()
