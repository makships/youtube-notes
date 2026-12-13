"""Drive video → Whisper transcription pipeline.

Flow:
    1. Download the video file from Google Drive using rclone (OAuth remote for auth).
    2. Extract audio to a 16kHz mono MP3 via ffmpeg subprocess (smaller → cheaper Whisper).
    3. POST the audio to Fuel iX Whisper (/v1/audio/transcriptions, verbose_json).
    4. Parse the segment-level response into list[TranscriptSegment].
    5. Clean up the temp directory.

Public API:
    fetch_drive_transcript(video_ref, *, api_key) → list[TranscriptSegment]
"""

from __future__ import annotations

import logging
import shutil
import subprocess
import tempfile
from pathlib import Path

from scripts.fuelix import FuelixClient
from scripts.sources import TranscriptSegment, VideoRef
from scripts.sources.drive import copyid_cmd, drive_stat

logger = logging.getLogger(__name__)

FFMPEG_TIMEOUT = 300.0  # 5 min; long videos can take a while to re-encode
RCLONE_TIMEOUT = 600.0  # 10 min; large meeting recordings can be several hundred MB


class DriveTranscriptError(RuntimeError):
    """Any failure in the Drive → Whisper transcription pipeline."""


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _download_drive_file(url_or_id: str, dest_dir: Path, *, remote: str | None = None) -> Path:
    """Download a Drive file via rclone's authorised OAuth remote.

    rclone preserves the file's original Drive name, so the returned path is
    whatever landed in dest_dir.

    Args:
        url_or_id: A Drive file URL or bare file ID.
        dest_dir:  Directory to write the downloaded file into.
        remote:    rclone remote name; falls back to YT_NOTES_RCLONE_REMOTE,
                   then "gdrive".

    Returns:
        Path of the downloaded file inside dest_dir.

    Raises:
        DriveTranscriptError on timeout, non-zero exit, or no output file.
    """
    cmd = copyid_cmd(url_or_id, dest_dir, remote=remote)
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=RCLONE_TIMEOUT,
        )
    except subprocess.TimeoutExpired as e:
        raise DriveTranscriptError(
            f"rclone timeout ({RCLONE_TIMEOUT}s) downloading {url_or_id}"
        ) from e

    if proc.returncode != 0:
        stderr = (proc.stderr or "").strip()[-300:]
        raise DriveTranscriptError(
            f"rclone failed (exit {proc.returncode}) for {url_or_id}: {stderr}"
        )

    # rclone writes "<name>.<hash>.partial" during transfer and renames on
    # success, so a leftover .partial means an incomplete copy — never the file
    # we want. Exclude those before picking, and refuse to guess if more than
    # one candidate survives (iterdir order is undefined).
    files = [f for f in dest_dir.iterdir() if f.is_file() and not f.name.endswith(".partial")]
    if not files:
        raise DriveTranscriptError(f"rclone produced no output file for {url_or_id}")
    if len(files) > 1:
        names = ", ".join(sorted(f.name for f in files))
        raise DriveTranscriptError(
            f"rclone produced {len(files)} files for {url_or_id} (expected exactly 1): {names}"
        )

    downloaded = files[0]
    # rclone can exit 0 having written nothing useful; a zero-byte file would
    # otherwise reach ffmpeg and fail with a cryptic decode error.
    if downloaded.stat().st_size == 0:
        raise DriveTranscriptError(
            f"rclone wrote a zero-byte file for {url_or_id} — the download did not complete"
        )
    return downloaded


def _extract_audio(video_path: Path, audio_path: Path) -> None:
    """Use ffmpeg to extract 16kHz mono MP3 from video_path → audio_path.

    16kHz mono is the Whisper-optimal format — smaller file, same accuracy.
    """
    cmd = [
        "ffmpeg",
        "-y",  # overwrite output without prompting
        "-i",
        str(video_path),
        "-vn",  # drop video stream
        "-ar",
        "16000",  # 16kHz sample rate
        "-ac",
        "1",  # mono
        "-f",
        "mp3",
        str(audio_path),
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=FFMPEG_TIMEOUT,
        )
    except subprocess.TimeoutExpired as e:
        raise DriveTranscriptError(
            f"ffmpeg timeout ({FFMPEG_TIMEOUT}s) extracting audio from {video_path.name}"
        ) from e

    if proc.returncode != 0:
        stderr = (proc.stderr or "").strip()[-300:]
        raise DriveTranscriptError(
            f"ffmpeg failed (exit {proc.returncode}) for {video_path.name}: {stderr}"
        )

    # ffmpeg can exit 0 and still write an empty MP3 — most commonly when the
    # input has no audio stream at all (e.g. a silent screencast). Left
    # unchecked, the empty file reaches Whisper, which rejects it with a
    # generic error that reads as "transcription failed" rather than the real
    # cause.
    if audio_path.stat().st_size == 0:
        raise DriveTranscriptError(
            f"ffmpeg produced a zero-byte audio file for {video_path.name} — "
            "the source likely has no audio track"
        )


def _verify_download_size(
    url_or_id: str, downloaded_path: Path, *, remote: str | None = None
) -> None:
    """Compare a downloaded file's size against Drive's reported size.

    A transfer that gets truncated can still leave rclone exiting 0 with a
    non-empty (but incomplete) file — the incompleteness only ever previously
    surfaced as a cryptic ffmpeg "invalid data" decode error. This check
    costs one extra ``rclone backend copyid --dry-run`` metadata probe, which
    transfers no data and takes about a second.

    Resilience: the probe is a nice-to-have, not a requirement. If it fails
    for any reason (timeout, transient rclone error, file metadata briefly
    unavailable), a working download must not be discarded because of it —
    log a warning and skip verification rather than raising.

    Args:
        url_or_id: The Drive file URL or bare ID that was downloaded.
        downloaded_path: Path of the file actually written to disk.
        remote: rclone remote name; forwarded to ``drive_stat``.

    Raises:
        DriveTranscriptError if the downloaded size does not match Drive's
        reported size.
    """
    try:
        stat = drive_stat(url_or_id, remote=remote)
    except Exception as e:
        logger.warning(
            "Skipping download size verification for %s — metadata probe failed: %s",
            url_or_id,
            e,
        )
        return

    actual_size = downloaded_path.stat().st_size
    if actual_size != stat.size_bytes:
        raise DriveTranscriptError(
            f"Downloaded file size mismatch for {url_or_id}: "
            f"downloaded {actual_size} bytes, expected {stat.size_bytes} bytes — "
            "the transfer may have been truncated"
        )


def _parse_whisper_segments(
    whisper_response: dict,
) -> list[TranscriptSegment]:
    """Convert a Whisper verbose_json response to TranscriptSegments."""
    raw_segs = whisper_response.get("segments") or []
    segments: list[TranscriptSegment] = []
    for seg in raw_segs:
        start = float(seg.get("start", 0.0))
        end = float(seg.get("end", start))
        text = (seg.get("text") or "").strip()
        if text:
            segments.append(
                TranscriptSegment(
                    start=round(start, 3),
                    duration=round(end - start, 3),
                    text=text,
                )
            )
    return segments


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def fetch_drive_transcript(
    video_ref: VideoRef,
    *,
    api_key: str | None = None,
    remote: str | None = None,
) -> list[TranscriptSegment]:
    """Download a Drive video via rclone and transcribe it via Whisper.

    Args:
        video_ref: VideoRef with source_kind="drive" and video_id = Drive file ID.
        api_key:   Fuel iX API key; if None, loaded from env/Keychain.
        remote:    rclone remote name; falls back to YT_NOTES_RCLONE_REMOTE,
                   then "gdrive".

    Returns:
        list[TranscriptSegment] — same shape as YouTube transcript segments.

    Raises:
        DriveTranscriptError on any step failure.
    """
    tmp_dir = Path(tempfile.mkdtemp(prefix="yt-notes-drive-"))
    try:
        downloads_dir = tmp_dir / "dl"
        downloads_dir.mkdir()
        audio_path = tmp_dir / f"{video_ref.video_id}.mp3"

        logger.info("Downloading Drive file %s (%s)", video_ref.video_id, video_ref.title)
        try:
            video_path = _download_drive_file(video_ref.url, downloads_dir, remote=remote)
        except DriveTranscriptError:
            raise
        except Exception as e:
            raise DriveTranscriptError(
                f"Failed to download Drive file {video_ref.video_id}: {e}"
            ) from e

        _verify_download_size(video_ref.url, video_path, remote=remote)

        logger.info("Extracting audio from %s", video_path.name)
        _extract_audio(video_path, audio_path)

        # Drive VideoRefs carry duration_min=0.0 — metadata is resolved without
        # downloading, so duration isn't known until the bytes are here.
        known_duration = (
            f"{video_ref.duration_min:.1f} min" if video_ref.duration_min else "duration unknown"
        )
        logger.info("Transcribing audio via Whisper (%s)", known_duration)
        client = FuelixClient(api_key=api_key) if api_key else FuelixClient()
        whisper_resp = client.transcribe(audio_path)

        segments = _parse_whisper_segments(whisper_resp)
        logger.info("Whisper produced %d segments for %s", len(segments), video_ref.video_id)
        return segments

    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
