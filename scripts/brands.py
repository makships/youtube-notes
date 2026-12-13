"""Brand registry: correct product spellings (see brands/brands.yaml).

A brand applies to a video when one of its `match` terms appears in the video title,
channel or extracted notes title. For an applicable brand, every alias (and any other
casing of the name) in the notes spec is rewritten to the correct spelling. Web
addresses such as beta.deepvue.com are left alone.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

BRANDS_DIR = Path(__file__).resolve().parent.parent / "brands"


@dataclass(frozen=True)
class Brand:
    key: str
    name: str
    aliases: tuple[str, ...]
    match: tuple[str, ...]

    def pattern(self) -> re.Pattern[str]:
        terms = sorted({self.name, *self.aliases}, key=len, reverse=True)
        alts = "|".join(r"\s+".join(re.escape(w) for w in t.split()) for t in terms)
        # Not part of a longer word, a path or a domain (".com", "beta.deepvue").
        return re.compile(rf"(?<![\w./@-])(?:{alts})(?![\w/@]|\.\w)", re.IGNORECASE)


def load_brands(path: Path | None = None) -> list[Brand]:
    path = path or BRANDS_DIR / "brands.yaml"
    if not path.exists():
        return []
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    brands = []
    for key, entry in data.items():
        brands.append(
            Brand(
                key=key,
                name=entry["name"],
                aliases=tuple(entry.get("aliases") or ()),
                match=tuple(m.lower() for m in entry.get("match") or (entry["name"],)),
            )
        )
    return brands


def brands_for(texts: list[str], brands: list[Brand]) -> list[Brand]:
    """Brands whose match terms appear in any of `texts` (case-insensitive)."""
    hay = " ".join(t for t in texts if t).lower()
    return [b for b in brands if any(m in hay for m in b.match)]


def fix_spelling(value: Any, brands: list[Brand]) -> Any:
    """Return `value` (any JSON-like structure) with brand names spelled correctly."""
    if not brands:
        return value
    if isinstance(value, str):
        for b in brands:
            value = b.pattern().sub(b.name, value)
        return value
    if isinstance(value, list):
        return [fix_spelling(v, brands) for v in value]
    if isinstance(value, dict):
        return {k: fix_spelling(v, brands) for k, v in value.items()}
    return value
