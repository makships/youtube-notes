# Notes spec (contract)

One LLM call extracts a **notes spec** (JSON) from the transcript. Code renders everything else from it:
the process diagram, `notes.md` (Obsidian), `notes.html` and `notes.pdf`. The model decides *content and
relationships*; the renderer decides *format*. Format rules live in code so they cannot drift.

Sample: [`fixtures/notes_spec_sample.json`](../fixtures/notes_spec_sample.json) (synthetic).

## Shape

```text
NotesSpec = {
  "title":      str,            # "<Product>: <outcome>", title case; used as the diagram title
  "video_type": "tutorial" | "review" | "talk",
  "summary":    str,            # 1-2 sentences; rendered as the "In short" line under the video title
  "topic":      str,            # L1 taxonomy topic (validated by scripts.tagging.enforce)
  "tags":       [str],          # up to 5 L2 tags (normalised by enforce)
  "objective": {
    "heading":   str,           # "Objective: <outcome>"; the diagram's goal box heading
    "outcome":   Cell,
    "includes":  Cell,
    "done_when": Cell
  },
  "stages":   [Stage],          # tutorial: 3-7 stages in the order a viewer should do them; review/talk: []
  "sections": [Section],        # review/talk body; tutorial: optional supporting tables (comparisons etc.)
  "more":     [Table],          # useful but secondary; folded under "More from the video"
  "footer":   str               # diagram footer line ("" allowed)
}

Stage   = { "n": int, "name": str, "area": str, "gives": str,
            "next_label": str, "feeds_final": str,
            "steps": [Step], "tables": [Table] }
Step    = { "action": str, "where": str, "where_is_path": bool,
            "detail": Cell, "ts": str, "card": bool }
Section = { "name": str, "gives": str, "tables": [Table] }
Table   = { "columns": [str], "rows": [Row] }
Row     = { "cells": [Cell], "ts": str | null }        # len(cells) == len(columns)
Cell    = Text | List
Text    = str     # inline markdown only: **one key term**, *a caution*, `a click path`
List    = { "kind": "set" | "sequence" | "breakdown",
            "lead": Text,                               # may be ""
            "items": [str]                              # set / sequence
                   | [{ "label": str, "detail": Text }] # breakdown
          }
```

* `ts` is the **start** time only, `"mm:ss"` where minutes may exceed 59 (`"68:12"`); renderers format it.
* `where_is_path: true` means `where` is a click path (`A > B > C`) and renders in backticks; otherwise plain text.
* `card: true` marks up to 4 steps per stage for the diagram; if none are marked the first 4 are used.
* No timestamps inside any Text. No headings, prose paragraphs or bullets inside Text.

## Rendering rules (owned by code)

| Rule | Behaviour |
|---|---|
| Section shape | Heading, one italic `Gives:` line, then tables only. No free text between tables |
| Summary | `> **In short:** …` above `## Objective` in markdown; moved into the title area in HTML |
| Objective | One-row table: Outcome / Includes / Done when |
| Stage steps | Table: `#` / Action / Where / Detail / (blank header = ▶ time) |
| Timestamps | Last column `[mm:ss]` in markdown; a ▶ link in HTML (time on hover), a ▶ time label in PDF |
| `set` list | One line: `**lead**: a, b, c`. More than 5 items → compact bullets (`• a<br>• b`) |
| `sequence` list | One line with arrows: `a → b → c`. More than 5 items → numbered (`1. a<br>2. b`) |
| `breakdown` list | Never stays in the cell. Cell shows `**N lead** ↓`; a 2-column table (lead / Detail) follows the host table immediately |
| Emphasis | Bold = one key term per cell; italics = cautions only; backticks = click paths only |
| Key column | First column of non-step tables is bold (CSS) |
| More | `## More · From the video` section, folded (`<details>`) in HTML, expanded in PDF |

## Markdown layout

```text
> **In short:** <summary>

## Objective
<objective table>

## Workflow · Stage N: <name>
*Gives: <gives>*
<steps table>
<promoted breakdown tables, then stage tables>

## Concept · <section name>          (sections, in order)
*Gives: <gives>*                     (omitted when gives is "")
<tables>

## More · From the video             (omitted when more is empty)
<tables>
```

The CLI prepends `![Process flow](assets/process-flow.svg)` when a diagram exists (tutorials with 2+ stages).
