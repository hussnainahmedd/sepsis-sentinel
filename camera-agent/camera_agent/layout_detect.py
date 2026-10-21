"""Decide which monitor layout a warped screen image shows.

NORMAL_MONITOR is the primary Stage 3 target; OCR_MODE is the
optional fixed grid. Detection must never silently guess: it returns
(layout, confidence) and the caller asks the operator when confidence
is low (the extractor reports LAYOUT_UNCERTAIN and extracts nothing).

Method — bright-pixel density in two discriminating zones of the
canonical warped CARD image:
  * Zone A (centre-top, the OCR grid's SpO2 value area): OCR_MODE has
    a fat digit block there; NORMAL_MONITOR has only a thin waveform
    trace crossing it.
  * Zone B (left-bottom, the OCR grid's RESP RATE value area): same
    idea — digits in OCR_MODE, a thin trace in NORMAL_MONITOR. (The
    right-bottom was rejected as a zone: the normal layout's own RR
    value tile sits there and votes the wrong way.)
Fat digits cover ~7-11% of their zone; a 2px waveform trace covers
~1%. If both zones are near-empty the screen is blank/dark and the
layout is genuinely uncertain.
"""
from __future__ import annotations

import cv2
import numpy as np

from .layouts import NORMAL_MONITOR, OCR_MODE

_ZONE_A = (0.355, 0.187, 0.672, 0.410)   # OCR grid: SpO2 value zone
_ZONE_B = (0.000, 0.640, 0.318, 0.820)   # OCR grid: RESP RATE value zone

_DIGIT_DENSITY = 0.042   # above this a zone is "digit block present"
_TRACE_DENSITY = 0.036   # below this a zone holds at most a thin trace


def _density(bright: np.ndarray, zone: tuple[float, float, float, float],
             w: int, h: int) -> float:
    x0, y0, x1, y1 = (int(zone[0] * w), int(zone[1] * h),
                      int(zone[2] * w), int(zone[3] * h))
    region = bright[y0:y1, x0:x1]
    if region.size == 0:
        return 0.0
    return float(np.count_nonzero(region)) / region.size


def detect_layout(warped: np.ndarray) -> tuple[str | None, float]:
    """Return (layout or None, confidence 0..1).

    None means uncertain — the caller must ask the operator (the CLI
    --layout flag) instead of guessing.
    """
    h, w = warped.shape[:2]
    value = cv2.cvtColor(warped, cv2.COLOR_BGR2HSV)[:, :, 2]
    bright = value > 140  # digits/traces are 200+; glare veils stay below
    da = _density(bright, _ZONE_A, w, h)
    db = _density(bright, _ZONE_B, w, h)
    digit_votes = int(da > _DIGIT_DENSITY) + int(db > _DIGIT_DENSITY)
    trace_votes = int(da < _TRACE_DENSITY) + int(db < _TRACE_DENSITY)
    if digit_votes == 2:
        conf = min(1.0, 0.55 + 2.5 * min(da, db))
        return OCR_MODE, conf
    if trace_votes == 2:
        conf = min(1.0, 0.55 + 6.0 * max(0.0, _TRACE_DENSITY - max(da, db)))
        return NORMAL_MONITOR, conf
    if digit_votes == 0 and trace_votes == 0:
        return None, 0.3  # mixed evidence — do not guess
    return None, 0.45
