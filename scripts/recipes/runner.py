"""Recipe runner — calls Fuel iX with a recipe + video + transcript segments."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from pathlib import Path

import yaml

from scripts.cost import check_cap, compute_cost, project_cost
from scripts.fuelix import FuelixClient, text_block
from scripts.models import resolve_model
from scripts.recipes.loader import Recipe, render_user_prompt
from scripts.sources import TranscriptSegment, VideoRef
from scripts.tagging import enforce, parse_taxonomy


@dataclass(frozen=True)
class RecipeResult:
    markdown: str
    normalized_tags: dict
    model_used: str
    cost_usd: float
    prompt_version: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    llm_elapsed_sec: float = 0.0
    cache_read_tokens: int = 0
    cache_create_tokens: int = 0


def structure_budget(duration_min: float) -> tuple[int, int]:
    """Return (low, high) target count of concept groupings, scaled to video length.

    Short videos stay tight (5-7); long videos get proportionally more sections so
    detail isn't crushed into a fixed skeleton. ~1 concept per 12 minutes, clamped
    to [5, 14]. This is the depth/length balance lever.
    """
    target = int(duration_min / 12 + 0.5)
    high = max(7, min(14, target + 1))
    low = max(5, min(high - 1, target - 1))
    return low, high


def transcript_to_text(segments: list[TranscriptSegment]) -> str:
    lines = []
    for seg in segments:
        mm = int(seg.start // 60)
        ss = int(seg.start % 60)
        lines.append(f"[{mm:02d}:{ss:02d}] {seg.text}")
    return "\n".join(lines)


_FM_RE = re.compile(r"^---\n(.*?)\n---\s*\n?", re.DOTALL)


def _parse_llm_output(raw: str) -> tuple[dict, str]:
    text = raw.lstrip()
    m = _FM_RE.match(text)
    if m:
        try:
            fm = yaml.safe_load(m.group(1)) or {}
        except yaml.YAMLError:
            fm = {}
        body = text[m.end() :]
    else:
        fm = {}
        body = text
    return fm, body


def run_recipe(
    recipe: Recipe,
    video: VideoRef,
    segments: list[TranscriptSegment],
    *,
    taxonomy_path: Path,
    upgrade: bool = False,
    cost_budget: float | None = None,
) -> RecipeResult:
    if recipe.skip_llm:
        transcript_text = transcript_to_text(segments)
        normalized = enforce(
            llm_frontmatter={},
            channel_handle=video.channel_handle,
            taxonomy_path=taxonomy_path,
        )
        return RecipeResult(
            markdown=transcript_text,
            normalized_tags=normalized,
            model_used="none",
            cost_usd=0.0,
            prompt_version=recipe.prompt_version,
        )

    auto_upgrade = (
        recipe.auto_upgrade_minutes is not None
        and video.duration_min >= recipe.auto_upgrade_minutes
    )
    model = resolve_model(recipe.upgrade_model if (upgrade or auto_upgrade) else recipe.model)
    transcript_text = transcript_to_text(segments)

    concept_low, concept_high = structure_budget(video.duration_min)

    taxonomy_topics = parse_taxonomy(taxonomy_path) if taxonomy_path.exists() else []
    l1_taxonomy_list = ", ".join(taxonomy_topics) if taxonomy_topics else "uncategorized"

    user_prompt = render_user_prompt(
        recipe,
        video_id=video.video_id,
        title=video.title,
        channel=video.channel,
        channel_handle=video.channel_handle or "",
        published_date=video.published_date,
        duration_min=str(round(video.duration_min, 1)),
        l1_taxonomy_list=l1_taxonomy_list,
        transcript=transcript_text,
        description=video.description or "",
        concept_low=str(concept_low),
        concept_high=str(concept_high),
        bullets_low="5",
        bullets_high="8",
    )

    if cost_budget is not None:
        prompt_chars = len(recipe.system_prompt) + len(user_prompt)
        estimated = project_cost(
            prompt_chars=prompt_chars,
            model=model,
            max_output_tokens=recipe.max_output_tokens,
        )
        check_cap(projected=estimated, cap=cost_budget, label=video.video_id)

    messages = [
        {"role": "system", "content": recipe.system_prompt},
        {
            "role": "user",
            "content": [
                text_block(user_prompt, cache=recipe.cache_transcript),
            ],
        },
    ]
    # Dynamic ceiling: ~100 output tokens per minute of video, floored at 4000.
    # recipe.max_output_tokens: 0 means "use dynamic"; any positive value is a hard cap.
    dynamic_max = max(4000, int(video.duration_min * 100))
    effective_max = recipe.max_output_tokens if recipe.max_output_tokens > 0 else dynamic_max

    client = FuelixClient()
    t0 = time.perf_counter()
    response = client.chat(
        model=model,
        messages=messages,
        max_tokens=effective_max,
    )
    llm_elapsed_sec = round(time.perf_counter() - t0, 2)

    raw = response["choices"][0]["message"]["content"]
    usage = response.get("usage", {})
    cost = compute_cost(usage, model)
    prompt_tokens = usage.get("prompt_tokens", 0)
    completion_tokens = usage.get("completion_tokens", 0)
    cache_read_tokens = usage.get("cache_read_input_tokens", 0)
    cache_create_tokens = usage.get("cache_creation_input_tokens", 0)

    llm_fm, body = _parse_llm_output(raw)
    normalized = enforce(
        llm_frontmatter=llm_fm,
        channel_handle=video.channel_handle,
        taxonomy_path=taxonomy_path,
    )

    return RecipeResult(
        markdown=body.strip(),
        normalized_tags=normalized,
        model_used=model,
        cost_usd=cost,
        prompt_version=recipe.prompt_version,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        llm_elapsed_sec=llm_elapsed_sec,
        cache_read_tokens=cache_read_tokens,
        cache_create_tokens=cache_create_tokens,
    )
