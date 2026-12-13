"""Google Drive sources — DriveFileSource + DriveFolderSource.

Auth: rclone with a preconfigured Drive remote (OAuth token in
``~/.config/rclone/rclone.conf``). No Chrome cookies, no GCP project, no
credentials JSON in this repo.

Why rclone and not yt-dlp (changed 2026-08-10): yt-dlp treats a Drive video as
streaming media and requests Drive's *video playback* endpoint
(``content-workspacevideo-pa.googleapis.com/.../playback``), which corporate
Workspace DLP policy blocks with HTTP 403 — not fixable by Chrome-profile
overrides or yt-dlp upgrades. rclone uses the ordinary Drive
``files.get?alt=media`` download API, which the same policy permits. Verified
against a file that yt-dlp had just 403'd: rclone fetched all 258 MB.

Single-file enumeration uses ``rclone backend copyid --dry-run``, which reports
the object name and byte size without transferring any data — so the
skip-if-notes-already-exist check stays cheap.

Folder enumeration is not supported.
"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from scripts.sources import VideoRef

logger = logging.getLogger(__name__)

_DRIVE_FILE_RE = re.compile(r"/file/d/([^/?#]+)")
_DRIVE_FOLDER_RE = re.compile(r"/drive/folders/([^/?#]+)")

_RCLONE_STAT_TIMEOUT = 60.0  # seconds for the --dry-run metadata probe

#: Env var naming the rclone remote that holds the Drive files (see
#: ``rclone listremotes``). The remote must already be authorised; this project
#: never creates or edits rclone config.
_RCLONE_REMOTE_ENV = "YT_NOTES_RCLONE_REMOTE"
_DEFAULT_RCLONE_REMOTE = "gdrive"


def rclone_remote(remote: str | None = None) -> str:
    """Return the rclone remote name to use, without a trailing colon.

    Precedence: explicit argument → ``YT_NOTES_RCLONE_REMOTE`` → ``"gdrive"``.
    A caller-supplied ``"gdrive:"`` is accepted and normalised.
    """
    name = (remote or os.environ.get(_RCLONE_REMOTE_ENV) or _DEFAULT_RCLONE_REMOTE).strip()
    return name.rstrip(":") or _DEFAULT_RCLONE_REMOTE


class DriveApiError(RuntimeError):
    """Drive metadata fetch failed."""


# ---------------------------------------------------------------------------
# ID extraction helpers
# ---------------------------------------------------------------------------


def _looks_like_local_path(value: str) -> bool:
    """True if `value` is plainly a filesystem path rather than a Drive ref.

    Guards the common UI mistake of submitting a local path while the SOURCE
    radio is still on "Drive link" — which used to build a nonsense Drive URL
    and surface as a confusing ``[generic] HTTP Error 404``.
    """
    stripped = value.strip()
    if stripped.startswith("file://"):
        return True
    if "://" in stripped:
        # Some other URL scheme (http, https, ...). Not a local path; the caller
        # rejects it separately with a "cannot extract" error.
        return False
    if stripped.startswith(("/", "~", "./", "../")):
        return True
    # Bare Drive file IDs are [A-Za-z0-9_-] only, so a surviving separator means
    # a relative path ("subdir/clip.mp4"), not an ID.
    return "/" in stripped or "\\" in stripped


def _extract_file_id(file_id_or_url: str) -> str:
    """Extract a Drive file ID from a URL or return the raw ID if already bare."""
    if "drive.google.com" in file_id_or_url:
        m = _DRIVE_FILE_RE.search(file_id_or_url)
        if m:
            return m.group(1)

        # Handles ?id= forms (open?id=..., uc?id=...)
        qs = parse_qs(urlparse(file_id_or_url).query)
        if "id" in qs:
            return qs["id"][0]

        raise ValueError(f"Cannot extract Drive file ID from: {file_id_or_url!r}")

    # Not a Drive URL: it must be a bare file ID. Anything path-shaped is the
    # wrong-SOURCE-mode mistake, so name the fix in the error.
    if _looks_like_local_path(file_id_or_url):
        raise ValueError(
            f"{file_id_or_url!r} is a local filesystem path, not a Google Drive link. "
            'Switch SOURCE to "Local file" mode (or use `yt-notes local <path>`).'
        )

    if "://" in file_id_or_url:
        raise ValueError(f"Cannot extract Drive file ID from: {file_id_or_url!r}")
    return file_id_or_url.strip()


def _extract_folder_id(folder_id_or_url: str) -> str:
    """Extract a Drive folder ID from a URL or return the raw ID if already bare."""
    if "drive.google.com" in folder_id_or_url:
        m = _DRIVE_FOLDER_RE.search(folder_id_or_url)
        if m:
            return m.group(1)
        raise ValueError(f"Cannot extract Drive folder ID from: {folder_id_or_url!r}")

    if _looks_like_local_path(folder_id_or_url):
        raise ValueError(
            f"{folder_id_or_url!r} is a local filesystem path, not a Google Drive link."
        )

    if "://" in folder_id_or_url:
        raise ValueError(f"Cannot extract Drive folder ID from: {folder_id_or_url!r}")
    return folder_id_or_url.strip()


# ---------------------------------------------------------------------------
# rclone plumbing
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DriveStat:
    """Metadata for a Drive file, obtained without downloading it."""

    name: str
    size_bytes: int


def copyid_cmd(
    file_id_or_url: str,
    dest_dir: Path | str,
    *,
    remote: str | None = None,
    dry_run: bool = False,
) -> list[str]:
    """Build the ``rclone backend copyid`` argv for a Drive file.

    The destination is passed with a trailing separator so rclone preserves the
    file's original Drive name instead of renaming it.
    """
    file_id = _extract_file_id(file_id_or_url)
    dest = os.path.join(str(dest_dir), "")  # guarantee trailing separator
    cmd = [
        "rclone",
        "backend",
        "copyid",
        f"{rclone_remote(remote)}:",
        file_id,
        dest,
        "--use-json-log",
        "-v",
    ]
    if dry_run:
        cmd.append("--dry-run")
    return cmd


def _parse_object_log(stderr: str) -> DriveStat | None:
    """Find the rclone JSON log record describing the transferred object.

    rclone ``--use-json-log`` emits one JSON object per line on stderr; the
    record we want carries both ``object`` and ``size``.
    """
    for line in stderr.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        name = rec.get("object")
        raw_size = rec.get("size")
        if not name or raw_size is None:
            continue
        try:
            size = int(raw_size)
        except (TypeError, ValueError):
            # A record carrying object+size but a non-numeric size means the log
            # shape is not what we expect; keep scanning rather than crashing.
            logger.warning("rclone reported non-numeric size %r for %r", raw_size, name)
            continue
        return DriveStat(name=str(name), size_bytes=size)
    return None


def drive_stat(file_id_or_url: str, *, remote: str | None = None) -> DriveStat:
    """Fetch a Drive file's name and size without downloading it.

    Uses ``rclone backend copyid --dry-run``, which resolves the object and logs
    its name/size but transfers nothing.

    Raises:
        DriveApiError on timeout, non-zero exit, or unparseable output.
    """
    with tempfile.TemporaryDirectory(prefix="yt-notes-drive-stat-") as tmp:
        cmd = copyid_cmd(file_id_or_url, tmp, remote=remote, dry_run=True)
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=_RCLONE_STAT_TIMEOUT,
            )
        except subprocess.TimeoutExpired as e:
            raise DriveApiError(
                f"rclone timeout ({_RCLONE_STAT_TIMEOUT}s) fetching metadata for {file_id_or_url}"
            ) from e

    if proc.returncode != 0:
        stderr = (proc.stderr or "").strip()[-300:]
        raise DriveApiError(f"rclone failed fetching metadata for {file_id_or_url}: {stderr}")

    stat = _parse_object_log(proc.stderr or "")
    if stat is None:
        raise DriveApiError(
            f"rclone returned no object metadata for {file_id_or_url} — "
            "the file ID may not exist or may not be visible to this remote"
        )
    return stat


# ---------------------------------------------------------------------------
# VideoRef builder
# ---------------------------------------------------------------------------


def _build_video_ref_from_stat(file_id: str, stat: DriveStat) -> VideoRef:
    """Map a DriveStat to a VideoRef.

    ``duration_min`` is 0.0 here by design: duration needs the media bytes, and
    metadata is deliberately fetched without downloading them. It is filled in
    downstream once the file is on disk. Callers must treat 0.0 as "unknown",
    matching ``LocalFileSource``'s ffprobe-failure fallback.
    """
    return VideoRef(
        video_id=file_id,
        url=f"https://drive.google.com/file/d/{file_id}/view",
        title=Path(stat.name).stem or file_id,
        channel="",
        channel_handle=None,
        published_date="unknown",
        duration_min=0.0,
        description="",
        source_kind="drive",
    )


# ---------------------------------------------------------------------------
# Sources
# ---------------------------------------------------------------------------


class DriveFileSource:
    """Source for a single Google Drive video file.

    Uses rclone's authorised Drive remote — no browser cookies required.
    """

    def __init__(self, file_id_or_url: str, *, remote: str | None = None) -> None:
        self.file_id = _extract_file_id(file_id_or_url)
        self.remote = remote

    def enumerate(self) -> list[VideoRef]:
        """Resolve file metadata via rclone (no download) and return one VideoRef."""
        stat = drive_stat(self.file_id, remote=self.remote)
        logger.info(
            "Drive file %s resolved to %r (%.1f MiB)",
            self.file_id,
            stat.name,
            stat.size_bytes / 1024 / 1024,
        )
        return [_build_video_ref_from_stat(self.file_id, stat)]


class DriveFolderSource:
    """Source stub for a Google Drive folder.

    Folder enumeration is not currently supported. To process individual files
    from a folder, pass each file URL directly to ``yt-notes drive <url>``.
    """

    def __init__(self, folder_id_or_url: str) -> None:
        self.folder_id = _extract_folder_id(folder_id_or_url)

    def enumerate(self) -> list[VideoRef]:
        raise NotImplementedError(
            "Drive folder enumeration is not supported. "
            "Process each file individually: yt-notes drive <file-url>"
        )
