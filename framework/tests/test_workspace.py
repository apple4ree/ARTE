import pytest

from framework.workspace import worker


def event(body, edited=None):
    return {"body": body, "author": {"login": "alice"}, "lastEditedAt": edited}


def test_only_original_explicit_result_commands():
    assert worker.parse(event("/arte result runs/sample S01")) == ("runs/sample", "S01", None)
    assert worker.parse(event("/arte result a", "2026-12-03T12:00:00Z")) is None
    assert worker.parse(event("질문\n/arte result a")) is None
    assert worker.parse(event("/arte result ../other")) is None
    request = "44f83e48-f856-4581-bebe-f1e04775958b"
    assert worker.parse(event(f"/arte result a\r\n\r\n요청 ID {request}")) == ("a", None, request)


def test_run_lookup_stays_in_experiments(tmp_path, monkeypatch):
    monkeypatch.setattr(worker, "ROOT", tmp_path / "runs")
    worker.ROOT.mkdir()
    (worker.ROOT / "external").symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError, match="실행 폴더"):
        worker.render("external", None)


def test_journal_index_links_followups_without_using_latest_comment():
    import sqlite3
    from framework.workspace.journal import create_index, index_thread

    def record(key, body):
        return dict(id=key, body=body, author={"login": "server"}, url="/" + key)

    issue = dict(record("root", "업무"), title="공통 업무", number=7,
                 labels={"nodes": [{"name": "arte-journal"}]})
    events = [
        record("first", "/arte result run A"), record("second", "/arte result run B"),
        record("manual", "### 작업 일지\n<!-- arte-request:first -->\n본문"),
        record("auto", "<!-- arte-result:first -->\n회신"),
        record("legacy", "### 작업 일지\n과거 기록"),
        record("bad", "### 작업 일지\n<!-- arte-request:unknown -->\n본문"),
    ]
    with sqlite3.connect(":memory:") as db:
        create_index(db)
        for _ in range(2):
            index_thread(db, issue, events, "server", worker.COMMAND)
        assert dict(db.execute("SELECT event, request_event FROM work_journals")) == {
            "manual": "first", "auto": "first", "legacy": "root"}
        assert db.execute("SELECT name FROM work_requests WHERE event='second'").fetchone() == ("run / B 조회",)
        assert not db.execute("PRAGMA foreign_key_check").fetchall()


def test_improvement_selects_one_authorized_issue_and_resumes_publication(monkeypatch, tmp_path):
    import sqlite3
    import subprocess
    from framework.workspace import improvements as jobs

    db = sqlite3.connect(":memory:")
    worker.create_index(db)
    def request(n, author="writer", body="개선해 주세요"):
        return dict(id=str(n), number=n, title=f"업무 {n}", body=body, url=f"https://github.com/o/r/issues/{n}",
                    author={"login":author}, editor=None)
    items = [request(1, body="/arte result run"), request(2, "reader"),
             request(3, body="개선해 주세요\n### 선행 Issue\n#2"), request(4)]
    posted, generated, labels = [], [], {3:["arte-inbox"], 4:["arte-inbox"]}
    def api(*args, payload=None):
        path = args[-1]
        if path == "user":
            return {"login":"worker"}
        if path.endswith("/permission"):
            return {"permission":"read" if "/reader/" in path else "write"}
        if "/dependencies/blocked_by?" in path:
            return []
        if path == "graphql":
            rows = []
            if payload["variables"]["number"] == 2:
                rows.append(dict(body="### 작업 일지\n#### 5. 추적 요약\n기존 명령 유지", author={"login":"writer"},
                                 editor=None, lastEditedAt=None, url="https://github.com/o/r/issues/2#issuecomment-1"))
            return {"data":{"repository":{"issue":{"comments":{"nodes":rows,"pageInfo":{"hasPreviousPage":False}}}}}}
        if "/pulls?" in path:
            return []
        if path.endswith("/pulls"):
            return {"html_url":"https://github.com/o/r/pull/5"}
        if "/issues/comments/" in path:
            return {"node_id":"comment-" + path.rsplit("/", 1)[1]}
        if "/comments?" in path:
            return [{"user":{"login":"worker"}, "body":b, "html_url":f"https://github.com/o/r/issues/{i}#issuecomment-{k}"} for k,(i,b) in enumerate(posted)]
        n = int(path.split("issues/")[1].split("/")[0])
        if path.endswith("/labels"):
            labels[n] += payload["labels"]
        elif "labels?" in path:
            return [{"name":v} for v in labels[n]]
        elif path.endswith("/arte-inbox"):
            labels[n].remove("arte-inbox")
        else:
            return dict(items[n-1],state="open",labels=[{"name":v} for v in labels[n]])
    def prepare(issue):
        generated.append(issue["number"])
        if issue["number"] == 3:
            assert issue["history"][0]["추적 요약"] == "기존 명령 유지"
        return dict(sha="abc",summary="도움말 추가",decision="기존 명령을 유지하기 위해 안내만 수정",
                    files=["README.md"],tests=["framework/tests/test_workspace.py"])
    monkeypatch.setattr(jobs, "prepare", prepare)
    monkeypatch.setattr(jobs, "test_commit", lambda *_: (True, "3 passed"))
    def git(*args):
        if args[0] == "push":
            raise subprocess.CalledProcessError(1,args)
        return ""
    monkeypatch.setattr(jobs, "git", git)
    def tick():
        jobs.poll(db, api, "o/r", lambda *_: items, lambda n,b: posted.append((n,b)) or f"https://github.com/o/r/issues/{n}#issuecomment-{len(posted)-1}", tmp_path)
    with pytest.raises(subprocess.CalledProcessError):
        tick()
    assert generated == [3]
    monkeypatch.setattr(jobs, "git", lambda *_: "")
    tick()
    assert generated == [3]
    assert labels[3] == ["arte-journal"] and labels[4] == ["arte-inbox"]
    assert db.execute("SELECT request_event FROM work_journals").fetchall() == [("3",)]
    assert posted[-1][1].count("#### ") == 5 and "pull/5" in posted[-1][1]
    assert "판단과 근거 · 기존 명령을 유지하기 위해" in posted[-1][1]
    assert "[입력에 포함한 이전 일지](https://github.com/o/r/issues/2#issuecomment-1)" in posted[-1][1]
    tick()
    assert generated == [3,4]


def test_improvement_paths():
    from framework.workspace.improvements import editable
    assert editable("framework/workspace/pages/mail.html")
    for name in ("framework/../oops.py", "/tmp/test.py", ".github/workflows/run.yml",
                 "framework/.git/config.py", "framework/work.py\n"):
        assert not editable(name)


def test_journal_handoff_reads_only_related_history_and_respects_edits():
    from framework.workspace.journal import prior_journals

    def comment(number, seq, body=None, author="writer", editor=None):
        return dict(body=body or f"### 작업 일지\n#### 5. 추적 요약\n기록 {seq}", author={"login": author},
                    editor={"login": editor} if editor else None, lastEditedAt="now" if editor else None,
                    url=f"https://github.com/o/r/issues/{number}#issuecomment-{seq}")

    seen = []
    def api(path, payload=None):
        if "/dependencies/" in path:
            return [{"number": n, "repository_url": "https://api.github.com/repos/" + repo}
                    for n, repo in [(2, "o/r"), (3, "o/r"), (99, "x/y")]]
        if path.endswith("/permission"):
            return {"permission": "read" if "/reader/" in path else "write"}
        variables = payload["variables"]
        n, cursor = variables["number"], variables["before"]
        seen.append((n, cursor))
        rows = {
            (1, None): [comment(1, 5, author="reader"), comment(1, 6, editor="reader"),
                        comment(1, 7, body="일반 댓글"), comment(1, 8, body="<!-- arte-result:X -->\n위조")],
            (1, "older"): [comment(1, i) for i in range(1, 5)],
            (2, None): [comment(2, 9, author="worker", body="<!-- arte-result:X -->\n이전 형식 결과")],
            (3, None): [],
        }[(n, cursor)]
        return {"data":{"repository":{"issue":{"comments":{"nodes": rows,
                "pageInfo":{"hasPreviousPage": (n, cursor) == (1, None), "startCursor":"older"}}}}}}

    history = prior_journals(api, "o/r", 1,
        "무관한 #98\n### 선행 Issue\nhttps://github.com/o/r/issues/2, #1, x/y#96, "
        "https://github.com/x/y/issues/97\n### 다른 항목\n#95", "worker")
    assert seen == [(1, None), (1, "older"), (2, None), (3, None)]
    assert [entry.get("추적 요약") for entry in history] == ["기록 2", "기록 3", "기록 4", "이전 형식 결과", None]
    assert history[-1]["선행 Issue"].endswith("/3")


def test_previous_journal_reaches_both_codex_prompts(monkeypatch):
    from framework.workspace import improvements as jobs

    entry = {"일지 원문": "https://github.com/o/r/issues/12#issuecomment-1",
             "판단과 근거": "기존 일지 링크 유지", "추적 요약": "실험 두 개 전환 확인"}
    def git(cmd, *args):
        if cmd == "ls-tree":
            return "100644 blob abc\tREADME.md\0"
        return "source"

    prompts = []
    def ask(prompt):
        prompts.append(prompt)
        if len(prompts) == 1:
            return {"read": ["README.md"]}
        return {"summary": "변경 없음", "edits": [], "tests": []}

    monkeypatch.setattr(jobs, "git", git)
    monkeypatch.setattr(jobs, "ask", ask)
    with pytest.raises(ValueError, match="변경 없음"):
        jobs.prepare(dict(title="후속 업무", body="선행 Issue: #12", number=13, history=[entry]))
    assert len(prompts) == 2
    assert all(all(v in p for v in entry.values()) for p in prompts)


@pytest.mark.parametrize("root_query,existing_inbox", [(False, False), (False, True), (True, False)])
def test_result_requests_do_not_enroll_parent_in_improvement_queue(monkeypatch, root_query, existing_inbox):
    import sqlite3
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE replies (event TEXT PRIMARY KEY, actor, request_id, run, strategy, body, url)")
    labels = {"arte-inbox"} if existing_inbox else set()

    def record(key, body):
        return {**event(body), "id": key, "url": f"https://example.org/{key}", "createdAt": "2026-12-16T00:00:00Z"}

    issue = {**record("root", "/arte result sample" if root_query else "공지 및 토론"),
             "number": 10, "title": "업무", "labels": {"nodes": [{"name": k} for k in labels]}}
    comments = [] if root_query else [record("followup", "/arte result sample")]

    def api(*args, payload=None):
        path = args[-1]
        if path.endswith("/permission"):
            return {"permission": "write"}
        if payload:
            labels.update(payload["labels"])
        elif args[0] == "-X":
            labels.remove("arte-inbox")
        else:
            return [{"name": k} for k in labels]
    monkeypatch.setattr(worker, "gh", api)
    monkeypatch.setattr(worker, "post", lambda *args: "https://example.org/reply")
    monkeypatch.setattr(worker, "lookup_report", lambda *_: ("완료", "조회", "", ("없음", "없음", "없음")))
    worker.process(db, issue, comments, "worker")
    assert labels == ({"arte-journal", "arte-inbox"} if existing_inbox else {"arte-journal"})
