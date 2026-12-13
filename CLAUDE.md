---
mode: LEAN
audience: SELF
classification:
  work_or_personal: PERSONAL
  personal_stakes: "NO"
  classified_at: 2026-05-19
---

# youtube-notes

Downloads YouTube and Google Drive video transcripts and generates detailed summarized notes.

## Tech Stack (locked 2026-05-17 after brainstorm + probe validation)

- **Language:** Python 3.11+
- **Runtime deps:** `youtube-transcript-api` (transcript fetch), `httpx` (Fuel iX HTTP), `mistune` (markdown → HTML rendering with tables plugin), plus rclone (external CLI, installed via Homebrew) for **both** Google Drive ingestion and the Drive mirror. `yt-dlp` is no longer used for Drive (see Architectural Invariants); it remains available for YouTube metadata edge cases.
- **Dev deps:** `ruff` (lint + format, Black-compatible), `pytest`
- **LLM gateway:** [Fuel iX](https://api.fuelix.ai) (OpenAI-compatible). Models: `claude-haiku-4-5-20251001` (default), `claude-sonnet-4-6` (`--sonnet` upgrade), `whisper-1` (Drive audio transcription)
- **Local UI:** FastAPI server at `http://localhost:8080` with single-page HTML wrapper (two tabs: YouTube + Google Drive)
- **Venv:** `.venv/` at repo root. Activate via `source .venv/bin/activate` or use `.venv/bin/python` directly.

## Folder Structure

- `scripts/` — Python modules (main project code)
- `docs/` — Implementation docs, session log, PRD, backlog, architecture, evals, ideas
- `fixtures/` — Synthetic sample inputs for testing (real video URLs/transcripts MUST be excluded — see `.gitignore`)
- `tests/` — Pytest test files, one per module
- `CLAUDE.md` — this file (agent-facing project context)
- `README.md` — human-facing project overview

## Status

**Phases 2-4 complete (latest: 2026-05-18).** FastAPI local UI at `http://localhost:8080` with token/cost/LLM-time tracking and dynamic `max_output_tokens`. Phase 5 (Drive mirror via rclone) shipped 2026-06-21: `scripts/index_writer.py` maintains a flat-named `_drive-staging/` directory + `_index.csv` that auto-converts to a Google Sheet on upload. New CLI commands: `yt-notes sync-drive` and `yt-notes rebuild-index`.

**Performance baseline (2026-05-18):** 38-min video → $0.498, 1m 26s; 97-min video → $1.285, 1m 52s. Cost dominated by first-run cache-write; re-derivation costs ~10%. Output-generation speed (~42 tok/s) is the wall-clock bottleneck.

**Spec-first notes (2026-12-13):** the notes recipe makes one LLM call that returns a JSON notes spec (`docs/notes-spec.md`, `scripts/notes_spec/`); code renders notes.md (`scripts/notes_markdown.py`), notes.html, the process diagram and notes.pdf (`scripts/pdf_export.py`, headless Chrome). Product spellings live in `brands/brands.yaml`; the header shows the YouTube channel avatar (`scripts/avatar.py`).

**Next:** bring-your-own LLM settings and a public release; V2 Cloudflare-hosted companion (see `docs/IDEAS.md`); render `notes.html` for legacy `.md`-only videos so they surface in the Drive Sheet.

## Output Target (resolved 2026-06-21)

Notes land in **both** destinations:

- **Local Obsidian PARA vault** at `~/Documents/SecondBrain/3-Resources/YouTube/<slug>__<video_id>/` — canonical store, integrates with Hammerspoon Cmd+1 frame capture
- **Google Drive mirror** at `gdrive-personal:youtube-notes/` — flat-named copies for device-independent access; `_index.csv` auto-converts to a Google Sheet. Sync via `yt-notes sync-drive`.

See `docs/DRIVE-SYNC.md` for setup and operational details.

## Architectural Invariants

These are load-bearing principles — one-way doors that the project explicitly chooses not to cross. Distinct from Conventions: invariants are about *what the system fundamentally is*; conventions are about *how the team agrees to work*.

- **Shared per-video folder convention** — pipeline and Hammerspoon Cmd+1 capture share one `*__<video_id>/` folder per video. The pipeline writes `notes.md` / `notes.html` / `transcript.md`; Hammerspoon writes `screenshots.md` into the same folder. Never split these into separate trees.
- **rclone, not yt-dlp, for Drive ingestion** — yt-dlp requests Drive's *video playback* endpoint, which corporate Workspace DLP policy blocks with HTTP 403. rclone uses the ordinary `files.get?alt=media` download API, which the same policy permits (verified 2026-08-10 on a file yt-dlp had just 403'd). Do not reintroduce cookie-based Drive fetching, and do not conclude from a 403 that Drive is unreadable — check which endpoint is being called.
- **Drive is a mirror, not the source of truth** — local files are canonical. `_drive-staging/` is rebuilt from local on every `sync-drive` invocation; Drive contents can be wiped and reconstructed without data loss.
- **Prompt caching is an invariant** (already implied in Conventions) — every Fuel iX call sends the transcript with `cache_control: ephemeral`.

## Conventions

- **Brainstorm-first** — decisions captured to a plan file BEFORE design or code (per user's standing protocol). Brainstorm output for this project: `~/.claude/plans/youtube-notes-design.md` (56 decisions across 9 batches).
- **TDD by default** — write a failing test first for any behavior change. Tests live in `tests/`, mirror `scripts/` structure.
- **Lint + format:** `ruff check .` before commit; `ruff format .` for formatting (Black-compatible).
- **Cost-anchored design** — for any feature that calls an LLM, compute baseline cost-per-video before locking; recompute on model upgrades. Anchored baseline: ~$0.025-0.033 per 1hr video (Haiku notes); ~$0.39 per Drive video (Whisper dominates).
- **Recipes-as-data**: derivations live in `recipes/*.md` files. A new recipe file gives free-form markdown through the generic runner. The `notes` recipe is special-cased: its prompt returns the JSON notes spec and code renders every output (`scripts/notes_spec/`).
- **Prompt caching is an invariant** (not an optimization). Every Fuel iX call sends the transcript with `cache_control: ephemeral` so multi-recipe and re-derivation runs pay ~10% per subsequent call.
- **Commit messages:** imperative mood, scoped (`<module>: <change>`). Reference test coverage when adding behavior.
- **Branch workflow:** feature branches off `main`, PR and merge.
- **Remotes (2026-12-13):** The GitHub account was renamed from mkcd36 to makships the same day; old URLs redirect. `origin` is the public repo `makships/youtube-notes`, started from one clean snapshot commit. `legacy` is the private, archived `makships/youtube-notes-archive`, which holds the full pre-public history and PRs 1-26. Commits use the GitHub no-reply email; never add a personal email, name or real video ID to tracked files.
- **Never commit:** `.env`, OAuth tokens, API keys, real video URLs/transcripts, Google service-account JSON, contents of `probe-outputs/` (gitignored).

## Security Rules

- **No hardcoded secrets** — credentials read from environment or credential stores at runtime.
- **Fuel iX API keys** — read from env (`FUELIX_API_KEY`), never committed. The global secret-guard hook (`~/.claude/hooks/fuelix-secret-guard.sh`) intercepts commits made through Claude Code's own Bash tool, but a raw terminal `git commit` bypasses it (it's a PreToolUse hook, not a real git hook). [`scripts/hooks/pre-commit-fuelix-secret-guard.sh`](scripts/hooks/pre-commit-fuelix-secret-guard.sh) closes that gap — a real `.git/hooks/pre-commit` that scans `git diff --cached` directly. **One-time install per clone:** `./scripts/hooks/install-hooks.sh`.
- **Google OAuth** — token files live outside the repo and are gitignored; client secrets read from env.
- **No real user data in version control** — fixtures must be synthetic (test transcripts hand-written, not pulled from real videos).

## Proactive Improvement Recommendations

This is a **load-bearing expectation** in this project, not a nice-to-have. A weak idea raised and dismissed is fine; a strong idea unraised is the failure mode.

**When to recommend (run a scan at every one):** session start; when auditing/reviewing plans or research; after completing an implementation unit; when a user decision opens a door; during research synthesis; at session wrap-up.

**Scan dimensions:**
1. Alternative or adjacent data sources — YouTube transcript fallback APIs, podcast/audio transcript sources, document ingestion (PDFs, articles), video metadata enrichment services, knowledge base integrations
2. Tools / libraries that would simplify or strengthen the build
3. MCP servers or connectors worth plugging in
4. Adjacent techniques from existing research not yet pulled in
5. Better alternatives to current dependencies

**How to capture:** every idea (raised/accepted/rejected/deferred) goes in `docs/IDEAS.md` with a scope-creep risk score (Low/Medium/High) and a plan-integration target. Lifecycle: 🔵 Proposed → 🟡 Under review → 🟢 Accepted → ✅ Implemented (or 🔴 Rejected / ⏸️ Deferred); never skip Accepted — that is the user decision gate.

**Format when surfacing:** one sentence each on what / why / feasibility / scope-creep risk. Surface, log, move on.

## Session Continuity

This project uses the global `session-log` skill. At commit / PR / session-end, it:
1. Runs a PR scope check (is this branch still one logical unit?)
2. Appends to `docs/SESSION-LOG.md`
3. Syncs this CLAUDE.md with current state
4. Captures durable learnings to Claude memory

Trigger phrases: "commit this," "wrap up," "log this session," "retro."

## Status pointers

- **Project brief (story arc):** [`docs/PROJECT-BRIEF.md`](docs/PROJECT-BRIEF.md)
- **Architecture:** [`docs/architecture.md`](docs/architecture.md)
- **Drive sync setup + ops:** [`docs/DRIVE-SYNC.md`](docs/DRIVE-SYNC.md)
- **Query cookbook (FAQ):** [`docs/FAQ.md`](docs/FAQ.md)
- **Skills inventory (global):** `~/.claude/SKILLS-INVENTORY.md`
- **Roadmap + decisions:** [`docs/PRD.md`](docs/PRD.md)
- **Backlog:** [`docs/BACKLOG.md`](docs/BACKLOG.md) — open at the start of every session.
- **Evaluation discipline:** [`docs/EVALS.md`](docs/EVALS.md) — pre-seeded with four-lane skeleton; open before declaring "done."
- **Ideas log:** [`docs/IDEAS.md`](docs/IDEAS.md) — pre-seeded with the four brainstorm focus-area buckets.
- **Session history:** [`docs/SESSION-LOG.md`](docs/SESSION-LOG.md)
- **High-level snapshot:** [`README.md`](README.md) `## Status` section.
