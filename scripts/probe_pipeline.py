#!/usr/bin/env python3
"""
YouTube notes pipeline — deterministic renderer + single LLM call.

Replaces the agent-driven approach with a Python script where:
  - The LLM produces structured markdown with explicit format markers
  - mistune converts markdown -> HTML
  - Regex post-processors handle timestamps, callouts, tags
  - A baked-in editorial template wraps the body (Fraunces, Inter Tight, warm cream)

Visual style derived from:
  ~/Downloads/second-brain-talk-v3 (1).html
  ~/Downloads/Aleena_Weekend_Study_Plan.html
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import httpx
import mistune

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scripts.models import resolve_model  # noqa: E402

# --------------------------------------------------------------------------
# Config
# --------------------------------------------------------------------------

VIDEO_ID = os.environ.get("YT_NOTES_PROBE_VIDEO_ID", "AbCdEfGh123")
PROJECT_DIR = Path(__file__).resolve().parent.parent
PROBE_DIR = PROJECT_DIR / "probe-outputs" / VIDEO_ID
TRANSCRIPT_PATH = PROBE_DIR / "transcript.raw.json"
OUTPUT_PATH = PROBE_DIR / "variant-b-v4.html"
FUELIX_URL = "https://api.fuelix.ai/v1/chat/completions"
MODEL = resolve_model("haiku")
MAX_OUTPUT_TOKENS = 8000


def load_fuelix_key() -> str:
    key = os.environ.get("FUELIX_API_KEY")
    if key:
        return key
    proc = subprocess.run(
        [
            "security",
            "find-generic-password",
            "-s",
            "fuelix-api-key",
            "-a",
            os.environ["USER"],
            "-w",
        ],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        sys.exit("FAIL: could not load Fuel iX key from Keychain")
    return proc.stdout.strip()


def load_metadata():
    proc = subprocess.run(
        [
            "yt-dlp",
            "--dump-json",
            "--no-warnings",
            "--skip-download",
            f"https://www.youtube.com/watch?v={VIDEO_ID}",
        ],
        capture_output=True,
        text=True,
    )
    return json.loads(proc.stdout)


def load_transcript():
    with open(TRANSCRIPT_PATH) as f:
        return json.load(f)


def format_timestamp_label(seconds: float) -> str:
    """Format seconds as [mm:ss] — bug-free conversion."""
    s = int(seconds)
    return f"[{s // 60}:{s % 60:02d}]"


def render_transcript_for_prompt(segments):
    """Compact transcript text with inline [mm:ss] markers."""
    lines = []
    for seg in segments:
        ts = format_timestamp_label(seg["start"])
        lines.append(f"{ts} {seg['text'].strip()}")
    return "\n".join(lines)


# --------------------------------------------------------------------------
# Prompt construction
# --------------------------------------------------------------------------

SYSTEM_PROMPT = """You are an expert at synthesizing video transcripts into structured, scannable research notes.

Your task is to produce DETAILED NOTES from a YouTube transcript. The notes will be rendered into an editorial-quality HTML document, so structure matters.

CORE RULES:
1. DO NOT mirror the video's chapter structure. Organize by 5-7 LOGICAL CONCEPT GROUPINGS that the content naturally divides into.
2. DO NOT emit notes about "introduction" or "outro" or "conclusion" — those are filler.
3. Every bullet point MUST end with at least one [mm:ss] timestamp referring to where in the video the claim was made. Use the timestamps shown in the transcript.
4. Use bullets and tables as the primary content shape. Prose only in: (a) the TL;DR, (b) per-section "Why it matters" lines.
5. Preserve specific numbers, named individuals, methodology names, ticker symbols VERBATIM.
6. If the speaker described a multi-step process, extract it as a Workflow section (separate from concepts).

EXPLICIT MARKDOWN FORMAT (you must follow these markers exactly — they drive HTML rendering):

```
## TLDR

2-3 sentence prose overview. Captures what the video teaches and why it matters.

## Concept · Concept Name

*One-line italic subtitle — the essence of this concept (8-15 words, like a magazine deck).*

A 2-3 sentence intro paragraph in flowing prose. This sets up what the concept covers and why it matters BEFORE the detailed bullets. Treat this as the "lede" — give readers context so the bullets land with meaning.

- Detail-rich claim with specific terminology [mm:ss]
- **Named entity** — short description with em-dash separator [mm:ss]
- Claim referencing `technical_term` or *emphasized concept* [mm:ss]
- 3-6 bullets total per concept
- USE BOLD-LEAD FORMAT (`**Name** — description`) when listing named items (people, phases, methods, tools, signals)
- USE INLINE CODE backticks for technical terms, method names, code references
- USE *italics* for emphasis or jargon being introduced
- Preserve specific numbers, named individuals, ticker symbols VERBATIM

> Why it matters: <1-2 sentences tying claims to practical use>

[Optional: A markdown table comparing entities, OR a fenced ```mermaid block for a flow]

## Concept · Next Concept Name
(... 4-6 more concept sections — TOTAL of 5-7 concepts. Each follows the same Title/Subtitle/Intro/Bullets/Why pattern.)

## Workflow · Workflow Name

*One-line italic subtitle describing what this workflow accomplishes.*

A 1-2 sentence intro paragraph explaining the context for this procedure.

1. Step description [mm:ss]
2. Step description [mm:ss]
3. Step description [mm:ss]

```mermaid
graph TD
    A[Step] --> B[Step]
    B --> C{Decision}
    C -->|yes| D[Path A]
    C -->|no| E[Path B]
```

> Lucid AI brief: Create a flowchart showing: <natural-language description ready to paste into Lucid AI>.

## Key Takeaways

- The most important point [mm:ss]
- Another important point [mm:ss]
- 3-6 bullets total

## References Mentioned

- **Name** — what it is — why the speaker cited it
- **Name** — what it is — why the speaker cited it

## Additional Links

| Resource | URL |
|---|---|
| Resource label | https://example.com/full-url |
| Resource label | https://example.com/full-url |

(Extract ONLY external resource URLs from the video description — courses, websites, books, related videos, code repos. SKIP social media handles, subscribe prompts, sponsor codes, contact emails, disclaimers. Use author's link text as the Resource label. Show the bare URL in the URL column. Omit the section entirely if zero relevant links survive.)

## Open Questions

- Question the speaker did not fully resolve
- Another follow-up area

(Skip this section entirely if no genuine open questions exist.)
```

CRITICAL FORMAT POINTS:
- Section markers use `## Concept · Name` / `## Workflow · Name` (note the bullet-separator) — these drive special rendering
- Right after each Concept/Workflow heading: a STANDALONE `*italic subtitle line*` (one short sentence wrapped in single asterisks, on its own line) — this becomes the visual deck/subtitle
- After the subtitle: a 2-3 sentence prose paragraph — this becomes the section's "lede" intro
- Then bullets/steps
- Blockquotes starting with `Why it matters:` get a special callout treatment
- Blockquotes starting with `Lucid AI brief:` get a different callout treatment
- Markdown tables MUST use pipe syntax — they render as HTML tables
- Do NOT add `🎯 Bottom line:` callouts anymore (the italic subtitle replaces that role)

TIMESTAMP RULES (critical — these get post-processed into clickable YouTube links):
- Every bullet ends with at least one timestamp in `[mm:ss]` or `[mm:ss–mm:ss]` format (range uses en-dash)
- Use timestamps drawn from the transcript shown below
- The first timestamp in a bullet anchors the click-to-source link

CRITICAL OUTPUT INSTRUCTION:
- Output the markdown DIRECTLY in your response — do NOT wrap your entire response in ```markdown fences or triple-backtick code blocks. Just start with `## TLDR` and go.
- DO use ```mermaid fenced blocks for mermaid diagrams (those need fences). Just don't wrap the whole document.
"""


def build_user_prompt(meta, transcript_text, description):
    return f"""Source URL: https://www.youtube.com/watch?v={VIDEO_ID}
Title: {meta["title"]}
Channel: {meta["channel"]} ({meta.get("uploader_id", "unknown")})
Published: {meta.get("upload_date", "unknown")}
Duration: {round(meta["duration"] / 60, 1)} minutes

Transcript (with inline [mm:ss] timestamps you should reuse):
---
{transcript_text}
---

Video description (extract Additional Links from here):
---
{description}
---

Produce the detailed notes following the EXACT markdown format described in the system prompt. Identify 5-7 LOGICAL concept groupings (NOT chapters). Each bullet ends with a real [mm:ss] from the transcript. Filter description links aggressively. No filler intro/outro sections."""


def call_fuelix(api_key: str, system: str, user: str):
    resp = httpx.post(
        FUELIX_URL,
        headers={"Authorization": f"Bearer {api_key}"},
        json={
            "model": MODEL,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "max_tokens": MAX_OUTPUT_TOKENS,
            "temperature": 0.3,
        },
        timeout=180.0,
    )
    resp.raise_for_status()
    data = resp.json()
    return data["choices"][0]["message"]["content"], data.get("usage", {})


# --------------------------------------------------------------------------
# Rendering — markdown -> HTML with post-processing
# --------------------------------------------------------------------------


class CustomRenderer(mistune.HTMLRenderer):
    """Adds class hooks for headings and lists."""

    def heading(self, text, level, **attrs):
        # H2 sections get a slug id + section number eyebrow handled in post-process
        if level == 2:
            slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
            return f'<h2 id="{slug}">{text}</h2>\n'
        return super().heading(text, level, **attrs)


def post_process_html(html: str) -> str:
    """Wrap [mm:ss] in YouTube links; convert special blockquotes to callouts."""

    # 1. Wrap [mm:ss] or [mm:ss–mm:ss] timestamps in clickable YouTube anchor tags
    # (link uses the START of the range; en-dash and hyphen both accepted)
    def ts_to_link(match):
        mm = int(match.group(1))
        ss = int(match.group(2))
        total_seconds = mm * 60 + ss
        label = match.group(0)  # preserve original label (range or single)
        return (
            f'<a class="ts" target="_blank" '
            f'href="https://www.youtube.com/watch?v={VIDEO_ID}&t={total_seconds}s">'
            f"{label}</a>"
        )

    # Match [m:ss] OR [m:ss–m:ss] / [m:ss-m:ss] — capture first mm:ss for the anchor
    html = re.sub(
        r"\[(\d+):(\d{1,2})(?:[–\-]\d+:\d{1,2})?\]",
        ts_to_link,
        html,
    )

    # 2. Convert blockquote callouts based on content marker
    def callout_replacer(match):
        inner = match.group(1).strip()
        # Strip surrounding <p>...</p> wrapping
        inner_clean = re.sub(r"^<p>(.*)</p>$", r"\1", inner, flags=re.DOTALL).strip()

        if inner_clean.startswith("🎯 Bottom line:"):
            body = inner_clean[len("🎯 Bottom line:") :].strip()
            return (
                f'<div class="callout callout-key">'
                f'<span class="callout-label">🎯 Bottom line</span>'
                f"<p>{body}</p></div>"
            )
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
        # Generic blockquote
        return f"<blockquote>{inner}</blockquote>"

    html = re.sub(
        r"<blockquote>\s*(.*?)\s*</blockquote>",
        callout_replacer,
        html,
        flags=re.DOTALL,
    )

    # 3. Wrap mermaid blocks for client-side rendering
    html = re.sub(
        r'<pre><code class="language-mermaid">(.*?)</code></pre>',
        r'<pre class="mermaid">\1</pre>',
        html,
        flags=re.DOTALL,
    )

    # 4. Add eyebrow labels to H2s and number them; inject chip + open <section>
    h2_counter = [0]
    section_titles = []
    concept_counter = [0]  # for chip color cycling — only counts Concepts

    def make_chip(name: str, kind: str, idx: int) -> str:
        """Build a colored chip with 1-2 letter abbreviation."""
        # First letters of first 1-2 words
        words = [w for w in re.split(r"\s+", name) if w and w[0].isalnum()]
        if not words:
            return ""
        abbr = words[0][:2].upper() if len(words) == 1 else (words[0][0] + words[1][0]).upper()
        # Use kind-based color for non-concepts; cycle for concepts
        if kind == "Concept":
            color_idx = idx % 5
        elif kind == "Workflow":
            color_idx = 3  # gold
        else:
            color_idx = 1  # blue for metadata sections
        return f'<span class="concept-chip concept-chip-{color_idx}">{abbr}</span>'

    def label_h2(match):
        h2_counter[0] += 1
        n = h2_counter[0]
        full_text = match.group(2)
        slug = match.group(1)

        if " · " in full_text:
            kind, name = full_text.split(" · ", 1)
            section_titles.append((slug, name, kind, n))
            if kind == "Concept":
                chip_idx = concept_counter[0]
                concept_counter[0] += 1
            else:
                chip_idx = n - 1
            chip_html = make_chip(name, kind, chip_idx)
            return (
                f'<section class="block block-{kind.lower()}" id="{slug}">\n'
                f'<header class="concept-header">{chip_html}'
                f'<div class="concept-titles">'
                f'<h2><span class="eyebrow">{kind} · {n:02d}</span>{name}</h2>'
                f"</div></header>"
            )
        else:
            section_titles.append((slug, full_text, "", n))
            chip_html = make_chip(full_text, "", n - 1)
            return (
                f'<section class="block" id="{slug}">\n'
                f'<header class="concept-header">{chip_html}'
                f'<div class="concept-titles">'
                f'<h2><span class="eyebrow">Section · {n:02d}</span>{full_text}</h2>'
                f"</div></header>"
            )

    html = re.sub(r'<h2 id="([^"]+)">([^<]+)</h2>', label_h2, html)

    # 4b. Detect standalone italic paragraph immediately after concept-header
    #     -> wrap as concept-subtitle and move inside concept-titles div
    def absorb_subtitle(match):
        before = match.group(1)  # ...concept-titles">...</div></header>
        em_text = match.group(2)  # the italic content
        # Inject subtitle inside concept-titles div (before its closing </div>)
        new_before = before.replace(
            "</h2></div></header>",
            f'</h2><p class="concept-subtitle">{em_text}</p></div></header>',
        )
        return new_before

    html = re.sub(
        r'(<section class="block[^"]*"[^>]*>\s*<header class="concept-header">.*?</h2></div></header>)\s*<p><em>(.*?)</em></p>',
        absorb_subtitle,
        html,
        flags=re.DOTALL,
    )

    # 4c. The next regular <p>...</p> after the header is the lede/intro paragraph
    html = re.sub(
        r"(</header>)\s*<p>(?!<em>)([^<].*?)</p>",
        lambda m: f'{m.group(1)}\n<p class="concept-intro">{m.group(2)}</p>',
        html,
        count=0,  # all matches
        flags=re.DOTALL,
    )

    # 4d. Close each <section> before the next one opens, and at end
    html = re.sub(
        r'(<section class="block[^"]*"[^>]*>)',
        r"</section>\n\1",
        html,
    )
    html = re.sub(r"^\s*</section>\s*", "", html)
    if section_titles:
        html = html.rstrip() + "\n</section>"

    return html, section_titles


# --------------------------------------------------------------------------
# HTML template — editorial style from references
# --------------------------------------------------------------------------

HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{title} — Notes</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Fraunces:ital,opsz,wght@0,9..144,400;0,9..144,500;0,9..144,600;0,9..144,700;1,9..144,400&family=Lora:ital,wght@0,400;0,500;0,600;1,400&family=Inter+Tight:wght@500;600;700&family=JetBrains+Mono:wght@400;500&display=swap" rel="stylesheet">
<style>
:root {{
  --bg: #FBF8F4;
  --bg-card: #FFFFFF;
  --bg-note: #F4EFE6;
  --bg-cool: #EAEFF5;
  --bg-warn: #F7EDD9;
  --bg-soft: #EDE6DC;
  --ink: #2D2B28;
  --ink-soft: #6B6560;
  --ink-faint: #9C948B;
  --navy: #0F2A40;
  --rule: #E0D6C8;
  --rule-strong: #C9BCA8;
  --accent: #B85C2C;
  --accent-soft: rgba(184, 92, 44, 0.08);
  --sage: #5A8F6B;
  --sage-soft: rgba(90, 143, 107, 0.10);
  --gold: #B58A2A;
  --gold-soft: rgba(181, 138, 42, 0.10);
  --blue: #4A7FA5;
  --blue-soft: rgba(74, 127, 165, 0.10);
  --rust: #A8453A;
  --shadow: 0 1px 0 rgba(26,35,50,.04), 0 8px 24px -12px rgba(26,35,50,.08);
}}
* {{ box-sizing: border-box; margin: 0; padding: 0; }}
html {{ scroll-behavior: smooth; scroll-padding-top: 24px; }}
body {{
  background: var(--bg);
  color: var(--ink);
  font-family: 'Lora', Georgia, serif;
  font-size: 16.5px;
  line-height: 1.72;
  -webkit-font-smoothing: antialiased;
}}
body::before {{
  content: '';
  position: fixed; inset: 0;
  pointer-events: none; z-index: 0; opacity: .25;
  background-image: url("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='200' height='200'><filter id='n'><feTurbulence type='fractalNoise' baseFrequency='0.85' numOctaves='2' stitchTiles='stitch'/><feColorMatrix values='0 0 0 0 0.85  0 0 0 0 0.80  0 0 0 0 0.70  0 0 0 0.06 0'/></filter><rect width='100%25' height='100%25' filter='url(%23n)'/></svg>");
}}

/* Layout */
.layout {{
  position: relative; z-index: 1;
  display: flex;
  max-width: 1240px;
  margin: 0 auto;
  gap: 48px;
}}
.toc {{
  position: sticky; top: 0;
  align-self: flex-start;
  width: 240px; flex-shrink: 0;
  height: 100vh; overflow-y: auto;
  padding: 48px 0 48px 32px;
  font-family: 'Inter Tight', sans-serif;
  font-size: 13px;
}}
.toc-title {{
  font-size: 10.5px;
  font-weight: 700;
  letter-spacing: 0.22em;
  text-transform: uppercase;
  color: var(--ink-faint);
  margin-bottom: 16px;
}}
.toc a {{
  display: block;
  padding: 6px 0 6px 12px;
  color: var(--ink-soft);
  text-decoration: none;
  border-left: 2px solid transparent;
  transition: all .15s;
  font-size: 13.5px;
  line-height: 1.4;
}}
.toc a:hover {{ color: var(--accent); border-left-color: var(--accent-soft); }}
.toc a.active {{ color: var(--accent); border-left-color: var(--accent); font-weight: 600; }}
.toc a .toc-num {{
  font-family: 'JetBrains Mono', monospace;
  font-size: 10.5px;
  color: var(--ink-faint);
  margin-right: 8px;
}}
.toc-toggle {{
  display: none;
  position: fixed; top: 16px; left: 16px; z-index: 10;
  background: var(--bg-card); border: 1px solid var(--rule);
  padding: 8px 12px; border-radius: 4px;
  font-family: 'Inter Tight', sans-serif; font-size: 13px; cursor: pointer;
}}

.wrap {{
  flex: 1; min-width: 0;
  max-width: 820px;
  padding: 60px 36px 120px;
}}

/* Hero */
header.hero {{ margin-bottom: 56px; }}
.eyebrow-hero {{
  font-family: 'Inter Tight', sans-serif;
  text-transform: uppercase;
  letter-spacing: 0.22em;
  font-size: 11.5px;
  color: var(--accent);
  font-weight: 600;
  margin-bottom: 24px;
}}
h1.title {{
  font-family: 'Fraunces', serif;
  font-weight: 500;
  font-variation-settings: "opsz" 96;
  font-size: clamp(36px, 5vw, 56px);
  line-height: 1.04;
  letter-spacing: -0.02em;
  color: var(--navy);
  margin-bottom: 20px;
}}
.subtitle {{
  font-style: italic;
  font-size: 21px;
  color: var(--ink-soft);
  margin-bottom: 16px;
  line-height: 1.5;
  max-width: 700px;
}}
.meta-line {{
  font-family: 'Inter Tight', sans-serif;
  font-size: 12.5px;
  text-transform: uppercase;
  letter-spacing: 0.14em;
  color: var(--ink-faint);
  margin-top: 28px; padding-top: 24px;
  border-top: 1px solid var(--rule);
  display: flex; flex-wrap: wrap; gap: 28px; align-items: center;
}}
.meta-line strong {{ color: var(--ink); font-weight: 600; }}
.meta-line a.watch-btn {{
  margin-left: auto;
  background: var(--accent);
  color: white;
  padding: 8px 16px; border-radius: 4px;
  font-weight: 600; letter-spacing: 0.08em;
  text-decoration: none;
  transition: background .15s;
}}
.meta-line a.watch-btn:hover {{ background: #A04E26; }}

/* Sections / Blocks — FLAT, no card border. Cards appear inside where applicable. */
section.block {{
  margin-top: 56px;
  scroll-margin-top: 28px;
}}
section.block:first-of-type {{ margin-top: 0; }}

/* Workflow IS a card (discrete procedural unit) */
section.block-workflow {{
  background: var(--bg-card);
  border: 1px solid var(--rule-strong);
  border-radius: 10px;
  padding: 26px 30px;
  box-shadow: 0 2px 4px rgba(26,35,50,.04), 0 10px 24px -14px rgba(26,35,50,.10);
}}

/* Concept/Workflow header: chip + (eyebrow + title + subtitle) — with side accent */
.concept-header {{
  display: flex;
  align-items: flex-start;
  gap: 20px;
  margin-bottom: 16px;
  padding-bottom: 16px;
  padding-left: 8px;
  border-bottom: 1px solid var(--rule);
  position: relative;
}}
.concept-header::before {{
  content: '';
  position: absolute;
  left: -16px; top: 8px;
  width: 4px; height: 48px;
  background: var(--accent);
  border-radius: 2px;
}}
section.block-tldr .concept-header::before {{ background: var(--blue); }}
section.block-workflow .concept-header::before {{ background: var(--gold); }}
section.block-key .concept-header::before {{ background: var(--sage); }}
/* Workflow already has its own card padding; pull accent bar inside */
section.block-workflow .concept-header::before {{ left: -22px; }}

.concept-chip {{
  flex-shrink: 0;
  width: 52px; height: 52px;
  border-radius: 50%;
  display: inline-flex; align-items: center; justify-content: center;
  font-family: 'Inter Tight', sans-serif;
  font-size: 16px; font-weight: 700;
  letter-spacing: 0.04em;
  margin-top: 16px;
}}
.concept-chip-0 {{ background: var(--accent-soft); color: var(--accent); }}
.concept-chip-1 {{ background: var(--blue-soft); color: var(--blue); }}
.concept-chip-2 {{ background: var(--sage-soft); color: var(--sage); }}
.concept-chip-3 {{ background: var(--gold-soft); color: var(--gold); }}
.concept-chip-4 {{ background: rgba(168, 69, 58, 0.10); color: var(--rust); }}

.concept-titles {{ flex: 1; min-width: 0; }}

section.block h2 {{
  font-family: 'Fraunces', serif;
  font-weight: 500;
  font-size: 30px;
  line-height: 1.15;
  color: var(--navy);
  letter-spacing: -0.015em;
  margin: 0 0 6px;
}}
section.block h2 .eyebrow {{
  display: block;
  font-family: 'Inter Tight', sans-serif;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.20em;
  text-transform: uppercase;
  color: var(--accent);
  margin-bottom: 8px;
}}
section.block-tldr h2 .eyebrow {{ color: var(--blue); }}
section.block-workflow h2 .eyebrow {{ color: var(--gold); }}
section.block-key h2 .eyebrow {{ color: var(--sage); }}

/* Italic subtitle (the deck/essence line) */
.concept-subtitle {{
  font-family: 'Fraunces', serif;
  font-style: italic;
  font-size: 15px;
  color: var(--accent);
  line-height: 1.4;
  margin: 0;
  font-weight: 400;
}}
section.block-tldr .concept-subtitle {{ color: var(--blue); }}
section.block-workflow .concept-subtitle {{ color: var(--gold); }}
section.block-key .concept-subtitle {{ color: var(--sage); }}

/* Intro/lede paragraph */
.concept-intro {{
  font-size: 16px;
  line-height: 1.7;
  color: var(--ink);
  margin: 0 0 20px 0;
}}

/* Body content */
section.block p {{ margin-bottom: 16px; }}
section.block ul, section.block ol {{ margin: 0 0 20px; padding-left: 8px; list-style: none; }}
section.block ul li, section.block ol li {{
  position: relative;
  margin-bottom: 12px;
  padding-left: 22px;
  line-height: 1.65;
}}
section.block ul li::before {{
  content: '•';
  position: absolute;
  left: 4px; top: -1px;
  color: var(--accent);
  font-size: 18px;
  font-weight: 700;
}}
section.block ol {{ counter-reset: step-counter; }}
section.block ol li {{ counter-increment: step-counter; padding-left: 32px; }}
section.block ol li::before {{
  content: counter(step-counter);
  position: absolute;
  left: 0; top: 1px;
  font-family: 'Inter Tight', sans-serif;
  font-weight: 700;
  font-size: 13.5px;
  color: var(--accent);
  background: var(--accent-soft);
  width: 22px; height: 22px;
  border-radius: 50%;
  display: inline-flex; align-items: center; justify-content: center;
  line-height: 1;
}}
section.block strong {{ color: var(--navy); font-weight: 600; }}
section.block li strong:first-child {{ font-family: 'Fraunces', serif; font-weight: 600; }}
section.block em {{ color: var(--ink-soft); font-style: italic; }}

/* Callouts */
.callout {{
  margin: 22px 0;
  padding: 18px 24px;
  border-left: 4px solid var(--accent);
  background: var(--accent-soft);
  border-radius: 0 6px 6px 0;
}}
.callout-label {{
  display: block;
  font-family: 'Inter Tight', sans-serif;
  font-size: 11px;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.18em;
  color: var(--accent);
  margin-bottom: 8px;
}}
.callout p {{ margin: 0; }}
.callout-key {{ border-left-color: var(--accent); background: var(--accent-soft); }}
.callout-key .callout-label {{ color: var(--accent); }}
.callout-why {{
  border-left-color: var(--gold);
  background: var(--gold-soft);
  font-style: italic;
}}
.callout-why .callout-label {{ color: var(--gold); font-style: normal; }}
.callout-lucid {{
  border-left-color: var(--blue);
  background: var(--blue-soft);
  font-family: 'JetBrains Mono', monospace;
  font-size: 13.5px;
  line-height: 1.6;
}}
.callout-lucid .callout-label {{ color: var(--blue); font-family: 'Inter Tight', sans-serif; }}
.callout-lucid p {{ white-space: pre-line; }}

/* Timestamps */
a.ts {{
  font-family: 'JetBrains Mono', monospace;
  font-size: 12px;
  color: var(--blue);
  text-decoration: none;
  background: var(--blue-soft);
  padding: 1px 6px;
  border-radius: 3px;
  border: 1px solid rgba(74, 127, 165, 0.15);
  margin-left: 4px;
  white-space: nowrap;
  transition: all .15s;
}}
a.ts:hover {{ background: var(--blue); color: white; border-color: var(--blue); }}

/* General links */
a {{ color: var(--accent); text-decoration: none; border-bottom: 1px solid rgba(184, 92, 44, 0.25); transition: all .15s; }}
a:hover {{ color: var(--rust); border-bottom-color: var(--rust); }}

/* Tables */
table {{
  width: 100%;
  border-collapse: collapse;
  margin: 22px 0;
  font-family: 'Lora', Georgia, serif;
  font-size: 15px;
  background: var(--bg-card);
  border: 1px solid var(--rule);
}}
th {{
  font-family: 'Inter Tight', sans-serif;
  font-size: 11.5px;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.14em;
  color: var(--ink-soft);
  text-align: left;
  padding: 14px 18px;
  background: var(--bg-soft);
  border-bottom: 2px solid var(--rule-strong);
}}
td {{
  padding: 12px 18px;
  border-bottom: 1px solid var(--rule);
  vertical-align: top;
  line-height: 1.55;
}}
tr:last-child td {{ border-bottom: none; }}
tr:hover td {{ background: var(--accent-soft); }}
td code, td a {{ font-family: 'JetBrains Mono', monospace; font-size: 13px; }}

/* Code / mermaid */
pre {{ background: var(--bg-soft); border: 1px solid var(--rule); padding: 18px; border-radius: 6px; overflow-x: auto; margin: 22px 0; font-family: 'JetBrains Mono', monospace; font-size: 13.5px; line-height: 1.5; }}
pre.mermaid {{ background: var(--bg-card); text-align: center; padding: 28px; }}
code {{ font-family: 'JetBrains Mono', monospace; font-size: 14.5px; background: var(--bg-soft); padding: 1px 6px; border-radius: 3px; color: var(--navy); }}
pre code {{ background: transparent; padding: 0; }}

/* References cards (override list styling) */
section#references-mentioned ul {{ padding-left: 0; list-style: none; display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }}
section#references-mentioned li {{
  background: var(--bg-card);
  border: 1px solid var(--rule);
  border-left: 3px solid var(--accent);
  padding: 16px 20px;
  margin: 0;
  font-size: 15.5px;
  line-height: 1.55;
  border-radius: 0 4px 4px 0;
}}
section#references-mentioned li::marker {{ content: ''; }}
section#references-mentioned strong {{ display: block; color: var(--navy); margin-bottom: 4px; font-family: 'Fraunces', serif; font-weight: 600; font-size: 16.5px; }}

/* Open questions — italic ending */
section#open-questions ul li {{ font-style: italic; color: var(--ink-soft); }}

/* Mobile */
@media (max-width: 900px) {{
  .layout {{ flex-direction: column; }}
  .toc {{ position: fixed; top: 0; left: -260px; width: 240px; height: 100vh; background: var(--bg); border-right: 1px solid var(--rule); padding: 60px 24px 24px; transition: left .25s; z-index: 20; }}
  .toc.open {{ left: 0; box-shadow: var(--shadow); }}
  .toc-toggle {{ display: block; }}
  .wrap {{ padding: 60px 22px 80px; max-width: 100%; }}
  section.block h2 {{ font-size: 26px; }}
  h1.title {{ font-size: 32px; }}
  section#references-mentioned ul {{ grid-template-columns: 1fr; }}
}}

/* Print */
@media print {{
  body::before {{ display: none; }}
  .toc, .toc-toggle, .meta-line a.watch-btn {{ display: none; }}
  .layout {{ display: block; }}
  .wrap {{ max-width: none; padding: 0; }}
  section.block {{ break-inside: avoid; }}
  a {{ color: var(--ink); border-bottom: none; }}
  a.ts {{ background: none; border: none; padding: 0; }}
}}
</style>
</head>
<body>
<button class="toc-toggle" onclick="document.querySelector('.toc').classList.toggle('open')">☰ Contents</button>
<div class="layout">
<nav class="toc" aria-label="Table of contents">
<div class="toc-title">Contents</div>
{toc_html}
</nav>
<main class="wrap">
<header class="hero">
  <div class="eyebrow-hero">Video Notes · {topic_label}</div>
  <h1 class="title">{title}</h1>
  <p class="subtitle">{channel} · {duration_min} min · published {published_date}</p>
  <div class="meta-line">
    <span><strong>{concept_count}</strong> concepts</span>
    <span><strong>{workflow_count}</strong> workflows</span>
    <span><strong>{ts_count}</strong> timestamps</span>
    <a class="watch-btn" target="_blank" href="https://www.youtube.com/watch?v={video_id}">▶ Watch on YouTube</a>
  </div>
</header>
{body_html}
</main>
</div>
<script src="https://cdn.jsdelivr.net/npm/mermaid/dist/mermaid.min.js"></script>
<script>
  mermaid.initialize({{ startOnLoad: true, theme: 'default', themeVariables: {{ primaryColor: '#FBF8F4', primaryTextColor: '#0F2A40', primaryBorderColor: '#B85C2C', lineColor: '#6B6560' }} }});
  // Scrollspy
  const sections = document.querySelectorAll('section.block');
  const tocLinks = document.querySelectorAll('.toc a');
  const observer = new IntersectionObserver(entries => {{
    entries.forEach(entry => {{
      if (entry.isIntersecting) {{
        tocLinks.forEach(a => a.classList.toggle('active', a.getAttribute('href') === '#' + entry.target.id));
      }}
    }});
  }}, {{ rootMargin: '-40% 0px -55% 0px' }});
  sections.forEach(s => observer.observe(s));
</script>
</body>
</html>
"""


def build_toc_html(section_titles):
    items = []
    for slug, name, kind, n in section_titles:
        prefix = (
            f"<span class='toc-num'>{n:02d}</span>" if kind else "<span class='toc-num'>·</span>"
        )
        items.append(f'<a href="#{slug}">{prefix}{name}</a>')
    return "\n".join(items)


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------


def main():
    render_only = "--render-only" in sys.argv
    meta = load_metadata()
    transcript = load_transcript()

    print(f"Video: {meta['title']}")
    print(f"  Duration: {round(meta['duration'] / 60, 1)} min")
    print(f"  Transcript segments: {len(transcript)}")
    print(f"  Description length: {len(meta.get('description', ''))} chars")

    md_path = PROBE_DIR / "v4-raw.md"

    if render_only and md_path.exists():
        print(f"  [render-only] Using cached markdown at {md_path}")
        md_response = md_path.read_text()
        usage = {"prompt_tokens": "cached", "completion_tokens": "cached"}
    else:
        api_key = load_fuelix_key()
        transcript_text = render_transcript_for_prompt(transcript)
        description = (meta.get("description") or "")[:4000]
        user_prompt = build_user_prompt(meta, transcript_text, description)
        print(f"  Calling Fuel iX (model={MODEL}, max_tokens={MAX_OUTPUT_TOKENS}) …")
        md_response, usage = call_fuelix(api_key, SYSTEM_PROMPT, user_prompt)
        print(
            f"  Usage: in={usage.get('prompt_tokens')}, out={usage.get('completion_tokens')}, truncated={usage.get('completion_tokens') == MAX_OUTPUT_TOKENS}"
        )

        # Defensive: strip outer markdown fences if the LLM wrapped the entire response
        md_response = md_response.strip()
        if md_response.startswith("```"):
            first_newline = md_response.find("\n")
            if first_newline != -1:
                md_response = md_response[first_newline + 1 :]
            if md_response.rstrip().endswith("```"):
                md_response = md_response.rstrip()[:-3].rstrip()

        md_path.write_text(md_response)
        print(f"  Raw markdown saved: {md_path}")

    # Render markdown -> HTML via mistune
    markdown = mistune.create_markdown(
        renderer=CustomRenderer(),
        plugins=["table", "strikethrough", "url"],
    )
    body_html = markdown(md_response)

    # Post-process: timestamps, callouts, sections
    body_html, section_titles = post_process_html(body_html)

    # Build TOC
    toc_html = build_toc_html(section_titles)

    # Count concepts / workflows / timestamps for hero meta
    concept_count = sum(1 for s in section_titles if s[2] == "Concept")
    workflow_count = sum(1 for s in section_titles if s[2] == "Workflow")
    ts_count = len(re.findall(r'class="ts"', body_html))

    # Wrap in full template
    final_html = HTML_TEMPLATE.format(
        title=meta["title"],
        topic_label="Finance · Wyckoff Method",
        channel=meta["channel"],
        duration_min=round(meta["duration"] / 60, 1),
        published_date=meta.get("upload_date", "—"),
        concept_count=concept_count,
        workflow_count=workflow_count,
        ts_count=ts_count,
        video_id=VIDEO_ID,
        toc_html=toc_html,
        body_html=body_html,
    )

    OUTPUT_PATH.write_text(final_html)
    print(f"\n✓ Written: {OUTPUT_PATH}")
    print(f"  File size: {len(final_html)} bytes")
    print(f"  Concept sections: {concept_count}")
    print(f"  Workflow sections: {workflow_count}")
    print(f"  Clickable timestamps: {ts_count}")
    print(f"  TOC items: {len(section_titles)}")


if __name__ == "__main__":
    main()
