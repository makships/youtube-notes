# Drive Sync

Mirror your generated notes to Google Drive for access anywhere, with automatic
Google Sheets conversion of the index CSV.

## One-time setup

1. **Install rclone**

   ```bash
   brew install rclone
   ```

2. **Configure a Google Drive remote named `gdrive-personal`**

   The default remote name is `gdrive-personal` so it never collides with a work
   or shared `gdrive:` remote you may already have configured.

   ```bash
   rclone config create gdrive-personal drive scope=drive
   ```

   This opens a browser; sign in to your personal Google account and click
   "Allow". The OAuth token is saved to `~/.config/rclone/rclone.conf`.

3. **Create the target folder in Drive**

   The default destination is `gdrive-personal:youtube-notes`. `yt-notes
   sync-drive` will create it automatically on first run if missing, or you
   can pre-create it via:

   ```bash
   rclone mkdir gdrive-personal:youtube-notes
   ```

## Usage

```bash
# Preview what would be synced (no files moved)
yt-notes sync-drive --dry-run

# Sync to the default remote (gdrive-personal:youtube-notes)
yt-notes sync-drive

# Sync to a different remote/folder
yt-notes sync-drive --remote "gdrive:My Notes/YouTube"
```

## What lands in Drive

The command syncs `<output_dir>/_drive-staging/` to Drive. Contents:

| File pattern | Description |
|---|---|
| `<date>__<slug>__<vid>__notes.html` | Rendered notes (HTML, opens in Drive) |
| `<date>__<slug>__<vid>__transcript.md` | Raw timestamped transcript |
| `<date>__<slug>__<vid>__notes.pdf` | Print copy of the notes (diagram on a landscape first page); present only when `notes.pdf` was exported |
| `_index.csv` | Auto-converts to Google Sheets on first sync |

**Google Sheets**: the first time `_index.csv` syncs, Drive automatically offers
to import it as a Sheet (via `--drive-import-formats csv`). After that, re-syncs
update the same Sheet. The sheet has 10 columns:
`generated_at, video_id, title, channel, topic, tags, duration_min, published, age,
notes_pdf`. `notes_pdf` links to a Drive search for the mirrored PDF and is blank
when the video has no local `notes.pdf` (`--no-pdf`, Chrome not found, or notes made
before PDF export existed). Older CSVs without the column migrate on the next write.
Rows are sorted most-recent first.

## What does NOT sync

- `assets/` subdirectories (screenshot PNGs) — excluded via `--exclude assets/**`
- Local-only `notes.md` files — the MD source stays local; only `.html` goes to Drive
- `_state/` — job state metadata is never synced
