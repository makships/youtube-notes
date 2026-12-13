"""Tests for scripts/renderer/template.py — HTML_TEMPLATE + build_toc_html."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.renderer.post_process import SectionMeta
from scripts.renderer.template import HTML_TEMPLATE, build_toc_html


class TestHTMLTemplate:
    def test_is_a_string(self):
        assert isinstance(HTML_TEMPLATE, str)

    def test_contains_required_placeholders(self):
        required = [
            "{title}",
            "{topic_label}",
            "{channel}",
            "{duration_min}",
            "{published_date}",
            "{video_id}",
            "{lede_html}",
            "{avatar_html}",
            "{diagram_html}",
            "{stage_strip_html}",
            "{toc_html}",
            "{body_html}",
        ]
        for placeholder in required:
            assert placeholder in HTML_TEMPLATE, f"Missing placeholder: {placeholder}"

    def test_contains_doctype(self):
        assert "<!DOCTYPE html>" in HTML_TEMPLATE

    def test_contains_font_imports(self):
        assert "Fraunces" in HTML_TEMPLATE
        assert "Lora" in HTML_TEMPLATE
        assert "Inter Tight" in HTML_TEMPLATE

    def test_contains_mermaid_script(self):
        assert "mermaid" in HTML_TEMPLATE

    def test_format_produces_valid_html_fragment(self):
        # Verify all placeholders can be substituted without KeyError
        rendered = HTML_TEMPLATE.format(
            title="Test Video",
            topic_label="Finance",
            channel="Test Channel",
            duration_min=42.0,
            published_date="2024-01-01",
            video_id="dQw4w9WgXcQ",
            lede_html="<strong>In short:</strong> a demo.",
            avatar_html="",
            toc_html="<a href='#s1'>Section 1</a>",
            body_html="<section class='block'>content</section>",
            diagram_html="",
            stage_strip_html="",
        )
        assert "Test Video" in rendered
        assert "dQw4w9WgXcQ" in rendered


class TestCompactNotesTemplate:
    def _fmt(self, **over):
        kw = {
            "title": "T",
            "topic_label": "X",
            "channel": "C",
            "duration_min": 1.0,
            "published_date": "2024-01-01",
            "video_id": "vid",
            "lede_html": "",
            "avatar_html": "",
            "toc_html": "",
            "body_html": "",
            "diagram_html": "<DIAGRAM/>",
            "stage_strip_html": "<STRIP/>",
        }
        kw.update(over)
        return HTML_TEMPLATE.format(**kw)

    def test_stats_spans_are_gone_but_watch_button_stays(self):
        out = self._fmt()
        assert "concepts</span>" not in out and "timestamps</span>" not in out
        assert "watch-btn" in out and "watch?v=vid" in out

    def test_lede_sits_under_the_subtitle(self):
        out = self._fmt(lede_html="<strong>In short:</strong> hello")
        assert (
            out.index('class="subtitle"')
            < out.index('<p class="lede"><strong>In short:')
            < out.index('<a class="watch-btn"')
        )

    def test_strip_between_diagram_and_layout(self):
        out = self._fmt()
        assert out.index("<DIAGRAM/>") < out.index("<STRIP/>") < out.index('<div class="layout">')

    def test_widened_layout(self):
        assert "max-width: 1560px" in HTML_TEMPLATE and "max-width: 1200px" in HTML_TEMPLATE
        assert "max-width: 760px" in HTML_TEMPLATE

    def test_play_link_label_hidden_on_screen_shown_in_print(self):
        screen, _, printcss = HTML_TEMPLATE.partition("@media print")
        assert ".ts-label {{ display: none; }}" in screen
        assert ".ts-label {{ display: inline;" in printcss

    def test_steps_and_more_styling(self):
        assert "table.steps" in HTML_TEMPLATE
        assert "details.more" in HTML_TEMPLATE

    def test_sticky_stage_strip_with_scrollspy(self):
        assert ".stage-strip {{" in HTML_TEMPLATE and "position: sticky" in HTML_TEMPLATE
        assert "IntersectionObserver" in HTML_TEMPLATE and "'.stage-strip a'" in HTML_TEMPLATE

    def test_print_stylesheet(self):
        printcss = HTML_TEMPLATE.partition("@media print")[2]
        for hidden in (".toc", ".stage-strip", ".pf-tools"):
            assert hidden in printcss
        assert "@page diagram {{ size: A4 landscape" in HTML_TEMPLATE
        assert "page: diagram" in HTML_TEMPLATE
        assert "break-inside: avoid" in printcss and "tr" in printcss

    def test_print_param_opens_every_details(self):
        assert "print=1" in HTML_TEMPLATE
        assert "beforeprint" in HTML_TEMPLATE
        assert "querySelectorAll('details')" in HTML_TEMPLATE.partition("<script>")[2]

    def test_diagram_card_clicks_from_popout_scroll_this_page(self):
        assert "pfGo" in HTML_TEMPLATE and "message" in HTML_TEMPLATE

    def test_avatar_sits_before_the_channel_name(self):
        out = self._fmt(avatar_html='<img class="channel-avatar" src="x">')
        assert '<p class="subtitle"><img class="channel-avatar" src="x">C ·' in out

    def test_placeholders_exactly_the_documented_set(self):
        import re

        names = set(re.findall(r"(?<!\{)\{(\w+)\}(?!\})", HTML_TEMPLATE))
        assert names == {
            "title",
            "topic_label",
            "channel",
            "duration_min",
            "published_date",
            "video_id",
            "lede_html",
            "avatar_html",
            "diagram_html",
            "stage_strip_html",
            "toc_html",
            "body_html",
        }


def _sm(slug, name, kind, number):
    return SectionMeta(slug=slug, name=name, kind=kind, number=number)


class TestBuildTocHtml:
    def test_returns_html_string(self):
        result = build_toc_html([_sm("section-one", "Section One", "Concept", 1)])
        assert isinstance(result, str)

    def test_links_use_section_slug(self):
        result = build_toc_html([_sm("my-slug", "My Section", "Concept", 1)])
        assert 'href="#my-slug"' in result

    def test_section_name_appears_in_output(self):
        result = build_toc_html([_sm("slug", "Wyckoff Method", "Concept", 1)])
        assert "Wyckoff Method" in result

    def test_numbered_sections_get_toc_num(self):
        result = build_toc_html([_sm("s1", "Section One", "Concept", 1)])
        assert "toc-num" in result

    def test_non_numbered_metadata_sections_get_dot(self):
        result = build_toc_html([_sm("key-takeaways", "Key Takeaways", "", 8)])
        assert "·" in result

    def test_multiple_sections_all_rendered(self):
        sections = [
            _sm("s1", "Section One", "Concept", 1),
            _sm("s2", "Section Two", "Concept", 2),
            _sm("key-takeaways", "Key Takeaways", "", 8),
        ]
        result = build_toc_html(sections)
        assert 'href="#s1"' in result
        assert 'href="#s2"' in result
        assert 'href="#key-takeaways"' in result

    def test_empty_sections_returns_empty_string(self):
        assert build_toc_html([]) == ""
