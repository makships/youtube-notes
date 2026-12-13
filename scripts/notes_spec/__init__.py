"""Notes spec: one structured LLM extraction; code renders markdown, HTML, PDF and the diagram."""

from scripts.notes_spec.adapter import to_diagram_spec
from scripts.notes_spec.build import NotesSpecResult, build_notes_spec
from scripts.notes_spec.lint import lint_spec
from scripts.notes_spec.schema import NotesSpecError, validate_spec

__all__ = [
    "NotesSpecError",
    "NotesSpecResult",
    "build_notes_spec",
    "lint_spec",
    "to_diagram_spec",
    "validate_spec",
]
