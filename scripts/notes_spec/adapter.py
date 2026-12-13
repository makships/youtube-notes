"""Map a validated notes spec to the dict scripts.diagram.render.render_svg expects."""

from __future__ import annotations

import re
from typing import Any

_MD_RE = re.compile(r"\*\*|`|(?<!\w)\*|\*(?!\w)")


def plain(text: str) -> str:
    """Inline markdown (bold, italics, backticks) removed."""
    return _MD_RE.sub("", text).strip()


def cell_text(cell: Any) -> str:
    """A Cell as one plain-text line: sets joined with ', ', sequences with ' → '."""
    if isinstance(cell, str):
        return plain(cell)
    if cell["kind"] == "sequence":
        body = " → ".join(plain(i) for i in cell["items"])
    elif cell["kind"] == "breakdown":
        body = ", ".join(plain(i["label"]) for i in cell["items"])
    else:
        body = ", ".join(plain(i) for i in cell["items"])
    lead = plain(cell["lead"])
    return f"{lead}: {body}" if lead and body else lead or body


def to_diagram_spec(spec: dict[str, Any]) -> dict[str, Any] | None:
    """Diagram input for a tutorial spec, or None when there are fewer than 2 stages."""
    stages = spec.get("stages") or []
    if len(stages) < 2:
        return None
    return {
        "title": plain(spec["title"]),
        "goal": {
            "heading": plain(spec["objective"]["heading"]),
            "text": plain(spec["summary"]),
        },
        "stages": [
            {
                "n": s["n"],
                "name": plain(s["name"]),
                "why": plain(s["gives"]),
                "area": s["area"],
                "gives": plain(s["gives"]),
                "cards": [
                    {
                        "title": plain(step["action"]),
                        "path": plain(step["where"]),
                        "note": cell_text(step["detail"]),
                        "ts": step["ts"],
                    }
                    for step in s["steps"]
                    if step["card"]
                ],
                "next_label": s["next_label"],
                "feeds_final": s["feeds_final"],
            }
            for s in stages
        ],
        "footer": spec["footer"],
    }
