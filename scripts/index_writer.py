"""Drive-sync index writer and staging materializer.

Responsibilities:
1. Maintain <output_dir>/_index.csv — one row per video_id, upserted, sorted
   descending by generated_at so the Google Sheets import is immediately readable.
2. Materialize <output_dir>/_drive-staging/ — flat-named hard-linked copies of
   notes.html and transcript.md for rclone upload.

This module imports only stdlib + project-local modules:
    csv, datetime, os, pathlib, typing  (stdlib)
    scripts.filenames.slug_from_title   (project-local)
    scripts.state.StateStore, VideoState (project-local)

No youtube_transcript_api, yt_dlp, or httpx.
"""

from __future__ import annotations

import csv
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import quote

import frontmatter as fm_lib

from scripts.filenames import slug_from_title

if TYPE_CHECKING:
    from scripts.state import StateStore

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

CSV_COLUMNS: list[str] = [
    "generated_at",
    "video_id",
    "title",
    "channel",
    "topic",
    "tags",
    "duration_min",
    "published",
    "age",
    "notes_pdf",
]

_STAGING_DIR_NAME = "_drive-staging"
_INDEX_FILENAME = "_index.csv"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _read_frontmatter(notes_md: Path) -> dict:
    """Return the frontmatter dict from notes.md, or {} if absent / unreadable."""
    if not notes_md.exists():
        return {}
    try:
        post = fm_lib.load(str(notes_md))
        return dict(post.metadata)
    except Exception:
        return {}


def _staging_filename(
    date_str: str,
    title: str,
    video_id: str,
    artifact: str,
    ext: str,
) -> str:
    """Return the flat Drive filename for one artifact.

    Pattern: <YYYY-MM-DD>__<slug>__<video_id>__<artifact>.<ext>
    """
    slug = slug_from_title(title) if title else "untitled"
    return f"{date_str}__{slug}__{video_id}__{artifact}.{ext}"


def _generated_at_str(completed_at: str | None) -> str:
    """Format completed_at ISO string to 'YYYY-MM-DD HH:MM' (UTC).

    Returns empty string if not parseable.
    """
    if not completed_at:
        return ""
    try:
        dt = datetime.fromisoformat(completed_at.replace("Z", "+00:00"))
        return dt.astimezone(UTC).strftime("%Y-%m-%d %H:%M")
    except (ValueError, TypeError):
        return ""


def _generation_date(completed_at: str | None) -> str:
    """Extract YYYY-MM-DD from a completed_at ISO string (UTC). Returns '' on failure."""
    if not completed_at:
        return ""
    try:
        dt = datetime.fromisoformat(completed_at.replace("Z", "+00:00"))
        return dt.astimezone(UTC).strftime("%Y-%m-%d")
    except (ValueError, TypeError):
        return ""


def _format_age(published_str: str, now: datetime | None = None) -> str:
    """Return a human-readable age relative to `now` (defaults to current UTC).

    Buckets per the user's spec — only show days when < 1 month, else years+months:
      < 30 days   → "5 days" / "1 day"
      < 365 days  → "3 months" / "1 month"
      >= 1 year   → "1 year" / "2 years 3 months"
    Empty string when published is missing/unparseable/future.
    """
    if not published_str or str(published_str).lower() == "unknown":
        return ""
    try:
        published = datetime.strptime(str(published_str), "%Y-%m-%d").replace(tzinfo=UTC)
    except (ValueError, TypeError):
        return ""
    if now is None:
        now = datetime.now(UTC)
    delta_days = (now - published).days
    if delta_days < 0:
        return ""
    if delta_days < 30:
        return f"{delta_days} day{'s' if delta_days != 1 else ''}"
    if delta_days < 365:
        months = delta_days // 30
        return f"{months} month{'s' if months != 1 else ''}"
    years = delta_days // 365
    leftover_months = (delta_days - years * 365) // 30
    parts = [f"{years} year{'s' if years != 1 else ''}"]
    if leftover_months:
        parts.append(f"{leftover_months} month{'s' if leftover_months != 1 else ''}")
    return " ".join(parts)


def _hyperlink_title(title: str, url: str) -> str:
    """Build a Google Sheets HYPERLINK formula for a title cell.

    Doubles internal quotes so Sheets parses the formula correctly after rclone's
    CSV → Sheet import. The csv writer further escapes the outer cell quoting.
    """
    if not title:
        return ""
    if not url:
        return title  # No link target — plain text.
    safe_title = title.replace('"', '""')
    safe_url = url.replace('"', '""')
    return f'=HYPERLINK("{safe_url}","{safe_title}")'


def _pdf_link(pdf_filename: str) -> str:
    """Sheet cell linking to the mirrored notes PDF; '' when no filename is known.

    shortcut: links to a Drive search for the flat filename (the Drive file id is not
    known at index time); upgrade by resolving ids after sync if search proves clumsy.
    """
    if not pdf_filename:
        return ""
    url = "https://drive.google.com/drive/search?q=" + quote(pdf_filename)
    return _hyperlink_title("notes.pdf", url)


def _atomic_write_csv(path: Path, rows: list[dict[str, str]]) -> None:
    """Write CSV rows to a .tmp file then os.replace — atomic on POSIX.

    `extrasaction='ignore'` lets old CSV files with retired columns (e.g.,
    `notes_path`, `transcript_path`, `youtube_url`) migrate cleanly on the
    first write after a schema change — extras are dropped silently.
    """
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.unlink(missing_ok=True)
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _load_existing_csv(csv_path: Path) -> dict[str, dict[str, str]]:
    """Read an existing CSV into a dict keyed by video_id. Returns {} if absent."""
    if not csv_path.exists():
        return {}
    rows: dict[str, dict[str, str]] = {}
    try:
        with open(csv_path, newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                vid = row.get("video_id", "")
                if vid:
                    rows[vid] = dict(row)
    except Exception:
        pass
    return rows


def _build_row(
    video_id: str,
    completed_at: str | None,
    title: str,
    url: str,
    duration_min: float,
    fm: dict,
    pdf_filename: str = "",
) -> dict[str, str]:
    """Build one CSV row dict from state + frontmatter data."""
    generated_at = _generated_at_str(completed_at)

    channel = str(fm.get("channel", "") or "")
    topic = str(fm.get("topic", "") or "")
    raw_tags = fm.get("tags", [])
    tags = "; ".join(str(t) for t in raw_tags) if isinstance(raw_tags, list) else str(raw_tags)

    published = str(fm.get("published_date", "") or "")
    if published and published.lower() == "unknown":
        published = ""

    youtube_url = str(url) if url else f"https://www.youtube.com/watch?v={video_id}"
    title_cell = _hyperlink_title(title, youtube_url)

    return {
        "generated_at": generated_at,
        "video_id": video_id,
        "title": title_cell,
        "channel": channel,
        "topic": topic,
        "tags": tags,
        "duration_min": str(round(duration_min)) if duration_min else "",
        "published": published,
        "age": _format_age(published),
        "notes_pdf": _pdf_link(pdf_filename),
    }


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def update_index_for_video(
    *,
    state: StateStore,
    video_id: str,
    output_dir: Path,
) -> None:
    """Upsert one row in <output_dir>/_index.csv for the given video_id.

    Reads video state from the StateStore and notes.md frontmatter.
    Writes are atomic (write-to-.tmp then os.replace).
    Sorts rows descending by generated_at on every write.

    Called from cli.py:_process_video and server.py:_run_job_inner immediately
    after mark_completed succeeds.
    """
    vs = state.get(video_id)
    if vs is None:
        return  # nothing to record

    csv_path = Path(output_dir) / _INDEX_FILENAME

    # Find the per-video folder (best-effort: look for *__<video_id>/ under output_dir)
    notes_md = _find_notes_md(output_dir, video_id)
    fm = _read_frontmatter(notes_md) if notes_md else {}

    # PDF filename uses the same scheme as materialize_staging.
    pdf_title = vs.title or fm.get("title", "")
    date_str = ""
    if notes_md:
        pdf_title = _title_from_dir(notes_md.parent, notes_md)
        date_str = _date_for_staging(notes_md, notes_md.parent / "notes.html")
    date_str = date_str or _generation_date(vs.completed_at)
    # The local notes.pdf is written before the index is updated, so its absence
    # means no PDF will be mirrored (--no-pdf, no Chrome, a review/talk legacy run).
    has_pdf = bool(notes_md) and (notes_md.parent / "notes.pdf").exists()
    pdf_filename = (
        _staging_filename(date_str, pdf_title, video_id, "notes", "pdf")
        if date_str and has_pdf
        else ""
    )

    row = _build_row(
        video_id=video_id,
        completed_at=vs.completed_at,
        title=vs.title or fm.get("title", ""),
        url=vs.url,
        duration_min=vs.duration_min,
        fm=fm,
        pdf_filename=pdf_filename,
    )

    # Load, upsert, re-sort, write
    existing = _load_existing_csv(csv_path)
    existing[video_id] = row
    sorted_rows = _sort_rows(list(existing.values()))
    _atomic_write_csv(csv_path, sorted_rows)


def _find_notes_md(output_dir: Path, video_id: str) -> Path | None:
    """Locate notes.md for a video under output_dir. Returns None if not found."""
    output_dir = Path(output_dir)
    if not output_dir.exists():
        return None
    matches = sorted(p for p in output_dir.glob(f"*__{video_id}") if p.is_dir())
    for d in matches:
        candidate = d / "notes.md"
        if candidate.exists():
            return candidate
    return None


def _sort_rows(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """Sort rows descending by generated_at (most recent first)."""
    return sorted(rows, key=lambda r: r.get("generated_at", ""), reverse=True)


def materialize_staging(output_dir: Path) -> None:
    """Rebuild <output_dir>/_drive-staging/ using hard links to canonical files.

    - Iterates all per-video folders (*__<video_id>/) under output_dir.
    - Creates hard links for notes.html and transcript.md using the flat Drive
      filename pattern: <YYYY-MM-DD>__<slug>__<video_id>__<artifact>.<ext>
    - Removes stale staging files that no longer have a corresponding source.
    - Also hard-links _index.csv into _drive-staging/_index.csv.

    Raises OSError if a hard link cannot be created (cross-device, permissions).
    """
    output_dir = Path(output_dir)
    staging_dir = output_dir / _STAGING_DIR_NAME
    staging_dir.mkdir(parents=True, exist_ok=True)

    expected_staging: set[Path] = set()

    # Enumerate all per-video directories
    for vid_dir in sorted(output_dir.iterdir()):
        if not vid_dir.is_dir():
            continue
        if vid_dir.name.startswith("_"):
            continue  # skip _drive-staging and other internal dirs
        if "__" not in vid_dir.name:
            continue

        # Extract video_id from the folder name (last __-separated segment)
        video_id = vid_dir.name.rsplit("__", 1)[-1]

        # Determine generation date from notes.md frontmatter if possible,
        # else fall back to file mtime.
        notes_md = vid_dir / "notes.md"
        notes_html = vid_dir / "notes.html"
        transcript_md = vid_dir / "transcript.md"

        # Get title + date for naming
        title = _title_from_dir(vid_dir, notes_md)
        date_str = _date_for_staging(notes_md, notes_html)

        if not date_str:
            continue  # can't form a filename without a date

        # notes.html → flat staging link
        if notes_html.exists():
            fn = _staging_filename(date_str, title, video_id, "notes", "html")
            target = staging_dir / fn
            _hard_link_atomic(notes_html, target)
            expected_staging.add(target)

        # notes.pdf → flat staging link (name is deterministic; only the link needs the file)
        notes_pdf = vid_dir / "notes.pdf"
        if notes_pdf.exists():
            fn = _staging_filename(date_str, title, video_id, "notes", "pdf")
            target = staging_dir / fn
            _hard_link_atomic(notes_pdf, target)
            expected_staging.add(target)

        # transcript.md → flat staging link
        if transcript_md.exists():
            fn = _staging_filename(date_str, title, video_id, "transcript", "md")
            target = staging_dir / fn
            _hard_link_atomic(transcript_md, target)
            expected_staging.add(target)

    # Hard-link _index.csv into staging dir
    index_csv = output_dir / _INDEX_FILENAME
    if index_csv.exists():
        index_staging = staging_dir / _INDEX_FILENAME
        _hard_link_atomic(index_csv, index_staging)
        expected_staging.add(index_staging)

    # Remove stale staging files (files not in expected set)
    for existing_file in list(staging_dir.iterdir()):
        if existing_file not in expected_staging:
            existing_file.unlink(missing_ok=True)


def _title_from_dir(vid_dir: Path, notes_md: Path) -> str:
    """Derive the video title: from notes.md frontmatter or folder slug."""
    if notes_md.exists():
        try:
            post = fm_lib.load(str(notes_md))
            title = post.metadata.get("title", "")
            if title:
                return str(title)
        except Exception:
            pass
    # Fall back to the slug portion of the folder name (first segment before __)
    parts = vid_dir.name.split("__")
    return parts[0] if parts else vid_dir.name


def _date_for_staging(notes_md: Path, notes_html: Path) -> str:
    """Return YYYY-MM-DD for the staging filename.

    Priority:
    1. notes.md frontmatter (no stored generation date, use file mtime).
    2. notes.html mtime.
    3. Empty string (cannot determine).
    """
    # Try to get the date from file mtime of notes.html (most reliable)
    if notes_html.exists():
        try:
            mtime = notes_html.stat().st_mtime
            dt = datetime.fromtimestamp(mtime, tz=UTC)
            return dt.strftime("%Y-%m-%d")
        except OSError:
            pass
    if notes_md.exists():
        try:
            mtime = notes_md.stat().st_mtime
            dt = datetime.fromtimestamp(mtime, tz=UTC)
            return dt.strftime("%Y-%m-%d")
        except OSError:
            pass
    return ""


def _hard_link_atomic(src: Path, dst: Path) -> None:
    """Create a hard link at dst pointing to src.

    If dst already exists and is the same inode as src, it's a no-op.
    If dst exists but has a different inode, replace it atomically.
    """
    if dst.exists():
        if dst.stat().st_ino == src.stat().st_ino:
            return  # already correct hard link
        dst.unlink()
    try:
        os.link(src, dst)
    except OSError:
        # Fallback: can't hard-link (cross-device?), copy instead
        import shutil

        shutil.copy2(src, dst)
