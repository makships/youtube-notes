"""Recipe loader — reads recipes/*.md, parses YAML frontmatter + prompt sections."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml


@dataclass(frozen=True)
class Recipe:
    name: str
    model: str
    upgrade_model: str
    output_dir: str
    filename_pattern: str
    cache_transcript: bool
    emits_tags: bool
    max_output_tokens: int
    system_prompt: str
    user_template: str
    prompt_version: str  # sha1(system_prompt + '\x00' + user_template)[:7]
    skip_llm: bool = False  # True → return raw transcript, no LLM call, $0 cost
    # Auto-upgrade to upgrade_model when video duration >= this many minutes.
    # None disables auto-upgrade (explicit --sonnet still works).
    auto_upgrade_minutes: int | None = None


_FRONTMATTER_RE = re.compile(r"^---\n(.*?)\n---\n?", re.DOTALL)
_SECTION_RE = re.compile(r"^# (System|Per-call template)\s*$", re.MULTILINE)


def load_recipe(path: Path) -> Recipe:
    """Parse a recipe markdown file and return a Recipe."""
    text = Path(path).read_text(encoding="utf-8")

    m = _FRONTMATTER_RE.match(text)
    if not m:
        raise ValueError(f"Recipe has no YAML frontmatter: {path}")

    fm: dict[str, Any] = yaml.safe_load(m.group(1))
    body = text[m.end() :]

    system_prompt, user_template = _split_body(body, path)
    system_prompt = system_prompt.strip()
    user_template = user_template.strip()

    version_hash = hashlib.sha1((system_prompt + "\x00" + user_template).encode()).hexdigest()[:7]

    return Recipe(
        name=fm["name"],
        model=fm["model"],
        upgrade_model=fm.get("upgrade_model", fm["model"]),
        output_dir=fm["output_dir"],
        filename_pattern=fm["filename_pattern"],
        cache_transcript=bool(fm.get("cache_transcript", True)),
        emits_tags=bool(fm.get("emits_tags", False)),
        max_output_tokens=int(fm.get("max_output_tokens", 2000)),
        system_prompt=system_prompt,
        user_template=user_template,
        prompt_version=version_hash,
        skip_llm=bool(fm.get("skip_llm", False)),
        auto_upgrade_minutes=(
            int(fm["auto_upgrade_minutes"]) if fm.get("auto_upgrade_minutes") is not None else None
        ),
    )


def _split_body(body: str, path: Path) -> tuple[str, str]:
    """Split recipe body on '# System' and '# Per-call template' headers."""
    parts = _SECTION_RE.split(body)
    # After split: [pre, label1, content1, label2, content2]
    if len(parts) != 5 or parts[1] != "System" or parts[3] != "Per-call template":
        missing = []
        if "System" not in parts:
            missing.append("'# System'")
        if "Per-call template" not in parts:
            missing.append("'# Per-call template'")
        raise ValueError(
            f"Recipe body must contain {' and '.join(missing or ['exactly one # System and one # Per-call template'])}: {path}"
        )
    return parts[2], parts[4]


def render_user_prompt(recipe: Recipe, **kwargs: str) -> str:
    """Substitute template variables into the recipe's user template."""
    return recipe.user_template.format(**kwargs)


def load_recipes_dir(recipes_dir: Path) -> dict[str, Recipe]:
    """Load all *.md recipe files (excluding _-prefixed) from a directory."""
    result: dict[str, Recipe] = {}
    for path in sorted(Path(recipes_dir).glob("*.md")):
        if path.name.startswith("_"):
            continue
        recipe = load_recipe(path)
        result[recipe.name] = recipe
    return result
