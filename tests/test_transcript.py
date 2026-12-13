"""Tests for scripts/transcript.py — youtube-transcript-api primary + yt-dlp VTT fallback."""

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.sources import TranscriptSegment
from scripts.transcript import (
    NoTranscriptAvailable,
    fetch_transcript,
    parse_vtt,
)

SAMPLE_VTT = """WEBVTT

00:00:00.000 --> 00:00:03.500
Welcome to the ultimate Wyckoff trading course

00:00:03.500 --> 00:00:07.000
In this course you will learn the basics of this trading approach

00:00:07.000 --> 00:00:10.250
If you're new to the channel please consider clicking the like button
"""


class TestParseVTT:
    def test_basic(self):
        segments = parse_vtt(SAMPLE_VTT)
        assert len(segments) == 3
        assert segments[0].start == 0.0
        assert segments[0].duration == 3.5
        assert "Welcome" in segments[0].text

    def test_normalizes_to_transcript_segment(self):
        segments = parse_vtt(SAMPLE_VTT)
        assert all(isinstance(s, TranscriptSegment) for s in segments)

    def test_handles_hours(self):
        vtt = "WEBVTT\n\n01:23:45.500 --> 01:23:47.500\nspoken at one hour twenty-three\n"
        segments = parse_vtt(vtt)
        assert segments[0].start == pytest.approx(5025.5, abs=0.01)
        assert segments[0].duration == pytest.approx(2.0, abs=0.01)

    def test_empty_returns_empty_list(self):
        assert parse_vtt("WEBVTT\n\n") == []
        assert parse_vtt("") == []

    def test_collapses_multiline_caption(self):
        vtt = "WEBVTT\n\n00:00:00.000 --> 00:00:03.000\nfirst line\nsecond line\n"
        segments = parse_vtt(vtt)
        assert segments[0].text == "first line second line"

    def test_skips_position_tags(self):
        # YouTube VTT sometimes has positional tags like "align:start position:0%"
        vtt = "WEBVTT\n\n00:00:00.000 --> 00:00:03.000 align:start position:0%\nhello world\n"
        segments = parse_vtt(vtt)
        assert segments[0].text == "hello world"
        assert segments[0].duration == 3.0


class TestFetchTranscriptPrimary:
    def test_uses_youtube_transcript_api_when_available(self, monkeypatch):
        """Primary path: youtube-transcript-api returns segments directly."""
        fake_segments = [
            {"start": 0.0, "duration": 3.5, "text": "Hello world"},
            {"start": 3.5, "duration": 2.0, "text": "Second segment"},
        ]

        class FakeFetched:
            def to_raw_data(self):
                return fake_segments

        class FakeApi:
            def fetch(self, video_id, languages=None):
                assert languages == ["en"]
                return FakeFetched()

        import scripts.transcript as transcript_mod

        monkeypatch.setattr(transcript_mod, "_get_api", lambda: FakeApi())

        segments = fetch_transcript("video123")

        assert len(segments) == 2
        assert isinstance(segments[0], TranscriptSegment)
        assert segments[0].start == 0.0
        assert segments[0].text == "Hello world"

    def test_falls_back_to_ytdlp_on_api_failure(self, monkeypatch, tmp_path):
        """If the primary api raises, the yt-dlp VTT fallback runs."""

        # Force primary to raise
        class FakeApi:
            def fetch(self, *args, **kwargs):
                raise Exception("NoTranscriptFound: no captions for video")

        import scripts.transcript as transcript_mod

        monkeypatch.setattr(transcript_mod, "_get_api", lambda: FakeApi())

        # Mock yt-dlp + VTT file
        vtt_path = tmp_path / "abc123.en.vtt"
        vtt_path.write_text(SAMPLE_VTT)

        def fake_run(cmd, *args, **kwargs):
            # Recognize that we're being asked to fetch subtitles into tmp_path
            class R:
                returncode = 0
                stdout = ""
                stderr = ""

            return R()

        monkeypatch.setattr(subprocess, "run", fake_run)
        # Patch the function that actually runs yt-dlp to return our VTT path
        monkeypatch.setattr(
            transcript_mod,
            "_run_ytdlp_subtitles",
            lambda video_id: vtt_path.read_text(),
        )

        segments = fetch_transcript("abc123")
        assert len(segments) == 3
        assert "Welcome" in segments[0].text

    def test_raises_when_both_paths_fail(self, monkeypatch):
        """If primary AND fallback both fail, raise NoTranscriptAvailable."""

        class FakeApi:
            def fetch(self, *args, **kwargs):
                raise Exception("NoTranscriptFound")

        import scripts.transcript as transcript_mod

        monkeypatch.setattr(transcript_mod, "_get_api", lambda: FakeApi())

        def fake_fallback(video_id):
            raise RuntimeError("yt-dlp also failed")

        monkeypatch.setattr(transcript_mod, "_run_ytdlp_subtitles", fake_fallback)

        with pytest.raises(NoTranscriptAvailable, match="abc"):
            fetch_transcript("abc")

    def test_error_message_includes_both_failures(self, monkeypatch):
        """NoTranscriptAvailable message should reference both the primary and fallback errors."""

        class FakeApi:
            def fetch(self, *args, **kwargs):
                raise Exception("api-error-message")

        import scripts.transcript as transcript_mod

        monkeypatch.setattr(transcript_mod, "_get_api", lambda: FakeApi())
        monkeypatch.setattr(
            transcript_mod,
            "_run_ytdlp_subtitles",
            lambda _: (_ for _ in ()).throw(RuntimeError("ytdlp-error-message")),
        )

        with pytest.raises(NoTranscriptAvailable) as exc_info:
            fetch_transcript("vid123")

        msg = str(exc_info.value)
        assert "api-error-message" in msg
        assert "ytdlp-error-message" in msg

    def test_fallback_raises_on_empty_vtt(self, monkeypatch):
        """If the VTT fallback returns an empty segment list, raise NoTranscriptAvailable."""

        class FakeApi:
            def fetch(self, *args, **kwargs):
                raise Exception("NoTranscriptFound")

        import scripts.transcript as transcript_mod

        monkeypatch.setattr(transcript_mod, "_get_api", lambda: FakeApi())
        # VTT with only a header and no cues → parse_vtt returns []
        monkeypatch.setattr(transcript_mod, "_run_ytdlp_subtitles", lambda _: "WEBVTT\n\n")

        with pytest.raises(NoTranscriptAvailable, match="vid456"):
            fetch_transcript("vid456")
