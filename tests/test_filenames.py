"""Tests for scripts/filenames.py — slug, video-id, date reformat, path templates."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.filenames import (
    extract_video_id,
    format_published_date,
    render_filename,
    slug_from_title,
)


class TestSlugFromTitle:
    def test_basic(self):
        assert (
            slug_from_title("The ULTIMATE Wyckoff Trading Course")
            == "the-ultimate-wyckoff-trading-course"
        )

    def test_strips_punctuation(self):
        assert slug_from_title("How to: trade smart!") == "how-to-trade-smart"

    def test_collapses_repeated_dashes(self):
        assert slug_from_title("a -- b -- c") == "a-b-c"

    def test_strips_leading_trailing_dashes(self):
        assert slug_from_title("-foo-") == "foo"

    def test_truncates_long_titles(self):
        long_title = "word " * 50
        result = slug_from_title(long_title)
        assert len(result) <= 80  # default max
        assert not result.endswith("-")

    def test_truncates_to_explicit_max(self):
        assert len(slug_from_title("very long title indeed " * 10, max_len=30)) <= 30

    def test_handles_unicode(self):
        # ï → i (accent stripped), — → - (em-dash becomes separator)
        assert slug_from_title("Naïve Bayes — Tutorial") == "naive-bayes-tutorial"

    def test_empty_falls_back(self):
        assert slug_from_title("") == "untitled"
        assert slug_from_title("!!!") == "untitled"


class TestExtractVideoId:
    def test_standard_watch_url(self):
        assert extract_video_id("https://www.youtube.com/watch?v=AbCdEfGh123") == "AbCdEfGh123"

    def test_short_url(self):
        assert extract_video_id("https://youtu.be/AbCdEfGh123") == "AbCdEfGh123"

    def test_url_with_query_params(self):
        assert (
            extract_video_id("https://www.youtube.com/watch?v=AbCdEfGh123&t=120s&list=PL123")
            == "AbCdEfGh123"
        )

    def test_embed_url(self):
        assert extract_video_id("https://www.youtube.com/embed/AbCdEfGh123") == "AbCdEfGh123"

    def test_short_form_with_timestamp(self):
        assert extract_video_id("https://youtu.be/AbCdEfGh123?t=120") == "AbCdEfGh123"

    def test_raw_id_passthrough(self):
        assert extract_video_id("AbCdEfGh123") == "AbCdEfGh123"

    def test_invalid_raises(self):
        with pytest.raises(ValueError, match="not.*YouTube"):
            extract_video_id("https://example.com/foo")

    def test_too_short_raises(self):
        with pytest.raises(ValueError):
            extract_video_id("https://www.youtube.com/watch?v=abc")


class TestFormatPublishedDate:
    def test_yt_dlp_format(self):
        assert format_published_date("20241115") == "2024-11-15"

    def test_already_iso(self):
        # Pass-through for already-ISO inputs
        assert format_published_date("2024-11-15") == "2024-11-15"

    def test_unknown(self):
        assert format_published_date("unknown") == "unknown"
        assert format_published_date(None) == "unknown"
        assert format_published_date("") == "unknown"

    def test_invalid_format_raises(self):
        with pytest.raises(ValueError):
            format_published_date("not-a-date")


class TestRenderFilename:
    def test_basic_substitution(self):
        result = render_filename(
            "{published_date}-{video_id}-{slug}.md",
            published_date="2024-11-15",
            video_id="dQw4w9WgXcQ",
            slug="rick-rolling",
        )
        assert result == "2024-11-15-dQw4w9WgXcQ-rick-rolling.md"

    def test_unknown_variable_raises(self):
        with pytest.raises(KeyError):
            render_filename("{published_date}-{title}.md", published_date="2024-11-15")

    def test_html_pattern(self):
        result = render_filename(
            "{published_date}-{video_id}-{slug}.html",
            published_date="2024-11-15",
            video_id="abc",
            slug="title",
        )
        assert result == "2024-11-15-abc-title.html"
