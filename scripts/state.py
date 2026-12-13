"""Per-video state files for resumable playlist/batch runs.

Layout: `_state/<job-id>/<video-id>.json` — one file per video, no shared
mutation surface. Parallel workers each own their own file. Atomic writes via
write-to-tmp-then-rename. On `--resume`, any video in STARTED status without a
COMPLETED record is treated as FAILED_INTERRUPTED.

Job IDs:
    `playlist-<playlist_id>` for `yt-notes playlist`
    `batch-<sha1[:8]>` for `yt-notes batch`
    `single-<video_id>` for `yt-notes video` (rarely used; state mostly for parity)
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any


class Status(StrEnum):
    STARTED = "started"
    COMPLETED = "completed"
    FAILED = "failed"
    FAILED_INTERRUPTED = "failed-interrupted"
    HALTED = "halted"
    SKIPPED = "skipped"


@dataclass
class VideoState:
    video_id: str
    url: str
    status: Status
    started_at: str | None = None
    completed_at: str | None = None
    output_path: str | None = None
    cost_usd: float = 0.0
    failure_reason: str | None = None
    playlist_index: int | None = None
    duration_min: float = 0.0
    title: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    llm_elapsed_sec: float = 0.0
    cache_read_tokens: int = 0
    cache_create_tokens: int = 0

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["status"] = self.status.value
        return d

    @classmethod
    def from_dict(cls, d: dict) -> VideoState:
        d = dict(d)
        d["status"] = Status(d["status"])
        return cls(**d)


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


class StateStore:
    """Read/write per-video state files under _state/<job_id>/."""

    def __init__(self, *, root: Path, job_id: str) -> None:
        self.root = Path(root)
        self.job_id = job_id
        self.job_dir = self.root / job_id

    def _path_for(self, video_id: str) -> Path:
        return self.job_dir / f"{video_id}.json"

    def _ensure_dir(self) -> None:
        self.job_dir.mkdir(parents=True, exist_ok=True)

    def _atomic_write(self, path: Path, data: dict) -> None:
        """Write to <name>.tmp, fsync, then rename — atomic on POSIX."""
        self._ensure_dir()
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.unlink(missing_ok=True)  # Remove stale .tmp from a previous crash
        with open(tmp, "w") as f:
            json.dump(data, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)

    def get(self, video_id: str) -> VideoState | None:
        path = self._path_for(video_id)
        if not path.exists():
            return None
        with open(path) as f:
            return VideoState.from_dict(json.load(f))

    def mark_started(
        self,
        *,
        video_id: str,
        url: str,
        playlist_index: int | None = None,
        duration_min: float = 0.0,
        title: str = "",
    ) -> None:
        existing = self.get(video_id)
        s = VideoState(
            video_id=video_id,
            url=url,
            status=Status.STARTED,
            started_at=existing.started_at if existing else _now_iso(),
            playlist_index=playlist_index
            if playlist_index is not None
            else (existing.playlist_index if existing else None),
            duration_min=duration_min or (existing.duration_min if existing else 0.0),
            title=title or (existing.title if existing else ""),
        )
        self._atomic_write(self._path_for(video_id), s.to_dict())

    def mark_completed(
        self,
        *,
        video_id: str,
        output_path: str,
        cost_usd: float,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        llm_elapsed_sec: float = 0.0,
        cache_read_tokens: int = 0,
        cache_create_tokens: int = 0,
    ) -> None:
        existing = self.get(video_id)
        if existing is None:
            raise RuntimeError(
                f"mark_completed called on unknown video {video_id!r}; mark_started first"
            )
        existing.status = Status.COMPLETED
        existing.completed_at = _now_iso()
        existing.output_path = output_path
        existing.cost_usd = cost_usd
        existing.prompt_tokens = prompt_tokens
        existing.completion_tokens = completion_tokens
        existing.llm_elapsed_sec = llm_elapsed_sec
        existing.cache_read_tokens = cache_read_tokens
        existing.cache_create_tokens = cache_create_tokens
        existing.failure_reason = None
        self._atomic_write(self._path_for(video_id), existing.to_dict())

    def mark_failed(self, *, video_id: str, reason: str, url: str = "") -> None:
        existing = self.get(video_id)
        if existing is None:
            existing = VideoState(
                video_id=video_id,
                url=url,
                status=Status.FAILED,
                started_at=_now_iso(),
            )
        existing.status = Status.FAILED
        existing.completed_at = _now_iso()
        existing.failure_reason = reason
        self._atomic_write(self._path_for(video_id), existing.to_dict())

    def mark_skipped(
        self,
        *,
        video_id: str,
        url: str,
        title: str = "",
        duration_min: float = 0.0,
        output_path: str,
        last_generated_at: str | None = None,
    ) -> None:
        ts = last_generated_at or _now_iso()
        s = VideoState(
            video_id=video_id,
            url=url,
            status=Status.SKIPPED,
            started_at=ts,
            completed_at=ts,
            output_path=output_path,
            title=title,
            duration_min=duration_min,
        )
        self._atomic_write(self._path_for(video_id), s.to_dict())

    def mark_halted(self, *, video_id: str, reason: str, url: str = "") -> None:
        existing = self.get(video_id) or VideoState(
            video_id=video_id, url=url, status=Status.HALTED, started_at=_now_iso()
        )
        existing.status = Status.HALTED
        existing.completed_at = _now_iso()
        existing.failure_reason = reason
        self._atomic_write(self._path_for(video_id), existing.to_dict())

    def list_all(self) -> Iterator[VideoState]:
        if not self.job_dir.exists():
            return
        for path in sorted(self.job_dir.glob("*.json")):
            with open(path) as f:
                yield VideoState.from_dict(json.load(f))

    def list_by_status(self, status: Status) -> Iterator[VideoState]:
        for s in self.list_all():
            if s.status == status:
                yield s

    def total_cost(self) -> float:
        return round(sum(s.cost_usd for s in self.list_all()), 6)

    def reconcile_interrupted(self) -> list[str]:
        """On resume: any STARTED record without a corresponding COMPLETED is interrupted.

        Returns the list of video_ids that were reclassified.
        """
        reclassified: list[str] = []
        for s in list(self.list_all()):
            if s.status == Status.STARTED:
                s.status = Status.FAILED_INTERRUPTED
                s.failure_reason = (
                    "interrupted (worker did not complete; likely Ctrl+C or process death)"
                )
                s.completed_at = _now_iso()
                self._atomic_write(self._path_for(s.video_id), s.to_dict())
                reclassified.append(s.video_id)
        return reclassified
