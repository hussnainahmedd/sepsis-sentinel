"""Logging configuration regression test.

Production diagnosis (2026-10-09): the reset worker's ``log.info(...)``
calls were silently dropped on Render because no logging configuration
existed — CPython's last-resort handler (level WARNING) discards INFO
records when the root logger has no handlers. ``app/__init__.py`` now
installs a root INFO handler at import time.

This test verifies the *deployment* path, not the pytest path: a fresh
interpreter (no pytest log capture, no pre-existing handlers) imports the
app exactly like ``uvicorn app.main:app`` does, then asserts INFO records
reach stderr. An in-process test cannot verify this because pytest
installs its own root handler before test modules import.
"""
import pathlib
import subprocess
import sys

BACKEND_DIR = pathlib.Path(__file__).resolve().parent.parent

_PROBE = (
    "import logging; "
    "import app.main; "  # noqa: F401  (import configures logging, like uvicorn)
    "logging.getLogger('sepsis.reset').info('probe-info-9f3a1'); "
    "logging.getLogger('sepsis.reset').warning('probe-warn-9f3a1'); "
)


def _run_probe() -> "subprocess.CompletedProcess[str]":
    return subprocess.run(
        [sys.executable, "-c", _PROBE],
        capture_output=True,
        text=True,
        cwd=BACKEND_DIR,
        timeout=180,
    )


def test_info_logs_reach_stderr_on_fresh_interpreter():
    """INFO records survive a bare import (the uvicorn/Render path)."""
    result = _run_probe()
    assert result.returncode == 0, result.stderr[-2000:]
    assert "probe-info-9f3a1" in result.stderr, (
        "INFO log was dropped — logging is not configured for deployment.\n"
        f"stderr tail: {result.stderr[-2000:]}"
    )
    assert "probe-warn-9f3a1" in result.stderr
    assert "sepsis.reset" in result.stderr


def test_log_format_carries_name_and_level():
    """Records are identifiable by logger name and level in Render logs."""
    result = _run_probe()
    assert result.returncode == 0, result.stderr[-2000:]
    info_lines = [
        line for line in result.stderr.splitlines()
        if "probe-info-9f3a1" in line
    ]
    assert info_lines, "INFO probe line missing from stderr"
    assert "INFO" in info_lines[0]
    assert "sepsis.reset" in info_lines[0]
