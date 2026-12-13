"""Tests for scripts/notes_spec: validation, lint, the one-call builder and the diagram adapter."""

import copy
import json
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.diagram.render import render_svg
from scripts.notes_spec import (
    NotesSpecError,
    NotesSpecResult,
    build_notes_spec,
    lint_spec,
    to_diagram_spec,
    validate_spec,
)
from scripts.notes_spec.lint import word_budget
from scripts.recipes.loader import Recipe
from scripts.sources import TranscriptSegment, VideoRef

FIXTURE = Path(__file__).resolve().parent.parent / "fixtures" / "notes_spec_sample.json"


def sample() -> dict:
    return json.loads(FIXTURE.read_text())


def make_recipe(auto_upgrade_minutes=60) -> Recipe:
    return Recipe(
        name="notes",
        model="claude-haiku-4-5-20251001",
        upgrade_model="claude-sonnet-4-6",
        output_dir="/tmp/notes",
        filename_pattern="{video_id}.md",
        cache_transcript=True,
        emits_tags=True,
        max_output_tokens=0,
        system_prompt="SYSTEM RULES",
        user_template="unused {title}",
        prompt_version="abc1234",
        auto_upgrade_minutes=auto_upgrade_minutes,
    )


def make_video(duration_min: float = 30.0) -> VideoRef:
    return VideoRef(
        video_id="abc123",
        url="https://www.youtube.com/watch?v=abc123",
        title="Synthetic Video",
        channel="Test Channel",
        channel_handle="@testchannel",
        published_date="2024-01-15",
        duration_min=duration_min,
        description="Synthetic description.",
    )


SEGMENTS = [
    TranscriptSegment(start=0.0, duration=5.0, text="Hello world."),
    TranscriptSegment(start=65.5, duration=3.0, text="More content."),
]


@pytest.fixture
def taxonomy_file(tmp_path):
    p = tmp_path / "_taxonomy.md"
    p.write_text("# L1 Topic Taxonomy\n\n- productivity\n- programming\n")
    return p


def reply(content: str, prompt=100, completion=50) -> dict:
    return {
        "choices": [{"message": {"content": content}}],
        "usage": {
            "prompt_tokens": prompt,
            "completion_tokens": completion,
            "cache_read_input_tokens": 10,
            "cache_creation_input_tokens": 5,
        },
    }


def fake_client(*replies) -> MagicMock:
    client = MagicMock()
    client.chat.side_effect = list(replies)
    return client


class TestValidate:
    def test_fixture_validates(self):
        spec = validate_spec(sample())
        assert spec["video_type"] == "tutorial"
        assert [s["n"] for s in spec["stages"]] == [1, 2]
        assert spec["objective"]["includes"]["kind"] == "set"
        assert spec["more"][0]["rows"][0]["ts"] == "61:20"

    def test_defaults_for_missing_optional_keys(self):
        data = sample()
        for key in ("sections", "more", "footer", "tags", "summary", "topic"):
            del data[key]
        stage = data["stages"][0]
        for key in ("area", "gives", "next_label", "feeds_final", "tables"):
            del stage[key]
        del stage["steps"][0]["where_is_path"], stage["steps"][0]["ts"]
        spec = validate_spec(data)
        assert spec["sections"] == [] and spec["more"] == []
        assert spec["footer"] == "" and spec["tags"] == []
        assert spec["stages"][0]["tables"] == []
        assert spec["stages"][0]["steps"][0]["where_is_path"] is False
        assert spec["stages"][0]["steps"][0]["ts"] == ""

    def test_whitespace_stripped_and_leaked_timestamps_removed(self):
        data = sample()
        data["stages"][0]["steps"][0]["detail"] = "  Lands here [05:56]  by default [12:01–12:30] "
        spec = validate_spec(data)
        assert spec["stages"][0]["steps"][0]["detail"] == "Lands here by default"

    def test_does_not_mutate_input(self):
        data = sample()
        before = copy.deepcopy(data)
        validate_spec(data)
        assert data == before

    def test_card_cap_marks_first_four_when_none_marked(self):
        data = sample()
        steps = [
            {"action": f"Step {i}", "where": "", "detail": "d", "ts": "01:00", "card": False}
            for i in range(6)
        ]
        data["stages"][0]["steps"] = steps
        marked = [s["card"] for s in validate_spec(data)["stages"][0]["steps"]]
        assert marked == [True] * 4 + [False] * 2

    def test_card_cap_never_more_than_four(self):
        data = sample()
        data["stages"][0]["steps"] = [
            {"action": f"Step {i}", "detail": "d", "card": True} for i in range(6)
        ]
        marked = [s["card"] for s in validate_spec(data)["stages"][0]["steps"]]
        assert marked.count(True) == 4 and marked[:4] == [True] * 4

    def test_hms_timestamp_folds_into_minutes(self):
        data = sample()
        data["stages"][0]["steps"][0]["ts"] = "1:08:12"
        assert validate_spec(data)["stages"][0]["steps"][0]["ts"] == "68:12"

    def test_row_ts_none_stays_none(self):
        data = sample()
        data["stages"][1]["tables"][0]["rows"][0]["ts"] = None
        assert validate_spec(data)["stages"][1]["tables"][0]["rows"][0]["ts"] is None

    def test_review_and_talk_need_sections_not_stages(self):
        data = sample()
        data["video_type"] = "review"
        data["stages"] = []
        with pytest.raises(NotesSpecError, match="sections"):
            validate_spec(data)
        data["sections"] = [
            {
                "name": "Options Matrix",
                "gives": "",
                "tables": [{"columns": ["Option", "Best for"], "rows": [{"cells": ["A", "B"]}]}],
            }
        ]
        assert validate_spec(data)["stages"] == []

    @pytest.mark.parametrize(
        "mutate, match",
        [
            (lambda d: d.update(stages=[]), "needs stages"),
            (lambda d: d.update(video_type="essay"), "video_type"),
            (lambda d: d.update(title=""), "title"),
            (lambda d: d.pop("objective"), "objective"),
            (lambda d: d["stages"][0]["steps"][0].update(ts="5:7"), "bad ts"),
            (lambda d: d["stages"][0]["steps"][0].update(ts="soon"), "bad ts"),
            (lambda d: d["stages"][0]["steps"][0].update(action=""), "action"),
            (
                lambda d: d["stages"][0]["steps"][1]["detail"].update(kind="bullets"),
                "list kind",
            ),
            (
                lambda d: d["stages"][0]["steps"][2]["detail"]["items"].__setitem__(0, "bare"),
                "label and detail",
            ),
            (
                lambda d: d["stages"][0]["steps"][1]["detail"].update(items="Chrome"),
                "items must be an array",
            ),
            (lambda d: d["stages"][1].update(name=" "), "name"),
        ],
    )
    def test_invalid_shapes_raise(self, mutate, match):
        data = sample()
        mutate(data)
        with pytest.raises(NotesSpecError, match=match):
            validate_spec(data)

    def test_non_object_raises(self):
        with pytest.raises(NotesSpecError):
            validate_spec([1, 2])

    def test_short_row_is_padded(self):
        data = sample()
        data["stages"][1]["tables"][0]["rows"][0]["cells"] = ["only one"]
        row = validate_spec(data)["stages"][1]["tables"][0]["rows"][0]
        assert row["cells"] == ["only one", "", ""]

    def test_extra_cells_merge_into_last_column(self):
        data = sample()
        data["stages"][1]["tables"][0]["rows"][0]["cells"] = ["a", "b", "c", "d"]
        row = validate_spec(data)["stages"][1]["tables"][0]["rows"][0]
        assert row["cells"] == ["a", "b", "c; d"]


class TestLint:
    def test_fixture_is_clean(self):
        assert lint_spec(validate_spec(sample()), 30) == []

    def test_word_budget_clamps(self):
        assert word_budget(5) == 500
        assert word_budget(60) == 780
        assert word_budget(500) == 1600

    def _with_detail(self, detail):
        data = sample()
        data["stages"][0]["steps"][0]["detail"] = detail
        return validate_spec(data)

    def test_long_text_cell(self):
        warnings = lint_spec(self._with_detail("word " * 40), 30)
        assert any("over 160 chars" in w for w in warnings)

    def test_multiple_bold_in_cell(self):
        warnings = lint_spec(self._with_detail("**one** and **two**"), 30)
        assert any("more than one bold" in w for w in warnings)

    def test_single_item_list(self):
        detail = {"kind": "set", "lead": "", "items": ["Only"]}
        warnings = lint_spec(self._with_detail(detail), 30)
        assert any("fewer than 2 items" in w for w in warnings)

    @pytest.mark.parametrize(
        "phrase",
        [
            "End goal",
            "connecting the dots",
            "What you end up with",
            "Know you are there",
            "In this video",
        ],
    )
    def test_banned_phrases_case_insensitive(self, phrase):
        warnings = lint_spec(self._with_detail(f"So {phrase} soon"), 30)
        assert any("banned phrase" in w and phrase.lower() in w for w in warnings)

    def test_over_word_budget(self):
        data = sample()
        data["summary"] = "word " * 700
        warnings = lint_spec(validate_spec(data), 10)
        assert any("word budget" in w for w in warnings)
        assert not any("word budget" in w for w in lint_spec(validate_spec(data), 120))


class TestBuild:
    def _build(self, *replies, video=None, **kw):
        client = fake_client(*replies)
        taxonomy = kw.pop("taxonomy_file")
        result = build_notes_spec(
            kw.pop("recipe", make_recipe()),
            video or make_video(),
            SEGMENTS,
            taxonomy_path=taxonomy,
            client=client,
            **kw,
        )
        return result, client

    def test_request_shape(self, taxonomy_file):
        result, client = self._build(reply(json.dumps(sample())), taxonomy_file=taxonomy_file)
        kwargs = client.chat.call_args.kwargs
        assert kwargs["response_format"] == {"type": "json_object"}
        assert kwargs["max_tokens"] == 6000
        system, user = kwargs["messages"]
        assert system == {"role": "system", "content": "SYSTEM RULES"}
        transcript, instructions = user["content"]
        assert transcript["cache_control"] == {"type": "ephemeral"}
        assert transcript["text"].startswith("TRANSCRIPT:\n[00:00] Hello world.")
        assert "[01:05] More content." in transcript["text"]
        assert "cache_control" not in instructions
        text = instructions["text"]
        assert "productivity, programming" in text
        assert "Synthetic Video" in text and "30.0 minutes" in text
        assert "3-4 stages" in text and "JSON" in text
        assert isinstance(result, NotesSpecResult)
        assert result.spec["title"] == "Acme Notes: A Weekly Review System"
        assert result.prompt_version == "abc1234"

    def test_max_tokens_scales_with_duration(self, taxonomy_file):
        _, client = self._build(
            reply(json.dumps(sample())),
            video=make_video(100.0),
            taxonomy_file=taxonomy_file,
            recipe=make_recipe(auto_upgrade_minutes=None),
        )
        assert client.chat.call_args.kwargs["max_tokens"] == 12000

    def test_default_model_is_haiku_class(self, taxonomy_file):
        result, _ = self._build(reply(json.dumps(sample())), taxonomy_file=taxonomy_file)
        assert result.model_used == "claude-haiku-4-5-20251001"

    def test_upgrade_flag_picks_sonnet(self, taxonomy_file):
        result, client = self._build(
            reply(json.dumps(sample())), taxonomy_file=taxonomy_file, upgrade=True
        )
        assert result.model_used == "claude-sonnet-4-6"
        assert client.chat.call_args.kwargs["model"] == "claude-sonnet-4-6"

    def test_long_video_auto_upgrades(self, taxonomy_file):
        result, _ = self._build(
            reply(json.dumps(sample())), video=make_video(90.0), taxonomy_file=taxonomy_file
        )
        assert result.model_used == "claude-sonnet-4-6"

    def test_retry_on_malformed_sums_cost_and_tokens(self, taxonomy_file):
        result, client = self._build(
            reply("not json at all", prompt=1000, completion=200),
            reply(json.dumps(sample()), prompt=1000, completion=200),
            taxonomy_file=taxonomy_file,
        )
        assert client.chat.call_count == 2
        single, _ = self._build(reply(json.dumps(sample()), 1000, 200), taxonomy_file=taxonomy_file)
        assert result.cost_usd == pytest.approx(single.cost_usd * 2)
        assert result.prompt_tokens == 2000 and result.completion_tokens == 400
        assert result.cache_read_tokens == 20 and result.cache_create_tokens == 10

    def test_retry_on_invalid_spec(self, taxonomy_file):
        bad = sample()
        bad["stages"] = []
        result, client = self._build(
            reply(json.dumps(bad)), reply(json.dumps(sample())), taxonomy_file=taxonomy_file
        )
        assert client.chat.call_count == 2
        assert len(result.spec["stages"]) == 2

    def test_retry_tells_the_model_what_failed(self, taxonomy_file):
        _, client = self._build(
            reply('{"title": "x" "oops"}'), reply(json.dumps(sample())), taxonomy_file=taxonomy_file
        )
        first, second = (c.kwargs["messages"] for c in client.chat.call_args_list)
        assert len(first) == 2
        assert second[:2] == first  # cached transcript prefix unchanged
        assert second[2] == {"role": "assistant", "content": '{"title": "x" "oops"}'}
        assert second[3]["role"] == "user"
        assert "not valid JSON" in second[3]["content"]

    def test_two_failures_raise(self, taxonomy_file):
        with pytest.raises(NotesSpecError):
            self._build(reply("nope"), reply("still nope"), taxonomy_file=taxonomy_file)

    def test_json_inside_fences_is_extracted(self, taxonomy_file):
        fenced = "```json\n" + json.dumps(sample()) + "\n```"
        result, client = self._build(reply(fenced), taxonomy_file=taxonomy_file)
        assert client.chat.call_count == 1 and result.spec["video_type"] == "tutorial"

    def test_tags_enforced_and_lint_warnings_returned(self, taxonomy_file):
        data = sample()
        data["topic"] = "made-up-topic"
        data["summary"] = "In this video we cover everything."
        result, _ = self._build(reply(json.dumps(data)), taxonomy_file=taxonomy_file)
        assert result.normalized_tags["topic"] == "uncategorized"
        assert any("not in taxonomy" in w for w in result.warnings)
        assert any("banned phrase" in w for w in result.warnings)

    def test_cost_budget_blocks_before_calling(self, taxonomy_file):
        from scripts.cost import CostCapExceeded

        client = fake_client()
        with pytest.raises(CostCapExceeded):
            build_notes_spec(
                make_recipe(),
                make_video(),
                SEGMENTS,
                taxonomy_path=taxonomy_file,
                cost_budget=0.0000001,
                client=client,
            )
        client.chat.assert_not_called()


class TestDiagramAdapter:
    def test_maps_fixture_and_renders(self):
        diagram = to_diagram_spec(validate_spec(sample()))
        assert diagram["title"] == "Acme Notes: A Weekly Review System"
        assert diagram["goal"]["heading"].startswith("Objective: ")
        first = diagram["stages"][0]
        assert first["why"] == first["gives"] == "one inbox that collects every note"
        assert [c["title"] for c in first["cards"]] == ["Open the inbox", "Install the web clipper"]
        card = first["cards"][1]
        assert card["path"] == "Settings > Extensions > Clipper"
        assert card["note"] == "Works in: Chrome, Safari, Firefox"
        assert card["ts"] == "02:45"
        svg = render_svg(diagram)
        assert svg.startswith("<svg") and "Open the inbox" in svg
        assert "<svg" in render_svg(diagram, responsive=True)

    def test_note_strips_markdown_and_joins_lists(self):
        data = sample()
        data["stages"][0]["steps"][0]["detail"] = "Use the **Projects** preset, *not* `Blank`"
        data["stages"][1]["steps"][1]["detail"] = {
            "kind": "sequence",
            "lead": "",
            "items": ["Next", "Doing", "Done"],
        }
        diagram = to_diagram_spec(validate_spec(data))
        assert diagram["stages"][0]["cards"][0]["note"] == "Use the Projects preset, not Blank"
        assert diagram["stages"][1]["cards"][1]["note"] == "Next → Doing → Done"

    def test_only_card_steps_become_cards(self):
        diagram = to_diagram_spec(validate_spec(sample()))
        titles = [c["title"] for c in diagram["stages"][0]["cards"]]
        assert "Choose a capture method" not in titles

    def test_none_for_fewer_than_two_stages(self):
        data = sample()
        data["stages"] = data["stages"][:1]
        assert to_diagram_spec(validate_spec(data)) is None
        review = validate_spec(
            {
                **sample(),
                "video_type": "review",
                "stages": [],
                "sections": [
                    {
                        "name": "S",
                        "gives": "",
                        "tables": [{"columns": ["A"], "rows": [{"cells": ["x"]}]}],
                    }
                ],
            }
        )
        assert to_diagram_spec(review) is None
