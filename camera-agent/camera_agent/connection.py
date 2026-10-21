"""Camera connection verification.

Runs a FrameSource for a fixed window and produces a ConnectionReport:
frames received, effective fps, frame size, and any errors seen. The
60-second check_camera run uses this to prove the phone-to-laptop feed
is stable before any OCR work is built on top of it.

check_connection never raises for camera problems — failures are
recorded in the report so the operator gets a clean diagnosis.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

from .errors import CameraConnectionError, CameraReadError
from .sources import FrameSource


@dataclass
class ConnectionReport:
    source: str
    ok: bool = False
    frames_received: int = 0
    duration_s: float = 0.0
    fps: float = 0.0
    frame_width: int | None = None
    frame_height: int | None = None
    failed_reads: int = 0
    errors: list[str] = field(default_factory=list)
    started_at: datetime | None = None
    finished_at: datetime | None = None

    def summary(self) -> str:
        status = "OK" if self.ok else "FAILED"
        size = (f"{self.frame_width}x{self.frame_height}"
                if self.frame_width else "unknown size")
        lines = [
            f"[{status}] source={self.source} frames={self.frames_received} "
            f"duration={self.duration_s:.1f}s fps={self.fps:.1f} "
            f"frame={size} failed_reads={self.failed_reads}",
        ]
        for err in self.errors:
            lines.append(f"  error: {err}")
        return "\n".join(lines)


def check_connection(source: FrameSource, duration_s: float = 60.0,
                     max_consecutive_failures: int = 10) -> ConnectionReport:
    """Open `source` and read frames for `duration_s` seconds.

    Tolerates up to `max_consecutive_failures` failed reads in a row
    (transient network jitter) before declaring the feed lost.
    """
    report = ConnectionReport(source=source.name)
    report.started_at = datetime.now(timezone.utc)
    started = time.monotonic()
    try:
        source.open()
    except CameraConnectionError as exc:
        report.errors.append(str(exc))
        report.duration_s = time.monotonic() - started
        report.finished_at = datetime.now(timezone.utc)
        return report

    consecutive_failures = 0
    try:
        while time.monotonic() - started < duration_s:
            try:
                frame = source.read()
            except CameraReadError as exc:
                report.failed_reads += 1
                consecutive_failures += 1
                if consecutive_failures == 1:
                    report.errors.append(f"first read failure: {exc}")
                if consecutive_failures >= max_consecutive_failures:
                    report.errors.append(
                        f"feed lost: {max_consecutive_failures} consecutive "
                        "failed reads")
                    break
                time.sleep(0.1)
                continue
            consecutive_failures = 0
            report.frames_received += 1
            if report.frame_width is None:
                report.frame_width = frame.width
                report.frame_height = frame.height
    finally:
        source.close()

    report.duration_s = time.monotonic() - started
    report.finished_at = datetime.now(timezone.utc)
    if report.duration_s > 0:
        report.fps = report.frames_received / report.duration_s
    # A feed is only "OK" if it actually delivered frames throughout:
    # at least one frame and no terminal failure recorded.
    report.ok = report.frames_received > 0 and not any(
        e.startswith("feed lost") for e in report.errors)
    return report
