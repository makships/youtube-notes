"""Source abstraction — Protocol + VideoRef + TranscriptSegment dataclasses.

A `Source` is anything that produces a list of `VideoRef`s. v1 sources: YouTube
URL, YouTube playlist URL, batch URL file. Drive sources land in Phase 3 as a
new subclass without touching this Protocol.

`enumerate()` returns a list (not Iterator) because D27 requires eager
enumeration: the full video list must be materialized before fan-out to the
parallel worker pool can write progress state.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True)
class TranscriptSegment:
    """One spoken segment of a video transcript with a timestamp."""

    start: float  # seconds from video start
    duration: float  # seconds
    text: str  # spoken text


@dataclass(frozen=True)
class VideoRef:
    """Reference to a single video, materialized by a Source.enumerate() call.

    `source_kind` discriminates between YouTube and Drive throughout the pipeline
    (drives the URL scheme used for timestamp anchors in the renderer).
    """

    video_id: str
    url: str
    title: str
    channel: str
    channel_handle: str | None
    published_date: str  # ISO-8601 YYYY-MM-DD
    duration_min: float
    description: str
    chapters: list[dict[str, Any]] = field(default_factory=list)
    source_kind: str = "youtube"
    playlist_id: str | None = None
    playlist_index: int | None = None


class Source(Protocol):
    """Anything that materializes a list of VideoRefs.

    Implementations MUST return a fully materialized list (not a generator).
    """

    def enumerate(self) -> list[VideoRef]: ...
