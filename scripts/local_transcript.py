"""Local file → Whisper transcription (no download step).

Mirrors ``drive_transcript`` but skips yt-dlp: the file is already on disk. Used
for recordings downloaded manually (e.g. corporate Drive videos that block
programmatic download).

Flow:
    1. Extract audio to a 16kHz mono MP3 via ffmpeg (reuses the Drive helper).
    2. POST the audio to Fuel iX Whisper.
    3. Parse segment-level response into list[TranscriptSegment].
    4. Clean up the temp directory.

Public API:
    fetch_local_transcript(video_ref, *, api_key) → list[TranscriptSegment]
"""

from __future__ import annotations

import logging
import shutil
import tempfile
from pathlib import Path
from urllib.parse import unquote, urlparse

from scripts.drive_transcript import _extract_audio, _parse_whisper_segments
from scripts.fuelix import FuelixClient
from scripts.sources import TranscriptSegment, VideoRef

logger = logging.getLogger(__name__)


class LocalTranscriptError(RuntimeError):
    """Any failure in the local file → Whisper transcription pipeline."""


def _path_from_ref(video_ref: VideoRef) -> Path:
    """Recover the on-disk path from a local VideoRef's url (a file:// URI)."""
    url = video_ref.url
    if url.startswith("file://"):
        return Path(unquote(urlparse(url).path))
    return Path(url).expanduser()


def fetch_local_transcript(
    video_ref: VideoRef,
    *,
    api_key: str | None = None,
) -> list[TranscriptSegment]:
    """Transcribe a local video/audio file via Whisper.

    Args:
        video_ref: VideoRef with source_kind="local"; url is a file:// URI.
        api_key:   Fuel iX API key; if None, loaded from env/Keychain.

    Returns:
        list[TranscriptSegment] — same shape as YouTube transcript segments.

    Raises:
        LocalTranscriptError if the file is missing.
    """
    src_path = _path_from_ref(video_ref)
    if not src_path.is_file():
        raise LocalTranscriptError(f"Local file not found: {src_path}")

    tmp_dir = Path(tempfile.mkdtemp(prefix="yt-notes-local-"))
    try:
        audio_path = tmp_dir / f"{video_ref.video_id}.mp3"
        logger.info("Extracting audio from %s", src_path.name)
        _extract_audio(src_path, audio_path)

        logger.info("Transcribing audio via Whisper (%.1f min)", video_ref.duration_min)
        client = FuelixClient(api_key=api_key) if api_key else FuelixClient()
        whisper_resp = client.transcribe(audio_path)

        segments = _parse_whisper_segments(whisper_resp)
        logger.info("Whisper produced %d segments for %s", len(segments), video_ref.video_id)
        return segments
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
