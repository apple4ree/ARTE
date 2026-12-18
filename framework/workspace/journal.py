"""GitHub 요청과 작업 일지의 관계를 로컬 SQLite에 색인한다."""
from collections import Counter
from math import log1p
from pathlib import Path
import json
import re
from subprocess import CalledProcessError
from string import Template
from urllib.parse import quote

TEMPLATE = Template((Path(__file__).parent / "pages/journal-template.md").read_text(encoding="utf-8"))
MANUAL_LINK = re.compile(r"^<!-- arte-request:([^\s>]+) -->$", re.MULTILINE)
RESULT = re.compile(r"^<!-- arte-result:([^\s>]+) -->\n")
ANALYSIS_FIELDS = ("요청 요지", "요청 배경", "원문 근거", "완료 조건", "확인할 점")

HISTORY = """query($owner:String!,$repo:String!,$number:Int!,$before:String){
 repository(owner:$owner,name:$repo){issue(number:$number){comments(last:50,before:$before){
 pageInfo{hasPreviousPage startCursor} nodes{url body author{login} editor{login} lastEditedAt}}}}}"""


def manual_journal(body):
    return body.startswith("### 작업 일지\n") or (
        MANUAL_LINK.match(body) is not None and
        body.partition("\n")[2].lstrip().startswith("#### 1. 기본정보\n"))


def predecessor_numbers(body, repo):
    text = body.replace("\r\n", "\n")
    sections = re.findall(r"^### 선행 Issue[ \t]*\n(.*?)(?=^#{1,6} |\Z)", text, re.M | re.S)
    sections.extend(re.findall(r"^선행 Issue[ \t]*[:：][ \t]*(.*)$", text, re.M))
    repository = re.escape(repo)
    ref = rf"(?<![\w/#-])(?:https://github\.com/{repository}/issues/|(?:{repository})?#)([1-9]\d{{0,8}})\b"
    return [int(v) for v in re.findall(ref, "\n".join(sections), re.I)]


def journal_excerpt(body, url):
    def field(label):
        match = re.search(r"^- " + label + r" · (.+)$", body, re.M)
        return match[1].strip()[:450] if match else ""

    _, heading, trace = body.partition("#### 5. 추적 요약\n")
    # 과거 서버 회신에는 다섯 항목이나 판단 문장이 없을 수 있다.
    summary = trace.strip() if heading else field("요약") or body.partition("\n")[2].strip()
    entry = {"일지 원문": url, "추적 요약": summary[:800]}
    for key in (*ANALYSIS_FIELDS, "판단과 근거", "결과물", "확인 필요사항"):
        value = field(key)
        if value:
            entry[key] = value
    refs = body.partition("\n참고 자료 및 링크\n")[2].partition("\n#### ")[0]
    links = re.findall(r"\[[^\]\n]+\]\(https?://[^\s)]+\)", refs)
    if links:
        entry["근거 링크"] = list(dict.fromkeys(links))[:8]
    return entry


def search_terms(text):
    text = re.sub(r"https?://[^\s)]+", " ", text.lower())
    terms = re.findall(r"[a-z][a-z0-9_.-]*|[가-힣]{2,}", text)
    stop = {"작업", "요청", "이슈", "기록", "사용", "확인", "개선", "필요", "부분",
            "해주세요", "해줘", "원하는", "동작", "선행", "issue", "arte", "github"}
    words = {re.sub(r"(?<=[가-힣])(?:에서|으로|에는|을|를|와|과|에|이|가|은|는)$", "", w)
             if len(w) > 2 else w for w in terms}
    return {w for w in words if len(w) > 1 and w not in stop}


def related_journals(db, number, text):
    """요청과 겹치는 희소 단어가 많은 일지 세 건의 Issue 번호·댓글 URL을 찾는다."""
    wanted = search_terms(text)
    if not wanted:
        return {}
    docs = [(n, url, set(words.split())) for n, url, words in db.execute(
        "SELECT issue,url,terms FROM journal_search WHERE issue!=? ORDER BY rowid DESC", (number,))]
    frequency = Counter(w for _, _, terms in docs for w in terms & wanted)
    scored = [(sum(log1p(len(docs) / frequency[w]) for w in terms & wanted), n, url)
              for n, url, terms in docs if terms & wanted]
    selected = {}
    for score, n, url in sorted(scored, key=lambda item: -item[0]):
        selected.setdefault(n, url)
        if len(selected) == 3:
            break
    return selected


def prior_journals(gh, repo, number, body, actor, discovered=None):
    owner, name = repo.split("/")
    numbers = [number, *predecessor_numbers(body, repo)]
    page = 1
    while True:
        deps = gh(f"repos/{repo}/issues/{number}/dependencies/blocked_by?per_page=100&page={page}")
        numbers.extend(d["number"] for d in deps
                       if d["repository_url"].lower() == f"https://api.github.com/repos/{repo}".lower())
        if len(deps) < 100:
            break
        page += 1
    discovered = {n: url for n, url in (discovered or {}).items() if n not in numbers}
    history = []
    writers = {actor: True}
    for n in dict.fromkeys([*numbers, *discovered]):
        before = None
        entries = []
        limit = 1 if n in discovered else 3
        while len(entries) < limit:
            try:
                response = gh("graphql", payload={"query": HISTORY, "variables": {
                    "owner": owner, "repo": name, "number": n, "before": before}})
            except CalledProcessError as exc:
                try:
                    errors = json.loads(exc.output or "{}").get("errors", [])
                except ValueError:
                    errors = []
                if n != number and errors and all(e.get("type") == "NOT_FOUND" and
                                                  e.get("path") == ["repository", "issue"] for e in errors):
                    break
                raise
            issue = response["data"]["repository"]["issue"]
            if not issue:
                break
            comments = issue["comments"]
            for comment in reversed(comments["nodes"]):
                text = (comment["body"] or "").replace("\r\n", "\n").strip()
                if n in discovered and comment["url"] != discovered[n]:
                    continue
                author = (comment["author"] or {}).get("login")
                if not author or not (manual_journal(text) or
                                      (author == actor and RESULT.match(text))):
                    continue
                users = {author}
                if comment["lastEditedAt"]:
                    users.add((comment["editor"] or {}).get("login"))
                if None in users:
                    continue
                for user in users - writers.keys():
                    permission = gh(f"repos/{repo}/collaborators/{quote(user, safe='')}/permission")
                    writers[user] = permission["permission"] in {"admin", "maintain", "write"}
                if all(writers[user] for user in users):
                    entries.append(journal_excerpt(text, comment["url"]))
                    if n in discovered:
                        entries[-1]["연결 방식"] = "관련 일지 자동 검색"
                    if len(entries) == limit:
                        break
            if not comments["pageInfo"]["hasPreviousPage"]:
                break
            before = comments["pageInfo"]["startCursor"]
        if entries:
            history.extend(reversed(entries))
        elif n != number and n not in discovered:
            history.append({"선행 Issue": f"https://github.com/{repo}/issues/{n}",
                            "상태": "읽을 수 있는 작업 일지가 없음"})
    return history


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
    db.execute("""CREATE TABLE IF NOT EXISTS journal_search (
        event TEXT PRIMARY KEY REFERENCES work_journals(event) ON DELETE CASCADE,
        issue INTEGER NOT NULL, url TEXT NOT NULL, terms TEXT NOT NULL)""")
    db.execute("CREATE INDEX IF NOT EXISTS work_requests_issue ON work_requests(issue_number)")
    db.execute("CREATE INDEX IF NOT EXISTS work_journals_request ON work_journals(request_event)")


def index_thread(db, issue, comments, login, command_pattern):
    """원문을 복제하지 않고 Issue 한 건의 현재 연결만 원자적으로 교체한다."""
    root = issue["id"]
    labeled = any(label["name"] in {"arte-inbox", "arte-journal", "arte-backtest"} for label in issue["labels"]["nodes"])
    requests = {}
    journals = []
    search = []
    latest = None
    for event in (issue, *comments):
        body = (event["body"] or "").replace("\r\n", "\n").strip()
        match = command_pattern.fullmatch(body)
        target = None
        if match or (event is issue and labeled):
            latest = event["id"]
            requests[latest] = (latest, issue["number"], task_name(issue, event, match.groups() if match else None), event["url"])
        elif manual_journal(body):
            link = MANUAL_LINK.search(body)
            target = link[1] if link else root if root in requests else latest
        elif (result := RESULT.match(body)) and (event["author"] or {}).get("login") == login:
            target = result[1]
        if target in requests:
            journals.append((event["id"], target, event["url"]))
            excerpt = journal_excerpt(body, event["url"])
            text = " ".join([issue["title"], *(excerpt.get(k, "") for k in
                            ("요청 요지", "요청 배경", "추적 요약", "판단과 근거", "결과물"))])
            search.append((event["id"], issue["number"], event["url"], " ".join(sorted(search_terms(text)))))
    with db:
        db.execute("DELETE FROM work_requests WHERE issue_number=?", (issue["number"],))
        db.executemany("INSERT INTO work_requests VALUES (?,?,?,?)", requests.values())
        db.executemany("INSERT INTO work_journals VALUES (?,?,?)", journals)
        db.executemany("INSERT INTO journal_search VALUES (?,?,?,?)", search)
