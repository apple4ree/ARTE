"""죽은 run 이 /dev/shm 에 남긴 준비 입력을 지우되, 살아 있는 것은 건드리지 않는다."""
import mmap, os, time
from pathlib import Path
import numpy as np
from framework import portfolio


def test_orphan_directory_is_released(tmp_path):
    d = tmp_path / "framework-inputs-dead"
    d.mkdir()
    (d / "20260101_A").write_bytes(b"x" * 4096)
    out = portfolio._release_orphan_inputs(str(tmp_path))
    assert out["released"] == 1 and out["released_bytes"] == 4096
    assert not d.exists()


def test_a_directory_open_by_this_process_is_kept(tmp_path):
    d = tmp_path / "framework-inputs-live"
    d.mkdir()
    path = d / "20260101_B"
    path.write_bytes(b"y" * (1024 * 1024))
    with open(path, "r+b") as handle:
        block = mmap.mmap(handle.fileno(), 0)          # memmap → /proc/self/maps 에 경로가 뜬다
        try:
            out = portfolio._release_orphan_inputs(str(tmp_path))
            assert out["released"] == 0, out
            assert d.exists()
        finally:
            block.close()


def test_nothing_to_do_is_cheap(tmp_path):
    out = portfolio._release_orphan_inputs(str(tmp_path))
    assert out == {"scanned": 0, "released": 0, "released_bytes": 0}


def test_unrelated_directories_are_not_touched(tmp_path):
    keep = tmp_path / "someone-elses-cache"
    keep.mkdir()
    (keep / "f").write_bytes(b"z")
    portfolio._release_orphan_inputs(str(tmp_path))
    assert keep.exists()
