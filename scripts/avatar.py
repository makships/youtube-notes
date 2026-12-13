"""Channel avatar for the notes title area.

One `yt-dlp` channel lookup (about a second) gives the avatar URL; the image is
downloaded at a small square size and cached per channel, so later videos from the
same channel cost nothing. Any failure returns None: the avatar is decoration and never
blocks a run.
"""

from __future__ import annotations

import base64
import json
import logging
import re
import subprocess
import time
from pathlib import Path

import httpx

from scripts.sources import VideoRef

log = logging.getLogger(__name__)

CACHE_DIR = Path.home() / ".cache" / "youtube-notes" / "avatars"
MISS_TTL_SEC = 7 * 24 * 3600  # retry a channel with no avatar after a week
_SIZE_SUFFIX = "=s176-c-k-c0x00ffffff-no-rj"  # yt3 image URLs take a size suffix


def _cache_key(handle: str) -> str:
    return re.sub(r"[^a-z0-9_-]+", "-", handle.lower()).strip("-")


def channel_avatar(video: VideoRef, *, cache_dir: Path | None = None) -> bytes | None:
    """JPEG bytes of the video's YouTube channel avatar, or None."""
    handle = (video.channel_handle or "").strip()
    if video.source_kind != "youtube" or not handle:
        return None
    handle = handle if handle.startswith("@") else f"@{handle}"
    cache = (cache_dir or CACHE_DIR) / f"{_cache_key(handle)}.jpg"
    if cache.exists() and cache.stat().st_size:
        return cache.read_bytes()
    miss = cache.with_suffix(".none")
    if miss.exists() and time.time() - miss.stat().st_mtime < MISS_TTL_SEC:
        return None  # looked up recently and found nothing; skip the slow lookup
    try:
        out = subprocess.run(
            [
                "yt-dlp",
                "--flat-playlist",
                "--playlist-items",
                "0",
                "-J",
                f"https://www.youtube.com/{handle}",
            ],
            capture_output=True,
            text=True,
            timeout=60,
            check=True,
        ).stdout
        thumbs = json.loads(out).get("thumbnails") or []
        avatar = next((t for t in thumbs if t.get("id") == "avatar_uncropped"), None)
        if not avatar:
            miss.parent.mkdir(parents=True, exist_ok=True)
            miss.touch()
            return None
        resp = httpx.get(
            avatar["url"].split("=")[0] + _SIZE_SUFFIX, timeout=30, follow_redirects=True
        )
        resp.raise_for_status()
        if not resp.headers.get("content-type", "").startswith("image/"):
            return None
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_bytes(resp.content)
        return resp.content
    except Exception as e:  # decoration only; log and carry on
        log.warning("channel avatar skipped for %s: %s", handle, str(e)[:200])
        return None


def avatar_img_html(data: bytes | None, alt: str) -> str:
    """Inline <img> (data URI, so the page stays one self-contained file)."""
    if not data:
        return ""
    b64 = base64.b64encode(data).decode()
    alt = alt.replace('"', "&quot;").replace("<", "&lt;")
    return f'<img class="channel-avatar" src="data:image/jpeg;base64,{b64}" alt="{alt}">'
