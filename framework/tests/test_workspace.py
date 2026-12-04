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
