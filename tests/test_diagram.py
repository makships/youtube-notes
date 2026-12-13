"""Tests for scripts/diagram (SVG rendering) and the CLI notes pipeline that feeds it."""

import json
import sys
from pathlib import Path
from unittest import mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.diagram import ProcessDiagram, diagram_from_spec
from scripts.diagram.icons import pick
from scripts.diagram.render import clean_note, fmt_ts, render_svg


def _spec(**over):
    spec = {
        "title": "Acme Workflow: Connecting the Dots to a Daily Routine",
        "goal": {"heading": "Goal: A daily routine", "text": "Earlier stages build what it opens."},
        "stages": [
            {
                "n": 1,
                "name": "Find Leaders",
                "why": "Start from strength",
                "area": "Screener",
                "gives": "Leader screen",
                "cards": [
                    {
                        "title": "Bookmark Screens",
                        "path": "Screener > Bookmark",
                        "note": "One-click tab · 05:56",
                        "ts": "05:56",
                    },
                    {
                        "title": "Ask AI for Themes",
                        "path": "Screener > AI icon",
                        "note": "Add context",
                        "ts": "12:35",
                    },
                ],
                "next_label": "→ screen feeds the routine",
                "feeds_final": "feeds ticker lists",
            },
            {
                "n": 2,
                "name": "Run the Routine",
                "why": "Daily habit",
                "area": "Journal",
                "gives": "Streak",
                "cards": [
                    {
                        "title": "Create the Routine",
                        "path": "Journal > Routines > New Routine",
                        "note": "5:30 PM",
                        "ts": "61:19",
                    },
                    {
                        "title": "Add Routine Actions",
                        "path": "Journal > Routines > Add action",
                        "note": "R&D steps",
                        "ts": "62:04",
                    },
                ],
                "next_label": "",
                "feeds_final": "",
            },
        ],
        "footer": "Operate & Improve: Review and refine.",
    }
    spec.update(over)
    return spec


class TestIcons:
    @pytest.mark.parametrize(
        "title,path,expected",
        [
            ("Bookmark Screens", "Screener > hover preset", "bookmark"),
            ("Ask AI for Top 10 Themes", "Screener > AI Terminal icon", "bot"),
            ("Save Symbols to Watchlist", "Watchlist > paste", "star"),
            ("Add Anchored VWAP", "Chart > Indicators", "chart"),
            ("Build AI Custom Indicator", "Actions > Create Custom Indicator", "wand"),
            ("Add the Steps in Order", "Routines > Add action", "plus"),
            ("Create the Routine", "Journal > Routines > New Routine", "calendar"),
            ("Run It Every Weekday", "Routines > Play > Next", "play"),
            ("Save to Model Book", "Chart > right-click", "book"),
            ("Open Theme Tracker", "Dashboard > Presets", "grid"),
            ("Something Else", "Nowhere", "list"),
        ],
    )
    def test_pick_matches_action(self, title, path, expected):
        assert pick(title, path) == expected


class TestTextCleanup:
    def test_fmt_ts_converts_minutes_past_an_hour(self):
        assert fmt_ts("61:24") == "1:01:24"
        assert fmt_ts("05:56") == "05:56"
        assert fmt_ts("1:08:12") == "1:08:12"

    def test_clean_note_strips_trailing_timestamp(self):
        assert clean_note("One-click tab · 05:56") == "One-click tab"
        assert clean_note("Bookmark it · 21:46 · 19:49") == "Bookmark it"
        assert clean_note("Set 5:30 PM reminder") == "Set 5:30 PM reminder"


class TestRender:
    def test_svg_contains_every_card_and_escapes_text(self):
        svg = render_svg(_spec())
        assert svg.startswith("<svg")
        for title in ("Bookmark Screens", "Ask AI for Themes", "Create the Routine"):
            assert title in svg
        assert "R&amp;D steps" in svg
        assert "R&D steps" not in svg

    def test_timestamps_are_normalised_once(self):
        svg = render_svg(_spec())
        assert "One-click tab" in svg and svg.count("05:56") == 1
        assert "1:01:19" in svg and "61:19" not in svg

    def test_footer_label_and_arrow_not_doubled(self):
        svg = render_svg(_spec())
        assert svg.count("Operate &amp; Improve:") == 1
        assert "→ →" not in svg

    def test_responsive_variant_scales_to_container(self):
        assert 'width="100%"' in render_svg(_spec(), responsive=True)
        assert 'width="100%"' not in render_svg(_spec())


class TestCardLinks:
    def test_every_card_links_to_its_stage_section(self):
        from scripts.renderer.post_process import stage_slug

        svg = render_svg(_spec())
        s1, s2 = stage_slug(1, "Find Leaders"), stage_slug(2, "Run the Routine")
        assert svg.count(f'href="#{s1}"') == 2 and svg.count(f'href="#{s2}"') == 2

    def test_card_text_and_box_sit_inside_the_link(self):
        import re

        svg = render_svg(_spec())
        link = re.search(r'<a [^>]*class="pf-card"[^>]*>(.*?)</a>', svg, re.S).group(1)
        assert "<rect" in link and "Bookmark Screens" in link and "Screener &gt; Bookmark" in link

    def test_links_are_pointer_cursor(self):
        assert "cursor:pointer" in render_svg(_spec())

    def test_stage_names_are_escaped_like_the_heading_slug(self):
        from scripts.renderer.post_process import stage_slug

        spec = _spec()
        spec["stages"][0]["name"] = "Q&A: Rock 'n' Roll"
        assert f'href="#{stage_slug(1, "Q&A: Rock 'n' Roll")}"' in render_svg(spec)

    def test_svg_stays_valid_xml_for_the_standalone_file(self):
        import xml.dom.minidom

        for responsive in (False, True):
            xml.dom.minidom.parseString(render_svg(_spec(), responsive=responsive))

    def test_popout_script_sends_clicks_to_the_opener(self):
        svg = render_svg(_spec(), responsive=True)
        assert "<script>" in svg and "window.opener" in svg and "pfGo" in svg
        assert "postMessage" in svg and "preventDefault" in svg


class TestCliIntegration:
    def _diagram(self):
        from scripts.diagram.render import render_svg as rs

        spec = _spec()
        return ProcessDiagram(
            spec=spec, svg=rs(spec), svg_inline=rs(spec, responsive=True), model="m", cost_usd=0.01
        )

    def _call_write(self, tmp_path, diagram, **kw):
        from scripts import cli
        from tests.test_cli import _make_recipe, _make_recipe_result, _make_video_ref

        with mock.patch("scripts.cli.update_index_for_video", create=True):
            return cli._write_outputs(
                _make_recipe_result(),
                video=_make_video_ref(),
                recipe=_make_recipe(),
                output_dir=tmp_path,
                diagram=diagram,
                **kw,
            )

    def test_write_outputs_saves_spec_and_exports_pdf(self, tmp_path):
        with mock.patch("scripts.cli.export_pdf") as pdf:
            md_path = self._call_write(tmp_path, None, spec={"title": "T"}, pdf=True)
        spec_file = md_path.parent / "assets" / "notes-spec.json"
        assert json.loads(spec_file.read_text()) == {"title": "T"}
        pdf.assert_called_once_with(md_path.parent / "notes.html")

    def test_no_pdf_skips_export(self, tmp_path):
        with mock.patch("scripts.cli.export_pdf") as pdf:
            self._call_write(tmp_path, None, spec={"title": "T"}, pdf=False)
        pdf.assert_not_called()

    def test_avatar_shows_in_title_area(self, tmp_path):
        with mock.patch("scripts.cli.channel_avatar", return_value=b"\xff\xd8jpeg"):
            md_path = self._call_write(tmp_path, None, spec={"title": "T"}, pdf=False)
        html = (md_path.parent / "notes.html").read_text()
        assert (
            '<p class="subtitle"><img class="channel-avatar" src="data:image/jpeg;base64,' in html
        )

    def test_write_outputs_embeds_diagram(self, tmp_path):
        md_path = self._call_write(tmp_path, self._diagram())
        vid = md_path.parent
        assert (vid / "assets" / "process-flow.svg").read_text().startswith("<svg")
        assert json.loads((vid / "assets" / "process-flow.json").read_text())["stages"]
        md = md_path.read_text()
        assert "![Process flow](assets/process-flow.svg)" in md
        html = (vid / "notes.html").read_text()
        assert 'class="pf"' in html and 'width="100%"' in html
        assert 'href="assets/process-flow.svg"' in html  # click opens full size
        # full-width band below the title block, above the contents sidebar and notes
        assert html.index('class="hero"') < html.index('class="pf"') < html.index('class="layout"')
        # pop-out buttons use the SVG embedded in the page, so they work without assets/
        assert "Open in new window" in html and "Open in new tab" in html
        assert "popup,width=1600,height=900" in html and "#pf svg" in html
        assert "![Process flow]" not in html and "<img" not in html.split("process-flow")[1][:200]

    def test_write_outputs_without_diagram_is_unchanged(self, tmp_path):
        md_path = self._call_write(tmp_path, None)
        assert not (md_path.parent / "assets" / "process-flow.svg").exists()
        assert "Process flow" not in md_path.read_text()
        assert 'class="pf"' not in (md_path.parent / "notes.html").read_text()

    def test_no_diagram_flag_reaches_process_video(self):
        from typer.testing import CliRunner

        from scripts.cli import app
        from tests.test_cli import _make_video_ref

        with (
            mock.patch("scripts.cli.YouTubeUrlSource") as src,
            mock.patch("scripts.cli._process_video", return_value=0.0) as proc,
        ):
            src.return_value.video_id = "abc123"
            src.return_value.enumerate.return_value = [_make_video_ref()]
            CliRunner().invoke(
                app, ["video", "https://www.youtube.com/watch?v=abc123", "--no-diagram"]
            )
        assert proc.call_args.kwargs.get("diagram") is False

    def test_no_pdf_flag_reaches_process_video(self):
        from typer.testing import CliRunner

        from scripts.cli import app
        from tests.test_cli import _make_video_ref

        with (
            mock.patch("scripts.cli.YouTubeUrlSource") as src,
            mock.patch("scripts.cli._process_video", return_value=0.0) as proc,
        ):
            src.return_value.video_id = "abc123"
            src.return_value.enumerate.return_value = [_make_video_ref()]
            CliRunner().invoke(app, ["video", "https://www.youtube.com/watch?v=abc123", "--no-pdf"])
        assert proc.call_args.kwargs.get("pdf") is False


class TestGenerate:
    """The notes recipe makes one spec call; markdown and diagram are rendered from it."""

    def _spec_result(self, **spec_over):
        from scripts.notes_spec import NotesSpecResult, validate_spec

        sample = json.loads(
            (
                Path(__file__).resolve().parent.parent / "fixtures" / "notes_spec_sample.json"
            ).read_text()
        )
        sample.update(spec_over)
        return NotesSpecResult(
            spec=validate_spec(sample),
            normalized_tags={"topic": "productivity", "tags": ["acme-notes"]},
            model_used="m",
            cost_usd=0.02,
            prompt_version="v",
        )

    def test_notes_recipe_renders_markdown_and_diagram_from_one_call(self):
        from scripts import cli
        from tests.test_cli import _make_recipe, _make_video_ref

        with (
            mock.patch("scripts.cli.build_notes_spec", return_value=self._spec_result()) as build,
            mock.patch("scripts.cli.run_recipe") as run,
        ):
            result, pf, spec = cli._generate(
                _make_recipe(name="notes"), _make_video_ref(), [], upgrade=False, cost_budget=None
            )
        build.assert_called_once()
        run.assert_not_called()
        assert result.markdown.startswith("> **In short:**")
        assert "## Workflow · Stage 1: Capture Everything" in result.markdown
        assert result.cost_usd == 0.02 and pf.cost_usd == 0.0
        assert [s["name"] for s in pf.spec["stages"]] == ["Capture Everything", "Organise Projects"]
        assert spec["title"].startswith("Acme Notes")

    def test_no_diagram_still_returns_spec(self):
        from scripts import cli
        from tests.test_cli import _make_recipe, _make_video_ref

        with mock.patch("scripts.cli.build_notes_spec", return_value=self._spec_result()):
            _, pf, spec = cli._generate(
                _make_recipe(name="notes"),
                _make_video_ref(),
                [],
                upgrade=False,
                cost_budget=None,
                diagram=False,
            )
        assert pf is None and spec is not None

    def test_brand_spelling_fixed_but_tags_untouched(self):
        from dataclasses import replace

        from scripts import cli
        from tests.test_cli import _make_recipe, _make_video_ref

        res = self._spec_result(title="DeepVue: A Daily Routine", tags=["deepvue"])
        video = replace(_make_video_ref(), title="Deepvue full demo")
        with mock.patch("scripts.cli.build_notes_spec", return_value=res):
            result, pf, spec = cli._generate(
                _make_recipe(name="notes"), video, [], upgrade=False, cost_budget=None
            )
        assert spec["title"] == "Deepvue: A Daily Routine"
        assert pf.spec["title"] == "Deepvue: A Daily Routine"
        assert spec["tags"] == ["deepvue"]

    def test_other_recipes_use_run_recipe(self):
        from scripts import cli
        from tests.test_cli import _make_recipe, _make_recipe_result, _make_video_ref

        with mock.patch("scripts.cli.run_recipe", return_value=_make_recipe_result()) as run:
            result, pf, spec = cli._generate(
                _make_recipe(name="summary"), _make_video_ref(), [], upgrade=False, cost_budget=None
            )
        run.assert_called_once()
        assert pf is None and spec is None


class TestDiagramFromSpec:
    def test_none_when_nothing_to_draw(self):
        assert diagram_from_spec(None) is None

    def test_renders_both_variants(self):
        pf = diagram_from_spec(_spec(), model="m")
        assert pf.svg.startswith("<svg") and 'width="100%"' in pf.svg_inline


class TestFitsOneScreen:
    def test_six_stages_of_four_cards_stay_within_16_by_10(self):
        import re

        spec = _spec()
        card = {
            "title": "Bookmark Liquid Leaders Screen",
            "path": "Screener > Presets > DFU > Liquid Leaders > Bookmark",
            "note": "Saves the screen as a tab for one-click loading",
            "ts": "05:56",
        }
        stage = {
            "name": "Set Up Charts & Workspace",
            "why": "w",
            "area": "a",
            "gives": "A saved chart workspace with your indicators",
            "cards": [card] * 4,
            "next_label": "",
            "feeds_final": "",
        }
        spec["stages"] = [dict(stage, n=i + 1) for i in range(6)]
        w, h = map(int, re.search(r'viewBox="0 0 (\d+) (\d+)"', render_svg(spec)).groups())
        assert h / w <= 10 / 16
