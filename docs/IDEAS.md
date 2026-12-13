# Ideas Log

Captured ideas surfaced during sessions — accepted, rejected, deferred. Maintained by the global `proactive-recommendations` skill. Lifecycle states ensure nothing surfaces twice and nothing vanishes.

**Lifecycle states:**
- 🟢 **Open** — surfaced, not yet decided
- ✅ **Accepted** — decided to do; moves to `BACKLOG.md` or directly into work
- ❌ **Rejected** — decided against, with reason
- 🕒 **Deferred** — interesting but not now; trigger condition for re-surfacing noted
- ⚙️ **In flight** — work has started

---

## ✅ Brainstorm-locked (2026-05-17)

All four original focus areas resolved. See `docs/PRD.md` decisions section or `~/.claude/plans/youtube-notes-design.md` for full 56-decision log.

- ✅ Transcript acquisition: youtube-transcript-api + yt-dlp fallback + Drive MCP + Whisper
- ✅ Summarization: Haiku 4.5 default, Sonnet via `--sonnet`, single-pass for ≤15K tokens, prompt caching as invariant
- ✅ Output: standalone library for transcripts + workproducts; Obsidian PARA for summary notes; cross-ref via frontmatter (no symlinks)
- ✅ Orchestration: CLI engine + thin FastAPI local UI (`localhost:8080`). Phase 2: Chrome extension. Phase 3: YouTube account OAuth.

## 🕒 Deferred (with re-open triggers)

- **Whisper fallback for YouTube videos without captions** — *Trigger: caption-miss rate >5% on first 50 videos*
- **n8n scheduled Drive folder watcher** — *Trigger: first "run nightly against my subscriptions" use case*
- **Chrome extension** — *Phase 2, after CLI + FastAPI stable*
- **YouTube account API (subscriptions / watch history)** — *Phase 3 (requires OAuth project setup)*
- **Multi-language transcripts** — *Trigger: non-English content surfaces in actual playlists; `--lang` flag wired but tested only against English in v1*
- **Speaker diarization** (multi-speaker podcasts/interviews) — *Trigger: podcast content becomes a primary use case*
- **Backfill workflow** (`yt-notes batch <urls.txt>`) — *Trigger: user has accumulated a queue of URLs to ingest*
- **Drive folder batch processing** (discovery + filter UX) — *Trigger: v1 Drive-single-file path shipped + user has a folder worth processing*

## 🕒 Cross-pollination with adjacent projects

- **Re-engage `second-brain-pipeline`** — youtube-notes' Obsidian output is exactly the kind of source it ingests. *Trigger: Phase 2 ships with Obsidian path stable*
- **Granola schema alignment** — `granola-to-obsidian` writes meeting notes to Obsidian. Aligning frontmatter conventions enables cross-source dedup downstream. *Already designed in: `source: youtube` discriminator + namespace-clean fields*
- **Fuel iX cross-project cost ledger** (`~/.fuelix-spend.jsonl`) — track spend across all projects using Fuel iX. *Standalone refactor; benefits `youtube-notes` + `financial-daily-brief`. ~2hrs effort.*

## ❌ Rejected (with reason)

- **Deck recipe (D43 dropped)** — user has Gamma subscription; markdown → Gamma deck is one paste. Building a deck recipe was redundant.
- **Chart.js for fabricated charts** — LLM cannot see video frames; reproducing speaker's charts would be hallucination. Tables + mermaid cover 95% of cases; defer multi-modal frame extraction to Phase 2+.
- **Errata / sponsor-disclosure / author-context surfacing** — user explicitly didn't want these from the description. Only links extraction kept.
- **TTS for audio summaries** — adds cost + complexity not in stated use cases.
- **Citation graph across notes** — premature; frontmatter `references_mentioned` captures the data, graph view can be built later when ≥30 notes exist.

## 🟢 Open / new ideas

- ✅ **Goal-backward process-flow diagram in every note** *(logged and implemented 2026-12-13, scope-creep: Low)*
  - **What:** one Haiku call extracts a JSON spec (goal, ordered stages, action cards with app click path and timestamp) using `recipes/_diagram-rules.md`; `scripts/diagram/` draws it as SVG with line icons. Embedded at the top of `notes.html` and `notes.md`; `--no-diagram` skips it; a failure never blocks the notes.
  - **Why:** notes follow the video's timeline; the diagram shows what you are trying to do, in what order, and where in the app.
  - **Rejected alternative:** an image model (Nano Banana 2) drawing the diagram. Blind runs on the Deepvue demo invented click paths, misspelled names and reordered stages; Python drawing keeps the extracted text exact. Cost ~$0.009 per 93-min video on Haiku 5.5 vs ~$0.16 on Sonnet 5.5.

- ✅ **Restructure notes goal-backward to match the diagram** *(logged and implemented 2026-12-13, scope-creep: Medium)*
  - **What:** notes open with `## End Goal` (what you end up with, why, how you know, path), then `## TLDR`, then one `## Workflow · Stage N:` per stage (hand-off to the next stage, steps as action — click path — tip [mm:ss]), then supporting Concept sections. Timestamps are citations, not the outline. The diagram runs first and its stage list goes to the notes call as an uncached block after the cached transcript, so diagram and notes share stage names and order.
  - **Before/after (Deepvue, 93 min):** before, 9 timeline concepts and 0 workflows; after, 6 stages matching the diagram plus 2 supporting concepts.

- ✅ **Spec-first, table-first notes** *(logged and implemented 2026-12-13, scope-creep: Medium)*
  - **What:** one LLM call returns a JSON notes spec (`docs/notes-spec.md`); code renders notes.md, notes.html and the diagram from it. Replaces the separate diagram call and `recipes/_diagram-rules.md`.
  - **Why:** formatting rules (sets on one line, sequences with arrows, breakdowns promoted to tables, ▶ timestamps) live in code, so every note looks the same and the diagram can never disagree with the notes.
  - **Hardening from the first live run:** rows with a wrong cell count are repaired, not rejected; the retry tells the model what failed.

- ✅ **PDF export of every note** *(logged and implemented 2026-12-13, scope-creep: Low)* — headless Chrome prints notes.html (`?print=1`) to notes.pdf; mirrored to Drive and linked from the Sheet. `--no-pdf` skips it.

- ✅ **Channel avatar in the notes header** *(logged and implemented 2026-12-13, scope-creep: Low)* — yt-dlp reads the channel's `avatar_uncropped` thumbnail; cached in `~/.cache/youtube-notes/avatars/`, embedded as a data URI. Chosen over a hand-kept logo registry.

- ✅ **Brand spelling registry** *(logged and implemented 2026-12-13, scope-creep: Low)* — `brands/brands.yaml` fixes product spellings (Deepvue) in notes of videos that mention the brand. Spelling only; no logos.

- 🟢 **Bring-your-own LLM for a public release** *(logged 2026-12-13, scope-creep: Low)*
  - **What:** read the gateway URL and key from `LLM_BASE_URL` / `LLM_API_KEY` (Fuel iX stays the default), let model classes resolve from env vars without `~/.claude/bin/model_registry.py`, and document it in the README.
  - **Why:** the repo is meant to be public; today it only runs against Fuel iX with the owner's local registry.
  - **Plan-integration target:** `scripts/fuelix.py`, `scripts/models.py`, `README.md`.

- 🟢 **Preflight the Fuel iX auth check before starting a job** *(logged 2026-08-10, scope-creep: Low)*
  - **What:** hit `/v1/models` (or equivalent cheap call) at job start and fail in under a second if the key is dead, instead of discovering it after the upload/transcode.
  - **Why:** on 2026-08-10 an expired key was reported by the SessionStart hook *and* still burned a full 25-minute Whisper upload before surfacing as `HTTP 401 keymanagement.service.consumer_key_expired`. The signal existed; the pipeline didn't consult it.
  - **Feasibility:** trivial — `fuelix.py` already has the client; one guarded call in the job entrypoint. Cost is ~0.
  - **Scope-creep risk:** Low. Self-contained, no new dependency, no schema change.
  - **Plan-integration target:** `scripts/server.py::_run_job_inner` + `scripts/cli.py::_process_video`, alongside the parked Whisper-cost metering work (both touch the same call sites).

- 🟢 **V2: Cloudflare-hosted "ephemeral notes" companion** *(logged 2026-06-21, scope-creep: High but well-bounded)*
  - **What:** Build a parallel hosted version (Workers + Pages + Cloudflare Workflows) that accepts a YouTube URL from any device, generates notes/transcript, and writes them to Google Drive. V1 (current local-only setup with Obsidian + Hammerspoon + frames) stays untouched.
  - **Why:** Removes the "I have to be at my Mac to capture notes" constraint. Use case: watching something on phone/iPad — paste URL into a hosted UI, notes land in Drive, view later anywhere.
  - **What V2 drops:** Hammerspoon Cmd+1 frame capture, Obsidian PARA write, Drive audio ingestion (needs ffmpeg binary — Workers can't run it), `yt-dlp` fallback for caption-less videos.
  - **What V2 needs:** Python Worker or TS Worker rewrite; Cloudflare Workflows for the 1-3 min LLM job (exceeds single-request budget); Google Drive OAuth (single-user, refresh token in Workers Secret); Workers KV for live job status; recipes/taxonomy/HTML template stay shared with V1.
  - **Feasibility risks worth spiking (½ day each):** (1) Does `youtube-transcript-api` vendor cleanly into a Python Worker? (2) Workflows ergonomics for a 90-second-to-3-minute job. (3) Drive folder + upload flow under single-user OAuth.
  - **Effort:** ~1-2 weeks if Python Workers path holds, ~2-3 weeks if forced to TS port.
  - **Decision needed before promoting to ✅:** the two spikes above must pass.

---

## Adjacent project ideas (cross-pollination)

Surfaced as proactive recommendations during scaffold:

- 🕒 **Re-engage `second-brain-pipeline`** — if Obsidian path wins, this project's output is exactly the kind of source the paused second-brain-pipeline ingests. Re-evaluate that pipeline's "paused" status once youtube-notes Phase 2 is live. *Trigger: Phase 2 ships with Obsidian as the chosen destination.*
- 🕒 **Granola integration** — the `granola-to-obsidian` project handles meeting notes; YouTube notes are spiritually similar. If both write to Obsidian, consider a shared frontmatter schema so cross-source dedup works. *Trigger: output-format decision lands in brainstorm.*

---

## Process notes

- Ideas added here at any time during work — fast-track to BACKLOG only when they have a clear "do this next" disposition.
- Reject explicitly when you reject — silence becomes pollution.
- For deferred ideas, write the trigger condition that would make them relevant again.
