"""Turn an HTML file into a PDF with headless Google Chrome (already installed on macOS; no extra packages)."""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

log = logging.getLogger(__name__)

CHROME_CANDIDATES = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
]
# Windows: Chrome if installed, otherwise Edge (always present on Windows 10/11; same engine, same PDF)
for _base in filter(None, (os.getenv("ProgramFiles"), os.getenv("ProgramFiles(x86)"), os.getenv("LOCALAPPDATA"))):
    CHROME_CANDIDATES.append(os.path.join(_base, "Google", "Chrome", "Application", "chrome.exe"))
for _base in filter(None, (os.getenv("ProgramFiles(x86)"), os.getenv("ProgramFiles"))):
    CHROME_CANDIDATES.append(os.path.join(_base, "Microsoft", "Edge", "Application", "msedge.exe"))


def find_chrome() -> str | None:
    for c in CHROME_CANDIDATES:
        if Path(c).exists():
            return c
    return shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chrome") or shutil.which("msedge")


def html_to_pdf(html_path: Path, pdf_path: Path | None = None, timeout: int = 120) -> Path:
    html_path = Path(html_path).resolve()
    pdf_path = Path(pdf_path) if pdf_path else html_path.with_suffix(".pdf")
    chrome = find_chrome()
    if not chrome:
        raise RuntimeError("Google Chrome not found — install it to create PDFs")
    # A throwaway profile so this never touches (or collides with) your normal Chrome windows.
    # Headless Chrome sometimes finishes the PDF but never exits, so wait for a complete file, then close it.
    if pdf_path.exists():
        pdf_path.unlink()
    with tempfile.TemporaryDirectory(prefix="jobportal-chrome-") as profile:
        extra = [f for f in os.getenv("JOBPORTAL_CHROME_FLAGS", "").split() if f]  # CI runners need --no-sandbox
        cmd = [chrome, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
               "--disable-extensions", "--disable-background-networking", "--disable-sync", "--mute-audio",
               f"--user-data-dir={profile}", "--no-pdf-header-footer", *extra, f"--print-to-pdf={pdf_path}",
               html_path.as_uri()]
        err_log = Path(profile) / "chrome-stderr.log"
        err_fh = open(err_log, "w")
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=err_fh)
        deadline = time.monotonic() + timeout
        try:
            while time.monotonic() < deadline:
                if _pdf_complete(pdf_path) or proc.poll() is not None:
                    break
                time.sleep(0.5)
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
            err_fh.close()
            err = err_log.read_text(errors="replace")[-500:]
    if not _pdf_complete(pdf_path):
        raise RuntimeError(f"PDF was not created within {timeout}s (Chrome exit {proc.returncode}): {err}")
    log.info("PDF saved: %s", pdf_path)
    return pdf_path


def _pdf_complete(path: Path) -> bool:
    """True once Chrome has finished writing: the file ends with the PDF end-of-file marker."""
    try:
        if path.stat().st_size < 1000:
            return False
        with open(path, "rb") as fh:
            fh.seek(-64, 2)
            return b"%%EOF" in fh.read()
    except OSError:
        return False
