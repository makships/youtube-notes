"""Tests for scripts/renderer/post_process.py — timestamp wrapping, callouts, sections."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.renderer.post_process import (
    SectionMeta,
    build_stage_strip,
    extract_lede,
    make_renderer,
    post_process,
    stage_slug,
)
from scripts.sources import VideoRef


def _youtube_video(**overrides) -> VideoRef:
    base = {
        "video_id": "dQw4w9WgXcQ",
        "url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "title": "Test Video",
        "channel": "Test Channel",
        "channel_handle": "@TestChannel",
        "published_date": "2024-01-01",
        "duration_min": 5.0,
        "description": "",
        "chapters": [],
        "source_kind": "youtube",
    }
    base.update(overrides)
    return VideoRef(**base)


class TestTimestampWrapping:
    def test_single_timestamp_becomes_link(self):
        video = _youtube_video()
        html, _ = post_process("<p>Some claim [2:30]</p>", video)
        assert 'class="ts"' in html
        assert "t=150s" in html  # 2*60 + 30

    def test_timestamp_at_zero(self):
        video = _youtube_video()
        html, _ = post_process("<p>Intro [0:00]</p>", video)
        assert "t=0s" in html

    def test_timestamp_range_links_to_start(self):
        video = _youtube_video()
        html, _ = post_process("<p>Claim [5:10–5:45]</p>", video)
        assert "t=310s" in html  # 5*60 + 10 = 310
        assert "5:45" not in html  # range end dropped

    def test_timestamp_range_with_hyphen_links_to_start(self):
        video = _youtube_video()
        html, _ = post_process("<p>Claim [1:00-1:30]</p>", video)
        assert "t=60s" in html

    def test_link_uses_video_id(self):
        video = _youtube_video(video_id="ABCDEF12345")
        html, _ = post_process("<p>Claim [3:00]</p>", video)
        assert "ABCDEF12345" in html

    def test_youtube_timestamps_link_to_youtube(self):
        video = _youtube_video(source_kind="youtube")
        html, _ = post_process("<p>Claim [1:00]</p>", video)
        assert "youtube.com/watch" in html

    def test_drive_timestamps_not_linked(self):
        """Drive videos have no YouTube URL; timestamps should not be linked."""
        video = VideoRef(
            video_id="drive-file-id",
            url="https://drive.google.com/file/d/drive-file-id",
            title="Drive Video",
            channel="Internal",
            channel_handle=None,
            published_date="2024-01-01",
            duration_min=10.0,
            description="",
            chapters=[],
            source_kind="drive",
        )
        html, _ = post_process("<p>Claim [5:00]</p>", video)
        # Timestamps present as text but not linked to YouTube
        assert "youtube.com" not in html
        assert "[5:00]" in html  # raw timestamp preserved (no link)

    def test_drive_range_keeps_start_only(self):
        video = _youtube_video(source_kind="drive")
        html, _ = post_process("<p>Claim [5:10–5:45]</p>", video)
        assert "[5:10]" in html and "5:45" not in html


class TestPlayLinks:
    def _link(self, text):
        html, _ = post_process(f"<table><tr><td>{text}</td></tr></table>", _youtube_video())
        return html

    def test_link_is_play_triangle_with_hidden_label(self):
        html = self._link("[04:19]")
        assert 'class="ts"' in html and "t=259s" in html
        assert '>▶<span class="ts-label">4:19</span></a>' in html
        assert "[04:19]" not in html

    def test_title_and_aria_label_carry_the_time(self):
        html = self._link("[04:19]")
        assert 'title="Watch from 4:19"' in html and 'aria-label="Watch from 4:19"' in html
        assert 'target="_blank"' in html

    def test_minutes_over_59_become_hours(self):
        html = self._link("[68:12]")
        assert "t=4092s" in html
        assert 'title="Watch from 1:08:12"' in html
        assert '<span class="ts-label">1:08:12</span>' in html

    def test_range_links_to_start_only(self):
        html = self._link("[05:10–05:45]")
        assert "t=310s" in html and "5:45" not in html and 'class="ts-label">5:10<' in html


class TestLineBreaksAndStepsTables:
    def test_escaped_br_becomes_real_br(self):
        html, _ = post_process("<p>a&lt;br&gt;b &lt;br/&gt; c</p>", _youtube_video())
        assert "a<br>b" in html and "<br" in html and "&lt;br" not in html

    def test_other_escaped_tags_stay_escaped(self):
        html, _ = post_process("<p>&lt;script&gt;x&lt;/script&gt; &lt;b&gt;</p>", _youtube_video())
        assert "&lt;script&gt;" in html and "&lt;b&gt;" in html

    def test_table_with_hash_header_gets_steps_class(self):
        raw = "<table>\n<thead>\n<tr>\n<th>#</th>\n<th>Action</th>\n</tr>\n</thead>\n</table>"
        html, _ = post_process(raw, _youtube_video())
        assert '<table class="steps">' in html

    def test_other_tables_untouched(self):
        raw = "<table>\n<thead>\n<tr>\n<th>Screen</th>\n<th>#</th>\n</tr>\n</thead>\n</table>"
        html, _ = post_process(raw, _youtube_video())
        assert "<table>" in html and 'class="steps"' not in html

    def test_steps_class_through_real_markdown(self):
        import mistune

        md = mistune.create_markdown(renderer=make_renderer(), plugins=["table", "url"])
        raw = md("| # | Action |\n|---|---|\n| 1 | Go |\n")
        html, _ = post_process(raw, _youtube_video())
        assert '<table class="steps">' in html


class TestCalloutWrapping:
    def test_why_it_matters_blockquote_becomes_callout(self):
        html = "<blockquote><p>Why it matters: This is why.</p></blockquote>"
        result, _ = post_process(html, _youtube_video())
        assert 'class="callout callout-why"' in result
        assert "callout-label" in result
        assert "Why it matters" in result

    def test_lucid_ai_brief_blockquote_becomes_callout(self):
        html = "<blockquote><p>Lucid AI brief: Draw this diagram.</p></blockquote>"
        result, _ = post_process(html, _youtube_video())
        assert 'class="callout callout-lucid"' in result
        assert "Lucid AI" in result or "Diagram brief" in result

    def test_generic_blockquote_unchanged(self):
        html = "<blockquote><p>A plain quote here.</p></blockquote>"
        result, _ = post_process(html, _youtube_video())
        assert "<blockquote>" in result
        assert 'class="callout' not in result


class TestMermaidWrapping:
    def test_mermaid_code_block_gets_class(self):
        html = '<pre><code class="language-mermaid">graph TD\n  A --> B</code></pre>'
        result, _ = post_process(html, _youtube_video())
        assert 'class="mermaid"' in result
        assert "<code" not in result  # code tag removed


class TestSectionStructure:
    def test_concept_section_wrapped_with_block_class(self):
        html = '<h2 id="concept-one">Concept · Section One</h2><p>content</p>'
        result, titles = post_process(html, _youtube_video())
        assert 'class="block block-concept"' in result
        assert len(titles) == 1

    def test_section_titles_contain_slug_name_kind_number(self):
        html = '<h2 id="concept-one">Concept · Section One</h2><p>content</p>'
        _, titles = post_process(html, _youtube_video())
        assert len(titles) == 1
        meta = titles[0]
        assert isinstance(meta, SectionMeta)
        assert meta.slug == "concept-one"
        assert meta.name == "Section One"
        assert meta.kind == "Concept"
        assert meta.number == 1

    def test_workflow_section_wrapped_with_workflow_class(self):
        html = '<h2 id="workflow-one">Workflow · The Process</h2><p>content</p>'
        result, _ = post_process(html, _youtube_video())
        assert 'class="block block-workflow"' in result

    def test_plain_section_wrapped_with_block_class(self):
        html = '<h2 id="key-takeaways">Key Takeaways</h2><p>content</p>'
        result, titles = post_process(html, _youtube_video())
        assert 'class="block"' in result
        meta = titles[0]
        assert meta.kind == ""

    def test_multiple_sections_all_numbered(self):
        html = '<h2 id="s1">Concept · First</h2><p>c1</p><h2 id="s2">Concept · Second</h2><p>c2</p>'
        _, titles = post_process(html, _youtube_video())
        assert titles[0].number == 1
        assert titles[1].number == 2

    def test_sections_are_closed(self):
        html = '<h2 id="s1">Concept · First</h2><p>c1</p><h2 id="s2">Concept · Second</h2><p>c2</p>'
        result, _ = post_process(html, _youtube_video())
        # Each opened section must be closed
        assert result.count("<section") == result.count("</section>")

    def test_subtitle_em_paragraph_absorbed_into_header(self):
        html = (
            '<h2 id="concept-one">Concept · Section One</h2>'
            "<p><em>The essence of this section.</em></p>"
            "<p>Intro paragraph here.</p>"
        )
        result, _ = post_process(html, _youtube_video())
        assert 'class="concept-subtitle"' in result
        # Subtitle lives inside the header, not as a free-floating <p><em>
        assert "<p><em>The essence" not in result

    def test_first_paragraph_after_header_gets_intro_class(self):
        html = '<h2 id="concept-one">Concept · Section One</h2><p>This is the intro paragraph.</p>'
        result, _ = post_process(html, _youtube_video())
        assert 'class="concept-intro"' in result


class TestMakeRenderer:
    def test_returns_mistune_renderer(self):
        import mistune

        r = make_renderer()
        assert isinstance(r, mistune.HTMLRenderer)

    def test_heading_h2_gets_slug_id(self):
        import mistune

        r = make_renderer()
        md = mistune.create_markdown(renderer=r)
        html = md("## Hello World\n\nsome text")
        assert 'id="hello-world"' in html

    def test_heading_h3_uses_default_rendering(self):
        import mistune

        r = make_renderer()
        md = mistune.create_markdown(renderer=r)
        html = md("### Sub Heading\n")
        assert "<h3" in html


class TestSubtitleStaysInItsSection:
    def test_metadata_section_does_not_borrow_next_sections_subtitle(self):
        import mistune

        md = mistune.create_markdown(renderer=make_renderer(), plugins=["table", "url"])
        raw = md(
            "## End Goal\n\n**What you end up with:** a routine.\n\n"
            "## TLDR\n\nSummary prose.\n\n"
            "## Workflow · Stage 1: Find Leaders\n\n*Bookmark two screens.*\n\nLede.\n\n1. Step [00:10]\n"
        )
        html, _ = post_process(raw, _youtube_video())
        assert html.count('class="concept-subtitle"') == 1
        stage = html.index("Stage 1: Find Leaders")
        assert html.index("Bookmark two screens.") > stage


class TestMoreSection:
    def _html(self):
        import mistune

        md = mistune.create_markdown(renderer=make_renderer(), plugins=["table", "url"])
        raw = md(
            "## Concept · Idea\n\n| A | B |\n|---|---|\n| 1 | 2 |\n\n"
            "## More · From the video\n\n| X | Y |\n|---|---|\n| 3 | 4 |\n"
        )
        return post_process(raw, _youtube_video())

    def test_more_content_is_folded_and_collapsed(self):
        html, _ = self._html()
        assert '<details class="more"><summary>' in html
        assert '<details class="more" open' not in html
        det = html[html.index('<details class="more">') :]
        assert "<table>" in det and det.index("</details>") > det.index("</table>")

    def test_more_section_has_block_class_chip_and_eyebrow(self):
        html, titles = self._html()
        assert 'class="block block-more"' in html
        assert "More · 02" in html and "concept-chip" in html
        assert titles[-1] == SectionMeta(
            slug="more-from-the-video", name="From the video", kind="More", number=2
        )

    def test_concept_sections_not_folded(self):
        html, _ = self._html()
        concept = html[: html.index("block-more")]
        assert "<details" not in concept

    def test_sections_still_balanced(self):
        html, _ = self._html()
        assert html.count("<section") == html.count("</section>") == 2
        assert html.count("<details") == html.count("</details>") == 1


class TestExtractLede:
    def test_removes_in_short_blockquote_and_returns_inner_html(self):
        html = "<blockquote>\n<p><strong>In short:</strong> a demo of <em>x</em>.</p>\n</blockquote>\n<h2>x</h2>"
        out, lede = extract_lede(html)
        assert "blockquote" not in out and "<h2>x</h2>" in out
        assert lede == "<strong>In short:</strong> a demo of <em>x</em>."

    def test_leaves_other_blockquotes(self):
        html = "<blockquote><p>Some quote</p></blockquote>"
        assert extract_lede(html) == (html, "")

    def test_only_first_in_short_is_taken(self):
        html = (
            "<blockquote><p>In short: a</p></blockquote><blockquote><p>In short: b</p></blockquote>"
        )
        out, lede = extract_lede(html)
        assert lede == "In short: a" and out == "<blockquote><p>In short: b</p></blockquote>"

    def test_through_real_markdown_and_post_process(self):
        import mistune

        md = mistune.create_markdown(renderer=make_renderer(), plugins=["table", "url"])
        raw = md("> **In short:** a demo.\n\n## Objective\n\ntext\n")
        body, _ = post_process(raw, _youtube_video())
        out, lede = extract_lede(body)
        assert lede == "<strong>In short:</strong> a demo." and "In short" not in out


class TestStageSlugAndStrip:
    def _titles(self, md_text):
        import mistune

        md = mistune.create_markdown(renderer=make_renderer(), plugins=["table", "url"])
        _, titles = post_process(md(md_text), _youtube_video())
        return titles

    def test_stage_slug_matches_heading_renderer(self):
        names = ["Find Market Leaders", "Q&A: Rock 'n' Roll", 'Say "Hi" <now>', "Plan → Do"]
        text = "".join(f"## Workflow · Stage {i}: {n}\n\nx\n\n" for i, n in enumerate(names, 1))
        titles = self._titles(text)
        assert [t.slug for t in titles] == [stage_slug(i, n) for i, n in enumerate(names, 1)]

    def test_stage_slug_plain(self):
        assert stage_slug(1, "Find Market Leaders") == "workflow-stage-1-find-market-leaders"

    def test_strip_lists_workflow_stages_in_order_with_diagram_button(self):
        titles = self._titles(
            "## Objective\n\nx\n\n## Workflow · Stage 1: Find Leaders\n\nx\n\n"
            "## Workflow · Stage 2: Run it\n\nx\n\n## Concept · Idea\n\nx\n"
        )
        strip = build_stage_strip(titles)
        assert strip.startswith('<nav class="stage-strip"')
        assert 'href="#workflow-stage-1-find-leaders"' in strip
        assert strip.index("Find Leaders") < strip.index("Run it")
        assert "<b>1</b>" in strip and "<b>2</b>" in strip
        assert "Idea" not in strip and "Objective" not in strip
        assert "pfOpen('window')" in strip and "Diagram" in strip

    def test_chips_carry_data_slug_for_scrollspy(self):
        titles = self._titles("## Workflow · Stage 1: A\n\nx\n")
        assert 'data-s="workflow-stage-1-a"' in build_stage_strip(titles)

    def test_strip_empty_without_workflow_sections(self):
        titles = self._titles("## Concept · Idea\n\nx\n")
        assert build_stage_strip(titles) == ""
        assert build_stage_strip([]) == ""

    def test_diagram_button_can_be_omitted(self):
        titles = self._titles("## Workflow · Stage 1: A\n\nx\n")
        assert "pfOpen" not in build_stage_strip(titles, diagram=False)


class TestLinkSafety:
    def _html(self, markdown: str) -> str:
        import mistune

        return mistune.create_markdown(renderer=make_renderer())(markdown)

    def test_non_web_link_renders_as_text(self):
        html = self._html("[x](javascript:alert(1))")
        assert "<a" not in html and "javascript" not in html

    def test_title_cannot_break_out_of_attribute(self):
        html = self._html('[y](https://example.com "t\\" onfocus=\\"x")')
        assert 'onfocus="x"' not in html
        assert 'href="https://example.com"' in html
