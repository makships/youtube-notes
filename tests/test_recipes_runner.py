"""Tests for scripts/recipes/runner.py — recipe runner, transcript formatter, LLM output parser."""

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.cost import CostCapExceeded
from scripts.recipes.loader import Recipe
from scripts.recipes.runner import (
    RecipeResult,
    _parse_llm_output,
    run_recipe,
    structure_budget,
    transcript_to_text,
)
from scripts.sources import TranscriptSegment, VideoRef


def make_recipe(
    auto_upgrade_minutes: int | None = None, user_template: str | None = None
) -> Recipe:
    return Recipe(
        name="test-recipe",
        model="claude-haiku-4-5-20251001",
        upgrade_model="claude-sonnet-4-6",
        output_dir="/tmp/notes",
        filename_pattern="{published_date}-{video_id}-{slug}.md",
        cache_transcript=True,
        emits_tags=True,
        max_output_tokens=2000,
        system_prompt="You are a helpful assistant.",
        user_template=user_template
        or "Video: {title}\nTranscript: {transcript}\nTopics: {l1_taxonomy_list}\nChannel: {channel} ({channel_handle})\nID: {video_id}\nURL: https://youtube.com/watch?v={video_id}\nPublished: {published_date}\nDuration: {duration_min} min\nDescription: {description}",
        prompt_version="abc1234",
        auto_upgrade_minutes=auto_upgrade_minutes,
    )


def make_video(duration_min: float = 30.0) -> VideoRef:
    return VideoRef(
        video_id="abc123",
        url="https://www.youtube.com/watch?v=abc123",
        title="Test Video",
        channel="Test Channel",
        channel_handle="@testchannel",
        published_date="2024-01-15",
        duration_min=duration_min,
        description="Test description.",
    )


def make_segments() -> list[TranscriptSegment]:
    return [
        TranscriptSegment(start=0.0, duration=5.0, text="Hello world."),
        TranscriptSegment(start=65.5, duration=3.0, text="More content."),
    ]


@pytest.fixture
def taxonomy_file(tmp_path):
    p = tmp_path / "_taxonomy.md"
    p.write_text("# L1 Topic Taxonomy\n\n- ai\n- programming\n- finance\n")
    return p


class TestTranscriptToText:
    def test_formats_timestamps_for_zero_start(self):
        segments = [TranscriptSegment(start=0.0, duration=5.0, text="Hello world.")]
        result = transcript_to_text(segments)
        assert "[00:00]" in result
        assert "Hello world." in result

    def test_formats_timestamps_for_minute_plus(self):
        segments = [TranscriptSegment(start=65.5, duration=3.0, text="More content.")]
        result = transcript_to_text(segments)
        assert "[01:05]" in result
        assert "More content." in result

    def test_joins_multiple_segments_with_newlines(self):
        segments = [
            TranscriptSegment(start=0.0, duration=5.0, text="Hello world."),
            TranscriptSegment(start=65.5, duration=3.0, text="More content."),
        ]
        result = transcript_to_text(segments)
        lines = result.split("\n")
        assert len(lines) == 2
        assert lines[0] == "[00:00] Hello world."
        assert lines[1] == "[01:05] More content."

    def test_pads_minutes_and_seconds_to_two_digits(self):
        segments = [TranscriptSegment(start=125.0, duration=1.0, text="At 2:05")]
        result = transcript_to_text(segments)
        assert "[02:05]" in result

    def test_handles_large_timestamp(self):
        segments = [TranscriptSegment(start=3661.0, duration=1.0, text="At 1:01:01")]
        result = transcript_to_text(segments)
        assert "[61:01]" in result


class TestParseLLMOutput:
    def test_extracts_yaml_frontmatter_and_body(self):
        raw = "---\ntopic: ai\ntags: [llm, agents]\n---\n\n## TLDR\nTest content."
        fm, body = _parse_llm_output(raw)
        assert fm == {"topic": "ai", "tags": ["llm", "agents"]}
        assert body == "## TLDR\nTest content."

    def test_body_has_no_leading_trailing_delimiters(self):
        raw = "---\ntopic: x\n---\nBody text"
        fm, body = _parse_llm_output(raw)
        assert not body.startswith("---")
        assert body == "Body text"

    def test_handles_raw_text_without_frontmatter(self):
        raw = "Just some text with no frontmatter."
        fm, body = _parse_llm_output(raw)
        assert fm == {}
        assert body == "Just some text with no frontmatter."

    def test_strips_leading_whitespace_before_parsing(self):
        raw = "  ---\ntopic: ai\n---\nBody"
        fm, body = _parse_llm_output(raw)
        assert fm == {"topic": "ai"}
        assert body == "Body"

    def test_handles_minimal_frontmatter(self):
        raw = "---\nx: 1\n---\nBody"
        fm, body = _parse_llm_output(raw)
        assert fm == {"x": 1}
        assert body == "Body"

    def test_handles_invalid_yaml_gracefully(self):
        raw = "---\nbroken: [unclosed\n---\nBody"
        fm, body = _parse_llm_output(raw)
        assert fm == {}
        assert "Body" in body

    def test_preserves_multiline_body(self):
        raw = "---\ntopic: ai\n---\n\nLine 1\nLine 2\nLine 3"
        fm, body = _parse_llm_output(raw)
        assert body == "Line 1\nLine 2\nLine 3"


class TestRunRecipe:
    @patch("scripts.recipes.runner.FuelixClient")
    @patch("scripts.recipes.runner.enforce")
    def test_returns_recipe_result(self, mock_enforce, mock_fuelix_cls, taxonomy_file):
        mock_client = MagicMock()
        mock_fuelix_cls.return_value = mock_client
        mock_client.chat.return_value = {
            "choices": [
                {
                    "message": {
                        "content": "---\ntopic: ai\ntags: [llm]\n---\n\n## TLDR\nTest content."
                    }
                }
            ],
            "usage": {
                "prompt_tokens": 100,
                "completion_tokens": 50,
                "cache_read_input_tokens": 0,
                "cache_creation_input_tokens": 0,
            },
        }
        mock_enforce.return_value = {"topic": "ai", "tags": ["llm"], "warnings": []}

        recipe = make_recipe()
        video = make_video()
        segments = make_segments()

        result = run_recipe(recipe, video, segments, taxonomy_path=taxonomy_file)

        assert isinstance(result, RecipeResult)
        assert result.markdown == "## TLDR\nTest content."
        assert result.model_used == "claude-haiku-4-5-20251001"
        assert result.cost_usd >= 0.0
        assert result.prompt_version == "abc1234"
        assert result.normalized_tags == {
            "topic": "ai",
            "tags": ["llm"],
            "warnings": [],
        }

    @patch("scripts.recipes.runner.FuelixClient")
    @patch("scripts.recipes.runner.enforce")
    def test_uses_upgrade_model_when_upgrade_true(
        self, mock_enforce, mock_fuelix_cls, taxonomy_file
    ):
        mock_client = MagicMock()
        mock_fuelix_cls.return_value = mock_client
        mock_client.chat.return_value = {
            "choices": [{"message": {"content": "---\ntopic: ai\n---\n\nTest."}}],
            "usage": {
                "prompt_tokens": 100,
                "completion_tokens": 50,
                "cache_read_input_tokens": 0,
                "cache_creation_input_tokens": 0,
            },
        }
        mock_enforce.return_value = {"topic": "ai", "tags": [], "warnings": []}

        recipe = make_recipe()
        video = make_video()
        segments = make_segments()

        result = run_recipe(recipe, video, segments, taxonomy_path=taxonomy_file, upgrade=True)

        assert result.model_used == "claude-sonnet-4-6"
        mock_client.chat.assert_called_once()
        call_kwargs = mock_client.chat.call_args.kwargs
        assert call_kwargs["model"] == "claude-sonnet-4-6"

    @patch("scripts.recipes.runner.FuelixClient")
    @patch("scripts.recipes.runner.enforce")
    def test_uses_default_model_when_upgrade_false(
        self, mock_enforce, mock_fuelix_cls, taxonomy_file
    ):
        mock_client = MagicMock()
        mock_fuelix_cls.return_value = mock_client
        mock_client.chat.return_value = {
            "choices": [{"message": {"content": "---\ntopic: ai\n---\n\nTest."}}],
            "usage": {
                "prompt_tokens": 100,
                "completion_tokens": 50,
                "cache_read_input_tokens": 0,
                "cache_creation_input_tokens": 0,
            },
        }
        mock_enforce.return_value = {"topic": "ai", "tags": [], "warnings": []}

        recipe = make_recipe()
        video = make_video()
        segments = make_segments()

        result = run_recipe(recipe, video, segments, taxonomy_path=taxonomy_file, upgrade=False)

        assert result.model_used == "claude-haiku-4-5-20251001"

    @patch("scripts.recipes.runner.FuelixClient")
    @patch("scripts.recipes.runner.enforce")
    def test_raises_cost_cap_exceeded_when_projected_exceeds_cap(
        self, mock_enforce, mock_fuelix_cls, taxonomy_file
    ):
        mock_client = MagicMock()
        mock_fuelix_cls.return_value = mock_client

        recipe = make_recipe()
        video = make_video()
        segments = make_segments()

        with pytest.raises(CostCapExceeded):
            run_recipe(
                recipe,
                video,
                segments,
                taxonomy_path=taxonomy_file,
                cost_budget=0.000001,
            )

    @patch("scripts.recipes.runner.FuelixClient")
    @patch("scripts.recipes.runner.enforce")
    def test_no_exception_when_cost_budget_none(self, mock_enforce, mock_fuelix_cls, taxonomy_file):
        mock_client = MagicMock()
        mock_fuelix_cls.return_value = mock_client
        mock_client.chat.return_value = {
            "choices": [{"message": {"content": "---\ntopic: ai\n---\n\nTest."}}],
            "usage": {
                "prompt_tokens": 100,
                "completion_tokens": 50,
                "cache_read_input_tokens": 0,
                "cache_creation_input_tokens": 0,
            },
        }
        mock_enforce.return_value = {"topic": "ai", "tags": [], "warnings": []}

        recipe = make_recipe()
        video = make_video()
        segments = make_segments()

        result = run_recipe(recipe, video, segments, taxonomy_path=taxonomy_file, cost_budget=None)
        assert isinstance(result, RecipeResult)

    @patch("scripts.recipes.runner.FuelixClient")
    @patch("scripts.recipes.runner.enforce")
    def test_strips_markdown_body_whitespace(self, mock_enforce, mock_fuelix_cls, taxonomy_file):
        mock_client = MagicMock()
        mock_fuelix_cls.return_value = mock_client
        mock_client.chat.return_value = {
            "choices": [
                {"message": {"content": "---\ntopic: ai\n---\n\n  \n## Heading\n\nContent.\n  \n"}}
            ],
            "usage": {
                "prompt_tokens": 100,
                "completion_tokens": 50,
                "cache_read_input_tokens": 0,
                "cache_creation_input_tokens": 0,
            },
        }
        mock_enforce.return_value = {"topic": "ai", "tags": [], "warnings": []}

        recipe = make_recipe()
        video = make_video()
        segments = make_segments()

        result = run_recipe(recipe, video, segments, taxonomy_path=taxonomy_file)

        assert result.markdown == "## Heading\n\nContent."

    @patch("scripts.recipes.runner.FuelixClient")
    @patch("scripts.recipes.runner.enforce")
    def test_calls_enforce_with_llm_frontmatter(self, mock_enforce, mock_fuelix_cls, taxonomy_file):
        mock_client = MagicMock()
        mock_fuelix_cls.return_value = mock_client
        mock_client.chat.return_value = {
            "choices": [
                {"message": {"content": "---\ntopic: finance\ntags: [stocks]\n---\n\nBody."}}
            ],
            "usage": {
                "prompt_tokens": 100,
                "completion_tokens": 50,
                "cache_read_input_tokens": 0,
                "cache_creation_input_tokens": 0,
            },
        }
        mock_enforce.return_value = {
            "topic": "finance",
            "tags": ["stocks"],
            "warnings": [],
        }

        recipe = make_recipe()
        video = make_video()
        segments = make_segments()

        run_recipe(recipe, video, segments, taxonomy_path=taxonomy_file)

        mock_enforce.assert_called_once()
        call_kwargs = mock_enforce.call_args.kwargs
        assert call_kwargs["llm_frontmatter"] == {
            "topic": "finance",
            "tags": ["stocks"],
        }
        assert call_kwargs["channel_handle"] == "@testchannel"
        assert call_kwargs["taxonomy_path"] == taxonomy_file

    @patch("scripts.recipes.runner.FuelixClient")
    @patch("scripts.recipes.runner.enforce")
    def test_includes_system_and_user_messages(self, mock_enforce, mock_fuelix_cls, taxonomy_file):
        mock_client = MagicMock()
        mock_fuelix_cls.return_value = mock_client
        mock_client.chat.return_value = {
            "choices": [{"message": {"content": "---\n---\n\nResponse."}}],
            "usage": {
                "prompt_tokens": 100,
                "completion_tokens": 50,
                "cache_read_input_tokens": 0,
                "cache_creation_input_tokens": 0,
            },
        }
        mock_enforce.return_value = {"topic": "ai", "tags": [], "warnings": []}

        recipe = make_recipe()
        video = make_video()
        segments = make_segments()

        run_recipe(recipe, video, segments, taxonomy_path=taxonomy_file)

        mock_client.chat.assert_called_once()
        call_kwargs = mock_client.chat.call_args.kwargs
        messages = call_kwargs["messages"]
        assert len(messages) == 2
        assert messages[0]["role"] == "system"
        assert messages[0]["content"] == "You are a helpful assistant."
        assert messages[1]["role"] == "user"
        assert isinstance(messages[1]["content"], list)

    @patch("scripts.recipes.runner.FuelixClient")
    @patch("scripts.recipes.runner.enforce")
    def test_user_message_includes_transcript(self, mock_enforce, mock_fuelix_cls, taxonomy_file):
        mock_client = MagicMock()
        mock_fuelix_cls.return_value = mock_client
        mock_client.chat.return_value = {
            "choices": [{"message": {"content": "---\n---\n\nResponse."}}],
            "usage": {
                "prompt_tokens": 100,
                "completion_tokens": 50,
                "cache_read_input_tokens": 0,
                "cache_creation_input_tokens": 0,
            },
        }
        mock_enforce.return_value = {"topic": "ai", "tags": [], "warnings": []}

        recipe = make_recipe()
        video = make_video()
        segments = make_segments()

        run_recipe(recipe, video, segments, taxonomy_path=taxonomy_file)

        call_kwargs = mock_client.chat.call_args.kwargs
        messages = call_kwargs["messages"]
        user_content = messages[1]["content"][0]["text"]
        assert "[00:00]" in user_content
        assert "[01:05]" in user_content
        assert "Hello world." in user_content
        assert "More content." in user_content

    @patch("scripts.recipes.runner.FuelixClient")
    @patch("scripts.recipes.runner.enforce")
    def test_max_tokens_passed_to_chat(self, mock_enforce, mock_fuelix_cls, taxonomy_file):
        mock_client = MagicMock()
        mock_fuelix_cls.return_value = mock_client
        mock_client.chat.return_value = {
            "choices": [{"message": {"content": "---\n---\n\nResponse."}}],
            "usage": {
                "prompt_tokens": 100,
                "completion_tokens": 50,
                "cache_read_input_tokens": 0,
                "cache_creation_input_tokens": 0,
            },
        }
        mock_enforce.return_value = {"topic": "ai", "tags": [], "warnings": []}

        recipe = make_recipe()
        video = make_video()
        segments = make_segments()

        run_recipe(recipe, video, segments, taxonomy_path=taxonomy_file)

        call_kwargs = mock_client.chat.call_args.kwargs
        assert call_kwargs["max_tokens"] == 2000

    @patch("scripts.recipes.runner.FuelixClient")
    @patch("scripts.recipes.runner.enforce")
    def test_populates_normalized_tags_from_enforce(
        self, mock_enforce, mock_fuelix_cls, taxonomy_file
    ):
        mock_client = MagicMock()
        mock_fuelix_cls.return_value = mock_client
        mock_client.chat.return_value = {
            "choices": [{"message": {"content": "---\ntopic: ai\ntags: [llm]\n---\n\nBody."}}],
            "usage": {
                "prompt_tokens": 100,
                "completion_tokens": 50,
                "cache_read_input_tokens": 0,
                "cache_creation_input_tokens": 0,
            },
        }
        normalized = {
            "topic": "ai",
            "tags": ["llm", "agents"],
            "warnings": ["some warning"],
        }
        mock_enforce.return_value = normalized

        recipe = make_recipe()
        video = make_video()
        segments = make_segments()

        result = run_recipe(recipe, video, segments, taxonomy_path=taxonomy_file)

        assert result.normalized_tags == normalized

    @patch("scripts.recipes.runner.FuelixClient")
    @patch("scripts.recipes.runner.enforce")
    def test_cost_computed_from_usage(self, mock_enforce, mock_fuelix_cls, taxonomy_file):
        mock_client = MagicMock()
        mock_fuelix_cls.return_value = mock_client
        mock_client.chat.return_value = {
            "choices": [{"message": {"content": "---\n---\n\nResponse."}}],
            "usage": {
                "prompt_tokens": 1000,
                "completion_tokens": 100,
                "cache_read_input_tokens": 0,
                "cache_creation_input_tokens": 0,
            },
        }
        mock_enforce.return_value = {"topic": "ai", "tags": [], "warnings": []}

        recipe = make_recipe()
        video = make_video()
        segments = make_segments()

        result = run_recipe(recipe, video, segments, taxonomy_path=taxonomy_file)

        assert result.cost_usd > 0.0

    @patch("scripts.recipes.runner.FuelixClient")
    @patch("scripts.recipes.runner.enforce")
    def test_handles_cache_tokens_in_usage(self, mock_enforce, mock_fuelix_cls, taxonomy_file):
        mock_client = MagicMock()
        mock_fuelix_cls.return_value = mock_client
        mock_client.chat.return_value = {
            "choices": [{"message": {"content": "---\n---\n\nResponse."}}],
            "usage": {
                "prompt_tokens": 1000,
                "completion_tokens": 100,
                "cache_read_input_tokens": 200,
                "cache_creation_input_tokens": 0,
            },
        }
        mock_enforce.return_value = {"topic": "ai", "tags": [], "warnings": []}

        recipe = make_recipe()
        video = make_video()
        segments = make_segments()

        result = run_recipe(recipe, video, segments, taxonomy_path=taxonomy_file)

        assert isinstance(result, RecipeResult)
        assert result.cost_usd >= 0.0

    @patch("scripts.recipes.runner.FuelixClient")
    @patch("scripts.recipes.runner.enforce")
    def test_nonexistent_taxonomy_path_defaults_taxonomy(
        self, mock_enforce, mock_fuelix_cls, tmp_path
    ):
        nonexistent_taxonomy = tmp_path / "does_not_exist.md"
        mock_client = MagicMock()
        mock_fuelix_cls.return_value = mock_client
        mock_client.chat.return_value = {
            "choices": [{"message": {"content": "---\n---\n\nResponse."}}],
            "usage": {
                "prompt_tokens": 100,
                "completion_tokens": 50,
                "cache_read_input_tokens": 0,
                "cache_creation_input_tokens": 0,
            },
        }
        mock_enforce.return_value = {"topic": "ai", "tags": [], "warnings": []}

        recipe = make_recipe()
        video = make_video()
        segments = make_segments()

        result = run_recipe(recipe, video, segments, taxonomy_path=nonexistent_taxonomy)

        assert isinstance(result, RecipeResult)
        call_kwargs = mock_client.chat.call_args.kwargs
        user_content = call_kwargs["messages"][1]["content"][0]["text"]
        assert "uncategorized" in user_content


class TestStructureBudget:
    def test_short_video_stays_tight(self):
        # 30-min video → classic 5-7 range
        assert structure_budget(30.0) == (5, 7)

    def test_very_short_video_floors_at_five(self):
        assert structure_budget(5.0) == (5, 7)

    def test_long_video_gets_more_concepts(self):
        # 90-min video → wider budget than a short clip
        low, high = structure_budget(90.0)
        assert low >= 7
        assert high > 7

    def test_very_long_video_caps_at_fourteen(self):
        # 207-min video must not blow past the ceiling
        low, high = structure_budget(207.0)
        assert high == 14
        assert low == 13

    def test_low_never_exceeds_high(self):
        for d in (1, 12, 24, 48, 72, 120, 180, 300):
            low, high = structure_budget(float(d))
            assert low < high
            assert low >= 5
            assert high <= 14


class TestAutoUpgrade:
    @patch("scripts.recipes.runner.FuelixClient")
    @patch("scripts.recipes.runner.enforce")
    def _run(self, recipe, video, mock_enforce, mock_fuelix_cls, taxonomy_file):
        mock_client = MagicMock()
        mock_fuelix_cls.return_value = mock_client
        mock_client.chat.return_value = {
            "choices": [{"message": {"content": "---\ntopic: ai\n---\n\nTest."}}],
            "usage": {
                "prompt_tokens": 100,
                "completion_tokens": 50,
                "cache_read_input_tokens": 0,
                "cache_creation_input_tokens": 0,
            },
        }
        mock_enforce.return_value = {"topic": "ai", "tags": [], "warnings": []}
        return run_recipe(recipe, video, make_segments(), taxonomy_path=taxonomy_file)

    def test_auto_upgrades_when_duration_meets_threshold(self, taxonomy_file):
        recipe = make_recipe(auto_upgrade_minutes=60)
        video = make_video(duration_min=120.0)
        result = self._run(recipe, video, taxonomy_file=taxonomy_file)
        assert result.model_used == "claude-sonnet-4-6"

    def test_no_auto_upgrade_below_threshold(self, taxonomy_file):
        recipe = make_recipe(auto_upgrade_minutes=60)
        video = make_video(duration_min=30.0)
        result = self._run(recipe, video, taxonomy_file=taxonomy_file)
        assert result.model_used == "claude-haiku-4-5-20251001"

    def test_no_auto_upgrade_when_disabled(self, taxonomy_file):
        recipe = make_recipe(auto_upgrade_minutes=None)
        video = make_video(duration_min=600.0)
        result = self._run(recipe, video, taxonomy_file=taxonomy_file)
        assert result.model_used == "claude-haiku-4-5-20251001"


class TestStructureVarsInjected:
    @patch("scripts.recipes.runner.FuelixClient")
    @patch("scripts.recipes.runner.enforce")
    def test_concept_and_bullet_ranges_reach_prompt(
        self, mock_enforce, mock_fuelix_cls, taxonomy_file
    ):
        mock_client = MagicMock()
        mock_fuelix_cls.return_value = mock_client
        mock_client.chat.return_value = {
            "choices": [{"message": {"content": "---\n---\n\nResponse."}}],
            "usage": {
                "prompt_tokens": 100,
                "completion_tokens": 50,
                "cache_read_input_tokens": 0,
                "cache_creation_input_tokens": 0,
            },
        }
        mock_enforce.return_value = {"topic": "ai", "tags": [], "warnings": []}

        recipe = make_recipe(
            user_template="Concepts {concept_low}-{concept_high}, bullets {bullets_low}-{bullets_high}. {transcript} {title} {l1_taxonomy_list} {channel} {channel_handle} {video_id} {published_date} {duration_min} {description}"
        )
        video = make_video(duration_min=30.0)

        run_recipe(recipe, video, make_segments(), taxonomy_path=taxonomy_file)

        user_content = mock_client.chat.call_args.kwargs["messages"][1]["content"][0]["text"]
        assert "Concepts 5-7" in user_content
        assert "bullets 5-8" in user_content


class TestModelClassResolution:
    """Recipes name a class; run_recipe resolves it to a concrete ID."""

    def _run(self, taxonomy_file, upgrade=False):
        recipe = make_recipe()
        recipe = Recipe(**{**recipe.__dict__, "model": "haiku", "upgrade_model": "sonnet"})
        fake = {"haiku": "claude-haiku-9-9", "sonnet": "claude-sonnet-9-9"}
        with (
            patch("scripts.recipes.runner.resolve_model", side_effect=lambda n: fake[n]),
            patch("scripts.recipes.runner.FuelixClient") as client_cls,
            patch("scripts.recipes.runner.enforce") as enforce,
        ):
            client_cls.return_value.chat.return_value = {
                "choices": [{"message": {"content": "---\ntopic: ai\n---\nbody"}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 50},
            }
            enforce.return_value = {"topic": "ai", "tags": [], "warnings": []}
            return run_recipe(
                recipe, make_video(), make_segments(), taxonomy_path=taxonomy_file, upgrade=upgrade
            )

    def test_class_resolves_to_concrete_id(self, taxonomy_file):
        assert self._run(taxonomy_file).model_used == "claude-haiku-9-9"

    def test_upgrade_resolves_upgrade_class(self, taxonomy_file):
        assert self._run(taxonomy_file, upgrade=True).model_used == "claude-sonnet-9-9"


class TestNotesRecipeStructure:
    def test_notes_recipe_is_a_spec_extraction_prompt(self):
        from scripts.recipes.loader import load_recipe

        recipe = load_recipe(Path(__file__).resolve().parent.parent / "recipes" / "notes.md")
        sp = recipe.system_prompt
        assert "video_type" in sp
        for kind in ("tutorial", "review", "talk", "set", "sequence", "breakdown"):
            assert f"`{kind}`" in sp
        assert "goal-backward" in sp.lower()
        assert "Need | Pick | Why" in sp and "Option | Strengths | Limits | Best for" in sp
        assert "JSON" in sp
        assert "## Workflow" not in sp  # markdown layout now lives in code, not the prompt
        assert "Lucid AI brief" not in sp  # the process diagram replaces per-workflow briefs

    def test_notes_recipe_keeps_accuracy_and_tag_rules(self):
        from scripts.recipes.loader import load_recipe

        sp = load_recipe(
            Path(__file__).resolve().parent.parent / "recipes" / "notes.md"
        ).system_prompt
        assert "VERBATIM" in sp
        assert "Never invent a path" in sp
        assert "uncategorized" in sp
        assert "AT MOST one tag per dimension" in sp
        assert "START time only" in sp


class TestProfessionalLabels:
    def test_notes_prompt_uses_professional_labels(self):
        root = Path(__file__).resolve().parent.parent / "recipes"
        notes = (root / "notes.md").read_text()
        assert '"Objective: ' in notes
        for phrase in ("End Goal", "end up with", "know you are there", "Connecting the Dots"):
            assert phrase not in notes
