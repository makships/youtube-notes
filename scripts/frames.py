"""Manual frame integration for youtube-notes — S1 mode.

The auto-extraction pipeline (S0 — ffmpeg scene-detect + yt-dlp download + cv2 scoring)
was validated on 2026-06-07 and found to produce marginal output quality; the decision
was made to revert to the S1 workflow instead:

  1. User watches the video in YouTube with the Hammerspoon hotkey active (Cmd+1).
  2. Each keypress captures a screenshot via Shottr and writes it to assets/ using the
     filename convention ``<mmm>m<ss>s.png`` (e.g. ``016m28s.png`` for 16:28).
  3. After capture, the user re-runs ``yt-notes video <URL> --force`` (or runs it after
     capture on first run).  The pipeline calls ``read_manual_frames(assets_dir)`` which
     reconstructs Frame objects from the filenames already on disk.
  4. ``embed_frames_in_markdown`` places each frame after the heading of the section
     whose time-window it falls in, with a deep-linked caption.

Public API:
    read_manual_frames(assets_dir) -> FrameResult  (reads existing assets/*.png)
    embed_frames_in_markdown(markdown, frames, video_id) -> str  (pure, testable)
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass
class Frame:
    """One manually-captured frame from the Hammerspoon workflow."""

    path: Path  # absolute path to the PNG in assets/
    timestamp_sec: float  # video position in seconds (decoded from filename)
    caption: str  # "mm:ss" display label (e.g. "27:17")


@dataclass
class FrameResult:
    """Return value of read_manual_frames().

    status:
        "ok"        — ≥1 frame found in assets/ and reconstructed
        "no_frames" — assets/ exists but contains no ``*m*s.png`` files
    """

    status: str
    frames: list[Frame] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Filename helpers (shared with youtube-screenshots Hammerspoon convention)
# ---------------------------------------------------------------------------


def _fmt_filename(t: float) -> str:
    """Format seconds as filename-safe prefix: ``027m17s``."""
    m = int(t) // 60
    s = int(t) % 60
    return f"{m:03d}m{s:02d}s"


def _fmt_caption(t: float) -> str:
    """Format seconds as mm:ss display caption: ``27:17``."""
    m = int(t) // 60
    s = int(t) % 60
    return f"{m:02d}:{s:02d}"


# ---------------------------------------------------------------------------
# S1 — read manually-captured frames from assets/
# ---------------------------------------------------------------------------

_FRAME_RE = re.compile(r"^(\d+)m(\d+)s\.png$")


def read_manual_frames(assets_dir: Path) -> FrameResult:
    """Scan assets_dir for ``*m*s.png`` files and reconstruct Frame objects.

    The filename encodes the timestamp: ``016m28s.png`` → 16 min 28 sec = 988 s.
    Files are sorted by timestamp so embeds appear in chronological order.

    Returns FrameResult(status="no_frames") if the directory is empty or absent —
    the caller treats this the same as a first run before any screenshots are taken.
    """
    if not assets_dir.exists():
        return FrameResult(status="no_frames")

    frames: list[Frame] = []
    for p in sorted(assets_dir.iterdir()):
        m = _FRAME_RE.match(p.name)
        if not m:
            continue
        mins, secs = int(m.group(1)), int(m.group(2))
        t = float(mins * 60 + secs)
        frames.append(
            Frame(
                path=p,
                timestamp_sec=t,
                caption=_fmt_caption(t),
            )
        )

    return FrameResult(status="ok" if frames else "no_frames", frames=frames)


# ---------------------------------------------------------------------------
# Markdown frame embedding (D10/D12/D13)
# ---------------------------------------------------------------------------


def _fmt_frame_embed(frame: Frame, video_id: str) -> str:
    """Format one frame as a deep-linked clickable image with caption.

    D10: standard markdown image syntax wrapped in a YouTube deep-link;
         visible mm:ss caption on the line below.
    """
    t_sec = int(frame.timestamp_sec)
    alt = f"Frame at {frame.caption}"
    img_path = f"assets/{frame.path.name}"
    deep_link = f"https://youtu.be/{video_id}?t={t_sec}"
    return f"\n[![{alt}]({img_path})]({deep_link})\n*{frame.caption}*\n"


def embed_frames_in_markdown(
    markdown: str,
    frames: list[Frame],
    video_id: str,
) -> str:
    """Insert frame embeds immediately after the section heading each frame falls in.

    D13: frame on its own line after the heading, before body prose.
    D12: if frames is empty, returns markdown unchanged (no broken image links).

    Algorithm:
      1. Find all ## headings and their line indices.
      2. Exclude meta/structural sections (Key Takeaways, References Mentioned, etc.)
         whose timestamps are back-references to earlier video moments — including them
         would cause the placement heuristic to misfire.
      3. For each eligible section, collect [mm:ss] timestamps from its body to get t_min.
      4. For each frame, find the last eligible section whose t_min ≤ frame.timestamp_sec.
      5. Insert the embed immediately after that heading line.
    """
    if not frames:
        return markdown

    # Meta/structural sections that must never receive frame embeds.  Their
    # timestamps are back-references to earlier video moments (e.g. Key
    # Takeaways bullet [06:41] pointing back to the intro), so including them
    # in the placement algorithm causes frames to be placed far out of context.
    _SKIP_HEADING_PREFIXES = (
        "## TLDR",
        "## Key Takeaways",
        "## References Mentioned",
        "## Additional Links",
        "## Open Questions",
        "## Captured Frames",
    )

    ts_pattern = re.compile(r"\[(\d{1,3}):(\d{2})\]")

    def _ts_to_sec(m: re.Match[str]) -> float:
        return int(m.group(1)) * 60 + int(m.group(2))

    lines = markdown.splitlines(keepends=True)
    all_heading_indices = [i for i, line in enumerate(lines) if line.startswith("## ")]
    # Only Concept · / Workflow · sections are eligible targets for frame placement.
    heading_indices = [
        i
        for i in all_heading_indices
        if not any(lines[i].startswith(p) for p in _SKIP_HEADING_PREFIXES)
    ]

    if not heading_indices:
        # No eligible content sections — append a dedicated block at the end
        embeds = "\n".join(_fmt_frame_embed(f, video_id) for f in frames)
        return markdown.rstrip() + f"\n\n## Captured Frames\n\n{embeds}\n"

    # Build (heading_line_idx, t_min | None) per eligible section only.
    # next_h boundary uses all_heading_indices so the section body is correct.
    section_info: list[tuple[int, float | None]] = []
    for h_idx in heading_indices:
        h_pos_in_all = all_heading_indices.index(h_idx)
        next_h = (
            all_heading_indices[h_pos_in_all + 1]
            if h_pos_in_all + 1 < len(all_heading_indices)
            else len(lines)
        )
        section_text = "".join(lines[h_idx:next_h])
        timestamps = [_ts_to_sec(m) for m in ts_pattern.finditer(section_text)]
        section_info.append((h_idx, min(timestamps) if timestamps else None))

    # Map each frame to the best heading index
    frame_inserts: dict[int, list[Frame]] = {}
    for frame in sorted(frames, key=lambda f: f.timestamp_sec):
        best: int = heading_indices[0]  # fallback: first eligible section
        for h_idx, t_min in section_info:
            if t_min is not None and t_min <= frame.timestamp_sec:
                best = h_idx
        frame_inserts.setdefault(best, []).append(frame)

    # Rebuild lines with embeds injected after each target heading
    result: list[str] = []
    for i, line in enumerate(lines):
        result.append(line)
        if i in frame_inserts:
            for f in sorted(frame_inserts[i], key=lambda x: x.timestamp_sec):
                result.append(_fmt_frame_embed(f, video_id))

    return "".join(result)
