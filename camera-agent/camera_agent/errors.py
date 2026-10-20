"""Camera errors with operator-readable messages.

Every failure in the camera layer raises one of these (never a raw
OpenCV or socket exception), so the CLI and later stages can print a
clear diagnosis instead of a traceback.
"""
from __future__ import annotations


class CameraError(Exception):
    """Base class for all camera-agent errors."""


class CameraConnectionError(CameraError):
    """The camera could not be reached or opened at all.

    Typical causes: phone and laptop on different Wi-Fi networks,
    IP Webcam not running, wrong IP address, firewall blocking.
    """


class CameraReadError(CameraError):
    """The camera opened but a frame could not be read.

    A single failed read is often transient (network jitter); the
    connection checker tolerates a bounded number in a row before
    declaring the feed lost.
    """


class OcrError(CameraError):
    """Base class for OCR pipeline failures (Stage 3)."""


class OcrUnavailableError(OcrError):
    """The Tesseract OCR binary is not installed or not on PATH.

    The agent never falls back to guessing readings when OCR is
    unavailable — it fails loudly with installation instructions.
    """
