"""Tests for scripts/sources/youtube.py — YouTubeUrlSource + YouTubePlaylistUrlSource."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.sources import VideoRef
from scripts.sources.youtube import (
    YouTubePlaylistUrlSource,
    YouTubeUrlSource,
    YtDlpError,
)


def _ytdlp_video_json(**overrides) -> dict:
    """Minimal yt-dlp --dump-json shape for a single video."""
    base = {
        "id": "dQw4w9WgXcQ",
        "title": "Rick Astley - Never Gonna Give You Up",
        "webpage_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "channel": "Rick Astley",
        "uploader_id": "@RickAstleyVEVO",
        "upload_date": "20091025",
        "duration": 213,
        "description": "Music video by Rick Astley.",
        "chapters": [],
    }
    base.update(overrides)
    return base


def _ytdlp_playlist_jsonlines(*videos) -> str:
    """yt-dlp --flat-playlist --dump-json emits one JSON object per line."""
    return "\n".join(json.dumps(v) for v in videos)


class TestYouTubeUrlSource:
    def test_enumerate_returns_single_videoref(self, monkeypatch):
        """Happy path: yt-dlp returns metadata; we build a VideoRef with reformatted date."""

        def fake_run(cmd, *args, **kwargs):
            class R:
                returncode = 0
                stdout = json.dumps(_ytdlp_video_json())
                stderr = ""

            return R()

        monkeypatch.setattr(subprocess, "run", fake_run)

        src = YouTubeUrlSource("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
        videos = src.enumerate()

        assert isinstance(videos, list)
        assert len(videos) == 1
        v = videos[0]
        assert isinstance(v, VideoRef)
        assert v.video_id == "dQw4w9WgXcQ"
        assert v.title == "Rick Astley - Never Gonna Give You Up"
        assert v.channel == "Rick Astley"
        assert v.channel_handle == "@RickAstleyVEVO"
        assert v.published_date == "2009-10-25"  # reformatted from yt-dlp's YYYYMMDD
        assert v.duration_min == pytest.approx(3.55, abs=0.01)  # 213 / 60
        assert v.source_kind == "youtube"

    def test_handles_url_with_extra_params(self, monkeypatch):
        def fake_run(cmd, *args, **kwargs):
            class R:
                returncode = 0
                stdout = json.dumps(_ytdlp_video_json())
                stderr = ""

            return R()

        monkeypatch.setattr(subprocess, "run", fake_run)
        src = YouTubeUrlSource("https://youtu.be/dQw4w9WgXcQ?t=120")
        videos = src.enumerate()
        assert len(videos) == 1

    def test_missing_channel_handle_is_none(self, monkeypatch):
        def fake_run(cmd, *args, **kwargs):
            class R:
                returncode = 0
                stdout = json.dumps(_ytdlp_video_json(uploader_id=None))
                stderr = ""

            return R()

        monkeypatch.setattr(subprocess, "run", fake_run)
        src = YouTubeUrlSource("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
        assert src.enumerate()[0].channel_handle is None

    def test_yt_dlp_failure_raises(self, monkeypatch):
        def fake_run(cmd, *args, **kwargs):
            class R:
                returncode = 1
                stdout = ""
                stderr = "ERROR: Video unavailable"

            return R()

        monkeypatch.setattr(subprocess, "run", fake_run)
        src = YouTubeUrlSource("https://www.youtube.com/watch?v=AAAAAAAAAAA")
        with pytest.raises(YtDlpError, match="Video unavailable|yt-dlp"):
            src.enumerate()

    def test_yt_dlp_timeout_raises(self, monkeypatch):
        def fake_run(cmd, *args, **kwargs):
            raise subprocess.TimeoutExpired(cmd=cmd, timeout=60)

        monkeypatch.setattr(subprocess, "run", fake_run)
        src = YouTubeUrlSource("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
        with pytest.raises(YtDlpError, match="timeout"):
            src.enumerate()

    def test_invalid_url_raises_before_subprocess(self):
        # Bad URL should fail at __init__, not during enumerate
        with pytest.raises(ValueError, match="YouTube"):
            YouTubeUrlSource("https://example.com/not-youtube")

    def test_enumerate_passes_no_playlist_flag(self, monkeypatch):
        """enumerate() must pass --no-playlist so yt-dlp doesn't hang on playlist URLs."""
        captured_args = []

        def fake_run(cmd, *args, **kwargs):
            captured_args.extend(cmd)

            class R:
                returncode = 0
                stdout = json.dumps(_ytdlp_video_json())
                stderr = ""

            return R()

        monkeypatch.setattr(subprocess, "run", fake_run)
        src = YouTubeUrlSource("https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=PLabc123&index=1")
        src.enumerate()
        assert "--no-playlist" in captured_args


class TestYouTubePlaylistUrlSource:
    def test_enumerate_returns_each_video_with_index(self, monkeypatch):
        """yt-dlp --flat-playlist --dump-json emits one JSON per line."""
        videos_meta = [
            _ytdlp_video_json(id="vid1", title="Video 1"),
            _ytdlp_video_json(id="vid2", title="Video 2"),
            _ytdlp_video_json(id="vid3", title="Video 3"),
        ]
        # Flat-playlist output is sparser; only include id + title for the enum step
        flat_jsonlines = "\n".join(
            json.dumps({"id": v["id"], "title": v["title"]}) for v in videos_meta
        )

        # Two-step fetch: first flat-list, then per-video metadata
        calls = []

        def fake_run(cmd, *args, **kwargs):
            calls.append(cmd)

            class R:
                returncode = 0
                stderr = ""

            r = R()
            if "--flat-playlist" in cmd:
                r.stdout = flat_jsonlines
            else:
                # Per-video full metadata: find which video_id was requested
                vid = cmd[-1].split("v=")[-1]
                meta = next((v for v in videos_meta if v["id"] == vid), None)
                r.stdout = json.dumps(meta) if meta else ""
                r.returncode = 0 if meta else 1
            return r

        monkeypatch.setattr(subprocess, "run", fake_run)

        src = YouTubePlaylistUrlSource("https://www.youtube.com/playlist?list=PL123")
        videos = src.enumerate()

        assert len(videos) == 3
        assert all(v.playlist_id == "PL123" for v in videos)
        assert [v.playlist_index for v in videos] == [0, 1, 2]
        assert videos[0].video_id == "vid1"
        assert videos[1].video_id == "vid2"
        assert videos[2].video_id == "vid3"

    def test_empty_playlist_returns_empty_list(self, monkeypatch):
        def fake_run(cmd, *args, **kwargs):
            class R:
                returncode = 0
                stdout = ""
                stderr = ""

            return R()

        monkeypatch.setattr(subprocess, "run", fake_run)
        src = YouTubePlaylistUrlSource("https://www.youtube.com/playlist?list=EMPTY")
        assert src.enumerate() == []

    def test_invalid_playlist_url_raises(self):
        with pytest.raises(ValueError, match="playlist"):
            YouTubePlaylistUrlSource("https://www.youtube.com/watch?v=abc")

    def test_enumerate_skips_failed_videos_and_preserves_flat_list_indices(self, monkeypatch):
        """When a per-video metadata fetch fails, the video is skipped.
        playlist_index reflects the original flat-list position (may have gaps).
        """
        videos_meta = [
            _ytdlp_video_json(id="vid1", title="Video 1"),
            _ytdlp_video_json(id="vid2", title="Video 2"),  # this one will fail
            _ytdlp_video_json(id="vid3", title="Video 3"),
        ]
        flat_jsonlines = "\n".join(
            json.dumps({"id": v["id"], "title": v["title"]}) for v in videos_meta
        )

        def fake_run(cmd, *args, **kwargs):
            class R:
                returncode = 0
                stderr = ""

            r = R()
            if "--flat-playlist" in cmd:
                r.stdout = flat_jsonlines
            else:
                vid = cmd[-1].split("v=")[-1]
                if vid == "vid2":
                    r.returncode = 1
                    r.stdout = ""
                else:
                    meta = next((v for v in videos_meta if v["id"] == vid), None)
                    r.stdout = json.dumps(meta) if meta else ""
            return r

        monkeypatch.setattr(subprocess, "run", fake_run)

        src = YouTubePlaylistUrlSource("https://www.youtube.com/playlist?list=PL123")
        videos = src.enumerate()

        assert len(videos) == 2
        assert videos[0].video_id == "vid1"
        assert videos[0].playlist_index == 0  # original flat-list position
        assert videos[1].video_id == "vid3"
        assert videos[1].playlist_index == 2  # gap at index 1 (vid2 was skipped)
