"""Tests for scripts/state.py — per-video state files under _state/<job-id>/<video-id>.json."""

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.state import (
    StateStore,
    Status,
    VideoState,
)


@pytest.fixture
def store(tmp_path):
    """Fresh StateStore rooted in a tmp directory."""
    return StateStore(root=tmp_path / "_state", job_id="job-test")


class TestStateStore:
    def test_creates_job_dir_on_first_write(self, store, tmp_path):
        store.mark_started(video_id="abc123XYZ_-", url="https://example/v=abc123XYZ_-")
        assert (tmp_path / "_state" / "job-test").exists()
        assert (tmp_path / "_state" / "job-test" / "abc123XYZ_-.json").exists()

    def test_mark_started_records_timestamp_and_status(self, store):
        store.mark_started(video_id="vid", url="https://example/v=vid")
        s = store.get("vid")
        assert s.status == Status.STARTED
        assert s.started_at is not None
        assert s.completed_at is None
        assert s.url == "https://example/v=vid"

    def test_mark_completed_preserves_started_at(self, store):
        store.mark_started(video_id="vid", url="https://example/v=vid")
        started_at = store.get("vid").started_at
        store.mark_completed(video_id="vid", output_path="/tmp/note.md", cost_usd=0.05)
        s = store.get("vid")
        assert s.status == Status.COMPLETED
        assert s.started_at == started_at
        assert s.completed_at is not None
        assert s.output_path == "/tmp/note.md"
        assert s.cost_usd == 0.05

    def test_mark_failed_includes_reason(self, store):
        store.mark_started(video_id="vid", url="https://example/v=vid")
        store.mark_failed(video_id="vid", reason="HTTP 500")
        s = store.get("vid")
        assert s.status == Status.FAILED
        assert s.failure_reason == "HTTP 500"

    def test_mark_halted_includes_reason(self, store):
        store.mark_started(video_id="vid", url="https://example/v=vid")
        store.mark_halted(video_id="vid", reason="cost-cap")
        s = store.get("vid")
        assert s.status == Status.HALTED
        assert s.failure_reason == "cost-cap"

    def test_atomic_write_uses_tmp_then_rename(self, store, tmp_path):
        # After mark_started, no .tmp file should remain
        store.mark_started(video_id="vid", url="https://example/v=vid")
        job_dir = tmp_path / "_state" / "job-test"
        leftovers = list(job_dir.glob("*.tmp"))
        assert leftovers == []

    def test_list_returns_all_videos(self, store):
        store.mark_started(video_id="a", url="https://example/v=a")
        store.mark_started(video_id="b", url="https://example/v=b")
        store.mark_completed(video_id="a", output_path="/tmp/a.md", cost_usd=0.01)
        all_states = list(store.list_all())
        assert len(all_states) == 2

    def test_list_pending_returns_in_flight(self, store):
        store.mark_started(video_id="a", url="x")
        store.mark_started(video_id="b", url="x")
        store.mark_completed(video_id="a", output_path="/tmp/a.md", cost_usd=0.01)
        pending = list(store.list_by_status(Status.STARTED))
        assert len(pending) == 1
        assert pending[0].video_id == "b"

    def test_list_completed(self, store):
        store.mark_started(video_id="a", url="x")
        store.mark_completed(video_id="a", output_path="/tmp/a.md", cost_usd=0.01)
        store.mark_started(video_id="b", url="x")
        completed = list(store.list_by_status(Status.COMPLETED))
        assert len(completed) == 1
        assert completed[0].video_id == "a"

    def test_get_nonexistent_returns_none(self, store):
        assert store.get("does-not-exist") is None

    def test_resume_marks_started_without_completed_as_failed_interrupted(self, store, tmp_path):
        """Recovery semantics: on resume, any STARTED-but-not-COMPLETED video is interrupted."""
        store.mark_started(video_id="vid", url="x")
        # Simulate crash: don't call mark_completed.

        # New process starts, opens same job, calls reconcile()
        store2 = StateStore(root=tmp_path / "_state", job_id="job-test")
        interrupted = store2.reconcile_interrupted()
        assert "vid" in interrupted
        s = store2.get("vid")
        assert s.status == Status.FAILED_INTERRUPTED
        assert "interrupted" in (s.failure_reason or "").lower()

    def test_total_cost(self, store):
        store.mark_started(video_id="a", url="x")
        store.mark_completed(video_id="a", output_path="/tmp/a.md", cost_usd=0.05)
        store.mark_started(video_id="b", url="x")
        store.mark_completed(video_id="b", output_path="/tmp/b.md", cost_usd=0.07)
        store.mark_started(video_id="c", url="x")
        store.mark_failed(video_id="c", reason="net error")
        assert store.total_cost() == pytest.approx(0.12, abs=1e-6)

    def test_idempotent_write(self, store):
        """Calling mark_completed twice is idempotent (last write wins)."""
        store.mark_started(video_id="vid", url="x")
        store.mark_completed(video_id="vid", output_path="/tmp/v.md", cost_usd=0.05)
        store.mark_completed(video_id="vid", output_path="/tmp/v.md", cost_usd=0.05)
        # No exception
        assert store.get("vid").status == Status.COMPLETED

    def test_mark_skipped_records_status_and_output_path(self, store):
        store.mark_skipped(
            video_id="vid",
            url="https://youtube.com/watch?v=vid",
            title="My Video",
            duration_min=12.5,
            output_path="/tmp/vid/notes.md",
            last_generated_at="2026-06-01T10:00:00+00:00",
        )
        s = store.get("vid")
        assert s.status == Status.SKIPPED
        assert s.output_path == "/tmp/vid/notes.md"
        assert s.title == "My Video"
        assert s.duration_min == 12.5
        assert s.completed_at == "2026-06-01T10:00:00+00:00"
        assert s.started_at == "2026-06-01T10:00:00+00:00"

    def test_mark_skipped_appears_in_list_all(self, store):
        store.mark_started(video_id="a", url="x")
        store.mark_completed(video_id="a", output_path="/tmp/a.md", cost_usd=0.05)
        store.mark_skipped(
            video_id="b",
            url="https://youtube.com/watch?v=b",
            output_path="/tmp/b/notes.md",
        )
        all_states = list(store.list_all())
        assert len(all_states) == 2
        skipped = [s for s in all_states if s.status == Status.SKIPPED]
        assert len(skipped) == 1
        assert skipped[0].video_id == "b"


class TestVideoStateSerialization:
    def test_round_trip(self):
        now = datetime.now(UTC).isoformat()
        s = VideoState(
            video_id="vid",
            url="https://example/v=vid",
            status=Status.COMPLETED,
            started_at=now,
            completed_at=now,
            output_path="/tmp/note.md",
            cost_usd=0.05,
            failure_reason=None,
        )
        encoded = json.dumps(s.to_dict())
        decoded = VideoState.from_dict(json.loads(encoded))
        assert decoded == s
