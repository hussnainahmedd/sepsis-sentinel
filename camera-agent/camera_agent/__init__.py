"""SEPSIS SENTINEL camera agent — local camera layer (Stage 1).

Runs on the demo laptop. Captures frames from an interchangeable
FrameSource (Android IP Webcam now, ESP32-CAM later, files for tests).
Later stages add OCR and backend ingest on top of this layer.
"""
from .errors import CameraConnectionError, CameraError, CameraReadError
from .sources import (
    AndroidIpCamSource,
    Esp32CamSource,
    FileImageSource,
    Frame,
    FrameSource,
    MjpegHttpSource,
)

__all__ = [
    "AndroidIpCamSource",
    "CameraConnectionError",
    "CameraError",
    "CameraReadError",
    "Esp32CamSource",
    "FileImageSource",
    "Frame",
    "FrameSource",
    "MjpegHttpSource",
]
