# HANDOFF — Drive Ingestion E2E Validation Runbook (rclone)

**Type:** User-run validation (not a Cursor code slice)
**Date:** 2026-08-10 (supersedes the 2026-05-21 yt-dlp runbook — archived in `docs/SESSION-LOG.md`)
**Owner:** repo owner (user-led — requires an authorised rclone Drive remote)
**Scope:** Validate `yt-notes drive` end-to-end against one real Google Drive video

---

## Goal

Confirm Drive ingestion works against real Drive data:

`rclone backend copyid (OAuth remote) → ffmpeg audio → Fuel iX Whisper → LLM notes → file written`

Pass = notes file on disk, transcript quality acceptable, cost within expected range.
Fail = any unhandled exception or empty output.

### What changed from the previous runbook

The old runbook drove yt-dlp with Chrome cookies and told you to sign into Chrome first.
That path returned **HTTP 403** on corporate Workspace files because yt-dlp requests Drive's
*video playback* endpoint, which Workspace DLP policy blocks. rclone uses the ordinary
`files.get?alt=media` download API, which the same policy permits. **No Chrome session,
cookie extraction, or `--chrome-profile` flag is involved any more.**

---

## Pre-flight (one-time setup)

```bash
rclone version
rclone listremotes
```

You need at least one Drive remote. Confirm the one holding your files can see them —
this is the single most useful diagnostic, and it transfers nothing:

```bash
rclone backend copyid gdrive: <FILE_ID> /tmp/ --dry-run -v
```

Expect a line naming the file and its size. If you get a 403 or an empty result, the
remote's Google account cannot see that file — try another remote from `rclone listremotes`
rather than assuming a policy block.

Also confirm the Fuel iX key is live (Whisper and the LLM both need it):

```bash
fuelix-test
```

---

## Steps

### Step 1: Pick a target video

Any Drive video you can open in the browser, including a corporate Workspace recording.
Grab its file ID from the URL: `https://drive.google.com/file/d/<FILE_ID>/view`.

### Step 2: Run it

CLI:

```bash
yt-notes drive "https://drive.google.com/file/d/<FILE_ID>/view"
```

Add `--remote <name>` if the file lives on a non-default account.

Or via the UI at `http://localhost:8080` → **Google Drive** tab → SOURCE = **Drive link**,
selecting the right entry in the **Remote** dropdown.

### Step 3: What to expect

1. rclone resolves metadata via `--dry-run` (a second or two, transfers nothing)
2. rclone downloads the file (10–120s depending on size)
3. ffmpeg extracts 16 kHz mono MP3
4. Fuel iX Whisper transcribes it
5. The recipe runs and notes are written

---

## Pass / fail criteria

| Stage | Pass | Fail |
|---|---|---|
| Metadata resolve | Title and byte size reported; nothing downloaded | `DriveApiError` — rclone non-zero exit, timeout, or no object record |
| Download | Exactly one non-empty file in the temp dir | `DriveTranscriptError` — no output, multiple files, or zero bytes |
| Audio extract | MP3 produced | ffmpeg non-zero exit |
| Transcription | Segments returned with timings | Whisper HTTP error (401 = expired Fuel iX key) |
| Notes | `notes.md` + `notes.html` in the per-video folder | Empty or missing output |
| Duration | Frontmatter records a real duration | `duration_min: 0.0` — the Whisper-segment backfill regressed |

---

## Troubleshooting

**403 / permission denied from rclone.** Wrong account, not a policy block. Try each remote
from `rclone listremotes` with the `--dry-run` command above.

**"rclone returned no object metadata".** Exit 0 but nothing resolved — usually a file ID
the remote cannot see, a trashed file, or a Google Docs-native file (which has no byte size).

**Whisper HTTP 401 `Key Expired`.** The Fuel iX key aged out (90-day lifetime). Run
`fuelix-rotate`, update `~/.config/fuelix/state.json`, and restart the server so it picks up
the new value from the environment.

**`[generic] HTTP Error 404` naming a local path.** A local filesystem path was submitted
while SOURCE was on "Drive link". Guarded against since 2026-08-10 — if you see it again,
the guard in `_extract_file_id` regressed.
