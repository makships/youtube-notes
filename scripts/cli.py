"""yt-notes — CLI entry point (Typer)."""

from __future__ import annotations

import hashlib
import json
import subprocess
from dataclasses import replace
from pathlib import Path
from typing import Any

import frontmatter as fm_lib
import mistune
import typer
import yaml

from scripts.avatar import avatar_img_html, channel_avatar
from scripts.brands import brands_for, fix_spelling, load_brands
from scripts.cost import CostCapExceeded
from scripts.diagram import ProcessDiagram, diagram_from_spec
from scripts.drive_transcript import fetch_drive_transcript
from scripts.filenames import slug_from_title
from scripts.frames import FrameResult, embed_frames_in_markdown, read_manual_frames
from scripts.frontmatter_index import iter_notes
from scripts.index_writer import materialize_staging, update_index_for_video
from scripts.local_transcript import fetch_local_transcript
from scripts.notes_markdown import render_markdown
from scripts.notes_spec import build_notes_spec, to_diagram_spec
from scripts.pdf_export import export_pdf
from scripts.recipes.loader import Recipe, load_recipe
from scripts.recipes.runner import RecipeResult, run_recipe
from scripts.renderer.post_process import (
    build_stage_strip,
    extract_lede,
    make_renderer,
    post_process,
)
from scripts.renderer.template import HTML_TEMPLATE, build_toc_html
from scripts.sources import VideoRef
from scripts.sources.drive import DriveFileSource, DriveFolderSource
from scripts.sources.local import LocalFileSource
from scripts.sources.youtube import YouTubePlaylistUrlSource, YouTubeUrlSource
from scripts.state import StateStore, Status
from scripts.tagging import enforce
from scripts.transcript import fetch_transcript

app = typer.Typer(name="yt-notes", help="Generate editorial notes from YouTube videos.")

RECIPES_DIR = Path(__file__).parent.parent / "recipes"
TAXONOMY_PATH = RECIPES_DIR / "_taxonomy.md"
_DEFAULT_STATE_ROOT = Path("_state")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _load_recipe_or_exit(name: str) -> Recipe:
    recipe_path = RECIPES_DIR / f"{name}.md"
    if not recipe_path.exists():
        typer.echo(f"error: recipe '{name}' not found at {recipe_path}", err=True)
        raise typer.Exit(code=1)
    return load_recipe(recipe_path)


def _video_dir(video: VideoRef, output_dir: Path) -> Path:
    """Per-video folder: <output_dir>/<slug>__<video_id>/ (D6/D9).

    Folders are keyed on the stable ``video_id`` suffix, not the slug. If a
    folder for this video already exists (possibly created by another tool —
    e.g. the Hammerspoon manual screenshot capture — under a different slug),
    reuse it so both tools share one folder per video. Only when no folder
    matches do we create a fresh ``<slug>__<video_id>`` path.
    """
    existing = _find_existing_video_dir(output_dir, video.video_id)
    if existing is not None:
        return existing
    slug = slug_from_title(video.title)
    return output_dir / f"{slug}__{video.video_id}"


def _find_existing_video_dir(output_dir: Path, video_id: str) -> Path | None:
    """Return an existing ``*__<video_id>`` folder under output_dir, or None.

    When multiple folders match the same video_id (a pre-existing duplicate),
    prefer the one that already holds the pipeline's ``notes.md`` so we keep
    writing into the canonical pipeline folder; otherwise return the first
    match in sorted order for determinism.
    """
    if not output_dir.exists():
        return None
    matches = sorted(p for p in output_dir.glob(f"*__{video_id}") if p.is_dir())
    if not matches:
        return None
    for m in matches:
        if (m / "notes.md").exists():
            return m
    return matches[0]


def _output_paths(
    video: VideoRef,
    recipe: Recipe,  # noqa: ARG001 (recipe kept for compat)
    output_dir: Path,
) -> tuple[Path, Path]:
    """Return (notes.md path, notes.html path) inside the per-video folder."""
    md_path = _video_dir(video, output_dir) / "notes.md"
    return md_path, md_path.with_suffix(".html")


def _make_markdown(
    result: RecipeResult,
    *,
    video: VideoRef,
    recipe: Recipe,
    extra_frontmatter: dict[str, Any] | None = None,
    body_override: str | None = None,
) -> str:
    """Assemble the final notes.md content.

    extra_frontmatter: additional keys merged into the YAML block (e.g. frames_status).
    body_override: use instead of result.markdown when frames have been embedded.
    """
    fm: dict[str, Any] = {
        "video_id": video.video_id,
        "source": video.url,
        "title": video.title,
        "channel": video.channel,
        "channel_handle": video.channel_handle,
        "published_date": video.published_date,
        "duration_min": video.duration_min,
        "topic": result.normalized_tags.get("topic", "uncategorized"),
        "tags": result.normalized_tags.get("tags", []),
        "prompt_version": f"{recipe.name}-{result.prompt_version}",
        "model_used": result.model_used,
        "cost_usd": round(result.cost_usd, 6),
    }
    if extra_frontmatter:
        fm.update(extra_frontmatter)
    body = body_override if body_override is not None else result.markdown
    fm_yaml = yaml.dump(fm, default_flow_style=False, allow_unicode=True, sort_keys=False)
    return f"---\n{fm_yaml}---\n\n{body}"


_PF_OPEN_JS = (
    "function pfOpen(asWindow){var s=document.querySelector('#pf svg').outerHTML;"
    "var b=new Blob(['<!doctype html><meta charset=utf-8><title>Process flow</title>"
    "<body style=\\'margin:0;background:#f1f6f5\\'>'+s+'</body>'],{type:'text/html'});"
    "window.open(URL.createObjectURL(b),'_blank',asWindow?'popup,width=1600,height=900':'');}"
)


def _diagram_band(svg: str) -> str:
    """Full-width diagram with buttons to pop it out, e.g. onto a second monitor.

    The pop-out uses the SVG embedded in this page, so it works wherever notes.html is
    opened (including the Drive mirror); the assets/ file link is a fallback.
    """
    return (
        '<div class="pf-band">'
        '<div class="pf-tools">'
        '<button type="button" onclick="pfOpen(true)">Open in new window</button>'
        '<button type="button" onclick="pfOpen(false)">Open in new tab</button>'
        '<a href="assets/process-flow.svg" target="_blank">SVG file</a>'
        "</div>"
        f'<figure class="process-flow" id="pf">{svg}</figure>'
        f"<script>{_PF_OPEN_JS}</script>"
        "</div>"
    )


def _render_html(
    markdown_body: str,
    *,
    video: VideoRef,
    result: RecipeResult,
    diagram_svg: str | None = None,
    avatar_html: str = "",
) -> str:
    renderer = make_renderer()
    md = mistune.create_markdown(renderer=renderer, plugins=["table", "url"])
    raw_html = md(markdown_body)
    body_html, section_titles = post_process(raw_html, video)
    body_html, lede_html = extract_lede(body_html)

    topic = result.normalized_tags.get("topic", "uncategorized")
    diagram_html = _diagram_band(diagram_svg) if diagram_svg else ""

    return HTML_TEMPLATE.format(
        title=video.title,
        topic_label=topic.title(),
        channel=video.channel,
        duration_min=round(video.duration_min, 1),
        published_date=video.published_date,
        video_id=video.video_id,
        lede_html=lede_html,
        avatar_html=avatar_html,
        diagram_html=diagram_html,
        stage_strip_html=build_stage_strip(section_titles, diagram=bool(diagram_svg)),
        toc_html=build_toc_html(section_titles),
        body_html=body_html,
    )


def _save_companion_transcript(video: VideoRef, segments: list, *, video_dir: Path) -> None:
    """Save the raw transcript side-by-side with notes.md (D9).

    Writes to <video_dir>/transcript.md — the same per-video folder as the notes,
    so callers never have to navigate to a separate flat directory.
    """
    t_path = RECIPES_DIR / "transcript.md"
    if not t_path.exists():
        return
    t_recipe = load_recipe(t_path)
    t_md_path = video_dir / "transcript.md"
    if t_md_path.exists():
        return
    t_result = run_recipe(t_recipe, video, segments, taxonomy_path=TAXONOMY_PATH)
    video_dir.mkdir(parents=True, exist_ok=True)
    t_md_path.write_text(_make_markdown(t_result, video=video, recipe=t_recipe), encoding="utf-8")


def _write_outputs(
    result: RecipeResult,
    *,
    video: VideoRef,
    recipe: Recipe,
    output_dir: Path,
    diagram: ProcessDiagram | None = None,
    spec: dict[str, Any] | None = None,
    pdf: bool = True,
) -> Path:
    """Write notes.md + notes.html (+ notes.pdf) + frames manifest to the per-video folder.

    S1 manual-frame workflow: reads any existing *m*s.png files from assets/
    (placed there by the Hammerspoon Cmd+1 hotkey while watching the video) and
    embeds them in the correct section context (D13).  If no screenshots exist yet
    the notes are written without image embeds — no broken links (D12).
    """
    vid_dir = _video_dir(video, output_dir)
    assets_dir = vid_dir / "assets"
    vid_dir.mkdir(parents=True, exist_ok=True)
    assets_dir.mkdir(parents=True, exist_ok=True)

    md_path = vid_dir / "notes.md"
    html_path = vid_dir / "notes.html"

    # S1: read manually-captured frames from assets/ (D12: no-op when none present)
    frame_result: FrameResult = read_manual_frames(assets_dir)

    # D13: embed frames in section context; D12: no-op when frame list is empty
    enriched_body = embed_frames_in_markdown(result.markdown, frame_result.frames, video.video_id)

    # Process-flow diagram: SVG + spec in assets/, embedded at the top of notes.md
    md_body = enriched_body
    if diagram is not None:
        (assets_dir / "process-flow.svg").write_text(diagram.svg, encoding="utf-8")
        (assets_dir / "process-flow.json").write_text(
            json.dumps(diagram.spec, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        md_body = f"![Process flow](assets/process-flow.svg)\n\n{enriched_body}"
    if spec is not None:
        # The extracted spec lets notes be re-rendered later without another LLM call.
        (assets_dir / "notes-spec.json").write_text(
            json.dumps(spec, indent=2, ensure_ascii=False), encoding="utf-8"
        )

    # Build final notes.md with pipeline frontmatter + frame metadata
    extra_fm: dict[str, Any] = {
        "frames_status": frame_result.status,
        "frame_count": len(frame_result.frames),
    }
    full_md = _make_markdown(
        result,
        video=video,
        recipe=recipe,
        extra_frontmatter=extra_fm,
        body_override=md_body,
    )

    # D10: HTML rendered from the enriched body (not re-running the LLM)
    html = _render_html(
        enriched_body,
        video=video,
        result=result,
        diagram_svg=diagram.svg_inline if diagram is not None else None,
        avatar_html=avatar_img_html(channel_avatar(video), video.channel) if spec else "",
    )

    md_path.write_text(full_md, encoding="utf-8")
    html_path.write_text(html, encoding="utf-8")
    if spec is not None:
        # Drop the previous run's PDF first so a skipped or failed export never
        # leaves an outdated copy to be indexed and mirrored.
        html_path.with_name("notes.pdf").unlink(missing_ok=True)
        if pdf:
            export_pdf(html_path)  # never raises; a missing PDF never blocks the notes

    return md_path


def _generate(
    recipe: Recipe,
    video: VideoRef,
    segments: list,
    *,
    upgrade: bool,
    cost_budget: float | None,
    diagram: bool = True,
) -> tuple[RecipeResult, ProcessDiagram | None, dict[str, Any] | None]:
    """Run the recipe. Notes: one spec extraction, then markdown + diagram from the spec."""
    if recipe.name != "notes" or recipe.skip_llm:
        result = run_recipe(
            recipe,
            video,
            segments,
            taxonomy_path=TAXONOMY_PATH,
            upgrade=upgrade,
            cost_budget=cost_budget,
        )
        return result, None, None

    res = build_notes_spec(
        recipe,
        video,
        segments,
        taxonomy_path=TAXONOMY_PATH,
        upgrade=upgrade,
        cost_budget=cost_budget,
    )
    spec = res.spec
    brands = brands_for([video.title, video.channel, spec.get("title", "")], load_brands())
    if brands:  # tags/topic are taxonomy slugs; leave their casing alone
        spec = {
            k: v if k in ("tags", "topic") else fix_spelling(v, brands) for k, v in spec.items()
        }
    for w in res.warnings:
        typer.echo(f"warn  {video.video_id}: {w}", err=True)
    result = RecipeResult(
        markdown=render_markdown(spec),
        normalized_tags=res.normalized_tags,
        model_used=res.model_used,
        cost_usd=res.cost_usd,
        prompt_version=res.prompt_version,
        prompt_tokens=res.prompt_tokens,
        completion_tokens=res.completion_tokens,
        llm_elapsed_sec=res.llm_elapsed_sec,
        cache_read_tokens=res.cache_read_tokens,
        cache_create_tokens=res.cache_create_tokens,
    )
    pf = diagram_from_spec(to_diagram_spec(spec), model=res.model_used) if diagram else None
    return result, pf, spec


def _process_video(
    video: VideoRef,
    *,
    recipe: Recipe,
    state: StateStore,
    upgrade: bool = False,
    cost_budget: float | None = None,
    output_dir: Path,
    force: bool = False,
    remote: str | None = None,
    diagram: bool = True,
    pdf: bool = True,
) -> float:
    md_path, _ = _output_paths(video, recipe, output_dir)
    if not force and md_path.exists():
        typer.echo(f"skip  {video.video_id}  (already exists, use --force to overwrite)")
        return 0.0

    state.mark_started(
        video_id=video.video_id,
        url=video.url,
        duration_min=video.duration_min,
        title=video.title,
    )
    try:
        if video.source_kind == "drive":
            segments = fetch_drive_transcript(video, remote=remote)
        elif video.source_kind == "local":
            segments = fetch_local_transcript(video)
        else:
            segments = fetch_transcript(video.video_id)

        # Drive VideoRefs arrive with duration_min=0.0 because metadata is
        # resolved without downloading the media (see sources/drive.py). Whisper's
        # segment timings give the real length, so backfill it before notes
        # frontmatter and the Drive index CSV are written — otherwise every Drive
        # note records a false "0.0 min". Also covers a local file whose ffprobe
        # probe failed.
        if not video.duration_min and segments:
            last = segments[-1]
            video = replace(video, duration_min=round((last.start + last.duration) / 60, 3))

        result, pf, spec = _generate(
            recipe, video, segments, upgrade=upgrade, cost_budget=cost_budget, diagram=diagram
        )
        written = _write_outputs(
            result,
            video=video,
            recipe=recipe,
            output_dir=output_dir,
            diagram=pf,
            spec=spec,
            pdf=pdf,
        )
        total_cost = result.cost_usd
        if not recipe.skip_llm:
            _save_companion_transcript(video, segments, video_dir=_video_dir(video, output_dir))
        state.mark_completed(
            video_id=video.video_id,
            output_path=str(written),
            cost_usd=total_cost,
            prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens,
            llm_elapsed_sec=result.llm_elapsed_sec,
            cache_read_tokens=result.cache_read_tokens,
            cache_create_tokens=result.cache_create_tokens,
        )
        update_index_for_video(state=state, video_id=video.video_id, output_dir=output_dir)
        typer.echo(f"ok    {video.video_id}  ${total_cost:.4f}  → {written.name}")
        return total_cost
    except Exception as e:
        state.mark_failed(video_id=video.video_id, reason=str(e), url=video.url)
        raise


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


@app.command()
def video(
    url: str = typer.Argument(..., help="YouTube video URL"),
    output_dir: str | None = typer.Option(None, "--output-dir", help="Output directory"),
    recipe_name: str = typer.Option("notes", "--recipe", help="Recipe name"),
    sonnet: bool = typer.Option(False, "--sonnet", help="Use Sonnet model (upgrade)"),
    force: bool = typer.Option(False, "--force", help="Overwrite existing output files"),
    no_diagram: bool = typer.Option(False, "--no-diagram", help="Skip the process-flow diagram"),
    no_pdf: bool = typer.Option(False, "--no-pdf", help="Skip the notes.pdf export"),
    cost_cap: float | None = typer.Option(None, "--cost-cap", help="Per-video cost cap (USD)"),
    state_root: str = typer.Option(str(_DEFAULT_STATE_ROOT), "--state-root"),
) -> None:
    """Process a single YouTube video URL."""
    src = YouTubeUrlSource(url)
    videos = src.enumerate()
    recipe = _load_recipe_or_exit(recipe_name)

    out_dir = Path(output_dir) if output_dir else Path(recipe.output_dir).expanduser()
    state = StateStore(root=Path(state_root), job_id=f"single-{src.video_id}")

    total_cost = 0.0
    for v in videos:
        total_cost += _process_video(
            v,
            recipe=recipe,
            state=state,
            upgrade=sonnet,
            cost_budget=cost_cap,
            output_dir=out_dir,
            force=force,
            diagram=not no_diagram,
            pdf=not no_pdf,
        )
    typer.echo(f"done  total=${total_cost:.4f}")


@app.command()
def playlist(
    url: str = typer.Argument(..., help="YouTube playlist URL"),
    output_dir: str | None = typer.Option(None, "--output-dir", help="Output directory"),
    recipe_name: str = typer.Option("notes", "--recipe", help="Recipe name"),
    sonnet: bool = typer.Option(False, "--sonnet", help="Use Sonnet model (upgrade)"),
    force: bool = typer.Option(False, "--force", help="Overwrite existing output files"),
    no_diagram: bool = typer.Option(False, "--no-diagram", help="Skip the process-flow diagram"),
    no_pdf: bool = typer.Option(False, "--no-pdf", help="Skip the notes.pdf export"),
    resume: bool = typer.Option(False, "--resume", help="Resume interrupted run"),
    max_videos: int | None = typer.Option(None, "--max-videos", help="Limit videos processed"),
    cost_cap: float | None = typer.Option(None, "--cost-cap", help="Per-video cost cap (USD)"),
    state_root: str = typer.Option(str(_DEFAULT_STATE_ROOT), "--state-root"),
) -> None:
    """Process all videos in a YouTube playlist."""
    src = YouTubePlaylistUrlSource(url)
    recipe = _load_recipe_or_exit(recipe_name)

    out_dir = Path(output_dir) if output_dir else Path(recipe.output_dir).expanduser()
    state = StateStore(root=Path(state_root), job_id=f"playlist-{src.playlist_id}")

    if resume:
        state.reconcile_interrupted()

    videos = src.enumerate()
    if max_videos is not None:
        videos = videos[:max_videos]

    total_cost = 0.0
    for v in videos:
        try:
            total_cost += _process_video(
                v,
                recipe=recipe,
                state=state,
                upgrade=sonnet,
                cost_budget=cost_cap,
                output_dir=out_dir,
                force=force,
                diagram=not no_diagram,
                pdf=not no_pdf,
            )
        except Exception as e:
            typer.echo(f"fail  {v.video_id}: {e}", err=True)
            continue

    typer.echo(f"done  total=${total_cost:.4f}")


@app.command()
def batch(
    file: str = typer.Argument(..., help="File containing YouTube URLs (one per line)"),
    output_dir: str | None = typer.Option(None, "--output-dir", help="Output directory"),
    recipe_name: str = typer.Option("notes", "--recipe", help="Recipe name"),
    sonnet: bool = typer.Option(False, "--sonnet", help="Use Sonnet model (upgrade)"),
    force: bool = typer.Option(False, "--force", help="Overwrite existing output files"),
    no_diagram: bool = typer.Option(False, "--no-diagram", help="Skip the process-flow diagram"),
    no_pdf: bool = typer.Option(False, "--no-pdf", help="Skip the notes.pdf export"),
    cost_cap: float | None = typer.Option(None, "--cost-cap", help="Per-video cost cap (USD)"),
    state_root: str = typer.Option(str(_DEFAULT_STATE_ROOT), "--state-root"),
) -> None:
    """Process multiple videos from a URL file (one URL per line, # comments skipped)."""
    url_file = Path(file)
    if not url_file.exists():
        typer.echo(f"error: file not found: {url_file}", err=True)
        raise typer.Exit(code=1)

    file_bytes = url_file.read_bytes()
    lines = file_bytes.decode().splitlines()
    urls = [line.strip() for line in lines if line.strip() and not line.strip().startswith("#")]

    recipe = _load_recipe_or_exit(recipe_name)
    out_dir = Path(output_dir) if output_dir else Path(recipe.output_dir).expanduser()

    file_hash = hashlib.sha1(file_bytes).hexdigest()[:8]
    state = StateStore(root=Path(state_root), job_id=f"batch-{file_hash}")

    total_cost = 0.0
    for url in urls:
        src = YouTubeUrlSource(url)
        videos = src.enumerate()
        for v in videos:
            try:
                total_cost += _process_video(
                    v,
                    recipe=recipe,
                    state=state,
                    upgrade=sonnet,
                    cost_budget=cost_cap,
                    output_dir=out_dir,
                    force=force,
                    diagram=not no_diagram,
                    pdf=not no_pdf,
                )
            except Exception as e:
                typer.echo(f"fail  {v.video_id}: {e}", err=True)
                continue

    typer.echo(f"done  total=${total_cost:.4f}")


@app.command()
def retag(
    all_notes: bool = typer.Option(False, "--all", help="Retag all notes"),
    where: str | None = typer.Option(None, "--where", help="Filter (e.g. topic=uncategorized)"),
    notes_dir: str | None = typer.Option(None, "--notes-dir", help="Notes directory"),
) -> None:
    """Re-run tagging on existing notes without re-calling the LLM."""
    if not all_notes and where is None:
        typer.echo("error: requires --all or --where", err=True)
        raise typer.Exit(code=1)

    filter_topic: str | None = None
    if where and "=" in where:
        key, val = where.split("=", 1)
        if key.strip() == "topic":
            filter_topic = val.strip()

    roots = [Path(notes_dir)] if notes_dir else [Path(".")]

    for path, fm in iter_notes(roots, filter_topic=filter_topic):
        new_tags = enforce(
            llm_frontmatter=fm,
            channel_handle=fm.get("channel_handle"),
            taxonomy_path=TAXONOMY_PATH,
        )
        try:
            post = fm_lib.load(str(path))
            post.metadata["topic"] = new_tags["topic"]
            post.metadata["tags"] = new_tags["tags"]
            path.write_text(fm_lib.dumps(post), encoding="utf-8")
            typer.echo(f"retag {path.name}  topic={new_tags['topic']}")
        except Exception as e:
            typer.echo(f"warn  {path.name}: {e}", err=True)


@app.command()
def rederive(
    recipe_name: str = typer.Option(..., "--recipe", help="Recipe name"),
    notes_dir: str | None = typer.Option(None, "--notes-dir", help="Notes directory to scan"),
    force: bool = typer.Option(
        False, "--force", help="Re-derive even if prompt_version is current"
    ),
    sonnet: bool = typer.Option(False, "--sonnet", help="Use Sonnet model (upgrade)"),
    cost_cap: float | None = typer.Option(None, "--cost-cap", help="Per-video cost cap (USD)"),
) -> None:
    """Re-derive note content by re-running the LLM recipe."""
    recipe = _load_recipe_or_exit(recipe_name)
    current_version = f"{recipe.name}-{recipe.prompt_version}"

    roots = [Path(notes_dir)] if notes_dir else [Path(".")]

    for path, fm in iter_notes(roots):
        stored_version = fm.get("prompt_version", "")
        if not force and stored_version == current_version:
            typer.echo(f"skip  {path.name}  (prompt_version current)")
            continue

        video_id = fm.get("video_id")
        if not video_id:
            typer.echo(f"warn  {path.name}: no video_id in frontmatter", err=True)
            continue

        video = VideoRef(
            video_id=video_id,
            url=fm.get("source", f"https://www.youtube.com/watch?v={video_id}"),
            title=fm.get("title", ""),
            channel=fm.get("channel", ""),
            channel_handle=fm.get("channel_handle"),
            published_date=fm.get("published_date", "unknown"),
            duration_min=float(fm.get("duration_min", 0)),
            description="",
            source_kind="youtube",
        )

        try:
            segments = fetch_transcript(video.video_id)
            result, _, _ = _generate(
                recipe, video, segments, upgrade=sonnet, cost_budget=cost_cap, diagram=False
            )
            post = fm_lib.load(str(path))
            post.content = result.markdown
            post.metadata.update(
                {
                    "topic": result.normalized_tags.get("topic", "uncategorized"),
                    "tags": result.normalized_tags.get("tags", []),
                    "prompt_version": f"{recipe.name}-{result.prompt_version}",
                    "model_used": result.model_used,
                    "cost_usd": round(result.cost_usd, 6),
                }
            )
            path.write_text(fm_lib.dumps(post), encoding="utf-8")
            typer.echo(f"ok    {path.name}  ${result.cost_usd:.4f}")
        except Exception as e:
            typer.echo(f"fail  {path.name}: {e}", err=True)
            continue


@app.command()
def status(
    state_root: str | None = typer.Option(None, "--state-root", help="State root directory"),
) -> None:
    """Show processing status counts."""
    root = Path(state_root) if state_root else _DEFAULT_STATE_ROOT

    if not root.exists():
        typer.echo("no state found")
        return

    counts: dict[str, int] = {}
    for json_file in root.rglob("*.json"):
        try:
            data = json.loads(json_file.read_text())
            s = data.get("status", "unknown")
            counts[s] = counts.get(s, 0) + 1
        except Exception:
            continue

    if not counts:
        typer.echo("no state found")
        return

    for status_name, count in sorted(counts.items()):
        typer.echo(f"{status_name:20s} {count}")


@app.command()
def drive(
    file_id_or_url: str = typer.Argument(..., help="Google Drive file ID or URL"),
    output_dir: str | None = typer.Option(None, "--output-dir", help="Output directory"),
    recipe_name: str = typer.Option("notes", "--recipe", help="Recipe name"),
    sonnet: bool = typer.Option(False, "--sonnet", help="Use Sonnet model (upgrade)"),
    force: bool = typer.Option(False, "--force", help="Overwrite existing output files"),
    no_diagram: bool = typer.Option(False, "--no-diagram", help="Skip the process-flow diagram"),
    no_pdf: bool = typer.Option(False, "--no-pdf", help="Skip the notes.pdf export"),
    cost_cap: float | None = typer.Option(None, "--cost-cap", help="Per-video cost cap (USD)"),
    remote: str | None = typer.Option(
        None,
        "--remote",
        help="rclone remote holding the Drive files (see `rclone listremotes`). "
        "Defaults to the YT_NOTES_RCLONE_REMOTE env var, then 'gdrive'.",
    ),
    state_root: str = typer.Option(str(_DEFAULT_STATE_ROOT), "--state-root"),
) -> None:
    """Process a single Google Drive video file via Whisper transcription.

    Authentication uses an already-authorised rclone Drive remote (OAuth token in
    ~/.config/rclone/rclone.conf). No Chrome cookies, GCP project, or credentials
    JSON needed. Pass --remote to select a non-default remote.
    """
    src = DriveFileSource(file_id_or_url, remote=remote)
    videos = src.enumerate()
    recipe = _load_recipe_or_exit(recipe_name)

    out_dir = Path(output_dir) if output_dir else Path(recipe.output_dir).expanduser()
    state = StateStore(root=Path(state_root), job_id=f"drive-{src.file_id}")

    total_cost = 0.0
    for v in videos:
        total_cost += _process_video(
            v,
            recipe=recipe,
            state=state,
            upgrade=sonnet,
            cost_budget=cost_cap,
            output_dir=out_dir,
            force=force,
            diagram=not no_diagram,
            pdf=not no_pdf,
            remote=remote,
        )
    typer.echo(f"done  total=${total_cost:.4f}")


@app.command()
def local(
    file_path: str = typer.Argument(..., help="Path to a local video or audio file"),
    output_dir: str | None = typer.Option(None, "--output-dir", help="Output directory"),
    recipe_name: str = typer.Option("notes", "--recipe", help="Recipe name"),
    sonnet: bool = typer.Option(False, "--sonnet", help="Use Sonnet model (upgrade)"),
    force: bool = typer.Option(False, "--force", help="Overwrite existing output files"),
    no_diagram: bool = typer.Option(False, "--no-diagram", help="Skip the process-flow diagram"),
    no_pdf: bool = typer.Option(False, "--no-pdf", help="Skip the notes.pdf export"),
    cost_cap: float | None = typer.Option(None, "--cost-cap", help="Per-video cost cap (USD)"),
    state_root: str = typer.Option(str(_DEFAULT_STATE_ROOT), "--state-root"),
) -> None:
    """Transcribe a local video/audio file via Whisper (no download).

    Use this for recordings already on disk — e.g. a corporate Google Drive
    video that yt-dlp can't fetch (HTTP 403): download it in your browser, then
    point this command at the file. Auth-free; just ffmpeg + Whisper.
    """
    src = LocalFileSource(file_path)
    videos = src.enumerate()
    recipe = _load_recipe_or_exit(recipe_name)

    out_dir = Path(output_dir) if output_dir else Path(recipe.output_dir).expanduser()
    state = StateStore(root=Path(state_root), job_id=f"local-{videos[0].video_id}")

    total_cost = 0.0
    for v in videos:
        total_cost += _process_video(
            v,
            recipe=recipe,
            state=state,
            upgrade=sonnet,
            cost_budget=cost_cap,
            output_dir=out_dir,
            force=force,
            diagram=not no_diagram,
            pdf=not no_pdf,
        )
    typer.echo(f"done  total=${total_cost:.4f}")


@app.command(name="drive-folder")
def drive_folder(
    folder_id_or_url: str = typer.Argument(..., help="Google Drive folder ID or URL"),
    output_dir: str | None = typer.Option(None, "--output-dir", help="Output directory"),
    recipe_name: str = typer.Option("notes", "--recipe", help="Recipe name"),
    sonnet: bool = typer.Option(False, "--sonnet", help="Use Sonnet model (upgrade)"),
    force: bool = typer.Option(False, "--force", help="Overwrite existing output files"),
    no_diagram: bool = typer.Option(False, "--no-diagram", help="Skip the process-flow diagram"),
    no_pdf: bool = typer.Option(False, "--no-pdf", help="Skip the notes.pdf export"),
    cost_cap: float | None = typer.Option(
        None, "--cost-cap", help="Aggregate cost cap (USD) across folder"
    ),
    state_root: str = typer.Option(str(_DEFAULT_STATE_ROOT), "--state-root"),
) -> None:
    """Process all video files in a Google Drive folder.

    Note: folder enumeration is not currently supported. Use ``yt-notes drive <url>``
    to process individual files.
    """
    src = DriveFolderSource(folder_id_or_url)
    try:
        videos = src.enumerate()
    except NotImplementedError as e:
        typer.echo(f"error: {e}", err=True)
        raise typer.Exit(code=1) from e

    if not videos:
        typer.echo(f"no videos found in folder {src.folder_id}")
        return

    recipe = _load_recipe_or_exit(recipe_name)
    out_dir = Path(output_dir) if output_dir else Path(recipe.output_dir).expanduser()
    state = StateStore(root=Path(state_root), job_id=f"drive-folder-{src.folder_id}")

    total_cost = 0.0
    for v in videos:
        remaining: float | None = None
        if cost_cap is not None:
            remaining = cost_cap - total_cost
            if remaining <= 0:
                typer.echo(
                    f"stop  aggregate cost cap ${cost_cap:.2f} reached (spent ${total_cost:.4f})"
                )
                break
        try:
            total_cost += _process_video(
                v,
                recipe=recipe,
                state=state,
                upgrade=sonnet,
                cost_budget=remaining,
                output_dir=out_dir,
                force=force,
                diagram=not no_diagram,
                pdf=not no_pdf,
            )
        except CostCapExceeded as e:
            typer.echo(f"stop  {e}", err=True)
            break
        except Exception as e:
            typer.echo(f"fail  {v.video_id}: {e}", err=True)
            continue

    typer.echo(f"done  total=${total_cost:.4f}")


@app.command(name="rebuild-index")
def rebuild_index(
    state_root: str = typer.Option(
        str(_DEFAULT_STATE_ROOT),
        "--state-root",
        help="Root state directory (default: _state)",
    ),
) -> None:
    """Backfill _index.csv from existing state files.

    Walks every job directory under _state/, finds completed videos, and upserts
    an index row for each. Safe to re-run; idempotent. Use after upgrading to the
    Drive-sync feature, or to recover from a manually-deleted _index.csv.
    """
    recipe = _load_recipe_or_exit("notes")
    out_dir = Path(recipe.output_dir).expanduser()
    state_root_path = Path(state_root)
    if not state_root_path.exists():
        typer.echo(f"error: state root '{state_root_path}' does not exist", err=True)
        raise typer.Exit(code=1)

    count = 0
    for job_dir in sorted(state_root_path.iterdir()):
        if not job_dir.is_dir():
            continue
        store = StateStore(root=state_root_path, job_id=job_dir.name)
        for vs in store.list_all():
            if vs.status not in (Status.COMPLETED, Status.SKIPPED):
                continue
            update_index_for_video(state=store, video_id=vs.video_id, output_dir=out_dir)
            count += 1
    typer.echo(f"Rebuilt index with {count} completed-video row(s) in {out_dir / '_index.csv'}")


@app.command(name="sync-drive")
def sync_drive(
    dry_run: bool = typer.Option(
        False, "--dry-run", help="Pass --dry-run to rclone (no files moved)"
    ),
    remote: str = typer.Option(
        "gdrive-personal:youtube-notes",
        "--remote",
        help="rclone remote path (default targets the personal Drive remote, not the work one)",
    ),
) -> None:
    """Mirror the _drive-staging/ folder to Google Drive via rclone.

    Rebuilds the flat-named staging directory then calls:
        rclone sync <output_dir>/_drive-staging/ <remote>/

    Requires rclone to be installed and a 'gdrive' remote configured.
    One-time setup: brew install rclone && rclone config
    """
    recipe = _load_recipe_or_exit("notes")
    out_dir = Path(recipe.output_dir).expanduser()

    typer.echo(f"Materializing staging directory in {out_dir / '_drive-staging'} …")
    materialize_staging(out_dir)

    staging_path = out_dir / "_drive-staging"
    cmd = [
        "rclone",
        "sync",
        str(staging_path) + "/",
        remote + "/",
        # Convert local _index.csv → native Google Sheet on upload.
        "--drive-import-formats",
        "csv",
        # Required round-trip: tell rclone to treat the remote Sheet as CSV
        # when reconciling. Without this, subsequent syncs fail with
        # "can't convert .csv to a document with a different export filetype (.xlsx)".
        "--drive-export-formats",
        "csv",
        "--exclude",
        "assets/**",
    ]
    if dry_run:
        cmd.append("--dry-run")

    typer.echo(f"Running: {' '.join(cmd)}")
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    except FileNotFoundError as exc:
        typer.echo("Install rclone: brew install rclone", err=True)
        raise typer.Exit(code=1) from exc

    if result.returncode != 0:
        typer.echo(result.stderr, err=True)
        raise typer.Exit(code=result.returncode)

    # Count files synced (rclone exits 0 on dry-run too)
    file_count = (
        sum(1 for f in staging_path.iterdir() if f.is_file()) if staging_path.exists() else 0
    )
    label = "(dry-run) would sync" if dry_run else "Synced"
    typer.echo(f"{label} {file_count} files to {remote}/")


@app.command()
def serve(
    host: str = typer.Option("127.0.0.1", "--host", help="Bind host"),
    port: int = typer.Option(8080, "--port", help="Bind port"),
) -> None:
    """Start the local web UI at http://localhost:8080."""
    try:
        import uvicorn
    except ImportError as e:
        typer.echo(
            "error: uvicorn not installed. Run: pip install 'uvicorn[standard]'",
            err=True,
        )
        raise typer.Exit(code=1) from e
    typer.echo(f"Starting youtube-notes UI at http://{host}:{port}")
    uvicorn.run("scripts.server:app", host=host, port=port, reload=False)


if __name__ == "__main__":
    app()
