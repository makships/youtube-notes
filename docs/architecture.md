# youtube-notes — Architecture

System-level architecture: data flow, components, invariants, and threat model. Updated only when the architecture *materially* changes — not on every code change.

For prose-form storytelling about why the architecture is this way, see [`PROJECT-BRIEF.md`](PROJECT-BRIEF.md). For agent-facing summary, see [`../CLAUDE.md`](../CLAUDE.md) §"Architectural Invariants".

---

## Status

**Locked 2026-05-17 after brainstorm + probe validation.** 56 decisions in `~/.claude/plans/youtube-notes-design.md`. Build plan in `~/.claude/plans/youtube-notes-implementation.md`. Phases 2-4 complete (all 18 units shipped). Phase 5 — Drive mirror via rclone — shipped 2026-06-21 (`scripts/index_writer.py`, `yt-notes sync-drive`, `yt-notes rebuild-index`, `_drive-staging/` flat-name layout, `_index.csv` → Google Sheet auto-conversion).

---

## Data flow (locked)

```
            ┌──────────────────────────────────┐
            │  Inputs (Source Protocol)         │
            │  • YouTubeUrlSource                │
            │  • YouTubePlaylistUrlSource        │
            │  • BatchFileSource (newline URLs)  │
            │  • DriveFileSource (Phase 3)       │
            │  • DriveFolderSource (Phase 3)     │
            └────────────────┬─────────────────┘
                             │  enumerate() -> list[VideoRef]
                             ▼
                  ┌─────────────────────┐
                  │ scripts/transcript.py │
                  │ youtube-transcript-   │
                  │ api primary +         │
                  │ yt-dlp VTT fallback   │
                  │ (or Whisper Phase 3)  │
                  └──────────┬──────────┘
                             │ list[TranscriptSegment]
                             ▼
                  ┌─────────────────────┐
                  │ scripts/recipes/    │
                  │   loader.py         │  ← read recipes/*.md (python-frontmatter)
                  │   runner.py         │  ← POST to Fuel iX w/ cache_control
                  └──────────┬──────────┘
                             │ Recipe markdown response
                             ▼
                  ┌─────────────────────┐
                  │ scripts/tagging.py  │  ← L1 enforce + L2 normalize + channel
                  └──────────┬──────────┘
                             ▼
                  ┌─────────────────────┐
                  │ scripts/renderer/   │
                  │   post_process.py   │  ← timestamp wrap, callouts, chips
                  │   template.py        │  ← Fraunces/Lora editorial CSS
                  └──────────┬──────────┘
                             │
              ┌──────────────┼──────────────┬────────────────┐
              ▼              ▼              ▼                ▼
   ~/Documents/       ~/Documents/    _drive-staging/   rclone sync
   SecondBrain/       youtube-notes/   <date>__<slug>__
   Resources/YouTube/ transcripts/,    <vid>__notes.html
   (queryable .md)    decks/, html/    (hard link)
   (Obsidian PARA)    (standalone)
                                            │
                                            ▼
                                       gdrive-personal:
                                       youtube-notes/

   Cost path:    scripts/cost.py — project_cost() pre-call (cap check) → compute_cost() post-call
   State path:   scripts/state.py — per-video files at _state/<job-id>/<video-id>.json
   Index path:   scripts/index_writer.py — upsert _index.csv (Google Sheet sync)
```

## Components (locked Phase 2-5 set)

| Component | Responsibility | Reads from | Writes to |
|---|---|---|---|
| `fuelix.py` | Fuel iX HTTP client | env / Keychain (FUELIX_API_KEY) | n/a (returns response dict) |
| `filenames.py` | Slug, video-id extract, date reformat, path templates | n/a | n/a (pure functions) |
| `cost.py` | compute_cost (post-call) + project_cost (pre-call) + check_cap | usage dict OR prompt-chars + model | raises CostCapExceeded |
| `state.py` | Resumable per-video progress files | `_state/<job-id>/` directory | `_state/<job-id>/<video-id>.json` |
| `tagging.py` | L1 enforce (taxonomy: trading, finance, ai, study, programming, business) + L2 normalize against 5-dimension rubric (tool / module / technique / subject / format), 5-tag cap with over-emission warning, channel handle auto-appended | LLM frontmatter + taxonomy file | normalized tags dict |
| `transcript.py` | Fetch + normalize transcript segments | YouTube (api + yt-dlp fallback) | n/a (returns list[TranscriptSegment]) |
| `frontmatter_index.py` | Walk output dirs; yield (path, fm) | Obsidian + standalone output dirs | n/a (iterator) |
| `sources/__init__.py` | Source Protocol + VideoRef + TranscriptSegment dataclasses | n/a | n/a (type module) |
| `sources/youtube.py` | YT URL + playlist URL → VideoRefs via yt-dlp | YouTube (yt-dlp metadata) | n/a (returns list[VideoRef]) |
| `recipes/loader.py` | Parse recipes/*.md (python-frontmatter + body split regex) | recipes/ folder | n/a (returns list[RecipeMetadata]) |
| `recipes/runner.py` | Render prompt, POST to Fuel iX, post-process, return RecipeResult | Fuel iX (via fuelix.py) | n/a (returns RecipeResult) |
| `renderer/template.py` | HTML_TEMPLATE constant (Fraunces+Lora editorial CSS inline) | n/a | n/a (constant) |
| `renderer/post_process.py` | Timestamp wrapping, callouts, chips, sections; takes VideoRef | VideoRef + recipe markdown | n/a (returns post-processed HTML) |
| `cli.py` | `yt-notes` CLI entry with video / playlist / batch / retag / rederive / status / sync-drive / rebuild-index | sys.argv | subprocess + file writes |
| `index_writer.py` | Drive-sync index writer + staging materializer. Upserts `_index.csv` (9 cols, one row per video_id, sorted by generated_at desc). Materializes `_drive-staging/` with hard-linked flat-named copies of `notes.html` + `transcript.md`. Used by `yt-notes sync-drive` and triggered after every `mark_completed`. | `_state/`, output dirs, manifest | `_index.csv`, `_drive-staging/` |

## Storage layers (locked)

| Layer | Authoritative? | Where | Invariant |
|---|---|---|---|
| **Obsidian summary notes** | Yes (queryable knowledge) | `~/Documents/SecondBrain/3-Resources/YouTube/<slug>__<vid>/notes.md` | `output_role: queryable` recipes only |
| **Standalone transcripts** | Yes (source artifact) | `~/Documents/youtube-notes/transcripts/<filename>.transcript.md` | Cached; enables re-derivation without re-fetch |
| **Standalone workproducts** | Yes (durable outputs) | `~/Documents/youtube-notes/{html,decks,study-plans,flashcards}/` | `output_role: workproduct` recipes |
| **State files** | Yes (resumable progress) | `~/My Projects/youtube-notes/_state/<job-id>/<video-id>.json` | One file per video; no shared-mutation surface |
| **Prompt-version snapshot** | Yes (rederive eligibility) | `prompt_version` in note frontmatter | sha1(system_prompt + user_template)[:7] |
| **Drive mirror index** | Yes (authoritative sync record) | `_index.csv` at repo root; auto-synced to Google Sheet | 9 cols: video_id, title, slug, duration_min, source, generated_at, cost_usd, model, output_url |
| **Drive staging layer** | Intermediate (hard links) | `_drive-staging/<date>__<slug>__<vid>/` | notes.html + transcript.md copies; consumed by `rclone sync` |
| **Probe outputs** (gitignored) | No (throwaway) | `probe-outputs/<video-id>/` | First-run probe artifacts; can be regenerated |
| **Output target** | Both authoritative | Obsidian `~/Documents/SecondBrain/3-Resources/YouTube/<slug>__<vid>/` (canonical) + Google Drive `gdrive-personal:youtube-notes/` (via rclone) | One source (Obsidian), two surfaces |

## External dependencies

(locked Phase 5)

| System | Purpose | Auth | Failure mode |
|---|---|---|---|
| YouTube (transcripts) | Source of video captions | None (public) for official captions; OAuth for member-only | No captions available → fall back to audio + Whisper |
| Fuel iX LLM gateway | Summarization | `FUELIX_API_KEY` env var | Gateway down → retry with backoff; cost cap halts batch |
| rclone | Drive-hosted video ingestion (`scripts/drive_transcript.py`; replaced yt-dlp 2026-08-10, whose playback endpoint Workspace policy blocks with 403) and the Google Drive upload mirror (`sync-drive`) | OAuth token in `~/.config/rclone/rclone.conf` (remote from `YT_NOTES_RCLONE_REMOTE`) | Download timeout, non-zero exit or no output file → `DriveTranscriptError`; rclone config missing → surface error; Drive quota exceeded → surface warning |

## Threat model

- **Leaked Fuel iX API key in a commit:** mitigated by `~/.claude/hooks/fuelix-secret-guard.sh` intercepting any commit containing the key pattern.
- **Real video transcripts pulled into git:** mitigated by `.gitignore` excluding `fixtures/real/` and runtime output directories; fixtures must be synthetic.
- **Google OAuth token committed:** mitigated by `.gitignore` covering `token.json`, `credentials.json`, `*.pem`, `*.key`.
- **Runaway LLM cost on a long playlist:** mitigated by a hard per-batch cost cap (to be specified in brainstorm).

## Invariants

(no invariants locked yet — pulled from `../CLAUDE.md` §"Architectural Invariants" once present)
