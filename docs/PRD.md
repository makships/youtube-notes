# youtube-notes — PRD & Roadmap

**Single source of truth for what's shipped, what's planned, and the design decisions made along the way.**

This doc is updated by the global `session-log` skill at session-end. New decisions land here, not just in `SESSION-LOG.md`.

---

## Problem

I consume a lot of long-form content on YouTube (tutorials, talks, podcasts, technical deep-dives) and increasingly through Google Meet recordings stored on Google Drive. Retaining the *substance* of that content — the arguments, the worked examples, the references — currently requires either:

1. Watching at 1x with manual note-taking (slow, low coverage)
2. Watching at 2x with no notes (high coverage, near-zero retention)
3. Relying on YouTube's auto-captions in real-time (not searchable, not summarized, lost to the player)

A second-source-of-knowledge gap exists: the things I've watched aren't queryable later. This project closes that gap by pulling the raw transcript, summarizing it into structured notes I can scan, and storing it where my other knowledge already lives.

The **output destination** is now resolved: notes land in BOTH the local Obsidian PARA vault (canonical) AND a Google Drive mirror via rclone (`gdrive-personal:youtube-notes/`). Resolved 2026-06-21.

---

## Decisions (locked 2026-05-17 — brainstorm + probe validation)

Full decision log lives in `~/.claude/plans/youtube-notes-design.md` (56 decisions across 9 batches). Critical decisions, summarized:

### Ingestion + transcripts
- **D1 — YouTube transcripts:** `youtube-transcript-api` Python lib (primary); `yt-dlp` CLI (fallback for missing captions / region-locked); no Whisper fallback in v1 (defer until coverage data justifies)
- **D2 — Drive videos:** Drive MCP `download_file_content` → `ffmpeg` audio extract → Fuel iX `whisper-1` → cleanup temp
- **D38 — Source abstraction:** `Source` Protocol producing `VideoRef`. v1 subclasses: `YouTubeUrlSource`, `YouTubePlaylistUrlSource`, `DriveFileSource`, `DriveFolderSource`, `BatchFileSource`. v2/v3: `YouTubeAccountPlaylistSource`, `YouTubeSubscriptionsSource` (OAuth-based)

### Summarization
- **D3 — Models:** `claude-haiku-4-5-20251001` default; `claude-sonnet-4-6` via `--sonnet` opt-in. Date-pinned for stability.
- **D4 — Chunking:** Single-pass for ≤15K transcript tokens; map-reduce for longer (per-chunk extract → final synthesis). Probe at V12 confirmed single-pass works for 24K-token transcript with logical-flow output (5,453 output tokens, no truncation).
- **D5 — Cost ceiling:** $0.50 per-video soft warn; $5 per-batch hard halt (configurable; runaway guard, not budget)
- **D11 — Prompt caching:** INVARIANT (not optimization). Every Fuel iX call sends transcript with `cache_control: ephemeral`.

### Output structure
- **D6 — Destination split (revised in Batch 2):** standalone library `~/Documents/youtube-notes/` holds transcripts + workproducts (decks via Gamma, study plans, flashcards future); Obsidian PARA `~/Documents/SecondBrain/Resources/YouTube/` holds queryable summary notes. Cross-reference via frontmatter (NO symlinks).
- **D8 — Naming:** `{published-date}-{video-id}-{slug}.md`; dedup by `video_id` (stable across title/channel edits)
- **D28 — Frontmatter:** `source: youtube` discriminator + `topic` (L1) + `tags` (L2 free-form + channel handle auto-added) + pipeline metadata (model, transcript path, derived artifact paths)
- **D45 — HTML companion:** rendered from markdown via `mistune` (NOT a separate LLM call). Editorial style — see `scripts/probe_pipeline.py` for canonical implementation.

### Architecture
- **D10 — Recipes-as-data:** derivations live in `recipes/*.md`. Adding a derivation = drop in a file.
- **D14 — Skill delegation:** non-markdown outputs delegate to existing skills. Deck generation = Gamma (user's existing tool), NOT a built-in recipe (D43 removed).
- **D39 — UI:** CLI engine (`yt-notes` with `video` / `playlist` / `batch` / `retag` / `rederive` / `status` / `drive` / `drive-folder` / `serve` / `sync-drive` / `rebuild-index` subcommands) + thin FastAPI local web UI at `localhost:8080`. Phase 2: Chrome extension hits the local server. Phase 3: YouTube account API via OAuth as a new Source.
- **D40 — Lint:** `ruff` (replaces flake8/pyflakes/isort/pylint). `ruff format` for Black-compatible formatting.

### Auto-tagging (D17–D25)
- **Two-level structural frontmatter:** `topic` (singular L1, taxonomy-bound) + `tags` (multi L2, free-form normalized)
- **L1 taxonomy** in `recipes/_taxonomy.md`: `[trading, finance, ai, study, programming, business]` (seed)
- **Tags emitted by summary recipe** (no separate classifier call) — zero marginal LLM cost. L2 cap raised from 3 to 5 LLM-emitted tags + 1 auto-channel = 6 max total. Tags follow a 5-dimension rubric (tool / module / technique / subject / format) — see `recipes/notes.md` for the prompt definition and `scripts/tagging.py` for the enforcement circuit-breaker.
- **Post-process guardrails:** unknown L1 → `uncategorized`; L2 normalized (lowercase, kebab-case, deduped); channel handle auto-added
- **`yt-notes retag` command** for taxonomy evolution

### Notes recipe content shape (D42, D48-D49, post-probe iteration)
- Renamed `summary` → `notes` (D42 reframe). Deliverable is *detailed structured notes*, not compression.
- No hard word cap. Length scales to content density. Sanity warning at <200 or >8000 words.
- Section structure: 5-7 LOGICAL concept groupings (NOT chapters). No filler intro/outro sections.
- Bullet/table-first content. Prose only in TL;DR + section-level intro paragraphs + `> Why it matters:` callouts.
- Workflow extraction emits 3 artifacts: numbered list + mermaid block + `> Lucid AI brief:` paste-ready text (D55)
- Visual elements: tables for entity comparisons; mermaid for branching workflows; NEVER fabricate charts the LLM cannot see
- Description-derived "Additional Links" section (separate from speaker-cited "References Mentioned") — discriminator preserved (D58)

### Editorial HTML style (probe-validated)
- Warm cream page bg (`#FBF8F4`), Fraunces serif headings, Lora body, Inter Tight UI labels, JetBrains Mono for timestamps/URLs
- Section pattern: chip + eyebrow + H2 + italic subtitle + lede paragraph + bullets + callouts
- Cards used selectively (workflow blocks; reference items in grid); sections themselves stay flat
- Sticky left TOC with scrollspy + active highlight
- Clickable timestamps wrap `[mm:ss]` and `[mm:ss–mm:ss]` patterns into `&t=Xs` YouTube anchors

---

## Roadmap

**Phase 0 — Scaffold (2026-05-17 ✅)** — directory tree, CLAUDE.md, docs/, smoke tests passing, portfolio entry.

**Phase 1 — Brainstorm + probe validation (2026-05-17 ✅)** — 56 decisions locked; V2/V5/V12/V13 validated via `scripts/probe_pipeline.py` against a real 100-min Wyckoff video. Pipeline produces clickable-timestamp editorial notes with chips, subtitles, intro paragraphs, callouts, tables, and mermaid. Cost: ~$0.06 per video.

**Phase 2 — Module-ize + CLI** ✅ 2026-05-18 — refactor probe into proper modules:
- `scripts/sources/` — Source Protocol implementations
- `scripts/recipes/` — recipe loader + post-process
- `scripts/renderer/` — markdown → HTML
- `scripts/cli.py` — `yt-notes` entry with subcommands
- `tests/` — unit tests per module
- `recipes/notes.md` — locked recipe file (extracted from probe)
- `recipes/_taxonomy.md` — locked taxonomy (already created)

**Phase 3 — Drive ingestion + playlist + parallel workers** ✅ 2026-05-21 — `DriveFileSource`, `DriveFolderSource` working end-to-end via yt-dlp (moved to rclone 2026-08-10, after Workspace policy blocked yt-dlp's playback endpoint); `yt-notes playlist <url>` with bounded thread-pool workers and resumable progress.

**Phase 4 — Local FastAPI UI** ✅ 2026-05-18 — `localhost:8080` web wrapper with YouTube/Drive tabs + recipe checkboxes + progress panel.

**Phase 5 — Drive mirror** ✅ 2026-06-21 — Google Drive sync via rclone. New module `scripts/index_writer.py` materializes a flat-named `_drive-staging/` directory with hard links to canonical `notes.html` + `transcript.md` files, plus a `_index.csv` (9 columns) that auto-converts to a native Google Sheet via `rclone sync ... --drive-import-formats csv --drive-export-formats csv`. New CLI: `yt-notes sync-drive [--dry-run] [--remote gdrive-personal:youtube-notes]`, `yt-notes rebuild-index [--state-root _state]`. Default remote is `gdrive-personal:` (separate from the work `gdrive:` remote to avoid accidental cross-account uploads). See `docs/DRIVE-SYNC.md`.

**Phase 6+ — Deferred / triggered** — see BACKLOG.md for explicit re-open triggers (Chrome extension, YouTube account API, channel-follow, Whisper-for-YouTube fallback, etc.).

---

## Validation gate results (2026-05-17)

| V | What it validated | Status |
|---|---|---|
| V2 | youtube-transcript-api end-to-end | ✅ 2,798 segments fetched in ~2s |
| V5 | Fuel iX Haiku summarization + post-process | ✅ Single call, 5,513 output tokens, $0.06 |
| V12 | Notes quality on real transcript (qualitative) | ✅ 8 concept groupings, 96 clickable timestamps, faithful Wyckoff content |
| V13 | HTML renderer | ✅ 51KB editorial HTML, mistune renders tables, regex wraps timestamps |
| V1, V3, V4, V6, V7, V8, V9, V10, V11 | (Fuel iX key, ffmpeg, yt-dlp fallback, Drive MCP, Whisper, recipe shape, frontmatter alignment, cost cap, playlist parallelism) | Deferred to Phase 2 (build → test integrated, not standalone) |

V12 surfaced empirical findings folded back into the design:
- Single-pass with 8K max_tokens works for logical-flow output (no map-reduce needed for typical content)
- Section consolidation prompt → LLM produces 5-9 concepts (within target 5-7 ± 2)
- LLM emits timestamps as RANGES `[mm:ss–mm:ss]` — regex updated to handle both formats
- LLM tends to wrap entire response in ```fences — defensive strip added
