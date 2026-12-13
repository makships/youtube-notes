# Session Log

Chronological record of meaningful work sessions on this project. Appended by the global `session-log` skill at commit / PR / session-end inflection points.

## Format

```
## YYYY-MM-DD — one-line summary

**Shipped:**
- bullet points of what landed

**Open items:**
- what's next, blockers, parked decisions

**Surprises / Learnings:**
- non-obvious things worth remembering
```

---

## Lean Wrap — 2026-12-13 (public launch follow-through: account rename, profile, portfolio)

### Shipped
- youtube-notes: account references point at makships after the GitHub rename (#4); uv.lock refreshed, Dependabot open alerts 82 → 0 (#5).
- Rename migration: 25 local repos repointed to makships, each with a repo-local credential helper; global git identity set to the makships no-reply email.
- GitHub profile: profile README repo `makships/makships` (intro, public project table, and a private-build row linking the Halcyon write-up, makships/makships#1); name, bio and website set; four public repos pinned, youtube-notes first.
- Portfolio (career-portfolio #47 to #52): youtube-notes page public; public or private repo badges; value-then-proof copy on all 13 cards; "Builds" renamed "AI Projects" and nav "Work" renamed "Case Studies", in Title Case; one project icon per card (Lucide inline, Gemini mark for the Gemini dashboard); Halcyon featured on the homepage. Each verified live after the Cloudflare check passed.
- Global hook fix: `git-branch-drift-guard.py` no longer treats deleting a remote branch from main as a direct push to main (2 new tests, 22 pass).

### Ideas
- (none)

### Decisions / Choices Made
- The Halcyon finance dashboard stays private; it is shown through its portfolio write-up, not open-sourced.

### Next
- (none: everything fixable shipped this session)

### Lean Retro
- **Worked:** each portfolio change went out as its own small PR, merged only after "Workers Builds" passed, then checked live with a cache-busting fetch.
- **Didn't:** card copy first read like a forum post (root cause: drafts described activity instead of value plus proof, and no rule enforced it); one `gh pr create` hit the work account (root cause: the zshrc gh wrapper does not load in tool shells, and the memory still named the old account).
- **Going forward:** voice rules now enforce value-then-proof card copy and Title Case portfolio labels; the gh memory names makships and requires the `GH_TOKEN` prefix.

### Codify
| Correction / incident | Root cause | Target | Applied? |
|---|---|---|---|
| Card copy sounded forum-like; outcomes were process metrics | no copy rule for portfolio cards | voice rule `portfolio-card-value-then-proof` | yes |
| "Definitions too basic"; claim delivered scope generously | no rule for career-accomplishment framing | voice rule `career-claims-delivered-scope` | yes |
| Nav and labels should be Title Case | portfolio label casing unstated | voice rule `portfolio-labels-title-case` | yes |
| `gh pr create` hit the work account | memory stale after the rename; wrapper absent in tool shells | memory `project_gh_credential_helper_chain` | yes |
| Remote branch delete on main blocked as a direct push | the push regex matched every push | hook: git-branch-drift-guard (+2 tests) | yes |
| PR 48 merged before its check registered | merged while no checks were listed yet | wait-for-check loop used for #49 to #52 | yes |

---

## Lean Wrap — 2026-12-13 (spec-first notes)

### Shipped
- **One structured extraction drives every output.** The notes recipe returns a JSON notes spec (`docs/notes-spec.md`); `scripts/notes_markdown.py` renders notes.md, the HTML renderer adds ▶ timestamp links, a stage strip and a folded "More" section, and the diagram comes from the same spec (the second diagram call and `recipes/_diagram-rules.md` are gone).
- **notes.pdf** via headless Chrome (`scripts/pdf_export.py`), mirrored to Drive and linked from the Sheet's new `notes_pdf` column. `--no-pdf` on every command.
- **Brand spelling registry** (`brands/brands.yaml`, Deepvue) and the **YouTube channel avatar** in the header (`scripts/avatar.py`, cached, misses cached for a week).
- Built by four parallel Sonnet agents on disjoint files, then integrated and reviewed by a fresh-context correctness reviewer.

### Live run (3 videos, Haiku)
- First run: 2 of 3 failed. One reply had a table row with 4 cells for 3 columns; one was invalid JSON. The retry re-sent the identical request, so it failed the same way.
- Fixes: rows are repaired (padded, extra cells folded into the last column); the retry sends the bad reply back with the error named, keeping the cached transcript prefix.
- Re-run: 3 of 3 passed. Deepvue tutorial: 7 stages, 1,556 words (was 2,757), about $0.16 on a first run (the logged $0.053 was a warm-cache repeat; estimated from model-pricing.yaml), 7-page PDF. Review and talk videos: 3-4 concept sections, 2-3 page PDFs.

### Review fixes
- Headings and diagram labels are plain text (inline markdown broke section wrapping and card anchors).
- Links in notes are http(s) only, with escaped attributes (transcript text reaches the page through the LLM).
- The Sheet links a PDF only when a local notes.pdf exists; a stale PDF is removed before re-export.
- "Deep View" dropped as an alias (ordinary English); hyphenated brand names now fixed.

### Open items
- `rederive` refreshes notes.md only, not notes.html, the PDF or the diagram.
- Bring-your-own LLM settings before making the repo public (see IDEAS).
- `scripts/probe_pipeline.py` still carries an old template copy.

### Codify
| Correction / incident | Target | Status |
|---|---|---|
| Implemented feedback piecemeal instead of stepping back | memory `feedback_interpret_not_transcribe` | applied |
| Bullets are for nesting, not length; peers on one line, sequences with arrows | memory `user_reading_preference_tables` + `scripts/notes_markdown.py` rules + tests | applied |
| A hand-kept logo registry was unnecessary once avatars download | memory `project_brand_registry`; `brands.yaml` holds spelling only | applied |
| Retry re-sent the identical request, so a malformed reply failed twice | `scripts/notes_spec/build.py` + `test_retry_tells_the_model_what_failed` | applied |
| Alias "Deep View" rewrote ordinary English | `brands/brands.yaml` + `TestRepoRegistry` | applied |

### Lean Retro
- **Worked:** locking the spec contract first let four agents build in parallel on disjoint files with no merge pain; a live run caught what 676 mocked tests did not.
- **Didn't:** the first live run failed 2 of 3 videos (root cause: validation rejected small model slips instead of repairing them, and the retry gave the model no feedback).
- **Going forward:** for any LLM-produced structure, repair what is mechanical, and retry with the error named.

---

## Lean Wrap — 2026-08-10

### Shipped
- **Fuel iX key rotation.** Whisper began returning HTTP 401 `keymanagement.service.consumer_key_expired` — an Apigee key-lifetime error, exactly 90 days after the 2026-05-12 rotation. Swapped in a portal key created 2026-07-29 (expires 2026-10-27) via `fuelix-set`, and set `~/.config/fuelix/state.json` `key_rotated` to the key's *issue* date rather than today so the startup hook's countdown matches the real expiry.
- **Drive ingestion moved from yt-dlp to rclone** (`scripts/sources/drive.py`, `scripts/drive_transcript.py`). `DriveFileSource.enumerate()` now resolves title + byte size via `rclone backend copyid --dry-run --use-json-log`, which transfers nothing — so the skip-if-already-generated check stays cheap. Downloads use the same command without `--dry-run`. Retired `cookies_from_browser_arg`, `YT_NOTES_CHROME_PROFILE`, and `--chrome-profile` in favour of `YT_NOTES_RCLONE_REMOTE` / `--remote` / a UI remote picker (`GET /api/rclone-remotes`).
- **Local-file picker** (`GET /api/local-files`): a browser cannot hand a page a file's absolute path, but the server can read `~/Downloads` directly, so the UI lists recent media newest-first instead of requiring a typed path. Extension allowlist, dotfiles/dirs skipped, capped at 40.
- **Two bugs behind a confusing `[generic] HTTP Error 404`:** `_extract_file_id` now rejects local paths (absolute, `~`, relative-with-separator, `file://`) with a message naming Local file mode; and the SOURCE radio persists in `localStorage`, because a server restart reloaded the page, silently reverted to "Drive link", and sent local paths to the Drive source.
- **Duration backfill.** Drive `VideoRef`s carry `duration_min=0.0` (metadata skips the bytes), which would have written a false `0.0 min` into every Drive note's frontmatter and the Drive index CSV. Now backfilled from Whisper's last segment timing before outputs are written — no ffprobe needed. Also covers a local file whose ffprobe probe failed.
- **G5 review** (5 personas: correctness, security, adversarial, api-contract, testing) plus the fixes it justified: `int(size)` moved inside the `try` in `_parse_object_log`; `.partial` files excluded and >1 candidate now fails loudly instead of `files[0]`; zero-byte download rejected; `is_file()` moved inside the `OSError` guard in `/api/local-files` (found by writing the test — it would have 500'd on an unreadable entry).
- Docs synced: in-app FAQ (8 replacements), `CLAUDE.md` deps + a new invariant, and `docs/HANDOFF.md` rewritten as the rclone validation runbook (the 2026-05-21 yt-dlp version is superseded and archived by this entry). 468 tests pass (+21), ruff clean.

### Hardening round (PR #16)
- **CSRF / DNS-rebinding middleware** (`scripts/server.py`): `Host` validated on every request, `Origin`/`Referer` on state-changing methods. A request with *neither* header is allowed by design — CSRF works because the victim's browser attaches one automatically, so rejecting would break curl and the CLI without stopping any attack. Paths stay unrestricted: arbitrary-local-path ingestion is the intended feature, so origin verification is the lever, not a path allowlist. `::1` is in the allowed set (added on review — without it `http://[::1]:8080` would have 403'd).
- **Zero-byte audio guard** + **download size verification** (`scripts/drive_transcript.py`). `local_transcript.py` needed no change: it imports `_extract_audio`, so local files inherit the fix — pinned by a test patching `subprocess.run` rather than the helper. Size verification re-probes `drive_stat()` rather than widening the shared frozen `VideoRef`; a probe failure logs a warning and skips rather than discarding a good download.
- **rclone log fixture replaced with real v1.74.2 output.** The fixture was missing `time`/`source` and had a stale `msg` — but the parser needed no change, validated against a real 10-line `-vv` stream whose pacer-retry and root-fs records carry `object` without `size`. Added `TestParseObjectLogContract` pinning the contract rather than the string.
- Dispatched as **three** parallel agents (not four) under `parallel-agent-dispatch`: the overlap audit caught that size-verification collided with two other slices, so it was rescoped to one file and merged with the audio slice. Layer 3 verification: exactly the six assigned files touched, zero cross-contamination.
- 489 tests pass (+21 over PR #15). Four BACKLOG items moved to Resolved.

### Gates fired
G5 (ce-review on the PR #15 diff — 5 personas, 4 defects fixed, 3 findings rejected with reasons, 3 reclassified as pre-existing) · G7 (this entry). G2 not fired (LEAN default). Whisper-cost metering explicitly parked by the user.

### Corrections to earlier entries
- **The 2026-06-21 conclusion below is wrong as generalised.** It recorded the Workspace 403 as an org-policy block making Drive unreadable, with local-file ingestion as "the durable path". The 403 is real but **endpoint-specific**: yt-dlp requests Drive's *video playback* API, which Workspace DLP blocks. rclone uses `files.get?alt=media`, which the same policy permits — verified by `rclone backend copyid` pulling all 258,798,277 bytes (md5 checked) of the exact file yt-dlp had 403'd minutes earlier, against the corporate remote. The OAuth client had been deleted in `8bb3125` a month *before* that diagnosis, so the permitted path was never retested. Memory `project_workspace_drive_403_local_fallback` updated.

### Open items
- `iris-api-test.mp4` (258 MB) left in `~/Downloads` from the rclone verification — safe to delete.
- Drive FAQ content still lives only on the unmerged `docs/doc-sync-2026-06-21` branch; `main`'s `docs/FAQ.md` has no Drive section.
- All four of those BACKLOG items are now Resolved in PR #16.
- **Parked by the user:** Whisper transcription cost is unmetered. Reported `cost_usd` reconciles exactly to tokens, so every Drive/local baseline in the docs understates real spend. Remains in BACKLOG with the reconciliation math.
- Two pre-existing open PRs are NOT from this session and should not be merged blind: **#14** (`docs/doc-sync-2026-06-21`) would reintroduce `--chrome-profile` (a flag that no longer exists), `YT_NOTES_CHROME_PROFILE`, and the "org-policy blocks yt-dlp → use local" conclusion this session corrected; **#8** (frame extraction, 2026-06-07) touches `scripts/cli.py`, `pyproject.toml`, and `uv.lock` and has not been rebased across two merges.
- `gh` account routing: `git push` is fixed repo-locally, but `gh` itself still needs the `*mkcd36/*` case in the `~/.zshrc` wrapper.

### Surprises / Learnings
- **Whisper cost is unmetered.** `cost.py::_RATES` prices Haiku/Sonnet tokens only, and `compute_cost()` derives everything from `response.usage`, so audio minutes never enter `cost_usd`. Job `ui-0fcd3b61` reported $0.1003, which reconciles *exactly* to tokens (cache_create 10,732 × $3.75/M + completion 4,000 × $15/M) while the UI promises "~$0.39/video" precisely because Whisper dominates. Every Drive/local cost baseline in the docs understates real spend. Logged to BACKLOG.
- **A 403 is a statement about one endpoint, not a service.** Two remediations (Chrome profile, yt-dlp upgrade) both failed in 2026-06, which felt like convergent evidence for "Drive is blocked" — but both exercised the *same* endpoint. The cheap disconfirming test (a different API via a tool already in the dependency list) went unrun for seven weeks.
- **The branch was silently built on an unmerged commit.** `feature/rclone-drive-ingestion` was created on top of `52c0529` (a doc-sync commit belonging to another branch), so a PR would have dragged an unrelated `docs/FAQ.md` change along. Rebased with `--onto main`. Checking `git log main..HEAD` *before* committing would have caught it — cf. memory `project_context_compaction_divergence`.
- **`git add -A` swept uncommitted UI work into the commit.** The `POST /api/open-folder` endpoint, 📂 folder buttons, and job-level error display were dirty in the working tree at session start and are now part of this commit. Kept (the error display is what surfaced today's 403/404), and its missing test was added.
- **gh account routing gap.** `origin` is `https://github.com/mkcd36/youtube-notes.git` (private), but the `~/.zshrc` `gh` wrapper maps only two other organisations to their accounts, so it fell through to the global active account and the repo 404'd. SSH also resolves to the work account. Push needs `GH_TOKEN="$(gh auth token -u mkcd36)"` plus an env-supplied credential helper; adding an `*mkcd36/*` case to the wrapper would make it automatic.

---

## Lean Wrap — 2026-06-21

### Shipped
- Bug fix in server.py: consolidated per-video folder creation and notes.md write via call to cli.py's `_write_outputs` (single source of truth; also fixed feature gap where server flow was missing manual-frame embedding).
- UI improvements: URL history datalist (localStorage, last 5), Retry button on FAILED rows, compact form bar, Recent-5 grid, video_id under title in jobs table, bolder Output/Model labels, dropped Cost Cap field.
- Tagging system L2 upgrade: added `trading` L1 to `_taxonomy.md`; raised cap 3→5 with circuit-breaker + warning; rewrote `notes.md` L2 rule as 5-dimension rubric (tool/module/technique/subject/format). Validated on Sonnet against Webull URL ($0.1447, 6 tags).
- Google Drive sync via rclone: `scripts/index_writer.py` + cli.py commands (`sync-drive`, `rebuild-index`), CSV index with Google Sheet auto-conversion, flat-name staging with hard links, personal `gdrive-personal:` rclone remote.
- Index writer bug fixes: notes_path path-race resolved (check canonical local, not staging), rebuild-index includes both COMPLETED + SKIPPED, CSV schema migration via `extrasaction='ignore'`.
- Concurrent work that landed in this branch (added in parallel): `scripts/local_transcript.py` + `scripts/sources/local.py` + `yt-notes local <path>` CLI command for local-file ingestion (Whisper transcription, no yt-dlp); Chrome-profile cookie support in `sources/drive.py` (env var `YT_NOTES_CHROME_PROFILE`) as a workaround for corporate Workspace Drive HTTP 403s on yt-dlp.
- Drive-tab UI wired end-to-end: enabled the formerly-disabled "Google Drive" tab in `server.py` (`source` routing for `drive`/`local` jobs), a Drive-link/Local-file mode toggle, optional Chrome-profile field, and `--chrome-profile` flag on `yt-notes drive`. FAQ HTML (`/faq`) gained a "Google Drive Videos" section documenting both source modes + the corporate-403→local-file fallback. Confirmed the 403 is a Google **Workspace** org-policy block (reproduced with the correct Chrome profile *and* upgraded yt-dlp 2026.3.17→2026.6.9 — still 403); local-file ingestion is the durable path. Captured to memory `project_workspace_drive_403_local_fallback`.

### Ideas
- V2 Cloudflare-hosted companion (Python Workers transcript fetch + Workflows + Drive OAuth) logged to `docs/IDEAS.md` (🟢 Open, High scope-creep but well-bounded).

### Decisions / Choices Made
- rclone OAuth setup: non-interactive `rclone config create gdrive-personal drive scope=drive` pattern preferred over interactive walkthrough.
- CSV ↔ Google Sheet round-trip requires BOTH `--drive-import-formats csv` AND `--drive-export-formats csv` flags (otherwise second sync fails with "can't convert .csv to .xlsx").
- Default `sync-drive` remote points to `gdrive-personal:youtube-notes` to avoid accidentally pushing personal notes to the work `gdrive:` remote.

### Next
- Render `notes.html` for 5 legacy `.md`-only videos (deferred; needed to appear in Drive Sheet).
- V2 Cloudflare spike: Python Workers transcript-fetch + Workflows ergonomics + Drive OAuth flow validation.

---

## Lean Wrap — 2026-06-19

### Shipped
- **Playlist-URL hang fixed** — `YouTubeUrlSource.enumerate()` now passes `--no-playlist` (yt-dlp was timing out trying to enumerate the whole playlist for a `watch?v=...&list=...` URL); `_run_job` wrapped in try/except so a crash marks the job `failed` instead of stuck `running` forever; JS `resolveSubmitUrl` strips `list/index/t` params when scope=video. (PR #9)
- **Shared per-video folder** — `_video_dir`/`_find_existing_video_dir` reuse an existing `*__<video_id>` folder (keyed on stable video_id, prefers the one with `notes.md`) so the pipeline and the Hammerspoon capture tool share one folder per video. `screenshots.md` standardized as the manual-capture filename (vs pipeline's `notes.md`). (PR #9)
- **Skipped-video tracking + transcript saving** — `state.py` SKIPPED status + `mark_skipped()`; fixed `_save_companion_transcript` missing `video_dir=` kwarg.
- **Repo cleanup** — `ruff format` + resolved 104→0 lint errors (test-mock arg noise suppressed via pyproject per-file-ignores). (PRs #10, #11)
- **Vendored capture tool then removed it** — discovered the dedicated `youtube-screenshots` repo already owns the Hammerspoon tool; consolidated there (commit `6ae8444`), created+pushed a **private** GitHub repo, re-pointed live symlinks, and removed the duplicate from youtube-notes (#11). youtube-notes keeps only the integration contract (`frames.py::read_manual_frames` + `_video_dir`).
- Tests: **365 pass, 1 skipped**; `ruff check` clean on main.

### Open items
- Lint-before-commit hook (`~/.claude/hooks/lint-before-commit.sh`) + expanded permissions allowlist are written but need a Claude Code **restart / `/hooks` + `/permissions` reload** to take effect (mid-session config edits don't hot-load).
- Optional: add a youtube-screenshots SESSION-LOG entry for the consolidation commit (its log currently stops at its own 2026-06-19 entry).

### Surprises / Learnings
- A loose-looking file in one repo was the intentional home of a sibling repo (`youtube-screenshots`) — captured as a global rule: read each repo's SESSION-LOG before cross-repo work.
- An auto-linter modifies files in the background between turns; "clean tree" can go dirty without my action.
- The auto-mode classifier correctly blocked two privilege-sensitive actions: autonomous merge-to-main and an agent self-editing its own permission allowlist (privilege escalation) — both required explicit user action.

---

## Lean Wrap — 2026-06-07

### Shipped
- Fixed launch-ui.sh: now sources fuelix.sh to set FUELIX_API_KEY in script context (Finder/shortcut launches don't load .zshrc), and auto-opens browser once server is ready.
- Fixed UI bugs in scripts/server.py: jobs orphaned on page reload (in-memory _polls dict) now re-hydrate from /api/jobs on load; a 0.00 cost cap is treated as "no cap" instead of a $0 ceiling that failed every job.
- Root-caused + fixed truncated long-video notes: recipes/notes.md hardcoded `max_output_tokens: 8000` overrode the runner's dynamic ceiling, truncating a 207-min video at 103:17 (half). Set to 0 to activate `max(4000, duration*100)`.
- Shipped 4-lever enrichment: dynamic ceiling; `structure_budget()` scales concept count to length (~1/12min, clamped 5-14); depth-typed content (sub-bullets + per-concept Specifics tables); `auto_upgrade_minutes: 60` → Sonnet on videos ≥60 min. Also mandated a mermaid diagram + Lucid brief per workflow.
- Fixed follow-on timeout: scripts/fuelix.py DEFAULT_TIMEOUT 180→900s (20k-token Sonnet runs take 8+ min).
- Tests: +9 (structure_budget, auto-upgrade, var injection); 302 pass. PR #6 squash-merged to main (commit 2fe4e72).

### Verification (207-min video)
- Coverage 103:17 → 203:26 (full); 10 → 18 sections; +41% words; 0 → 28 sub-bullets; 1/2 → 2/2 workflow diagrams; Haiku → Sonnet. Cost ~$0.18–0.44/run.

### Ideas
- (none)

### Decisions / Choices Made
- Auto-upgrade threshold locked at 60 min — Sonnet only on long videos, balancing nuance gain vs. cost (Haiku ~$0.03 vs Sonnet ~$0.18–0.44/run).
- Concept density ~1 per 12 min, clamped 5–14 sections — proportional depth without bloat.

### Next
- Verify enrichment on 2–3 more diverse videos (short/medium/long) to confirm structure_budget + auto-upgrade generalize.
- Phase 3 (Drive ingestion): `DriveFileSource` + Whisper transcription.
- Pre-existing cleanup: tests/test_fuelix.py can't collect (respx dev dep missing — background task spawned); scripts/probes/ untracked.
- ⚠️ Recover lost uncommitted edits to docs/FAQ.md, pyproject.toml, uv.lock (discarded by a `git reset --hard` during wrap — check editor local history / Time Machine).

---

## Lean Wrap — 2026-05-21

### Shipped
- PR #5 (`cursor/phase-3-5-drive-folder-cli`) merged — `drive-folder` CLI subcommand with aggregate cost-cap now on `main`
- G5 (9-persona ce-review): no P0/P1 blockers; safe_auto fixes applied — `test_drive_folder_missing_credentials` added, two existing tests strengthened with message-text assertions, HANDOFF checklist ticked
- Tests: 307 collected, 306 pass, 1 skipped (real-API gate). Ruff clean.

### Ideas
- `--cost-cap` flag has asymmetric semantics: per-video on `drive`, aggregate on `drive-folder` — worth clarifying help text or renaming before public release

### Decisions / Choices Made
- Aggregate cost-cap (not per-video) is the right semantic for folder-level batch commands; pre-check + `CostCapExceeded` dual enforcement kept intentionally (pre-check avoids wasted work, exception handles runtime projections)

### Next
- Validate Phase 3 end-to-end against a real Drive video (Scenario 1: domain-shared video via Whisper)
- Phase 3 Drive ingestion is on `main` — trigger for Drive upload sink backlog item and streaming output (progressive render)

---

## 2026-05-21 — Cross-tool handoff substrate + Phase 3 Drive ingestion shipped

**Phase 3 shipped:** [PR #2](https://github.com/makships/youtube-notes-archive/pull/2) → merge `53984a5` (11 files, +1,355/-8, 302 tests passing baseline)
**Substrate shipped:** this commit (AGENTS.md, docs/HANDOFF.md, .github/pull_request_template.md, .cursor/rules/*)
**Gates fired:** G7 (this entry) · 3-lens document review on `_reference/claude-cursor-handoff/PROPOSAL.md` (feasibility + scope-guardian + adversarial) — caught the brownfield collision below · G5 skipped on Phase 3 (pre-existing work shipped as one coherent unit)

**Shipped:**
- Cross-tool handoff strategy **v5** at `_reference/claude-cursor-handoff/PROPOSAL.md` (final post-review; ~440 lines)
- `_reference/claude-cursor-handoff/HANDOFF-template.md` — canonical per-slice template
- Substrate installed in this repo (all `??`): `AGENTS.md`, `docs/HANDOFF.md`, `.github/pull_request_template.md`, `.cursor/rules/{verification-before-completion,systematic-debugging}.mdc`
- HANDOFF.md drafted for the pilot's first slice: **Phase-3.5 `drive-folder` CLI subcommand**

**Done this session:**
1. ✅ Phase 3 work shipped as [PR #2](https://github.com/makships/youtube-notes-archive/pull/2) (merge `53984a5`). On inspection, scope A grew from initial 7 files to 11: `scripts/fuelix.py` + `tests/test_fuelix.py` (Whisper `transcribe()` method that `drive_transcript.py` depends on) + `tests/test_cli.py` (tests the new `drive` command) + `requirements-dev.txt` (Drive deps) were correctly identified as scope A on deeper inspection
2. ✅ Cursor substrate shipped in this commit: `AGENTS.md`, `docs/HANDOFF.md`, `.github/pull_request_template.md`, `.cursor/rules/{verification-before-completion,systematic-debugging}.mdc`

**Open items (pre-pilot, in order):**
1. Triage 6 untracked-or-modified files into their own PRs: `docs/BACKLOG.md` + `docs/FAQ.md` (docs sync); `launch-ui.sh`, `mockup.html`, `recipes/transcript.md`, `.claude/` (decide commit / gitignore / delete)
2. Symlink: `cd youtube-notes && ln -s ~/.claude/plans/youtube-notes-design.md docs/PLAN.md`
3. Remove stray `venv/` directory (`.venv/` is canonical per CLAUDE.md)
4. Configure Cursor: MCP servers (filesystem + Fuel iX when available), Composer 2.5 default model
5. **Then kick off pilot slice:** Phase-3.5 `drive-folder` CLI subcommand per `docs/HANDOFF.md`

**Surprises / Learnings:**
- **Brownfield-collision teaching moment.** First HANDOFF draft (Phase-3.1: DriveFileSource skeleton) described greenfield work that's already built — `scripts/sources/drive.py` (281 LOC, full OAuth + enumerate), `scripts/drive_transcript.py` (Drive→Whisper pipeline), `tests/test_sources_drive.py` (228 LOC), AND a `drive` CLI subcommand all existed uncommitted. Cursor following the spec literally would have created a parallel module at a different path. Feasibility reviewer caught it. **Captured as durable feedback memory.**
- **3-lens review at the strategy-doc gate paid off.** v3 + v5-delta had been through 4 informal LLM iterations (Gemini v1/v2/v4 + my v1/v3). Formal review surfaced 2 blockers (the collision + plan-symlink-direction) and 6+ scope reductions informal iteration missed.
- **Composer 2.5 is real** (released 2026-05-18, Kimi K2.5 base, $0.50/$2.50 per M). My earlier claim that Gemini hallucinated it was wrong — corrected with web fetch, captured as reference memory.
- **PROPOSAL "Closed decisions" section is the audit trail** for which review findings were taken (most) vs. declined with rationale (2: keep HANDOFF as separate file from PR template; keep 2 retro metrics not 1).

---

## 2026-05-18 — Phase 4 UI overhaul: LLM instrumentation, jobs table redesign, dynamic output tokens

**Branch:** `main` · **Commit:** `ae8d7c5`
**Gates fired:** G7 (this entry) · G5 skipped (content-mis-calibrated: UI/CSS/JS diff, no algorithmic risk)

### What shipped

**UI — jobs table redesign (`scripts/server.py`):**
- Video column shows linked title (with tooltip) instead of raw ID
- Added Completed timestamp column next to Started
- Token breakdown: `Xk in · Xk cached✦ · Xk hit✓ · Xk out` (cache-write vs cache-hit distinguished)
- LLM Time column in `Xm Ys` format
- View/Stop rendered as buttons (consistent styling)
- Transcript Only no longer disables Output radio options (only disables Model + Cost Cap)
- 50/50 grid layout; Output/Model radio options vertically aligned per label

**Instrumentation — runner + state (`scripts/recipes/runner.py`, `scripts/state.py`):**
- `RecipeResult` extended with `prompt_tokens`, `completion_tokens`, `llm_elapsed_sec`, `cache_read_tokens`, `cache_create_tokens`
- `VideoState` extended with same fields + `title`, `duration_min`
- `perf_counter` timing wraps the Fuel iX call
- Dynamic `max_output_tokens = max(4000, int(duration_min * 100))` — fixes truncation on videos >40 min

**Notes UX (`scripts/renderer/post_process.py`):**
- All hyperlinks in generated notes open in new tab (`target="_blank"`)

**Backlog:** Playlist summary recipe added; streaming output added

### Performance baseline established (two-video test)

| Video | Duration | Cost | LLM Time | Cache-create | Completion |
|---|---|---|---|---|---|
| Order Flow Trading | 38 min | $0.498 | 1m 26s | 118.9k | 3.5k |
| Intro to Stock Trading | 97 min | $1.285 | 1m 52s | 323.8k | 4.7k |

Key finding: `prompt_tokens` from Fuel iX = total including cache-creation; actual uncached input = 3 tokens. Cost scales with transcript length (2.7× ratio matches 2.6× cost). LLM time is output-generation bottleneck (~42 tok/s), not input. Re-derivation at 10% cost (~$0.05 / $0.13).

### Tests at end of session
- 258 passed, 1 skipped — up from 234 pre-session

### Open items / parked
- Streaming output (progressive render, same wall-clock time but feels faster) — backlog
- Phase 3 Drive ingestion unblocked
- `mockup.html` and `launch-ui.sh` untracked in origin — harmless but worth cleaning up

### Surprises captured
- `prompt_tokens` from Fuel iX is the *total* including `cache_creation_input_tokens` — not raw input alone. Display the breakdown to understand true cost split.
- `max_output_tokens: 0` silently used FuelixClient's hardcoded 4000 default, truncating 97-min video mid-section. Dynamic cap required.
- Output-generation speed is ~42 tok/s regardless of input size — both videos took 1m 26-52s despite 2.7× token difference.

---

## 2026-05-18 — G5 review on Units 11-18: runner.py (P0), 50 new tests, safe_auto cli/template cleanup

**Branch:** `main` (direct; no remote configured)
**Commit:** `63e7ff4`
**Gates fired:** G5 (`ce-review base:a8b0012`, 9 personas, 1 P0 + 2 P1 + 6 P2 safe_auto) · G7 (this entry)

### What shipped

**P0 fix — `scripts/recipes/runner.py` (was entirely missing):**
- `RecipeResult` frozen dataclass (`markdown`, `normalized_tags`, `model_used`, `cost_usd`, `prompt_version`)
- `transcript_to_text(segments)` — `[MM:SS] text` per segment
- `_parse_llm_output(raw)` — strips YAML frontmatter from LLM response
- `run_recipe(recipe, video, segments, *, taxonomy_path, upgrade, cost_budget)` — full Fuel iX call chain with cache invariant, cost cap guard, tag enforcement
- CLI was entirely broken without this; all 6 commands would `ImportError` at startup

**P1 fixes — test coverage:**
- `tests/test_recipes_runner.py` (26 tests): transcript formatting, LLM frontmatter parsing, RecipeResult fields, upgrade model selection, CostCapExceeded on tiny cap, cost computation
- `tests/test_cli.py` (25 tests): all 6 Typer commands covered via CliRunner; success/error paths, max-videos slicing, comment-line skipping, status counts, rederive version-match skip

**P2 safe_auto — `scripts/cli.py`:**
- `Recipe` type annotation added to `_output_paths`, `_make_markdown`, `_render_html`, `_write_outputs`, `_process_video`
- Unused `recipe` param removed from `_render_html` + its call site
- Unused `playlist_id` removed from `status()`
- All `Optional[X]` → `X | None`, `from typing import Optional` → `Any`
- `fm: dict` → `dict[str, Any]`
- Batch double-read race: `url_file.read_bytes()` once, use for both `splitlines()` and `sha1`

**P2 safe_auto — `scripts/renderer/template.py`:**
- `build_toc_html(section_titles: list)` → `list[SectionMeta]`; added `from scripts.renderer.post_process import SectionMeta`

**ruff format:** 25 files reformatted to Black-compatible style (all prior code was written without running format)

### Tests at end of session
- 234 passed, 1 skipped (real-API smoke test) — up from 184 pre-session

### Open items / parked
- Phase 3 (Drive ingestion) and Phase 4 (FastAPI UI) both unblocked in BACKLOG
- `test_recipes_runner.py` uses `unittest.mock.patch` on FuelixClient (not respx cassettes); periodic refresh against live Fuel iX in deferred backlog

### Surprises / Learnings
- The previous session's summary (2026-05-18 `adoring-cori` commit `3478abc`) said "runner (run_recipe, transcript_to_text, RecipeResult)" in the resolved list — but runner.py never actually existed in the repo. The commit message described intent, not outcome. G5's `ModuleNotFoundError` confirmed it. **Session summaries can describe desired state as accomplished; verify with `ls` + import check, not memory.**
- Session summary also claimed "229 tests passing" (was actually 184) and "test_cli.py already exists" (it didn't). The gap was 50 tests and 1 missing module.
- `json` import in cli.py was flagged as unused by one reviewer — FALSE. It IS used in `status()` at `json.loads(...)`. Cross-check reviewer findings against actual code before applying.
- Python `str.format()` is single-pass and does NOT recursively process substituted values — an adversarial reviewer raised this as a potential vulnerability in `HTML_TEMPLATE.format(body_html=...)`. Not a real issue.

---

## 2026-05-18 — ce-review hardening re-validation + D8 naming lock (context-compaction session)

**Branch:** `claude/inspiring-williams-486f29` (worktree; not merged — work already on main)
**Gates fired:** G5 (`ce-review` on Units 1-9 diff, 11 personas) · G7 (this entry)

### What happened

Context was compacted at the start of this session; the conversation summary reflected the state at Units 1-9 (before the `adoring-cori` session shipped Units 10-18). This session therefore re-did work that was already on main:

- **ce-review P0/P1 hardening re-validated** — path traversal guard on `StateStore`, missing `id` key guard in `_build_video_ref`, `compute_cost` null-usage guard, empty taxonomy `ValueError`, VTT consecutive-timestamp edge-case tests. All independently arrived at the same fixes that were already in `8121a78`.
- **D8 naming locked (re-confirmed)** — `{published-date}-{slug}.md` for notes, `{published-date}-{slug}.transcript.md` for transcripts; `video_id` in frontmatter only. Updated `docs/PRD.md` + `docs/architecture.md`. Already reflected in main.
- **Unit 10 recipe loader re-built** — `scripts/recipes/loader.py` with `Recipe` dataclass, `load_recipe`, `RecipeLoadError`; 10 tests. Simpler than the `adoring-cori` version (no `render_user_prompt` or `load_recipes_dir`). Not merged.
- **`recipes/notes.md` extracted** from probe — same content as the version on main.

### Tests at end of session (worktree)
144 passed, 1 skipped (vs 229 on main). Ruff clean.

### Surprises / Learnings
- Context compaction can restart a session at a significantly earlier state than main — the worktree's branch diverged from `a8b0012` while main was already at `0b03953` (4 commits ahead). The session log summary correctly described the state at that branch point, not at main.
- Independently re-deriving the same ce-review fixes confirms the fixes are the right call (not over-engineering). The path-traversal fix in particular was identified identically both times.

---

## 2026-05-18 — Phase 2 complete: Units 10-18 (recipe loader + renderer + runner + CLI)

**Branch:** `claude/adoring-cori-e1442b` → merged to `main`
**Gates fired:** G5 skipped (Units 11-18; deferred — see BACKLOG P1) · G7 (this entry)

### What shipped

**Recipe loader (Unit 10) — `scripts/recipes/loader.py`:**
- `Recipe` frozen dataclass, YAML frontmatter parsing, `# System` / `# Per-call template` section split
- `prompt_version = sha1(system_prompt + '\x00' + user_template)[:7]` — stable rederive-eligibility hash
- `load_recipe`, `load_recipes_dir`, `render_user_prompt`; 21 tests

**Renderer (Units 11-12) — `scripts/renderer/`:**
- `template.py`: `HTML_TEMPLATE` (Fraunces/Lora/Inter Tight editorial CSS) + `build_toc_html`; 14 tests
- `post_process.py`: timestamp → YouTube links (source_kind-aware), callouts (Why it matters / Lucid AI brief), mermaid wrapping, H2 section structure (chip + subtitle + concept-intro), `SectionMeta`; 21 tests

**Recipe file — `recipes/notes.md`:**
- YAML frontmatter: Haiku default, Sonnet upgrade, 8000 max_output_tokens, cache_transcript, emits_tags
- `# System` section: full editorial SYSTEM_PROMPT (7 section types + FRONTMATTER RULES)
- `# Per-call template`: video metadata + `{l1_taxonomy_list}` + transcript block with `cache_control: ephemeral`

**Recipe runner (Unit 13) — `scripts/recipes/runner.py`:**
- `run_recipe`: taxonomy → transcript serialize → user-prompt render → pre-call cost check → Fuel iX POST → fence strip → frontmatter extract → `tagging.enforce` → `RecipeResult`
- Warns if no cache tokens in usage; 21 tests (respx-mocked) + 1 real-API smoke (gated by `FUELIX_API_KEY`)

**CLI (Units 14-18) — `scripts/cli.py`:**
- `video` — single URL; skip-on-exists; `--force`, `--sonnet`, `--cost-cap`; writes `.md` + `.html`
- `playlist` — all videos; `--max-videos`, `--resume`; continues on per-video errors
- `batch` — URL file; blank/comment skip; per-batch StateStore
- `retag --all|--where topic=X` — re-runs `tagging.enforce` in-place without LLM call
- `rederive --recipe notes [--force]` — re-runs LLM for stale notes; writes back frontmatter
- `status [--state-root]` — scans state JSON, counts by status
- 25 tests; all passing

### Tests at end of session
229 passed, 2 skipped (real-API smoke tests gated by `FUELIX_API_KEY`). Ruff clean.

### Open items / parked
- G5 on Units 11-18 still deferred (BACKLOG P1)
- Phase 3 (Drive) and Phase 4 (FastAPI) both unblocked; order TBD
- Output target (Obsidian vs standalone) deliberately undecided

### Surprises captured
- Context-compaction mid-session caused worktree session handoff; resumed cleanly from written summary — dual-context resume workflow validated.
- `python-frontmatter` handles files with no `---` delimiters gracefully; used in `retag` and `rederive` write-back without special-casing.
- Typer's CliRunner catches unhandled exceptions → `exit_code=1` by default. Error-path tests pass without explicit `raise typer.Exit(1)` in each command.
- Test for `test_sonnet_flag_passes_upgrade_true` checks `call_args[1]` (kwargs dict), requiring `run_recipe` to be called with `upgrade=True` as a keyword argument — not positional.

---

## 2026-05-17 — Brainstorm → probe → G2 → Phase 2 Units 1-9 ship

**Branch:** `main` (local-only repo; no remote configured yet)
**Gates fired:** G1 (brainstorm: youtube-notes design, 56 decisions across 9 batches) · G2 (review of `~/.claude/plans/youtube-notes-implementation.md`, 4 personas, 44 raw findings → 29 auto-fixed + 4 user-decided + residual concerns surfaced) · G5 skipped on Units 1-9 commits (each TDD'd; G5 deferred — see Open items)

### What shipped

**Brainstorm-to-design** (commits `7ea3087`, `fff3a26`):
- 56 design decisions locked across 9 batches in `~/.claude/plans/youtube-notes-design.md`
- Recipes-as-data architecture, two-level auto-tagging, prompt caching as invariant, output split by artifact nature, deterministic-Python-renderer-not-LLM-emitted-HTML
- Visual style derived from user's two reference HTML files; codified as new "Recipe: Project Brief (Editorial)" in the global `visual-docs` skill

**Probe pipeline** (commit `fff3a26`):
- `scripts/probe_pipeline.py` (~540 lines): deterministic LLM-call → mistune → regex post-process pipeline replacing the agent-driven approach after 3 iterations skipped structural CSS requirements
- Produces editorial HTML for the Wyckoff trading course video (100 min, 17 chapters → 8 logical concept groupings, 96 clickable timestamps, 2 HTML tables, 1 mermaid, both link sections)
- `--render-only` flag for $0 CSS iteration from cached markdown
- Cost: ~$0.06 per generation

**G2 design-lock review** (response folded into the implementation plan):
- 4 personas in parallel (coherence + feasibility + scope-guardian + adversarial)
- 29 auto-fixes applied: Phase numbering glossary, module collapse (transcript/ → single file), Iterator → list, recipe shape (drop 4 unused fields + add output_role), prompt_version hash from system+template (not raw bytes), 90+ timestamps → ratio metric, 5% structural metric → explicit set, cost-cap projection function, state file per-video files, body-split regex
- 4 P0/P1 user decisions resolved: D11 validation NOW (not later); cost-cap halt+resumable; cassette-refresh in BACKLOG; typer locked
- G2 caught the load-bearing P0 (D11 cache invariant unverified) that probe-validated claims missed

**D11 cache validation spike** (commit `051df1d`):
- `scripts/probe_d11_cache.py`: empirical test of Fuel iX cache_control on /v1/chat/completions
- Result: ✅ ROUTE A WORKS. `cache_creation_input_tokens=35478` on call 1; `cache_read_input_tokens=35478` on call 2
- Cost model holds. No SDK switch needed.

**Phase 2 Units 1-9** (commits `c7ffd0e`, `61603bd`, `83965b0`):
- Foundation (Units 1-5): `fuelix.py` (15 tests), `filenames.py` (23), `cost.py` (15), `state.py` (14), `tagging.py` (19)
- Source + transcript (Units 6-9): `sources/__init__.py` (7), `sources/youtube.py` (9), `transcript.py` (9), `frontmatter_index.py` (11)
- Total new tests: 122 (15+23+15+14+19+7+9+9+11) + 1 real-API smoke skipped without env
- All commits include co-author tag; all pass `ruff check`

**Project paperwork** (commit `fff3a26` + this wrap):
- CLAUDE.md: tech stack locked, ruff convention, point at probe as canonical reference
- requirements-dev.txt: pytest, ruff, mistune, httpx, respx, python-frontmatter, typer
- docs/PRD.md: full decision extract from brainstorm + V12 empirical findings
- docs/EVALS.md: golden corpus spec; V12 learnings folded in (8K cap fine for logical-flow; ranges in timestamps; LLM ```-wrap defensive strip)
- docs/IDEAS.md: brainstorm-locked items promoted; deferred items have re-open triggers
- docs/BACKLOG.md: Phase 2/3/4 work units + 9 deferred items + monthly cassette-refresh
- docs/FAQ.md + docs/PROJECT-BRIEF.md + docs/architecture.md: synced this wrap

**Memories saved**:
- `feedback_parallel_haiku_for_substantive_markdown.md` (per user's standing instruction)
- `project_youtube_notes.md` (cold-start context for future sessions)
- `project_portfolio_tracking_system.md` (corrected path: `_program/` not `~/My Projects/`)

**Visual-docs skill** (global): new "Editorial" recipe added, scoped to PROJECT-BRIEF.md only; pointed at `scripts/probe_pipeline.py` as the canonical implementation. Other dark-theme recipes untouched.

### Tests at end of session

- 123 tests passing + 1 skipped (real-API smoke gated by `FUELIX_API_KEY`)
- `ruff check scripts/ tests/` clean
- Real-API smoke verified independently: `tests/test_fuelix.py::TestRealAPI::test_real_chat_smoke PASSED`

### Open items / parked

- **Phase 2 Units 10-18**: recipe loader, renderer (template + post_process), runner, CLI subcommands (video / playlist / batch / retag / rederive / status). 9 units; ~1-2 days focused work
- **G5 (`ce-review`) deferred on each Unit 1-9 commit**: each was TDD-driven with high test coverage but no adversarial code review fired pre-commit. Run `ce-review` on the cumulative diff `git diff 7ea3087..HEAD scripts/ tests/` at next session start before continuing
- **Remote not configured**: project is local-only. Push-to-GitHub flagged for a future session when user wants to make it public (LICENSE + .public-ready-checklist.md already in place)
- **Probe → recipe migration**: `scripts/probe_pipeline.py` will be deprecated once Unit 14 (`yt-notes video`) ships. The SYSTEM_PROMPT in the probe should be extracted into `recipes/notes.md` at Unit 10
- **Golden corpus build-out**: only the Wyckoff video exists. Add 4-6 more transcripts before Phase 2 acceptance gate's regression test can be meaningful

### Surprises / Learnings captured

1. **Agent-driven HTML generation hits a quality ceiling on complex visual specs.** 3 iterations of single-shot Haiku agents (v1/v2/v3) all skipped subset of the brief's structural CSS requirements (inverted-pyramid callouts, clickable timestamp wrapping, exact concept count). Cause: Haiku-reasoning agents skim long briefs. Fix: build deterministic Python pipeline with visual template as code; LLM only produces structured markdown. Captured the broader pattern as memory.

2. **Fuel iX's OpenAI-compatible endpoint honors Anthropic-style `cache_control` on structured content blocks.** Not documented prominently; required empirical validation. The 35K-token Wyckoff transcript created/read cleanly. Cost model holds — no SDK switch needed. Memory captured.

3. **G2 design-lock review caught the load-bearing P0 the probe missed.** "D11 prompt cache invariant" was claimed validated by the probe, but the probe sent flat OpenAI-style messages with no cache_control. Three personas converged on this. Spike before Unit 1 (not after) was the right call.

4. **The "5% structural metrics" acceptance criterion was unmeasurable until G2 forced explicit definition.** Replaced with: concept count ±2, workflow exact, table count exact, mermaid exact, timestamps within 10%, frontmatter exact. Lesson: tolerance metrics need operational definitions in the same edit that introduces them, not deferred to test-write time.

5. **LLM emits timestamp RANGES** `[mm:ss–mm:ss]` (en-dash), not just single points. Regex must handle both. Caught at V12 probe; folded into post-processor.

6. **Visual references > written specs for editorial design.** When asked to match the screenshot's chip+title+subtitle+intro+bullets pattern, the design clicked instantly once I had the example HTML files. The brainstorm's CSS-spec text alone wouldn't have produced the same outcome.



**Shipped:**
- Full project scaffold via `project-scaffold` skill
- CLAUDE.md with output-target open question explicitly flagged as an unresolved design decision
- EVALS.md pre-seeded with four-lane structure (output / system / agent / feedback)
- IDEAS.md pre-seeded with the four brainstorm focus-area buckets (transcript acquisition, summarization quality, output format, orchestration)
- `.portfolio.json` entry added so the project surfaces on the portfolio dashboard
- Scaffold plan locked at `~/.claude/plans/i-want-to-create-tender-cookie.md`

**Open items:**
- Step 2: invoke `brainstorm-to-design` to populate `~/.claude/plans/youtube-notes-design.md`
- All four focus areas open: transcript acquisition strategy, summarization model + chunking, output format + integration target (Obsidian vs. standalone), orchestration interface (CLI vs. n8n vs. web)
- Baseline cost-per-video not yet computed — must land before design lock

**Surprises / Learnings:**
- None yet — this is the scaffold session.

## Lean Wrap — 2026-05-21

### Shipped
- Phase 3.5 `drive-folder` CLI subcommand (PR #5 merged; cursor/phase-3-5-drive-folder-cli → main)
- G5 safe_auto fixes: test_drive_folder_missing_credentials (mirrors TestDriveCommand), strengthened assertions on failure-continue and cost-cap-exceeded paths
- Test suite: 307 collected, 306 pass, 1 skipped. Ruff clean.

### Ideas
- Cross-tool handoff substrate validated in pilot slice; feasibility + scope patterns captured for future Cursor slices
- Cost-cap semantic clarity: document asymmetry (per-video on `drive` vs. aggregate on `drive-folder`) in next phase docs

### Decisions / Choices Made
- G5 review via ce-review on PR #5: 9 personas, no P0/P1 blockers. P2 advisory items (cost-cap semantic, SESSION-LOG timestamp, dual-enforcement comment) logged to backlog.
- HANDOFF checklist ticked; safe_auto pattern validated on test coverage strengthening

### Next
- Phase 4 integration + streaming output backlog item
- Session-log sigil: add HH:MM tracking on next wrap

---

<!-- [Cursor/composer-2.5] 2026-05-21 — Phase 3.5 drive-folder CLI done. Tests: 306 passed; 1 skipped. Deviations resolved; HANDOFF ticked. -->
