"""Transcript fetching — youtube-transcript-api primary, yt-dlp VTT fallback.

Both paths normalize to `list[TranscriptSegment]` so downstream consumers
(the recipe runner) don't see the upstream variance.

Primary path (youtube-transcript-api) is fast, no quota, no auth. Most YouTube
videos with creator-uploaded captions hit this path.

Fallback (yt-dlp `--write-auto-subs --skip-download --sub-format vtt`) handles
videos where the api fails — typically auto-generated captions that the api lib
can't access cleanly. Slower but covers most edge cases.
"""

from __future__ import annotations

import html
import re
import subprocess
import tempfile
from pathlib import Path

from scripts.sources import TranscriptSegment

YT_DLP_TIMEOUT = 60.0


class NoTranscriptAvailable(RuntimeError):
    """Both the api and yt-dlp VTT fallback failed for this video."""


# --- youtube-transcript-api wrapper ---------------------------------------


def _get_api():
    """Lazy import so the test suite can monkeypatch without requiring the lib at import time."""
    from youtube_transcript_api import YouTubeTranscriptApi

    return YouTubeTranscriptApi()


# --- yt-dlp VTT fallback --------------------------------------------------


def _run_ytdlp_subtitles(video_id: str) -> str:
    """Run yt-dlp to fetch English auto-subs as VTT; return file contents as string.

    Raises RuntimeError on non-zero exit or missing output file.
    """
    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        out_template = str(td_path / f"{video_id}.%(ext)s")
        try:
            proc = subprocess.run(
                [
                    "yt-dlp",
                    "--write-auto-subs",
                    "--sub-lang",
                    "en",
                    "--sub-format",
                    "vtt",
                    "--skip-download",
                    "--no-warnings",
                    "-o",
                    out_template,
                    f"https://www.youtube.com/watch?v={video_id}",
                ],
                capture_output=True,
                text=True,
                timeout=YT_DLP_TIMEOUT,
            )
        except subprocess.TimeoutExpired as e:
            raise RuntimeError(f"yt-dlp timeout fetching subs for {video_id}") from e

        if proc.returncode != 0:
            raise RuntimeError(f"yt-dlp failed for {video_id}: {(proc.stderr or '').strip()[:200]}")

        # Look for the .en.vtt file
        vtt_files = list(td_path.glob("*.en.vtt"))
        if not vtt_files:
            vtt_files = list(td_path.glob("*.vtt"))
        if not vtt_files:
            raise RuntimeError(f"yt-dlp produced no VTT file for {video_id}")

        return vtt_files[0].read_text(encoding="utf-8")


# --- VTT parser ------------------------------------------------------------

_TS_RE = re.compile(r"^(\d{2}):(\d{2}):(\d{2})\.(\d{3})\s+-->\s+(\d{2}):(\d{2}):(\d{2})\.(\d{3})")


def _ts_to_seconds(h: str, m: str, s: str, ms: str) -> float:
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000


def parse_vtt(vtt_text: str) -> list[TranscriptSegment]:
    """Parse a WebVTT string into a list of TranscriptSegments.

    Skips position/styling tags after the timestamp line. Collapses multi-line
    captions into a single space-separated text. Skips the initial `WEBVTT`
    header and blank lines.
    """
    segments: list[TranscriptSegment] = []
    lines = vtt_text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        m = _TS_RE.match(line)
        if not m:
            i += 1
            continue

        start = _ts_to_seconds(m.group(1), m.group(2), m.group(3), m.group(4))
        end = _ts_to_seconds(m.group(5), m.group(6), m.group(7), m.group(8))

        # Collect caption lines until blank line or next timestamp
        text_lines: list[str] = []
        i += 1
        while i < len(lines):
            raw = lines[i].strip()
            if not raw:
                break
            if _TS_RE.match(raw):
                break
            text_lines.append(raw)
            i += 1

        text = html.unescape(" ".join(text_lines).strip())
        if text:
            segments.append(
                TranscriptSegment(
                    start=round(start, 3),
                    duration=round(end - start, 3),
                    text=text,
                )
            )
        i += 1

    return segments


# --- Public API ------------------------------------------------------------


def fetch_transcript(video_id: str) -> list[TranscriptSegment]:
    """Fetch a video transcript as TranscriptSegments.

    Tries youtube-transcript-api first; falls back to yt-dlp VTT on any
    exception from the primary path. Raises NoTranscriptAvailable if both fail.
    """
    # Primary
    primary_error: Exception | None = None
    try:
        api = _get_api()
        fetched = api.fetch(video_id, languages=["en"])
        raw_segments = fetched.to_raw_data()
        return [
            TranscriptSegment(
                start=round(s["start"], 3),
                duration=round(s.get("duration", 0.0), 3),
                text=s["text"].strip(),
            )
            for s in raw_segments
        ]
    except Exception as e:
        primary_error = e

    # Fallback
    try:
        vtt = _run_ytdlp_subtitles(video_id)
        segments = parse_vtt(vtt)
        if segments:
            return segments
        raise RuntimeError("empty VTT output")
    except Exception as e:
        raise NoTranscriptAvailable(
            f"transcript unavailable for {video_id}: "
            f"youtube-transcript-api failed ({primary_error}), yt-dlp also failed ({e})"
        ) from e
