"""Filename helpers — slug generation, video-ID extraction, date reformat, template rendering."""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime

# 11-char YouTube video IDs are URL-safe base64: A-Z, a-z, 0-9, -, _
_YT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")

# Match `?v=VIDEOID`, `youtu.be/VIDEOID`, `/embed/VIDEOID`, `/shorts/VIDEOID`
_YT_URL_PATTERNS = [
    re.compile(r"[?&]v=([A-Za-z0-9_-]{11})\b"),
    re.compile(r"youtu\.be/([A-Za-z0-9_-]{11})\b"),
    re.compile(r"/embed/([A-Za-z0-9_-]{11})\b"),
    re.compile(r"/shorts/([A-Za-z0-9_-]{11})\b"),
]


def slug_from_title(title: str, *, max_len: int = 80) -> str:
    """Turn a video title into a filename-safe slug.

    Lowercase, strip non-ASCII, replace non-alphanumeric runs with `-`, trim.
    Returns "untitled" if the input contains no alphanumeric characters.
    """
    # Normalize unicode → ascii (strips accents)
    normalized = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode("ascii")
    # Lowercase + replace non-alphanumeric runs with single dash
    slug = re.sub(r"[^a-z0-9]+", "-", normalized.lower())
    # Strip leading/trailing dashes
    slug = slug.strip("-")
    if not slug:
        return "untitled"
    if len(slug) > max_len:
        slug = slug[:max_len].rstrip("-")
    return slug


def extract_video_id(url_or_id: str) -> str:
    """Pull the 11-char YouTube video ID out of any common YouTube URL form, or pass through if already an ID.

    Raises ValueError if no valid 11-char ID can be extracted.
    """
    if not url_or_id:
        raise ValueError("empty input — cannot extract video ID")

    # Already a bare 11-char ID
    if _YT_ID_RE.match(url_or_id):
        return url_or_id

    if "youtube.com" not in url_or_id and "youtu.be" not in url_or_id:
        raise ValueError(f"not a YouTube URL: {url_or_id!r}")

    for pattern in _YT_URL_PATTERNS:
        m = pattern.search(url_or_id)
        if m:
            return m.group(1)

    raise ValueError(f"could not extract video ID from URL: {url_or_id!r}")


def format_published_date(raw: str | None) -> str:
    """Convert yt-dlp's `upload_date` (YYYYMMDD) to ISO-8601 (YYYY-MM-DD).

    Pass-through for already-ISO inputs and for missing values.
    Raises ValueError for malformed non-empty input.
    """
    if not raw or raw == "unknown":
        return "unknown"

    # Already ISO-8601 YYYY-MM-DD
    if re.match(r"^\d{4}-\d{2}-\d{2}$", raw):
        # Validate the date is real
        try:
            datetime.strptime(raw, "%Y-%m-%d")
        except ValueError as e:
            raise ValueError(f"invalid ISO date {raw!r}: {e}") from e
        return raw

    # yt-dlp YYYYMMDD
    if re.match(r"^\d{8}$", raw):
        try:
            dt = datetime.strptime(raw, "%Y%m%d")
        except ValueError as e:
            raise ValueError(f"invalid YYYYMMDD date {raw!r}: {e}") from e
        return dt.strftime("%Y-%m-%d")

    raise ValueError(f"unrecognized date format: {raw!r}")


def render_filename(pattern: str, **vars: str) -> str:
    """Substitute `{name}` placeholders in the pattern.

    Raises KeyError if the pattern references a variable not in `vars`.
    """
    return pattern.format(**vars)
