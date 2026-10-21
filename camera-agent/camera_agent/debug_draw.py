"""Annotated debug images: what the pipeline saw and decided.

Draws the detected screen quad on the original frame and, on the
warped view, every ROI with its extracted value, confidence and
status — rejected readings included (that is the point of a debug
view: failures must be visible, not hidden). Used by calibrate_ocr.py
and by run_ocr.py --debug-dir (latest.jpg, overwritten each cycle).
"""
from __future__ import annotations

import cv2
import numpy as np

from .extractor import ExtractionResult
from .layouts import GROUP_COLORS, Calibration

_STATUS_COLORS = {
    "OK": (80, 220, 80),
    "LOW_CONFIDENCE": (0, 200, 255),
    "MISSING": (160, 160, 160),
    "MALFORMED": (60, 60, 230),
    "IMPLAUSIBLE": (60, 60, 230),
    "INCONSISTENT": (200, 60, 200),
}


def annotate_warped(warped: np.ndarray, result: ExtractionResult,
                    calibration: Calibration | None = None) -> np.ndarray:
    out = warped.copy()
    h, w = out.shape[:2]
    cal = calibration or Calibration()
    if result.layout is None:
        cv2.putText(out, "LAYOUT UNCERTAIN — no readings taken",
                    (24, 40), cv2.FONT_HERSHEY_SIMPLEX, 0.9,
                    (60, 60, 230), 2)
        return out
    by_group = {r.group: r for r in result.readings}
    # Draw EVERY spec — blood pressure has two (systolic/diastolic)
    # sharing one merged reading.
    for spec in cal.rois(result.layout):
        reading = by_group.get(spec.group)
        if reading is None:
            continue
        x0, y0, x1, y1 = spec.pixels(w, h)
        color = _STATUS_COLORS.get(reading.status, (255, 255, 255))
        cv2.rectangle(out, (x0, y0), (x1, y1),
                      GROUP_COLORS.get(spec.group, (255, 255, 255)), 2)
        vals = ", ".join(f"{k}={v:g}" for k, v in reading.values.items())
        conf = (f"{reading.confidence:.0f}%" if reading.confidence is not None
                else "—")
        label = f"{spec.group}: {vals or reading.raw_text!r} " \
                f"[{reading.status} c={conf}]"
        cv2.putText(out, label, (x0 + 4, max(16, y0 - 8)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.52, color, 1,
                    cv2.LINE_AA)
    header = (f"layout={result.layout} "
              f"screen_detected={result.screen_detected}"
              + ("" if result.screen_detected else "  [SCREEN_NOT_FOUND]")
              + f" orientation_corrected="
                f"{result.orientation_corrected}deg")
    cv2.putText(out, header, (16, h - 14), cv2.FONT_HERSHEY_SIMPLEX,
                0.6, (230, 230, 230), 1, cv2.LINE_AA)
    return out


def annotate_frame(frame: np.ndarray, quad: np.ndarray | None) -> np.ndarray:
    out = frame.copy()
    if quad is not None:
        cv2.polylines(out, [quad.astype(int).reshape(-1, 1, 2)], True,
                      (80, 220, 80), 3)
        cv2.putText(out, "screen detected", (20, 34),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.8, (80, 220, 80), 2)
    else:
        cv2.putText(out, "screen NOT detected — full-frame fallback",
                    (20, 34), cv2.FONT_HERSHEY_SIMPLEX, 0.8,
                    (60, 60, 230), 2)
    return out
