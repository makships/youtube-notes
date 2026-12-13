#!/usr/bin/env python3
"""
D11 cache_control validation spike.

Tests whether Fuel iX's OpenAI-compatible /v1/chat/completions endpoint
honors Anthropic's cache_control: {type: 'ephemeral'} markers.

Method:
  1. Load real transcript (large enough to exceed Anthropic's 1024-token cache minimum).
  2. POST with structured content blocks + cache_control on transcript portion.
  3. Check response.usage for cache_creation_input_tokens.
  4. POST AGAIN with same cacheable prefix + different user question.
  5. Check response.usage for cache_read_input_tokens.
  6. If neither field appears, try /v1/messages (Anthropic-native) as fallback.

Cost: ~$0.05 total for 2 calls. Wall-clock: ~30s.

Exit:
  0 if caching works on /v1/chat/completions (OpenAI-compatible)
  1 if caching works only via /v1/messages (need SDK switch)
  2 if caching does not work on either route
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scripts.models import resolve_model  # noqa: E402

PROJECT_DIR = Path(__file__).resolve().parent.parent
VIDEO_ID = os.environ.get("YT_NOTES_PROBE_VIDEO_ID", "AbCdEfGh123")
TRANSCRIPT_PATH = PROJECT_DIR / "probe-outputs" / VIDEO_ID / "transcript.raw.json"
FUELIX_BASE = "https://api.fuelix.ai"
MODEL = resolve_model("haiku")


def load_key() -> str:
    key = os.environ.get("FUELIX_API_KEY")
    if key:
        return key
    proc = subprocess.run(
        [
            "security",
            "find-generic-password",
            "-s",
            "fuelix-api-key",
            "-a",
            os.environ["USER"],
            "-w",
        ],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        sys.exit("FAIL: cannot load Fuel iX key from Keychain")
    return proc.stdout.strip()


def load_transcript_text() -> str:
    with open(TRANSCRIPT_PATH) as f:
        segments = json.load(f)
    return "\n".join(
        f"[{int(s['start']) // 60}:{int(s['start']) % 60:02d}] {s['text'].strip()}"
        for s in segments
    )


def try_openai_compatible(api_key: str, transcript: str):
    """Test cache_control on /v1/chat/completions with structured content blocks."""
    print("=" * 70)
    print("ROUTE A: /v1/chat/completions with Anthropic-style content blocks")
    print("=" * 70)

    system = "You are a research assistant analyzing video transcripts."
    cacheable_user_part = f"<TRANSCRIPT>\n{transcript}\n</TRANSCRIPT>"

    def call(question: str):
        return httpx.post(
            f"{FUELIX_BASE}/v1/chat/completions",
            headers={"Authorization": f"Bearer {api_key}"},
            json={
                "model": MODEL,
                "messages": [
                    {"role": "system", "content": system},
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "text",
                                "text": cacheable_user_part,
                                "cache_control": {"type": "ephemeral"},
                            },
                            {"type": "text", "text": question},
                        ],
                    },
                ],
                "max_tokens": 100,
                "temperature": 0.0,
            },
            timeout=120.0,
        )

    print("Call 1: cache MISS expected (creation)")
    r1 = call("In one sentence, what is the main topic?")
    if r1.status_code != 200:
        print(f"  HTTP {r1.status_code}: {r1.text[:300]}")
        return False, None
    u1 = r1.json().get("usage", {})
    print(f"  usage: {json.dumps(u1, indent=2)}")

    print("\nCall 2: cache HIT expected (read)")
    r2 = call("In one sentence, what is the speaker's key claim about price action?")
    if r2.status_code != 200:
        print(f"  HTTP {r2.status_code}: {r2.text[:300]}")
        return False, None
    u2 = r2.json().get("usage", {})
    print(f"  usage: {json.dumps(u2, indent=2)}")

    cache_create_1 = u1.get("cache_creation_input_tokens", 0) or 0
    cache_read_2 = u2.get("cache_read_input_tokens", 0) or 0
    print()
    print(f"  call 1 cache_creation_input_tokens: {cache_create_1}")
    print(f"  call 2 cache_read_input_tokens:     {cache_read_2}")

    works = cache_create_1 > 0 and cache_read_2 > 0
    return works, {"call_1_usage": u1, "call_2_usage": u2}


def try_anthropic_native(api_key: str, transcript: str):
    """Test cache_control on /v1/messages (Anthropic-native)."""
    print()
    print("=" * 70)
    print("ROUTE B: /v1/messages (Anthropic-native)")
    print("=" * 70)

    cacheable_user_part = f"<TRANSCRIPT>\n{transcript}\n</TRANSCRIPT>"

    def call(question: str):
        return httpx.post(
            f"{FUELIX_BASE}/v1/messages",
            headers={
                "Authorization": f"Bearer {api_key}",
                "anthropic-version": "2023-06-01",
            },
            json={
                "model": MODEL,
                "max_tokens": 100,
                "system": "You are a research assistant analyzing video transcripts.",
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "text",
                                "text": cacheable_user_part,
                                "cache_control": {"type": "ephemeral"},
                            },
                            {"type": "text", "text": question},
                        ],
                    },
                ],
            },
            timeout=120.0,
        )

    print("Call 1: cache MISS expected (creation)")
    r1 = call("In one sentence, what is the main topic?")
    if r1.status_code != 200:
        print(f"  HTTP {r1.status_code}: {r1.text[:300]}")
        return False, None
    u1 = r1.json().get("usage", {})
    print(f"  usage: {json.dumps(u1, indent=2)}")

    print("\nCall 2: cache HIT expected (read)")
    r2 = call("In one sentence, what is the speaker's key claim about price action?")
    if r2.status_code != 200:
        print(f"  HTTP {r2.status_code}: {r2.text[:300]}")
        return False, None
    u2 = r2.json().get("usage", {})
    print(f"  usage: {json.dumps(u2, indent=2)}")

    cache_create_1 = u1.get("cache_creation_input_tokens", 0) or 0
    cache_read_2 = u2.get("cache_read_input_tokens", 0) or 0
    print()
    print(f"  call 1 cache_creation_input_tokens: {cache_create_1}")
    print(f"  call 2 cache_read_input_tokens:     {cache_read_2}")

    works = cache_create_1 > 0 and cache_read_2 > 0
    return works, {"call_1_usage": u1, "call_2_usage": u2}


def main():
    api_key = load_key()
    transcript = load_transcript_text()
    print(f"Transcript: {len(transcript)} chars (~{len(transcript) // 4} tokens)")
    print()

    works_a, details_a = try_openai_compatible(api_key, transcript)
    if works_a:
        print()
        print("✅ ROUTE A WORKS — /v1/chat/completions honors cache_control.")
        print("   Decision: keep current OpenAI-compatible client; add cache_control plumbing.")
        sys.exit(0)

    works_b, details_b = try_anthropic_native(api_key, transcript)
    if works_b:
        print()
        print("⚠️  ROUTE A FAILED, ROUTE B WORKS — must switch to /v1/messages route.")
        print("   Decision: refactor fuelix.py to use Anthropic-native endpoint + version header.")
        sys.exit(1)

    print()
    print("❌ NEITHER ROUTE SHOWED CACHE TOKENS.")
    print("   Decision: re-anchor cost model OR escalate to Fuel iX team.")
    print("   Per-call cost stays at uncached rates; D27 worker-per-video rationale weakens.")
    sys.exit(2)


if __name__ == "__main__":
    main()
