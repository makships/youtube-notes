# FAQ — Query Cookbook

Recipes for the most common questions you'll ask of this project. Each entry: **the question** → **the command**.

> **Maintained by `session-log`.** When a session adds a new query path, ships a new flag, or surfaces a new common question, append it here.

---

## Environment setup

### How do I activate the project's venv?
```bash
cd ~/My\ Projects/youtube-notes
source .venv/bin/activate
# OR call directly without activating:
.venv/bin/python -m scripts.cli --help
```

### How do I install / update dev deps?
```bash
.venv/bin/pip install -r requirements-dev.txt
```
*`requirements-dev.txt` starts with `-e .`, so this also installs the package and the `yt-notes` command (a plain `pip install -e .` does the same without the dev tools). `yt-notes <cmd>` is equivalent to `.venv/bin/python -m scripts.cli <cmd>` in every recipe below.*

### How do I load the Fuel iX API key for an interactive shell?
```bash
export FUELIX_API_KEY=$(security find-generic-password -s "fuelix-api-key" -a "$USER" -w)
```
*Or use the global `fuelix-load` helper from `~/My Projects/_reference/fuelix/fuelix.sh`.*

---

## yt-notes CLI

### How do I process a single YouTube video?
```bash
export FUELIX_API_KEY=$(security find-generic-password -s "fuelix-api-key" -a "$USER" -w)
.venv/bin/python -m scripts.cli video "https://www.youtube.com/watch?v=VIDEO_ID"
```
*Writes `{date}-{video_id}-{slug}.md` + `.html` to `~/Documents/SecondBrain/Resources/YouTube/`. Costs ~$0.025–0.033.*

### How do I use Sonnet instead of Haiku for a video?
```bash
.venv/bin/python -m scripts.cli video "https://..." --sonnet
```
*Switches to `claude-sonnet-4-6`. Costs ~10× more; use for complex technical content.*

### How do I force regenerate a note I already have?
```bash
.venv/bin/python -m scripts.cli video "https://..." --force
```
*Overwrites existing `.md` + `.html` without prompting.*

### How do I process a playlist?
```bash
.venv/bin/python -m scripts.cli playlist "https://www.youtube.com/playlist?list=PL..."
```
*Processes all videos; skips any already on disk. Use `--max-videos N` to cap.*

### How do I resume an interrupted playlist run?
```bash
.venv/bin/python -m scripts.cli playlist "https://..." --resume
```
*Reclassifies any STARTED-but-incomplete videos as failed-interrupted, then continues.*

### How do I batch-process a URL file?
```bash
.venv/bin/python -m scripts.cli batch urls.txt --output-dir ~/notes/batch/
```
*One URL per line; `#` comments and blank lines skipped.*

### How do I retag all notes without re-calling the LLM?
```bash
.venv/bin/python -m scripts.cli retag --all
```

### How do I retag only notes with topic=uncategorized?
```bash
.venv/bin/python -m scripts.cli retag --where topic=uncategorized
```

### How do I re-derive notes with a new recipe version?
```bash
.venv/bin/python -m scripts.cli rederive --recipe notes
```
*Processes only notes whose `prompt_version` doesn't match the current recipe hash. Use `--force` to re-derive all.*

### How do I check processing status?
```bash
.venv/bin/python -m scripts.cli status --state-root _state
```
*Counts by status: completed / failed / started / etc.*

### How do I set a cost cap to prevent runaway API spend?
```bash
.venv/bin/python -m scripts.cli video "https://..." --cost-cap 0.05
```
*Raises `CostCapExceeded` before calling the LLM if projected cost > cap.*

---

## Running the probe pipeline

### How do I regenerate the editorial-style notes HTML for the Wyckoff probe video?
```bash
.venv/bin/python scripts/probe_pipeline.py
```
*Makes 1 Fuel iX call (~$0.06); generates `probe-outputs/AbCdEfGh123/variant-b-v4.html`. Caches the raw markdown at `v4-raw.md`.*

### How do I iterate on the HTML template / CSS without burning an LLM call?
```bash
.venv/bin/python scripts/probe_pipeline.py --render-only
```
*Re-renders from cached `v4-raw.md`. Zero cost, ~1s. Use after CSS / template edits.*

### How do I verify Fuel iX cache_control still works?
```bash
.venv/bin/python scripts/probe_d11_cache.py
```
*Costs ~$0.08 (2 calls). Confirms `cache_creation_input_tokens` / `cache_read_input_tokens` appear in usage. Re-run if Fuel iX behavior seems off.*

---

## Tests + lint

### How do I run all tests?
```bash
.venv/bin/python -m pytest tests/ -q
```
*392 passed, 1 skipped (real-API tests gated by `FUELIX_API_KEY`).*

### How do I run a single module's tests?
```bash
.venv/bin/python -m pytest tests/test_cli.py -v
.venv/bin/python -m pytest tests/test_recipes_runner.py -v
# Or by class:
.venv/bin/python -m pytest tests/test_cli.py::TestVideoCommand -v
```

### How do I run the real-API smoke test against Fuel iX?
```bash
FUELIX_API_KEY=$(security find-generic-password -s "fuelix-api-key" -a "$USER" -w) \
  .venv/bin/python -m pytest tests/test_recipes_runner.py::test_smoke_real_api -v
```
*Costs <$0.05 per run. Use before releasing a new recipe.*

### How do I lint?
```bash
.venv/bin/python -m ruff check scripts/ tests/         # check only
.venv/bin/python -m ruff check scripts/ tests/ --fix   # apply auto-fixes
.venv/bin/python -m ruff format scripts/ tests/        # Black-compatible format
```

---

## Project reference

### Where is the brainstorm output?
`~/.claude/plans/youtube-notes-design.md` — 56 locked decisions across 9 batches.

### Where is the Phase 2 implementation plan?
`~/.claude/plans/youtube-notes-implementation.md` — 18-unit TDD build plan. All 18 units shipped.

### Where are my notes?
```
~/Documents/SecondBrain/Resources/YouTube/
```
Each processed video produces two files:
- `{date}-{video_id}-{slug}.md` — YAML frontmatter + markdown notes
- `{date}-{video_id}-{slug}.html` — rendered HTML (open in browser)

Controlled by `output_dir` in `recipes/notes.md`. Override per-run with `--output-dir`.

### Where are my transcripts?
```
~/Documents/youtube-notes/transcripts/
```
Produced by the `transcript` recipe (pass `--recipe transcript`). Files named `{date}-{video_id}-{slug}.transcript.md`.

### Are notes/transcripts in git?
**No — intentionally.** Both output dirs live outside the repo (`~/Documents/`) and are never tracked. Job state (`_state/`) is inside the repo but gitignored. Real transcripts and notes must never be committed (see Security Rules in CLAUDE.md).

To inspect what you have locally:
```bash
ls ~/Documents/SecondBrain/Resources/YouTube/    # notes
ls ~/Documents/youtube-notes/transcripts/        # transcripts
ls _state/                                        # job state (project dir)
```

### Where does state live?
`_state/<job-id>/<video-id>.json` — one file per video. Job IDs: `single-<video_id>`, `playlist-<playlist_id>`, `batch-<sha1[:8]>`. Gitignored; only exists locally.

---

## Google Drive sync

### How do I sync my notes to Google Drive?

One-time setup (opens browser for OAuth — sign in to your personal Google account):

```bash
brew install rclone   # if not already installed
rclone config create gdrive-personal drive scope=drive
```

Sync (mirrors `_drive-staging/` → `gdrive-personal:youtube-notes/`):

```bash
.venv/bin/python -m scripts.cli sync-drive
```

Preview without uploading:

```bash
.venv/bin/python -m scripts.cli sync-drive --dry-run
```

Use a different remote / folder:

```bash
.venv/bin/python -m scripts.cli sync-drive --remote "gdrive-personal:Notes/YouTube"
```

*The `_index.csv` auto-converts to a native Google Sheet on first sync (via `--drive-import-formats csv` + `--drive-export-formats csv`).*

### How do I rebuild the _index.csv after deleting it or upgrading?

```bash
.venv/bin/python -m scripts.cli rebuild-index
```

*Walks `_state/<job_id>/` looking for COMPLETED or SKIPPED videos, writes one row per `video_id` (upsert keyed). Idempotent — safe to re-run.*

---

## Adding to this FAQ

When you find yourself running a command twice for slightly different versions of the same question, that's the signal to add a recipe here. Keep entries concrete: real flag combinations you actually use, not aspirational ones.
