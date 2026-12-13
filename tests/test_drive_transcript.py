"""Tests for scripts/drive_transcript.py — ffmpeg + Whisper pipeline."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.drive_transcript import (
    DriveTranscriptError,
    _download_drive_file,
    _extract_audio,
    _parse_whisper_segments,
    _verify_download_size,
    fetch_drive_transcript,
)
from scripts.sources import TranscriptSegment, VideoRef
from scripts.sources.drive import DriveApiError, DriveStat


def _drive_video_ref(**overrides) -> VideoRef:
    base = {
        "video_id": "1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs",
        "url": "https://drive.google.com/file/d/1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs/view",
        "title": "Team Meeting",
        "channel": "Sample Channel",
        "channel_handle": "sample@example.com",
        "published_date": "2024-01-15",
        "duration_min": 61.0,
        "description": "",
        "source_kind": "drive",
    }
    base.update(overrides)
    return VideoRef(**base)


# --------------------------------------------------------------------------
# _parse_whisper_segments
# --------------------------------------------------------------------------


class TestParseWhisperSegments:
    def test_converts_to_transcript_segments(self):
        whisper_resp = {
            "segments": [
                {"start": 0.0, "end": 5.23, "text": " Hello world."},
                {"start": 5.23, "end": 10.5, "text": " This is a test."},
            ]
        }
        segs = _parse_whisper_segments(whisper_resp)
        assert len(segs) == 2
        assert isinstance(segs[0], TranscriptSegment)
        assert segs[0].start == 0.0
        assert segs[0].duration == pytest.approx(5.23)
        assert segs[0].text == "Hello world."

    def test_duration_computed_from_end_minus_start(self):
        whisper_resp = {"segments": [{"start": 10.0, "end": 15.0, "text": "hi"}]}
        segs = _parse_whisper_segments(whisper_resp)
        assert segs[0].duration == pytest.approx(5.0)

    def test_empty_segments_returns_empty_list(self):
        assert _parse_whisper_segments({"segments": []}) == []

    def test_missing_segments_key_returns_empty(self):
        assert _parse_whisper_segments({}) == []

    def test_strips_leading_space_from_text(self):
        whisper_resp = {"segments": [{"start": 0.0, "end": 1.0, "text": "  hello  "}]}
        segs = _parse_whisper_segments(whisper_resp)
        assert segs[0].text == "hello"


# --------------------------------------------------------------------------
# _download_drive_file
# --------------------------------------------------------------------------


class TestDownloadDriveFile:
    def test_returns_downloaded_file_path(self, tmp_path, monkeypatch):
        """Successful yt-dlp run returns the path of the downloaded file."""

        def fake_run(cmd, **kw):
            # Simulate yt-dlp writing "video.mp4"
            (tmp_path / "video.mp4").write_bytes(b"fake")

            class R:
                returncode = 0
                stderr = ""

            return R()

        monkeypatch.setattr(subprocess, "run", fake_run)
        result = _download_drive_file("1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs", tmp_path)
        assert result == tmp_path / "video.mp4"

    def test_bare_id_passed_through_to_rclone(self, tmp_path, monkeypatch):
        """rclone `backend copyid` addresses the file by bare ID — unlike yt-dlp,
        it needs no drive.google.com URL."""
        cmds = []

        def fake_run(cmd, **kw):
            cmds.append(cmd)
            (tmp_path / "video.mp4").write_bytes(b"fake")

            class R:
                returncode = 0
                stderr = ""

            return R()

        monkeypatch.setattr(subprocess, "run", fake_run)
        _download_drive_file("myFileId", tmp_path)
        assert cmds[0][:3] == ["rclone", "backend", "copyid"]
        assert "myFileId" in cmds[0]

    def test_drive_url_reduced_to_file_id(self, tmp_path, monkeypatch):
        """A full Drive URL is accepted and reduced to its ID for rclone."""
        cmds = []

        def fake_run(cmd, **kw):
            cmds.append(cmd)
            (tmp_path / "video.mp4").write_bytes(b"fake")

            class R:
                returncode = 0
                stderr = ""

            return R()

        monkeypatch.setattr(subprocess, "run", fake_run)
        _download_drive_file("https://drive.google.com/file/d/myFileId/view", tmp_path)
        assert "myFileId" in cmds[0]
        assert not any("drive.google.com" in arg for arg in cmds[0])

    def test_remote_passed_to_download_cmd(self, tmp_path, monkeypatch):
        """--remote must select the rclone remote holding the file."""
        cmds = []

        def fake_run(cmd, **kw):
            cmds.append(cmd)
            (tmp_path / "video.mp4").write_bytes(b"fake")

            class R:
                returncode = 0
                stderr = ""

            return R()

        monkeypatch.setattr(subprocess, "run", fake_run)
        _download_drive_file("myFileId", tmp_path, remote="gdrive-ge")
        assert "gdrive-ge:" in cmds[0]

    def test_download_is_not_dry_run(self, tmp_path, monkeypatch):
        """Guard against reusing the metadata argv: a real download must transfer."""
        cmds = []

        def fake_run(cmd, **kw):
            cmds.append(cmd)
            (tmp_path / "video.mp4").write_bytes(b"fake")

            class R:
                returncode = 0
                stderr = ""

            return R()

        monkeypatch.setattr(subprocess, "run", fake_run)
        _download_drive_file("myFileId", tmp_path)
        assert "--dry-run" not in cmds[0]

    def test_nonzero_exit_raises_drive_transcript_error(self, tmp_path, monkeypatch):
        def fake_run(cmd, **kw):
            class R:
                returncode = 1
                stderr = "403 forbidden"

            return R()

        monkeypatch.setattr(subprocess, "run", fake_run)
        with pytest.raises(DriveTranscriptError, match="rclone failed"):
            _download_drive_file("myFileId", tmp_path)

    def test_timeout_raises_drive_transcript_error(self, tmp_path, monkeypatch):
        def fake_run(cmd, **kw):
            raise subprocess.TimeoutExpired(cmd, 600)

        monkeypatch.setattr(subprocess, "run", fake_run)
        with pytest.raises(DriveTranscriptError, match="timeout"):
            _download_drive_file("myFileId", tmp_path)

    def test_no_output_file_raises_drive_transcript_error(self, tmp_path, monkeypatch):
        """yt-dlp exits 0 but writes nothing → error."""

        def fake_run(cmd, **kw):
            class R:
                returncode = 0
                stderr = ""

            return R()

        monkeypatch.setattr(subprocess, "run", fake_run)
        with pytest.raises(DriveTranscriptError, match="no output file"):
            _download_drive_file("myFileId", tmp_path)


# _extract_audio
# --------------------------------------------------------------------------


class TestExtractAudio:
    def test_calls_ffmpeg_with_correct_args(self, tmp_path, monkeypatch):
        video = tmp_path / "video.mp4"
        audio = tmp_path / "audio.mp3"
        video.write_bytes(b"fake")

        runs = []

        def fake_run(cmd, *args, **kwargs):
            runs.append(cmd)
            audio.write_bytes(b"fake-audio")  # real ffmpeg always writes output on success

            class R:
                returncode = 0
                stderr = ""

            return R()

        monkeypatch.setattr(subprocess, "run", fake_run)
        _extract_audio(video, audio)

        assert runs[0][0] == "ffmpeg"
        assert str(video) in runs[0]
        assert str(audio) in runs[0]

    def test_raises_on_ffmpeg_failure(self, tmp_path, monkeypatch):
        video = tmp_path / "video.mp4"
        audio = tmp_path / "audio.mp3"
        video.write_bytes(b"fake")

        def fake_run(cmd, *args, **kwargs):
            class R:
                returncode = 1
                stderr = "codec error"

            return R()

        monkeypatch.setattr(subprocess, "run", fake_run)
        with pytest.raises(DriveTranscriptError, match="ffmpeg"):
            _extract_audio(video, audio)

    def test_raises_on_timeout(self, tmp_path, monkeypatch):
        video = tmp_path / "video.mp4"
        audio = tmp_path / "audio.mp3"
        video.write_bytes(b"fake")

        def fake_run(cmd, *args, **kwargs):
            raise subprocess.TimeoutExpired(cmd, 60)

        monkeypatch.setattr(subprocess, "run", fake_run)
        with pytest.raises(DriveTranscriptError, match="ffmpeg timeout"):
            _extract_audio(video, audio)

    def test_zero_byte_output_raises_no_audio_track_error(self, tmp_path, monkeypatch):
        """ffmpeg can exit 0 but write an empty MP3 — most realistically when the
        input has no audio stream at all (e.g. a silent screencast). Whisper would
        otherwise reject the empty file with a generic error that hides the cause."""
        video = tmp_path / "video.mp4"
        audio = tmp_path / "audio.mp3"
        video.write_bytes(b"fake")

        def fake_run(cmd, *args, **kwargs):
            audio.write_bytes(b"")  # ffmpeg "succeeded" but produced nothing

            class R:
                returncode = 0
                stderr = ""

            return R()

        monkeypatch.setattr(subprocess, "run", fake_run)
        with pytest.raises(DriveTranscriptError, match="no audio track"):
            _extract_audio(video, audio)

    def test_nonzero_byte_output_succeeds(self, tmp_path, monkeypatch):
        """A non-empty output file — the normal case — must not raise."""
        video = tmp_path / "video.mp4"
        audio = tmp_path / "audio.mp3"
        video.write_bytes(b"fake")

        def fake_run(cmd, *args, **kwargs):
            audio.write_bytes(b"fake-audio-bytes")

            class R:
                returncode = 0
                stderr = ""

            return R()

        monkeypatch.setattr(subprocess, "run", fake_run)
        _extract_audio(video, audio)  # must not raise
        assert audio.stat().st_size > 0


# --------------------------------------------------------------------------
# _verify_download_size
# --------------------------------------------------------------------------


class TestVerifyDownloadSize:
    def test_size_match_succeeds(self, tmp_path, monkeypatch):
        f = tmp_path / "video.mp4"
        f.write_bytes(b"1234567890")  # 10 bytes

        monkeypatch.setattr(
            "scripts.drive_transcript.drive_stat",
            lambda url_or_id, **kw: DriveStat(name="video.mp4", size_bytes=10),
        )
        _verify_download_size("myFileId", f)  # must not raise

    def test_size_mismatch_raises_with_both_numbers(self, tmp_path, monkeypatch):
        f = tmp_path / "video.mp4"
        f.write_bytes(b"12345")  # 5 bytes

        monkeypatch.setattr(
            "scripts.drive_transcript.drive_stat",
            lambda url_or_id, **kw: DriveStat(name="video.mp4", size_bytes=100),
        )
        with pytest.raises(DriveTranscriptError, match="downloaded 5 bytes, expected 100 bytes"):
            _verify_download_size("myFileId", f)

    def test_drive_stat_failure_skips_verification_instead_of_failing(self, tmp_path, monkeypatch):
        """A hiccup in the metadata probe must not break a working download."""
        f = tmp_path / "video.mp4"
        f.write_bytes(b"12345")

        def raise_stat(url_or_id, **kw):
            raise DriveApiError("rclone timeout fetching metadata")

        monkeypatch.setattr("scripts.drive_transcript.drive_stat", raise_stat)
        _verify_download_size("myFileId", f)  # must not raise — verification skipped

    def test_remote_forwarded_to_drive_stat(self, tmp_path, monkeypatch):
        f = tmp_path / "video.mp4"
        f.write_bytes(b"12345")
        seen_kwargs = {}

        def fake_stat(url_or_id, **kw):
            seen_kwargs.update(kw)
            return DriveStat(name="video.mp4", size_bytes=5)

        monkeypatch.setattr("scripts.drive_transcript.drive_stat", fake_stat)
        _verify_download_size("myFileId", f, remote="gdrive-ge")
        assert seen_kwargs["remote"] == "gdrive-ge"


# --------------------------------------------------------------------------
# fetch_drive_transcript
# --------------------------------------------------------------------------


class TestFetchDriveTranscript:
    _WHISPER_RESPONSE = {
        "segments": [
            {"start": 0.0, "end": 5.0, "text": " Hello"},
            {"start": 5.0, "end": 10.0, "text": " World"},
        ]
    }

    def _make_service_with_download(self, tmp_path: Path) -> MagicMock:
        """Build a Drive service mock that writes a fake video file on download."""
        service = MagicMock()

        def fake_execute():
            # MediaIoBaseDownload side-effect: write fake bytes to the file handle
            return b"fake-video-content"

        # MediaIoBaseDownload is constructed with (fh, request); we patch it globally
        return service

    def test_happy_path_returns_segments(self, tmp_path, monkeypatch):
        video_ref = _drive_video_ref()

        # Patch _download_drive_file to write a fake file into dest_dir
        def fake_download(url_or_id, dest_dir, **kwargs):
            p = dest_dir / "video.mp4"
            p.write_bytes(b"fake-video")
            return p

        # Patch _extract_audio to create a fake mp3
        def fake_extract(src, dst):
            dst.write_bytes(b"fake-audio")

        # Patch FuelixClient.transcribe to return whisper response
        mock_client = MagicMock()
        mock_client.transcribe.return_value = self._WHISPER_RESPONSE

        monkeypatch.setattr("scripts.drive_transcript._download_drive_file", fake_download)
        monkeypatch.setattr("scripts.drive_transcript._extract_audio", fake_extract)
        monkeypatch.setattr(
            "scripts.drive_transcript.drive_stat",
            lambda url_or_id, **kw: DriveStat(name="video.mp4", size_bytes=len(b"fake-video")),
        )
        monkeypatch.setattr(
            "scripts.drive_transcript.FuelixClient",
            lambda **kw: mock_client,
        )

        segs = fetch_drive_transcript(video_ref, api_key="test-key")

        assert len(segs) == 2
        assert isinstance(segs[0], TranscriptSegment)
        assert segs[0].text == "Hello"

    def test_temp_files_cleaned_up_on_success(self, tmp_path, monkeypatch):
        """Verify temp directory is removed after successful run."""
        created_dirs: list[Path] = []

        original_mkdtemp = __import__("tempfile").mkdtemp

        def tracking_mkdtemp(**kw):
            d = original_mkdtemp(**kw)
            created_dirs.append(Path(d))
            return d

        monkeypatch.setattr("tempfile.mkdtemp", tracking_mkdtemp)

        def fake_download(url_or_id, dest_dir, **kwargs):
            p = dest_dir / "video.mp4"
            p.write_bytes(b"fake-video")
            return p

        def fake_extract(src, dst):
            dst.write_bytes(b"fake-audio")

        mock_client = MagicMock()
        mock_client.transcribe.return_value = self._WHISPER_RESPONSE

        monkeypatch.setattr("scripts.drive_transcript._download_drive_file", fake_download)
        monkeypatch.setattr("scripts.drive_transcript._extract_audio", fake_extract)
        monkeypatch.setattr(
            "scripts.drive_transcript.drive_stat",
            lambda url_or_id, **kw: DriveStat(name="video.mp4", size_bytes=len(b"fake-video")),
        )
        monkeypatch.setattr("scripts.drive_transcript.FuelixClient", lambda **kw: mock_client)

        fetch_drive_transcript(_drive_video_ref(), api_key="test-key")

        for d in created_dirs:
            assert not d.exists(), f"temp dir not cleaned up: {d}"

    def test_download_failure_raises_drive_transcript_error(self, tmp_path, monkeypatch):
        def fake_download(url_or_id, dest_dir, **kwargs):
            raise RuntimeError("download failed")

        monkeypatch.setattr("scripts.drive_transcript._download_drive_file", fake_download)

        with pytest.raises(DriveTranscriptError, match="download failed"):
            fetch_drive_transcript(_drive_video_ref(), api_key="test-key")

    def test_size_mismatch_raises_before_transcription(self, tmp_path, monkeypatch):
        """A truncated transfer must be caught here, not surfaced later as an
        opaque ffmpeg decode error — and must not waste a Whisper call."""

        def fake_download(url_or_id, dest_dir, **kwargs):
            p = dest_dir / "video.mp4"
            p.write_bytes(b"short")
            return p

        mock_client = MagicMock()

        monkeypatch.setattr("scripts.drive_transcript._download_drive_file", fake_download)
        monkeypatch.setattr(
            "scripts.drive_transcript.drive_stat",
            lambda url_or_id, **kw: DriveStat(name="video.mp4", size_bytes=9999),
        )
        monkeypatch.setattr("scripts.drive_transcript.FuelixClient", lambda **kw: mock_client)

        with pytest.raises(DriveTranscriptError, match="expected 9999 bytes"):
            fetch_drive_transcript(_drive_video_ref(), api_key="test-key")

        mock_client.transcribe.assert_not_called()

    def test_drive_stat_failure_does_not_block_a_working_download(self, tmp_path, monkeypatch):
        """The verification probe is best-effort: if it errors, the download
        that already succeeded must still produce a transcript."""

        def fake_download(url_or_id, dest_dir, **kwargs):
            p = dest_dir / "video.mp4"
            p.write_bytes(b"fake-video")
            return p

        def fake_extract(src, dst):
            dst.write_bytes(b"fake-audio")

        def raise_stat(url_or_id, **kw):
            raise DriveApiError("rclone timeout fetching metadata")

        mock_client = MagicMock()
        mock_client.transcribe.return_value = self._WHISPER_RESPONSE

        monkeypatch.setattr("scripts.drive_transcript._download_drive_file", fake_download)
        monkeypatch.setattr("scripts.drive_transcript._extract_audio", fake_extract)
        monkeypatch.setattr("scripts.drive_transcript.drive_stat", raise_stat)
        monkeypatch.setattr("scripts.drive_transcript.FuelixClient", lambda **kw: mock_client)

        segs = fetch_drive_transcript(_drive_video_ref(), api_key="test-key")

        assert len(segs) == 2


class TestDownloadDriveFileHardening:
    """Added after G5 review — rclone can leave partials or exit 0 with nothing."""

    def _fake_run(self, tmp_path, writes):
        def fake_run(cmd, **kw):
            for name, data in writes:
                (tmp_path / name).write_bytes(data)

            class R:
                returncode = 0
                stderr = ""

            return R()

        return fake_run

    def test_partial_files_excluded(self, tmp_path, monkeypatch):
        """rclone writes <name>.<hash>.partial during transfer; a leftover one
        must never be chosen as the download."""
        monkeypatch.setattr(
            subprocess,
            "run",
            self._fake_run(tmp_path, [("video.mp4", b"real"), ("video.mp4.abc123.partial", b"x")]),
        )
        assert _download_drive_file("myFileId", tmp_path) == tmp_path / "video.mp4"

    def test_multiple_real_files_raises_instead_of_guessing(self, tmp_path, monkeypatch):
        """iterdir() order is undefined, so picking files[0] would be
        non-deterministic. Fail loudly instead."""
        monkeypatch.setattr(
            subprocess,
            "run",
            self._fake_run(tmp_path, [("a.mp4", b"aa"), ("b.mp4", b"bb")]),
        )
        with pytest.raises(DriveTranscriptError, match="expected exactly 1"):
            _download_drive_file("myFileId", tmp_path)

    def test_zero_byte_download_raises(self, tmp_path, monkeypatch):
        """rclone exiting 0 with an empty file would otherwise reach ffmpeg and
        fail with a cryptic decode error."""
        monkeypatch.setattr(subprocess, "run", self._fake_run(tmp_path, [("video.mp4", b"")]))
        with pytest.raises(DriveTranscriptError, match="zero-byte"):
            _download_drive_file("myFileId", tmp_path)

    def test_only_partial_present_reports_no_output(self, tmp_path, monkeypatch):
        monkeypatch.setattr(
            subprocess,
            "run",
            self._fake_run(tmp_path, [("video.mp4.abc123.partial", b"x")]),
        )
        with pytest.raises(DriveTranscriptError, match="no output file"):
            _download_drive_file("myFileId", tmp_path)
