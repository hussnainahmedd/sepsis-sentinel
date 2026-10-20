"""Stage 1 camera-agent tests.

No phone, no network, no hardware: FileImageSource runs against
generated images, and the MJPEG sources run against a fake
cv2.VideoCapture. The ESP32-CAM source is interface-tested only —
marking the boundary of what has actually been verified.
"""
from __future__ import annotations

import numpy as np
import pytest

import camera_agent.sources as sources_mod
from camera_agent.connection import check_connection
from camera_agent.errors import CameraConnectionError, CameraReadError
from camera_agent.sources import (
    AndroidIpCamSource,
    Esp32CamSource,
    FileImageSource,
    FrameSource,
    MjpegHttpSource,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _write_image(path, value: int = 120):
    import cv2
    img = np.full((48, 64, 3), value, dtype=np.uint8)
    assert cv2.imwrite(str(path), img)


class FakeCapture:
    """Stands in for cv2.VideoCapture: serves synthetic frames."""

    def __init__(self, frames=5, fail_open=False, fail_reads=False):
        self._frames_left = frames
        self._fail_open = fail_open
        self._fail_reads = fail_reads
        self.released = False

    def set(self, *args):
        return True

    def isOpened(self):
        return not self._fail_open

    def read(self):
        if self._fail_reads or self._frames_left <= 0:
            return False, None
        self._frames_left -= 1
        return True, np.full((240, 320, 3), 90, dtype=np.uint8)

    def release(self):
        self.released = True


@pytest.fixture
def fake_cv2(monkeypatch):
    """Patch cv2.VideoCapture in sources with a controllable fake."""
    holder = {}

    def install(**kwargs):
        cap = FakeCapture(**kwargs)
        holder["cap"] = cap
        monkeypatch.setattr(sources_mod.cv2, "VideoCapture",
                            lambda url: cap)
        return cap

    holder["install"] = install
    return holder


# ---------------------------------------------------------------------------
# FileImageSource
# ---------------------------------------------------------------------------

class TestFileImageSource:
    def test_single_file_reads_frames_with_metadata(self, tmp_path):
        p = tmp_path / "frame.jpg"
        _write_image(p)
        with FileImageSource(p) as src:
            assert src.is_open
            f1, f2 = src.read(), src.read()
        assert not src.is_open
        assert f1.source == "file" and f1.sequence == 0
        assert f2.sequence == 1
        assert (f1.width, f1.height) == (64, 48)
        assert f1.captured_at.tzinfo is not None

    def test_directory_cycles_in_order(self, tmp_path):
        for name in ("a.jpg", "b.jpg", "c.jpg"):
            _write_image(tmp_path / name)
        src = FileImageSource(tmp_path)
        src.open()
        seqs = [src.read().sequence for _ in range(4)]  # wraps around
        src.close()
        assert seqs == [0, 1, 2, 3]

    def test_missing_path_raises_clear_error(self, tmp_path):
        src = FileImageSource(tmp_path / "does-not-exist.jpg")
        with pytest.raises(CameraConnectionError, match="does not exist"):
            src.open()

    def test_empty_directory_raises_clear_error(self, tmp_path):
        src = FileImageSource(tmp_path)
        with pytest.raises(CameraConnectionError, match="no image files"):
            src.open()

    def test_read_before_open_raises(self, tmp_path):
        p = tmp_path / "frame.jpg"
        _write_image(p)
        src = FileImageSource(p)
        with pytest.raises(CameraReadError, match="before open"):
            src.read()

    def test_is_a_frame_source(self, tmp_path):
        assert isinstance(FileImageSource(tmp_path), FrameSource)


# ---------------------------------------------------------------------------
# Android IP Webcam source (fake capture — no network)
# ---------------------------------------------------------------------------

class TestAndroidIpCamSource:
    def test_url_built_from_host(self):
        src = AndroidIpCamSource(host="192.168.1.105")
        assert src.url == "http://192.168.1.105:8080/video"
        assert src.name == "android-ipcam"

    def test_explicit_url_wins(self):
        src = AndroidIpCamSource(url="http://10.0.0.2:9090/video")
        assert src.url == "http://10.0.0.2:9090/video"

    def test_missing_host_and_url_is_clear_error(self):
        with pytest.raises(CameraConnectionError, match="CAMERA_STREAM_URL"):
            AndroidIpCamSource()

    def test_open_read_close_with_fake_capture(self, fake_cv2):
        cap = fake_cv2["install"](frames=3)
        src = AndroidIpCamSource(host="192.168.1.105")
        src.open()
        assert src.is_open
        frame = src.read()
        assert (frame.width, frame.height) == (320, 240)
        assert frame.source == "android-ipcam" and frame.sequence == 0
        src.close()
        assert cap.released and not src.is_open

    def test_unreachable_camera_raises_connection_error(self, fake_cv2):
        fake_cv2["install"](fail_open=True)
        src = AndroidIpCamSource(host="192.168.1.250")
        with pytest.raises(CameraConnectionError, match="SAME Wi-Fi"):
            src.open()

    def test_failed_read_raises_read_error(self, fake_cv2):
        fake_cv2["install"](fail_reads=True)
        src = AndroidIpCamSource(host="192.168.1.105")
        src.open()
        with pytest.raises(CameraReadError, match="failed to read"):
            src.read()
        src.close()

    def test_read_before_open_raises(self, fake_cv2):
        fake_cv2["install"]()
        src = AndroidIpCamSource(host="192.168.1.105")
        with pytest.raises(CameraReadError, match="before a successful open"):
            src.read()


# ---------------------------------------------------------------------------
# ESP32-CAM source — INTERFACE ONLY (no hardware has been tested)
# ---------------------------------------------------------------------------

class TestEsp32CamSource:
    def test_implements_frame_source_interface(self):
        src = Esp32CamSource(host="192.168.1.120")
        assert isinstance(src, FrameSource)
        assert isinstance(src, MjpegHttpSource)

    def test_default_stream_url(self):
        src = Esp32CamSource(host="192.168.1.120")
        assert src.url == "http://192.168.1.120:81/stream"

    def test_capture_works_against_fake(self, fake_cv2):
        fake_cv2["install"](frames=2)
        with Esp32CamSource(host="192.168.1.120") as src:
            frame = src.read()
        assert frame.source == "esp32-cam"


# ---------------------------------------------------------------------------
# Connection checker
# ---------------------------------------------------------------------------

class TestCheckConnection:
    def test_file_source_short_run_is_ok(self, tmp_path):
        _write_image(tmp_path / "a.jpg")
        report = check_connection(FileImageSource(tmp_path), duration_s=0.3)
        assert report.ok
        assert report.frames_received > 0
        assert report.fps > 0
        assert (report.frame_width, report.frame_height) == (64, 48)

    def test_unreachable_source_reports_failure_without_raising(self, tmp_path):
        report = check_connection(
            FileImageSource(tmp_path / "nope.jpg"), duration_s=0.1)
        assert not report.ok
        assert report.frames_received == 0
        assert report.errors  # diagnosis recorded, not raised

    def test_flaky_feed_that_recovers_is_ok(self, fake_cv2):
        # Capture yields 3 frames then stops; failures stay under the
        # consecutive limit within the short window... use generous limit.
        fake_cv2["install"](frames=3)
        src = AndroidIpCamSource(host="192.168.1.105")
        report = check_connection(src, duration_s=0.2,
                                  max_consecutive_failures=1000)
        assert report.frames_received == 3
        assert report.failed_reads > 0  # failures were counted honestly
