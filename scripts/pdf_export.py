"""Export notes.html to notes.pdf with headless Chrome.

Best-effort: every failure (no Chrome, timeout, non-zero exit, empty output) logs a
warning and returns None. It never raises, so a PDF problem cannot fail a run.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

logger = logging.getLogger(__name__)

_MAC_CHROME_PATHS = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
)
_PATH_NAMES = ("google-chrome", "chromium", "chromium-browser", "chrome")


def _is_executable(path: str) -> bool:
    return os.path.isfile(path) and os.access(path, os.X_OK)


def find_chrome() -> str | None:
    """Locate a Chrome/Chromium binary, or None. `YT_NOTES_CHROME` wins when executable."""
    override = os.environ.get("YT_NOTES_CHROME")
    if override and _is_executable(override):
        return override
    for candidate in _MAC_CHROME_PATHS:
        if _is_executable(candidate):
            return candidate
    for name in _PATH_NAMES:
        found = shutil.which(name)
        if found:
            return found
    return None


def export_pdf(
    html_path: Path, pdf_path: Path | None = None, *, timeout: float = 60
) -> Path | None:
    """Print html_path to a PDF; return the PDF path, or None on any failure."""
    html_path = Path(html_path)
    pdf_path = Path(pdf_path) if pdf_path else html_path.with_suffix(".pdf")
    chrome = find_chrome()
    if not chrome:
        logger.warning("PDF export skipped: Chrome not found (set YT_NOTES_CHROME)")
        return None

    tmp_pdf = pdf_path.with_name(pdf_path.name + ".tmp")
    try:
        with tempfile.TemporaryDirectory(prefix="yt-notes-chrome-") as profile:
            cmd = [
                chrome,
                "--headless=new",
                "--disable-gpu",
                "--no-pdf-header-footer",
                f"--user-data-dir={profile}",
                f"--print-to-pdf={tmp_pdf}",
                f"{html_path.resolve().as_uri()}?print=1",
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        if proc.returncode != 0:
            logger.warning(
                "PDF export failed (exit %s): %s", proc.returncode, (proc.stderr or "")[:200]
            )
            return None
        if not tmp_pdf.exists() or tmp_pdf.stat().st_size == 0:
            logger.warning("PDF export produced no output for %s", html_path.name)
            return None
        os.replace(tmp_pdf, pdf_path)
        return pdf_path
    except subprocess.TimeoutExpired:
        logger.warning("PDF export timed out after %ss for %s", timeout, html_path.name)
        return None
    except Exception as e:  # best-effort extra; never block a run
        logger.warning("PDF export failed: %s: %s", type(e).__name__, str(e)[:200])
        return None
    finally:
        tmp_pdf.unlink(missing_ok=True)
