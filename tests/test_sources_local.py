"""Tests for scripts/sources/local.py — LocalFileSource."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.sources import VideoRef
from scripts.sources.local import (
    LocalFileError,
    LocalFileSource,
    _local_video_id,
    _probe_duration_min,
)


def _make_file(tmp_path: Path, name: str = "Team Meeting.mp4") -> Path:
    p = tmp_path / name
    p.write_bytes(b"fake video bytes")
    return p


class TestLocalVideoId:
    def test_stable_for_same_path(self):
        p = Path("/abs/path/recording.mp4")
        assert _local_video_id(p) == _local_video_id(p)

    def test_prefixed_and_safe(self):
        vid = _local_video_id(Path("/abs/path/My Recording.mp4"))
        assert vid.startswith("local-")
        assert "/" not in vid and " " not in vid

    def test_differs_by_path(self):
        assert _local_video_id(Path("/a.mp4")) != _local_video_id(Path("/b.mp4"))


class TestProbeDuration:
    def test_parses_seconds_to_minutes(self, monkeypatch):
        def fake_run(cmd, **kw):
            class R:
                returncode = 0
                stdout = "120.5\n"

            return R()

        monkeypatch.setattr(subprocess, "run", fake_run)
        assert _probe_duration_min(Path("/x.mp4")) == pytest.approx(2.008, abs=0.01)

    def test_nonzero_return_defaults_zero(self, monkeypatch):
        def fake_run(cmd, **kw):
            class R:
                returncode = 1
                stdout = ""

            return R()

        monkeypatch.setattr(subprocess, "run", fake_run)
        assert _probe_duration_min(Path("/x.mp4")) == 0.0

    def test_ffprobe_missing_defaults_zero(self, monkeypatch):
        def fake_run(cmd, **kw):
            raise FileNotFoundError("ffprobe not installed")

        monkeypatch.setattr(subprocess, "run", fake_run)
        assert _probe_duration_min(Path("/x.mp4")) == 0.0

    def test_unparseable_output_defaults_zero(self, monkeypatch):
        def fake_run(cmd, **kw):
            class R:
                returncode = 0
                stdout = "N/A\n"

            return R()

        monkeypatch.setattr(subprocess, "run", fake_run)
        assert _probe_duration_min(Path("/x.mp4")) == 0.0


class TestLocalFileSource:
    def test_enumerate_returns_local_videoref(self, tmp_path, monkeypatch):
        monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: _Proc())
        f = _make_file(tmp_path)
        refs = LocalFileSource(f).enumerate()
        assert len(refs) == 1
        ref = refs[0]
        assert isinstance(ref, VideoRef)
        assert ref.source_kind == "local"
        assert ref.title == "Team Meeting"  # stem, extension stripped
        assert ref.video_id.startswith("local-")
        assert ref.url.startswith("file://")

    def test_missing_file_raises(self):
        with pytest.raises(LocalFileError, match="not found"):
            LocalFileSource("/no/such/file.mp4").enumerate()

    def test_expands_user_and_resolves(self, tmp_path, monkeypatch):
        monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: _Proc())
        f = _make_file(tmp_path, "clip.mov")
        ref = LocalFileSource(str(f)).enumerate()[0]
        # url round-trips to the real absolute path
        assert str(f.resolve()) in ref.url


class _Proc:
    returncode = 0
    stdout = "60.0\n"
