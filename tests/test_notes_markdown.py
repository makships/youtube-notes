"""Tests for scripts.notes_markdown."""

import json
import re
from pathlib import Path

import mistune
import pytest

from scripts.notes_markdown import render_cell, render_markdown

SAMPLE = json.loads(
    (Path(__file__).parent.parent / "fixtures" / "notes_spec_sample.json").read_text()
)


def _spec(**over):
    spec = {
        "summary": "S.",
        "objective": {"heading": "Objective: X", "outcome": "o", "includes": "i", "done_when": "d"},
        "stages": [],
        "sections": [],
        "more": [],
    }
    spec.update(over)
    return spec


@pytest.fixture(scope="module")
def md():
    return render_markdown(SAMPLE)


def test_section_order_and_headings(md):
    heads = re.findall(r"^## .*$", md, re.M)
    assert heads == [
        "## Objective",
        "## Workflow · Stage 1: Capture Everything",
        "## Workflow · Stage 2: Organise Projects",
        "## More · From the video",
    ]
    assert md.startswith("> **In short:** A walkthrough")


def test_gives_line_and_steps_header(md):
    assert (
        "## Workflow · Stage 1: Capture Everything\n\n*Gives: one inbox that collects every note*\n\n"
        in md
    )
    assert "| # | Action | Where | Detail | |\n|---|---|---|---|---|" in md


def test_objective_table(md):
    assert "| Outcome | Includes | Done when |" in md
    assert (
        "| A **weekly review** you can start in one click | Inbox capture, project board, review template |"
        in md
    )


def test_ts_column_and_where_path(md):
    assert (
        "| 1 | Open the inbox | `Sidebar > Inbox` | Every new note lands here by default | [01:10] |"
        in md
    )
    assert "| 3 | Choose a capture method | Inbox toolbar |" in md
    assert "| *Only with due dates set* | [10:05] |" in md
    assert "[61:20] |" in md


def test_null_ts_and_empty_where_are_empty():
    spec = _spec(more=[{"columns": ["A"], "rows": [{"cells": ["x"], "ts": None}]}])
    assert "| x | |" in render_markdown(spec)
    st = {
        "n": 1,
        "name": "N",
        "gives": "",
        "steps": [{"action": "a", "where": "", "where_is_path": True, "detail": "", "ts": ""}],
    }
    assert "| 1 | a | | | |" in render_markdown(_spec(stages=[st]))


def test_set_and_sequence_inline():
    assert (
        render_cell({"kind": "set", "lead": "Works in", "items": ["a", "b"]})
        == "**Works in**: a, b"
    )
    assert render_cell({"kind": "set", "lead": "", "items": ["a", "b"]}) == "a, b"
    assert render_cell({"kind": "sequence", "lead": "", "items": ["a", "b", "c"]}) == "a → b → c"


def test_list_thresholds():
    six = list("abcdef")
    five = list("abcde")
    assert render_cell({"kind": "set", "lead": "", "items": five}) == "a, b, c, d, e"
    assert (
        render_cell({"kind": "set", "lead": "", "items": six})
        == "• a<br>• b<br>• c<br>• d<br>• e<br>• f"
    )
    assert render_cell({"kind": "set", "lead": "L", "items": six}).startswith("**L**<br>• a")
    assert render_cell({"kind": "sequence", "lead": "", "items": five}) == "a → b → c → d → e"
    assert (
        render_cell({"kind": "sequence", "lead": "", "items": six})
        == "1. a<br>2. b<br>3. c<br>4. d<br>5. e<br>6. f"
    )


def test_breakdown_cue_and_promoted_table_placement(md):
    assert "**3 capture methods** ↓" in md
    cue_row = next(ln for ln in md.splitlines() if "**3 capture methods** ↓" in ln)
    after = md.split(cue_row, 1)[1].lstrip("\n").splitlines()
    assert after[0] == "| Capture methods | Detail |"
    assert after[2] == "| **Quick note** | Typed thoughts, **one shortcut** |"
    # next block after the promoted table is the next heading
    assert (
        "## Workflow · Stage 2"
        in md.split("*Transcribed only on paid plans* |")[1].lstrip("\n")[:40]
    )


def test_stage_tables_follow_promoted_tables():
    bd = {"kind": "breakdown", "lead": "parts", "items": [{"label": "P", "detail": "d"}]}
    st = {
        "n": 1,
        "name": "N",
        "gives": "g",
        "steps": [
            {"action": "a", "where": "w", "where_is_path": False, "detail": bd, "ts": "00:01"}
        ],
        "tables": [{"columns": ["K"], "rows": [{"cells": ["v"], "ts": None}]}],
    }
    md = render_markdown(_spec(stages=[st]))
    assert md.index("| Parts | Detail |") < md.index("| K | |")


def test_pipe_escaping_and_no_newline_in_cell():
    spec = _spec(more=[{"columns": ["A|B"], "rows": [{"cells": ["x | y\nz"], "ts": None}]}])
    out = render_markdown(spec)
    assert "| A\\|B | |" in out
    assert "| x \\| y<br>z | |" in out


def test_no_blank_line_runs_and_trailing_newline(md):
    assert "\n\n\n" not in md
    assert md.endswith("|\n") and not md.endswith("\n\n")


def test_concept_sections_and_gives_optional():
    tbl = {"columns": ["K"], "rows": [{"cells": ["v"], "ts": "01:00"}]}
    secs = [
        {"name": "Alpha", "gives": "a thing", "tables": [tbl]},
        {"name": "Beta", "gives": "", "tables": [tbl]},
    ]
    md = render_markdown(_spec(sections=secs))
    assert "## Concept · Alpha\n\n*Gives: a thing*\n\n| K | |" in md
    assert "## Concept · Beta\n\n| K | |" in md
    assert md.index("Alpha") < md.index("Beta")


def test_empty_sections_omitted():
    md = render_markdown(_spec())
    assert "## Workflow" not in md and "## Concept" not in md and "## More" not in md


def test_renders_through_mistune_with_expected_table_count(md):
    html = mistune.create_markdown(plugins=["table"])(md)
    # objective, stage1 steps, stage1 breakdown, stage2 steps, stage2 view table, more
    assert html.count("<table>") == 6
    assert "<h2>More · From the video</h2>" in html


def test_headings_are_plain_text_so_sections_and_anchors_hold():
    """Inline markdown in a name would put tags in the h2, which the section wrapper skips."""
    data = json.loads(json.dumps(SAMPLE))
    data["stages"][0]["name"] = "Set up `npm` and **config**"
    out = render_markdown(data)
    assert "## Workflow · Stage 1: Set up npm and config" in out
    html = mistune.create_markdown()(out)
    assert re.search(r"<h2>Workflow · Stage 1: Set up npm and config</h2>", html)
