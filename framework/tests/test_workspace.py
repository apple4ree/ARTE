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
    items = [request(1, body="/arte result run"), request(2, "reader"), request(3), request(4)]
    posted, generated, labels = [], [], {3:["arte-inbox"], 4:["arte-inbox"]}
    def api(*args, payload=None):
        path = args[-1]
        if path == "user":
            return {"login":"worker"}
        if path.endswith("/permission"):
            return {"permission":"read" if "/reader/" in path else "write"}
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
        return dict(sha="abc",summary="도움말 추가",files=["README.md"],tests=["framework/tests/test_workspace.py"])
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
    tick()
    assert generated == [3,4]


def test_improvement_paths():
    from framework.workspace.improvements import editable
    assert editable("framework/workspace/pages/mail.html")
    for name in ("framework/../oops.py", "/tmp/test.py", ".github/workflows/run.yml",
                 "framework/.git/config.py", "framework/work.py\n"):
        assert not editable(name)
