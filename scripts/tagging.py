"""Tagging post-process — L1 enforcement, L2 normalization, channel auto-add.

Inputs: LLM-emitted frontmatter dict from the notes recipe (contains `topic` + `tags`).
Outputs: cleaned tagging dict with:
  - `topic` validated against taxonomy (unknown → `uncategorized` + warning)
  - `tags` normalized (lowercase, kebab-case, invalid dropped, deduped, capped at 5)
  - Channel handle auto-added as an extra L2 tag

The post-processor is the load-bearing safety: it does NOT trust the LLM to
self-police. Per `feedback_synthesizer_constraints_need_programmatic_verification`.

L2 cap rationale: this is a *circuit breaker*, not the design constraint.
The recipe prompt uses a 5-dimension rubric (tool / module / technique /
subject / format) which naturally bounds output to 0-5 tags; the cap here
trims only in pathological cases (e.g., LLM hallucinates 30 tags). Channel
handle auto-appends as the 6th, max total = 6.
"""

from __future__ import annotations

import re
from pathlib import Path

_TAXONOMY_LINE = re.compile(r"^\s*-\s+([a-z0-9-]+)\s*$", re.MULTILINE)
_L2_INVALID_CHARS = re.compile(r"[^a-z0-9]+")
_MAX_LLM_L2_TAGS = 5


def parse_taxonomy(path: Path) -> list[str]:
    """Read `recipes/_taxonomy.md` and return the L1 list in declaration order."""
    text = Path(path).read_text()
    return _TAXONOMY_LINE.findall(text)


def normalize_l2_tag(raw: str) -> str | None:
    """Lowercase + replace non-alphanumeric runs with single dash; trim.

    Returns None if the normalized result is empty (e.g., input was all punctuation).
    """
    if not raw:
        return None
    s = _L2_INVALID_CHARS.sub("-", raw.lower()).strip("-")
    return s or None


def _normalize_channel_handle(handle: str | None) -> str | None:
    if not handle:
        return None
    # Strip leading @ and normalize like an L2 tag
    return normalize_l2_tag(handle.lstrip("@"))


def enforce(
    *,
    llm_frontmatter: dict,
    channel_handle: str | None,
    taxonomy_path: Path,
) -> dict:
    """Validate + normalize LLM-emitted tagging.

    Returns dict with `topic`, `tags`, and `warnings` (list of strings).
    """
    taxonomy = parse_taxonomy(taxonomy_path)
    warnings: list[str] = []

    # --- L1 topic ---
    raw_topic = (llm_frontmatter.get("topic") or "").strip()
    topic_lower = raw_topic.lower()
    if topic_lower in taxonomy:
        topic = topic_lower
    elif not raw_topic:
        topic = "uncategorized"
        warnings.append("LLM did not emit a topic; defaulted to uncategorized")
    else:
        topic = "uncategorized"
        warnings.append(f"L1 '{raw_topic}' not in taxonomy; coerced to uncategorized")

    # --- L2 tags ---
    raw_tags = llm_frontmatter.get("tags") or []
    normalized: list[str] = []
    seen: set[str] = set()
    for raw in raw_tags:
        n = normalize_l2_tag(str(raw))
        if n and n not in seen:
            normalized.append(n)
            seen.add(n)

    # Cap LLM-emitted tags before adding channel (circuit breaker — see module docstring).
    capped = normalized[:_MAX_LLM_L2_TAGS]
    if len(normalized) > _MAX_LLM_L2_TAGS:
        warnings.append(
            f"LLM emitted {len(normalized)} L2 tags; trimmed to first "
            f"{_MAX_LLM_L2_TAGS} (prompt rubric expects ≤5)"
        )

    # Add channel as the final tag (deduped against existing)
    channel_tag = _normalize_channel_handle(channel_handle)
    if channel_tag and channel_tag not in capped:
        capped.append(channel_tag)

    return {
        "topic": topic,
        "tags": capped,
        "warnings": warnings,
    }
