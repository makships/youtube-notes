"""Tests for scripts/cli.py — Typer CLI with 6 commands: video, playlist, batch, retag, rederive, status."""

import json
import sys
from pathlib import Path
from unittest import mock

import pytest
from typer.testing import CliRunner

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.cli import app
from scripts.recipes.loader import Recipe
from scripts.recipes.runner import RecipeResult
from scripts.sources import TranscriptSegment, VideoRef

runner = CliRunner()


def _make_video_ref(video_id="abc123", url="https://www.youtube.com/watch?v=abc123") -> VideoRef:
    return VideoRef(
        video_id=video_id,
        url=url,
        title="Test Video",
        channel="Test Channel",
        channel_handle="@testchannel",
        published_date="2024-01-15",
        duration_min=30.0,
        description="Test description.",
        source_kind="youtube",
    )


def _make_recipe(name="notes", prompt_version="abc1234") -> Recipe:
    return Recipe(
        name=name,
        model="claude-haiku-4-5-20251001",
        upgrade_model="claude-sonnet-4-6",
        output_dir="/tmp/notes",
        filename_pattern="{published_date}-{video_id}-{slug}.md",
        cache_transcript=True,
        emits_tags=True,
        max_output_tokens=2000,
        system_prompt="You are a helpful assistant.",
        user_template="Summarize this: {transcript}",
        prompt_version=prompt_version,
    )


def _make_recipe_result(cost_usd=0.025, model_used="claude-haiku-4-5-20251001") -> RecipeResult:
    return RecipeResult(
        markdown="# Summary\n\nThis is a test summary.",
        normalized_tags={"topic": "ai", "tags": ["llm"]},
        model_used=model_used,
        cost_usd=cost_usd,
        prompt_version="abc1234",
    )


class TestVideoCommand:
    def test_video_command_success(self):
        with (
            mock.patch("scripts.cli.YouTubeUrlSource") as mock_src,
            mock.patch("scripts.cli._process_video") as mock_process,
            mock.patch("scripts.cli.load_recipe") as mock_load,
        ):
            mock_src_inst = mock.MagicMock()
            mock_src.return_value = mock_src_inst
            mock_src_inst.video_id = "abc123"
            mock_src_inst.enumerate.return_value = [_make_video_ref()]

            mock_process.return_value = 0.025
            mock_load.return_value = _make_recipe()

            result = runner.invoke(app, ["video", "https://www.youtube.com/watch?v=abc123"])

            assert result.exit_code == 0
            assert "done" in result.output

    def test_video_command_bad_recipe(self):
        with (
            mock.patch("scripts.cli.YouTubeUrlSource"),
            mock.patch("scripts.cli.load_recipe") as mock_load,
        ):
            mock_load.side_effect = FileNotFoundError()

            result = runner.invoke(
                app,
                [
                    "video",
                    "https://www.youtube.com/watch?v=abc123",
                    "--recipe",
                    "nonexistent",
                ],
            )

            assert result.exit_code == 1
            assert "error" in result.output


class TestPlaylistCommand:
    def test_playlist_command_success(self):
        with (
            mock.patch("scripts.cli.YouTubePlaylistUrlSource") as mock_src,
            mock.patch("scripts.cli._process_video") as mock_process,
            mock.patch("scripts.cli.load_recipe") as mock_load,
        ):
            mock_src_inst = mock.MagicMock()
            mock_src.return_value = mock_src_inst
            mock_src_inst.playlist_id = "PLtest"
            mock_src_inst.enumerate.return_value = [_make_video_ref()]

            mock_process.return_value = 0.025
            mock_load.return_value = _make_recipe()

            result = runner.invoke(
                app, ["playlist", "https://www.youtube.com/playlist?list=PLtest"]
            )

            assert result.exit_code == 0

    def test_playlist_command_max_videos(self):
        with (
            mock.patch("scripts.cli.YouTubePlaylistUrlSource") as mock_src,
            mock.patch("scripts.cli._process_video") as mock_process,
            mock.patch("scripts.cli.load_recipe") as mock_load,
        ):
            mock_src_inst = mock.MagicMock()
            mock_src.return_value = mock_src_inst
            mock_src_inst.playlist_id = "PLtest"

            videos = [_make_video_ref(f"vid{i}") for i in range(5)]
            mock_src_inst.enumerate.return_value = videos

            mock_process.return_value = 0.01
            mock_load.return_value = _make_recipe()

            result = runner.invoke(
                app,
                [
                    "playlist",
                    "https://www.youtube.com/playlist?list=PLtest",
                    "--max-videos",
                    "1",
                ],
            )

            assert result.exit_code == 0
            assert mock_process.call_count == 1


class TestBatchCommand:
    def test_batch_command_success(self, tmp_path):
        url_file = tmp_path / "urls.txt"
        url_file.write_text(
            "https://www.youtube.com/watch?v=vid1\nhttps://www.youtube.com/watch?v=vid2\n"
        )

        with (
            mock.patch("scripts.cli.YouTubeUrlSource") as mock_src_class,
            mock.patch("scripts.cli._process_video") as mock_process,
            mock.patch("scripts.cli.load_recipe") as mock_load,
        ):
            mock_src_inst = mock.MagicMock()
            mock_src_class.return_value = mock_src_inst
            mock_src_inst.enumerate.return_value = [_make_video_ref()]

            mock_process.return_value = 0.025
            mock_load.return_value = _make_recipe()

            result = runner.invoke(app, ["batch", str(url_file)])

            assert result.exit_code == 0

    def test_batch_command_missing_file(self):
        result = runner.invoke(app, ["batch", "/nonexistent/file.txt"])

        assert result.exit_code == 1
        assert "error" in result.output

    def test_batch_command_skips_comments(self, tmp_path):
        url_file = tmp_path / "urls.txt"
        url_file.write_text(
            "# This is a comment\nhttps://www.youtube.com/watch?v=vid1\n# Another comment\n"
        )

        with (
            mock.patch("scripts.cli.YouTubeUrlSource") as mock_src_class,
            mock.patch("scripts.cli._process_video") as mock_process,
            mock.patch("scripts.cli.load_recipe") as mock_load,
        ):
            mock_src_inst = mock.MagicMock()
            mock_src_class.return_value = mock_src_inst
            mock_src_inst.enumerate.return_value = [_make_video_ref()]

            mock_process.return_value = 0.01
            mock_load.return_value = _make_recipe()

            result = runner.invoke(app, ["batch", str(url_file)])

            assert result.exit_code == 0
            assert mock_src_class.call_count == 1


class TestRetagCommand:
    def test_retag_requires_all_or_where(self):
        result = runner.invoke(app, ["retag"])

        assert result.exit_code == 1
        assert "error" in result.output

    def test_retag_with_all_flag(self):
        with (
            mock.patch("scripts.cli.iter_notes") as mock_iter,
            mock.patch("scripts.cli.enforce"),
        ):
            mock_iter.return_value = []

            result = runner.invoke(app, ["retag", "--all"])

            assert result.exit_code == 0


class TestRederiveCommand:
    def test_rederive_requires_recipe(self):
        result = runner.invoke(app, ["rederive"])

        assert result.exit_code != 0

    def test_rederive_skips_current_version(self):
        test_notes = [
            (
                Path("/tmp/note1.md"),
                {
                    "video_id": "vid1",
                    "source": "https://www.youtube.com/watch?v=vid1",
                    "title": "Test",
                    "channel": "Test Channel",
                    "channel_handle": "@test",
                    "published_date": "2024-01-01",
                    "duration_min": 30.0,
                    "prompt_version": "notes-abc1234",
                },
            )
        ]

        with (
            mock.patch("scripts.cli.iter_notes") as mock_iter,
            mock.patch("scripts.cli.load_recipe") as mock_load,
        ):
            mock_iter.return_value = test_notes
            mock_load.return_value = _make_recipe(name="notes", prompt_version="abc1234")

            result = runner.invoke(app, ["rederive", "--recipe", "notes"])

            assert result.exit_code == 0
            assert "skip" in result.output


class TestStatusCommand:
    def test_status_no_state(self):
        result = runner.invoke(app, ["status", "--state-root", "/tmp/nonexistent_state_xyz"])

        assert result.exit_code == 0
        assert "no state found" in result.output

    def test_status_counts(self, tmp_path):
        state_dir = tmp_path / "_state"
        state_dir.mkdir()

        (state_dir / "completed1.json").write_text(json.dumps({"status": "completed"}))
        (state_dir / "completed2.json").write_text(json.dumps({"status": "completed"}))
        (state_dir / "failed1.json").write_text(json.dumps({"status": "failed"}))

        result = runner.invoke(app, ["status", "--state-root", str(state_dir)])

        assert result.exit_code == 0
        assert "completed" in result.output
        assert "failed" in result.output


class TestVideoCommandIntegration:
    def test_video_command_with_output_dir(self):
        with (
            mock.patch("scripts.cli.YouTubeUrlSource") as mock_src,
            mock.patch("scripts.cli._process_video") as mock_process,
            mock.patch("scripts.cli.load_recipe") as mock_load,
        ):
            mock_src_inst = mock.MagicMock()
            mock_src.return_value = mock_src_inst
            mock_src_inst.video_id = "abc123"
            mock_src_inst.enumerate.return_value = [_make_video_ref()]

            mock_process.return_value = 0.025
            mock_load.return_value = _make_recipe()

            result = runner.invoke(
                app,
                [
                    "video",
                    "https://www.youtube.com/watch?v=abc123",
                    "--output-dir",
                    "/tmp/notes",
                ],
            )

            assert result.exit_code == 0
            call_kwargs = mock_process.call_args[1]
            assert call_kwargs["output_dir"] == Path("/tmp/notes")


class TestPlaylistCommandIntegration:
    def test_playlist_resume_calls_reconcile(self):
        with (
            mock.patch("scripts.cli.YouTubePlaylistUrlSource") as mock_src,
            mock.patch("scripts.cli.StateStore") as mock_store_class,
            mock.patch("scripts.cli._process_video"),
            mock.patch("scripts.cli.load_recipe") as mock_load,
        ):
            mock_src_inst = mock.MagicMock()
            mock_src.return_value = mock_src_inst
            mock_src_inst.playlist_id = "PLtest"
            mock_src_inst.enumerate.return_value = []

            mock_store_inst = mock.MagicMock()
            mock_store_class.return_value = mock_store_inst

            mock_load.return_value = _make_recipe()

            result = runner.invoke(
                app,
                [
                    "playlist",
                    "https://www.youtube.com/playlist?list=PLtest",
                    "--resume",
                ],
            )

            assert result.exit_code == 0
            mock_store_inst.reconcile_interrupted.assert_called_once()


class TestBatchCommandIntegration:
    def test_batch_command_handles_multiple_videos_per_url(self, tmp_path):
        url_file = tmp_path / "urls.txt"
        url_file.write_text("https://www.youtube.com/watch?v=vid1\n")

        with (
            mock.patch("scripts.cli.YouTubeUrlSource") as mock_src_class,
            mock.patch("scripts.cli._process_video") as mock_process,
            mock.patch("scripts.cli.load_recipe") as mock_load,
        ):
            mock_src_inst = mock.MagicMock()
            mock_src_class.return_value = mock_src_inst
            mock_src_inst.enumerate.return_value = [
                _make_video_ref("vid1"),
                _make_video_ref("vid2"),
            ]

            mock_process.return_value = 0.025
            mock_load.return_value = _make_recipe()

            result = runner.invoke(app, ["batch", str(url_file)])

            assert result.exit_code == 0
            assert mock_process.call_count == 2


class TestRederiveIntegration:
    def test_rederive_with_force_flag(self):
        test_notes = [
            (
                Path("/tmp/note1.md"),
                {
                    "video_id": "vid1",
                    "source": "https://www.youtube.com/watch?v=vid1",
                    "title": "Test",
                    "channel": "Test Channel",
                    "channel_handle": "@test",
                    "published_date": "2024-01-01",
                    "duration_min": 30.0,
                    "prompt_version": "notes-abc1234",
                },
            )
        ]

        with (
            mock.patch("scripts.cli.iter_notes") as mock_iter,
            mock.patch("scripts.cli.load_recipe") as mock_load,
            mock.patch("scripts.cli.fetch_transcript") as mock_fetch,
            mock.patch("scripts.cli._generate") as mock_gen,
            mock.patch("pathlib.Path.write_text"),
        ):
            mock_iter.return_value = test_notes
            mock_load.return_value = _make_recipe(name="notes", prompt_version="abc1234")
            mock_fetch.return_value = [TranscriptSegment(start=0.0, duration=5.0, text="Hello.")]
            mock_gen.return_value = (_make_recipe_result(), None, None)

            result = runner.invoke(app, ["rederive", "--recipe", "notes", "--force"])

            assert result.exit_code == 0


class TestCliOutputFormat:
    def test_video_command_output_format(self):
        with (
            mock.patch("scripts.cli.YouTubeUrlSource") as mock_src,
            mock.patch("scripts.cli._process_video") as mock_process,
            mock.patch("scripts.cli.load_recipe") as mock_load,
        ):
            mock_src_inst = mock.MagicMock()
            mock_src.return_value = mock_src_inst
            mock_src_inst.video_id = "abc123"
            mock_src_inst.enumerate.return_value = [_make_video_ref()]

            mock_process.return_value = 0.025
            mock_load.return_value = _make_recipe()

            result = runner.invoke(app, ["video", "https://www.youtube.com/watch?v=abc123"])

            assert "done" in result.output
            assert "total=" in result.output

    def test_batch_command_output_format(self, tmp_path):
        url_file = tmp_path / "urls.txt"
        url_file.write_text("https://www.youtube.com/watch?v=vid1\n")

        with (
            mock.patch("scripts.cli.YouTubeUrlSource") as mock_src_class,
            mock.patch("scripts.cli._process_video") as mock_process,
            mock.patch("scripts.cli.load_recipe") as mock_load,
        ):
            mock_src_inst = mock.MagicMock()
            mock_src_class.return_value = mock_src_inst
            mock_src_inst.enumerate.return_value = [_make_video_ref()]

            mock_process.return_value = 0.025
            mock_load.return_value = _make_recipe()

            result = runner.invoke(app, ["batch", str(url_file)])

            assert "done" in result.output
            assert "total=" in result.output


class TestVideoDir:
    def test_creates_slug_folder_when_none_exists(self, tmp_path):
        from scripts.cli import _video_dir

        video = _make_video_ref(video_id="Zx9_Yw8-Vu7")
        d = _video_dir(video, tmp_path)
        assert d == tmp_path / "test-video__Zx9_Yw8-Vu7"

    def test_reuses_existing_folder_with_same_video_id_different_slug(self, tmp_path):
        """If any tool already made a folder for this video_id (under a different
        slug), reuse it instead of creating a second folder."""
        from scripts.cli import _video_dir

        # Simulate the Hammerspoon-created folder: raw title, different slug.
        existing = tmp_path / "Sample Course Title __Zx9_Yw8-Vu7"
        existing.mkdir()

        video = _make_video_ref(video_id="Zx9_Yw8-Vu7")  # slug would be "test-video"
        d = _video_dir(video, tmp_path)
        assert d == existing

    def test_prefers_folder_containing_notes_md_when_multiple_match(self, tmp_path):
        """When duplicates exist, prefer the pipeline's own folder (has notes.md)."""
        from scripts.cli import _video_dir

        manual = tmp_path / "Manual Folder __Zx9_Yw8-Vu7"
        manual.mkdir()
        pipeline = tmp_path / "test-video__Zx9_Yw8-Vu7"
        pipeline.mkdir()
        (pipeline / "notes.md").write_text("existing notes")

        video = _make_video_ref(video_id="Zx9_Yw8-Vu7")
        d = _video_dir(video, tmp_path)
        assert d == pipeline

    def test_no_match_for_different_video_id(self, tmp_path):
        from scripts.cli import _video_dir

        (tmp_path / "other__DIFFERENTID01").mkdir()
        video = _make_video_ref(video_id="Zx9_Yw8-Vu7")
        d = _video_dir(video, tmp_path)
        assert d == tmp_path / "test-video__Zx9_Yw8-Vu7"


class TestErrorHandling:
    def test_batch_command_with_invalid_file_path(self):
        result = runner.invoke(app, ["batch", ""])

        assert result.exit_code == 1

    def test_video_command_with_empty_url(self):
        result = runner.invoke(app, ["video", ""])

        assert result.exit_code != 0


class TestStateIntegration:
    def test_video_command_creates_state(self):
        with (
            mock.patch("scripts.cli.YouTubeUrlSource") as mock_src,
            mock.patch("scripts.cli._process_video") as mock_process,
            mock.patch("scripts.cli.load_recipe") as mock_load,
            mock.patch("scripts.cli.StateStore") as mock_store_class,
        ):
            mock_src_inst = mock.MagicMock()
            mock_src.return_value = mock_src_inst
            mock_src_inst.video_id = "abc123"
            mock_src_inst.enumerate.return_value = [_make_video_ref()]

            mock_process.return_value = 0.025
            mock_load.return_value = _make_recipe()

            mock_store_inst = mock.MagicMock()
            mock_store_class.return_value = mock_store_inst

            result = runner.invoke(app, ["video", "https://www.youtube.com/watch?v=abc123"])

            assert result.exit_code == 0
            mock_store_class.assert_called_once()


class TestOptionParsing:
    def test_video_command_with_cost_cap(self):
        with (
            mock.patch("scripts.cli.YouTubeUrlSource") as mock_src,
            mock.patch("scripts.cli._process_video") as mock_process,
            mock.patch("scripts.cli.load_recipe") as mock_load,
        ):
            mock_src_inst = mock.MagicMock()
            mock_src.return_value = mock_src_inst
            mock_src_inst.video_id = "abc123"
            mock_src_inst.enumerate.return_value = [_make_video_ref()]

            mock_process.return_value = 0.025
            mock_load.return_value = _make_recipe()

            result = runner.invoke(
                app,
                [
                    "video",
                    "https://www.youtube.com/watch?v=abc123",
                    "--cost-cap",
                    "0.05",
                ],
            )

            assert result.exit_code == 0

    def test_video_command_with_sonnet_flag(self):
        with (
            mock.patch("scripts.cli.YouTubeUrlSource") as mock_src,
            mock.patch("scripts.cli._process_video") as mock_process,
            mock.patch("scripts.cli.load_recipe") as mock_load,
        ):
            mock_src_inst = mock.MagicMock()
            mock_src.return_value = mock_src_inst
            mock_src_inst.video_id = "abc123"
            mock_src_inst.enumerate.return_value = [_make_video_ref()]

            mock_process.return_value = 0.025
            mock_load.return_value = _make_recipe()

            result = runner.invoke(
                app, ["video", "https://www.youtube.com/watch?v=abc123", "--sonnet"]
            )

            assert result.exit_code == 0
            mock_process.assert_called()
            call_kwargs = mock_process.call_args[1]
            assert call_kwargs["upgrade"] is True

    def test_playlist_with_force_flag(self):
        with (
            mock.patch("scripts.cli.YouTubePlaylistUrlSource") as mock_src,
            mock.patch("scripts.cli._process_video") as mock_process,
            mock.patch("scripts.cli.load_recipe") as mock_load,
        ):
            mock_src_inst = mock.MagicMock()
            mock_src.return_value = mock_src_inst
            mock_src_inst.playlist_id = "PLtest"
            mock_src_inst.enumerate.return_value = [_make_video_ref()]

            mock_process.return_value = 0.025
            mock_load.return_value = _make_recipe()

            result = runner.invoke(
                app,
                ["playlist", "https://www.youtube.com/playlist?list=PLtest", "--force"],
            )

            assert result.exit_code == 0
            call_kwargs = mock_process.call_args[1]
            assert call_kwargs["force"] is True


def _make_drive_video_ref(video_id="driveFileId123") -> VideoRef:
    return VideoRef(
        video_id=video_id,
        url=f"https://drive.google.com/file/d/{video_id}/view",
        title="Team Meeting",
        channel="Sample Channel",
        channel_handle="sample@example.com",
        published_date="2024-01-15",
        duration_min=61.0,
        description="",
        source_kind="drive",
    )


class TestDriveCommand:
    def test_drive_command_success(self):
        with (
            mock.patch("scripts.cli.DriveFileSource") as mock_src_cls,
            mock.patch("scripts.cli._process_video") as mock_process,
            mock.patch("scripts.cli.load_recipe") as mock_load,
        ):
            mock_src = mock.MagicMock()
            mock_src_cls.return_value = mock_src
            mock_src.file_id = "driveFileId123"
            mock_src.enumerate.return_value = [_make_drive_video_ref()]

            mock_process.return_value = 0.39
            mock_load.return_value = _make_recipe()

            result = runner.invoke(app, ["drive", "driveFileId123"])

            assert result.exit_code == 0, result.output
            assert "done" in result.output

    def test_drive_command_passes_force(self):
        with (
            mock.patch("scripts.cli.DriveFileSource") as mock_src_cls,
            mock.patch("scripts.cli._process_video") as mock_process,
            mock.patch("scripts.cli.load_recipe") as mock_load,
        ):
            mock_src = mock.MagicMock()
            mock_src_cls.return_value = mock_src
            mock_src.file_id = "driveFileId123"
            mock_src.enumerate.return_value = [_make_drive_video_ref()]
            mock_process.return_value = 0.0
            mock_load.return_value = _make_recipe()

            result = runner.invoke(app, ["drive", "driveFileId123", "--force"])

            assert result.exit_code == 0
            assert mock_process.call_args[1]["force"] is True


class TestLocalCommand:
    def test_local_command_success(self):
        local_ref = VideoRef(
            video_id="local-abc123",
            url="file:///tmp/rec.mp4",
            title="rec",
            channel="",
            channel_handle=None,
            published_date="unknown",
            duration_min=10.0,
            description="",
            source_kind="local",
        )
        with (
            mock.patch("scripts.cli.LocalFileSource") as mock_src_cls,
            mock.patch("scripts.cli._process_video") as mock_process,
            mock.patch("scripts.cli.load_recipe") as mock_load,
        ):
            mock_src = mock.MagicMock()
            mock_src_cls.return_value = mock_src
            mock_src.enumerate.return_value = [local_ref]
            mock_process.return_value = 0.39
            mock_load.return_value = _make_recipe()

            result = runner.invoke(app, ["local", "/tmp/rec.mp4"])

            assert result.exit_code == 0, result.output
            assert "done" in result.output
            mock_src_cls.assert_called_once_with("/tmp/rec.mp4")


class TestDriveFolderCommand:
    _FOLDER_URL = "https://drive.google.com/drive/folders/folderABC123"

    def test_drive_folder_command_success(self):
        videos = [_make_drive_video_ref("id1"), _make_drive_video_ref("id2")]
        with (
            mock.patch("scripts.cli.DriveFolderSource") as mock_src_cls,
            mock.patch("scripts.cli._process_video") as mock_process,
            mock.patch("scripts.cli.load_recipe") as mock_load,
        ):
            mock_src = mock.MagicMock()
            mock_src_cls.return_value = mock_src
            mock_src.folder_id = "folder123"
            mock_src.enumerate.return_value = videos

            mock_process.return_value = 0.39
            mock_load.return_value = _make_recipe()

            result = runner.invoke(app, ["drive-folder", "folder123"])

            assert result.exit_code == 0, result.output
            assert "done" in result.output
            assert mock_process.call_count == 2

    def test_drive_folder_parses_folder_url(self):
        videos = [_make_drive_video_ref("id1")]
        with (
            mock.patch("scripts.cli.DriveFolderSource") as mock_src_cls,
            mock.patch("scripts.cli._process_video") as mock_process,
            mock.patch("scripts.cli.load_recipe") as mock_load,
        ):
            mock_src = mock.MagicMock()
            mock_src_cls.return_value = mock_src
            mock_src.folder_id = "folderABC123"
            mock_src.enumerate.return_value = videos
            mock_process.return_value = 0.0
            mock_load.return_value = _make_recipe()

            result = runner.invoke(app, ["drive-folder", self._FOLDER_URL])

            assert result.exit_code == 0
            mock_src_cls.assert_called_once()
            assert mock_src_cls.call_args[0][0] == self._FOLDER_URL

    def test_drive_folder_aggregate_cost_cap_halts(self):
        videos = [_make_drive_video_ref(f"id{i}") for i in range(3)]
        with (
            mock.patch("scripts.cli.DriveFolderSource") as mock_src_cls,
            mock.patch("scripts.cli._process_video") as mock_process,
            mock.patch("scripts.cli.load_recipe") as mock_load,
        ):
            mock_src = mock.MagicMock()
            mock_src_cls.return_value = mock_src
            mock_src.folder_id = "folder123"
            mock_src.enumerate.return_value = videos
            mock_process.return_value = 0.40
            mock_load.return_value = _make_recipe()

            result = runner.invoke(app, ["drive-folder", "folder123", "--cost-cap", "0.75"])

            assert result.exit_code == 0
            assert mock_process.call_count == 2
            assert mock_process.call_args_list[0][1]["cost_budget"] == 0.75
            assert mock_process.call_args_list[1][1]["cost_budget"] == pytest.approx(0.35)
            assert "stop" in result.output

    def test_drive_folder_cost_cap_exceeded_stops(self):
        from scripts.cost import CostCapExceeded

        videos = [_make_drive_video_ref("id1"), _make_drive_video_ref("id2")]
        with (
            mock.patch("scripts.cli.DriveFolderSource") as mock_src_cls,
            mock.patch("scripts.cli._process_video") as mock_process,
            mock.patch("scripts.cli.load_recipe") as mock_load,
        ):
            mock_src = mock.MagicMock()
            mock_src_cls.return_value = mock_src
            mock_src.folder_id = "folder123"
            mock_src.enumerate.return_value = videos
            mock_process.side_effect = [
                0.30,
                CostCapExceeded("projected cost $0.50 exceeds cap $0.40 for id2"),
            ]
            mock_load.return_value = _make_recipe()

            result = runner.invoke(app, ["drive-folder", "folder123", "--cost-cap", "1.00"])

            assert result.exit_code == 0
            assert mock_process.call_count == 2
            assert "stop" in result.output
            assert "projected cost" in result.output
            assert "exceeds cap" in result.output

    def test_drive_folder_empty_folder(self):
        with (
            mock.patch("scripts.cli.DriveFolderSource") as mock_src_cls,
            mock.patch("scripts.cli._process_video") as mock_process,
            mock.patch("scripts.cli.load_recipe") as mock_load,
        ):
            mock_src = mock.MagicMock()
            mock_src_cls.return_value = mock_src
            mock_src.folder_id = "folder123"
            mock_src.enumerate.return_value = []
            mock_load.return_value = _make_recipe()

            result = runner.invoke(app, ["drive-folder", "folder123"])

            assert result.exit_code == 0
            assert "no videos found" in result.output
            mock_process.assert_not_called()

    def test_drive_folder_continues_on_single_failure(self):
        videos = [_make_drive_video_ref("id1"), _make_drive_video_ref("id2")]
        with (
            mock.patch("scripts.cli.DriveFolderSource") as mock_src_cls,
            mock.patch("scripts.cli._process_video") as mock_process,
            mock.patch("scripts.cli.load_recipe") as mock_load,
        ):
            mock_src = mock.MagicMock()
            mock_src_cls.return_value = mock_src
            mock_src.folder_id = "folder123"
            mock_src.enumerate.return_value = videos
            # First video raises, second succeeds
            mock_process.side_effect = [RuntimeError("transcription failed"), 0.39]
            mock_load.return_value = _make_recipe()

            result = runner.invoke(app, ["drive-folder", "folder123"])
            assert result.exit_code == 0
            assert mock_process.call_count == 2
            assert "fail" in result.output
            assert "done" in result.output

    def test_drive_folder_not_supported_exits(self):
        """DriveFolderSource.enumerate() raises NotImplementedError → exit code 1."""
        with mock.patch("scripts.cli.DriveFolderSource") as mock_src_cls:
            mock_src = mock.MagicMock()
            mock_src_cls.return_value = mock_src
            mock_src.folder_id = "folderXYZ"
            mock_src.enumerate.side_effect = NotImplementedError(
                "folder enumeration is not supported"
            )
            result = runner.invoke(app, ["drive-folder", "folderXYZ"])
            assert result.exit_code == 1
            assert "folder enumeration" in result.output
