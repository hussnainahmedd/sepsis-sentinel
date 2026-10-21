"""Verify the camera feed: python check_camera.py [--duration 60]

Reads frames from the configured camera for the given duration and
prints a report (frames received, fps, frame size, errors). Exit code
0 = feed OK, 1 = feed failed. This is the Stage 1 acceptance check:
the OnePlus 8 must sustain a feed to the laptop for 60 seconds.

Configuration (environment variables, or a .env file in this folder):
  CAMERA_SOURCE      android | esp32 | file      (default: android)
  CAMERA_STREAM_URL  full stream URL, e.g. http://192.168.1.105:8080/video
  CAMERA_HOST        camera IP only (URL is built from it)
  CAMERA_FILE_PATH   image file/dir for the file source

Never put real credentials in source files — use the .env file
(it is git-ignored) or environment variables.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from camera_agent.connection import check_connection
from camera_agent.sources import (
    AndroidIpCamSource,
    Esp32CamSource,
    FileImageSource,
    FrameSource,
)


def load_dotenv(path: Path) -> None:
    """Minimal .env loader (KEY=VALUE lines). No third-party deps."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def build_source(args) -> FrameSource:
    kind = (args.source or os.getenv("CAMERA_SOURCE", "android")).lower()
    url = args.url or os.getenv("CAMERA_STREAM_URL")
    host = args.host or os.getenv("CAMERA_HOST")
    if kind == "android":
        return AndroidIpCamSource(url=url, host=host)
    if kind == "esp32":
        return Esp32CamSource(url=url, host=host)
    if kind == "file":
        path = args.path or os.getenv("CAMERA_FILE_PATH")
        if not path:
            raise SystemExit(
                "file source needs --path or CAMERA_FILE_PATH "
                "(an image file or a folder of images).")
        return FileImageSource(path)
    raise SystemExit(f"unknown --source {kind!r} (android | esp32 | file)")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=["android", "esp32", "file"],
                        help="camera kind (default: CAMERA_SOURCE or android)")
    parser.add_argument("--url", help="full stream URL (overrides --host)")
    parser.add_argument("--host", help="camera IP address, e.g. 192.168.1.105")
    parser.add_argument("--path", help="image file/dir for the file source")
    parser.add_argument("--duration", type=float, default=60.0,
                        help="seconds to read frames (default: 60)")
    args = parser.parse_args()

    load_dotenv(Path(__file__).resolve().parent / ".env")
    source = build_source(args)
    target = getattr(source, "url", None) or getattr(source, "path", "")
    print(f"Checking {source.name} feed: {target}")
    print(f"Reading frames for {args.duration:.0f}s "
          "(Ctrl+C to stop early)...")

    started = time.monotonic()
    try:
        report = check_connection(source, duration_s=args.duration)
    except KeyboardInterrupt:
        print("\nStopped early by operator.")
        return 1
    print(report.summary())
    print(f"wall time: {time.monotonic() - started:.1f}s")
    if report.ok:
        print("RESULT: camera feed is working.")
        return 0
    print("RESULT: camera feed FAILED — see errors above.")
    print("Hints: same Wi-Fi for phone and laptop; IP Webcam server "
          "started; correct IP; firewall not blocking Python.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
