"""Tests for scripts/frames.py — S1 manual-frame workflow."""

from __future__ import annotations

from pathlib import Path

from scripts.frames import (
    Frame,
    _fmt_caption,
    _fmt_filename,
    _fmt_frame_embed,
    embed_frames_in_markdown,
    read_manual_frames,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_frame(
    timestamp_sec: float = 300.0,
    *,
    name: str = "005m00s.png",
) -> Frame:
    return Frame(
        path=Path(f"/tmp/assets/{name}"),
        timestamp_sec=timestamp_sec,
        caption=_fmt_caption(timestamp_sec),
    )


# ---------------------------------------------------------------------------
# _fmt_filename
# ---------------------------------------------------------------------------


class TestFmtFilename:
    def test_whole_minutes(self):
        assert _fmt_filename(300.0) == "005m00s"

    def test_seconds_only(self):
        assert _fmt_filename(37.0) == "000m37s"

    def test_large_timestamp(self):
        assert _fmt_filename(7577.0) == "126m17s"

    def test_zero(self):
        assert _fmt_filename(0.0) == "000m00s"

    def test_minutes_and_seconds(self):
        assert _fmt_filename(1637.0) == "027m17s"


# ---------------------------------------------------------------------------
# _fmt_caption
# ---------------------------------------------------------------------------


class TestFmtCaption:
    def test_whole_minutes(self):
        assert _fmt_caption(300.0) == "05:00"

    def test_seconds_only(self):
        assert _fmt_caption(37.0) == "00:37"

    def test_large_timestamp(self):
        assert _fmt_caption(7577.0) == "126:17"

    def test_zero(self):
        assert _fmt_caption(0.0) == "00:00"

    def test_minutes_and_seconds(self):
        assert _fmt_caption(1637.0) == "27:17"


# ---------------------------------------------------------------------------
# read_manual_frames
# ---------------------------------------------------------------------------


class TestReadManualFrames:
    def test_absent_directory_returns_no_frames(self, tmp_path):
        result = read_manual_frames(tmp_path / "nonexistent")
        assert result.status == "no_frames"
        assert result.frames == []

    def test_empty_directory_returns_no_frames(self, tmp_path):
        assets = tmp_path / "assets"
        assets.mkdir()
        result = read_manual_frames(assets)
        assert result.status == "no_frames"
        assert result.frames == []

    def test_single_png_reconstructed_correctly(self, tmp_path):
        assets = tmp_path / "assets"
        assets.mkdir()
        (assets / "027m17s.png").write_bytes(b"fake")
        result = read_manual_frames(assets)
        assert result.status == "ok"
        assert len(result.frames) == 1
        f = result.frames[0]
        assert f.timestamp_sec == 1637.0  # 27*60 + 17
        assert f.caption == "27:17"
        assert f.path.name == "027m17s.png"

    def test_frames_sorted_by_timestamp(self, tmp_path):
        assets = tmp_path / "assets"
        assets.mkdir()
        for name in ["126m48s.png", "016m28s.png", "087m09s.png"]:
            (assets / name).write_bytes(b"fake")
        result = read_manual_frames(assets)
        assert result.status == "ok"
        ts = [f.timestamp_sec for f in result.frames]
        assert ts == sorted(ts)
        assert ts[0] == 16 * 60 + 28  # 988
        assert ts[1] == 87 * 60 + 9  # 5229
        assert ts[2] == 126 * 60 + 48  # 7608

    def test_non_frame_files_ignored(self, tmp_path):
        assets = tmp_path / "assets"
        assets.mkdir()
        (assets / "027m17s.png").write_bytes(b"fake")
        (assets / "frames.json").write_text("{}")
        (assets / "README.md").write_text("notes")
        (assets / "thumb.jpg").write_bytes(b"jpg")
        result = read_manual_frames(assets)
        assert len(result.frames) == 1

    def test_zero_timestamp_frame(self, tmp_path):
        assets = tmp_path / "assets"
        assets.mkdir()
        (assets / "000m00s.png").write_bytes(b"fake")
        result = read_manual_frames(assets)
        assert result.frames[0].timestamp_sec == 0.0
        assert result.frames[0].caption == "00:00"


# ---------------------------------------------------------------------------
# _fmt_frame_embed
# ---------------------------------------------------------------------------


class TestFmtFrameEmbed:
    def test_contains_image_syntax(self):
        frame = _make_frame(1637.0, name="027m17s.png")
        embed = _fmt_frame_embed(frame, "Zx9_Yw8-Vu7")
        assert "![" in embed
        assert "assets/027m17s.png" in embed

    def test_contains_deep_link(self):
        frame = _make_frame(1637.0, name="027m17s.png")
        embed = _fmt_frame_embed(frame, "Zx9_Yw8-Vu7")
        assert "https://youtu.be/Zx9_Yw8-Vu7?t=1637" in embed

    def test_contains_caption(self):
        frame = _make_frame(1637.0, name="027m17s.png")
        embed = _fmt_frame_embed(frame, "Zx9_Yw8-Vu7")
        assert "*27:17*" in embed

    def test_timestamp_truncated_to_int(self):
        frame = _make_frame(1637.7, name="027m17s.png")
        embed = _fmt_frame_embed(frame, "abc")
        assert "?t=1637" in embed


# ---------------------------------------------------------------------------
# embed_frames_in_markdown
# ---------------------------------------------------------------------------


_SAMPLE_MARKDOWN = """\
## TLDR

Two sentences about the video.

## Concept · Market Types

*Subtitle line.*

Intro paragraph.

- Bullet with timestamp [18:19]
- Another bullet [20:00]

## Concept · Trend Analysis

*Another subtitle.*

More intro prose.

- Trend bullet [27:17]
- Second trend bullet [30:00]

## Key Takeaways

- Final point [35:00]
"""


class TestEmbedFramesInMarkdown:
    def test_no_frames_returns_unchanged(self):
        result = embed_frames_in_markdown(_SAMPLE_MARKDOWN, [], "vid123")
        assert result == _SAMPLE_MARKDOWN

    def test_frame_inserted_after_correct_heading(self):
        # Frame at 27:17 should land in "Trend Analysis" section (starts at 27:17)
        frame = _make_frame(timestamp_sec=1637.0, name="027m17s.png")  # 27:17
        result = embed_frames_in_markdown(_SAMPLE_MARKDOWN, [frame], "Zx9_Yw8-Vu7")

        lines = result.splitlines()
        trend_heading_idx = next(i for i, line in enumerate(lines) if "Trend Analysis" in line)
        market_heading_idx = next(i for i, line in enumerate(lines) if "Market Types" in line)

        embed_idx = next((i for i, line in enumerate(lines) if "027m17s.png" in line), None)
        assert embed_idx is not None
        assert embed_idx > trend_heading_idx
        assert embed_idx > market_heading_idx

    def test_frame_before_all_sections_goes_to_first_heading(self):
        frame = _make_frame(timestamp_sec=4.0, name="000m04s.png")
        result = embed_frames_in_markdown(_SAMPLE_MARKDOWN, [frame], "vid")
        lines = result.splitlines()
        first_heading_idx = next(i for i, line in enumerate(lines) if line.startswith("## "))
        embed_idx = next((i for i, line in enumerate(lines) if "000m04s.png" in line), None)
        assert embed_idx is not None
        assert embed_idx > first_heading_idx

    def test_multiple_frames_sorted_in_section(self):
        f1 = _make_frame(timestamp_sec=1637.0, name="027m17s.png")
        f2 = _make_frame(timestamp_sec=1800.0, name="030m00s.png")
        result = embed_frames_in_markdown(_SAMPLE_MARKDOWN, [f1, f2], "vid")
        idx1 = result.index("027m17s.png")
        idx2 = result.index("030m00s.png")
        assert idx1 < idx2

    def test_no_sections_appends_captured_frames_block(self):
        plain_md = "Some prose without any headings.\n"
        frame = _make_frame(100.0, name="001m40s.png")
        result = embed_frames_in_markdown(plain_md, [frame], "vid")
        assert "## Captured Frames" in result
        assert "001m40s.png" in result

    def test_embed_contains_deep_link(self):
        frame = _make_frame(1099.0, name="018m19s.png")
        result = embed_frames_in_markdown(_SAMPLE_MARKDOWN, [frame], "Zx9_Yw8-Vu7")
        assert "https://youtu.be/Zx9_Yw8-Vu7?t=1099" in result

    def test_markdown_otherwise_unchanged(self):
        """Headings and body prose should be preserved verbatim."""
        frame = _make_frame(1637.0, name="027m17s.png")
        result = embed_frames_in_markdown(_SAMPLE_MARKDOWN, [frame], "vid")
        assert "## TLDR" in result
        assert "Two sentences about the video." in result
        assert "## Key Takeaways" in result

    def test_meta_sections_excluded_from_frame_placement(self):
        """Frames must never land in Key Takeaways, References Mentioned, etc.

        Regression test for the meta-section back-reference bug: LLMs put
        back-reference timestamps (e.g. [06:41]) in Key Takeaways, which
        causes the algorithm to pick those late sections as the best candidate
        for early frames — placing the image completely out of context.
        """
        md = """\
## Concept · Intro Topic

*Subtitle.*

Intro paragraph.

- First point [01:00]

## Concept · Main Topic

*Subtitle.*

Main content.

- Detail [16:28]

## Key Takeaways

- Point referencing intro [01:05]
- Point referencing main [16:30]

## References Mentioned

- **Some Book** — cited as example [01:10]
"""
        # Frame at 16:28 → should land in "Main Topic", NOT Key Takeaways / References
        frame = _make_frame(timestamp_sec=988.0, name="016m28s.png")  # 16:28
        result = embed_frames_in_markdown(md, [frame], "vid")

        lines = result.splitlines()
        embed_idx = next((i for i, line in enumerate(lines) if "016m28s.png" in line), None)
        kt_idx = next((i for i, line in enumerate(lines) if "## Key Takeaways" in line), None)
        ref_idx = next(
            (i for i, line in enumerate(lines) if "## References Mentioned" in line), None
        )

        assert embed_idx is not None, "embed should be present"
        assert kt_idx is not None and embed_idx < kt_idx, "frame must appear before Key Takeaways"
        assert ref_idx is not None and embed_idx < ref_idx, (
            "frame must appear before References Mentioned"
        )
