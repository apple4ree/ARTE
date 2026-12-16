import json
from io import BytesIO

import pytest

from framework.workspace import system_review as review


def test_unavailable_database_does_not_skip_pages(monkeypatch, tmp_path):
    monkeypatch.setattr(review, "STATE", tmp_path)
    monkeypatch.setattr(review.subprocess, "check_output", lambda *a, **kw: "")
    def fetch(request, timeout):
        assert request.get_header("User-agent") == "ARTE-Workspace/1.0"
        data = b'{"runs":[]}' if request.full_url.endswith(".json") else b"unexpected"
        return BytesIO(data)
    monkeypatch.setattr(review, "urlopen", fetch)
    faults, _ = review.observations(tmp_path, review.datetime.now(review.timezone.utc))
    assert set(faults) == {"worker", "backtests", "요청함", "Pages 게시판"}
    assert not (tmp_path / "worker.sqlite").exists()


def test_rotation_changes_only_and_recovers(monkeypatch, tmp_path):
    monkeypatch.setattr(review, "STATE", tmp_path)
    monkeypatch.setattr(review, "COMPONENTS", ("a.py", "b.py"))
    monkeypatch.setattr(review, "observations", lambda *a: ({}, {}))
    files = {"sha:a.py": "a = 1", "sha:b.py": "b = 1", "sha:framework/workspace/README.md": "운영 규칙"}
    def git(cmd, **kw):
        return "sha" if cmd[-1] == "HEAD" else files[cmd[-1]]
    monkeypatch.setattr(review.subprocess, "check_output", git)
    calls, posts = [], []
    def inspect(path, lines, usage):
        assert usage == "운영 규칙"
        calls.append(path)
        if len(calls) == 1:
            raise ValueError("일시 실패")
        return {"line": 1, "symptom": "후보", "check": "재현 방법"}
    monkeypatch.setattr(review, "inspect_source", inspect)
    monkeypatch.setattr(review, "publish", lambda number, key, body: posts.append(key))
    with pytest.raises(ValueError):
        review.run(tmp_path, 16)
    for _ in range(4):
        review.run(tmp_path, 16)
    assert calls == ["a.py", "b.py", "a.py"]
    assert len(posts) == 3 and posts.count("health") == 1
    assert "review_error" not in json.loads((tmp_path / "system-review-16.json").read_text())


def test_source_anchor_must_match(monkeypatch):
    monkeypatch.setattr(review, "ask", lambda prompt: {"finding": {
        "line": 2, "source": "no such line", "symptom": "후보", "check": "확인"}})
    with pytest.raises(ValueError, match="근거 줄"):
        review.inspect_source("worker.py", {2: "actual code"}, "")


def test_off_by_one_anchor_requires_unique_exact_source(monkeypatch):
    monkeypatch.setattr(review, "ask", lambda prompt: {"finding": {
        "line": 5, "source": "observed()", "symptom": "후보", "check": "확인"}})
    assert review.inspect_source("worker.py", {4: "  observed()", 5: "other()"}, "")["line"] == 4
    with pytest.raises(review.UnsupportedFinding):
        review.inspect_source("worker.py", {4: "observed()", 6: "observed()"}, "")
