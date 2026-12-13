"""Tests for scripts/local_transcript.py — local file → Whisper pipeline."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import scripts.local_transcript as lt
from scripts.drive_transcript import DriveTranscriptError
from scripts.local_transcript import (
    LocalTranscriptError,
    _path_from_ref,
    fetch_local_transcript,
)
from scripts.sources import TranscriptSegment, VideoRef


def _local_ref(path: Path) -> VideoRef:
    return VideoRef(
        video_id="local-abc123",
        url=path.resolve().as_uri(),
        title=path.stem,
        channel="",
        channel_handle=None,
        published_date="unknown",
        duration_min=1.0,
        description="",
        source_kind="local",
    )


class TestPathFromRef:
    def test_file_uri_recovered(self, tmp_path):
        f = tmp_path / "a b.mp4"  # space exercises URI quoting
        f.write_bytes(b"x")
        assert _path_from_ref(_local_ref(f)) == f.resolve()

    def test_plain_path_passthrough(self):
        ref = VideoRef(
            video_id="local-x",
            url="/plain/path/clip.mp4",
            title="clip",
            channel="",
            channel_handle=None,
            published_date="unknown",
            duration_min=0.0,
            description="",
            source_kind="local",
        )
        assert _path_from_ref(ref) == Path("/plain/path/clip.mp4")


class TestFetchLocalTranscript:
    def test_happy_path_returns_segments(self, tmp_path, monkeypatch):
        f = tmp_path / "recording.mp4"
        f.write_bytes(b"fake")

        monkeypatch.setattr(lt, "_extract_audio", lambda src, dst: dst.write_bytes(b"audio"))

        mock_client = MagicMock()
        mock_client.transcribe.return_value = {
            "segments": [{"start": 0.0, "end": 3.0, "text": " hello"}]
        }
        monkeypatch.setattr(lt, "FuelixClient", lambda *a, **k: mock_client)

        segs = fetch_local_transcript(_local_ref(f))
        assert len(segs) == 1
        assert isinstance(segs[0], TranscriptSegment)
        assert segs[0].text == "hello"

    def test_missing_file_raises(self):
        ref = VideoRef(
            video_id="local-x",
            url="/no/such/file.mp4",
            title="x",
            channel="",
            channel_handle=None,
            published_date="unknown",
            duration_min=0.0,
            description="",
            source_kind="local",
        )
        with pytest.raises(LocalTranscriptError, match="not found"):
            fetch_local_transcript(ref)

    def test_no_yt_dlp_invoked(self, tmp_path, monkeypatch):
        """Local path must not shell out to yt-dlp — only ffmpeg + Whisper."""
        import subprocess

        f = tmp_path / "rec.mp4"
        f.write_bytes(b"fake")

        def _guard(cmd, *a, **k):
            raise AssertionError(f"unexpected subprocess call: {cmd}")

        monkeypatch.setattr(subprocess, "run", _guard)
        monkeypatch.setattr(lt, "_extract_audio", lambda src, dst: dst.write_bytes(b"audio"))
        mock_client = MagicMock()
        mock_client.transcribe.return_value = {"segments": []}
        monkeypatch.setattr(lt, "FuelixClient", lambda *a, **k: mock_client)

        assert fetch_local_transcript(_local_ref(f)) == []

    def test_zero_byte_audio_raises_no_audio_track_error(self, tmp_path, monkeypatch):
        """Local files hit the exact same shared `_extract_audio` helper as
        Drive files (imported, not duplicated), so a silent local recording
        must surface the same "no audio track" error rather than a generic
        ffmpeg/Whisper failure."""
        f = tmp_path / "silent.mp4"
        f.write_bytes(b"fake-video")

        def fake_run(cmd, *args, **kwargs):
            # cmd's last arg is the ffmpeg output path (see _extract_audio)
            Path(cmd[-1]).write_bytes(b"")  # ffmpeg "succeeded" but wrote nothing

            class R:
                returncode = 0
                stderr = ""

            return R()

        monkeypatch.setattr(subprocess, "run", fake_run)
        mock_client = MagicMock()
        monkeypatch.setattr(lt, "FuelixClient", lambda *a, **k: mock_client)

        with pytest.raises(DriveTranscriptError, match="no audio track"):
            fetch_local_transcript(_local_ref(f))
