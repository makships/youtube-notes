"""Shared pytest fixtures for youtube-notes tests."""

from pathlib import Path

import pytest


@pytest.fixture
def tmp_output(tmp_path: Path) -> Path:
    """A throwaway output directory for tests."""
    out = tmp_path / "output"
    out.mkdir()
    return out


@pytest.fixture(autouse=True)
def _no_live_llm_or_network(monkeypatch):
    """Pipeline tests stub their LLM steps; block live notes-spec, avatar and PDF calls."""

    def _blocked(*_a, **_k):
        raise RuntimeError("live notes-spec call blocked in tests")

    monkeypatch.setattr("scripts.cli.build_notes_spec", _blocked)
    monkeypatch.setattr("scripts.cli.channel_avatar", lambda *_a, **_k: None)
    monkeypatch.setattr("scripts.cli.export_pdf", lambda *_a, **_k: None)
