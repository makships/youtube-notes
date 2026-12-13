"""Tests for scripts/recipes/loader.py — recipe loader, body splitter, template renderer."""

import sys
from pathlib import Path
from textwrap import dedent

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.recipes import (
    Recipe,
    load_recipe,
    load_recipes_dir,
    render_user_prompt,
)


def _write_recipe(tmp_path: Path, name: str, content: str) -> Path:
    p = tmp_path / name
    p.write_text(content, encoding="utf-8")
    return p


MINIMAL_RECIPE = dedent("""\
    ---
    name: notes
    model: claude-haiku-4-5-20251001
    upgrade_model: claude-sonnet-4-6
    output_dir: ~/Documents/SecondBrain/Resources/YouTube/
    filename_pattern: "{published_date}-{video_id}-{slug}.md"
    cache_transcript: true
    emits_tags: true
    max_output_tokens: 8000
    ---

    # System

    You are an expert note-taker.

    # Per-call template

    Title: {title}
    Channel: {channel}

    Transcript:
    ---
    {transcript}
    ---
""")


class TestLoadRecipe:
    def test_returns_recipe_dataclass(self, tmp_path):
        path = _write_recipe(tmp_path, "notes.md", MINIMAL_RECIPE)
        r = load_recipe(path)
        assert isinstance(r, Recipe)

    def test_frontmatter_fields_parsed(self, tmp_path):
        path = _write_recipe(tmp_path, "notes.md", MINIMAL_RECIPE)
        r = load_recipe(path)
        assert r.name == "notes"
        assert r.model == "claude-haiku-4-5-20251001"
        assert r.upgrade_model == "claude-sonnet-4-6"
        assert r.output_dir == "~/Documents/SecondBrain/Resources/YouTube/"
        assert r.filename_pattern == "{published_date}-{video_id}-{slug}.md"
        assert r.cache_transcript is True
        assert r.emits_tags is True
        assert r.max_output_tokens == 8000

    def test_system_prompt_extracted(self, tmp_path):
        path = _write_recipe(tmp_path, "notes.md", MINIMAL_RECIPE)
        r = load_recipe(path)
        assert r.system_prompt == "You are an expert note-taker."

    def test_user_template_extracted(self, tmp_path):
        path = _write_recipe(tmp_path, "notes.md", MINIMAL_RECIPE)
        r = load_recipe(path)
        assert "{title}" in r.user_template
        assert "{transcript}" in r.user_template

    def test_missing_frontmatter_raises(self, tmp_path):
        path = _write_recipe(
            tmp_path,
            "bad.md",
            "# System\nsome content\n# Per-call template\n\ntemplate\n",
        )
        with pytest.raises(ValueError, match="frontmatter"):
            load_recipe(path)

    def test_missing_system_section_raises(self, tmp_path):
        content = dedent("""\
            ---
            name: broken
            model: claude-haiku-4-5-20251001
            upgrade_model: claude-haiku-4-5-20251001
            output_dir: ~/out/
            filename_pattern: "{published_date}-{video_id}.md"
            cache_transcript: true
            emits_tags: false
            max_output_tokens: 1000
            ---

            # Per-call template

            {transcript}
        """)
        path = _write_recipe(tmp_path, "broken.md", content)
        with pytest.raises(ValueError, match="System"):
            load_recipe(path)

    def test_missing_per_call_section_raises(self, tmp_path):
        content = dedent("""\
            ---
            name: broken
            model: claude-haiku-4-5-20251001
            upgrade_model: claude-haiku-4-5-20251001
            output_dir: ~/out/
            filename_pattern: "{published_date}-{video_id}.md"
            cache_transcript: true
            emits_tags: false
            max_output_tokens: 1000
            ---

            # System

            Some system prompt.
        """)
        path = _write_recipe(tmp_path, "broken.md", content)
        with pytest.raises(ValueError, match="Per-call template"):
            load_recipe(path)

    def test_upgrade_model_defaults_to_model(self, tmp_path):
        content = dedent("""\
            ---
            name: simple
            model: claude-haiku-4-5-20251001
            output_dir: ~/out/
            filename_pattern: "{published_date}-{video_id}.md"
            cache_transcript: false
            emits_tags: false
            max_output_tokens: 500
            ---

            # System

            Minimal.

            # Per-call template

            {transcript}
        """)
        path = _write_recipe(tmp_path, "simple.md", content)
        r = load_recipe(path)
        assert r.upgrade_model == "claude-haiku-4-5-20251001"

    def test_optional_fields_have_defaults(self, tmp_path):
        content = dedent("""\
            ---
            name: minimal
            model: claude-haiku-4-5-20251001
            output_dir: ~/out/
            filename_pattern: "{published_date}-{video_id}.md"
            ---

            # System

            Minimal.

            # Per-call template

            {transcript}
        """)
        path = _write_recipe(tmp_path, "minimal.md", content)
        r = load_recipe(path)
        assert r.cache_transcript is True
        assert r.emits_tags is False
        assert r.max_output_tokens == 2000

    def test_multiline_system_prompt_preserved(self, tmp_path):
        content = dedent("""\
            ---
            name: multi
            model: claude-haiku-4-5-20251001
            output_dir: ~/out/
            filename_pattern: "{published_date}-{video_id}.md"
            cache_transcript: true
            emits_tags: false
            max_output_tokens: 1000
            ---

            # System

            Line one.
            Line two.

            Line four (after blank).

            # Per-call template

            {transcript}
        """)
        path = _write_recipe(tmp_path, "multi.md", content)
        r = load_recipe(path)
        assert "Line one." in r.system_prompt
        assert "Line two." in r.system_prompt
        assert "Line four (after blank)." in r.system_prompt

    def test_recipe_is_frozen(self, tmp_path):
        path = _write_recipe(tmp_path, "notes.md", MINIMAL_RECIPE)
        r = load_recipe(path)
        with pytest.raises((AttributeError, TypeError)):
            r.name = "changed"  # type: ignore[misc]

    def test_prompt_version_is_7_char_hex(self, tmp_path):
        path = _write_recipe(tmp_path, "notes.md", MINIMAL_RECIPE)
        r = load_recipe(path)
        assert len(r.prompt_version) == 7
        assert all(c in "0123456789abcdef" for c in r.prompt_version)

    def test_prompt_version_changes_with_system_prompt(self, tmp_path):
        path_a = _write_recipe(tmp_path, "a.md", MINIMAL_RECIPE)
        path_b = _write_recipe(
            tmp_path,
            "b.md",
            MINIMAL_RECIPE.replace("You are an expert note-taker.", "You are a different expert."),
        )
        r_a = load_recipe(path_a)
        r_b = load_recipe(path_b)
        assert r_a.prompt_version != r_b.prompt_version

    def test_prompt_version_stable_across_loads(self, tmp_path):
        path = _write_recipe(tmp_path, "notes.md", MINIMAL_RECIPE)
        r1 = load_recipe(path)
        r2 = load_recipe(path)
        assert r1.prompt_version == r2.prompt_version


class TestRenderUserPrompt:
    def test_basic_substitution(self, tmp_path):
        path = _write_recipe(tmp_path, "notes.md", MINIMAL_RECIPE)
        r = load_recipe(path)
        rendered = render_user_prompt(
            r, title="My Video", channel="My Channel", transcript="word1 word2"
        )
        assert "My Video" in rendered
        assert "My Channel" in rendered
        assert "word1 word2" in rendered

    def test_missing_variable_raises(self, tmp_path):
        path = _write_recipe(tmp_path, "notes.md", MINIMAL_RECIPE)
        r = load_recipe(path)
        # template has {title} and {channel} and {transcript} — omitting {transcript} raises
        with pytest.raises(KeyError):
            render_user_prompt(r, title="T", channel="C")

    def test_extra_kwargs_are_silently_ignored(self, tmp_path):
        # Python str.format() ignores extra keyword args; verify behaviour is expected
        path = _write_recipe(tmp_path, "notes.md", MINIMAL_RECIPE)
        r = load_recipe(path)
        rendered = render_user_prompt(
            r, title="T", channel="C", transcript="words", extra_field="ignored"
        )
        assert "T" in rendered


class TestLoadRecipesDir:
    def test_loads_all_md_files_by_name(self, tmp_path):
        _write_recipe(tmp_path, "notes.md", MINIMAL_RECIPE)
        _write_recipe(
            tmp_path,
            "summary.md",
            MINIMAL_RECIPE.replace("name: notes", "name: summary"),
        )
        recipes = load_recipes_dir(tmp_path)
        assert set(recipes.keys()) == {"notes", "summary"}

    def test_skips_underscore_prefixed_files(self, tmp_path):
        _write_recipe(tmp_path, "notes.md", MINIMAL_RECIPE)
        _write_recipe(tmp_path, "_taxonomy.md", "# Taxonomy\n\n- finance\n")
        _write_recipe(tmp_path, "_defaults.md", "some defaults")
        recipes = load_recipes_dir(tmp_path)
        assert "_taxonomy" not in recipes
        assert "_defaults" not in recipes
        assert "notes" in recipes

    def test_empty_dir_returns_empty_dict(self, tmp_path):
        recipes = load_recipes_dir(tmp_path)
        assert recipes == {}

    def test_returns_recipe_instances(self, tmp_path):
        _write_recipe(tmp_path, "notes.md", MINIMAL_RECIPE)
        recipes = load_recipes_dir(tmp_path)
        assert isinstance(recipes["notes"], Recipe)


def test_real_notes_recipe_names_model_classes():
    recipe = load_recipe(Path(__file__).resolve().parent.parent / "recipes" / "notes.md")
    assert recipe.model == "haiku"
    assert recipe.upgrade_model == "sonnet"
