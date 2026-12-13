# youtube-notes — Project Narrative

> The story of why this project exists, how it evolved, what it looks like today, and where it's going.
>
> Maintained by `session-log` — re-read when onboarding a colleague, presenting to a stakeholder, or recovering context after time away.

---

## Why this was needed

1. **Long-form video is a knowledge black hole** — hours of high-signal content (talks, podcasts, deep-dives) get consumed once and lost. No queryable record of the substance.
2. **YouTube's auto-captions are non-knowledge** — they're transient UI text, not a corpus. Not searchable across videos, not summarized, not portable.
3. **Google Drive video recordings have no second life** — Meet recordings, internal talks, demo videos sit in Drive folders and never become reference material.
4. **Manual note-taking doesn't scale** — watching at 1x with notes is slow; watching at 2x without is high-coverage but high-amnesia.
5. **The existing knowledge stack already has a destination** — either the Obsidian PARA vault (if the Second Brain path wins) or a standalone library. Either way, what's missing is the *pipeline*, not the *destination*.

## Evolution — From X to Y

### Phase 0 — Scaffold (2026-05-17 ✅)
Project tree, CLAUDE.md with Architectural Invariants placeholder, docs/ scaffolded, smoke tests passing, portfolio dashboard entry. The deliberate choice: scaffold with EVALS.md and IDEAS.md pre-seeded so the brainstorm has a real home for decisions and deferred ideas.

### Phase 1 — Brainstorm + probe validation (2026-05-17 ✅)
Brainstorm-first protocol per standing instruction. 56 decisions locked across 9 batches in `~/.claude/plans/youtube-notes-design.md`. The brainstorm explicitly resisted committing to a tech stack or output destination until empirical probe validation. The probe pipeline (`scripts/probe_pipeline.py`) demonstrated editorial HTML output (Fraunces + Lora + chip + subtitle + intro + bullet pattern) on a real 100-min finance video. Caching invariant validated empirically — Fuel iX's OpenAI-compatible endpoint honors `cache_control: ephemeral`. G2 design-lock review on the implementation plan applied 29 auto-fixes + resolved 4 user-judgment decisions.

### Phase 2 — Module-ize + CLI (2026-05-17 → 2026-05-18 ✅)
All 18 units shipped across 2 sessions. TDD per unit throughout. 229 tests passing. Foundation layer (fuelix, filenames, cost, state, tagging) + ingestion layer (sources, transcript, frontmatter_index) + recipe layer (loader, runner, `recipes/notes.md`) + renderer layer (template, post_process) + CLI (`yt-notes` with 6 commands). G5 review on Units 1-9 applied 29 auto-fixes; Units 10-18 TDD'd without G5 (deferred — see BACKLOG).

### Phase 3 — Drive ingestion (not started)
`DriveFileSource` + Whisper transcription. Trigger: Phase 2 ships ✅.

### Phase 4 — Local FastAPI UI (not started)
`http://localhost:8080` with YouTube + Drive tabs + progress panel. Trigger: Phase 2 ships ✅.

## What it looks like today

Full YouTube pipeline: `yt-notes video <url>` fetches transcript, calls Fuel iX, enforces tags, writes `.md` + `.html` output. Batch + playlist + retag + rederive + status commands all functional.

```
~/My Projects/youtube-notes/
├── scripts/
│   ├── cli.py             ← yt-notes Typer app (6 commands)
│   ├── fuelix.py          ← Fuel iX client (cache_control + retry)
│   ├── filenames.py       ← slug, video-id, date reformat, templates
│   ├── cost.py            ← compute_cost + project_cost + check_cap
│   ├── state.py           ← per-video state files; reconcile_interrupted
│   ├── tagging.py         ← L1 taxonomy enforce + L2 normalize + channel
│   ├── transcript.py      ← youtube-transcript-api + yt-dlp VTT fallback
│   ├── frontmatter_index.py ← walks output dirs; filters
│   ├── sources/
│   │   ├── __init__.py    ← Source Protocol + VideoRef + TranscriptSegment
│   │   └── youtube.py     ← YouTubeUrlSource + YouTubePlaylistUrlSource
│   ├── recipes/
│   │   ├── loader.py      ← Recipe dataclass; load_recipe; prompt_version hash
│   │   └── runner.py      ← run_recipe; transcript_to_text; RecipeResult
│   ├── renderer/
│   │   ├── template.py    ← HTML_TEMPLATE (Fraunces/Lora/Inter Tight); build_toc_html
│   │   └── post_process.py ← timestamps, callouts, mermaid, section structure
│   ├── probe_pipeline.py  ← One-off probe (kept for CSS/template iteration)
│   └── probe_d11_cache.py ← Cache validation spike (kept for re-running)
├── recipes/
│   ├── notes.md           ← Production recipe (Haiku default, Sonnet upgrade)
│   └── _taxonomy.md       ← finance / ai / study / programming / business
├── tests/                  ← 229 tests, 2 skipped
└── docs/                   ← PRD, BACKLOG, EVALS, IDEAS, FAQ, this brief
```

Outputs land in two places (split by D6):
- `~/Documents/SecondBrain/Resources/YouTube/` — Obsidian PARA queryable summary notes
- `~/Documents/youtube-notes/` — transcripts + workproducts (decks via Gamma, study plans, flashcards future)

## Architectural decisions — What we built and why

1. **Recipes-as-data, not code branches** (D10). Each derivation lives in `recipes/*.md` with prompt + frontmatter. Adding a new derivation = drop in a file. Future-proof against the inevitable "I want flashcards too."
2. **Deterministic Python renderer, not LLM-emitted HTML** (D45). After 3 agent iterations skipped structural CSS requirements, switched to Python pipeline with mistune + regex post-processing. Visual template is code; LLM only produces structured markdown.
3. **Output split by artifact nature** (D6 revised). Obsidian PARA gets queryable knowledge (summary notes only); standalone library gets source + workproducts. Cross-references via frontmatter, NO symlinks (drift-prone).
4. **Prompt caching as invariant** (D11). Every Fuel iX call sends transcript with `cache_control: ephemeral`. Validated empirically — Fuel iX OpenAI-compatible endpoint honors it. ~10% cost on re-derivations.
5. **Eager Source enumeration** (D27, refined by adversarial G2). `Source.enumerate() → list[VideoRef]` (not Iterator). Required for resume + parallel fan-out to write progress state before workers start.
6. **Programmatic post-processing for LLM constraints** (D21). Tagging doesn't trust LLM self-policing — `enforce()` validates L1 against taxonomy, normalizes L2, caps tag count. LLM compliance is checked, not assumed.
7. **Two cost functions: project + compute** (G2-derived). `project_cost(prompt_chars, model, max_output_tokens)` errs HIGH so caps halt BEFORE the LLM call; `compute_cost(usage, model)` is post-call truth.

## Reusable skills we've built

| Skill | Where it lives | Generalizable to |
|---|---|---|
| Editorial HTML render (Fraunces + Lora, chip+subtitle+intro+bullets) | Locked in `visual-docs` skill as "Recipe: Project Brief (Editorial)" | Any PROJECT-BRIEF.md rendering across all projects |
| Deterministic LLM-to-markdown-to-HTML pipeline | `scripts/probe_pipeline.py` pattern | Any project where the LLM produces structured markdown and the visual layer needs guarantees |

## Planned outcomes — High-level objectives

1. **Every YouTube video I care about leaves a structured note behind** — no more "I watched something good but can't remember what."
2. **Playlists become libraries** — pointing the tool at a playlist URL yields a folder/tag of notes I can browse, search, cross-reference.
3. **Google Drive videos are first-class** — internal recordings get the same treatment.
4. **Cost-per-hour-of-video is known and bounded** — `--cost-cap` is a configured parameter, not a discovered surprise.
5. **Output integrates with my existing knowledge surface** — Obsidian PARA for queryable knowledge; standalone library for workproducts.
6. **Editorial-grade visual presentation** — notes are readable, scannable, and click-to-source — a step up from raw transcripts.

## Reusable skills we've built

(nothing extracted yet — populated when a pattern from this project proves generalizable)

## Planned outcomes — High-level objectives

These are **epic-level goals** — what success looks like at the level of "the thing this project achieves." Distinct from BACKLOG entries, which are story-level work items.

Provisional outcomes (locked in brainstorm exit):

1. **Every YouTube video I care about leaves a structured note behind** — no more "I watched something good but can't remember what." Notes are detailed enough to re-derive the argument without re-watching.
2. **Playlists become libraries** — pointing the tool at a playlist URL yields a folder/tag of notes I can browse, search, and cross-reference.
3. **Google Drive videos are first-class** — internal recordings get the same treatment, with the same output structure, so notes don't fork by source.
4. **Cost-per-hour-of-video is known and bounded** — I can run this on a 30-hour playlist without surprise bills. The cost ceiling is a configured parameter, not a discovered one.
5. **Output integrates with my existing knowledge surface** — whatever destination wins the brainstorm, the notes are a citizen of that surface (linked, tagged, searchable) rather than a parallel silo.

## What's hard to measure — Honesty section

- **Note quality is subjective.** Lane 1 evals (LLM-as-judge + faithfulness spot-check + golden corpus) approximate it; they don't measure it.
- **"Did I retain the content better?" is unmeasured.** The premise that summarized notes improve retention is plausible, not proved. I'm not going to set up a memory test on myself — accepting this as plausibly valuable.
- **Cost-quality trade-offs are case-dependent.** A 20-min tutorial and a 3hr podcast probably warrant different model tiers; finding the right policy is itself an experiment.

---

## How to keep this doc fresh

This narrative is maintained by the global `session-log` skill. On every session wrap:

1. The skill audits whether this session changed any of the phases, evolution arc, architectural decisions, or planned outcomes
2. If yes, the relevant section is updated in the same commit as the SESSION-LOG entry
3. If no, the doc is left alone — staleness is preferable to busy-work edits
