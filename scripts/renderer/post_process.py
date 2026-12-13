"""Deterministic HTML post-processing: timestamps, callouts, section structure."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

import mistune
from mistune.util import escape

from scripts.sources import VideoRef


@dataclass(frozen=True)
class SectionMeta:
    slug: str
    name: str
    kind: str  # "Concept", "Workflow", "More", or "" for metadata sections
    number: int


def _slugify(heading_html: str) -> str:
    """Slug for an H2, from its rendered (HTML-escaped) text. Single source of truth."""
    return re.sub(r"[^a-z0-9]+", "-", heading_html.lower()).strip("-")


def stage_slug(n: int, name: str) -> str:
    """The section id the renderer gives `## Workflow · Stage N: Name` (name is raw text)."""
    return _slugify(escape(f"Workflow · Stage {n}: {name}"))


def make_renderer() -> mistune.HTMLRenderer:
    """Return a CustomRenderer that gives H2s stable slug IDs."""

    class _Renderer(mistune.HTMLRenderer):
        def heading(self, text: str, level: int, **attrs: Any) -> str:
            if level == 2:
                slug = _slugify(text)
                return f'<h2 id="{slug}">{text}</h2>\n'
            return super().heading(text, level, **attrs)

        def link(self, text: str, url: str, title: str | None = None) -> str:
            # Notes text comes from a transcript via the LLM: only web links survive.
            if not re.match(r"https?://", url or "", re.IGNORECASE):
                return text
            title_attr = f' title="{escape(title)}"' if title else ""
            return f'<a href="{escape(url)}" target="_blank"{title_attr}>{text}</a>'

    return _Renderer()


def post_process(html: str, video: VideoRef) -> tuple[str, list[SectionMeta]]:
    """Apply all post-processing passes to mistune-rendered HTML.

    Returns (processed_html, section_titles) where section_titles is ordered
    list of SectionMeta for TOC building.
    """
    html = _wrap_timestamps(html, video)
    html = _unescape_br(html)
    html = _mark_steps_tables(html)
    html = _wrap_callouts(html)
    html = _wrap_mermaid(html)
    html, section_titles = _wrap_sections(html)
    return html, section_titles


# ---------------------------------------------------------------------------
# Pass 1 — timestamps
# ---------------------------------------------------------------------------


_TS_RE = re.compile(r"\[(\d+):(\d{1,2})(?:[–\-]\d+:\d{1,2})?\]")


def _fmt_time(minutes: int, seconds: int) -> str:
    """M:SS, or H:MM:SS once minutes pass 59 (the notes write long videos as 68:12)."""
    if minutes >= 60:
        return f"{minutes // 60}:{minutes % 60:02d}:{seconds:02d}"
    return f"{minutes}:{seconds:02d}"


def _wrap_timestamps(html: str, video: VideoRef) -> str:
    """Turn [mm:ss] / [mm:ss–mm:ss] into a ▶ link to the start time (YouTube only).

    The time sits in a .ts-label span: hidden on screen (shown in the title/aria-label),
    visible in print. Other sources keep the text but lose the range end.
    """
    if video.source_kind != "youtube":
        return _TS_RE.sub(lambda m: f"[{m.group(1)}:{int(m.group(2)):02d}]", html)

    def ts_to_link(match: re.Match) -> str:
        mm, ss = int(match.group(1)), int(match.group(2))
        label = _fmt_time(mm, ss)
        return (
            f'<a class="ts" target="_blank" title="Watch from {label}" '
            f'aria-label="Watch from {label}" '
            f'href="https://www.youtube.com/watch?v={video.video_id}&t={mm * 60 + ss}s">'
            f'▶<span class="ts-label">{label}</span></a>'
        )

    return _TS_RE.sub(ts_to_link, html)


def _unescape_br(html: str) -> str:
    """Cells carry line breaks as literal <br>; markdown escapes them, so restore only that tag."""
    return re.sub(r"&lt;br\s*/?&gt;", "<br>", html)


def _mark_steps_tables(html: str) -> str:
    """Tables whose first header is "#" are step tables: give them class="steps"."""
    return re.sub(r"<table>(\s*<thead>\s*<tr>\s*<th[^>]*>#</th>)", r'<table class="steps">\1', html)


# ---------------------------------------------------------------------------
# Pass 2 — blockquote callouts
# ---------------------------------------------------------------------------


def _wrap_callouts(html: str) -> str:
    def callout_replacer(match: re.Match) -> str:
        inner = match.group(1).strip()
        inner_clean = re.sub(r"^<p>(.*)</p>$", r"\1", inner, flags=re.DOTALL).strip()

        if inner_clean.startswith("Why it matters:"):
            body = inner_clean[len("Why it matters:") :].strip()
            return (
                f'<div class="callout callout-why">'
                f'<span class="callout-label">Why it matters</span>'
                f"<p>{body}</p></div>"
            )
        if inner_clean.startswith("Lucid AI brief:"):
            body = inner_clean[len("Lucid AI brief:") :].strip()
            return (
                f'<div class="callout callout-lucid">'
                f'<span class="callout-label">📐 Diagram brief — paste into Lucid AI</span>'
                f"<p>{body}</p></div>"
            )
        # Legacy marker — kept for backward compat with old probe outputs
        if inner_clean.startswith("🎯 Bottom line:"):
            body = inner_clean[len("🎯 Bottom line:") :].strip()
            return (
                f'<div class="callout callout-key">'
                f'<span class="callout-label">🎯 Bottom line</span>'
                f"<p>{body}</p></div>"
            )
        return f"<blockquote>{inner}</blockquote>"

    return re.sub(
        r"<blockquote>\s*(.*?)\s*</blockquote>",
        callout_replacer,
        html,
        flags=re.DOTALL,
    )


# ---------------------------------------------------------------------------
# Pass 3 — mermaid blocks
# ---------------------------------------------------------------------------


def _wrap_mermaid(html: str) -> str:
    return re.sub(
        r'<pre><code class="language-mermaid">(.*?)</code></pre>',
        r'<pre class="mermaid">\1</pre>',
        html,
        flags=re.DOTALL,
    )


# ---------------------------------------------------------------------------
# Pass 4 — section structure
# ---------------------------------------------------------------------------


def _make_chip(name: str, kind: str, idx: int) -> str:
    words = [w for w in re.split(r"\s+", name) if w and w[0].isalnum()]
    if not words:
        return ""
    abbr = (words[0][0] + words[1][0]).upper() if len(words) > 1 else words[0][:2].upper()
    if kind == "Concept":
        color_idx = idx % 5
    elif kind == "Workflow":
        color_idx = 3  # gold
    elif kind == "More":
        color_idx = 2  # sage, quiet: secondary material
    else:
        color_idx = 1  # blue for metadata sections
    return f'<span class="concept-chip concept-chip-{color_idx}">{abbr}</span>'


def _wrap_sections(html: str) -> tuple[str, list[SectionMeta]]:
    h2_counter = [0]
    section_titles: list[SectionMeta] = []
    concept_counter = [0]

    def label_h2(match: re.Match) -> str:
        h2_counter[0] += 1
        n = h2_counter[0]
        full_text = match.group(2)
        slug = match.group(1)

        if " · " in full_text:
            kind, name = full_text.split(" · ", 1)
            section_titles.append(SectionMeta(slug=slug, name=name, kind=kind, number=n))
            if kind == "Concept":
                chip_idx = concept_counter[0]
                concept_counter[0] += 1
            else:
                chip_idx = n - 1
            chip_html = _make_chip(name, kind, chip_idx)
            return (
                f'<section class="block block-{kind.lower()}" id="{slug}">\n'
                f'<header class="concept-header">{chip_html}'
                f'<div class="concept-titles">'
                f'<h2><span class="eyebrow">{kind} · {n:02d}</span>{name}</h2>'
                f"</div></header>"
            )
        else:
            section_titles.append(SectionMeta(slug=slug, name=full_text, kind="", number=n))
            chip_html = _make_chip(full_text, "", n - 1)
            return (
                f'<section class="block" id="{slug}">\n'
                f'<header class="concept-header">{chip_html}'
                f'<div class="concept-titles">'
                f'<h2><span class="eyebrow">Section · {n:02d}</span>{full_text}</h2>'
                f"</div></header>"
            )

    html = re.sub(r'<h2 id="([^"]+)">([^<]+)</h2>', label_h2, html)

    # Absorb standalone italic paragraph immediately after header → concept-subtitle
    def absorb_subtitle(match: re.Match) -> str:
        before = match.group(1)
        em_text = match.group(2)
        new_before = before.replace(
            "</h2></div></header>",
            f'</h2><p class="concept-subtitle">{em_text}</p></div></header>',
        )
        return new_before

    html = re.sub(
        # (?:(?!</header>).)*? keeps the match inside ONE header, so a section with no
        # subtitle of its own never borrows the next section's.
        r'(<section class="block[^"]*"[^>]*>\s*<header class="concept-header">(?:(?!</header>).)*?</h2></div></header>)\s*<p><em>(.*?)</em></p>',
        absorb_subtitle,
        html,
        flags=re.DOTALL,
    )

    # Next regular <p> after header → concept-intro class
    html = re.sub(
        r"(</header>)\s*<p>(?!<em>)([^<].*?)</p>",
        lambda m: f'{m.group(1)}\n<p class="concept-intro">{m.group(2)}</p>',
        html,
        flags=re.DOTALL,
    )

    # Close each <section> before the next opens, and at end
    html = re.sub(r'(<section class="block[^"]*"[^>]*>)', r"</section>\n\1", html)
    html = re.sub(r"^\s*</section>\s*", "", html)
    if section_titles:
        html = html.rstrip() + "\n</section>"

    html = _fold_more(html)
    return html, section_titles


def _fold_more(html: str) -> str:
    """Collapse everything after a More section's header into <details class="more">."""

    def fold(m: re.Match) -> str:
        head, name, body = m.group(1), m.group(2), m.group(3)
        if not body.strip():
            return m.group(0)
        summary = f"Show more {name[:1].lower()}{name[1:]}"
        return f'{head}\n<details class="more"><summary>{summary}</summary>{body}</details>\n</section>'

    return re.sub(
        r'(<section class="block block-more"[^>]*>\s*<header class="concept-header">'
        r"(?:(?!</header>).)*?</span>([^<]*)</h2>.*?</header>)"
        r"(.*?)</section>",
        fold,
        html,
        flags=re.DOTALL,
    )


# ---------------------------------------------------------------------------
# Hero lede and stage strip
# ---------------------------------------------------------------------------


def extract_lede(html: str) -> tuple[str, str]:
    """Remove the first "In short" blockquote; return (html_without_it, its_inner_html)."""
    pattern = re.compile(r"<blockquote>\s*(.*?)\s*</blockquote>\s*", re.DOTALL)
    for m in pattern.finditer(html):
        inner = re.sub(r"^<p>(.*)</p>$", r"\1", m.group(1), flags=re.DOTALL).strip()
        if re.sub(r"<[^>]+>", "", inner).lstrip().startswith("In short"):
            return html[: m.start()] + html[m.end() :], inner
    return html, ""


def build_stage_strip(section_titles: list[SectionMeta], *, diagram: bool = True) -> str:
    """Sticky nav of one chip per Workflow stage, plus a Diagram button (diagram=True).

    Empty when there are no Workflow sections. Chips carry data-s=<section id> for the
    scrollspy in the page template.
    """
    chips = []
    for meta in section_titles:
        if meta.kind != "Workflow":
            continue
        m = re.match(r"Stage (\d+): (.*)", meta.name)
        num, name = (m.group(1), m.group(2)) if m else (str(meta.number), meta.name)
        chips.append(f'<a href="#{meta.slug}" data-s="{meta.slug}"><b>{num}</b> {name}</a>')
    if not chips:
        return ""
    button = (
        '<button type="button" onclick="pfOpen(\'window\')">Diagram &#8599;</button>'
        if diagram
        else ""
    )
    return (
        '<nav class="stage-strip" aria-label="Stages"><span class="ss-label">Stages</span>'
        + "".join(chips)
        + button
        + "</nav>"
    )
