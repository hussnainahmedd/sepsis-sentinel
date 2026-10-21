"""Locate the monitor's bright content in a camera frame and rectify.

The camera looks at a laptop screen at an angle, so vital-sign
regions cannot be cropped from the raw frame directly. This module
rectifies the frame into a canonical 1280x720 image whose reference
is the monitor's bright CONTENT (digits, waveforms, labels): the
minimum-area rectangle enclosing it.

Why content, and why a fitted rectangle: the screen is mostly black,
so its physical edges are nearly invisible in a dim room, and the
card's 1px border is thinner than camera blur. The bright content
spans the card almost edge to edge in a stable pattern (header text
top, unit lines bottom, waveform labels left, header status text
right), so its extent is a repeatable reference. A fitted RECTANGLE
is used rather than the four extreme content points on purpose:
extremes are individual glyphs (the footer's corner, one tile's
last digit), and a quad through them shears the image — digits lean
and break. A rectangle fit keeps digits upright; its uniform scale
error is absorbed by generous ROIs and the calibration nudges
(calibration.json). For the near-frontal camera angles of the demo
this approximation is well within tolerance.

If the content is implausible (too small, wrong aspect), the
function returns None and the caller falls back to the full frame
(manual alignment); the extraction result records
screen_detected=False so the operator knows the geometry is
unverified.
"""
from __future__ import annotations

import cv2
import numpy as np

CANONICAL_W = 1280
CANONICAL_H = 720

# Bright-content threshold: digits/waveforms/labels are V>=150; the
# dim page footer (~89) and card border (~45) stay below this, so the
# reference tracks the monitor content, not the page furniture.
_CONTENT_THRESHOLD = 110


def content_mask(image: np.ndarray) -> np.ndarray:
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    _, mask = cv2.threshold(gray, _CONTENT_THRESHOLD, 255,
                            cv2.THRESH_BINARY)
    return mask


def _order_corners(pts: np.ndarray) -> np.ndarray:
    """Order 4 points as top-left, top-right, bottom-right, bottom-left."""
    pts = pts.reshape(4, 2).astype(np.float32)
    s = pts.sum(axis=1)
    d = np.diff(pts, axis=1).ravel()
    return np.array([
        pts[np.argmin(s)],   # tl: smallest x+y
        pts[np.argmin(d)],   # tr: smallest y-x
        pts[np.argmax(s)],   # br: largest x+y
        pts[np.argmax(d)],   # bl: largest y-x
    ], dtype=np.float32)


def _content_quad(mask: np.ndarray) -> np.ndarray | None:
    """Minimum-area rectangle around all bright content, as a quad."""
    points = cv2.findNonZero(mask)
    if points is None or len(points) < 200:
        return None
    rect = cv2.minAreaRect(points)
    box = cv2.boxPoints(rect)
    return _order_corners(box)


def _plausible(quad: np.ndarray, frame_w: int, frame_h: int) -> bool:
    area = cv2.contourArea(quad.reshape(-1, 1, 2))
    if area < 0.15 * frame_w * frame_h:
        return False
    (tl, tr, br, bl) = quad
    width = max(np.linalg.norm(tr - tl), np.linalg.norm(br - bl))
    height = max(np.linalg.norm(bl - tl), np.linalg.norm(br - tr))
    if height <= 0:
        return False
    return 1.15 <= width / height <= 2.4


def detect_screen_quad(image: np.ndarray) -> np.ndarray | None:
    """Return the content reference quad (tl, tr, br, bl) or None."""
    frame_h, frame_w = image.shape[:2]
    quad = _content_quad(content_mask(image))
    if quad is None or not _plausible(quad, frame_w, frame_h):
        return None
    return quad


def warp_screen(image: np.ndarray,
                quad: np.ndarray | None) -> tuple[np.ndarray, bool]:
    """Warp the content quad to the canonical 1280x720 image.

    Returns (warped, detected). With quad=None the full frame is
    resized instead (manual-alignment fallback).
    """
    if quad is None:
        resized = cv2.resize(image, (CANONICAL_W, CANONICAL_H),
                             interpolation=cv2.INTER_AREA)
        return resized, False
    dst = np.array([[0, 0], [CANONICAL_W - 1, 0],
                    [CANONICAL_W - 1, CANONICAL_H - 1],
                    [0, CANONICAL_H - 1]], dtype=np.float32)
    matrix = cv2.getPerspectiveTransform(quad.astype(np.float32), dst)
    warped = cv2.warpPerspective(image, matrix, (CANONICAL_W, CANONICAL_H))
    return warped, True
