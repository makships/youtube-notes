"""HTML_TEMPLATE + build_toc_html — editorial Fraunces/Lora layout."""

from __future__ import annotations

from scripts.renderer.post_process import SectionMeta

# CSS uses doubled braces {{ }} to escape Python str.format() placeholders.
# Python placeholders are single-brace: {title}, {body_html}, etc.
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
html {{ scroll-behavior: smooth; scroll-padding-top: 64px; }}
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
  max-width: 1560px;
  margin: 0 auto;
  gap: 40px;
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
  max-width: 1200px;
  padding: 24px 32px 120px 24px;
}}
/* Prose stays readable; tables use the full width */
.wrap section > p, .wrap section > ul, .wrap section > ol {{ max-width: 760px; }}

/* Title block sits above the sidebar + notes, aligned with the notes column */
.page-top {{
  position: relative; z-index: 1;
  max-width: 1560px; margin: 0 auto;
  padding: 60px 36px 0 calc(240px + 40px + 24px);
}}
.page-top header.hero {{ max-width: 760px; margin-bottom: 32px; }}

/* Process-flow diagram: full-width band so the whole flow reads on one screen */
.pf-band {{ position: relative; z-index: 1; max-width: 1600px; margin: 0 auto 32px; padding: 0 24px; }}
.pf-tools {{ display: flex; gap: 10px; justify-content: flex-end; margin-bottom: 8px; font-family: 'Inter Tight', sans-serif; font-size: 13px; }}
.pf-tools button, .pf-tools a {{ background: var(--bg-card); border: 1px solid var(--rule); border-radius: 4px; padding: 6px 12px; color: var(--ink-soft); cursor: pointer; text-decoration: none; font: inherit; }}
.pf-tools button:hover, .pf-tools a:hover {{ color: var(--accent); border-color: var(--accent-soft); }}
.process-flow {{ margin: 0; }}
.process-flow svg {{ display: block; width: 100%; height: auto; border-radius: 10px; }}

/* Sticky stage strip: jump to a workflow stage; the active stage is highlighted */
.stage-strip {{
  position: sticky; top: 0; z-index: 5;
  display: flex; gap: 6px; align-items: center; flex-wrap: wrap;
  max-width: 1560px; margin: 0 auto 24px; padding: 8px 24px;
  background: var(--bg); border-bottom: 1px solid var(--rule);
  font-family: 'Inter Tight', sans-serif; font-size: 13px;
}}
.stage-strip .ss-label {{ color: var(--ink-faint); margin-right: 6px; text-transform: uppercase; letter-spacing: .08em; font-size: 11px; }}
.stage-strip a {{ border: 1px solid var(--rule-strong); border-radius: 999px; padding: 4px 12px; color: inherit; line-height: 1.4; }}
.stage-strip a b {{ color: var(--accent); margin-right: 4px; }}
.stage-strip a.on {{ background: var(--accent); color: #fff; border-color: var(--accent); }}
.stage-strip a.on b {{ color: #fff; }}
.stage-strip button {{ margin-left: auto; border: 1px solid var(--accent); background: none; color: var(--accent); border-radius: 6px; padding: 4px 10px; cursor: pointer; font: inherit; }}
.stage-strip button:hover {{ background: var(--accent-soft); }}
.stage-strip + .layout .toc {{ top: 48px; height: calc(100vh - 48px); }}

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
.lede {{ font-size: 18px; line-height: 1.55; max-width: 720px; margin: 4px 0 18px; color: var(--ink); }}
.lede:empty {{ display: none; }}
.channel-avatar {{ width: 30px; height: 30px; border-radius: 50%; vertical-align: -8px; margin-right: 10px; }}
.lede strong {{ color: var(--navy); font-weight: 600; }}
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

/* Sections / Blocks */
section.block {{
  margin-top: 40px;
  scroll-margin-top: 64px;
}}
section.block:first-of-type {{ margin-top: 0; }}

/* Workflow IS a card */
section.block-workflow {{
  background: var(--bg-card);
  border: 1px solid var(--rule-strong);
  border-radius: 10px;
  padding: 26px 30px;
  box-shadow: 0 2px 4px rgba(26,35,50,.04), 0 10px 24px -14px rgba(26,35,50,.10);
}}

/* Concept/Workflow header: chip + eyebrow + title + subtitle with side accent */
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

/* Italic subtitle (deck/essence line) */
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
  margin-bottom: 2px;
  padding-left: 22px;
  line-height: 1.5;
}}
section.block li > ul, section.block li > ol {{ margin: 2px 0 4px; }}
section.block li p {{ margin: 0; }}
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

/* Timestamps: a small play link; the time shows on hover (title) and in print */
a.ts {{
  display: inline-block;
  font-family: 'JetBrains Mono', monospace;
  font-size: 10px; line-height: 1;
  color: var(--blue);
  text-decoration: none;
  background: var(--blue-soft);
  padding: 3px 6px;
  border-radius: 50%;
  border: 1px solid rgba(74, 127, 165, 0.15);
  white-space: nowrap;
  transition: all .15s;
}}
a.ts:hover {{ background: var(--blue); color: white; border-color: var(--blue); }}
.ts-label {{ display: none; }}
td:last-child:has(a.ts) {{ width: 28px; text-align: center; }}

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
td code {{ white-space: normal; }}
td br + br {{ display: none; }}
/* First column of a regular table is the key term */
table:not(.steps) td:first-child {{ font-weight: 600; color: var(--navy); }}
/* Step tables: # / Action / Where / Detail / play */
table.steps td:nth-child(1) {{ width: 28px; color: var(--ink-faint); }}
table.steps td:nth-child(2) {{ width: 22%; font-weight: 600; }}
table.steps td:nth-child(3) {{ width: 30%; }}

/* More: folded secondary material */
details.more {{ margin: 8px 0 0; }}
details.more > summary {{ cursor: pointer; font-family: 'Inter Tight', sans-serif; font-size: 14px; color: var(--accent); padding: 8px 0; }}
details.more[open] > summary {{ margin-bottom: 4px; }}
section.block-more h2 .eyebrow {{ color: var(--sage); }}
section.block-more .concept-header::before {{ background: var(--sage); }}

/* Code / mermaid */
pre {{ background: var(--bg-soft); border: 1px solid var(--rule); padding: 18px; border-radius: 6px; overflow-x: auto; margin: 22px 0; font-family: 'JetBrains Mono', monospace; font-size: 13.5px; line-height: 1.5; }}
pre.mermaid {{ background: var(--bg-card); text-align: center; padding: 28px; }}
code {{ font-family: 'JetBrains Mono', monospace; font-size: 14.5px; background: var(--bg-soft); padding: 1px 6px; border-radius: 3px; color: var(--navy); }}
pre code {{ background: transparent; padding: 0; }}

/* References cards */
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

/* Open questions */
section#open-questions ul li {{ font-style: italic; color: var(--ink-soft); }}

/* Mobile */
@media (max-width: 900px) {{
  .page-top {{ padding: 60px 20px 0; }}
  .pf-band {{ padding: 0 12px; }}
  .layout {{ flex-direction: column; }}
  .toc {{ position: fixed; top: 0; left: -260px; width: 240px; height: 100vh; background: var(--bg); border-right: 1px solid var(--rule); padding: 60px 24px 24px; transition: left .25s; z-index: 20; }}
  .toc.open {{ left: 0; box-shadow: var(--shadow); }}
  .toc-toggle {{ display: block; }}
  .wrap {{ padding: 60px 22px 80px; max-width: 100%; }}
  .stage-strip {{ padding: 8px 12px; }}
  .stage-strip + .layout .toc {{ top: 0; height: 100vh; }}
  table {{ display: block; overflow-x: auto; }}
  section.block h2 {{ font-size: 26px; }}
  h1.title {{ font-size: 32px; }}
  section#references-mentioned ul {{ grid-template-columns: 1fr; }}
}}

/* Print: the diagram gets its own landscape first page, the notes follow in portrait */
@page {{ size: A4 portrait; margin: 14mm; }}
@page diagram {{ size: A4 landscape; margin: 10mm; }}
@media print {{
  body {{ font-size: 11.5px; line-height: 1.5; }}
  body::before {{ display: none; }}
  .toc, .toc-toggle, .stage-strip, .pf-tools, .meta-line {{ display: none; }}
  .page-top {{ max-width: none; padding: 0; }}
  .page-top:has(+ .pf-band) {{ page: diagram; }}
  .page-top {{ padding: 0; }}
  .page-top header.hero {{ margin-bottom: 6px; }}
  .eyebrow-hero {{ margin-bottom: 8px; }}
  .subtitle, .lede {{ margin-bottom: 4px; }}
  h1.title {{ font-size: 26px; margin-bottom: 8px; }}
  .pf-band {{ page: diagram; break-after: page; max-width: none; padding: 0; margin: 0; }}
  .process-flow svg {{ max-height: 138mm; margin: 0 auto; }}
  .layout {{ display: block; max-width: none; }}
  .wrap {{ max-width: none; padding: 0; }}
  .wrap section > p, .wrap section > ul, .wrap section > ol {{ max-width: none; }}
  section.block {{ margin-top: 20px; }}
  section.block-workflow {{ box-shadow: none; padding: 14px 16px; }}
  .concept-header {{ break-after: avoid; }}
  table {{ margin: 12px 0; font-size: 11.5px; }}
  tr, .callout {{ break-inside: avoid; }}
  thead {{ display: table-header-group; }}
  th, td {{ padding: 6px 10px; }}
  a {{ color: var(--ink); border-bottom: none; }}
  a.ts {{ background: none; border: none; padding: 0; border-radius: 0; font-size: 10.5px; color: var(--blue); }}
  .ts-label {{ display: inline; margin-left: 3px; }}
  td:last-child:has(a.ts) {{ width: 64px; text-align: left; }}
  details.more > summary {{ display: none; }}
}}
</style>
</head>
<body>
<button class="toc-toggle" onclick="document.querySelector('.toc').classList.toggle('open')">&#9776; Contents</button>
<div class="page-top">
<header class="hero">
  <div class="eyebrow-hero">Video Notes · {topic_label}</div>
  <h1 class="title">{title}</h1>
  <p class="subtitle">{avatar_html}{channel} · {duration_min} min · published {published_date}</p>
  <p class="lede">{lede_html}</p>
  <div class="meta-line">
    <a class="watch-btn" target="_blank" href="https://www.youtube.com/watch?v={video_id}">&#9654; Watch on YouTube</a>
  </div>
</header>
</div>
{diagram_html}
{stage_strip_html}
<div class="layout">
<nav class="toc" aria-label="Table of contents">
<div class="toc-title">Contents</div>
{toc_html}
</nav>
<main class="wrap">
{body_html}
</main>
</div>
<script>
  // ?print=1 (used by the PDF exporter) and printing from the browser: open every folded section
  (function () {{
    var openAll = function () {{ document.querySelectorAll('details').forEach(function (d) {{ d.open = true; }}); }};
    try {{ if (new URLSearchParams(location.search).get('print') === '1') openAll(); }} catch (e) {{}}
    window.addEventListener('beforeprint', openAll);
  }})();
  // Stage strip: highlight the stage in view
  (function () {{
    var chips = [].slice.call(document.querySelectorAll('.stage-strip a'));
    if (!chips.length || !window.IntersectionObserver) return;
    var io = new IntersectionObserver(function (es) {{
      es.forEach(function (e) {{
        if (e.isIntersecting) chips.forEach(function (c) {{ c.classList.toggle('on', c.dataset.s === e.target.id); }});
      }});
    }}, {{ rootMargin: '-10% 0px -80% 0px' }});
    chips.forEach(function (c) {{ var h = document.getElementById(c.dataset.s); if (h) io.observe(h); }});
  }})();
  // Diagram pop-out window: a click on a card there asks this page to scroll to its stage
  window.addEventListener('message', function (e) {{
    var go = e.data && e.data.pfGo;
    if (typeof go !== 'string' || !/^#[A-Za-z0-9_-]+$/.test(go) || !document.getElementById(go.slice(1))) return;
    location.hash = go;
    window.focus();
  }});
</script>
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


def build_toc_html(section_titles: list[SectionMeta]) -> str:
    """Build TOC nav links from section_titles list of SectionMeta."""
    items = []
    for meta in section_titles:
        if meta.kind:
            prefix = f"<span class='toc-num'>{meta.number:02d}</span>"
        else:
            prefix = "<span class='toc-num'>·</span>"
        items.append(f'<a href="#{meta.slug}">{prefix}{meta.name}</a>')
    return "\n".join(items)
