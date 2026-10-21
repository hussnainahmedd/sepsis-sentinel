"""Interchangeable camera frame sources.

The whole V2 pipeline (OCR, validation, backend ingest) depends ONLY on
the `FrameSource` interface and the `Frame` dataclass below — never on a
specific camera. Swapping the OnePlus 8 / IP Webcam for an ESP32-CAM
later means adding one new `FrameSource` subclass; nothing else in the
system changes.

Sources implemented:
  * AndroidIpCamSource — OnePlus 8 running the free IP Webcam app
    (MJPEG stream over the local Wi-Fi). Primary demo camera.
  * Esp32CamSource     — ESP32-CAM (CameraWebServer sketch, MJPEG on
    port 81). Interface prepared and unit-tested with a fake capture;
    NOT yet tested against real hardware.
  * FileImageSource    — reads image files from disk. Used by the
    automated tests and for offline development without a phone.

Frames are never modified, stored, or sent anywhere by this module.
"""
from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np

from .errors import CameraConnectionError, CameraReadError

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".bmp"}


@dataclass
class Frame:
    """One captured frame plus provenance metadata."""

    image: np.ndarray            # BGR image as delivered by OpenCV
    captured_at: datetime        # timezone-aware UTC capture time
    source: str                  # name of the FrameSource that produced it
    sequence: int                # 0-based per-source frame counter

    @property
    def width(self) -> int:
        return int(self.image.shape[1])

    @property
    def height(self) -> int:
        return int(self.image.shape[0])


class FrameSource(ABC):
    """Abstract camera. Lifecycle: open() -> read()* -> close().

    Implementations must raise CameraConnectionError from open() when
    the camera is unreachable, and CameraReadError from read() when a
    frame cannot be obtained. No other exception types may escape.
    """

    name: str = "unknown"

    @abstractmethod
    def open(self) -> None:
        """Connect to the camera. Raises CameraConnectionError."""

    @abstractmethod
    def read(self) -> Frame:
        """Return the next frame. Raises CameraReadError."""

    @abstractmethod
    def close(self) -> None:
        """Release the camera. Safe to call more than once."""

    @property
    @abstractmethod
    def is_open(self) -> bool:
        """True between a successful open() and close()."""

    def __enter__(self) -> "FrameSource":
        self.open()
        return self

    def __exit__(self, *exc) -> None:
        self.close()


class MjpegHttpSource(FrameSource):
    """Base class for cameras that serve an MJPEG stream over HTTP.

    Both IP Webcam (Android) and the ESP32-CAM CameraWebServer sketch
    speak this protocol, so the capture logic lives here once.
    """

    def __init__(self, url: str, name: str, open_timeout_s: float = 10.0):
        if not url:
            raise CameraConnectionError(
                f"{name}: no stream URL configured. Set CAMERA_STREAM_URL "
                "or pass the camera's address explicitly.")
        self.url = url
        self.name = name
        self.open_timeout_s = open_timeout_s
        self._cap: cv2.VideoCapture | None = None
        self._sequence = 0

    def open(self) -> None:
        cap = cv2.VideoCapture(self.url)
        try:
            cap.set(cv2.CAP_PROP_OPEN_TIMEOUT_MSEC,
                    int(self.open_timeout_s * 1000))
        except Exception:
            pass  # timeout property unsupported on some backends; harmless
        if not cap.isOpened():
            cap.release()
            raise CameraConnectionError(
                f"{self.name}: could not open stream at {self.url}. "
                "Check: (1) phone and laptop are on the SAME Wi-Fi network, "
                "(2) the camera app/server is running, (3) the IP address "
                "is correct, (4) Windows Firewall is not blocking Python.")
        self._cap = cap
        self._sequence = 0

    def read(self) -> Frame:
        if self._cap is None or not self._cap.isOpened():
            raise CameraReadError(
                f"{self.name}: read() called before a successful open().")
        ok, image = self._cap.read()
        if not ok or image is None:
            raise CameraReadError(
                f"{self.name}: failed to read a frame from {self.url}. "
                "The stream may have stalled or the camera disconnected.")
        frame = Frame(image=image,
                      captured_at=datetime.now(timezone.utc),
                      source=self.name,
                      sequence=self._sequence)
        self._sequence += 1
        return frame

    def close(self) -> None:
        if self._cap is not None:
            self._cap.release()
            self._cap = None

    @property
    def is_open(self) -> bool:
        return self._cap is not None and self._cap.isOpened()


class AndroidIpCamSource(MjpegHttpSource):
    """OnePlus 8 running the free 'IP Webcam' Android app.

    In IP Webcam: scroll down and tap "Start server". The app shows the
    stream address, e.g. http://192.168.1.105:8080 — the MJPEG stream
    itself lives at <address>/video.

    Pass either a full stream URL (url=...) or just the phone's host
    (host="192.168.1.105", port=8080). If the app has a username/password
    set, embed it in the URL (http://user:pass@192.168.1.105:8080/video)
    and supply it via the CAMERA_STREAM_URL environment variable — never
    hard-code credentials in source files.
    """

    def __init__(self, url: str | None = None, host: str | None = None,
                 port: int = 8080, open_timeout_s: float = 10.0):
        if url is None:
            if not host:
                raise CameraConnectionError(
                    "android-ipcam: provide either url= or host=. "
                    "Set CAMERA_STREAM_URL or CAMERA_HOST in the environment.")
            url = f"http://{host}:{port}/video"
        super().__init__(url=url, name="android-ipcam",
                         open_timeout_s=open_timeout_s)


class Esp32CamSource(MjpegHttpSource):
    """ESP32-CAM running the CameraWebServer example sketch.

    PREPARED INTERFACE — not yet tested against real hardware.
    The stock sketch serves the MJPEG stream at http://<ip>:81/stream
    and a single capture at http://<ip>/capture. Because it speaks the
    same MJPEG-over-HTTP protocol as IP Webcam, it reuses
    MjpegHttpSource unchanged; only the default address differs. When
    the hardware arrives, verification = run check_camera.py against it.
    """

    def __init__(self, url: str | None = None, host: str | None = None,
                 port: int = 81, open_timeout_s: float = 10.0):
        if url is None:
            if not host:
                raise CameraConnectionError(
                    "esp32-cam: provide either url= or host=. "
                    "Set CAMERA_STREAM_URL or CAMERA_HOST in the environment.")
            url = f"http://{host}:{port}/stream"
        super().__init__(url=url, name="esp32-cam",
                         open_timeout_s=open_timeout_s)


class FileImageSource(FrameSource):
    """Reads still images from disk — for tests and offline development.

    `path` may be a single image file (returned on every read) or a
    directory (images cycle in filename order). With pace_fps set, reads
    are throttled to simulate a live camera rate.
    """

    name = "file"

    def __init__(self, path: str | Path, pace_fps: float | None = None):
        self.path = Path(path)
        self.pace_fps = pace_fps
        self._images: list[Path] = []
        self._index = 0
        self._sequence = 0
        self._opened = False
        self._last_read_at: float | None = None

    def open(self) -> None:
        if not self.path.exists():
            raise CameraConnectionError(
                f"file: path does not exist: {self.path}")
        if self.path.is_dir():
            self._images = sorted(
                p for p in self.path.iterdir()
                if p.suffix.lower() in IMAGE_SUFFIXES)
            if not self._images:
                raise CameraConnectionError(
                    f"file: no image files ({', '.join(sorted(IMAGE_SUFFIXES))}) "
                    f"found in directory: {self.path}")
        else:
            if self.path.suffix.lower() not in IMAGE_SUFFIXES:
                raise CameraConnectionError(
                    f"file: unsupported image type: {self.path.suffix} "
                    f"({self.path})")
            self._images = [self.path]
        self._index = 0
        self._sequence = 0
        self._opened = True

    def read(self) -> Frame:
        if not self._opened:
            raise CameraReadError("file: read() called before open().")
        if self.pace_fps:
            now = time.monotonic()
            if self._last_read_at is not None:
                wait = (1.0 / self.pace_fps) - (now - self._last_read_at)
                if wait > 0:
                    time.sleep(wait)
            self._last_read_at = time.monotonic()
        image_path = self._images[self._index % len(self._images)]
        self._index += 1
        image = cv2.imread(str(image_path))
        if image is None:
            raise CameraReadError(
                f"file: OpenCV could not decode image: {image_path}")
        frame = Frame(image=image,
                      captured_at=datetime.now(timezone.utc),
                      source=self.name,
                      sequence=self._sequence)
        self._sequence += 1
        return frame

    def close(self) -> None:
        self._opened = False

    @property
    def is_open(self) -> bool:
        return self._opened
