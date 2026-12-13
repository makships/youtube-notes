"""LLM client — Anthropic-cache-aware wrapper around /v1/chat/completions.

Defaults to Fuel iX, an enterprise LLM gateway that exposes Claude (and other)
models via an OpenAI-compatible chat-completions endpoint at https://api.fuelix.ai.
Any other OpenAI-compatible endpoint works too (see README, "Use your own LLM"):

    LLM_BASE_URL          endpoint root, e.g. https://openrouter.ai/api/v1
    LLM_API_KEY           its key (falls back to FUELIX_API_KEY, then Keychain)
    LLM_PROMPT_CACHE=0    omit the cache_control markers if the endpoint rejects them
    LLM_TRANSCRIBE_MODEL  speech-to-text model for Drive and local audio

The Fuel iX endpoint honors Anthropic-style `cache_control: {type: 'ephemeral'}` markers on
structured content blocks — empirically validated 2026-05-17 via
`scripts/probe_d11_cache.py`.

This module intentionally uses raw httpx rather than the OpenAI or Anthropic SDK
because the request shape needs to mix OpenAI-style top-level fields with
Anthropic-style content blocks — neither SDK is happy with that combination.

Public API:
    load_api_key()              → str, loads from env or macOS Keychain
    text_block(text, cache)     → dict, structured content block helper
    FuelixClient.chat(...)      → dict, POSTs to /v1/chat/completions with retry
    FuelixClient.transcribe(…)  → dict, POSTs audio to /v1/audio/transcriptions (Whisper)
"""

from __future__ import annotations

import os
import random
import subprocess
import time
from pathlib import Path
from typing import Any

import httpx

FUELIX_BASE_URL = "https://api.fuelix.ai"
# 900s ceiling: long videos now use a dynamic output budget (up to ~20k tokens),
# and on Sonnet (~42 tok/s) a full-length generation can run 8+ minutes. This is an
# upper bound, not a fixed wait — short Haiku calls still return in seconds.
DEFAULT_TIMEOUT = 900.0
MAX_RETRIES = 3
KEYCHAIN_SERVICE = "fuelix-api-key"


class FuelixError(Exception):
    """Generic Fuel iX call failure."""


class FuelixRateLimitError(FuelixError):
    """HTTP 429 after exhausting retries."""


def _env(name: str) -> str:
    return os.environ.get(name, "").strip()


def default_base_url() -> str:
    """LLM_BASE_URL when set, else Fuel iX. A trailing /v1 is dropped (paths add it)."""
    url = (_env("LLM_BASE_URL") or FUELIX_BASE_URL).rstrip("/")
    return url[: -len("/v1")] if url.endswith("/v1") else url


def load_api_key() -> str:
    """Load the API key: LLM_API_KEY, then FUELIX_API_KEY, then macOS Keychain.

    Raises FuelixError if no source has a non-empty key.
    """
    key = _env("LLM_API_KEY") or _env("FUELIX_API_KEY")
    if key:
        return key
    user = os.environ.get("USER", "")
    proc = subprocess.run(
        ["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-a", user, "-w"],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        raise FuelixError(
            "No API key: set LLM_API_KEY (any OpenAI-compatible endpoint) or "
            "FUELIX_API_KEY, or add a Keychain entry with `fuelix-set`."
        )
    return proc.stdout.strip()


def text_block(text: str, *, cache: bool = False) -> dict[str, Any]:
    """Build an Anthropic-style structured content block.

    When `cache=True`, adds `cache_control: {type: 'ephemeral'}` so Fuel iX caches
    the prefix up to and including this block for ~5 minutes. The cached tokens
    are billed at ~10% of normal input rate on subsequent calls that share the
    same prefix.

    Per Anthropic's caching docs, the cached prefix must be at least 1024 tokens
    for the cache to fire — short prompts won't see benefit.
    """
    block: dict[str, Any] = {"type": "text", "text": text}
    if cache and _env("LLM_PROMPT_CACHE") not in ("0", "false", "off", "no"):
        block["cache_control"] = {"type": "ephemeral"}
    return block


class FuelixClient:
    def __init__(
        self,
        api_key: str | None = None,
        *,
        base_url: str | None = None,
        timeout: float = DEFAULT_TIMEOUT,
        max_retries: int = MAX_RETRIES,
    ) -> None:
        self.api_key = api_key if api_key is not None else load_api_key()
        self.base_url = (base_url or default_base_url()).rstrip("/")
        self.timeout = timeout
        self.max_retries = max_retries

    def chat(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        max_tokens: int = 4000,
        temperature: float = 0.3,
        **extra: Any,
    ) -> dict[str, Any]:
        """POST to /v1/chat/completions with retry on 429/5xx. Returns parsed JSON."""
        url = f"{self.base_url}/v1/chat/completions"
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
            **extra,
        }
        return self._post_with_retry(url, payload)

    def _post_with_retry(self, url: str, payload: dict[str, Any]) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {self.api_key}"}
        last_error: Exception | None = None

        for attempt in range(self.max_retries):
            try:
                response = httpx.post(url, headers=headers, json=payload, timeout=self.timeout)
            except httpx.HTTPError as e:
                last_error = e
                if attempt < self.max_retries - 1:
                    self._sleep_backoff(attempt)
                    continue
                raise FuelixError(
                    f"HTTP transport error after {self.max_retries} attempts: {e}"
                ) from e

            if response.status_code == 429 or response.status_code >= 500:
                if attempt < self.max_retries - 1:
                    self._sleep_backoff(attempt)
                    continue
                if response.status_code == 429:
                    raise FuelixRateLimitError(
                        f"HTTP 429 after {self.max_retries} attempts: {response.text[:200]}"
                    )
                raise FuelixError(
                    f"HTTP {response.status_code} after {self.max_retries} attempts: {response.text[:200]}"
                )

            if response.status_code >= 400:
                # 4xx other than 429 — fail fast, no retry
                raise FuelixError(f"HTTP {response.status_code}: {response.text[:300]}")

            return response.json()

        # Reached when httpx.HTTPError fires on the final attempt: the
        # `if attempt < max_retries - 1: continue` guard does not fire on
        # the last iteration, so the loop exits normally here.
        raise FuelixError(f"HTTP transport error after {self.max_retries} attempts: {last_error}")

    def transcribe(
        self,
        audio_path: Path,
        *,
        model: str | None = None,
    ) -> dict[str, Any]:
        """POST audio to /v1/audio/transcriptions (Whisper). Returns verbose_json response.

        Response shape: {"segments": [{"start": float, "end": float, "text": str}, ...], ...}
        Uses a 10-minute timeout; audio uploads + transcription of long recordings can be slow.
        Retries on 429/5xx up to max_retries.
        """
        url = f"{self.base_url}/v1/audio/transcriptions"
        headers = {"Authorization": f"Bearer {self.api_key}"}
        last_error: Exception | None = None

        for attempt in range(self.max_retries):
            with open(audio_path, "rb") as fh:
                audio_bytes = fh.read()
            files = {"file": (audio_path.name, audio_bytes, "audio/mpeg")}
            data = {
                "model": model or _env("LLM_TRANSCRIBE_MODEL") or "whisper-1",
                "response_format": "verbose_json",
                "timestamp_granularities[]": "segment",
            }
            try:
                response = httpx.post(url, headers=headers, files=files, data=data, timeout=600.0)
            except httpx.HTTPError as e:
                last_error = e
                if attempt < self.max_retries - 1:
                    self._sleep_backoff(attempt)
                    continue
                raise FuelixError(
                    f"Whisper transport error after {self.max_retries} attempts: {e}"
                ) from e

            if response.status_code == 429 or response.status_code >= 500:
                if attempt < self.max_retries - 1:
                    self._sleep_backoff(attempt)
                    continue
                if response.status_code == 429:
                    raise FuelixRateLimitError(
                        f"Whisper HTTP 429 after {self.max_retries} attempts"
                    )
                raise FuelixError(
                    f"Whisper HTTP {response.status_code} after {self.max_retries} attempts: {response.text[:200]}"
                )

            if response.status_code >= 400:
                raise FuelixError(f"Whisper HTTP {response.status_code}: {response.text[:300]}")

            return response.json()

        raise FuelixError(
            f"Whisper transport error after {self.max_retries} attempts: {last_error}"
        )

    @staticmethod
    def _sleep_backoff(attempt: int) -> None:
        """Exponential backoff with jitter: 1s, 2s, 4s + up to 0.5s jitter."""
        delay = (2**attempt) + random.uniform(0, 0.5)
        time.sleep(delay)
