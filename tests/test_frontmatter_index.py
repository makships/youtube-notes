"""Tests for scripts/frontmatter_index.py — walks output dirs, yields (path, frontmatter)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.frontmatter_index import iter_notes


def _write_note(path: Path, fm: dict, body: str = "") -> None:
    """Write a markdown file with YAML frontmatter."""
    lines = ["---"]
    for k, v in fm.items():
        if isinstance(v, list):
            lines.append(f"{k}: [{', '.join(repr(x) for x in v)}]")
        elif isinstance(v, str):
            lines.append(f"{k}: {v}")
        else:
            lines.append(f"{k}: {v}")
    lines.append("---")
    lines.append("")
    lines.append(body)
    path.write_text("\n".join(lines))


class TestIterNotes:
    def test_yields_all_md_files_with_frontmatter(self, tmp_path):
        _write_note(tmp_path / "a.md", {"topic": "finance", "tags": ["x"]}, "body A")
        _write_note(tmp_path / "b.md", {"topic": "ai", "tags": ["y"]}, "body B")
        results = list(iter_notes([tmp_path]))
        assert len(results) == 2

    def test_yields_path_and_metadata_dict(self, tmp_path):
        _write_note(tmp_path / "a.md", {"topic": "finance", "tags": ["wyckoff"]}, "body")
        path, fm = next(iter_notes([tmp_path]))
        assert path == tmp_path / "a.md"
        assert fm["topic"] == "finance"
        assert fm["tags"] == ["wyckoff"]

    def test_walks_subdirectories(self, tmp_path):
        sub = tmp_path / "subdir"
        sub.mkdir()
        _write_note(tmp_path / "top.md", {"topic": "ai"})
        _write_note(sub / "nested.md", {"topic": "finance"})
        paths = sorted(str(p) for p, _ in iter_notes([tmp_path]))
        assert len(paths) == 2

    def test_skips_files_without_frontmatter(self, tmp_path):
        (tmp_path / "no-fm.md").write_text("# Just a heading\n\nNo frontmatter here.")
        _write_note(tmp_path / "with-fm.md", {"topic": "ai"})
        results = list(iter_notes([tmp_path]))
        assert len(results) == 1

    def test_skips_non_md_files(self, tmp_path):
        _write_note(tmp_path / "a.md", {"topic": "ai"})
        (tmp_path / "b.txt").write_text("---\ntopic: finance\n---\nbody")
        results = list(iter_notes([tmp_path]))
        assert len(results) == 1

    def test_walks_multiple_dirs(self, tmp_path):
        d1 = tmp_path / "d1"
        d1.mkdir()
        d2 = tmp_path / "d2"
        d2.mkdir()
        _write_note(d1 / "a.md", {"topic": "ai"})
        _write_note(d2 / "b.md", {"topic": "finance"})
        results = list(iter_notes([d1, d2]))
        assert len(results) == 2

    def test_nonexistent_dir_yields_nothing(self, tmp_path):
        results = list(iter_notes([tmp_path / "does-not-exist"]))
        assert results == []

    def test_filter_by_topic(self, tmp_path):
        _write_note(tmp_path / "a.md", {"topic": "finance"})
        _write_note(tmp_path / "b.md", {"topic": "ai"})
        _write_note(tmp_path / "c.md", {"topic": "finance"})

        finance = list(iter_notes([tmp_path], filter_topic="finance"))
        assert len(finance) == 2

    def test_filter_by_tag(self, tmp_path):
        _write_note(
            tmp_path / "a.md",
            {"topic": "finance", "tags": ["swing-trading", "wyckoff"]},
        )
        _write_note(tmp_path / "b.md", {"topic": "finance", "tags": ["options"]})
        _write_note(tmp_path / "c.md", {"topic": "finance", "tags": ["wyckoff"]})

        wyckoff = list(iter_notes([tmp_path], filter_tag="wyckoff"))
        assert len(wyckoff) == 2

    def test_filter_by_topic_and_tag(self, tmp_path):
        _write_note(tmp_path / "a.md", {"topic": "finance", "tags": ["wyckoff"]})
        _write_note(tmp_path / "b.md", {"topic": "ai", "tags": ["wyckoff"]})

        results = list(iter_notes([tmp_path], filter_topic="finance", filter_tag="wyckoff"))
        assert len(results) == 1
        assert results[0][1]["topic"] == "finance"

    def test_filter_by_video_id(self, tmp_path):
        _write_note(tmp_path / "a.md", {"topic": "ai", "video_id": "vid111111111"})
        _write_note(tmp_path / "b.md", {"topic": "ai", "video_id": "vid222222222"})
        results = list(iter_notes([tmp_path], filter_video_id="vid111111111"))
        assert len(results) == 1
