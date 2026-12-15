"""FastAPI local UI for youtube-notes — http://localhost:8080.

Start: yt-notes serve
  or:  uvicorn scripts.server:app --host 127.0.0.1 --port 8080
"""

from __future__ import annotations

import subprocess
import threading
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel

from scripts.cli import (
    RECIPES_DIR,
    _generate,
    _output_paths,
    _save_companion_transcript,
    _video_dir,
    _write_outputs,
)
from scripts.drive_transcript import fetch_drive_transcript
from scripts.index_writer import update_index_for_video
from scripts.local_transcript import fetch_local_transcript
from scripts.models import class_label
from scripts.recipes.loader import load_recipes_dir
from scripts.sources.drive import DriveFileSource
from scripts.sources.local import LocalFileSource
from scripts.sources.youtube import YouTubePlaylistUrlSource, YouTubeUrlSource
from scripts.state import StateStore, Status
from scripts.transcript import fetch_transcript

app = FastAPI(title="youtube-notes")

_STATE_ROOT = Path("_state")
_JOBS: dict[str, dict[str, Any]] = {}
_JOBS_LOCK = threading.Lock()
_CANCELLED: set[str] = set()


# ---------------------------------------------------------------------------
# CSRF / cross-origin protection
# ---------------------------------------------------------------------------

#: Hostnames (port stripped before comparing) this server accepts as "itself".
#: Any port matches — `yt-notes serve` doesn't pin one, and the comparison
#: strips the port anyway — so this only needs to list bare hostnames. Kept
#: as a module constant so it's greppable and directly testable.
_ALLOWED_HOSTNAMES = frozenset({"localhost", "127.0.0.1", "::1"})

#: State-changing methods that get the Origin/Referer same-origin check. GET
#: is exempt from *this* check (though not from the Host check below) because
#: a plain GET has no side effect for a forged cross-site request to exploit.
_CSRF_CHECKED_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def _hostname_of(header_value: str) -> str | None:
    """Pull the bare hostname (no scheme, no port) out of a URL-shaped header value.

    Works for Origin/Referer ("https://evil.example/x") and for Host
    ("evil.example:8080", which has no scheme) by forcing a "//" prefix when
    one isn't already present, so urlparse always has a netloc to pull the
    host out of instead of misreading the value as a path.
    """
    if "//" not in header_value:
        header_value = f"//{header_value}"
    return urlparse(header_value).hostname


def _is_allowed_host(hostname: str | None) -> bool:
    return hostname is not None and hostname.lower() in _ALLOWED_HOSTNAMES


@app.middleware("http")
async def _block_cross_origin_requests(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """Reject CSRF and DNS-rebinding attempts against the local server.

    The server binds 127.0.0.1 with no other access control, and
    POST /api/jobs intentionally accepts an arbitrary filesystem path for
    source="local" (CLI parity with `yt-notes local <path>`). Without this
    check, any web page the user has open in another tab — or a DNS-rebinding
    attack that resolves an attacker-controlled domain to 127.0.0.1 — could
    drive this server into reading and uploading an arbitrary local file to
    the Whisper API. Restricting *which paths* are readable would be the
    wrong fix (local-file access is the intended feature); verifying the
    request actually came from this app's own origin is the right one.

    Host is validated for every request, state-changing or not — it's the
    only defense against DNS rebinding, since a rebound domain still sends
    *its own* hostname in the Host header even though the browser resolved it
    to 127.0.0.1.
    """
    if not _is_allowed_host(_hostname_of(request.headers.get("host", ""))):
        return JSONResponse(status_code=403, content={"detail": "Host not allowed"})

    if request.method in _CSRF_CHECKED_METHODS:
        # Prefer Origin (more reliable — Referer can be stripped by privacy
        # settings/extensions); fall back to Referer only when Origin is
        # absent entirely, per the "reject if either names a foreign host"
        # rule. A request with neither header present is not a browser CSRF
        # attempt: cross-site forgery works because the *victim's browser*
        # attaches Origin (or, failing that, Referer) automatically when it
        # fires the forged request — the attacker's page can't suppress that.
        # curl, the `yt-notes` CLI, and FastAPI's TestClient all send neither
        # header, so rejecting here would only break those legitimate
        # callers; it would not stop an actual attack, since a real
        # browser-driven CSRF request always carries at least one of the two.
        origin_or_referer = request.headers.get("origin") or request.headers.get("referer")
        if origin_or_referer is not None and not _is_allowed_host(_hostname_of(origin_or_referer)):
            return JSONResponse(
                status_code=403, content={"detail": "Cross-origin request rejected"}
            )

    return await call_next(request)


# ---------------------------------------------------------------------------
# Request / job models
# ---------------------------------------------------------------------------


class JobRequest(BaseModel):
    url: str
    recipe: str = "notes"
    sonnet: bool = False
    cost_cap: float | None = None
    diagram: bool = True
    pdf: bool = True
    source: str = "youtube"  # "youtube" | "drive"
    remote: str | None = None  # Drive only; rclone remote name (see `rclone listremotes`)


def _detect_kind(url: str) -> str:
    """Return 'playlist' for playlist URLs, 'video' for everything else."""
    parsed = urlparse(url)
    qs = parse_qs(parsed.query)
    if parsed.path.rstrip("/") == "/playlist" and "list" in qs:
        return "playlist"
    return "video"


# ---------------------------------------------------------------------------
# Background job runner
# ---------------------------------------------------------------------------


def _run_job(job_id: str, req: JobRequest) -> None:
    """Process all videos for a job. Runs in a daemon thread."""
    try:
        _run_job_inner(job_id, req)
    except Exception as e:
        with _JOBS_LOCK:
            _JOBS[job_id]["status"] = "failed"
            _JOBS[job_id]["error"] = str(e)


def _run_job_inner(job_id: str, req: JobRequest) -> None:
    state = StateStore(root=_STATE_ROOT, job_id=job_id)
    recipe_path = RECIPES_DIR / f"{req.recipe}.md"

    from scripts.recipes.loader import load_recipe

    recipe = load_recipe(recipe_path)
    out_dir = Path(recipe.output_dir).expanduser()
    out_dir.mkdir(parents=True, exist_ok=True)

    if req.source == "drive":
        src = DriveFileSource(req.url, remote=req.remote)
    elif req.source == "local":
        src = LocalFileSource(req.url)
    else:
        kind = _detect_kind(req.url)
        src = YouTubePlaylistUrlSource(req.url) if kind == "playlist" else YouTubeUrlSource(req.url)

    videos = src.enumerate()

    with _JOBS_LOCK:
        _JOBS[job_id]["total"] = len(videos)

    for video in videos:
        if job_id in _CANCELLED:
            break

        md_path, _ = _output_paths(video, recipe, out_dir)
        if md_path.exists():
            mtime = md_path.stat().st_mtime
            last_gen = datetime.fromtimestamp(mtime, tz=UTC).isoformat()
            state.mark_skipped(
                video_id=video.video_id,
                url=video.url,
                title=video.title,
                duration_min=video.duration_min,
                output_path=str(md_path),
                last_generated_at=last_gen,
            )
            continue

        state.mark_started(
            video_id=video.video_id,
            url=video.url,
            duration_min=video.duration_min,
            title=video.title,
        )
        try:
            if video.source_kind == "drive":
                segments = fetch_drive_transcript(video, remote=req.remote)
            elif video.source_kind == "local":
                segments = fetch_local_transcript(video)
            else:
                segments = fetch_transcript(video.video_id)

            # Drive VideoRefs arrive with duration_min=0.0 because metadata is
            # resolved without downloading the media (see sources/drive.py).
            # Whisper's segment timings give the real length, so backfill it
            # before notes frontmatter and the Drive index CSV are written —
            # otherwise every Drive note records a false "0.0 min".
            # Also covers a local file whose ffprobe probe failed.
            if not video.duration_min and segments:
                last = segments[-1]
                video = replace(video, duration_min=round((last.start + last.duration) / 60, 3))
            result, pf, spec = _generate(
                recipe,
                video,
                segments,
                upgrade=req.sonnet,
                cost_budget=req.cost_cap,
                diagram=req.diagram,
            )
            written = _write_outputs(
                result,
                video=video,
                recipe=recipe,
                output_dir=out_dir,
                diagram=pf,
                spec=spec,
                pdf=req.pdf,
            )
            if not recipe.skip_llm:
                _save_companion_transcript(video, segments, video_dir=_video_dir(video, out_dir))
            state.mark_completed(
                video_id=video.video_id,
                output_path=str(written),
                cost_usd=result.cost_usd,
                prompt_tokens=result.prompt_tokens,
                completion_tokens=result.completion_tokens,
                llm_elapsed_sec=result.llm_elapsed_sec,
                cache_read_tokens=result.cache_read_tokens,
                cache_create_tokens=result.cache_create_tokens,
            )
            update_index_for_video(state=state, video_id=video.video_id, output_dir=out_dir)
        except Exception as e:
            state.mark_failed(video_id=video.video_id, reason=str(e), url=video.url)

    with _JOBS_LOCK:
        _JOBS[job_id]["status"] = "cancelled" if job_id in _CANCELLED else "done"
    _CANCELLED.discard(job_id)


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


def _with_model_labels(page: str) -> str:
    """Fill the model-name placeholders from the registry-resolved IDs."""
    return page.replace("__SONNET__", class_label("sonnet")).replace(
        "__HAIKU__", class_label("haiku")
    )


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    return _with_model_labels(_HTML_PAGE)


@app.get("/api/recipes")
def list_recipes() -> dict:
    recipes = load_recipes_dir(RECIPES_DIR)
    return {"recipes": [{"name": name} for name in sorted(recipes)]}


#: Media extensions offered by the Local file picker.
_LOCAL_MEDIA_EXTS = frozenset(
    {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi", ".m4a", ".mp3", ".wav", ".aac", ".flac"}
)
#: Only ~/Downloads is scanned — it is where a browser-downloaded Drive file lands.
_LOCAL_PICKER_DIR = Path.home() / "Downloads"
_LOCAL_PICKER_LIMIT = 40


@app.get("/api/rclone-remotes")
def list_rclone_remotes() -> dict:
    """List configured rclone remotes for the Drive source picker.

    Returns bare names (no trailing colon). Empty list if rclone is missing or
    unconfigured — the UI falls back to the default remote in that case.
    """
    try:
        proc = subprocess.run(["rclone", "listremotes"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return {"remotes": []}
    if proc.returncode != 0:
        return {"remotes": []}
    remotes = [line.strip().rstrip(":") for line in proc.stdout.splitlines() if line.strip()]
    return {"remotes": remotes}


@app.get("/api/local-files")
def list_local_files() -> dict:
    """List recent media files in ~/Downloads, newest first.

    Exists because a browser cannot hand a web page a file's absolute path; the
    server can read the directory directly, so the UI offers a picker instead of
    making the user type or paste a long path.
    """
    if not _LOCAL_PICKER_DIR.is_dir():
        return {"files": []}

    entries = []
    for f in _LOCAL_PICKER_DIR.iterdir():
        # is_file() stats too, so it belongs inside the guard: an unreadable
        # entry (or one deleted between iterdir and here) must be skipped, not
        # turned into a 500.
        try:
            if not f.is_file() or f.name.startswith("."):
                continue
            if f.suffix.lower() not in _LOCAL_MEDIA_EXTS:
                continue
            st = f.stat()
        except OSError:
            continue
        entries.append(
            {
                "path": str(f),
                "name": f.name,
                "size_mb": round(st.st_size / 1024 / 1024, 1),
                "mtime": st.st_mtime,
            }
        )

    entries.sort(key=lambda e: e["mtime"], reverse=True)
    return {"files": entries[:_LOCAL_PICKER_LIMIT]}


@app.post("/api/jobs")
def submit_job(req: JobRequest) -> dict:
    recipe_path = RECIPES_DIR / f"{req.recipe}.md"
    if not recipe_path.exists():
        raise HTTPException(status_code=400, detail=f"Recipe '{req.recipe}' not found")

    job_id = f"ui-{uuid.uuid4().hex[:8]}"
    with _JOBS_LOCK:
        _JOBS[job_id] = {"status": "running", "total": 0, "source": req.source}

    thread = threading.Thread(target=_run_job, args=(job_id, req), daemon=True)
    thread.start()

    return {"job_id": job_id}


@app.delete("/api/jobs/{job_id}")
def cancel_job(job_id: str) -> dict:
    with _JOBS_LOCK:
        if job_id not in _JOBS:
            raise HTTPException(status_code=404, detail="Job not found")
        if _JOBS[job_id].get("status") != "running":
            raise HTTPException(status_code=409, detail="Job is not running")
    _CANCELLED.add(job_id)
    return {"job_id": job_id, "status": "cancelling"}


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str) -> dict:
    with _JOBS_LOCK:
        job_meta = dict(_JOBS.get(job_id, {}))
    if not job_meta:
        raise HTTPException(status_code=404, detail="Job not found")

    state = StateStore(root=_STATE_ROOT, job_id=job_id)
    videos = list(state.list_all())

    completed = sum(1 for v in videos if v.status == Status.COMPLETED)
    skipped = sum(1 for v in videos if v.status == Status.SKIPPED)
    failed = sum(
        1 for v in videos if v.status in (Status.FAILED, Status.FAILED_INTERRUPTED, Status.HALTED)
    )
    total_cost = round(sum(v.cost_usd for v in videos), 6)

    return {
        "job_id": job_id,
        "status": job_meta.get("status", "running"),
        "error": job_meta.get("error"),
        "total": job_meta.get("total", len(videos)),
        "completed": completed,
        "skipped": skipped,
        "failed": failed,
        "total_cost_usd": total_cost,
        "videos": [
            {
                "video_id": v.video_id,
                "title": v.title,
                "url": v.url,
                "status": v.status.value,
                "started_at": v.started_at,
                "completed_at": v.completed_at,
                "cost_usd": v.cost_usd,
                "duration_min": v.duration_min,
                "output_path": v.output_path,
                "html_path": _html_path_for(v.output_path),
                "failure_reason": v.failure_reason,
                "prompt_tokens": v.prompt_tokens,
                "completion_tokens": v.completion_tokens,
                "llm_elapsed_sec": v.llm_elapsed_sec,
                "cache_read_tokens": v.cache_read_tokens,
                "cache_create_tokens": v.cache_create_tokens,
            }
            for v in videos
        ],
    }


@app.get("/api/jobs")
def list_jobs() -> dict:
    with _JOBS_LOCK:
        jobs = [{"job_id": jid, **meta} for jid, meta in _JOBS.items()]
    return {"jobs": jobs[-20:]}


@app.get("/api/recent")
def list_recent(limit: int = 5) -> dict:
    """Return the last N completed videos across all job dirs, sorted by completed_at desc."""
    if not _STATE_ROOT.exists():
        return {"videos": []}
    completed: list[dict] = []
    seen_video_ids: set[str] = set()
    for job_dir in _STATE_ROOT.iterdir():
        if not job_dir.is_dir():
            continue
        store = StateStore(root=_STATE_ROOT, job_id=job_dir.name)
        for v in store.list_all():
            if v.status != Status.COMPLETED or not v.completed_at:
                continue
            if v.video_id in seen_video_ids:
                continue
            seen_video_ids.add(v.video_id)
            completed.append(
                {
                    "video_id": v.video_id,
                    "title": v.title,
                    "url": v.url,
                    "completed_at": v.completed_at,
                    "output_path": v.output_path,
                    "html_path": _html_path_for(v.output_path),
                }
            )
    completed.sort(key=lambda x: x["completed_at"] or "", reverse=True)
    return {"videos": completed[:limit]}


# ---------------------------------------------------------------------------
# File serving — output notes / transcripts in-browser
# ---------------------------------------------------------------------------


# Derive allowed roots from the recipe output dirs so the endpoint stays
# locked to the configured output locations and won't serve arbitrary files.
def _allowed_roots() -> list[Path]:
    recipes = load_recipes_dir(RECIPES_DIR)
    return [Path(r.output_dir).expanduser().resolve() for r in recipes.values()]


def _html_path_for(md_path: str | None) -> str | None:
    """Return the .html sibling of a .md output path, or None if it doesn't exist."""
    if not md_path:
        return None
    p = Path(md_path).with_suffix(".html")
    return str(p) if p.exists() else None


@app.get("/faq", response_class=HTMLResponse)
def faq() -> str:
    return _with_model_labels(_FAQ_PAGE)


@app.post("/api/open-folder")
def open_folder(path: str) -> dict:
    """Open the parent folder of `path` in Finder. Path must be within a recipe output dir."""
    target = Path(path).expanduser().resolve()
    folder = target.parent if target.is_file() else target
    allowed = _allowed_roots()
    if not any(str(folder).startswith(str(root)) for root in allowed):
        raise HTTPException(status_code=403, detail="Path outside allowed output directories")
    import os

    uid = os.getuid()
    subprocess.Popen(["launchctl", "asuser", str(uid), "open", "-a", "Finder", str(folder)])
    return {"opened": str(folder)}


@app.get("/files")
def serve_file(path: str) -> FileResponse:
    """Serve a note or transcript file. Path must be within a recipe output dir."""
    target = Path(path).resolve()
    allowed = _allowed_roots()
    if not any(str(target).startswith(str(root)) for root in allowed):
        raise HTTPException(status_code=403, detail="Path outside allowed output directories")
    if not target.exists():
        raise HTTPException(status_code=404, detail="File not found")
    media = "text/html" if target.suffix == ".html" else "text/plain"
    return FileResponse(target, media_type=media)


# ---------------------------------------------------------------------------
# FAQ page
# ---------------------------------------------------------------------------

_FAQ_PAGE = """\
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>youtube-notes — FAQ &amp; Help</title>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link href="https://fonts.googleapis.com/css2?family=Fraunces:opsz,wght@9..144,400;9..144,600&family=Inter+Tight:wght@400;500&family=Lora&display=swap" rel="stylesheet">
  <style>
    :root {
      --bg: #FBF8F4; --surface: #FFFFFF; --border: #E8E2D9;
      --text: #1A1A1A; --muted: #6B6057; --accent: #C4521A;
      --ok: #2E7D32; --nav-w: 220px;
    }
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body { background: var(--bg); color: var(--text); font-family: 'Lora', Georgia, serif; display: flex; min-height: 100vh; }

    /* ── Left nav ── */
    nav {
      width: var(--nav-w); min-width: var(--nav-w); position: sticky; top: 0;
      height: 100vh; overflow-y: auto; border-right: 1px solid var(--border);
      padding: 2rem 1.25rem; background: var(--surface);
    }
    nav .logo { font-family: 'Fraunces', serif; font-size: 1rem; font-weight: 600; margin-bottom: 1.75rem; display: block; color: var(--text); text-decoration: none; }
    nav .logo span { color: var(--accent); }
    nav ul { list-style: none; }
    nav ul li { margin-bottom: 0.2rem; }
    nav ul li a {
      font-family: 'Inter Tight', sans-serif; font-size: 0.8rem; color: var(--muted);
      text-decoration: none; display: block; padding: 0.3rem 0.5rem; border-radius: 3px;
      transition: background 0.12s, color 0.12s;
    }
    nav ul li a:hover, nav ul li a.active { background: #FFF3EE; color: var(--accent); }
    nav .nav-section { font-family: 'Inter Tight', sans-serif; font-size: 0.65rem; font-weight: 500;
      text-transform: uppercase; letter-spacing: 0.08em; color: var(--border);
      padding: 0.9rem 0.5rem 0.3rem; }

    /* ── Main content ── */
    main { flex: 1; padding: 2.5rem 3rem 5rem; max-width: 760px; }
    header.faq-header { margin-bottom: 2.5rem; }
    header.faq-header h1 { font-family: 'Fraunces', serif; font-size: 1.6rem; font-weight: 600; }
    header.faq-header h1 span { color: var(--accent); }
    header.faq-header p { font-size: 0.9rem; color: var(--muted); margin-top: 0.4rem; }
    header.faq-header a { color: var(--accent); }

    section { margin-bottom: 3rem; scroll-margin-top: 1.5rem; }
    section h2 {
      font-family: 'Fraunces', serif; font-size: 1.15rem; font-weight: 600;
      border-bottom: 1px solid var(--border); padding-bottom: 0.4rem; margin-bottom: 1.1rem;
    }
    section h3 { font-family: 'Inter Tight', sans-serif; font-size: 0.88rem; font-weight: 500; margin: 1.1rem 0 0.4rem; color: var(--text); }
    p { line-height: 1.7; font-size: 0.9rem; color: var(--muted); margin-bottom: 0.6rem; }
    code {
      font-family: 'SF Mono', 'Fira Mono', 'Consolas', monospace; font-size: 0.8rem;
      background: #F2EDE8; color: var(--accent); padding: 0.1rem 0.35rem; border-radius: 3px;
    }
    pre {
      background: #F2EDE8; border-radius: 4px; padding: 0.85rem 1rem; margin: 0.6rem 0;
      overflow-x: auto; font-family: 'SF Mono', 'Fira Mono', 'Consolas', monospace;
      font-size: 0.78rem; line-height: 1.6; color: var(--text);
    }
    ul.faq-list { padding-left: 1.2rem; margin-bottom: 0.6rem; }
    ul.faq-list li { font-size: 0.9rem; line-height: 1.65; color: var(--muted); margin-bottom: 0.3rem; }
    .callout {
      background: #FFF8F0; border: 1px solid #F5C89A; border-radius: 4px;
      padding: 0.75rem 1rem; font-family: 'Inter Tight', sans-serif; font-size: 0.82rem;
      color: var(--text); margin: 0.75rem 0;
    }
    .callout strong { color: var(--accent); }
    table.faq-table { width: 100%; border-collapse: collapse; font-size: 0.82rem; margin: 0.75rem 0; }
    table.faq-table th { font-family: 'Inter Tight', sans-serif; font-size: 0.7rem; font-weight: 500; text-transform: uppercase; letter-spacing: 0.05em; color: var(--muted); text-align: left; padding: 0.35rem 0.5rem; border-bottom: 1px solid var(--border); }
    table.faq-table td { padding: 0.35rem 0.5rem; border-bottom: 1px solid var(--border); color: var(--muted); font-family: 'Inter Tight', sans-serif; }
    table.faq-table td:first-child { color: var(--text); font-weight: 500; }
  </style>
</head>
<body>
  <nav id="sidebar">
    <a href="/" class="logo">youtube<span>-notes</span></a>
    <div class="nav-section">Getting Started</div>
    <ul>
      <li><a href="#overview">Overview</a></li>
      <li><a href="#quickstart">Quick Start</a></li>
    </ul>
    <div class="nav-section">Sources</div>
    <ul>
      <li><a href="#google-drive">Google Drive Videos</a></li>
    </ul>
    <div class="nav-section">Output</div>
    <ul>
      <li><a href="#notes-location">Notes Location</a></li>
      <li><a href="#transcript-location">Transcript Location</a></li>
      <li><a href="#file-structure">File Structure</a></li>
      <li><a href="#viewing-notes">Viewing Notes</a></li>
    </ul>
    <div class="nav-section">Options</div>
    <ul>
      <li><a href="#models">Models</a></li>
      <li><a href="#output-types">Output Types</a></li>
      <li><a href="#playlists">Playlists</a></li>
      <li><a href="#cost-cap">Cost Cap</a></li>
    </ul>
    <div class="nav-section">Reference</div>
    <ul>
      <li><a href="#costs">Costs &amp; Performance</a></li>
      <li><a href="#troubleshooting">Troubleshooting</a></li>
    </ul>
  </nav>

  <main>
    <header class="faq-header">
      <h1>youtube<span>-notes</span> FAQ</h1>
      <p>Reference guide for the local UI at <a href="/">localhost:8080</a>.</p>
    </header>

    <!-- OVERVIEW -->
    <section id="overview">
      <h2>Overview</h2>
      <p>youtube-notes downloads the transcript of a YouTube video (or playlist), runs it through a Claude language model via the Fuel iX gateway, and produces a detailed structured notes file in Markdown and HTML formats. It can also generate notes from <strong>Google Drive videos</strong> and <strong>local video/audio files</strong> by transcribing the audio with Whisper — see <a href="#google-drive">Google Drive Videos</a>.</p>
      <p>Everything runs locally — no cloud service stores your data. External calls are to YouTube (transcript fetch), Google Drive (file download, for Drive sources), and the Fuel iX API (LLM inference + Whisper transcription).</p>
    </section>

    <!-- QUICK START -->
    <section id="quickstart">
      <h2>Quick Start</h2>
      <ul class="faq-list">
        <li>Open <a href="/">localhost:8080</a> in your browser.</li>
        <li>Paste a YouTube video or playlist URL into the URL field.</li>
        <li>Choose an <strong>Output</strong> type (Notes or Transcript only).</li>
        <li>Choose a <strong>Model</strong> (__SONNET__ is the default).</li>
        <li>Optionally set a <strong>Cost Cap</strong> in USD to limit spend.</li>
        <li>Click <strong>Generate Notes</strong>. The job card on the right tracks progress.</li>
        <li>When complete, click <strong>View</strong> to open the rendered HTML notes in a new tab.</li>
      </ul>
    </section>

    <!-- GOOGLE DRIVE -->
    <section id="google-drive">
      <h2>Google Drive Videos</h2>
      <p>The <strong>Google Drive</strong> tab generates notes from a video that lives in Drive instead of YouTube. There is no transcript to fetch, so the audio is downloaded, extracted with ffmpeg, and transcribed via Whisper — then it runs through the same notes recipe as YouTube. The Drive tab offers two <strong>Source</strong> modes:</p>
      <table class="faq-table">
        <thead><tr><th>Mode</th><th>Use when</th><th>How it works</th></tr></thead>
        <tbody>
          <tr><td>Drive link</td><td>Any Drive file you can open, including corporate Workspace files</td><td>Paste the Drive URL. rclone downloads it through your authorised Drive remote — no Chrome cookies, GCP project, or credentials JSON needed.</td></tr>
          <tr><td>Local file</td><td>Anything already on disk that isn't in Drive — or a Drive file you'd rather not re-download</td><td>Pick it from the <strong>~/Downloads</strong> dropdown, or paste any path. Skips Drive entirely — auth-free, always works.</td></tr>
        </tbody>
      </table>

      <h3>Drive link mode (personal Drive)</h3>
      <p>Sign in to the Google account that can open the file in <strong>Chrome</strong>, paste the Drive URL, and click Generate Notes. Authentication uses your Chrome cookies automatically.</p>
      <p>Drive access uses an <strong>rclone remote</strong> (an OAuth token in <code>~/.config/rclone/rclone.conf</code>). If the file lives on a different Google account, pick that account's remote from the <strong>Remote</strong> dropdown — it lists whatever <code>rclone listremotes</code> reports. You can set a default once via the <code>YT_NOTES_RCLONE_REMOTE</code> environment variable; otherwise <code>gdrive</code> is used.</p>
      <pre># CLI equivalent
yt-notes drive "https://drive.google.com/file/d/&lt;id&gt;/view" --remote gdrive-ge</pre>

      <h3>Local file mode (corporate / Workspace, or any 403)</h3>
      <p>Corporate Google <strong>Workspace</strong> videos used to fail here with HTTP 403. That was specific to yt-dlp, which requests Drive's <em>video playback</em> endpoint — the endpoint Workspace DLP policy blocks. rclone uses the ordinary <code>files.get</code> download API, which the same policy permits, so Workspace files now work through <strong>Drive link</strong> mode. Local file mode remains available if you prefer not to re-download.</p>
      <pre># CLI equivalent
yt-notes local "/Users/you/Downloads/recording.mp4"</pre>

      <div class="callout">
        <strong>Cost:</strong> Drive and local videos cost <strong>~$0.39 per video</strong> — Whisper transcription dominates the cost (YouTube videos are far cheaper because their transcript is fetched for free). Expect a few minutes of wall-clock time for download + transcription.
      </div>
      <p>Notes, transcript, and HTML land in the same per-video folder as YouTube notes (see <a href="#notes-location">Notes Location</a>); timestamps appear as plain <code>[mm:ss]</code> text (no clickable deep links, since Drive/local sources have no per-timestamp URL).</p>
    </section>

    <!-- NOTES LOCATION -->
    <section id="notes-location">
      <h2>Notes Location</h2>
      <p>Notes are saved under:</p>
      <pre>~/Documents/SecondBrain/3-Resources/YouTube/&lt;slug&gt;__&lt;video_id&gt;/</pre>
      <p>The <code>&lt;slug&gt;</code> is a lowercase, hyphenated version of the video title. The <code>&lt;video_id&gt;</code> is the YouTube <code>v=</code> parameter.</p>
      <p><strong>Example:</strong></p>
      <pre>~/Documents/SecondBrain/3-Resources/YouTube/
  day-trading-explained-in-11-minutes__edfHZq5lrTA/
    notes.md          ← Markdown source (AI-generated)
    notes.html        ← Rendered HTML (open in browser)
    transcript.md     ← Raw transcript (Markdown, with timestamps)
    screenshots.md    ← Manual screenshot log (Hammerspoon Cmd+1) — optional
    assets/           ← Screenshot images referenced by screenshots.md</pre>
      <div class="callout">
        <strong>Tip:</strong> The <strong>View</strong> button in the jobs table opens the rendered HTML directly in your browser via the local server. You can also open <code>notes.html</code> directly from Finder.
      </div>

      <h3>Notes format</h3>
      <p>Each <code>notes.md</code> file contains a YAML frontmatter block followed by structured Markdown sections generated by the LLM. Typical sections include:</p>
      <ul class="faq-list">
        <li><strong>Executive Summary</strong> — 2–4 sentence overview of the video</li>
        <li><strong>Key Concepts</strong> — major ideas with explanations</li>
        <li><strong>Detailed Notes</strong> — section-by-section breakdown following the video structure</li>
        <li><strong>Action Items / Takeaways</strong> — concrete steps or conclusions</li>
        <li><strong>Q&amp;A</strong> — generated questions and answers for review</li>
        <li><strong>Vocabulary / Definitions</strong> — domain-specific terms explained</li>
      </ul>
      <p>The frontmatter includes metadata such as video title, URL, video ID, duration, generation date, model used, token counts, and cost.</p>
    </section>

    <!-- TRANSCRIPT LOCATION -->
    <section id="transcript-location">
      <h2>Transcript Location</h2>
      <p>The raw transcript is saved alongside the notes in the same per-video folder:</p>
      <pre>~/Documents/SecondBrain/3-Resources/YouTube/&lt;slug&gt;__&lt;video_id&gt;/transcript.md</pre>
      <p>This is written automatically whenever a <strong>Notes</strong> job completes successfully — no extra steps needed.</p>

      <h3>Transcript format</h3>
      <p>Each <code>transcript.md</code> file has a short YAML frontmatter block (title, video ID, URL) followed by the raw transcript body. Each line is a timestamped segment in the form:</p>
      <pre>[00:00] Welcome to the course. Today we're going to cover...
[00:14] The first concept is position sizing, which means...
[01:03] Now let's look at a live example on the chart...</pre>
      <p>Timestamps are formatted as <code>[mm:ss]</code> (or <code>[hh:mm:ss]</code> for videos over an hour). Each segment corresponds to one caption block from the YouTube transcript API.</p>
      <div class="callout">
        <strong>Note:</strong> If you resubmit a video whose notes already exist, the transcript file is <em>not</em> overwritten — the existing one is kept. Delete the per-video folder and resubmit to force a fresh fetch.
      </div>
    </section>

    <!-- FILE STRUCTURE -->
    <section id="file-structure">
      <h2>File Structure</h2>
      <p>Each video gets its own folder. Inside you will find:</p>
      <table class="faq-table">
        <thead><tr><th>File</th><th>Format</th><th>Description</th></tr></thead>
        <tbody>
          <tr><td>notes.md</td><td>Markdown + YAML frontmatter</td><td>AI-generated structured notes (source of truth)</td></tr>
          <tr><td>notes.html</td><td>HTML</td><td>Rendered notes, viewable in-browser via View button</td></tr>
          <tr><td>transcript.md</td><td>Markdown + YAML frontmatter</td><td>Raw YouTube transcript with [mm:ss] timestamps</td></tr>
          <tr><td>screenshots.md</td><td>Markdown</td><td>Manual screenshot log from the Hammerspoon Cmd+1 capture (optional; only present if you captured frames). Capture tool lives in the separate <a href="https://github.com/makships/youtube-screenshots" target="_blank">youtube-screenshots</a> repo.</td></tr>
          <tr><td>assets/</td><td>Folder of PNGs</td><td>Screenshot images embedded by screenshots.md, named <code>&lt;mmm&gt;m&lt;ss&gt;s.png</code> by video timestamp</td></tr>
        </tbody>
      </table>
    </section>

    <!-- VIEWING NOTES -->
    <section id="viewing-notes">
      <h2>Viewing Notes</h2>
      <h3>In the UI</h3>
      <p>Click the <strong>View</strong> button in the job table. This opens the rendered HTML at <code>/files?path=...</code> — served locally, no internet needed.</p>
      <h3>In Finder / Obsidian</h3>
      <p>Navigate to <code>~/Documents/SecondBrain/3-Resources/YouTube/</code>. Open the <code>notes.md</code> file in Obsidian or any Markdown viewer, or double-click <code>notes.html</code> to view in Safari/Chrome.</p>
      <h3>Already-exists entries</h3>
      <p>If you submit a URL whose notes already exist, the job table shows the video with an <strong>already exists</strong> badge, the date it was last generated, and the full folder path. Click <strong>View</strong> to open the existing notes directly.</p>
    </section>

    <!-- MODELS -->
    <section id="models">
      <h2>Models</h2>
      <table class="faq-table">
        <thead><tr><th>Model</th><th>Quality</th><th>Speed</th><th>Cost</th><th>Best for</th></tr></thead>
        <tbody>
          <tr><td>__SONNET__</td><td>High</td><td>Moderate</td><td>Higher</td><td>Important or long videos where depth matters</td></tr>
          <tr><td>__HAIKU__ (default)</td><td>Good</td><td>Fast</td><td>Lowest</td><td>Quick summaries, playlists, high-volume batches</td></tr>
        </tbody>
      </table>
      <p>__HAIKU__ is selected by default, matching the recipe; videos an hour or longer move to __SONNET__ on their own. Pick __SONNET__ to use it for any video.</p>
    </section>

    <!-- OUTPUT TYPES -->
    <section id="output-types">
      <h2>Output Types</h2>
      <table class="faq-table">
        <thead><tr><th>Type</th><th>Description</th></tr></thead>
        <tbody>
          <tr><td>Notes</td><td>Full AI-generated structured notes: executive summary, key concepts, action items, Q&amp;A, and more. Saves transcript + notes files.</td></tr>
          <tr><td>Transcript only</td><td>Fetches and saves the raw transcript without any LLM call. Free — no API cost.</td></tr>
        </tbody>
      </table>
    </section>

    <!-- PLAYLISTS -->
    <section id="playlists">
      <h2>Playlists</h2>
      <p>You can paste a <strong>playlist URL</strong> (<code>youtube.com/playlist?list=PL...</code>) to generate notes for every video in the playlist in sequence.</p>
      <p>If you paste a URL that includes both a video ID (<code>v=</code>) and a playlist ID (<code>list=</code>) — for example, a link copied from a video that was playing inside a playlist — the UI will show a prompt asking:</p>
      <ul class="faq-list">
        <li><strong>Just this video</strong> — generates notes for only the video in the URL.</li>
        <li><strong>All videos in the playlist</strong> — rewrites the URL to the full playlist and processes every video.</li>
      </ul>
      <div class="callout">
        <strong>Cost tip:</strong> Processing a playlist can be expensive. Set a <strong>Cost Cap</strong> to automatically stop once the budget is reached.
      </div>
    </section>

    <!-- COST CAP -->
    <section id="cost-cap">
      <h2>Cost Cap</h2>
      <p>The <strong>Cost Cap (USD)</strong> field limits the total spend for a job. Once the cumulative API cost across all videos in the job reaches the cap, processing stops — remaining videos are not processed.</p>
      <p>Leave it blank (or <code>0</code>) for no limit.</p>
    </section>

    <!-- COSTS -->
    <section id="costs">
      <h2>Costs &amp; Performance</h2>
      <p>Approximate cost per video (__HAIKU__, first run):</p>
      <table class="faq-table">
        <thead><tr><th>Video length</th><th>Approx. cost (Haiku)</th><th>Wall-clock time</th></tr></thead>
        <tbody>
          <tr><td>~38 min</td><td>~$0.50</td><td>~1m 26s</td></tr>
          <tr><td>~97 min</td><td>~$1.29</td><td>~1m 52s</td></tr>
        </tbody>
      </table>
      <p>Re-running the same video costs ~10% of the first run thanks to prompt caching — the transcript is cached at the Fuel iX layer on the first call.</p>
      <p>__SONNET__ costs more than __HAIKU__ per token.</p>
    </section>

    <!-- TROUBLESHOOTING -->
    <section id="troubleshooting">
      <h2>Troubleshooting</h2>
      <h3>Job table is blank / "already exists"</h3>
      <p>Notes for this video already exist on disk. The job table shows the video with an <strong>already exists</strong> badge and a link to the existing file. To regenerate, delete the folder at the path shown and resubmit.</p>
      <h3>No transcript available</h3>
      <p>Some videos disable captions or have no auto-generated transcript. The job will fail with a transcript-fetch error. There is no workaround for caption-disabled videos.</p>
      <h3>Google Drive video fails with "403 Forbidden"</h3>
      <p>Drive refused the request. Since ingestion moved to rclone this is usually an <em>account</em> problem, not a policy one: the selected remote's Google account cannot see that file. Pick the right remote from the <strong>Remote</strong> dropdown (or pass <code>--remote</code>), and confirm with <code>rclone backend copyid &lt;remote&gt;: &lt;file-id&gt; /tmp/ --dry-run -v</code>. A Workspace DLP 403 on the old yt-dlp playback endpoint no longer applies. See <a href="#google-drive">Google Drive Videos</a>.</p>
      <h3>Server not running</h3>
      <p>Start the server with:</p>
      <pre>cd ~/My\\ Projects/youtube-notes
source .venv/bin/activate
yt-notes serve</pre>
      <h3>API key issues</h3>
      <p>The API key is read from <code>LLM_API_KEY</code> (or <code>FUELIX_API_KEY</code> for the default Fuel iX endpoint). Set it in your shell or <code>.env</code> file before starting the server; see the README section "Use your own LLM" for other endpoints.</p>
    </section>
  </main>

  <script>
    // Highlight active nav link on scroll
    const sections = document.querySelectorAll('section[id]');
    const navLinks = document.querySelectorAll('nav a[href^="#"]');
    const observer = new IntersectionObserver(entries => {
      entries.forEach(e => {
        if (e.isIntersecting) {
          navLinks.forEach(a => a.classList.toggle('active', a.getAttribute('href') === '#' + e.target.id));
        }
      });
    }, { rootMargin: '-20% 0px -70% 0px' });
    sections.forEach(s => observer.observe(s));
  </script>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# Single-page UI
# ---------------------------------------------------------------------------

_HTML_PAGE = """\
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>youtube-notes</title>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link href="https://fonts.googleapis.com/css2?family=Fraunces:ital,opsz,wght@0,9..144,400;0,9..144,600;1,9..144,400&family=Inter+Tight:wght@400;500&family=Lora&display=swap" rel="stylesheet">
  <style>
    :root {
      --bg: #FBF8F4; --surface: #FFFFFF; --border: #E8E2D9;
      --text: #1A1A1A; --muted: #6B6057; --accent: #C4521A;
      --ok: #2E7D32; --warn: #B45309; --fail: #C62828;
    }
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body { background: var(--bg); color: var(--text); font-family: 'Lora', Georgia, serif; min-height: 100vh; }

    /* ── Header & tabs ── */
    header { padding: 1.5rem 2rem 1.1rem; border-bottom: 1px solid var(--border); display: flex; align-items: baseline; gap: 1.5rem; }
    h1 { font-family: 'Fraunces', serif; font-size: 1.5rem; font-weight: 600; }
    h1 span { color: var(--accent); }
    .header-faq { font-family: 'Inter Tight', sans-serif; font-size: 0.78rem; color: var(--muted); text-decoration: none; }
    .header-faq:hover { color: var(--accent); }
    .tabs { display: flex; padding: 0 2rem; border-bottom: 1px solid var(--border); }
    .tab-btn {
      font-family: 'Inter Tight', sans-serif; font-size: 0.875rem; padding: 0.65rem 1.1rem;
      border: none; background: none; cursor: pointer; color: var(--muted);
      border-bottom: 2px solid transparent; margin-bottom: -1px;
    }
    .tab-btn.active { color: var(--accent); border-bottom-color: var(--accent); }
    .tab-btn:disabled { color: var(--border); cursor: default; }

    /* ── Stacked layout (compact form on top, full-width jobs below) ── */
    .tab-pane { display: none; }
    .tab-pane.active { display: block; }
    .stacked {
      display: flex; flex-direction: column;
      min-height: calc(100vh - 110px);
    }
    .form-bar-wrap {
      padding: 1rem 1.75rem 1rem;
      border-bottom: 1px solid var(--border);
    }
    .recent-section, .jobs-section {
      padding: 1.25rem 1.75rem 0;
    }
    .jobs-section { padding-bottom: 3rem; }

    /* ── Compact horizontal form bar ── */
    .form-bar {
      display: grid;
      grid-template-columns: 1fr auto auto auto;
      gap: 0.75rem;
      align-items: center;
    }
    .form-bar input[type=text] {
      padding: 0.55rem 0.75rem; border: 1px solid var(--border);
      border-radius: 4px; background: var(--surface); font-family: 'Lora', serif;
      font-size: 0.875rem; color: var(--text); outline: none; transition: border-color 0.15s;
      width: 100%;
    }
    .form-bar input[type=text]:focus { border-color: var(--accent); }
    .bar-group {
      display: flex; align-items: center; gap: 0.45rem;
      font-family: 'Inter Tight', sans-serif; font-size: 0.78rem; color: var(--muted);
      white-space: nowrap;
    }
    .bar-group-label {
      font-size: 0.7rem; text-transform: uppercase; letter-spacing: 0.09em;
      font-weight: 600; color: var(--text); margin-right: 0.3rem;
    }
    .bar-group .radio-option { font-size: 0.8rem; gap: 0.3rem; }
    .form-bar.llm-disabled .bar-model .radio-option { opacity: 0.35; pointer-events: none; }
    .form-bar.llm-disabled .bar-group-label.llm-label { opacity: 0.35; }
    .form-bar button.primary {
      width: auto; padding: 0.55rem 1.2rem; font-size: 0.82rem;
    }

    /* ── Playlist banner (now sits below form bar, full width) ── */
    .playlist-banner {
      display: none; margin-top: 0.85rem;
      background: #FFF8F0; border: 1px solid #F5C89A; border-radius: 4px;
      padding: 0.75rem 1rem; font-family: 'Inter Tight', sans-serif; font-size: 0.82rem;
    }
    .playlist-banner.visible { display: block; }
    .playlist-banner-title { font-weight: 500; color: var(--warn); margin-bottom: 0.5rem; }
    .playlist-banner .radio-row { display: flex; gap: 1.25rem; flex-wrap: wrap; margin-top: 0.35rem; }
    .playlist-banner .radio-option { font-size: 0.82rem; }

    /* ── Radio options (plain, no borders) ── */
    .radio-row { display: grid; grid-template-columns: 130px 1fr; gap: 0.4rem; align-items: center; }
    .radio-option {
      display: flex; align-items: center; gap: 0.35rem; cursor: pointer;
      font-family: 'Inter Tight', sans-serif; font-size: 0.85rem; color: var(--muted);
      user-select: none;
    }
    .radio-option input[type=radio] { accent-color: var(--accent); cursor: pointer; width: 14px; height: 14px; }
    .radio-option:has(input:checked) { color: var(--text); }

    /* ── Buttons ── */
    button.primary {
      width: 100%; background: var(--accent); color: white; border: none;
      padding: 0.7rem 1.2rem; border-radius: 4px; font-family: 'Inter Tight', sans-serif;
      font-weight: 500; font-size: 0.875rem; cursor: pointer; letter-spacing: 0.03em;
      transition: background 0.15s;
    }
    button.primary:hover { background: #A8411A; }
    button.primary:disabled { background: var(--border); color: var(--muted); cursor: default; }
    button.danger {
      background: none; color: var(--fail); border: 1px solid var(--fail);
      padding: 0.25rem 0.6rem; border-radius: 4px; font-family: 'Inter Tight', sans-serif;
      font-weight: 500; font-size: 0.72rem; cursor: pointer; transition: background 0.15s;
    }
    button.danger:hover { background: #FFEBEE; }
    button.danger:disabled { opacity: 0.4; cursor: default; }
    button.view-btn {
      background: none; color: var(--accent); border: 1px solid var(--accent);
      padding: 0.25rem 0.6rem; border-radius: 4px; font-family: 'Inter Tight', sans-serif;
      font-weight: 500; font-size: 0.72rem; cursor: pointer; transition: background 0.15s;
    }
    button.view-btn:hover { background: #FFF3EE; }
    button.folder-btn {
      background: none; border: none; cursor: pointer; padding: 0.15rem 0.2rem;
      color: var(--muted); font-size: 1rem; line-height: 1; opacity: 0.7;
      transition: opacity 0.15s, color 0.15s;
    }
    button.folder-btn:hover { opacity: 1; color: var(--accent); }

    .error-msg { font-family: 'Inter Tight', sans-serif; font-size: 0.82rem; color: var(--fail); margin-top: 0.6rem; }

    /* ── Recent-5 generated grid ── */
    .recent-heading, .jobs-heading {
      font-family: 'Inter Tight', sans-serif; font-size: 0.72rem; font-weight: 500;
      text-transform: uppercase; letter-spacing: 0.08em; color: var(--muted); margin-bottom: 0.75rem;
    }
    .recent-grid {
      display: grid;
      grid-template-columns: repeat(5, 1fr);
      gap: 0.75rem;
    }
    .recent-card {
      border: 1px solid var(--border); border-radius: 6px; padding: 0.7rem 0.85rem;
      background: var(--surface);
      display: flex; flex-direction: column; gap: 0.3rem;
      min-width: 0;
    }
    .recent-title {
      font-family: 'Inter Tight', sans-serif; font-size: 0.82rem; font-weight: 500;
      color: var(--text); line-height: 1.3;
      display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical;
      overflow: hidden;
    }
    .recent-vid {
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      font-size: 0.68rem; color: var(--muted); letter-spacing: 0.02em;
    }
    .recent-date {
      font-family: 'Inter Tight', sans-serif; font-size: 0.7rem; color: var(--muted);
    }
    .recent-card .view-btn { align-self: flex-start; margin-top: 0.15rem; }
    .recent-empty {
      font-family: 'Inter Tight', sans-serif; font-size: 0.8rem; color: var(--muted); padding: 0.5rem 0;
    }
    @media (max-width: 1100px) {
      .recent-grid { grid-template-columns: repeat(2, 1fr); }
    }
    @media (max-width: 600px) {
      .recent-grid { grid-template-columns: 1fr; }
    }

    /* ── Jobs section ── */
    .jobs-heading {
      font-family: 'Inter Tight', sans-serif; font-size: 0.72rem; font-weight: 500;
      text-transform: uppercase; letter-spacing: 0.08em; color: var(--muted); margin-bottom: 1rem;
    }
    .jobs-empty {
      font-family: 'Inter Tight', sans-serif; font-size: 0.875rem; color: var(--muted);
      padding: 2rem 0;
    }
    .job-card {
      border: 1px solid var(--border); border-radius: 6px; padding: 0.9rem 1rem;
      margin-bottom: 0.9rem; background: var(--surface);
    }
    .progress-wrap { background: var(--border); border-radius: 3px; height: 4px; margin-bottom: 0.4rem; overflow: hidden; }
    .progress-fill { background: var(--accent); height: 4px; border-radius: 3px; transition: width 0.4s ease; }
    .progress-stats { font-family: 'Inter Tight', sans-serif; font-size: 0.75rem; color: var(--muted); margin-bottom: 0.75rem; }
    table.vtable { width: 100%; border-collapse: collapse; font-size: 0.78rem; }
    table.vtable th {
      font-family: 'Inter Tight', sans-serif; font-size: 0.68rem; font-weight: 500;
      text-transform: uppercase; letter-spacing: 0.05em; color: var(--muted);
      text-align: left; padding: 0.25rem 0.4rem; border-bottom: 1px solid var(--border);
    }
    table.vtable td { padding: 0.3rem 0.4rem; border-bottom: 1px solid var(--border); font-family: 'Inter Tight', sans-serif; }
    table.vtable td.started-col, table.vtable th.started-col { padding-right: 1.25rem; }
    table.vtable td.btn-col, table.vtable th.btn-col { text-align: center; padding-left: 0.75rem; }
    .badge { font-size: 0.65rem; padding: 0.15rem 0.4rem; border-radius: 2px; font-weight: 500; text-transform: uppercase; letter-spacing: 0.04em; white-space: nowrap; }
    .badge-completed  { background: #E8F5E9; color: var(--ok); }
    .badge-started    { background: #FFF8E1; color: var(--warn); }
    .badge-failed, .badge-failed-interrupted { background: #FFEBEE; color: var(--fail); }
    .badge-halted     { background: #F3E5F5; color: #6A1B9A; }
    .badge-pending    { background: #F5F5F5; color: var(--muted); }
    .badge-skipped    { background: #E3F2FD; color: #1565C0; }
    .error-detail     { font-size: 0.68rem; color: var(--fail); margin-top: 0.15rem; }
    .video-title      { max-width: 340px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; display: block; color: var(--accent); }
    .video-id         { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 0.65rem; color: var(--muted); margin-top: 0.15rem; letter-spacing: 0.02em; }
    .folder-path      { font-size: 0.65rem; color: var(--muted); margin-top: 0.15rem; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 340px; }

    /* ── Drive placeholder ── */
    .placeholder-pane { text-align: center; padding: 4rem 2rem; }
    .placeholder-pane h2 { font-family: 'Fraunces', serif; font-size: 1.1rem; margin-bottom: 0.6rem; }
    .placeholder-pane p { font-size: 0.875rem; line-height: 1.65; color: var(--muted); }
    .chip {
      display: inline-block; font-family: 'Inter Tight', sans-serif; font-size: 0.65rem;
      font-weight: 500; letter-spacing: 0.08em; text-transform: uppercase;
      background: var(--border); color: var(--muted); padding: 0.2rem 0.5rem;
      border-radius: 2px; margin-bottom: 0.9rem;
    }
  </style>
</head>
<body>
  <header>
    <h1>youtube<span>-notes</span></h1>
    <a href="/faq" target="_blank" class="header-faq">FAQ &amp; Help</a>
  </header>

  <div class="tabs">
    <button class="tab-btn active" onclick="switchTab('yt', this)">YouTube</button>
    <button class="tab-btn" onclick="switchTab('drive', this)">Google Drive</button>
  </div>

  <!-- YouTube tab -->
  <div id="tab-yt" class="tab-pane active">
    <div class="stacked">

      <!-- TOP: compact form bar -->
      <div class="form-bar-wrap">
        <form id="yt-form" onsubmit="submitJob(event)">
          <div class="form-bar" id="form-bar">
            <input type="text" id="url" name="url"
              placeholder="https://www.youtube.com/watch?v=..." required
              list="url-history"
              oninput="onUrlInput(this.value)">
            <datalist id="url-history"></datalist>

            <div class="bar-group" id="recipe-bar">
              <span class="bar-group-label">Output</span>
              <span id="recipe-radios" style="display:flex;gap:0.6rem;"></span>
            </div>

            <div class="bar-group bar-model">
              <span class="bar-group-label llm-label">Model</span>
              <label class="radio-option">
                <input type="radio" name="model" value="sonnet"> __SONNET__
              </label>
              <label class="radio-option">
                <input type="radio" name="model" value="haiku" checked> __HAIKU__
              </label>
            </div>

            <button type="submit" class="primary" id="submit-btn">Generate Notes</button>
          </div>

          <!-- Playlist-in-URL banner (shown when v= + list= both present) -->
          <div class="playlist-banner" id="playlist-banner">
            <div class="playlist-banner-title">&#9888; This URL is from a playlist</div>
            <div>Generate notes for:</div>
            <div class="radio-row">
              <label class="radio-option">
                <input type="radio" name="playlist_scope" value="video" checked> Just this video
              </label>
              <label class="radio-option">
                <input type="radio" name="playlist_scope" value="playlist"> All videos in the playlist
              </label>
            </div>
          </div>

          <div id="error-msg" class="error-msg" style="display:none"></div>
        </form>
      </div>

      <!-- RECENT: last 5 completed videos -->
      <div class="recent-section">
        <div class="recent-heading">Recent (last 5 completed)</div>
        <div id="recent-grid" class="recent-grid">
          <div class="recent-empty" id="recent-empty">No completed videos yet.</div>
        </div>
      </div>

      <!-- JOBS: active + history -->
      <div class="jobs-section">
        <div class="jobs-heading">Jobs</div>
        <div id="job-cards">
          <div class="jobs-empty" id="jobs-empty">No jobs yet — submit a URL to get started.</div>
        </div>
      </div>

    </div>
  </div>

  <!-- Drive tab -->
  <div id="tab-drive" class="tab-pane">
    <div class="stacked">

      <!-- TOP: compact form bar -->
      <div class="form-bar-wrap">
        <form id="drive-form" onsubmit="submitDriveJob(event)">
          <div class="bar-group" id="drive-mode-bar" style="margin-bottom:0.6rem">
            <span class="bar-group-label">Source</span>
            <label class="radio-option">
              <input type="radio" name="drive-mode" value="link" checked onchange="onDriveModeChange()"> Drive link
            </label>
            <label class="radio-option">
              <input type="radio" name="drive-mode" value="local" onchange="onDriveModeChange()"> Local file
            </label>
          </div>
          <div class="form-bar" id="drive-form-bar">
            <input type="text" id="drive-url" name="drive-url"
              placeholder="https://drive.google.com/file/d/.../view" required>

            <select id="drive-remote-select" name="drive-remote-select"
              style="max-width:14rem"
              title="rclone remote holding this file (see `rclone listremotes`). Leave as default unless the file lives on another account.">
              <option value="">Remote (default)</option>
            </select>
            <select id="local-file-select" name="local-file-select"
              style="max-width:22rem;display:none"
              title="Recent media files in ~/Downloads, newest first."
              onchange="onLocalFilePick()">
              <option value="">Recent in ~/Downloads…</option>
            </select>

            <div class="bar-group" id="drive-recipe-bar">
              <span class="bar-group-label">Output</span>
              <span id="drive-recipe-radios" style="display:flex;gap:0.6rem;"></span>
            </div>

            <div class="bar-group bar-model">
              <span class="bar-group-label llm-label">Model</span>
              <label class="radio-option">
                <input type="radio" name="drive-model" value="sonnet" checked> __SONNET__
              </label>
              <label class="radio-option">
                <input type="radio" name="drive-model" value="haiku"> __HAIKU__
              </label>
            </div>

            <button type="submit" class="primary" id="drive-submit-btn">Generate Notes</button>
          </div>

          <div class="placeholder-pane" style="padding:1rem 0 0; text-align:left">
            <p style="font-size:0.78rem" id="drive-help">Audio is downloaded from Drive (Chrome login required) and transcribed via Whisper — expect ~$0.39/video and a few minutes per run.</p>
          </div>

          <div id="drive-error-msg" class="error-msg" style="display:none"></div>
        </form>
      </div>

      <!-- JOBS: active + history -->
      <div class="jobs-section">
        <div class="jobs-heading">Jobs</div>
        <div id="drive-job-cards">
          <div class="jobs-empty" id="drive-jobs-empty">No jobs yet — paste a Drive file URL to get started.</div>
        </div>
      </div>

    </div>
  </div>

  <script>
    const RECIPE_LABELS = { notes: 'Notes', transcript: 'Transcript only' };
    const _polls = {};
    const URL_HISTORY_KEY = 'yt-notes:url-history';
    const DRIVE_MODE_KEY = 'yt-notes:drive-mode';
    const URL_HISTORY_MAX = 5;

    function loadUrlHistory() {
      try {
        const raw = localStorage.getItem(URL_HISTORY_KEY);
        const list = raw ? JSON.parse(raw) : [];
        return Array.isArray(list) ? list : [];
      } catch { return []; }
    }

    function renderUrlHistory() {
      const dl = document.getElementById('url-history');
      if (!dl) return;
      dl.innerHTML = '';
      loadUrlHistory().forEach(u => {
        const opt = document.createElement('option');
        opt.value = u;
        dl.appendChild(opt);
      });
    }

    function pushUrlHistory(url) {
      if (!url) return;
      const list = loadUrlHistory().filter(u => u !== url);
      list.unshift(url);
      while (list.length > URL_HISTORY_MAX) list.pop();
      try { localStorage.setItem(URL_HISTORY_KEY, JSON.stringify(list)); } catch {}
      renderUrlHistory();
    }
    // page-load init

    function retryUrl(url) {
      const input = document.getElementById('url');
      input.value = url;
      input.focus();
      onUrlInput(url);
    }

    renderUrlHistory();
    refreshRecent();

    // Restore the SOURCE radio from the last session. Without this a server
    // restart reloads the page, silently reverts to "Drive link", and a local
    // path gets submitted to the Drive source (yields a confusing 404).
    try {
      const savedMode = localStorage.getItem(DRIVE_MODE_KEY);
      if (savedMode) {
        const el = document.querySelector('input[name=drive-mode][value="' + savedMode + '"]');
        if (el) el.checked = true;
      }
    } catch {}
    onDriveModeChange();

    // Re-attach pollers for any jobs that were running before this page load
    fetch('/api/jobs').then(r => r.json()).then(data => {
      (data.jobs || []).forEach(j => {
        if (!['done', 'failed', 'cancelled'].includes(j.status)) {
          const isDrive = j.source === 'drive';
          const emptyId = isDrive ? 'drive-jobs-empty' : 'jobs-empty';
          const containerId = isDrive ? 'drive-job-cards' : 'job-cards';
          document.getElementById(emptyId).style.display = 'none';
          createJobCard(j.job_id, containerId);
          _polls[j.job_id] = setInterval(() => pollJob(j.job_id), 2000);
          pollJob(j.job_id);
        }
      });
    });

    function refreshRecent() {
      fetch('/api/recent').then(r => r.json()).then(data => {
        const grid = document.getElementById('recent-grid');
        const empty = document.getElementById('recent-empty');
        const videos = data.videos || [];
        if (!videos.length) {
          if (empty) empty.style.display = 'block';
          return;
        }
        grid.innerHTML = '';
        videos.forEach(v => {
          const card = document.createElement('div');
          card.className = 'recent-card';
          const viewTarget = v.html_path || v.output_path;
          const viewBtn = viewTarget
            ? `<button class="view-btn" onclick="window.open('/files?path=${encodeURIComponent(viewTarget)}','_blank')">View</button>`
            : '';
          const folderBtn = v.output_path
            ? `<button class="folder-btn" title="Open folder in Finder" onclick='openFolder(${JSON.stringify(v.output_path)})'>📂</button>`
            : '';
          const title = (v.title || v.video_id).replace(/</g, '&lt;');
          card.innerHTML =
            `<div class="recent-title" title="${title}">${title}</div>` +
            `<div class="recent-vid">${v.video_id}</div>` +
            `<div class="recent-date">${fmtDate(v.completed_at)}</div>` +
            `<div style="display:flex;gap:0.3rem;align-items:center;margin-top:0.15rem">` +
              viewBtn + folderBtn +
            `</div>`;
          grid.appendChild(card);
        });
      });
    }

    function updateLlmFields() {
      const recipeEl = document.querySelector('input[name=recipe]:checked');
      const isLlm = !recipeEl || recipeEl.value !== 'transcript';
      document.getElementById('form-bar').classList.toggle('llm-disabled', !isLlm);
    }

    function populateRecipeRadios(wrapId, radioName, onChange) {
      const wrap = document.getElementById(wrapId);
      fetch('/api/recipes').then(r => r.json()).then(data => {
        data.recipes.forEach((r, i) => {
          const lbl = document.createElement('label');
          lbl.className = 'radio-option';
          const inp = document.createElement('input');
          inp.type = 'radio'; inp.name = radioName; inp.value = r.name;
          if (r.name === 'notes' || i === 0) inp.checked = true;
          if (onChange) inp.addEventListener('change', onChange);
          lbl.appendChild(inp);
          lbl.appendChild(document.createTextNode(' ' + (RECIPE_LABELS[r.name] || r.name)));
          wrap.appendChild(lbl);
        });
        if (onChange) onChange();
      });
    }

    populateRecipeRadios('recipe-radios', 'recipe', updateLlmFields);
    populateRecipeRadios('drive-recipe-radios', 'drive-recipe', null);

    function onLocalFilePick() {
      const sel = document.getElementById('local-file-select');
      if (sel.value) document.getElementById('drive-url').value = sel.value;
    }

    fetch('/api/rclone-remotes').then(r => r.json()).then(data => {
      const sel = document.getElementById('drive-remote-select');
      (data.remotes || []).forEach(name => {
        const opt = document.createElement('option');
        opt.value = name;
        opt.textContent = name;
        sel.appendChild(opt);
      });
    });

    // Populated on demand: ~/Downloads changes between page loads, so refresh
    // each time Local file mode is selected rather than only once at startup.
    function refreshLocalFiles() {
      fetch('/api/local-files').then(r => r.json()).then(data => {
        const sel = document.getElementById('local-file-select');
        sel.innerHTML = '<option value="">Recent in ~/Downloads…</option>';
        (data.files || []).forEach(f => {
          const opt = document.createElement('option');
          opt.value = f.path;
          opt.textContent = `${f.name} (${f.size_mb} MB)`;
          sel.appendChild(opt);
        });
      });
    }

    function switchTab(name, btn) {
      document.querySelectorAll('.tab-pane').forEach(p => p.classList.remove('active'));
      document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
      document.getElementById('tab-' + name).classList.add('active');
      btn.classList.add('active');
    }

    // Detect whether the URL has both v= and list= (video pasted from a playlist)
    function detectUrlKind(url) {
      try {
        const u = new URL(url.startsWith('http') ? url : 'https://' + url);
        if (!u.hostname.includes('youtube.com') && !u.hostname.includes('youtu.be')) return 'unknown';
        const v = u.searchParams.get('v');
        const list = u.searchParams.get('list');
        if (u.pathname === '/playlist' && list) return 'playlist';
        if (v && list) return 'video-in-playlist';
        return 'video';
      } catch { return 'unknown'; }
    }

    function onUrlInput(val) {
      const banner = document.getElementById('playlist-banner');
      const kind = val.trim() ? detectUrlKind(val.trim()) : 'unknown';
      banner.classList.toggle('visible', kind === 'video-in-playlist');
      if (kind !== 'video-in-playlist') {
        // reset scope choice when banner is hidden
        const def = document.querySelector('input[name=playlist_scope][value=video]');
        if (def) def.checked = true;
      }
    }

    function resolveSubmitUrl(raw) {
      const kind = detectUrlKind(raw);
      if (kind !== 'video-in-playlist') return raw;
      const scopeEl = document.querySelector('input[name=playlist_scope]:checked');
      const scope = scopeEl ? scopeEl.value : 'video';
      const u = new URL(raw);
      if (scope === 'playlist') {
        return 'https://www.youtube.com/playlist?list=' + u.searchParams.get('list');
      }
      // scope === 'video': strip list/index/t params, keep only v=
      return 'https://www.youtube.com/watch?v=' + u.searchParams.get('v');
    }

    function fmtTime(iso) {
      if (!iso) return '';
      return new Date(iso).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
    }

    function fmtDate(iso) {
      if (!iso) return '';
      return new Date(iso).toLocaleDateString([], { month: 'short', day: 'numeric', year: 'numeric' });
    }

    function fmt1k(n) { return n >= 1000 ? (Math.round(n/100)/10) + 'k' : n; }
    function fmtTokens(v) {
      const raw = v.prompt_tokens - (v.cache_read_tokens||0) - (v.cache_create_tokens||0);
      const parts = [];
      if (raw > 0) parts.push(fmt1k(raw) + ' in');
      if (v.cache_create_tokens > 0) parts.push(fmt1k(v.cache_create_tokens) + ' cached✦');
      if (v.cache_read_tokens > 0) parts.push(fmt1k(v.cache_read_tokens) + ' hit✓');
      parts.push(fmt1k(v.completion_tokens) + ' out');
      return parts.join(' · ');
    }

    function fmtElapsed(sec) {
      if (!sec || sec <= 0) return '';
      const m = Math.floor(sec / 60);
      const s = Math.round(sec % 60);
      return m > 0 ? `${m}m ${s}s` : `${s}s`;
    }

    async function submitJob(e) {
      e.preventDefault();
      const rawUrl = document.getElementById('url').value.trim();
      const url = resolveSubmitUrl(rawUrl);
      const recipeEl = document.querySelector('input[name=recipe]:checked');
      const recipe = recipeEl ? recipeEl.value : 'notes';
      const modelEl = document.querySelector('input[name=model]:checked');
      const sonnet = modelEl ? modelEl.value === 'sonnet' : false;

      setError('');
      document.getElementById('submit-btn').disabled = true;

      const resp = await fetch('/api/jobs', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ url, recipe, sonnet }),
      });
      const data = await resp.json();
      document.getElementById('submit-btn').disabled = false;

      if (!resp.ok) { setError(data.detail || JSON.stringify(data)); return; }

      pushUrlHistory(rawUrl);
      document.getElementById('url').value = '';
      document.getElementById('playlist-banner').classList.remove('visible');
      document.getElementById('jobs-empty').style.display = 'none';
      createJobCard(data.job_id);
      _polls[data.job_id] = setInterval(() => pollJob(data.job_id), 2000);
      pollJob(data.job_id);
    }

    function driveMode() {
      const el = document.querySelector('input[name=drive-mode]:checked');
      return el ? el.value : 'link';
    }

    function onDriveModeChange() {
      const local = driveMode() === 'local';
      document.getElementById('drive-url').placeholder = local
        ? '/Users/you/Downloads/recording.mp4'
        : 'https://drive.google.com/file/d/.../view';
      document.getElementById('drive-remote-select').style.display = local ? 'none' : '';
      document.getElementById('local-file-select').style.display = local ? '' : 'none';
      // Persist the mode: a server restart reloads the page, and silently
      // reverting to Drive mode sends local paths down the Drive source.
      try { localStorage.setItem(DRIVE_MODE_KEY, local ? 'local' : 'link'); } catch {}
      if (local) refreshLocalFiles();
      document.getElementById('drive-help').textContent = local
        ? 'Transcribes a file already on disk via Whisper (no download). Pick from ~/Downloads or paste any path. ~$0.39/video.'
        : 'Audio is downloaded from Drive via rclone and transcribed via Whisper — expect ~$0.39/video and a few minutes per run.';
    }

    async function submitDriveJob(e) {
      e.preventDefault();
      const local = driveMode() === 'local';
      const url = document.getElementById('drive-url').value.trim();
      const remote = document.getElementById('drive-remote-select').value;
      const recipeEl = document.querySelector('input[name=drive-recipe]:checked');
      const recipe = recipeEl ? recipeEl.value : 'notes';
      const modelEl = document.querySelector('input[name=drive-model]:checked');
      const sonnet = modelEl ? modelEl.value === 'sonnet' : false;

      setError('', 'drive-error-msg');
      document.getElementById('drive-submit-btn').disabled = true;

      const body = { url, recipe, sonnet, source: local ? 'local' : 'drive' };
      if (!local && remote) body.remote = remote;
      const resp = await fetch('/api/jobs', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      const data = await resp.json();
      document.getElementById('drive-submit-btn').disabled = false;

      if (!resp.ok) { setError(data.detail || JSON.stringify(data), 'drive-error-msg'); return; }

      document.getElementById('drive-url').value = '';
      document.getElementById('drive-jobs-empty').style.display = 'none';
      createJobCard(data.job_id, 'drive-job-cards');
      _polls[data.job_id] = setInterval(() => pollJob(data.job_id), 2000);
      pollJob(data.job_id);
    }

    function createJobCard(jobId, containerId) {
      const card = document.createElement('div');
      card.className = 'job-card';
      card.id = 'job-' + jobId;
      card.innerHTML =
        `<div class="progress-wrap" id="progress-wrap-${jobId}" style="display:none">` +
          `<div class="progress-fill" id="fill-${jobId}" style="width:0%"></div>` +
        `</div>` +
        `<div class="progress-stats" id="stats-${jobId}" style="display:none"></div>` +
        `<table class="vtable">` +
          `<thead><tr>` +
            `<th>Video</th><th>Duration</th>` +
            `<th class="started-col">Started</th>` +
            `<th class="started-col">Last Generated</th>` +
            `<th>Status</th><th>Tokens</th><th>LLM Time</th><th>Cost</th>` +
            `<th class="btn-col">View</th>` +
            `<th class="btn-col"></th>` +
            `<th class="btn-col">Stop</th>` +
          `</tr></thead>` +
          `<tbody id="rows-${jobId}"></tbody>` +
        `</table>`;
      document.getElementById(containerId || 'job-cards').prepend(card);
    }

    async function pollJob(jobId) {
      const resp = await fetch('/api/jobs/' + jobId);
      if (!resp.ok) return;
      const d = await resp.json();

      const total = d.total || 0;
      const done = (d.completed || 0) + (d.failed || 0) + (d.skipped || 0);
      if (total > 1) {
        const pct = Math.round(done / total * 100);
        document.getElementById('progress-wrap-' + jobId).style.display = 'block';
        document.getElementById('fill-' + jobId).style.width = pct + '%';
        const statsEl = document.getElementById('stats-' + jobId);
        statsEl.style.display = 'block';
        const parts = [];
        if (d.completed) parts.push(d.completed + ' completed');
        if (d.skipped) parts.push(d.skipped + ' already exist');
        if (d.failed) parts.push(d.failed + ' failed');
        parts.push(total + ' total');
        if (d.total_cost_usd > 0) parts.push('$' + d.total_cost_usd.toFixed(4));
        statsEl.textContent = parts.join(' · ');
      }

      const tbody = document.getElementById('rows-' + jobId);
      tbody.innerHTML = '';
      // Job-level failure before any video row exists (e.g. Drive 403 at metadata fetch):
      // pollJob would otherwise render an empty table with no explanation.
      if (d.status === 'failed' && (d.videos || []).length === 0) {
        const tr = document.createElement('tr');
        const msg = (d.error || 'Job failed before any video could be processed.')
          .replace(/</g, '&lt;');
        tr.innerHTML =
          `<td colspan="11"><span class="badge badge-failed">failed</span>` +
          `<div class="error-detail">${msg}</div></td>`;
        tbody.appendChild(tr);
      }
      (d.videos || []).forEach(v => {
        const sk = v.status.replace(/-/g, '-');
        const dur = v.duration_min > 0 ? Math.round(v.duration_min) + ' min' : '';
        const ytUrl = v.url || ('https://youtube.com/watch?v=' + v.video_id);
        const label = v.title || v.video_id;
        // For skipped rows, show the folder path below the title
        const folderPath = v.status === 'skipped' && v.output_path
          ? `<div class="folder-path" title="${v.output_path}">${v.output_path}</div>`
          : '';
        const titleCell = `<a href="${ytUrl}" target="_blank" class="video-title" title="${label}">${label}</a><div class="video-id">${v.video_id}</div>${folderPath}`;
        const statusLabel = v.status === 'skipped' ? 'already exists' : v.status;
        const statusCell = v.failure_reason
          ? `<span class="badge badge-${sk}">${statusLabel}</span><div class="error-detail">${v.failure_reason}</div>`
          : `<span class="badge badge-${sk}">${statusLabel}</span>`;
        const isFailed = ['failed', 'failed-interrupted', 'halted'].includes(v.status);
        const viewBtn = (v.html_path || v.output_path)
          ? `<button class="view-btn" onclick="window.open('/files?path=${encodeURIComponent(v.html_path || v.output_path)}','_blank')">View</button>`
          : (isFailed
              ? `<button class="view-btn" onclick="retryUrl(${JSON.stringify(ytUrl)})">Retry</button>`
              : '');
        const folderBtn = v.output_path
          ? `<button class="folder-btn" title="Open folder in Finder" onclick='openFolder(${JSON.stringify(v.output_path)})'>📂</button>`
          : '';
        const stopBtn = v.status === 'started'
          ? `<button class="danger" onclick="cancelJob('${jobId}')">Stop</button>`
          : '';
        // started_at column: for skipped, show nothing meaningful; completed_at = last generated
        const startedCell = v.status === 'skipped' ? '' : fmtTime(v.started_at);
        const lastGenCell = v.status === 'skipped' ? fmtDate(v.completed_at) : fmtTime(v.completed_at);
        const tr = document.createElement('tr');
        tr.innerHTML =
          `<td>${titleCell}</td>` +
          `<td style="color:var(--muted)">${dur}</td>` +
          `<td class="started-col" style="color:var(--muted)">${startedCell}</td>` +
          `<td class="started-col" style="color:var(--muted)">${lastGenCell}</td>` +
          `<td>${statusCell}</td>` +
          `<td style="color:var(--muted);font-size:0.72rem">${v.prompt_tokens > 0 ? fmtTokens(v) : ''}</td>` +
          `<td style="color:var(--muted)">${fmtElapsed(v.llm_elapsed_sec)}</td>` +
          `<td style="color:var(--muted)">${v.cost_usd > 0 ? '$' + v.cost_usd.toFixed(4) : ''}</td>` +
          `<td class="btn-col">${viewBtn}</td>` +
          `<td class="btn-col">${folderBtn}</td>` +
          `<td class="btn-col">${stopBtn}</td>`;
        tbody.appendChild(tr);
      });

      if (['done', 'failed', 'cancelled'].includes(d.status)) {
        clearInterval(_polls[jobId]);
        refreshRecent();
      }
    }

    async function cancelJob(jobId) {
      await fetch('/api/jobs/' + jobId, { method: 'DELETE' });
    }

    async function openFolder(path) {
      try {
        const resp = await fetch('/api/open-folder?path=' + encodeURIComponent(path), { method: 'POST' });
        const data = await resp.json();
        if (!resp.ok) {
          alert('open-folder error ' + resp.status + ': ' + JSON.stringify(data));
        } else {
          console.log('openFolder ok:', data.opened);
        }
      } catch(e) {
        alert('openFolder fetch failed: ' + e);
      }
    }

    function setError(msg, elId) {
      const el = document.getElementById(elId || 'error-msg');
      el.textContent = msg;
      el.style.display = msg ? 'block' : 'none';
    }
  </script>
</body>
</html>
"""
