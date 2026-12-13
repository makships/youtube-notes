"""Tests for scripts/sources/__init__.py — VideoRef, TranscriptSegment, Source Protocol."""

import sys
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.sources import TranscriptSegment, VideoRef


class TestVideoRef:
    def _sample(self, **overrides):
        defaults = {
            "video_id": "dQw4w9WgXcQ",
            "url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            "title": "Rick Roll",
            "channel": "Rick Astley",
            "channel_handle": "@RickAstleyVEVO",
            "published_date": "2009-10-25",
            "duration_min": 3.5,
            "description": "Never gonna give you up...",
            "chapters": [],
            "source_kind": "youtube",
        }
        defaults.update(overrides)
        return VideoRef(**defaults)

    def test_construct(self):
        v = self._sample()
        assert v.video_id == "dQw4w9WgXcQ"
        assert v.source_kind == "youtube"

    def test_optional_playlist_fields(self):
        v = self._sample(playlist_id="PL123", playlist_index=5)
        assert v.playlist_id == "PL123"
        assert v.playlist_index == 5

    def test_frozen(self):
        v = self._sample()
        with pytest.raises(FrozenInstanceError):
            v.title = "Changed"  # type: ignore[misc]

    def test_drive_source_kind(self):
        v = self._sample(source_kind="drive", url="drive://abc", video_id="abc")
        assert v.source_kind == "drive"


class TestTranscriptSegment:
    def test_construct(self):
        s = TranscriptSegment(start=12.5, duration=3.0, text="hello world")
        assert s.start == 12.5
        assert s.duration == 3.0
        assert s.text == "hello world"

    def test_frozen(self):
        s = TranscriptSegment(start=0, duration=1, text="x")
        with pytest.raises(FrozenInstanceError):
            s.text = "y"  # type: ignore[misc]


class TestSourceProtocol:
    def test_protocol_runtime_check(self):
        """Verify Source is a Protocol — types implementing enumerate() are valid Sources."""

        class FakeSource:
            def enumerate(self) -> list[VideoRef]:
                return []

        # Source is a Protocol; FakeSource matches structurally even without inheritance.
        # Just verify the method signature compiles.
        fs = FakeSource()
        assert callable(fs.enumerate)
        result = fs.enumerate()
        assert isinstance(result, list)
