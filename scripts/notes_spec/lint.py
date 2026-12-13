"""Soft checks on a validated notes spec. Warnings only; nothing here rejects a spec."""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

MAX_TEXT_CHARS = 160
BANNED_PHRASES = (
    "end goal",
    "connecting the dots",
    "what you end up with",
    "know you are there",
    "in this video",
)
_BOLD_RE = re.compile(r"\*\*[^*]+\*\*")


def word_budget(duration_min: float) -> int:
    return int(min(1600, max(500, 13 * duration_min)))


def _cell_strings(cell: Any) -> list[str]:
    if isinstance(cell, str):
        return [cell]
    out = [cell.get("lead", "")]
    for item in cell.get("items", []):
        out.extend([item["label"], item["detail"]] if isinstance(item, dict) else [item])
    return [s for s in out if s]


def _cells(spec: dict[str, Any]) -> Iterator[tuple[str, Any]]:
    """Every Cell in the spec with a readable location."""
    obj = spec["objective"]
    for key in ("outcome", "includes", "done_when"):
        yield f"objective.{key}", obj[key]
    for stage in spec["stages"]:
        for step in stage["steps"]:
            yield f"stage {stage['n']} step '{step['action']}'", step["detail"]
        for table in stage["tables"]:
            yield from _table_cells(f"stage {stage['n']}", table)
    for section in spec["sections"]:
        for table in section["tables"]:
            yield from _table_cells(f"section '{section['name']}'", table)
    for table in spec["more"]:
        yield from _table_cells("more", table)


def _table_cells(where: str, table: dict[str, Any]) -> Iterator[tuple[str, Any]]:
    for r, row in enumerate(table["rows"], start=1):
        for cell in row["cells"]:
            yield f"{where} row {r}", cell


def _all_strings(spec: dict[str, Any]) -> list[str]:
    out = [spec["title"], spec["summary"], spec["objective"]["heading"], spec["footer"]]
    for _, cell in _cells(spec):
        out.extend(_cell_strings(cell))
    for stage in spec["stages"]:
        out.extend([stage["name"], stage["gives"]])
        for step in stage["steps"]:
            out.extend([step["action"], step["where"]])
        for table in stage["tables"]:
            out.extend(table["columns"])
    for section in spec["sections"]:
        out.extend([section["name"], section["gives"]])
        for table in section["tables"]:
            out.extend(table["columns"])
    for table in spec["more"]:
        out.extend(table["columns"])
    return out


def lint_spec(spec: dict[str, Any], duration_min: float) -> list[str]:
    warnings: list[str] = []
    for where, cell in _cells(spec):
        strings = _cell_strings(cell)
        for s in strings:
            if len(s) > MAX_TEXT_CHARS:
                warnings.append(f"{where}: text over {MAX_TEXT_CHARS} chars ({len(s)})")
        if sum(len(_BOLD_RE.findall(s)) for s in strings) > 1:
            warnings.append(f"{where}: more than one bold term in a cell")
        if isinstance(cell, dict) and len(cell["items"]) < 2:
            warnings.append(f"{where}: {cell['kind']} list has fewer than 2 items")
    for stage in spec["stages"]:
        if not stage["steps"]:
            warnings.append(f"stage {stage['n']}: no steps")

    strings = _all_strings(spec)
    lowered = "\n".join(strings).lower()
    for phrase in BANNED_PHRASES:
        if phrase in lowered:
            warnings.append(f"banned phrase: '{phrase}'")

    words = sum(len(s.split()) for s in strings)
    budget = word_budget(duration_min)
    if words > budget:
        warnings.append(f"total {words} words over the {budget}-word budget")
    return warnings
