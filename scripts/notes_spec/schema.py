"""Notes spec: validation and normalisation against the contract in docs/notes-spec.md."""

from __future__ import annotations

import re
from typing import Any

VIDEO_TYPES = ("tutorial", "review", "talk")
LIST_KINDS = ("set", "sequence", "breakdown")
MAX_CARDS = 4

_TS_RE = re.compile(r"^(\d{1,3}):([0-5]\d)$")
_HMS_RE = re.compile(r"^(\d{1,2}):([0-5]\d):([0-5]\d)$")
# A leaked citation such as "[05:56]" or "[05:56–06:10]" (hyphen or en dash)
_LEAK_RE = re.compile(r"\s*\[\d{1,3}:\d{2}(?::\d{2})?(?:\s*[–-]\s*\d{1,3}:\d{2}(?::\d{2})?)?\]")


class NotesSpecError(ValueError):
    """The model's JSON does not match the notes-spec contract."""


def _text(value: Any, where: str, *, required: bool = False) -> str:
    if value is None:
        value = ""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        value = str(value)
    if not isinstance(value, str):
        raise NotesSpecError(f"{where}: expected text, got {type(value).__name__}")
    out = re.sub(r" {2,}", " ", _LEAK_RE.sub("", value)).strip()
    if required and not out:
        raise NotesSpecError(f"{where}: must not be empty")
    return out


def _ts(value: Any, where: str) -> str:
    """Return a start time as 'mm:ss' (minutes may exceed 59), or '' when absent."""
    if value is None or value == "":
        return ""
    if not isinstance(value, str):
        raise NotesSpecError(f"{where}: ts must be a 'mm:ss' string")
    s = value.strip()
    if _TS_RE.match(s):
        mm, ss = s.split(":")
        return f"{int(mm):02d}:{ss}"
    m = _HMS_RE.match(s)
    if m:  # 'h:mm:ss' folds into minutes so renderers see one shape
        h, mm, ss = (int(g) for g in m.groups())
        return f"{h * 60 + mm:02d}:{ss:02d}"
    raise NotesSpecError(f"{where}: bad ts {value!r}, expected 'mm:ss'")


def _cell(value: Any, where: str) -> str | dict[str, Any]:
    if isinstance(value, dict):
        kind = value.get("kind")
        if kind not in LIST_KINDS:
            raise NotesSpecError(f"{where}: bad list kind {kind!r}")
        raw_items = value.get("items")
        if not isinstance(raw_items, list):
            raise NotesSpecError(f"{where}: list items must be an array")
        items: list[Any] = []
        for i, item in enumerate(raw_items, start=1):
            at = f"{where}.items[{i}]"
            if kind == "breakdown":
                if not isinstance(item, dict):
                    raise NotesSpecError(f"{at}: breakdown items need label and detail")
                items.append(
                    {
                        "label": _text(item.get("label"), f"{at}.label", required=True),
                        "detail": _text(item.get("detail"), f"{at}.detail"),
                    }
                )
            else:
                if isinstance(item, (dict, list)):
                    raise NotesSpecError(f"{at}: {kind} items must be text")
                text = _text(item, at)
                if text:
                    items.append(text)
        return {"kind": kind, "lead": _text(value.get("lead"), f"{where}.lead"), "items": items}
    return _text(value, where)


def _table(value: Any, where: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise NotesSpecError(f"{where}: table must be an object")
    columns = value.get("columns")
    if not isinstance(columns, list) or not columns:
        raise NotesSpecError(f"{where}: table needs columns")
    columns = [_text(c, f"{where}.columns", required=True) for c in columns]
    rows_in = value.get("rows")
    if not isinstance(rows_in, list):
        raise NotesSpecError(f"{where}: table rows must be an array")
    rows = []
    for i, row in enumerate(rows_in, start=1):
        at = f"{where}.rows[{i}]"
        if isinstance(row, list):  # tolerate a bare cell array
            row = {"cells": row}
        if not isinstance(row, dict) or not isinstance(row.get("cells"), list):
            raise NotesSpecError(f"{at}: row needs a cells array")
        cells = [_cell(c, f"{at}.cells[{j}]") for j, c in enumerate(row["cells"], start=1)]
        cells = _fit_row(cells, len(columns))
        rows.append({"cells": cells, "ts": _ts(row.get("ts"), f"{at}.ts") or None})
    return {"columns": columns, "rows": rows}


def _fit_row(cells: list[Any], width: int) -> list[Any]:
    """Repair a row whose cell count misses the column count.

    A short row is padded with blanks. Extra cells are folded into the last
    column, so no extracted text is lost to a miscount by the model.
    """
    if len(cells) < width:
        return cells + [""] * (width - len(cells))
    if len(cells) > width:
        head, tail = cells[: width - 1], cells[width - 1 :]
        if all(isinstance(c, str) for c in tail):
            return head + ["; ".join(c for c in tail if c)]
        return head + [next((c for c in tail if not isinstance(c, str)), tail[0])]
    return cells


def _tables(value: Any, where: str) -> list[dict[str, Any]]:
    if value in (None, ""):
        return []
    if not isinstance(value, list):
        raise NotesSpecError(f"{where}: tables must be an array")
    return [_table(t, f"{where}[{i}]") for i, t in enumerate(value, start=1)]


def _step(value: Any, where: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise NotesSpecError(f"{where}: step must be an object")
    where_text = _text(value.get("where"), f"{where}.where")
    return {
        "action": _text(value.get("action"), f"{where}.action", required=True),
        "where": where_text,
        "where_is_path": bool(value.get("where_is_path")) and bool(where_text),
        "detail": _cell(value.get("detail"), f"{where}.detail"),
        "ts": _ts(value.get("ts"), f"{where}.ts"),
        "card": bool(value.get("card")),
    }


def _cap_cards(steps: list[dict[str, Any]]) -> None:
    """At most MAX_CARDS cards per stage; if none are marked, the first MAX_CARDS steps."""
    if not any(s["card"] for s in steps):
        for s in steps[:MAX_CARDS]:
            s["card"] = True
        return
    seen = 0
    for s in steps:
        if s["card"]:
            seen += 1
            if seen > MAX_CARDS:
                s["card"] = False


def _stage(value: Any, index: int) -> dict[str, Any]:
    where = f"stages[{index}]"
    if not isinstance(value, dict):
        raise NotesSpecError(f"{where}: stage must be an object")
    steps_in = value.get("steps")
    if not isinstance(steps_in, list):
        raise NotesSpecError(f"{where}: steps must be an array")
    steps = [_step(s, f"{where}.steps[{i}]") for i, s in enumerate(steps_in, start=1)]
    _cap_cards(steps)
    return {
        "n": index,
        "name": _text(value.get("name"), f"{where}.name", required=True),
        "area": _text(value.get("area"), f"{where}.area"),
        "gives": _text(value.get("gives"), f"{where}.gives"),
        "next_label": _text(value.get("next_label"), f"{where}.next_label"),
        "feeds_final": _text(value.get("feeds_final"), f"{where}.feeds_final"),
        "steps": steps,
        "tables": _tables(value.get("tables"), f"{where}.tables"),
    }


def _section(value: Any, index: int) -> dict[str, Any]:
    where = f"sections[{index}]"
    if not isinstance(value, dict):
        raise NotesSpecError(f"{where}: section must be an object")
    return {
        "name": _text(value.get("name"), f"{where}.name", required=True),
        "gives": _text(value.get("gives"), f"{where}.gives"),
        "tables": _tables(value.get("tables"), f"{where}.tables"),
    }


def validate_spec(data: Any) -> dict[str, Any]:
    """Return a normalised copy of `data`, or raise NotesSpecError on a structural failure."""
    if not isinstance(data, dict):
        raise NotesSpecError("Notes spec must be a JSON object")
    video_type = data.get("video_type")
    if video_type not in VIDEO_TYPES:
        raise NotesSpecError(f"video_type must be one of {VIDEO_TYPES}, got {video_type!r}")

    obj_in = data.get("objective")
    if not isinstance(obj_in, dict):
        raise NotesSpecError("objective is missing")
    objective = {
        "heading": _text(obj_in.get("heading"), "objective.heading", required=True),
        "outcome": _cell(obj_in.get("outcome"), "objective.outcome"),
        "includes": _cell(obj_in.get("includes"), "objective.includes"),
        "done_when": _cell(obj_in.get("done_when"), "objective.done_when"),
    }

    stages_in = data.get("stages") or []
    sections_in = data.get("sections") or []
    if not isinstance(stages_in, list) or not isinstance(sections_in, list):
        raise NotesSpecError("stages and sections must be arrays")
    if video_type == "tutorial":
        if not stages_in:
            raise NotesSpecError("A tutorial needs stages")
        stages = [_stage(s, i) for i, s in enumerate(stages_in, start=1)]
    else:
        stages = []
    sections = [_section(s, i) for i, s in enumerate(sections_in, start=1)]
    if video_type != "tutorial" and not sections:
        raise NotesSpecError(f"A {video_type} needs sections")

    tags_in = data.get("tags") or []
    if not isinstance(tags_in, list):
        raise NotesSpecError("tags must be an array")
    return {
        "title": _text(data.get("title"), "title", required=True),
        "video_type": video_type,
        "summary": _text(data.get("summary"), "summary"),
        "topic": _text(data.get("topic"), "topic"),
        "tags": [t for t in (_text(t, "tags") for t in tags_in) if t],
        "objective": objective,
        "stages": stages,
        "sections": sections,
        "more": _tables(data.get("more"), "more"),
        "footer": _text(data.get("footer"), "footer"),
    }
