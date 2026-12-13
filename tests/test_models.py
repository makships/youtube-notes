"""Tests for scripts/models.py — class-name to concrete model ID resolution."""

import sys
from pathlib import Path
from textwrap import dedent

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts import models
from scripts.models import ModelResolutionError, display_name, resolve_model

STUB = dedent("""\
    class UnknownModelClass(KeyError):
        pass

    def load():
        return {"env_overrides": {"haiku": "TEST_HAIKU_MODEL"}}

    def resolve(model_class, reg=None, provider=None):
        table = {"haiku": "claude-haiku-9-9", "sonnet": "claude-sonnet-9-9"}
        if model_class not in table:
            raise UnknownModelClass(model_class)
        assert provider == "fuelix"
        return table[model_class]
""")


@pytest.fixture(autouse=True)
def _clear_cache(monkeypatch):
    monkeypatch.delenv("TEST_HAIKU_MODEL", raising=False)
    monkeypatch.delenv("LLM_MODEL_HAIKU", raising=False)
    monkeypatch.delenv("LLM_MODEL_SONNET", raising=False)
    models.resolve_model.cache_clear()
    yield
    models.resolve_model.cache_clear()


@pytest.fixture
def stub_registry(tmp_path, monkeypatch):
    p = tmp_path / "model_registry.py"
    p.write_text(STUB)
    monkeypatch.setenv("YT_NOTES_MODEL_REGISTRY_BIN", str(p))
    return p


class TestResolveModel:
    @pytest.mark.parametrize(
        "literal", ["claude-haiku-4-5-20251001", "gemini-2-flash", "whisper-1", "gpt-4o"]
    )
    def test_literal_id_passes_through(self, literal, monkeypatch):
        monkeypatch.setenv("YT_NOTES_MODEL_REGISTRY_BIN", "/nonexistent")
        assert resolve_model(literal) == literal

    def test_class_resolves_via_registry(self, stub_registry):
        assert resolve_model("sonnet") == "claude-sonnet-9-9"

    def test_env_override_wins(self, stub_registry, monkeypatch):
        monkeypatch.setenv("TEST_HAIKU_MODEL", "claude-haiku-pinned")
        assert resolve_model("haiku") == "claude-haiku-pinned"

    def test_missing_registry_raises(self, tmp_path, monkeypatch):
        monkeypatch.setenv("YT_NOTES_MODEL_REGISTRY_BIN", str(tmp_path / "nope.py"))
        with pytest.raises(ModelResolutionError, match="YT_NOTES_MODEL_REGISTRY_BIN"):
            resolve_model("haiku")

    def test_unknown_class_raises(self, stub_registry):
        with pytest.raises(ModelResolutionError):
            resolve_model("opus")

    def test_result_is_cached(self, stub_registry):
        assert resolve_model("sonnet") == "claude-sonnet-9-9"
        stub_registry.unlink()
        assert resolve_model("sonnet") == "claude-sonnet-9-9"


class TestDisplayName:
    @pytest.mark.parametrize(
        "model_id,expected",
        [
            ("claude-sonnet-5-5", "Sonnet 5.5"),
            ("claude-haiku-4-5-20251001", "Haiku 4.5"),
            ("claude-sonnet-4-6", "Sonnet 4.6"),
            ("whisper-1", "whisper-1"),
        ],
    )
    def test_cases(self, model_id, expected):
        assert display_name(model_id) == expected


class TestClassLabel:
    def test_resolved(self, stub_registry):
        assert models.class_label("sonnet") == "Sonnet 9.9"

    def test_falls_back_to_capitalised_class(self, tmp_path, monkeypatch):
        monkeypatch.setenv("YT_NOTES_MODEL_REGISTRY_BIN", str(tmp_path / "nope.py"))
        assert models.class_label("sonnet") == "Sonnet"


class TestOwnModels:
    def test_class_env_var_needs_no_registry(self, tmp_path, monkeypatch):
        monkeypatch.setenv("YT_NOTES_MODEL_REGISTRY_BIN", str(tmp_path / "nope.py"))
        monkeypatch.setenv("LLM_MODEL_HAIKU", "openai/gpt-4o-mini")
        assert resolve_model("haiku") == "openai/gpt-4o-mini"

    def test_class_env_var_wins_over_registry(self, stub_registry, monkeypatch):
        monkeypatch.setenv("LLM_MODEL_SONNET", "llama3.1:70b")
        assert resolve_model("sonnet") == "llama3.1:70b"

    def test_missing_registry_error_names_the_env_var(self, tmp_path, monkeypatch):
        monkeypatch.setenv("YT_NOTES_MODEL_REGISTRY_BIN", str(tmp_path / "nope.py"))
        with pytest.raises(ModelResolutionError, match="LLM_MODEL_SONNET"):
            resolve_model("sonnet")
