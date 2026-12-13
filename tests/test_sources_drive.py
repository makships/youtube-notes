"""Tests for scripts/sources/drive.py — DriveFileSource + DriveFolderSource."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.sources import VideoRef
from scripts.sources.drive import (
    DriveApiError,
    DriveFileSource,
    DriveFolderSource,
    DriveStat,
    _build_video_ref_from_stat,
    _extract_file_id,
    _extract_folder_id,
    _parse_object_log,
    copyid_cmd,
    rclone_remote,
)

# --------------------------------------------------------------------------
# rclone_remote resolution
# --------------------------------------------------------------------------


class TestRcloneRemote:
    def test_default_when_unset(self, monkeypatch):
        monkeypatch.delenv("YT_NOTES_RCLONE_REMOTE", raising=False)
        assert rclone_remote() == "gdrive"

    def test_explicit_remote(self, monkeypatch):
        monkeypatch.delenv("YT_NOTES_RCLONE_REMOTE", raising=False)
        assert rclone_remote("gdrive-ge") == "gdrive-ge"

    def test_env_var_fallback(self, monkeypatch):
        monkeypatch.setenv("YT_NOTES_RCLONE_REMOTE", "gdrive-personal")
        assert rclone_remote() == "gdrive-personal"

    def test_explicit_overrides_env(self, monkeypatch):
        monkeypatch.setenv("YT_NOTES_RCLONE_REMOTE", "gdrive-personal")
        assert rclone_remote("gdrive-ge") == "gdrive-ge"

    def test_trailing_colon_normalised(self, monkeypatch):
        monkeypatch.delenv("YT_NOTES_RCLONE_REMOTE", raising=False)
        assert rclone_remote("gdrive:") == "gdrive"

    def test_blank_falls_back_to_default(self, monkeypatch):
        monkeypatch.delenv("YT_NOTES_RCLONE_REMOTE", raising=False)
        assert rclone_remote("   ") == "gdrive"


# --------------------------------------------------------------------------
# copyid_cmd + _parse_object_log
# --------------------------------------------------------------------------


class TestCopyidCmd:
    def test_builds_expected_argv(self, monkeypatch, tmp_path):
        monkeypatch.delenv("YT_NOTES_RCLONE_REMOTE", raising=False)
        cmd = copyid_cmd("1AbC", tmp_path)
        assert cmd[:5] == ["rclone", "backend", "copyid", "gdrive:", "1AbC"]
        assert "--use-json-log" in cmd
        assert "--dry-run" not in cmd

    def test_dest_has_trailing_separator(self, monkeypatch, tmp_path):
        """Without a trailing separator rclone renames the file instead of
        preserving its Drive name."""
        monkeypatch.delenv("YT_NOTES_RCLONE_REMOTE", raising=False)
        cmd = copyid_cmd("1AbC", tmp_path)
        assert cmd[5].endswith(os.sep)

    def test_dry_run_flag(self, monkeypatch, tmp_path):
        monkeypatch.delenv("YT_NOTES_RCLONE_REMOTE", raising=False)
        assert "--dry-run" in copyid_cmd("1AbC", tmp_path, dry_run=True)

    def test_remote_override_used(self, monkeypatch, tmp_path):
        monkeypatch.delenv("YT_NOTES_RCLONE_REMOTE", raising=False)
        cmd = copyid_cmd("1AbC", tmp_path, remote="gdrive-ge")
        assert "gdrive-ge:" in cmd

    def test_local_path_rejected(self, tmp_path):
        with pytest.raises(ValueError, match="local filesystem path"):
            copyid_cmd("/Users/me/Downloads/x.mp4", tmp_path)


#: A real ``rclone backend copyid --dry-run --use-json-log`` object record,
#: captured 2026-08-10 against rclone v1.74.2 (Drive file name replaced with a
#: synthetic value; every other field — including "time" and "source", which
#: the original hand-written fixture was missing — is verbatim). Re-capture
#: with any Drive file ID your remote can see:
#:     rclone backend copyid gdrive: <file-id> /tmp/probe/ --dry-run -v --use-json-log
_OBJ_LOG = (
    '{"time":"2026-08-10T18:42:44.388837-04:00","level":"notice",'
    '"msg":"Skipped copy as --dry-run is set (size 246.809Mi)","skipped":"copy",'
    '"size":258798277,"object":"IRIS Demo - Recording.mp4",'
    '"objectType":"*drive.Object","source":"slog/logger.go:256"}'
)

#: A full ``-vv --use-json-log`` stderr stream, same capture session as
#: ``_OBJ_LOG`` above (rclone v1.74.2). Local paths and account-specific IDs
#: (config path, GCP quota project number, Drive root_folder_id) are replaced
#: with placeholders; every line shape, level, and key set is otherwise
#: verbatim. This is the realistic case ``_OBJ_LOG`` alone doesn't cover: a
#: real stream carries several JSON lines with an "object" key that is NOT
#: the file we want (rclone's internal fs objects, "pacer" retry/rate-limit
#: bookkeeping) — none of them carry "size", which is what lets
#: ``_parse_object_log`` tell them apart from the true record.
_REAL_JSON_LOG_STREAM = "\n".join(
    [
        '{"time":"2026-08-10T18:42:50.437561-04:00","level":"debug",'
        '"msg":"Version \\"v1.74.2\\" starting with parameters '
        '[\\"rclone\\" \\"backend\\" \\"copyid\\" \\"gdrive:\\" \\"<file-id>\\" '
        '\\"/tmp/probe/\\" \\"--dry-run\\" \\"-vv\\" \\"--use-json-log\\"]",'
        '"object":"rclone","objectType":"string","source":"slog/logger.go:256"}',
        '{"time":"2026-08-10T18:42:50.439057-04:00","level":"debug",'
        '"msg":"Using config file from \\"/redacted/rclone.conf\\"",'
        '"source":"slog/logger.go:256"}',
        '{"time":"2026-08-10T18:42:50.789958-04:00","level":"debug",'
        '"msg":"low level retry 1/10 (error googleapi: Error 403: Quota exceeded '
        "for quota metric 'Queries' and limit 'Queries per minute' of service "
        '\'drive.googleapis.com\')","object":"pacer","objectType":"string",'
        '"source":"slog/logger.go:256"}',
        '{"time":"2026-08-10T18:42:50.790081-04:00","level":"debug",'
        '"msg":"Rate limited, increasing sleep to 1.37233462s","object":"pacer",'
        '"objectType":"string","source":"slog/logger.go:256"}',
        '{"time":"2026-08-10T18:42:51.029046-04:00","level":"debug",'
        '"msg":"Reducing sleep to 0s","object":"pacer","objectType":"string",'
        '"source":"slog/logger.go:256"}',
        '{"time":"2026-08-10T18:42:51.029229-04:00","level":"debug",'
        '"msg":"\'root_folder_id = <redacted>\' - save this in the config to '
        'speed up startup","object":"Google drive root \'\'",'
        '"objectType":"*drive.Fs","source":"slog/logger.go:256"}',
        '{"time":"2026-08-10T18:42:51.192466-04:00","level":"debug",'
        '"msg":"Creating backend with remote \\"/tmp/probe/\\"",'
        '"source":"slog/logger.go:256"}',
        '{"time":"2026-08-10T18:42:51.194899-04:00","level":"debug",'
        '"msg":"fs cache: renaming cache item \\"/tmp/probe/\\" to be canonical '
        '\\"/tmp/probe\\"","source":"slog/logger.go:256"}',
        _OBJ_LOG,
        '{"time":"2026-08-10T18:42:51.196851-04:00","level":"debug",'
        '"msg":"7 go routines active\\n","source":"slog/logger.go:256"}',
    ]
)


class TestParseObjectLog:
    def test_extracts_name_and_size(self):
        stat = _parse_object_log(_OBJ_LOG)
        assert stat == DriveStat(name="IRIS Demo - Recording.mp4", size_bytes=258798277)

    def test_ignores_non_json_and_unrelated_lines(self):
        noisy = "\n".join(
            [
                "2026/08/10 DEBUG : rclone: Version v1.74.2 starting",
                '{"level":"debug","msg":"Token refresh successful"}',
                _OBJ_LOG,
            ]
        )
        stat = _parse_object_log(noisy)
        assert stat is not None and stat.size_bytes == 258798277

    def test_returns_none_when_no_object_record(self):
        assert _parse_object_log('{"level":"debug","msg":"nothing here"}') is None

    def test_returns_none_on_empty(self):
        assert _parse_object_log("") is None


class TestParseObjectLogContract:
    """Pin the CONTRACT, not the exact string, so an rclone upgrade that
    changes the JSON log shape fails loudly here instead of silently in
    production. See _REAL_JSON_LOG_STREAM's docstring for how a real stream
    was diffed against the old hand-written fixture to find this gap."""

    def test_only_object_and_size_are_required(self):
        """No other field — not "level", "msg", "skipped", "objectType",
        "time", nor "source" — is load-bearing for the match."""
        stat = _parse_object_log('{"object":"clip.mp4","size":42}')
        assert stat == DriveStat(name="clip.mp4", size_bytes=42)

    def test_unknown_future_fields_are_tolerated(self):
        """Forward compatibility: a future rclone adding fields (as it did
        with "time" and "source" between this fixture's last hand-edit and
        v1.74.2) must not break parsing."""
        rec = {
            "object": "clip.mp4",
            "size": 42,
            "time": "2099-01-01T00:00:00Z",
            "source": "some/new/file.go:1",
            "someBrandNewField": {"nested": True, "list": [1, 2, 3]},
        }
        stat = _parse_object_log(json.dumps(rec))
        assert stat == DriveStat(name="clip.mp4", size_bytes=42)

    def test_selects_correct_record_from_real_multiline_stream(self):
        """A real ``-vv --use-json-log`` stream has many lines, several of
        which carry an "object" key that is NOT the target file (rclone's own
        "pacer" retry bookkeeping, its internal Drive root fs object) — none
        of those carry "size", which is what the parser actually keys on.
        The synthetic short fixtures elsewhere in this file never exercised
        that disambiguation because they only ever included decoys without
        an "object" key at all.
        """
        stat = _parse_object_log(_REAL_JSON_LOG_STREAM)
        assert stat == DriveStat(name="IRIS Demo - Recording.mp4", size_bytes=258798277)


# --------------------------------------------------------------------------
# _extract_file_id
# --------------------------------------------------------------------------


class TestExtractFileId:
    def test_raw_id_passthrough(self):
        assert (
            _extract_file_id("1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs")
            == "1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs"
        )

    def test_drive_file_view_url(self):
        url = "https://drive.google.com/file/d/1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs/view"
        assert _extract_file_id(url) == "1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs"

    def test_drive_open_url(self):
        url = "https://drive.google.com/open?id=1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs"
        assert _extract_file_id(url) == "1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs"

    def test_drive_uc_url(self):
        url = "https://drive.google.com/uc?id=1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs"
        assert _extract_file_id(url) == "1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs"

    def test_drive_file_view_with_usp_param(self):
        url = "https://drive.google.com/file/d/1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs/view?usp=sharing"
        assert _extract_file_id(url) == "1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs"

    def test_invalid_url_raises(self):
        with pytest.raises(ValueError, match="Cannot extract"):
            _extract_file_id("https://www.youtube.com/watch?v=abc")


class TestExtractFolderId:
    def test_raw_id_passthrough(self):
        assert (
            _extract_folder_id("1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs")
            == "1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs"
        )

    def test_drive_folders_url(self):
        url = "https://drive.google.com/drive/folders/1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs"
        assert _extract_folder_id(url) == "1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs"

    def test_drive_folders_url_with_query(self):
        url = "https://drive.google.com/drive/folders/1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs?usp=sharing"
        assert _extract_folder_id(url) == "1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs"

    def test_invalid_url_raises(self):
        with pytest.raises(ValueError, match="Cannot extract"):
            _extract_folder_id("https://drive.google.com/file/d/abc/view")


# --------------------------------------------------------------------------
# _build_video_ref_from_stat
# --------------------------------------------------------------------------


FILE_ID = "1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs"


class TestBuildVideoRefFromStat:
    def test_basic_fields(self):
        ref = _build_video_ref_from_stat(
            FILE_ID, DriveStat(name="Team Meeting 2024-01-15.mp4", size_bytes=1024)
        )
        assert ref.video_id == FILE_ID
        assert ref.url == f"https://drive.google.com/file/d/{FILE_ID}/view"
        assert ref.title == "Team Meeting 2024-01-15"  # extension stripped
        assert ref.source_kind == "drive"

    def test_duration_is_unknown_because_metadata_skips_download(self):
        """rclone resolves name/size without transferring bytes, so duration
        cannot be known yet. 0.0 is the documented 'unknown' sentinel."""
        ref = _build_video_ref_from_stat(FILE_ID, DriveStat(name="x.mp4", size_bytes=1))
        assert ref.duration_min == 0.0

    def test_published_date_unknown(self):
        ref = _build_video_ref_from_stat(FILE_ID, DriveStat(name="x.mp4", size_bytes=1))
        assert ref.published_date == "unknown"

    def test_channel_fields_empty(self):
        ref = _build_video_ref_from_stat(FILE_ID, DriveStat(name="x.mp4", size_bytes=1))
        assert ref.channel == ""
        assert ref.channel_handle is None

    def test_name_without_extension(self):
        ref = _build_video_ref_from_stat(FILE_ID, DriveStat(name="recording", size_bytes=1))
        assert ref.title == "recording"

    def test_multi_dot_name_keeps_all_but_last_suffix(self):
        ref = _build_video_ref_from_stat(
            FILE_ID, DriveStat(name="2026_06_25 15_30 EDT.mp4", size_bytes=1)
        )
        assert ref.title == "2026_06_25 15_30 EDT"


# --------------------------------------------------------------------------
# DriveFileSource.enumerate()
# --------------------------------------------------------------------------


def _make_rclone_proc(*, returncode: int = 0, stderr: str = _OBJ_LOG) -> MagicMock:
    """Mock CompletedProcess for an `rclone backend copyid` run.

    rclone writes its --use-json-log records to stderr, not stdout.
    """
    proc = MagicMock()
    proc.returncode = returncode
    proc.stdout = ""
    proc.stderr = stderr
    return proc


class TestDriveFileSource:
    def test_enumerate_returns_single_videoref(self, monkeypatch):
        monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: _make_rclone_proc())

        src = DriveFileSource(FILE_ID)
        refs = src.enumerate()

        assert len(refs) == 1
        assert isinstance(refs[0], VideoRef)
        assert refs[0].video_id == FILE_ID
        assert refs[0].source_kind == "drive"
        assert refs[0].title == "IRIS Demo - Recording"

    def test_enumerate_accepts_file_url(self, monkeypatch):
        monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: _make_rclone_proc())

        url = f"https://drive.google.com/file/d/{FILE_ID}/view"
        refs = DriveFileSource(url).enumerate()
        assert refs[0].video_id == FILE_ID

    def test_enumerate_uses_dry_run_so_nothing_is_downloaded(self, monkeypatch):
        """The skip-if-already-generated check runs after enumerate(), so
        metadata must not transfer the file."""
        cmds: list[list[str]] = []

        def _capture(cmd, **kw):
            cmds.append(cmd)
            return _make_rclone_proc()

        monkeypatch.setattr(subprocess, "run", _capture)
        DriveFileSource(FILE_ID).enumerate()
        assert "--dry-run" in cmds[0]

    def test_remote_passed_to_rclone_cmd(self, monkeypatch):
        monkeypatch.delenv("YT_NOTES_RCLONE_REMOTE", raising=False)
        cmds: list[list[str]] = []

        def _capture(cmd, **kw):
            cmds.append(cmd)
            return _make_rclone_proc()

        monkeypatch.setattr(subprocess, "run", _capture)
        DriveFileSource(FILE_ID, remote="gdrive-ge").enumerate()
        assert "gdrive-ge:" in cmds[0]

    def test_default_remote_when_none_given(self, monkeypatch):
        monkeypatch.delenv("YT_NOTES_RCLONE_REMOTE", raising=False)
        cmds: list[list[str]] = []

        def _capture(cmd, **kw):
            cmds.append(cmd)
            return _make_rclone_proc()

        monkeypatch.setattr(subprocess, "run", _capture)
        DriveFileSource(FILE_ID).enumerate()
        assert "gdrive:" in cmds[0]

    def test_rclone_failure_raises_drive_api_error(self, monkeypatch):
        monkeypatch.setattr(
            subprocess,
            "run",
            lambda cmd, **kw: _make_rclone_proc(returncode=1, stderr="403 forbidden"),
        )

        with pytest.raises(DriveApiError, match="403"):
            DriveFileSource(FILE_ID).enumerate()

    def test_rclone_timeout_raises_drive_api_error(self, monkeypatch):
        def raise_timeout(cmd, **kw):
            raise subprocess.TimeoutExpired(cmd, 60.0)

        monkeypatch.setattr(subprocess, "run", raise_timeout)

        with pytest.raises(DriveApiError, match="timeout"):
            DriveFileSource(FILE_ID).enumerate()

    def test_no_object_metadata_raises_drive_api_error(self, monkeypatch):
        """Exit 0 but no object record — e.g. an ID the remote cannot see."""
        monkeypatch.setattr(
            subprocess,
            "run",
            lambda cmd, **kw: _make_rclone_proc(stderr='{"level":"debug","msg":"noop"}'),
        )

        with pytest.raises(DriveApiError, match="no object metadata"):
            DriveFileSource(FILE_ID).enumerate()

    def test_local_path_rejected_with_actionable_message(self):
        """Regression: submitting a local path while SOURCE was still on
        "Drive link" used to build a nonsense Drive URL and 404."""
        with pytest.raises(ValueError, match="Local file"):
            DriveFileSource("/Users/me/Downloads/IRIS Demo - Recording.mp4")

    def test_tilde_path_rejected(self):
        with pytest.raises(ValueError, match="local filesystem path"):
            DriveFileSource("~/Downloads/recording.mp4")

    def test_file_uri_rejected(self):
        with pytest.raises(ValueError, match="local filesystem path"):
            DriveFileSource("file:///Users/me/Downloads/recording.mp4")


# --------------------------------------------------------------------------
# DriveFolderSource.enumerate()
# --------------------------------------------------------------------------


class TestDriveFolderSource:
    def test_enumerate_raises_not_implemented(self):
        src = DriveFolderSource("folder123")
        with pytest.raises(NotImplementedError, match="folder enumeration"):
            src.enumerate()

    def test_enumerate_accepts_folder_url(self):
        url = "https://drive.google.com/drive/folders/folder123"
        src = DriveFolderSource(url)
        assert src.folder_id == "folder123"
        with pytest.raises(NotImplementedError):
            src.enumerate()


# --------------------------------------------------------------------------
# Hardening added after G5 review
# --------------------------------------------------------------------------


class TestParseObjectLogMalformedSize:
    def test_non_numeric_size_does_not_raise(self):
        """Regression: int() sat outside the try, so a string size escaped as an
        uncaught ValueError instead of a clean DriveApiError."""
        bad = '{"object":"x.mp4","size":"not-a-number"}'
        assert _parse_object_log(bad) is None

    def test_null_size_skipped(self):
        assert _parse_object_log('{"object":"x.mp4","size":null}') is None

    def test_falls_through_to_later_valid_record(self):
        noisy = "\n".join(['{"object":"x.mp4","size":"bogus"}', _OBJ_LOG])
        stat = _parse_object_log(noisy)
        assert stat is not None and stat.size_bytes == 258798277

    def test_float_size_coerced(self):
        stat = _parse_object_log('{"object":"x.mp4","size":123.0}')
        assert stat is not None and stat.size_bytes == 123


class TestLocalPathGuardEdgeCases:
    def test_relative_path_rejected(self):
        """A bare Drive ID never contains a separator, so subdir/clip.mp4 is a path."""
        with pytest.raises(ValueError, match="local filesystem path"):
            _extract_file_id("subdir/clip.mp4")

    def test_backslash_path_rejected(self):
        with pytest.raises(ValueError, match="local filesystem path"):
            _extract_file_id("Downloads\\clip.mp4")

    def test_drive_url_still_accepted(self):
        """The guard must not reject legitimate Drive URLs, which contain "/"."""
        assert _extract_file_id(f"https://drive.google.com/file/d/{FILE_ID}/view") == FILE_ID

    def test_drive_open_id_form_still_accepted(self):
        assert _extract_file_id(f"https://drive.google.com/open?id={FILE_ID}") == FILE_ID

    def test_non_drive_url_reports_cannot_extract_not_local_path(self):
        """A YouTube URL is neither a Drive ref nor a local path."""
        with pytest.raises(ValueError, match="Cannot extract"):
            _extract_file_id("https://www.youtube.com/watch?v=abc")

    def test_bare_id_still_accepted(self):
        assert _extract_file_id(FILE_ID) == FILE_ID
