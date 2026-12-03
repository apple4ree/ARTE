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
