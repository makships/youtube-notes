"""Tests for scripts/server.py."""

from __future__ import annotations

import uuid
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

import scripts.server as server_module
from scripts.server import _JOBS, _JOBS_LOCK, app

# base_url="http://localhost" (not the httpx default "http://testserver") so the
# CSRF middleware's Host check passes for every test in this file without each
# one having to set headers explicitly.
client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)


def _patch_generate(monkeypatch, fake_run_recipe):
    """Stub the shared generate step with a run_recipe-style fake (no diagram, no spec)."""
    monkeypatch.setattr(
        server_module,
        "_generate",
        lambda r, v, s, **k: (fake_run_recipe(r, v, s, **k), None, None),
    )


@pytest.fixture(autouse=True)
def clear_jobs():
    """Reset in-memory job registry before and after each test."""
    with _JOBS_LOCK:
        _JOBS.clear()
    yield
    with _JOBS_LOCK:
        _JOBS.clear()


# ---------------------------------------------------------------------------
# GET /
# ---------------------------------------------------------------------------


def test_index_returns_html():
    resp = client.get("/")
    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]


def test_index_contains_title():
    resp = client.get("/")
    assert "youtube-notes" in resp.text


def test_index_contains_youtube_tab():
    resp = client.get("/")
    assert "YouTube" in resp.text


def test_index_contains_recipe_radios():
    resp = client.get("/")
    assert "recipe-radios" in resp.text
    # recipe-radios div is populated by JS; model radio buttons are static HTML


def test_index_contains_model_radios():
    resp = client.get("/")
    assert "Haiku" in resp.text
    assert "Sonnet" in resp.text
    assert 'name="model"' in resp.text


def test_index_drive_tab_enabled():
    """The Drive tab is now wired (no longer a 'Coming in Phase 3' placeholder)."""
    resp = client.get("/")
    assert "Google Drive" in resp.text
    assert "Phase 3" not in resp.text
    assert "switchTab('drive', this)" in resp.text


def test_index_contains_drive_form():
    resp = client.get("/")
    assert 'id="drive-form"' in resp.text
    assert 'id="drive-url"' in resp.text
    assert "submitDriveJob" in resp.text


def test_index_contains_local_file_mode():
    """Drive tab offers a Local file mode that submits source='local'."""
    resp = client.get("/")
    assert 'name="drive-mode"' in resp.text
    assert "Local file" in resp.text
    assert "onDriveModeChange" in resp.text
    assert "'local' : 'drive'" in resp.text


# ---------------------------------------------------------------------------
# GET /api/recipes
# ---------------------------------------------------------------------------


def test_list_recipes_returns_200():
    resp = client.get("/api/recipes")
    assert resp.status_code == 200


def test_list_recipes_contains_notes():
    resp = client.get("/api/recipes")
    data = resp.json()
    assert "recipes" in data
    names = [r["name"] for r in data["recipes"]]
    assert "notes" in names


def test_list_recipes_each_has_name():
    resp = client.get("/api/recipes")
    for recipe in resp.json()["recipes"]:
        assert "name" in recipe
        assert isinstance(recipe["name"], str)


# ---------------------------------------------------------------------------
# POST /api/jobs
# ---------------------------------------------------------------------------


def _noop_run_job(job_id: str, req) -> None:
    """Fake runner that immediately marks job done."""
    with _JOBS_LOCK:
        _JOBS[job_id]["status"] = "done"


def test_submit_job_returns_job_id():
    with patch.object(server_module, "_run_job", side_effect=_noop_run_job):
        resp = client.post("/api/jobs", json={"url": "https://youtube.com/watch?v=abc123"})
    assert resp.status_code == 200
    data = resp.json()
    assert "job_id" in data
    assert data["job_id"].startswith("ui-")


def test_submit_job_default_recipe_is_notes():
    with patch.object(server_module, "_run_job", side_effect=_noop_run_job):
        resp = client.post("/api/jobs", json={"url": "https://youtube.com/watch?v=abc123"})
    assert resp.status_code == 200


def test_submit_job_invalid_recipe_returns_400():
    resp = client.post(
        "/api/jobs",
        json={"url": "https://youtube.com/watch?v=abc", "recipe": "nonexistent-recipe"},
    )
    assert resp.status_code == 400
    assert "nonexistent-recipe" in resp.json()["detail"]


def test_submit_job_registers_in_jobs():
    with patch.object(server_module, "_run_job", side_effect=_noop_run_job):
        resp = client.post("/api/jobs", json={"url": "https://youtube.com/watch?v=abc123"})
    job_id = resp.json()["job_id"]
    with _JOBS_LOCK:
        assert job_id in _JOBS


def test_submit_job_with_sonnet_flag():
    with patch.object(server_module, "_run_job", side_effect=_noop_run_job):
        resp = client.post(
            "/api/jobs",
            json={"url": "https://youtube.com/watch?v=abc123", "sonnet": True},
        )
    assert resp.status_code == 200


def test_submit_job_with_cost_cap():
    with patch.object(server_module, "_run_job", side_effect=_noop_run_job):
        resp = client.post(
            "/api/jobs",
            json={"url": "https://youtube.com/watch?v=abc123", "cost_cap": 1.0},
        )
    assert resp.status_code == 200


# ---------------------------------------------------------------------------
# GET /api/jobs/{job_id}
# ---------------------------------------------------------------------------


def test_get_job_not_found():
    resp = client.get("/api/jobs/ui-nonexistent")
    assert resp.status_code == 404


def test_get_job_returns_state(tmp_path, monkeypatch):
    monkeypatch.setattr(server_module, "_STATE_ROOT", tmp_path / "_state")
    job_id = f"ui-{uuid.uuid4().hex[:8]}"
    with _JOBS_LOCK:
        _JOBS[job_id] = {"status": "done", "total": 0}

    resp = client.get(f"/api/jobs/{job_id}")
    assert resp.status_code == 200
    data = resp.json()
    assert data["job_id"] == job_id
    assert data["status"] == "done"
    assert "videos" in data
    assert "completed" in data
    assert "failed" in data
    assert "total_cost_usd" in data


def test_get_job_counts_state_files(tmp_path, monkeypatch):
    monkeypatch.setattr(server_module, "_STATE_ROOT", tmp_path / "_state")
    job_id = f"ui-{uuid.uuid4().hex[:8]}"
    with _JOBS_LOCK:
        _JOBS[job_id] = {"status": "done", "total": 2}

    from scripts.state import StateStore

    state = StateStore(root=tmp_path / "_state", job_id=job_id)
    state.mark_started(video_id="vid001", url="https://youtube.com/watch?v=vid001")
    state.mark_completed(video_id="vid001", output_path="/tmp/vid001.md", cost_usd=0.04)
    state.mark_started(video_id="vid002", url="https://youtube.com/watch?v=vid002")
    state.mark_failed(video_id="vid002", reason="transcript unavailable", url="")

    resp = client.get(f"/api/jobs/{job_id}")
    data = resp.json()
    assert data["completed"] == 1
    assert data["failed"] == 1
    assert len(data["videos"]) == 2
    assert abs(data["total_cost_usd"] - 0.04) < 0.0001


# ---------------------------------------------------------------------------
# GET /api/jobs
# ---------------------------------------------------------------------------


def test_list_jobs_empty():
    resp = client.get("/api/jobs")
    assert resp.status_code == 200
    assert resp.json()["jobs"] == []


def test_list_jobs_returns_registered_jobs():
    with _JOBS_LOCK:
        _JOBS["ui-aaa"] = {"status": "done", "total": 1}
        _JOBS["ui-bbb"] = {"status": "running", "total": 3}

    resp = client.get("/api/jobs")
    data = resp.json()
    ids = [j["job_id"] for j in data["jobs"]]
    assert "ui-aaa" in ids
    assert "ui-bbb" in ids


def test_list_jobs_capped_at_20():
    with _JOBS_LOCK:
        for i in range(25):
            _JOBS[f"ui-{i:03d}"] = {"status": "done", "total": 0}

    resp = client.get("/api/jobs")
    assert len(resp.json()["jobs"]) == 20


# ---------------------------------------------------------------------------
# _detect_kind
# ---------------------------------------------------------------------------


def test_detect_kind_video_url():
    from scripts.server import _detect_kind

    assert _detect_kind("https://www.youtube.com/watch?v=abc123") == "video"


def test_detect_kind_playlist_url():
    from scripts.server import _detect_kind

    assert _detect_kind("https://www.youtube.com/playlist?list=PLabc123") == "playlist"


def test_detect_kind_watch_with_list_is_video():
    from scripts.server import _detect_kind

    assert _detect_kind("https://www.youtube.com/watch?v=abc&list=PLxyz") == "video"


# ---------------------------------------------------------------------------
# GET /api/jobs/{job_id} — skipped count
# ---------------------------------------------------------------------------


def test_get_job_counts_skipped_videos(tmp_path, monkeypatch):
    monkeypatch.setattr(server_module, "_STATE_ROOT", tmp_path / "_state")
    job_id = f"ui-{uuid.uuid4().hex[:8]}"
    with _JOBS_LOCK:
        _JOBS[job_id] = {"status": "done", "total": 2}

    from scripts.state import StateStore

    state = StateStore(root=tmp_path / "_state", job_id=job_id)
    state.mark_started(video_id="vid001", url="https://youtube.com/watch?v=vid001")
    state.mark_completed(video_id="vid001", output_path="/tmp/vid001/notes.md", cost_usd=0.04)
    state.mark_skipped(
        video_id="vid002",
        url="https://youtube.com/watch?v=vid002",
        output_path="/tmp/vid002/notes.md",
    )

    resp = client.get(f"/api/jobs/{job_id}")
    data = resp.json()
    assert data["completed"] == 1
    assert data["skipped"] == 1
    assert data["failed"] == 0
    assert len(data["videos"]) == 2
    skipped_video = next(v for v in data["videos"] if v["video_id"] == "vid002")
    assert skipped_video["status"] == "skipped"
    assert skipped_video["output_path"] == "/tmp/vid002/notes.md"


# ---------------------------------------------------------------------------
# HTML JS correctness
# ---------------------------------------------------------------------------


def test_html_js_has_no_broken_regex():
    r"""A Python string escape once produced the broken JS regex `replace(/\/g,'/')`.

    The triple-quoted template processed `\\/` down to `\/`, which JavaScript
    parses as an unterminated regex/string and silences the whole <script>.
    Guard against that exact sequence ever reappearing in the served HTML.
    """
    resp = client.get("/")
    broken = ".replace(" + chr(47) + chr(92) + chr(47) + "g,'/')"
    assert broken not in resp.text


def test_html_js_playlist_banner_visible_only_for_video_in_playlist():
    """The detectUrlKind function must be present and handle v= + list= URLs."""
    resp = client.get("/")
    assert "detectUrlKind" in resp.text
    assert "video-in-playlist" in resp.text
    assert "playlist_scope" in resp.text


def test_html_default_model_is_haiku():
    resp = client.get("/")
    html = resp.text
    # The form matches the recipe and CLI: Haiku is checked; Sonnet stays the first, opt-in option.
    # Videos an hour or longer still move to Sonnet on their own (recipe auto_upgrade_minutes).
    sonnet_pos = html.find('value="sonnet"')
    haiku_pos = html.find('value="haiku"')
    assert sonnet_pos != -1
    assert haiku_pos != -1
    assert "checked" in html[haiku_pos : haiku_pos + 30]
    assert "checked" not in html[sonnet_pos : sonnet_pos + 30]


def test_faq_page_returns_200():
    resp = client.get("/faq")
    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]


def test_faq_page_contains_output_locations():
    resp = client.get("/faq")
    assert "notes-location" in resp.text
    assert "transcript-location" in resp.text
    assert "transcript.md" in resp.text
    assert "SecondBrain" in resp.text


def test_faq_page_documents_google_drive():
    resp = client.get("/faq")
    html = resp.text
    assert 'id="google-drive"' in html
    # Both source modes and the corporate-403 fallback must be documented
    assert "Local file" in html
    assert "403" in html
    assert "yt-notes local" in html
    assert "Workspace" in html


# ---------------------------------------------------------------------------
# _run_job error handling
# ---------------------------------------------------------------------------


def test_run_job_marks_failed_when_enumerate_raises(tmp_path, monkeypatch):
    """If enumerate() throws, job status must become 'failed', not stuck 'running'."""
    import threading

    from scripts.server import JobRequest as _JobRequest
    from scripts.server import _run_job
    from scripts.sources import youtube as yt_mod
    from scripts.sources.youtube import YtDlpError

    monkeypatch.setattr(server_module, "_STATE_ROOT", tmp_path / "_state")

    # Patch YouTubeUrlSource.enumerate to raise immediately
    def _boom(*_):
        raise YtDlpError("yt-dlp timeout after 60s")

    monkeypatch.setattr(yt_mod.YouTubeUrlSource, "enumerate", _boom)

    job_id = f"ui-{uuid.uuid4().hex[:8]}"
    with _JOBS_LOCK:
        _JOBS[job_id] = {"status": "running", "total": 0}

    req = _JobRequest(url="https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=PLfake")
    done = threading.Event()

    def _run_and_signal():
        _run_job(job_id, req)
        done.set()

    t = threading.Thread(target=_run_and_signal, daemon=True)
    t.start()
    done.wait(timeout=5)

    with _JOBS_LOCK:
        status = _JOBS[job_id]["status"]
    assert status == "failed", f"Expected 'failed', got {status!r}"


def test_submit_job_with_drive_source_stores_source():
    """Submitting source='drive' registers the job tagged as a Drive job."""
    with patch.object(server_module, "_run_job", side_effect=_noop_run_job):
        resp = client.post(
            "/api/jobs",
            json={"url": "https://drive.google.com/file/d/abc123/view", "source": "drive"},
        )
    assert resp.status_code == 200
    job_id = resp.json()["job_id"]
    with _JOBS_LOCK:
        assert _JOBS[job_id]["source"] == "drive"


def test_submit_job_default_source_is_youtube():
    with patch.object(server_module, "_run_job", side_effect=_noop_run_job):
        resp = client.post("/api/jobs", json={"url": "https://youtu.be/x"})
    job_id = resp.json()["job_id"]
    with _JOBS_LOCK:
        assert _JOBS[job_id]["source"] == "youtube"


def test_run_job_drive_source_uses_whisper_path(tmp_path, monkeypatch):
    """source='drive' must enumerate via DriveFileSource and transcribe via Whisper,
    never the YouTube transcript fetch."""
    import dataclasses

    import scripts.recipes.loader as loader_mod
    from scripts.recipes.runner import RecipeResult
    from scripts.server import JobRequest as _JobRequest
    from scripts.server import _run_job_inner
    from scripts.sources import VideoRef

    monkeypatch.setattr(server_module, "_STATE_ROOT", tmp_path / "_state")

    # Redirect the recipe output dir into tmp so nothing touches the real vault.
    orig_load = loader_mod.load_recipe
    monkeypatch.setattr(
        loader_mod,
        "load_recipe",
        lambda p: dataclasses.replace(orig_load(p), output_dir=str(tmp_path / "out")),
    )

    drive_ref = VideoRef(
        video_id="abc123",
        url="https://drive.google.com/file/d/abc123/view",
        title="Team Sync",
        channel="",
        channel_handle=None,
        published_date="2026-06-21",
        duration_min=12.0,
        description="",
        source_kind="drive",
    )

    class _FakeDriveSource:
        def __init__(self, _url, *, remote=None):
            pass

        def enumerate(self):
            return [drive_ref]

    drive_called: list[VideoRef] = []

    def _fake_drive_transcript(video, **_):
        drive_called.append(video)
        return []

    def _fail_yt_transcript(*_a, **_k):
        raise AssertionError("YouTube fetch_transcript must not be called for Drive jobs")

    result = RecipeResult(
        markdown="# notes",
        normalized_tags={},
        model_used="claude-haiku-4-5-20251001",
        cost_usd=0.39,
        prompt_version="v1",
    )

    monkeypatch.setattr(server_module, "DriveFileSource", _FakeDriveSource)
    monkeypatch.setattr(server_module, "fetch_drive_transcript", _fake_drive_transcript)
    monkeypatch.setattr(server_module, "fetch_transcript", _fail_yt_transcript)
    _patch_generate(monkeypatch, lambda *a, **k: result)
    monkeypatch.setattr(server_module, "_write_outputs", lambda *a, **k: tmp_path / "out" / "n.md")
    monkeypatch.setattr(server_module, "_save_companion_transcript", lambda *a, **k: None)
    monkeypatch.setattr(server_module, "update_index_for_video", lambda **k: None)

    job_id = f"ui-{uuid.uuid4().hex[:8]}"
    with _JOBS_LOCK:
        _JOBS[job_id] = {"status": "running", "total": 0, "source": "drive"}

    req = _JobRequest(url=drive_ref.url, source="drive")
    _run_job_inner(job_id, req)

    assert drive_called == [drive_ref]
    with _JOBS_LOCK:
        assert _JOBS[job_id]["status"] == "done"


def test_run_job_local_source_uses_local_transcript(tmp_path, monkeypatch):
    """source='local' must enumerate via LocalFileSource and transcribe locally,
    never via yt-dlp/Drive or the YouTube transcript fetch."""
    import dataclasses

    import scripts.recipes.loader as loader_mod
    from scripts.recipes.runner import RecipeResult
    from scripts.server import JobRequest as _JobRequest
    from scripts.server import _run_job_inner
    from scripts.sources import VideoRef

    monkeypatch.setattr(server_module, "_STATE_ROOT", tmp_path / "_state")

    orig_load = loader_mod.load_recipe
    monkeypatch.setattr(
        loader_mod,
        "load_recipe",
        lambda p: dataclasses.replace(orig_load(p), output_dir=str(tmp_path / "out")),
    )

    local_ref = VideoRef(
        video_id="local-abc",
        url="file:///tmp/rec.mp4",
        title="Recording",
        channel="",
        channel_handle=None,
        published_date="unknown",
        duration_min=10.0,
        description="",
        source_kind="local",
    )

    class _FakeLocalSource:
        def __init__(self, _path):
            pass

        def enumerate(self):
            return [local_ref]

    local_called: list[VideoRef] = []

    def _fake_local_transcript(video, **_):
        local_called.append(video)
        return []

    def _fail(*_a, **_k):
        raise AssertionError("only fetch_local_transcript may run for local jobs")

    result = RecipeResult(
        markdown="# notes",
        normalized_tags={},
        model_used="claude-haiku-4-5-20251001",
        cost_usd=0.39,
        prompt_version="v1",
    )

    monkeypatch.setattr(server_module, "LocalFileSource", _FakeLocalSource)
    monkeypatch.setattr(server_module, "fetch_local_transcript", _fake_local_transcript)
    monkeypatch.setattr(server_module, "fetch_drive_transcript", _fail)
    monkeypatch.setattr(server_module, "fetch_transcript", _fail)
    _patch_generate(monkeypatch, lambda *a, **k: result)
    monkeypatch.setattr(server_module, "_write_outputs", lambda *a, **k: tmp_path / "out" / "n.md")
    monkeypatch.setattr(server_module, "_save_companion_transcript", lambda *a, **k: None)
    monkeypatch.setattr(server_module, "update_index_for_video", lambda **k: None)

    job_id = f"ui-{uuid.uuid4().hex[:8]}"
    with _JOBS_LOCK:
        _JOBS[job_id] = {"status": "running", "total": 0, "source": "local"}

    req = _JobRequest(url=local_ref.url, source="local")
    _run_job_inner(job_id, req)

    assert local_called == [local_ref]
    with _JOBS_LOCK:
        assert _JOBS[job_id]["status"] == "done"


def test_html_js_resolves_video_scope_strips_playlist_params():
    """resolveSubmitUrl must strip list=/index=/t= when scope is 'video'."""
    resp = client.get("/")
    html = resp.text
    # The function must be present and handle single-video extraction
    assert "resolveSubmitUrl" in html
    # Must build a clean URL with only the v= param for video scope
    assert "searchParams.get('v')" in html


# ---------------------------------------------------------------------------
# GET /api/rclone-remotes
# ---------------------------------------------------------------------------


class TestRcloneRemotesEndpoint:
    def test_lists_remotes_without_trailing_colon(self, monkeypatch):
        class R:
            returncode = 0
            stdout = "gdrive:\ngdrive-ge:\ngdrive-personal:\n"

        monkeypatch.setattr(server_module.subprocess, "run", lambda *a, **k: R())
        resp = client.get("/api/rclone-remotes")
        assert resp.status_code == 200
        assert resp.json()["remotes"] == ["gdrive", "gdrive-ge", "gdrive-personal"]

    def test_missing_rclone_returns_empty_not_error(self, monkeypatch):
        """The UI falls back to the default remote; a missing binary must not 500."""

        def boom(*a, **k):
            raise FileNotFoundError("rclone")

        monkeypatch.setattr(server_module.subprocess, "run", boom)
        resp = client.get("/api/rclone-remotes")
        assert resp.status_code == 200
        assert resp.json()["remotes"] == []

    def test_nonzero_exit_returns_empty(self, monkeypatch):
        class R:
            returncode = 1
            stdout = ""

        monkeypatch.setattr(server_module.subprocess, "run", lambda *a, **k: R())
        assert client.get("/api/rclone-remotes").json()["remotes"] == []


# ---------------------------------------------------------------------------
# GET /api/local-files
# ---------------------------------------------------------------------------


class TestLocalFilesEndpoint:
    def test_lists_media_newest_first(self, monkeypatch, tmp_path):
        old = tmp_path / "old.mp4"
        new = tmp_path / "new.mov"
        old.write_bytes(b"a")
        new.write_bytes(b"b")
        import os

        os.utime(old, (1_000_000, 1_000_000))
        os.utime(new, (2_000_000, 2_000_000))

        monkeypatch.setattr(server_module, "_LOCAL_PICKER_DIR", tmp_path)
        names = [f["name"] for f in client.get("/api/local-files").json()["files"]]
        assert names == ["new.mov", "old.mp4"]

    def test_filters_non_media_extensions(self, monkeypatch, tmp_path):
        (tmp_path / "keep.mp4").write_bytes(b"a")
        (tmp_path / "skip.pdf").write_bytes(b"a")
        (tmp_path / "skip.txt").write_bytes(b"a")

        monkeypatch.setattr(server_module, "_LOCAL_PICKER_DIR", tmp_path)
        names = [f["name"] for f in client.get("/api/local-files").json()["files"]]
        assert names == ["keep.mp4"]

    def test_skips_dotfiles_and_directories(self, monkeypatch, tmp_path):
        (tmp_path / ".hidden.mp4").write_bytes(b"a")
        (tmp_path / "adir.mp4").mkdir()
        (tmp_path / "real.mp4").write_bytes(b"a")

        monkeypatch.setattr(server_module, "_LOCAL_PICKER_DIR", tmp_path)
        names = [f["name"] for f in client.get("/api/local-files").json()["files"]]
        assert names == ["real.mp4"]

    def test_returns_absolute_path_the_browser_cannot_supply(self, monkeypatch, tmp_path):
        """The whole point of the endpoint: a web page cannot read a file's
        absolute path, so the server must hand it over."""
        (tmp_path / "rec.mp4").write_bytes(b"a")
        monkeypatch.setattr(server_module, "_LOCAL_PICKER_DIR", tmp_path)
        entry = client.get("/api/local-files").json()["files"][0]
        assert entry["path"] == str(tmp_path / "rec.mp4")

    def test_respects_limit(self, monkeypatch, tmp_path):
        for i in range(server_module._LOCAL_PICKER_LIMIT + 10):
            (tmp_path / f"v{i:03d}.mp4").write_bytes(b"a")
        monkeypatch.setattr(server_module, "_LOCAL_PICKER_DIR", tmp_path)
        files = client.get("/api/local-files").json()["files"]
        assert len(files) == server_module._LOCAL_PICKER_LIMIT

    def test_missing_dir_returns_empty(self, monkeypatch, tmp_path):
        monkeypatch.setattr(server_module, "_LOCAL_PICKER_DIR", tmp_path / "nope")
        assert client.get("/api/local-files").json()["files"] == []


class TestLocalFilesErrorPath:
    def test_skips_files_whose_stat_fails(self, monkeypatch, tmp_path):
        """A file that vanishes or becomes unreadable mid-listing is skipped,
        not a 500."""
        (tmp_path / "ok.mp4").write_bytes(b"a")
        (tmp_path / "bad.mp4").write_bytes(b"a")

        real_stat = Path.stat

        def flaky_stat(self, *a, **k):
            if self.name == "bad.mp4":
                raise OSError("permission denied")
            return real_stat(self, *a, **k)

        monkeypatch.setattr(server_module, "_LOCAL_PICKER_DIR", tmp_path)
        monkeypatch.setattr(Path, "stat", flaky_stat)
        # Call the endpoint function directly: patching Path.stat globally would
        # otherwise leak into Starlette's own filesystem calls and 500.
        result = server_module.list_local_files()
        assert [f["name"] for f in result["files"]] == ["ok.mp4"]


class TestOpenFolderEndpoint:
    """Bundled into this branch from prior uncommitted work — it has a path
    check, so it needs coverage before merging."""

    def test_rejects_path_outside_allowed_roots(self, monkeypatch, tmp_path):
        monkeypatch.setattr(server_module, "_allowed_roots", lambda: [tmp_path / "allowed"])
        popen_calls = []
        monkeypatch.setattr(
            server_module.subprocess, "Popen", lambda *a, **k: popen_calls.append(a)
        )

        resp = client.post("/api/open-folder", params={"path": "/etc"})
        assert resp.status_code == 403
        assert popen_calls == [], "must not launch Finder on a rejected path"

    def test_opens_parent_folder_of_a_file(self, monkeypatch, tmp_path):
        root = tmp_path / "allowed"
        (root / "vid__abc").mkdir(parents=True)
        note = root / "vid__abc" / "notes.md"
        note.write_text("x")

        monkeypatch.setattr(server_module, "_allowed_roots", lambda: [root])
        popen_calls = []
        monkeypatch.setattr(
            server_module.subprocess, "Popen", lambda *a, **k: popen_calls.append(a)
        )

        resp = client.post("/api/open-folder", params={"path": str(note)})
        assert resp.status_code == 200
        assert resp.json()["opened"] == str(note.parent)
        assert len(popen_calls) == 1

    def test_opens_directory_as_itself(self, monkeypatch, tmp_path):
        root = tmp_path / "allowed"
        target = root / "vid__abc"
        target.mkdir(parents=True)

        monkeypatch.setattr(server_module, "_allowed_roots", lambda: [root])
        monkeypatch.setattr(server_module.subprocess, "Popen", lambda *a, **k: None)

        resp = client.post("/api/open-folder", params={"path": str(target)})
        assert resp.json()["opened"] == str(target)


def test_job_error_message_is_captured_not_just_status(monkeypatch, tmp_path):
    """A job that dies in enumerate() has no video rows, so the error string is
    the only thing the UI can show. Asserting status alone would let a
    regression that drops the message ship green."""

    class _ExplodingSource:
        def __init__(self, _url, *, remote=None):
            pass

        def enumerate(self):
            raise RuntimeError("rclone failed fetching metadata: 403 Forbidden")

    monkeypatch.setattr(server_module, "DriveFileSource", _ExplodingSource)

    job_id = f"ui-{uuid.uuid4().hex[:8]}"
    with _JOBS_LOCK:
        _JOBS[job_id] = {"status": "running", "total": 0, "source": "drive"}

    req = server_module.JobRequest(url="https://drive.google.com/file/d/abc/view", source="drive")
    server_module._run_job(job_id, req)

    with _JOBS_LOCK:
        meta = _JOBS[job_id]
    assert meta["status"] == "failed"
    assert meta.get("error"), "error message must be captured for the UI to display"
    assert "403" in meta["error"]

    resp = client.get(f"/api/jobs/{job_id}")
    assert resp.json()["error"] and "403" in resp.json()["error"]


def test_drive_duration_backfilled_from_whisper_segments(monkeypatch, tmp_path):
    """Drive metadata is resolved without downloading, so duration_min starts at
    0.0. Without a backfill every Drive note's frontmatter and the Drive index
    CSV would record a false "0.0 min"."""
    from scripts.sources import TranscriptSegment, VideoRef

    drive_ref = VideoRef(
        video_id="abc123",
        url="https://drive.google.com/file/d/abc123/view",
        title="Meeting",
        channel="",
        channel_handle=None,
        published_date="unknown",
        duration_min=0.0,  # the sentinel enumerate() produces
        description="",
        source_kind="drive",
    )

    class _FakeDriveSource:
        def __init__(self, _url, *, remote=None):
            pass

        def enumerate(self):
            return [drive_ref]

    # Last segment ends at 150s -> 2.5 min
    segments = [
        TranscriptSegment(start=0.0, duration=10.0, text="hello"),
        TranscriptSegment(start=120.0, duration=30.0, text="bye"),
    ]

    seen: list[VideoRef] = []

    class _Result:
        cost_usd = 0.0
        prompt_tokens = 0
        completion_tokens = 0
        cache_read_tokens = 0
        cache_create_tokens = 0
        llm_elapsed_sec = 0.0
        markdown = "# x"
        html = "<h1>x</h1>"
        frontmatter: dict = {}

    def _capture_run_recipe(_recipe, video, _segments, **_kw):
        seen.append(video)
        return _Result()

    monkeypatch.setattr(server_module, "DriveFileSource", _FakeDriveSource)
    monkeypatch.setattr(server_module, "fetch_drive_transcript", lambda *a, **k: segments)
    _patch_generate(monkeypatch, _capture_run_recipe)
    monkeypatch.setattr(server_module, "_write_outputs", lambda *a, **k: tmp_path / "n.md")
    monkeypatch.setattr(server_module, "_save_companion_transcript", lambda *a, **k: None)
    monkeypatch.setattr(server_module, "update_index_for_video", lambda **k: None)

    job_id = f"ui-{uuid.uuid4().hex[:8]}"
    with _JOBS_LOCK:
        _JOBS[job_id] = {"status": "running", "total": 0, "source": "drive"}

    req = server_module.JobRequest(url=drive_ref.url, source="drive")
    server_module._run_job_inner(job_id, req)

    assert seen, "run_recipe was never reached"
    assert seen[0].duration_min == 2.5, f"expected backfilled 2.5, got {seen[0].duration_min}"


def test_duration_not_overwritten_when_already_known(monkeypatch, tmp_path):
    """A YouTube/local ref that already has a real duration must be left alone."""
    from scripts.sources import TranscriptSegment, VideoRef

    ref = VideoRef(
        video_id="yt1",
        url="https://youtube.com/watch?v=yt1",
        title="T",
        channel="c",
        channel_handle=None,
        published_date="2026-01-01",
        duration_min=42.0,
        description="",
        source_kind="youtube",
    )

    seen: list[VideoRef] = []

    class _Result:
        cost_usd = 0.0
        prompt_tokens = 0
        completion_tokens = 0
        cache_read_tokens = 0
        cache_create_tokens = 0
        llm_elapsed_sec = 0.0
        markdown = "# x"
        html = "<h1>x</h1>"
        frontmatter: dict = {}

    monkeypatch.setattr(
        server_module,
        "YouTubeUrlSource",
        lambda _u: type("S", (), {"enumerate": lambda _s: [ref]})(),
    )
    monkeypatch.setattr(
        server_module,
        "fetch_transcript",
        lambda _v: [TranscriptSegment(start=0.0, duration=5.0, text="x")],
    )
    _patch_generate(monkeypatch, lambda _r, video, _s, **_k: (seen.append(video), _Result())[1])
    monkeypatch.setattr(server_module, "_write_outputs", lambda *a, **k: tmp_path / "n.md")
    monkeypatch.setattr(server_module, "_save_companion_transcript", lambda *a, **k: None)
    monkeypatch.setattr(server_module, "update_index_for_video", lambda **k: None)

    job_id = f"ui-{uuid.uuid4().hex[:8]}"
    with _JOBS_LOCK:
        _JOBS[job_id] = {"status": "running", "total": 0, "source": "youtube"}

    server_module._run_job_inner(job_id, server_module.JobRequest(url=ref.url, source="youtube"))
    assert seen and seen[0].duration_min == 42.0


# ---------------------------------------------------------------------------
# Cross-origin / CSRF protection middleware
# ---------------------------------------------------------------------------


class TestCrossOriginProtection:
    def test_rejects_post_with_foreign_origin(self):
        resp = client.post(
            "/api/jobs",
            json={"url": "https://youtube.com/watch?v=abc123"},
            headers={"Origin": "https://evil.example"},
        )
        assert resp.status_code == 403

    def test_allows_post_with_localhost_origin(self):
        with patch.object(server_module, "_run_job", side_effect=_noop_run_job):
            resp = client.post(
                "/api/jobs",
                json={"url": "https://youtube.com/watch?v=abc123"},
                headers={"Origin": "http://localhost:8080"},
            )
        assert resp.status_code != 403

    def test_allows_post_with_127_0_0_1_origin(self):
        with patch.object(server_module, "_run_job", side_effect=_noop_run_job):
            resp = client.post(
                "/api/jobs",
                json={"url": "https://youtube.com/watch?v=abc123"},
                headers={"Origin": "http://127.0.0.1:8080"},
            )
        assert resp.status_code != 403

    def test_allows_post_with_no_origin_or_referer(self):
        """curl and the CLI send neither header; CSRF requires a browser to
        attach one, so a request with neither must not be rejected."""
        with patch.object(server_module, "_run_job", side_effect=_noop_run_job):
            resp = client.post("/api/jobs", json={"url": "https://youtube.com/watch?v=abc123"})
        assert resp.status_code != 403

    def test_rejects_post_with_foreign_referer_and_no_origin(self):
        resp = client.post(
            "/api/jobs",
            json={"url": "https://youtube.com/watch?v=abc123"},
            headers={"Referer": "https://evil.example/page"},
        )
        assert resp.status_code == 403

    def test_rejects_foreign_host_header(self):
        """DNS-rebinding defense: a rebound domain still sends its own
        hostname in Host even though the browser resolved it to 127.0.0.1."""
        resp = client.get("/", headers={"Host": "evil.example"})
        assert resp.status_code == 403

    def test_get_index_with_no_origin_still_works(self):
        """A top-level browser navigation sends no Origin header at all, so
        the embedded UI's own page load must not be blocked."""
        resp = client.get("/")
        assert resp.status_code == 200

    def test_get_recipes_unaffected_by_middleware(self):
        """A pre-existing endpoint must still work unchanged after adding the
        middleware."""
        resp = client.get("/api/recipes")
        assert resp.status_code == 200


def test_allows_ipv6_loopback_host():
    """http://[::1]:8080 is a legitimate way to reach the local server; the Host
    check must not 403 it."""
    resp = client.get("/api/recipes", headers={"Host": "[::1]:8080"})
    assert resp.status_code == 200
