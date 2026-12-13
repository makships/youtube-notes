"""Tests for scripts/index_writer.py — CSV index writer and Drive staging."""

from __future__ import annotations

import csv
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

from scripts.index_writer import (
    CSV_COLUMNS,
    _atomic_write_csv,
    _staging_filename,
    materialize_staging,
    update_index_for_video,
)
from scripts.state import StateStore

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_store(tmp_path: Path, job_id: str = "job-test") -> StateStore:
    return StateStore(root=tmp_path / "_state", job_id=job_id)


def _complete_video(
    store: StateStore,
    *,
    video_id: str,
    title: str = "Test Video",
    url: str | None = None,
    duration_min: float = 10.0,
    completed_at: str | None = None,
) -> None:
    """Mark a video started then completed in the store."""
    _url = url or f"https://www.youtube.com/watch?v={video_id}"
    store.mark_started(
        video_id=video_id,
        url=_url,
        duration_min=duration_min,
        title=title,
    )
    store.mark_completed(
        video_id=video_id,
        output_path=f"/tmp/{video_id}/notes.md",
        cost_usd=0.05,
    )
    if completed_at:
        # Patch completed_at directly for deterministic sort tests
        vs = store.get(video_id)
        vs.completed_at = completed_at
        store._atomic_write(store._path_for(video_id), vs.to_dict())  # noqa: SLF001


def _make_video_dir(output_dir: Path, video_id: str, title: str = "Test Video") -> Path:
    """Create a per-video directory with stub notes.html and transcript.md."""
    slug = "test-video"
    vid_dir = output_dir / f"{slug}__{video_id}"
    vid_dir.mkdir(parents=True, exist_ok=True)
    (vid_dir / "notes.html").write_text("<html>notes</html>", encoding="utf-8")
    (vid_dir / "transcript.md").write_text("# Transcript\n\nHello.", encoding="utf-8")
    # Write minimal notes.md with frontmatter
    notes_md = vid_dir / "notes.md"
    notes_md.write_text(
        f"---\nvideo_id: {video_id}\ntitle: {title}\nchannel: Test Channel\n"
        f"topic: trading\ntags:\n  - tag1\n  - tag2\npublished_date: 2024-01-15\n---\n\nBody.\n",
        encoding="utf-8",
    )
    return vid_dir


# ---------------------------------------------------------------------------
# 1. CSV column order
# ---------------------------------------------------------------------------


class TestCsvColumnsOrder:
    def test_csv_columns_order(self, tmp_path: Path) -> None:
        """The CSV header must match the spec exactly (11 columns, exact order)."""
        store = _make_store(tmp_path)
        output_dir = tmp_path / "output"
        output_dir.mkdir()
        _make_video_dir(output_dir, "abc1234567A")
        _complete_video(store, video_id="abc1234567A")

        update_index_for_video(state=store, video_id="abc1234567A", output_dir=output_dir)

        csv_path = output_dir / "_index.csv"
        assert csv_path.exists(), "_index.csv was not created"

        with open(csv_path, newline="", encoding="utf-8") as f:
            reader = csv.reader(f)
            header = next(reader)

        assert header == CSV_COLUMNS, f"Column mismatch: {header!r} != {CSV_COLUMNS!r}"
        assert len(header) == len(CSV_COLUMNS)

    def test_migrates_old_csv_with_retired_columns(self, tmp_path: Path) -> None:
        """Regression: an _index.csv with retired columns (e.g. notes_path) from a
        prior schema must be re-writable without raising ValueError."""
        output_dir = tmp_path / "output"
        output_dir.mkdir()
        # Write an old-shape CSV with the retired notes_path column
        old_csv = output_dir / "_index.csv"
        old_csv.write_text(
            "generated_at,video_id,title,channel,topic,tags,duration_min,published,age,notes_path\n"
            "2026-01-01 00:00,old11111111,Old Title,Chan,trading,a;b,10,2025-01-01,1 year,old.html\n",
            encoding="utf-8",
        )
        store = _make_store(tmp_path)
        _make_video_dir(output_dir, "new22222222B", title="New Title")
        _complete_video(store, video_id="new22222222B", title="New Title")
        # Should not raise: extras get stripped silently on rewrite.
        update_index_for_video(state=store, video_id="new22222222B", output_dir=output_dir)

        with open(old_csv, newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            header = reader.fieldnames
            rows = list(reader)
        assert "notes_path" not in header
        assert len(header) == len(CSV_COLUMNS)
        assert {r["video_id"] for r in rows} == {"old11111111", "new22222222B"}

    def test_notes_path_column_absent(self, tmp_path: Path) -> None:
        """notes_path column must not appear in the CSV (dropped in favour of Drive folder nav)."""
        store = _make_store(tmp_path)
        output_dir = tmp_path / "output"
        output_dir.mkdir()
        _make_video_dir(output_dir, "abc1234567A", title="Sample Video")
        _complete_video(store, video_id="abc1234567A", title="Sample Video")

        update_index_for_video(state=store, video_id="abc1234567A", output_dir=output_dir)

        with open(output_dir / "_index.csv", newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            row = next(reader)
        assert "notes_path" not in row, "notes_path column should not exist in CSV"


# ---------------------------------------------------------------------------
# 2. CSV upsert — same video written twice should produce one row
# ---------------------------------------------------------------------------


class TestCsvUpsert:
    def test_csv_upsert_updates_existing_row(self, tmp_path: Path) -> None:
        """Writing the same video_id twice should yield one row with the latest data."""
        store = _make_store(tmp_path)
        output_dir = tmp_path / "output"
        output_dir.mkdir()

        _make_video_dir(output_dir, "upsert1234A", title="Original Title")
        _complete_video(store, video_id="upsert1234A", title="Original Title")
        update_index_for_video(state=store, video_id="upsert1234A", output_dir=output_dir)

        # Patch the title in the state store to simulate a re-run
        vs = store.get("upsert1234A")
        vs.title = "Updated Title"
        store._atomic_write(store._path_for("upsert1234A"), vs.to_dict())  # noqa: SLF001

        update_index_for_video(state=store, video_id="upsert1234A", output_dir=output_dir)

        csv_path = output_dir / "_index.csv"
        with open(csv_path, newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))

        # Exactly one row for this video_id
        video_rows = [r for r in rows if r["video_id"] == "upsert1234A"]
        assert len(video_rows) == 1, f"Expected 1 row, got {len(video_rows)}"
        # Title is rendered as a HYPERLINK formula; check the visible label embedded in it.
        assert '"Updated Title"' in video_rows[0]["title"]
        assert video_rows[0]["title"].startswith("=HYPERLINK(")

    def test_csv_two_different_videos_produce_two_rows(self, tmp_path: Path) -> None:
        """Two distinct videos should produce two rows."""
        store = _make_store(tmp_path)
        output_dir = tmp_path / "output"
        output_dir.mkdir()

        for vid in ["video_alpha1A", "video_beta_1B"]:
            _make_video_dir(output_dir, vid)
            _complete_video(store, video_id=vid)
            update_index_for_video(state=store, video_id=vid, output_dir=output_dir)

        csv_path = output_dir / "_index.csv"
        with open(csv_path, newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))

        assert len(rows) == 2


# ---------------------------------------------------------------------------
# 3. CSV sorted descending by generated_at
# ---------------------------------------------------------------------------


class TestCsvSortedDesc:
    def test_csv_sorted_desc_by_generated_at(self, tmp_path: Path) -> None:
        """Rows must be sorted most-recent first."""
        store = _make_store(tmp_path)
        output_dir = tmp_path / "output"
        output_dir.mkdir()

        # Write three videos with known completed_at values
        video_dates = [
            ("sort_vid_001A", "2024-01-01 10:00"),
            ("sort_vid_002B", "2024-03-15 08:30"),
            ("sort_vid_003C", "2024-02-20 14:00"),
        ]
        for vid, _ in video_dates:
            _make_video_dir(output_dir, vid)

        for vid, dt_str in video_dates:
            # completed_at in ISO format with UTC timezone
            completed_at = (
                datetime.strptime(dt_str, "%Y-%m-%d %H:%M").replace(tzinfo=UTC).isoformat()
            )
            _complete_video(store, video_id=vid, completed_at=completed_at)
            update_index_for_video(state=store, video_id=vid, output_dir=output_dir)

        csv_path = output_dir / "_index.csv"
        with open(csv_path, newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))

        assert len(rows) == 3
        # Most recent (2024-03-15) first
        generated_ats = [r["generated_at"] for r in rows]
        assert generated_ats == sorted(generated_ats, reverse=True), (
            f"Rows not sorted desc: {generated_ats}"
        )
        assert rows[0]["video_id"] == "sort_vid_002B"  # 2024-03-15 is newest
        assert rows[-1]["video_id"] == "sort_vid_001A"  # 2024-01-01 is oldest


# ---------------------------------------------------------------------------
# 4. Flat filename pattern
# ---------------------------------------------------------------------------


class TestFlatFilenamePattern:
    def test_flat_filename_notes_html(self) -> None:
        fn = _staging_filename("2026-06-21", "Sample Course Title", "Zx9_Yw8-Vu7", "notes", "html")
        assert fn == "2026-06-21__sample-course-title__Zx9_Yw8-Vu7__notes.html"

    def test_flat_filename_transcript_md(self) -> None:
        fn = _staging_filename("2024-01-15", "My Video Title", "abc123DEFGH", "transcript", "md")
        assert fn == "2024-01-15__my-video-title__abc123DEFGH__transcript.md"

    def test_flat_filename_double_underscore_separator(self) -> None:
        fn = _staging_filename("2024-06-01", "Hello World", "vid_id12345", "notes", "html")
        # Segments separated by double underscores
        parts = fn.split("__")
        assert len(parts) == 4
        assert parts[0] == "2024-06-01"
        assert parts[2] == "vid_id12345"
        assert parts[3] == "notes.html"

    def test_flat_filename_special_chars_in_title(self) -> None:
        fn = _staging_filename(
            "2024-01-01", "How I Made $1M: A Story!", "xyzXYZ12345", "notes", "html"
        )
        # Slug should not contain special chars
        assert "$" not in fn
        assert ":" not in fn
        assert "!" not in fn


# ---------------------------------------------------------------------------
# 5. materialize_staging creates hard links
# ---------------------------------------------------------------------------


class TestMaterializeStaging:
    def test_materialize_staging_creates_hardlinks(self, tmp_path: Path) -> None:
        """Staging files should be hard links to the canonical source files."""
        output_dir = tmp_path / "output"
        output_dir.mkdir()

        vid1 = "hardlnk1234A"
        vid2 = "hardlnk5678B"
        dir1 = _make_video_dir(output_dir, vid1)
        dir2 = _make_video_dir(output_dir, vid2)

        materialize_staging(output_dir)

        staging_dir = output_dir / "_drive-staging"
        assert staging_dir.exists(), "_drive-staging directory not created"

        staging_files = list(staging_dir.iterdir())
        assert len(staging_files) > 0, "No staging files created"

        # Verify that at least one staging file is a hard link (same inode as source)
        found_notes_link = False
        found_transcript_link = False
        for sf in staging_files:
            if sf.name.endswith("notes.html"):
                src = dir1 / "notes.html" if vid1 in sf.name else dir2 / "notes.html"
                if src.exists():
                    assert sf.stat().st_ino == src.stat().st_ino, (
                        f"{sf.name} is not a hard link to {src}"
                    )
                    found_notes_link = True
            elif sf.name.endswith("transcript.md"):
                src = dir1 / "transcript.md" if vid1 in sf.name else dir2 / "transcript.md"
                if src.exists():
                    assert sf.stat().st_ino == src.stat().st_ino, (
                        f"{sf.name} is not a hard link to {src}"
                    )
                    found_transcript_link = True

        assert found_notes_link, "No hard-linked notes.html found"
        assert found_transcript_link, "No hard-linked transcript.md found"

    def test_materialize_staging_index_csv_linked(self, tmp_path: Path) -> None:
        """_index.csv in staging should be a hard link to the parent _index.csv."""
        output_dir = tmp_path / "output"
        output_dir.mkdir()
        _make_video_dir(output_dir, "csvlink12345")

        # Create a _index.csv
        csv_path = output_dir / "_index.csv"
        _atomic_write_csv(csv_path, [])

        materialize_staging(output_dir)

        staging_csv = output_dir / "_drive-staging" / "_index.csv"
        assert staging_csv.exists(), "_index.csv not linked into staging"
        assert staging_csv.stat().st_ino == csv_path.stat().st_ino, (
            "_index.csv staging is not a hard link to the parent _index.csv"
        )


# ---------------------------------------------------------------------------
# 6. materialize_staging removes stale files
# ---------------------------------------------------------------------------


class TestMaterializeStagingRemovesStale:
    def test_materialize_staging_removes_stale(self, tmp_path: Path) -> None:
        """Staging files for videos that no longer exist should be removed."""
        output_dir = tmp_path / "output"
        output_dir.mkdir()
        staging_dir = output_dir / "_drive-staging"
        staging_dir.mkdir()

        # Create a stale staging file (no corresponding video dir)
        stale = staging_dir / "2024-01-01__stale-video__ghost1234567__notes.html"
        stale.write_text("<html>stale</html>", encoding="utf-8")
        assert stale.exists()

        # Create one real video dir
        _make_video_dir(output_dir, "real_vid1234A")

        materialize_staging(output_dir)

        # Stale file should be gone
        assert not stale.exists(), "Stale staging file was not removed"

        # Real video's staging file should exist
        remaining = list(staging_dir.iterdir())
        real_staging = [f for f in remaining if "real_vid1234A" in f.name]
        assert len(real_staging) > 0, "Real video staging files not created"


# ---------------------------------------------------------------------------
# 7. sync_drive CLI — dry_run flag passed to rclone
# ---------------------------------------------------------------------------


class TestSyncDriveCommand:
    def test_sync_drive_command_dry_run(self, tmp_path: Path) -> None:
        """When --dry-run is passed, rclone should receive --dry-run in its argv."""
        from typer.testing import CliRunner

        from scripts.cli import app

        runner = CliRunner()

        fake_recipe_output_dir = str(tmp_path / "output")
        (tmp_path / "output" / "_drive-staging").mkdir(parents=True, exist_ok=True)

        captured_cmd: list[str] = []

        def fake_run(cmd, *args, **kwargs):
            captured_cmd.extend(cmd)
            result = MagicMock()
            result.returncode = 0
            result.stderr = ""
            return result

        with (
            patch("scripts.cli.materialize_staging"),
            patch("scripts.cli.subprocess.run", side_effect=fake_run),
            patch("scripts.cli._load_recipe_or_exit") as mock_recipe,
        ):
            mock_recipe.return_value = MagicMock(output_dir=fake_recipe_output_dir)
            result = runner.invoke(app, ["sync-drive", "--dry-run"])

        assert "--dry-run" in captured_cmd, f"--dry-run not in rclone command: {captured_cmd}"
        assert result.exit_code == 0, f"CLI exited with {result.exit_code}: {result.output}"

    def test_sync_drive_command_no_dry_run_by_default(self, tmp_path: Path) -> None:
        """Without --dry-run, rclone should NOT receive --dry-run."""
        from typer.testing import CliRunner

        from scripts.cli import app

        runner = CliRunner()
        fake_recipe_output_dir = str(tmp_path / "output")
        (tmp_path / "output" / "_drive-staging").mkdir(parents=True, exist_ok=True)

        captured_cmd: list[str] = []

        def fake_run(cmd, *args, **kwargs):
            captured_cmd.extend(cmd)
            result = MagicMock()
            result.returncode = 0
            result.stderr = ""
            return result

        with (
            patch("scripts.cli.materialize_staging"),
            patch("scripts.cli.subprocess.run", side_effect=fake_run),
            patch("scripts.cli._load_recipe_or_exit") as mock_recipe,
        ):
            mock_recipe.return_value = MagicMock(output_dir=fake_recipe_output_dir)
            result = runner.invoke(app, ["sync-drive"])

        assert "--dry-run" not in captured_cmd, "--dry-run should not be in rclone command"
        assert result.exit_code == 0, f"CLI exited with {result.exit_code}: {result.output}"


# ---------------------------------------------------------------------------
# 8. sync_drive CLI — missing rclone exits 1 with friendly message
# ---------------------------------------------------------------------------


class TestSyncDriveMissingRclone:
    def test_sync_drive_command_missing_rclone(self, tmp_path: Path) -> None:
        """When rclone is not installed, CLI exits 1 with a friendly install message."""
        from typer.testing import CliRunner

        from scripts.cli import app

        runner = CliRunner()
        fake_recipe_output_dir = str(tmp_path / "output")
        (tmp_path / "output" / "_drive-staging").mkdir(parents=True, exist_ok=True)

        with (
            patch("scripts.cli.materialize_staging"),
            patch("scripts.cli.subprocess.run", side_effect=FileNotFoundError("rclone not found")),
            patch("scripts.cli._load_recipe_or_exit") as mock_recipe,
        ):
            mock_recipe.return_value = MagicMock(output_dir=fake_recipe_output_dir)
            result = runner.invoke(app, ["sync-drive"])

        assert result.exit_code == 1, f"Expected exit 1, got {result.exit_code}"
        assert "rclone" in result.output.lower() or "rclone" in (result.stderr or "").lower(), (
            f"Expected rclone mention in output: {result.output!r}"
        )


# ---------------------------------------------------------------------------
# 9. Age formatter
# ---------------------------------------------------------------------------


class TestFormatAge:
    def test_age_days_only_under_one_month(self) -> None:
        from scripts.index_writer import _format_age

        now = datetime(2026, 6, 21, tzinfo=UTC)
        assert _format_age("2026-06-15", now=now) == "6 days"
        assert _format_age("2026-06-20", now=now) == "1 day"  # singular
        assert _format_age("2026-05-23", now=now) == "29 days"

    def test_age_months_between_one_and_twelve(self) -> None:
        from scripts.index_writer import _format_age

        now = datetime(2026, 6, 21, tzinfo=UTC)
        assert _format_age("2025-12-30", now=now) == "5 months"
        assert _format_age("2026-05-15", now=now) == "1 month"  # singular
        assert _format_age("2025-09-01", now=now) == "9 months"

    def test_age_years_with_and_without_months(self) -> None:
        from scripts.index_writer import _format_age

        now = datetime(2026, 6, 21, tzinfo=UTC)
        assert _format_age("2025-06-21", now=now) == "1 year"  # exact year
        assert _format_age("2024-06-21", now=now) == "2 years"
        assert _format_age("2024-03-21", now=now) == "2 years 3 months"

    def test_age_empty_unknown_invalid(self) -> None:
        from scripts.index_writer import _format_age

        now = datetime(2026, 6, 21, tzinfo=UTC)
        assert _format_age("", now=now) == ""
        assert _format_age("unknown", now=now) == ""
        assert _format_age("not-a-date", now=now) == ""

    def test_age_future_dates_render_empty(self) -> None:
        from scripts.index_writer import _format_age

        now = datetime(2026, 6, 21, tzinfo=UTC)
        assert _format_age("2027-01-01", now=now) == ""


# ---------------------------------------------------------------------------
# 10. HYPERLINK title formula
# ---------------------------------------------------------------------------


class TestHyperlinkTitle:
    def test_basic_hyperlink_formula(self) -> None:
        from scripts.index_writer import _hyperlink_title

        out = _hyperlink_title("My Video", "https://www.youtube.com/watch?v=abc")
        assert out == '=HYPERLINK("https://www.youtube.com/watch?v=abc","My Video")'

    def test_double_quotes_in_title_escaped(self) -> None:
        from scripts.index_writer import _hyperlink_title

        # Sheets escapes internal quotes by doubling them.
        out = _hyperlink_title('Why "I" love trading', "https://example.com")
        assert '""I""' in out

    def test_empty_title_returns_empty(self) -> None:
        from scripts.index_writer import _hyperlink_title

        assert _hyperlink_title("", "https://x") == ""

    def test_empty_url_falls_back_to_plain_title(self) -> None:
        from scripts.index_writer import _hyperlink_title

        assert _hyperlink_title("Plain Title", "") == "Plain Title"


# ---------------------------------------------------------------------------
# 11. rebuild-index CLI backfill
# ---------------------------------------------------------------------------


class TestRebuildIndex:
    def test_rebuild_index_backfills_completed_videos(self, tmp_path: Path, monkeypatch) -> None:
        """rebuild-index walks _state/<job_id>/ and writes one row per completed video."""
        from typer.testing import CliRunner

        from scripts.cli import app

        # Set up two job dirs each with one completed video
        state_root = tmp_path / "_state"
        output_dir = tmp_path / "output"
        output_dir.mkdir()

        for job_id, vid in [("jobA", "videoAAAAAAA"), ("jobB", "videoBBBBBBB")]:
            store = StateStore(root=state_root, job_id=job_id)
            _make_video_dir(output_dir, vid, title=f"Title for {vid}")
            _complete_video(store, video_id=vid, title=f"Title for {vid}")

        # Monkeypatch the recipe loader so the command resolves output_dir to our tmp path
        monkeypatch.setattr(
            "scripts.cli._load_recipe_or_exit",
            lambda _name: MagicMock(output_dir=str(output_dir)),
        )

        runner = CliRunner()
        result = runner.invoke(app, ["rebuild-index", "--state-root", str(state_root)])

        assert result.exit_code == 0, f"CLI exited with {result.exit_code}: {result.output}"
        assert "2 completed-video" in result.output

        with open(output_dir / "_index.csv", newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        assert len(rows) == 2
        assert {r["video_id"] for r in rows} == {"videoAAAAAAA", "videoBBBBBBB"}

    def test_rebuild_index_missing_state_root_exits_1(self, tmp_path: Path, monkeypatch) -> None:
        from typer.testing import CliRunner

        from scripts.cli import app

        monkeypatch.setattr(
            "scripts.cli._load_recipe_or_exit",
            lambda _name: MagicMock(output_dir=str(tmp_path / "output")),
        )
        runner = CliRunner()
        result = runner.invoke(
            app, ["rebuild-index", "--state-root", str(tmp_path / "nonexistent")]
        )
        assert result.exit_code == 1

    def test_rebuild_index_includes_skipped_videos(self, tmp_path: Path, monkeypatch) -> None:
        """rebuild-index must include SKIPPED videos alongside COMPLETED ones."""
        from typer.testing import CliRunner

        from scripts.cli import app

        state_root = tmp_path / "_state"
        output_dir = tmp_path / "output"
        output_dir.mkdir()

        store = StateStore(root=state_root, job_id="job-mixed")

        # One COMPLETED video
        _make_video_dir(output_dir, "completedAAA", title="Completed Video")
        _complete_video(store, video_id="completedAAA", title="Completed Video")

        # One SKIPPED video (re-submission of an already-existing URL)
        _make_video_dir(output_dir, "skippedBBBBB", title="Skipped Video")
        store.mark_skipped(
            video_id="skippedBBBBB",
            url="https://www.youtube.com/watch?v=skippedBBBBB",
            title="Skipped Video",
            duration_min=15.0,
            output_path=str(output_dir / "test-video__skippedBBBBB" / "notes.md"),
        )

        monkeypatch.setattr(
            "scripts.cli._load_recipe_or_exit",
            lambda _name: MagicMock(output_dir=str(output_dir)),
        )

        runner = CliRunner()
        result = runner.invoke(app, ["rebuild-index", "--state-root", str(state_root)])

        assert result.exit_code == 0, f"CLI exited with {result.exit_code}: {result.output}"
        assert "2 completed-video" in result.output

        with open(output_dir / "_index.csv", newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        assert len(rows) == 2
        assert {r["video_id"] for r in rows} == {"completedAAA", "skippedBBBBB"}


# ---------------------------------------------------------------------------
# PDF mirror + notes_pdf column
# ---------------------------------------------------------------------------


class TestNotesPdf:
    def test_pdf_hard_linked_into_staging(self, tmp_path: Path) -> None:
        output_dir = tmp_path / "output"
        output_dir.mkdir()
        vid_dir = _make_video_dir(output_dir, "pdfvid12345A")
        (vid_dir / "notes.pdf").write_bytes(b"%PDF-1.4 stub")

        materialize_staging(output_dir)

        pdfs = list((output_dir / "_drive-staging").glob("*__pdfvid12345A__notes.pdf"))
        assert len(pdfs) == 1
        assert pdfs[0].stat().st_ino == (vid_dir / "notes.pdf").stat().st_ino

    def test_missing_pdf_is_skipped_and_stale_pdf_removed(self, tmp_path: Path) -> None:
        output_dir = tmp_path / "output"
        output_dir.mkdir()
        vid_dir = _make_video_dir(output_dir, "pdfvid12345A")
        (vid_dir / "notes.pdf").write_bytes(b"%PDF-1.4 stub")
        materialize_staging(output_dir)
        (vid_dir / "notes.pdf").unlink()

        materialize_staging(output_dir)

        assert not list((output_dir / "_drive-staging").glob("*notes.pdf"))

    def _pdf_cell(self, tmp_path: Path, *, local_pdf: bool) -> str:
        output_dir = tmp_path / "output"
        output_dir.mkdir()
        vid_dir = _make_video_dir(output_dir, "pdfvid12345A", title="Sample Video")
        if local_pdf:
            (vid_dir / "notes.pdf").write_bytes(b"%PDF-1.4 stub")
        store = _make_store(tmp_path)
        _complete_video(store, video_id="pdfvid12345A", title="Sample Video")
        update_index_for_video(state=store, video_id="pdfvid12345A", output_dir=output_dir)
        with open(output_dir / "_index.csv", newline="", encoding="utf-8") as f:
            return next(csv.DictReader(f))["notes_pdf"]

    def test_no_pdf_link_when_no_local_pdf(self, tmp_path: Path) -> None:
        """--no-pdf, no Chrome, or a legacy video: nothing will be mirrored, so no link."""
        assert self._pdf_cell(tmp_path, local_pdf=False) == ""

    def test_pdf_link_before_staging_exists(self, tmp_path: Path) -> None:
        """The local PDF is enough; the staging copy is not required at index time."""
        cell = self._pdf_cell(tmp_path, local_pdf=True)
        assert not (tmp_path / "output" / "_drive-staging").exists()
        assert cell.startswith('=HYPERLINK("https://drive.google.com/')
        assert "sample-video" in cell and "pdfvid12345A__notes.pdf" in cell

    def test_notes_pdf_column_is_last(self, tmp_path: Path) -> None:
        output_dir = tmp_path / "output"
        output_dir.mkdir()
        _make_video_dir(output_dir, "pdfvid12345A", title="Sample Video")
        store = _make_store(tmp_path)
        _complete_video(store, video_id="pdfvid12345A", title="Sample Video")

        update_index_for_video(state=store, video_id="pdfvid12345A", output_dir=output_dir)

        with open(output_dir / "_index.csv", newline="", encoding="utf-8") as f:
            row = next(csv.DictReader(f))
        assert CSV_COLUMNS[-1] == "notes_pdf"
        assert "notes_pdf" in row

    def test_old_csv_without_notes_pdf_column_migrates(self, tmp_path: Path) -> None:
        output_dir = tmp_path / "output"
        output_dir.mkdir()
        (output_dir / "_index.csv").write_text(
            "generated_at,video_id,title,channel,topic,tags,duration_min,published,age\n"
            "2026-01-01 00:00,old11111111,Old Title,Chan,trading,a;b,10,2025-01-01,1 year\n",
            encoding="utf-8",
        )
        new_dir = _make_video_dir(output_dir, "new22222222B", title="New Title")
        (new_dir / "notes.pdf").write_bytes(b"%PDF-1.4 stub")
        store = _make_store(tmp_path)
        _complete_video(store, video_id="new22222222B", title="New Title")

        update_index_for_video(state=store, video_id="new22222222B", output_dir=output_dir)

        with open(output_dir / "_index.csv", newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            assert reader.fieldnames == CSV_COLUMNS
            rows = {r["video_id"]: r for r in reader}
        assert rows["old11111111"]["notes_pdf"] == ""
        assert rows["old11111111"]["title"] == "Old Title"
        assert rows["new22222222B"]["notes_pdf"] != ""
