"""Local file source — transcribe a video/audio file already on disk.

Used when a file can't be fetched programmatically (e.g. corporate Google
Workspace videos that block yt-dlp's download/playback API). Download the file
in the browser, then point the pipeline at the local path:

    yt-notes local /path/to/recording.mp4

Auth-free: no yt-dlp, no cookies, no GCP. Just ffmpeg + Whisper.
"""

from __future__ import annotations

import hashlib
import logging
import subprocess
from pathlib import Path

from scripts.sources import VideoRef

logger = logging.getLogger(__name__)

_FFPROBE_TIMEOUT = 30.0  # seconds for the duration probe


class LocalFileError(RuntimeError):
    """Local file source failure (missing file)."""


def _probe_duration_min(path: Path) -> float:
    """Return media duration in minutes via ffprobe, or 0.0 if unavailable.

    Duration drives the dynamic Whisper/notes output budget; a 0.0 fallback is
    safe (the pipeline floors the output budget) so a missing/odd file still
    transcribes.
    """
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(path),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=_FFPROBE_TIMEOUT)
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return 0.0
    if proc.returncode != 0:
        return 0.0
    try:
        return round(float(proc.stdout.strip()) / 60, 3)
    except ValueError:
        return 0.0


def _local_video_id(path: Path) -> str:
    """Stable, filesystem-safe id derived from the absolute path.

    Keying on the path (not contents) keeps the id stable across re-runs of the
    same file, so the per-video folder is reused rather than duplicated.
    """
    digest = hashlib.sha1(str(path).encode("utf-8")).hexdigest()[:11]
    return f"local-{digest}"


class LocalFileSource:
    """Source for a single local video/audio file."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path).expanduser().resolve()

    def enumerate(self) -> list[VideoRef]:
        if not self.path.is_file():
            raise LocalFileError(f"Local file not found: {self.path}")
        return [
            VideoRef(
                video_id=_local_video_id(self.path),
                url=self.path.as_uri(),
                title=self.path.stem,
                channel="",
                channel_handle=None,
                published_date="unknown",
                duration_min=_probe_duration_min(self.path),
                description="",
                source_kind="local",
            )
        ]
