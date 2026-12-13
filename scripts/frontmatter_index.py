"""Frontmatter index reader — walks output directories and yields parsed frontmatter.

Shared by `yt-notes retag`, `yt-notes rederive`, and (eventually) `yt-notes search`.
Each consumer applies its own filter logic on top of the raw stream.

Phase 2 reads from one or more directories (the Obsidian output_dir from
`recipes/notes.md`). Multiple recipes with `output_role: queryable` would each
contribute their own root.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import frontmatter


def iter_notes(
    roots: list[Path],
    *,
    filter_topic: str | None = None,
    filter_tag: str | None = None,
    filter_video_id: str | None = None,
) -> Iterator[tuple[Path, dict]]:
    """Walk `roots` and yield `(path, frontmatter_dict)` for each markdown note.

    Skips files without YAML frontmatter (treated as not-our-notes).
    Skips non-.md files.
    Optionally filters by exact `topic`, by `tag` membership, or by `video_id`.
    All filters AND together when multiple are passed.
    """
    for root in roots:
        root = Path(root)
        if not root.exists():
            continue
        for path in sorted(root.rglob("*.md")):
            if not path.is_file():
                continue
            try:
                post = frontmatter.load(str(path))
            except Exception:
                # Skip files frontmatter can't parse
                continue
            if not post.metadata:
                continue
            fm = dict(post.metadata)
            if filter_topic is not None and fm.get("topic") != filter_topic:
                continue
            if filter_tag is not None and filter_tag not in (fm.get("tags") or []):
                continue
            if filter_video_id is not None and fm.get("video_id") != filter_video_id:
                continue
            yield path, fm
