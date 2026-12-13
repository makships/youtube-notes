"""Tests for scripts/fuelix.py — Fuel iX client."""

import os
import subprocess
import sys
from pathlib import Path

import httpx
import pytest
import respx

# Make scripts/ importable
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.fuelix import (
    FuelixClient,
    FuelixError,
    FuelixRateLimitError,
    load_api_key,
    text_block,
)

# --------------------------------------------------------------------------
# load_api_key()
# --------------------------------------------------------------------------


class TestLoadAPIKey:
    def test_env_var_wins(self, monkeypatch):
        monkeypatch.setenv("FUELIX_API_KEY", "test-key-from-env")
        assert load_api_key() == "test-key-from-env"

    def test_keychain_fallback(self, monkeypatch):
        monkeypatch.delenv("FUELIX_API_KEY", raising=False)

        def fake_run(*args, **kwargs):
            class R:
                returncode = 0
                stdout = "test-key-from-keychain\n"

            return R()

        monkeypatch.setattr(subprocess, "run", fake_run)
        assert load_api_key() == "test-key-from-keychain"

    def test_raises_when_neither_available(self, monkeypatch):
        monkeypatch.delenv("FUELIX_API_KEY", raising=False)

        def fake_run(*args, **kwargs):
            class R:
                returncode = 1
                stdout = ""

            return R()

        monkeypatch.setattr(subprocess, "run", fake_run)
        with pytest.raises(FuelixError, match="No API key"):
            load_api_key()

    def test_env_empty_string_falls_through_to_keychain(self, monkeypatch):
        # Empty FUELIX_API_KEY should be treated as unset
        monkeypatch.setenv("FUELIX_API_KEY", "")

        def fake_run(*args, **kwargs):
            class R:
                returncode = 0
                stdout = "from-keychain\n"

            return R()

        monkeypatch.setattr(subprocess, "run", fake_run)
        assert load_api_key() == "from-keychain"


# --------------------------------------------------------------------------
# text_block helper
# --------------------------------------------------------------------------


class TestTextBlock:
    def test_plain_text(self):
        assert text_block("hello") == {"type": "text", "text": "hello"}

    def test_with_cache(self):
        block = text_block("transcript content", cache=True)
        assert block == {
            "type": "text",
            "text": "transcript content",
            "cache_control": {"type": "ephemeral"},
        }


# --------------------------------------------------------------------------
# FuelixClient.chat()
# --------------------------------------------------------------------------


class TestChat:
    @respx.mock
    def test_basic_call_returns_response_dict(self):
        respx.post("https://api.fuelix.ai/v1/chat/completions").mock(
            return_value=httpx.Response(
                200,
                json={
                    "choices": [{"message": {"content": "pong"}}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 1},
                },
            )
        )
        client = FuelixClient(api_key="test")
        result = client.chat(
            model="claude-haiku-4-5-20251001",
            messages=[{"role": "user", "content": "ping"}],
            max_tokens=10,
        )
        assert result["choices"][0]["message"]["content"] == "pong"
        assert result["usage"]["prompt_tokens"] == 10

    @respx.mock
    def test_sends_authorization_header(self):
        route = respx.post("https://api.fuelix.ai/v1/chat/completions").mock(
            return_value=httpx.Response(200, json={"choices": [{"message": {"content": ""}}]})
        )
        client = FuelixClient(api_key="bearer-token-xyz")
        client.chat(model="m", messages=[{"role": "user", "content": "hi"}])
        assert route.called
        assert route.calls[0].request.headers["authorization"] == "Bearer bearer-token-xyz"

    @respx.mock
    def test_cache_control_payload_shape(self):
        """Verify the client transparently passes cache_control content blocks to Fuel iX."""
        route = respx.post("https://api.fuelix.ai/v1/chat/completions").mock(
            return_value=httpx.Response(
                200,
                json={
                    "choices": [{"message": {"content": "ok"}}],
                    "usage": {
                        "cache_creation_input_tokens": 1500,
                        "cache_read_input_tokens": 0,
                    },
                },
            )
        )
        client = FuelixClient(api_key="test")
        messages = [
            {"role": "system", "content": "you are an assistant"},
            {
                "role": "user",
                "content": [
                    text_block("LONG_TRANSCRIPT_HERE", cache=True),
                    text_block("Summarize."),
                ],
            },
        ]
        client.chat(model="claude-haiku-4-5-20251001", messages=messages, max_tokens=50)

        import json as _json

        sent = _json.loads(route.calls[0].request.content)
        assert sent["messages"][1]["content"][0]["cache_control"] == {"type": "ephemeral"}
        assert sent["messages"][1]["content"][0]["text"] == "LONG_TRANSCRIPT_HERE"

    @respx.mock
    def test_429_retries_then_succeeds(self, monkeypatch):
        # No-op sleep to keep tests fast
        import scripts.fuelix as fuelix_mod

        monkeypatch.setattr(fuelix_mod.time, "sleep", lambda _: None)

        respx.post("https://api.fuelix.ai/v1/chat/completions").mock(
            side_effect=[
                httpx.Response(429, json={"error": "rate limited"}),
                httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]}),
            ]
        )
        client = FuelixClient(api_key="test")
        result = client.chat(model="m", messages=[{"role": "user", "content": "hi"}])
        assert result["choices"][0]["message"]["content"] == "ok"

    @respx.mock
    def test_429_exhausts_retries_raises(self, monkeypatch):
        import scripts.fuelix as fuelix_mod

        monkeypatch.setattr(fuelix_mod.time, "sleep", lambda _: None)

        respx.post("https://api.fuelix.ai/v1/chat/completions").mock(
            return_value=httpx.Response(429, json={"error": "rate limited"})
        )
        client = FuelixClient(api_key="test")
        with pytest.raises(FuelixRateLimitError):
            client.chat(model="m", messages=[{"role": "user", "content": "hi"}])

    @respx.mock
    def test_5xx_retries(self, monkeypatch):
        import scripts.fuelix as fuelix_mod

        monkeypatch.setattr(fuelix_mod.time, "sleep", lambda _: None)

        respx.post("https://api.fuelix.ai/v1/chat/completions").mock(
            side_effect=[
                httpx.Response(503, text="service unavailable"),
                httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]}),
            ]
        )
        client = FuelixClient(api_key="test")
        result = client.chat(model="m", messages=[{"role": "user", "content": "hi"}])
        assert result["choices"][0]["message"]["content"] == "ok"

    @respx.mock
    def test_400_does_not_retry(self):
        respx.post("https://api.fuelix.ai/v1/chat/completions").mock(
            return_value=httpx.Response(400, json={"error": "bad request"})
        )
        client = FuelixClient(api_key="test")
        with pytest.raises(FuelixError, match="HTTP 400"):
            client.chat(model="m", messages=[{"role": "user", "content": "hi"}])
        # If it retried we'd see >1 call; assert exactly 1
        assert respx.routes[0].call_count == 1

    @respx.mock
    def test_403_does_not_retry(self):
        # 4xx other than 429 should fail fast — no retry
        respx.post("https://api.fuelix.ai/v1/chat/completions").mock(
            return_value=httpx.Response(403, json={"error": "forbidden"})
        )
        client = FuelixClient(api_key="test")
        with pytest.raises(FuelixError, match="HTTP 403"):
            client.chat(model="m", messages=[{"role": "user", "content": "hi"}])
        assert respx.routes[0].call_count == 1


# --------------------------------------------------------------------------
# FuelixClient.transcribe() — Whisper audio transcription
# --------------------------------------------------------------------------


class TestTranscribe:
    _WHISPER_RESPONSE = {
        "task": "transcribe",
        "language": "english",
        "duration": 10.5,
        "segments": [
            {"id": 0, "start": 0.0, "end": 5.0, "text": " Hello world."},
            {"id": 1, "start": 5.0, "end": 10.5, "text": " This is a test."},
        ],
        "text": " Hello world. This is a test.",
    }

    @respx.mock
    def test_happy_path_returns_segments(self, tmp_path):
        audio = tmp_path / "clip.mp3"
        audio.write_bytes(b"fake-audio-bytes")

        respx.post("https://api.fuelix.ai/v1/audio/transcriptions").mock(
            return_value=httpx.Response(200, json=self._WHISPER_RESPONSE)
        )
        client = FuelixClient(api_key="test")
        result = client.transcribe(audio)

        assert "segments" in result
        assert result["segments"][0]["text"] == " Hello world."
        assert result["segments"][1]["start"] == 5.0

    @respx.mock
    def test_400_raises_fuelix_error(self, tmp_path):
        audio = tmp_path / "clip.mp3"
        audio.write_bytes(b"fake")

        respx.post("https://api.fuelix.ai/v1/audio/transcriptions").mock(
            return_value=httpx.Response(400, json={"error": "bad request"})
        )
        client = FuelixClient(api_key="test")
        with pytest.raises(FuelixError, match="Whisper HTTP 400"):
            client.transcribe(audio)

    @respx.mock
    def test_429_exhausts_retries_raises(self, tmp_path, monkeypatch):
        import scripts.fuelix as fuelix_mod

        monkeypatch.setattr(fuelix_mod.time, "sleep", lambda _: None)
        audio = tmp_path / "clip.mp3"
        audio.write_bytes(b"fake")

        respx.post("https://api.fuelix.ai/v1/audio/transcriptions").mock(
            return_value=httpx.Response(429, json={"error": "rate limited"})
        )
        client = FuelixClient(api_key="test")
        with pytest.raises(FuelixRateLimitError):
            client.transcribe(audio)

    @respx.mock
    def test_503_retries_then_succeeds(self, tmp_path, monkeypatch):
        import scripts.fuelix as fuelix_mod

        monkeypatch.setattr(fuelix_mod.time, "sleep", lambda _: None)
        audio = tmp_path / "clip.mp3"
        audio.write_bytes(b"fake")

        respx.post("https://api.fuelix.ai/v1/audio/transcriptions").mock(
            side_effect=[
                httpx.Response(503, text="unavailable"),
                httpx.Response(200, json=self._WHISPER_RESPONSE),
            ]
        )
        client = FuelixClient(api_key="test")
        result = client.transcribe(audio)
        assert "segments" in result


# --------------------------------------------------------------------------
# Real-API smoke test — gated by env var
# --------------------------------------------------------------------------


@pytest.mark.skipif(
    not os.environ.get("FUELIX_API_KEY"),
    reason="FUELIX_API_KEY not set; skipping real-API integration test",
)
class TestRealAPI:
    def test_real_chat_smoke(self):
        client = FuelixClient()
        result = client.chat(
            model="claude-haiku-4-5-20251001",
            messages=[{"role": "user", "content": "Reply with one word: pong"}],
            max_tokens=10,
        )
        assert result["choices"][0]["message"]["content"]
        assert result["usage"]["completion_tokens"] > 0


# --------------------------------------------------------------------------
# Bring-your-own LLM: any OpenAI-compatible endpoint
# --------------------------------------------------------------------------


@pytest.fixture
def no_llm_env(monkeypatch):
    for var in ("LLM_BASE_URL", "LLM_API_KEY", "LLM_PROMPT_CACHE", "LLM_TRANSCRIBE_MODEL"):
        monkeypatch.delenv(var, raising=False)
    return monkeypatch


class TestOwnLLM:
    def test_llm_api_key_wins_over_fuelix_key(self, no_llm_env):
        no_llm_env.setenv("LLM_API_KEY", "own-key")
        no_llm_env.setenv("FUELIX_API_KEY", "fuelix-key")
        assert load_api_key() == "own-key"

    def test_fuelix_is_the_default_endpoint(self, no_llm_env):
        assert FuelixClient(api_key="k").base_url == "https://api.fuelix.ai"

    @respx.mock
    def test_llm_base_url_routes_chat(self, no_llm_env):
        no_llm_env.setenv("LLM_BASE_URL", "http://localhost:4000/")
        route = respx.post("http://localhost:4000/v1/chat/completions").mock(
            return_value=httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})
        )
        FuelixClient(api_key="k").chat(model="m", messages=[{"role": "user", "content": "hi"}])
        assert route.called

    def test_base_url_may_already_end_in_v1(self, no_llm_env):
        no_llm_env.setenv("LLM_BASE_URL", "https://openrouter.ai/api/v1")
        assert FuelixClient(api_key="k").base_url == "https://openrouter.ai/api"

    def test_prompt_cache_marker_can_be_turned_off(self, no_llm_env):
        no_llm_env.setenv("LLM_PROMPT_CACHE", "0")
        assert text_block("t", cache=True) == {"type": "text", "text": "t"}

    @respx.mock
    def test_transcribe_model_from_env(self, no_llm_env, tmp_path):
        no_llm_env.setenv("LLM_TRANSCRIBE_MODEL", "whisper-large-v3")
        audio = tmp_path / "a.mp3"
        audio.write_bytes(b"x")
        route = respx.post("https://api.fuelix.ai/v1/audio/transcriptions").mock(
            return_value=httpx.Response(200, json={"segments": []})
        )
        FuelixClient(api_key="k").transcribe(audio)
        assert b"whisper-large-v3" in route.calls[0].request.content
