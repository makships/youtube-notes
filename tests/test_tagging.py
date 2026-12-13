"""Tests for scripts/tagging.py — L1 enforcement, L2 normalization, channel auto-add."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.tagging import (
    enforce,
    normalize_l2_tag,
    parse_taxonomy,
)


@pytest.fixture
def taxonomy_file(tmp_path):
    p = tmp_path / "_taxonomy.md"
    p.write_text("# L1 Topic Taxonomy\n\n- finance\n- ai\n- study\n- programming\n- business\n")
    return p


class TestParseTaxonomy:
    def test_basic(self, taxonomy_file):
        taxonomy = parse_taxonomy(taxonomy_file)
        assert taxonomy == ["finance", "ai", "study", "programming", "business"]

    def test_ignores_headings_and_blank_lines(self, tmp_path):
        p = tmp_path / "t.md"
        p.write_text("# L1\n\nIntro paragraph.\n\n- finance\n- ai\n\n## Notes\n\nMore prose.\n")
        assert parse_taxonomy(p) == ["finance", "ai"]

    def test_strips_whitespace(self, tmp_path):
        p = tmp_path / "t.md"
        p.write_text("-  finance  \n- ai\n")
        assert parse_taxonomy(p) == ["finance", "ai"]


class TestNormalizeL2Tag:
    def test_lowercase(self):
        assert normalize_l2_tag("Swing-Trading") == "swing-trading"

    def test_underscore_to_dash(self):
        assert normalize_l2_tag("claude_code") == "claude-code"

    def test_spaces_to_dash(self):
        assert normalize_l2_tag("Smart Money") == "smart-money"

    def test_strip_invalid_chars(self):
        assert normalize_l2_tag("VSA!?") == "vsa"

    def test_collapse_multiple_dashes(self):
        assert normalize_l2_tag("a -- b -- c") == "a-b-c"

    def test_strip_leading_trailing_dashes(self):
        assert normalize_l2_tag("-foo-") == "foo"

    def test_empty_returns_none(self):
        assert normalize_l2_tag("") is None
        assert normalize_l2_tag("!!!") is None


class TestEnforce:
    def test_valid_l1_passes_through(self, taxonomy_file):
        result = enforce(
            llm_frontmatter={"topic": "finance", "tags": ["swing-trading", "wyckoff"]},
            channel_handle="@FractalFlow",
            taxonomy_path=taxonomy_file,
        )
        assert result["topic"] == "finance"
        assert "swing-trading" in result["tags"]
        assert "wyckoff" in result["tags"]
        assert "fractalflow" in result["tags"]  # channel auto-added (normalized)

    def test_unknown_l1_coerces_to_uncategorized(self, taxonomy_file):
        result = enforce(
            llm_frontmatter={"topic": "personal-finance", "tags": ["budgeting"]},
            channel_handle="@SomeChannel",
            taxonomy_path=taxonomy_file,
        )
        assert result["topic"] == "uncategorized"
        assert result["warnings"] == [
            "L1 'personal-finance' not in taxonomy; coerced to uncategorized"
        ]

    def test_l1_case_insensitive_match(self, taxonomy_file):
        # 'Finance' (capitalized) should match the taxonomy 'finance'
        result = enforce(
            llm_frontmatter={"topic": "Finance", "tags": []},
            channel_handle="@x",
            taxonomy_path=taxonomy_file,
        )
        assert result["topic"] == "finance"

    def test_missing_topic_coerces_to_uncategorized(self, taxonomy_file):
        result = enforce(
            llm_frontmatter={"tags": ["x"]},
            channel_handle="@x",
            taxonomy_path=taxonomy_file,
        )
        assert result["topic"] == "uncategorized"

    def test_l2_normalized_and_deduped(self, taxonomy_file):
        result = enforce(
            llm_frontmatter={
                "topic": "ai",
                "tags": ["Claude Code", "claude-code", "CLAUDE_CODE"],
            },
            channel_handle="@AnthropicAI",
            taxonomy_path=taxonomy_file,
        )
        # All three should normalize to "claude-code" — dedupe leaves one
        assert result["tags"].count("claude-code") == 1

    def test_l2_capped_at_5_plus_channel(self, taxonomy_file):
        result = enforce(
            llm_frontmatter={
                "topic": "ai",
                "tags": ["t1", "t2", "t3", "t4", "t5", "t6", "t7"],
            },
            channel_handle="@chan",
            taxonomy_path=taxonomy_file,
        )
        # 5 LLM tags + 1 channel = 6 total. Over-emission warns.
        assert len(result["tags"]) == 6
        assert result["tags"][:5] == ["t1", "t2", "t3", "t4", "t5"]
        assert "chan" in result["tags"]
        assert any("trimmed" in w for w in result["warnings"])

    def test_l2_within_cap_no_warning(self, taxonomy_file):
        result = enforce(
            llm_frontmatter={"topic": "ai", "tags": ["t1", "t2", "t3"]},
            channel_handle="@chan",
            taxonomy_path=taxonomy_file,
        )
        assert len(result["tags"]) == 4  # 3 LLM + 1 channel
        assert not any("trimmed" in w for w in result["warnings"])

    def test_channel_already_in_tags_not_duplicated(self, taxonomy_file):
        result = enforce(
            llm_frontmatter={"topic": "ai", "tags": ["anthropic-ai", "ml"]},
            channel_handle="@AnthropicAI",
            taxonomy_path=taxonomy_file,
        )
        assert result["tags"].count("anthropic-ai") == 1

    def test_empty_channel_handle_skipped(self, taxonomy_file):
        result = enforce(
            llm_frontmatter={"topic": "finance", "tags": ["x"]},
            channel_handle=None,
            taxonomy_path=taxonomy_file,
        )
        assert result["tags"] == ["x"]

    def test_invalid_l2_tags_dropped(self, taxonomy_file):
        result = enforce(
            llm_frontmatter={"topic": "finance", "tags": ["valid-tag", "!!!", ""]},
            channel_handle="@x",
            taxonomy_path=taxonomy_file,
        )
        assert "valid-tag" in result["tags"]
        assert "!!!" not in result["tags"]
        # Only valid-tag + x (channel) survive
        assert len(result["tags"]) == 2
