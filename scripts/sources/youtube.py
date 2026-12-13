"""YouTube sources — single URL + playlist URL.

Uses `yt-dlp` via subprocess (the binary, not the Python module — the binary is
installed at /opt/homebrew/bin/yt-dlp on this machine; the module isn't pip-installed
in the project venv and we don't need it).

YouTubeUrlSource: `yt-dlp --dump-json --skip-download <url>` returns one JSON object.
YouTubePlaylistUrlSource: `yt-dlp --flat-playlist --dump-json <url>` returns one JSON
object per line, then we fetch full metadata for each (so chapters/descriptions land
on every VideoRef, not just the first).
"""

from __future__ import annotations

import json
import logging
import subprocess
from urllib.parse import parse_qs, urlparse

from scripts.filenames import extract_video_id, format_published_date
from scripts.sources import VideoRef

logger = logging.getLogger(__name__)

YT_DLP_TIMEOUT = 60.0  # seconds; metadata fetch should never take this long


class YtDlpError(RuntimeError):
    """yt-dlp subprocess failed (non-zero exit OR timeout OR malformed output)."""


def _run_ytdlp(args: list[str]) -> str:
    """Run yt-dlp with the given args; return stdout string. Raises YtDlpError on failure."""
    try:
        proc = subprocess.run(
            ["yt-dlp", *args],
            capture_output=True,
            text=True,
            timeout=YT_DLP_TIMEOUT,
        )
    except subprocess.TimeoutExpired as e:
        raise YtDlpError(f"yt-dlp timeout after {YT_DLP_TIMEOUT}s: {' '.join(args)}") from e

    if proc.returncode != 0:
        stderr = (proc.stderr or "").strip()
        raise YtDlpError(f"yt-dlp failed: {stderr or 'no stderr'}")
    return proc.stdout


def _build_video_ref(
    meta: dict, *, playlist_id: str | None = None, playlist_index: int | None = None
) -> VideoRef:
    """Map a yt-dlp metadata dict to a VideoRef. Handles missing optional fields."""
    duration_sec = meta.get("duration") or 0
    return VideoRef(
        video_id=meta["id"],
        url=meta.get("webpage_url") or f"https://www.youtube.com/watch?v={meta['id']}",
        title=meta.get("title") or "",
        channel=meta.get("channel") or meta.get("uploader") or "",
        channel_handle=meta.get("uploader_id"),
        published_date=format_published_date(meta.get("upload_date")),
        duration_min=round(duration_sec / 60.0, 2),
        description=meta.get("description") or "",
        chapters=meta.get("chapters") or [],
        source_kind="youtube",
        playlist_id=playlist_id,
        playlist_index=playlist_index,
    )


class YouTubeUrlSource:
    """Source for a single YouTube video URL."""

    def __init__(self, url: str) -> None:
        # Validate at construction time so failures surface before enumerate()
        self.video_id = extract_video_id(url)  # raises ValueError on bad URL
        self.url = url

    def enumerate(self) -> list[VideoRef]:
        stdout = _run_ytdlp(
            ["--dump-json", "--no-warnings", "--no-playlist", "--skip-download", self.url]
        )
        meta = json.loads(stdout)
        return [_build_video_ref(meta)]


class YouTubePlaylistUrlSource:
    """Source for a YouTube playlist URL.

    Phase 2 v1: two-step fetch (cheap flat-list + per-video metadata for each).
    The flat-list step is one API call; the per-video step is N calls but each
    is cheap (~100ms) and necessary for getting chapters + description.

    For very large playlists (>50 videos), this might warrant a single yt-dlp
    pass without --flat-playlist; revisit if it becomes a bottleneck.

    `playlist_index` on each VideoRef is the 0-based position in the original
    flat list. If a per-video metadata fetch fails and is skipped, its index is
    not reassigned — callers may see gaps (e.g., [0, 2, 4] if index 1 and 3
    fail). This is intentional: the index is a stable flat-list address, not a
    dense rank of the returned items.
    """

    def __init__(self, url: str) -> None:
        self.url = url
        playlist_id = self._extract_playlist_id(url)
        if not playlist_id:
            raise ValueError(f"not a YouTube playlist URL: {url!r}")
        self.playlist_id = playlist_id

    @staticmethod
    def _extract_playlist_id(url: str) -> str | None:
        parsed = urlparse(url)
        qs = parse_qs(parsed.query)
        return qs.get("list", [None])[0]

    def enumerate(self) -> list[VideoRef]:
        # Step 1: flat list of video IDs in playlist order
        flat = _run_ytdlp(
            [
                "--flat-playlist",
                "--dump-json",
                "--no-warnings",
                f"https://www.youtube.com/playlist?list={self.playlist_id}",
            ]
        )
        if not flat.strip():
            return []

        flat_entries = [json.loads(line) for line in flat.strip().split("\n") if line.strip()]

        # Step 2: per-video full metadata
        videos: list[VideoRef] = []
        for idx, entry in enumerate(flat_entries):
            vid_id = entry["id"]
            video_url = f"https://www.youtube.com/watch?v={vid_id}"
            try:
                meta_json = _run_ytdlp(
                    ["--dump-json", "--no-warnings", "--skip-download", video_url]
                )
                meta = json.loads(meta_json)
                videos.append(
                    _build_video_ref(
                        meta,
                        playlist_id=self.playlist_id,
                        playlist_index=idx,
                    )
                )
            except YtDlpError as e:
                logger.warning(
                    "skipping video %s (index %d) in playlist %s: %s",
                    vid_id,
                    idx,
                    self.playlist_id,
                    e,
                )
                continue

        return videos
