"""Shared agent configuration: .env loading and frame-source factory.

Used by every camera-agent command (check_camera, run_ocr,
calibrate_ocr, benchmark_ocr) so they all resolve the camera the
same way:

  CAMERA_SOURCE=android|esp32|file   (default: android)
  CAMERA_STREAM_URL=<full stream url> (wins over CAMERA_HOST)
  CAMERA_HOST=<ip or host>            (default port per source type)
  CAMERA_FILE_PATH=<image path>       (for CAMERA_SOURCE=file)
"""
from __future__ import annotations

import os
from pathlib import Path

from .errors import CameraError
from .sources import (AndroidIpCamSource, Esp32CamSource, FileImageSource,
                      FrameSource)


def load_dotenv(path: str | Path = ".env") -> None:
    """Minimal .env loader (KEY=VALUE lines); real env vars win."""
    p = Path(path)
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip())


def build_source(env: dict | None = None) -> FrameSource:
    env = os.environ if env is None else env
    kind = env.get("CAMERA_SOURCE", "android").strip().lower()
    url = env.get("CAMERA_STREAM_URL", "").strip()
    host = env.get("CAMERA_HOST", "").strip()
    if kind == "file":
        path = env.get("CAMERA_FILE_PATH", "").strip()
        if not path:
            raise CameraError("CAMERA_SOURCE=file needs CAMERA_FILE_PATH.")
        return FileImageSource(path)
    if kind == "android":
        return AndroidIpCamSource(url or host or "")
    if kind == "esp32":
        return Esp32CamSource(url or host or "")
    raise CameraError(
        f"Unknown CAMERA_SOURCE {kind!r} (expected android, esp32 or file).")
