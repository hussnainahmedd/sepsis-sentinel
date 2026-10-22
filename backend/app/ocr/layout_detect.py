"""Decide which monitor layout a warped screen image shows.

NORMAL_MONITOR is the primary Stage 3 target; OCR_MODE is the
optional fixed grid. Detection must never silently guess: it returns
(layout, confidence) and the caller asks the operator when confidence
is low (the extractor reports LAYOUT_UNCERTAIN and extracts nothing).

Method — structural features of the canonical warped image, in
decreasing order of decisiveness (all measured on real camera
frames + synthetic renders; the previous bright-density zones were
defeated by the real monitor's dense plethysmograph waveform,
which fills a zone like a digit block):

  1. WAVEFORM TRACES (NORMAL only): very wide, thin, sparse bright
     components in the middle band — the ECG / pleth / respiration
     traces. A horizontal close rejoins fragments that blur/JPEG
     broke. The OCR grid has no waveforms, so one solid trace (or
     two weaker ones at a lower threshold) settles it.
  2. RIGHT VALUE COLUMN (NORMAL only): the normal layout prints its
     HR / SpO2 / RESP values in a column at hull x 0.75-0.92. The
     OCR grid's right-column values never reach that strip, so
     digit-shaped components there vote NORMAL.
  3. LEFT-COLUMN DIGIT BLOCKS (OCR only): the OCR grid's left tiles
     (HEART RATE, BLOOD PRESSURE) hold fat digit groups in two probe
     zones where the normal layout has only waveform traces and
     small labels. (The normal layout's QRS spike clusters can mimic
     a few digit-like components there — which is why this vote is
     only consulted after the two NORMAL tests above fail.)
"""
from __future__ import annotations

import cv2
import numpy as np

from .layouts import NORMAL_MONITOR, OCR_MODE

# OCR grid left-column value zones (hull fractions).
_ZONE_Q = (0.06, 0.22, 0.30, 0.34)   # HEART RATE digits
_ZONE_P = (0.06, 0.51, 0.30, 0.65)   # BLOOD PRESSURE digits
# NORMAL_MONITOR right value column.
_ZONE_R = (0.72, 0.18, 0.97, 0.80)


def _components(img: np.ndarray, threshold: int) -> np.ndarray:
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    _, mask = cv2.threshold(gray, threshold, 255, cv2.THRESH_BINARY)
    _, _, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
    return stats[1:] if len(stats) > 1 else np.zeros((0, 5))


def _is_digit_like(w: int, h: int, area: int) -> bool:
    """Tall, filled, digit-sized component (canonical 1280x720)."""
    return (h >= 26 and 9 <= w <= 150 and area > 250
            and area / max(w * h, 1) > 0.22)


def _digit_like_count(img: np.ndarray,
                      zone: tuple[float, float, float, float]) -> int:
    height, width = img.shape[:2]
    x0, y0, x1, y1 = (int(zone[0] * width), int(zone[1] * height),
                      int(zone[2] * width), int(zone[3] * height))
    crop = img[y0:y1, x0:x1]
    if crop.size == 0:
        return 0
    return sum(1 for x, y, w, h, a in _components(crop, 110)
               if _is_digit_like(w, h, a))


def _trace_count(img: np.ndarray, threshold: int) -> int:
    """Wide, thin, sparse components in the middle band = waveforms.

    The band excludes the header/banner stack (top) and the bottom
    tile row, where both layouts carry text and digits instead.
    """
    height, width = img.shape[:2]
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    _, mask = cv2.threshold(gray, threshold, 255, cv2.THRESH_BINARY)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE,
                            np.ones((3, 31), np.uint8))
    _, _, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
    count = 0
    for x, y, w, h, a in stats[1:]:
        cy = y + h / 2
        if not (0.15 * height <= cy <= 0.82 * height):
            continue
        if (w >= 0.30 * width and h <= 0.22 * height
                and a / max(w * h, 1) <= 0.35):
            count += 1
    return count


def detect_layout(warped: np.ndarray) -> tuple[str | None, float]:
    """Return (layout or None, confidence 0..1).

    None means uncertain — the caller must ask the operator (the CLI
    --layout flag) instead of guessing.
    """
    # 1) Waveform traces: only the normal monitor has them. Bright
    # traces are decisive at the standard threshold; at a lower
    # threshold (degraded frames) demand two, so a single merged
    # digit-row fragment cannot impersonate a waveform.
    traces = _trace_count(warped, 110)
    if traces >= 1:
        return NORMAL_MONITOR, min(1.0, 0.7 + 0.1 * traces)
    if _trace_count(warped, 85) >= 2:
        return NORMAL_MONITOR, 0.75
    # 2) Right value column: only the normal monitor prints values
    # in the far-right strip.
    if _digit_like_count(warped, _ZONE_R) >= 3:
        return NORMAL_MONITOR, 0.8
    # 3) Left-column digit blocks: the OCR grid's signature.
    digits = (_digit_like_count(warped, _ZONE_Q)
              + _digit_like_count(warped, _ZONE_P))
    if digits >= 4:
        return OCR_MODE, min(1.0, 0.6 + 0.06 * digits)
    if digits == 0:
        return None, 0.3  # blank/dark screen — genuinely uncertain
    return None, 0.45     # mixed evidence — do not guess
