"""Render a process-flow spec as an SVG: objective banner, one column per stage, action cards.

Stages run left to right so the whole flow fits one landscape screen (16:10 or wider).
Text is wrapped by character count, so the layout is deterministic and needs no browser.
"""

import re
import textwrap
from html import escape

from scripts.diagram import icons
from scripts.renderer.post_process import stage_slug

W = 1600
M = 36  # page margin
COL_GAP = 30  # space between stage columns; holds the hand-off arrow
PAD = 12
CHAR_W = {30: 15.5, 18: 9.4, 16: 8.3, 15: 7.9, 14: 7.3, 13: 6.8, 12: 6.3}
ICON_COLORS = ["#4F6BED", "#2E8B57", "#C2672B", "#8E44AD", "#1F8A9E"]

CSS = """
.pf text{font-family:-apple-system,'Segoe UI',Inter,Helvetica,Arial,sans-serif;fill:#1d2430}
.pf .title{font-size:30px;font-weight:700}
.pf .goalh{font-size:18px;font-weight:700;fill:#1f7a4a}
.pf .body{font-size:15px}
.pf .sname{font-size:18px;font-weight:700}
.pf .sub{font-size:13px;fill:#4a5160}
.pf .chip{font-size:13px;fill:#1d2430}
.pf .ct{font-size:15px;font-weight:700}
.pf .cp{font-size:13px;fill:#2b3240}
.pf .cn{font-size:12px;fill:#5a6170}
.pf .ts{font-size:12px;fill:#B85C2C;font-weight:600}
.pf .foot{font-size:15px}
.pf a{cursor:pointer}
.pf a:hover rect:first-child{stroke:#B85C2C;stroke-width:2}
"""

# In the pop-out window (the SVG is the whole page and has an opener) a card click asks the
# opener page to scroll to the stage instead of navigating inside the pop-out.
POPOUT_JS = (
    "(function(){var s=document.currentScript&&document.currentScript.ownerSVGElement;"
    "if(!s||!window.opener||s.parentNode!==document.body)return;"
    "s.addEventListener('click',function(e){var a=e.target.closest&&e.target.closest('a');"
    "var h=a&&a.getAttribute('href');if(!h||h.charAt(0)!=='#')return;e.preventDefault();"
    "window.opener.postMessage({pfGo:h},'*');try{window.opener.focus()}catch(_){}});})();"
)


def fmt_ts(ts: str) -> str:
    parts = ts.split(":")
    if len(parts) == 2 and parts[0].isdigit() and int(parts[0]) >= 60:
        m = int(parts[0])
        return f"{m // 60}:{m % 60:02d}:{parts[1]}"
    return ts


def clean_note(note: str) -> str:
    return re.sub(r"(\s*·\s*\d+:\d{2}(:\d{2})?)+\s*$", "", note)


def _wrap(text: str, width_px: float, size: int) -> list[str]:
    return textwrap.wrap(text, max(6, int(width_px / CHAR_W[size]))) or [""]


def _t(x, y, s, cls, anchor="start"):
    return f'<text x="{x:.0f}" y="{y:.0f}" class="{cls}" text-anchor="{anchor}">{escape(s)}</text>'


def _card(c, inner):
    title = _wrap(c["title"], inner - 24 - (44 if c.get("ts") else 0), 15)
    path = _wrap(c["path"], inner, 13)
    note = _wrap(clean_note(c["note"]), inner, 12) if c.get("note") else []
    h = 14 + len(title) * 19 + 3 + len(path) * 16 + (3 + len(note) * 15 if note else 0) + 10
    return title, path, note, h


def render_svg(spec: dict, *, responsive: bool = False) -> str:
    """Return the diagram as an SVG string; responsive=True scales it to its container."""
    out: list[str] = []
    stages = spec["stages"]
    n = len(stages)
    col_w = (W - 2 * M - (n - 1) * COL_GAP) / n
    inner = col_w - 2 * PAD - 8

    y = 48
    out.append(_t(W / 2, y, spec["title"], "title", "middle"))

    # Objective banner: heading and text on as few lines as possible
    y += 22
    gl = _wrap(spec["goal"]["text"], W - 2 * M - 2 * 18, 15)
    gh = 34 + len(gl) * 20 + 10
    out.append(
        f'<rect x="{M}" y="{y}" width="{W - 2 * M}" height="{gh}" rx="12" fill="#e7f5ea" stroke="#8fd19e" stroke-width="2"/>'
    )
    out.append(_t(M + 18, y + 26, spec["goal"]["heading"], "goalh"))
    for i, line in enumerate(gl):
        out.append(_t(M + 18, y + 48 + i * 20, line, "body"))
    y += gh + 22

    # Column headers share one height so the cards line up across stages
    heads = []
    for s in stages:
        name = _wrap(f"{s['n']} · {s['name']}", col_w - 2 * PAD, 18)
        why: list[str] = []
        gives = _wrap(f"Gives: {s['gives']}", col_w - 2 * PAD - 16, 13) if s.get("gives") else []
        heads.append((name, why, gives))
    head_h = (
        max(
            12 + len(a) * 22 + len(b) * 17 + 6 + (len(c) * 17 + 12 if c else 0) for a, b, c in heads
        )
        + 6
    )

    cards = [[_card(c, inner) for c in s["cards"]] for s in stages]
    body_h = max(sum(c[3] + 8 for c in col) for col in cards)
    col_h = head_h + body_h + PAD

    for i, s in enumerate(stages):
        x = M + i * (col_w + COL_GAP)
        final = i == n - 1
        fill, stroke = ("#f4faf6", "#7cc79a") if final else ("#f3f5f8", "#d6dbe2")
        out.append(
            f'<rect x="{x:.0f}" y="{y}" width="{col_w:.0f}" height="{col_h:.0f}" rx="12" fill="{fill}" stroke="{stroke}" stroke-width="{3 if final else 2}"/>'
        )
        name, why, gives = heads[i]
        ty = y + 28
        for line in name:
            out.append(_t(x + PAD, ty, line, "sname"))
            ty += 22
        ty += 2
        for line in why:
            out.append(_t(x + PAD, ty, line, "sub"))
            ty += 17
        if gives:
            ty += 4
            out.append(
                f'<rect x="{x + PAD:.0f}" y="{ty - 13}" width="{col_w - 2 * PAD:.0f}" height="{len(gives) * 17 + 8}" rx="6" fill="#dde9f6"/>'
            )
            for line in gives:
                out.append(_t(x + PAD + 8, ty + 4, line, "chip"))
                ty += 17

        cy = y + head_h
        for j, (title, path, note, h) in enumerate(cards[i]):
            cx = x + PAD
            cw = col_w - 2 * PAD
            c = s["cards"][j]
            out.append(f'<a class="pf-card" href="#{stage_slug(s["n"], s["name"])}">')
            out.append(
                f'<rect x="{cx:.0f}" y="{cy:.0f}" width="{cw:.0f}" height="{h:.0f}" rx="8" fill="#fff" stroke="#d3d8df" stroke-width="1.2"/>'
            )
            out.append(
                icons.svg(
                    icons.pick(c["title"], c["path"]),
                    cx + 8,
                    cy + 10,
                    16,
                    ICON_COLORS[j % len(ICON_COLORS)],
                )
            )
            ly = cy + 23
            if c.get("ts"):
                out.append(_t(cx + cw - 8, ly, fmt_ts(c["ts"]), "ts", "end"))
            for line in title:
                out.append(_t(cx + 30, ly, line, "ct"))
                ly += 19
            ly += 2
            for line in path:
                out.append(_t(cx + 8, ly, line, "cp"))
                ly += 16
            if note:
                ly += 2
                for line in note:
                    out.append(_t(cx + 8, ly, line, "cn"))
                    ly += 15
            out.append("</a>")
            cy += h + 8

        if not final:  # hand-off arrow into the next column, level with the headers
            ax = x + col_w + 3
            ay = y + head_h / 2
            out.append(
                f'<line x1="{ax:.0f}" y1="{ay:.0f}" x2="{ax + COL_GAP - 8:.0f}" y2="{ay:.0f}" stroke="#8a919c" stroke-width="2.5" marker-end="url(#pf-ah)"/>'
            )

    y += col_h + 30
    footer = spec["footer"]
    if footer.lower().startswith("operate & improve:"):
        footer = footer.split(":", 1)[1].strip()
    out.append(
        f'<text x="{M}" y="{y}" class="foot"><tspan font-weight="700">Operate &amp; Improve: </tspan>{escape(footer)}</text>'
    )
    h = y + 24

    size = (
        'width="100%" style="height:auto;max-width:1600px"'
        if responsive
        else f'width="{W}" height="{h:.0f}"'
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" class="pf" {size} viewBox="0 0 {W} {h:.0f}" '
        'role="img" aria-label="Process flow diagram">'
        f"<style>{CSS}</style><script><![CDATA[{POPOUT_JS}]]></script>"
        '<defs><marker id="pf-ah" markerWidth="10" markerHeight="10" refX="8" refY="5" orient="auto">'
        '<path d="M0,0 L10,5 L0,10 z" fill="#8a919c"/></marker></defs>'
        f'<rect width="{W}" height="{h:.0f}" fill="#f1f6f5"/>' + "".join(out) + "</svg>"
    )
