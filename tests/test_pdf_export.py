"""Tests for scripts/pdf_export.py."""

from __future__ import annotations

import logging
import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from scripts import pdf_export
from scripts.pdf_export import export_pdf, find_chrome


def _html(tmp_path: Path) -> Path:
    p = tmp_path / "notes.html"
    p.write_text("<html><body><h1>Hi</h1></body></html>", encoding="utf-8")
    return p


def _fake_run(returncode: int = 0, write: bool = True):
    """subprocess.run stand-in that writes the --print-to-pdf target."""

    def run(cmd, **kwargs):
        target = next(a for a in cmd if a.startswith("--print-to-pdf=")).split("=", 1)[1]
        if write:
            Path(target).write_bytes(b"%PDF-1.4 stub")
        return MagicMock(returncode=returncode, stderr="boom", stdout="")

    return run


class TestFindChrome:
    def test_env_override_wins(self, tmp_path, monkeypatch) -> None:
        exe = tmp_path / "mychrome"
        exe.write_text("#!/bin/sh\n")
        exe.chmod(0o755)
        monkeypatch.setenv("YT_NOTES_CHROME", str(exe))
        assert find_chrome() == str(exe)

    def test_env_ignored_when_not_executable(self, tmp_path, monkeypatch) -> None:
        monkeypatch.setenv("YT_NOTES_CHROME", str(tmp_path / "missing"))
        monkeypatch.setattr(pdf_export, "_MAC_CHROME_PATHS", ())
        monkeypatch.setattr(pdf_export.shutil, "which", lambda n: None)
        assert find_chrome() is None

    def test_falls_back_to_path_lookup(self, monkeypatch) -> None:
        monkeypatch.delenv("YT_NOTES_CHROME", raising=False)
        monkeypatch.setattr(pdf_export, "_MAC_CHROME_PATHS", ())
        monkeypatch.setattr(
            pdf_export.shutil, "which", lambda n: "/usr/bin/chromium" if n == "chromium" else None
        )
        assert find_chrome() == "/usr/bin/chromium"


class TestExportPdf:
    def test_command_line_and_success_rename(self, tmp_path) -> None:
        html = _html(tmp_path)
        seen: dict = {}

        def run(cmd, **kwargs):
            seen["cmd"], seen["kwargs"] = cmd, kwargs
            return _fake_run()(cmd, **kwargs)

        with (
            patch.object(pdf_export, "find_chrome", return_value="/x/chrome"),
            patch.object(pdf_export.subprocess, "run", side_effect=run),
        ):
            out = export_pdf(html)

        assert out == tmp_path / "notes.pdf"
        assert out.read_bytes().startswith(b"%PDF")
        assert not (tmp_path / "notes.pdf.tmp").exists()
        cmd = seen["cmd"]
        assert cmd[0] == "/x/chrome"
        assert "--headless=new" in cmd
        assert "--no-pdf-header-footer" in cmd
        assert cmd[-1] == html.resolve().as_uri() + "?print=1"
        assert any(a.startswith("--user-data-dir=") for a in cmd)
        assert seen["kwargs"]["timeout"] == 60
        assert seen["kwargs"]["capture_output"] is True

    def test_print_target_is_temp_in_same_dir(self, tmp_path) -> None:
        html = _html(tmp_path)
        seen: dict = {}

        def run(cmd, **kwargs):
            seen["cmd"] = cmd
            return _fake_run()(cmd, **kwargs)

        with (
            patch.object(pdf_export, "find_chrome", return_value="/x/chrome"),
            patch.object(pdf_export.subprocess, "run", side_effect=run),
        ):
            export_pdf(html, tmp_path / "out.pdf")
        target = next(a for a in seen["cmd"] if a.startswith("--print-to-pdf=")).split("=", 1)[1]
        assert Path(target).parent == tmp_path
        assert Path(target) != tmp_path / "out.pdf"
        assert (tmp_path / "out.pdf").exists()

    def test_missing_chrome_returns_none_and_warns(self, tmp_path, caplog) -> None:
        with (
            patch.object(pdf_export, "find_chrome", return_value=None),
            caplog.at_level(logging.WARNING),
        ):
            assert export_pdf(_html(tmp_path)) is None
        assert "Chrome not found" in caplog.text

    def test_timeout_returns_none(self, tmp_path) -> None:
        with (
            patch.object(pdf_export, "find_chrome", return_value="/x/chrome"),
            patch.object(
                pdf_export.subprocess, "run", side_effect=subprocess.TimeoutExpired("c", 1)
            ),
        ):
            assert export_pdf(_html(tmp_path), timeout=1) is None
        assert not (tmp_path / "notes.pdf").exists()

    def test_non_zero_exit_returns_none(self, tmp_path) -> None:
        with (
            patch.object(pdf_export, "find_chrome", return_value="/x/chrome"),
            patch.object(pdf_export.subprocess, "run", side_effect=_fake_run(returncode=1)),
        ):
            assert export_pdf(_html(tmp_path)) is None
        assert not (tmp_path / "notes.pdf").exists()
        assert not (tmp_path / "notes.pdf.tmp").exists()

    def test_empty_output_returns_none(self, tmp_path) -> None:
        with (
            patch.object(pdf_export, "find_chrome", return_value="/x/chrome"),
            patch.object(pdf_export.subprocess, "run", side_effect=_fake_run(write=False)),
        ):
            assert export_pdf(_html(tmp_path)) is None

    def test_oserror_never_raises(self, tmp_path) -> None:
        with (
            patch.object(pdf_export, "find_chrome", return_value="/x/chrome"),
            patch.object(pdf_export.subprocess, "run", side_effect=OSError("nope")),
        ):
            assert export_pdf(_html(tmp_path)) is None


@pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")
def test_real_chrome_exports_pdf(tmp_path) -> None:
    out = export_pdf(_html(tmp_path), timeout=90)
    assert out is not None
    assert out.read_bytes().startswith(b"%PDF")
