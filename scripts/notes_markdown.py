"""Render a notes spec (see docs/notes-spec.md) into notes.md markdown.

Pure functions, no I/O. The formatting rules from the contract live here so
the Obsidian copy and the HTML renderer input cannot drift.
"""

from __future__ import annotations

from scripts.notes_spec.adapter import plain

LIST_LIMIT = 5  # set/sequence cells longer than this switch to multi-line form


def _esc(text: str) -> str:
    """Make text safe for one table cell: escape pipes, no raw newlines."""
    return str(text).replace("|", "\\|").replace("\r\n", "\n").replace("\n", "<br>")


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def render_cell(cell) -> str:
    """Render one cell (Text or List) to a single-line markdown table cell.

    A breakdown renders as its cue (`**N lead** ↓`); the caller emits the
    promoted table via `_breakdown_table`.
    """
    if cell is None:
        return ""
    if isinstance(cell, str):
        return _esc(cell)
    kind, lead, items = cell.get("kind"), cell.get("lead", ""), cell.get("items", [])
    if kind == "set":
        items = [_esc(i) for i in items]
        if len(items) > LIST_LIMIT:
            body = "<br>".join(f"• {i}" for i in items)
            return f"**{_esc(lead)}**<br>{body}" if lead else body
        body = ", ".join(items)
        return f"**{_esc(lead)}**: {body}" if lead else body
    if kind == "sequence":
        items = [_esc(i) for i in items]
        if len(items) > LIST_LIMIT:
            return "<br>".join(f"{n}. {i}" for n, i in enumerate(items, 1))
        return " → ".join(items)
    if kind == "breakdown":
        return f"**{len(items)} {_esc(lead) or 'items'}** ↓"
    raise ValueError(f"unknown list kind: {kind!r}")


def _is_breakdown(cell) -> bool:
    return isinstance(cell, dict) and cell.get("kind") == "breakdown"


def _breakdown_table(cell: dict) -> str:
    # shortcut: promoted tables carry no timestamp column, upgrade if breakdown items gain ts
    head = _cap(cell.get("lead", "")) or "Item"
    lines = ["| " + _esc(head) + " | Detail |", "|---|---|"]
    for item in cell["items"]:
        lines.append(f"| **{_esc(item['label'])}** | {render_cell(item.get('detail', ''))} |")
    return "\n".join(lines)


def _row(cells: list[str]) -> str:
    return "|" + "".join(f" {c} |" if c else " |" for c in cells)


def _table(header: list[str], rows: list[list[str]]) -> str:
    return "\n".join([_row(header), "|" + "---|" * len(header), *map(_row, rows)])


def _ts(ts) -> str:
    return f"[{ts}]" if ts else ""


def _promoted(cells) -> list[str]:
    return [_breakdown_table(c) for c in cells if _is_breakdown(c)]


def _generic_table(table: dict) -> list[str]:
    """A spec Table plus the promoted tables of its breakdown cells."""
    header = [_esc(c) for c in table["columns"]] + [""]
    rows = [[render_cell(c) for c in r["cells"]] + [_ts(r.get("ts"))] for r in table["rows"]]
    cells = [c for r in table["rows"] for c in r["cells"]]
    return [_table(header, rows), *_promoted(cells)]


def _steps_table(steps: list[dict]) -> list[str]:
    header = ["#", "Action", "Where", "Detail", ""]
    rows = []
    for n, s in enumerate(steps, 1):
        where = s.get("where", "")
        where_cell = f"`{_esc(where)}`" if where and s.get("where_is_path") else _esc(where)
        rows.append(
            [
                str(n),
                render_cell(s["action"]),
                where_cell,
                render_cell(s.get("detail", "")),
                _ts(s.get("ts")),
            ]
        )
    return [_table(header, rows), *_promoted(s.get("detail") for s in steps)]


def _gives(text: str) -> list[str]:
    return [f"*Gives: {text}*"] if text else []


def render_markdown(spec: dict) -> str:
    """Render a notes spec dict to the notes.md markdown (ends with one newline)."""
    blocks: list[str] = []
    if spec.get("summary"):
        blocks.append(f"> **In short:** {spec['summary']}")

    obj = spec["objective"]
    cells = [obj["outcome"], obj["includes"], obj["done_when"]]
    blocks += [
        "## Objective",
        _table(["Outcome", "Includes", "Done when"], [[render_cell(c) for c in cells]]),
    ]
    blocks += _promoted(cells)

    for st in spec.get("stages", []):
        blocks.append(f"## Workflow · Stage {st['n']}: {plain(st['name'])}")
        blocks += _gives(st.get("gives", ""))
        if st.get("steps"):
            blocks += _steps_table(st["steps"])
        for t in st.get("tables", []):
            blocks += _generic_table(t)

    for sec in spec.get("sections", []):
        blocks.append(f"## Concept · {plain(sec['name'])}")
        blocks += _gives(sec.get("gives", ""))
        for t in sec.get("tables", []):
            blocks += _generic_table(t)

    if spec.get("more"):
        blocks.append("## More · From the video")
        for t in spec["more"]:
            blocks += _generic_table(t)

    return "\n\n".join(blocks) + "\n"
