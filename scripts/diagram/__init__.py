"""Process-flow diagram: drawn by Python from the notes spec's stages (no image model).

The stages come from the single notes-spec extraction (scripts.notes_spec), so the
diagram and the notes can never disagree.
"""

from dataclasses import dataclass
from typing import Any

from scripts.diagram.render import render_svg

__all__ = ["ProcessDiagram", "diagram_from_spec"]


@dataclass(frozen=True)
class ProcessDiagram:
    spec: dict[str, Any]
    svg: str  # fixed-size SVG for the assets/ file
    svg_inline: str  # responsive SVG for embedding in notes.html
    model: str
    cost_usd: float


def diagram_from_spec(
    diagram_spec: dict[str, Any] | None, *, model: str = ""
) -> ProcessDiagram | None:
    """Render a diagram spec (from notes_spec.to_diagram_spec); None when there is nothing to draw."""
    if not diagram_spec:
        return None
    return ProcessDiagram(
        spec=diagram_spec,
        svg=render_svg(diagram_spec),
        svg_inline=render_svg(diagram_spec, responsive=True),
        model=model,
        cost_usd=0.0,  # the extraction call is paid for by the notes spec
    )
