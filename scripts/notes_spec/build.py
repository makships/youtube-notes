"""One LLM call that returns the notes spec: prompt assembly, retry, validation, cost."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from scripts.cost import check_cap, compute_cost, project_cost
from scripts.fuelix import FuelixClient, text_block
from scripts.models import resolve_model
from scripts.notes_spec.lint import lint_spec, word_budget
from scripts.notes_spec.schema import NotesSpecError, validate_spec
from scripts.recipes.loader import Recipe
from scripts.recipes.runner import transcript_to_text
from scripts.sources import TranscriptSegment, VideoRef
from scripts.tagging import enforce, parse_taxonomy


@dataclass(frozen=True)
class NotesSpecResult:
    spec: dict[str, Any]
    normalized_tags: dict
    model_used: str
    cost_usd: float
    prompt_version: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    llm_elapsed_sec: float = 0.0
    cache_read_tokens: int = 0
    cache_create_tokens: int = 0
    warnings: list[str] = field(default_factory=list)


def stage_budget(duration_min: float) -> tuple[int, int]:
    """(low, high) stage count for a tutorial, 3-7, about one stage per 10 minutes."""
    target = max(3, min(7, int(duration_min / 10 + 0.5)))
    return max(3, target - 1), min(7, target + 1)


def steps_budget(duration_min: float) -> tuple[int, int]:
    if duration_min < 20:
        return 3, 5
    if duration_min < 60:
        return 3, 6
    return 4, 7


def _instruction_block(video: VideoRef, taxonomy: list[str]) -> str:
    stage_low, stage_high = stage_budget(video.duration_min)
    steps_low, steps_high = steps_budget(video.duration_min)
    l1 = ", ".join(taxonomy) if taxonomy else "uncategorized"
    return "\n".join(
        [
            f"Source URL: {video.url}",
            f"Title: {video.title}",
            f"Channel: {video.channel} ({video.channel_handle or ''})",
            f"Published: {video.published_date}",
            f"Duration: {round(video.duration_min, 1)} minutes",
            "",
            "BUDGET FOR THIS VIDEO (scaled to its length):",
            f"- Tutorial: {stage_low}-{stage_high} stages, {steps_low}-{steps_high} steps per stage.",
            f"- Review or talk: {stage_low}-{stage_high} sections.",
            f"- Keep the whole spec under about {word_budget(video.duration_min)} words.",
            "- Cover the video end to end: the last timestamps should be near its final minutes.",
            "",
            f"L1 topic MUST be one of: {l1}",
            "(if none truly fit, use `uncategorized`; do not invent a new L1)",
            "",
            "Video description (use only for context; do not copy promotional links):",
            "---",
            video.description or "",
            "---",
            "",
            "Return ONE JSON object in the notes-spec shape from the system prompt. "
            "JSON only: no markdown fences, no commentary.",
        ]
    )


def _extract_json(raw: str) -> Any:
    m = re.search(r"\{.*\}", raw or "", re.DOTALL)
    if not m:
        raise NotesSpecError("No JSON object in the notes reply")
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError as e:
        raise NotesSpecError(f"Notes reply is not valid JSON: {e}") from e


def build_notes_spec(
    recipe: Recipe,
    video: VideoRef,
    segments: list[TranscriptSegment],
    *,
    taxonomy_path: Path,
    upgrade: bool = False,
    cost_budget: float | None = None,
    client: FuelixClient | None = None,
) -> NotesSpecResult:
    auto_upgrade = (
        recipe.auto_upgrade_minutes is not None
        and video.duration_min >= recipe.auto_upgrade_minutes
    )
    model = resolve_model(recipe.upgrade_model if (upgrade or auto_upgrade) else recipe.model)
    taxonomy = parse_taxonomy(taxonomy_path) if taxonomy_path.exists() else []
    transcript_block = "TRANSCRIPT:\n" + transcript_to_text(segments)
    instructions = _instruction_block(video, taxonomy)
    max_tokens = max(6000, int(video.duration_min * 120))

    if cost_budget is not None:
        estimated = project_cost(
            prompt_chars=len(recipe.system_prompt) + len(transcript_block) + len(instructions),
            model=model,
            max_output_tokens=max_tokens,
        )
        check_cap(projected=estimated, cap=cost_budget, label=video.video_id)

    messages = [
        {"role": "system", "content": recipe.system_prompt},
        {
            "role": "user",
            "content": [
                text_block(transcript_block, cache=True),  # caching invariant
                text_block(instructions),
            ],
        },
    ]
    client = client or FuelixClient()
    cost = 0.0
    totals = {"prompt": 0, "completion": 0, "read": 0, "create": 0}
    elapsed = 0.0
    spec: dict[str, Any] | None = None
    last_error: NotesSpecError | None = None
    attempt_messages = messages
    for _ in range(2):  # one retry: a long JSON reply occasionally comes back malformed
        t0 = time.perf_counter()
        resp = client.chat(
            model=model,
            messages=attempt_messages,
            max_tokens=max_tokens,
            response_format={"type": "json_object"},
        )
        elapsed += time.perf_counter() - t0
        usage = resp.get("usage") or {}
        cost += compute_cost(usage, model)
        totals["prompt"] += usage.get("prompt_tokens", 0)
        totals["completion"] += usage.get("completion_tokens", 0)
        totals["read"] += usage.get("cache_read_input_tokens", 0)
        totals["create"] += usage.get("cache_creation_input_tokens", 0)
        content = None
        try:
            content = resp["choices"][0]["message"]["content"]
            spec = validate_spec(_extract_json(content))
            break
        except (KeyError, IndexError, TypeError) as e:
            last_error = NotesSpecError(f"Unexpected notes response shape: {e}")
        except NotesSpecError as e:
            last_error = e
        # Retry with the failure named; the cached transcript prefix stays identical.
        attempt_messages = messages
        if content:
            attempt_messages = messages + [
                {"role": "assistant", "content": content},
                {
                    "role": "user",
                    "content": f"That reply failed validation: {last_error}. "
                    "Return the complete corrected JSON object only.",
                },
            ]
    if spec is None:
        raise last_error or NotesSpecError("Notes extraction failed")

    normalized = enforce(
        llm_frontmatter={"topic": spec["topic"], "tags": spec["tags"]},
        channel_handle=video.channel_handle,
        taxonomy_path=taxonomy_path,
    )
    return NotesSpecResult(
        spec=spec,
        normalized_tags=normalized,
        model_used=model,
        cost_usd=round(cost, 6),
        prompt_version=recipe.prompt_version,
        prompt_tokens=totals["prompt"],
        completion_tokens=totals["completion"],
        llm_elapsed_sec=round(elapsed, 2),
        cache_read_tokens=totals["read"],
        cache_create_tokens=totals["create"],
        warnings=lint_spec(spec, video.duration_min) + list(normalized.get("warnings", [])),
    )
