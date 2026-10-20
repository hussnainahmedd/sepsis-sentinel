"""The Stage 3 OCR pipeline: camera frame -> typed vital-sign readings.

Flow: rectify the screen (screen.py) -> determine the layout
(layout_detect.py, or an operator-supplied layout) -> for each field
ROI: preprocess -> Tesseract -> parse -> plausibility/consistency
checks -> a FieldReading with an honest status.

Statuses (a reading is only ever one of these):
  OK               parsed, plausible, Tesseract-confident
  LOW_CONFIDENCE   parsed and plausible, but Tesseract confidence < 60
  MISSING          the monitor itself shows no value ("--" / empty)
  MALFORMED        OCR produced text that is not a valid reading
  IMPLAUSIBLE      parsed, but outside physiological ranges
  INCONSISTENT     parsed, but contradicts another field (e.g. MAP vs BP)

Nothing here reads the application's state, talks to the backend, or
fills in a value the camera did not actually see. OCR readings stay a
separate channel from simulator readings (source "CAMERA_OCR").
"""
from __future__ import annotations

from dataclasses import dataclass, field as dc_field
from datetime import datetime, timezone

import cv2
import numpy as np

from . import parsing, validation
from .layout_detect import detect_layout
from .layouts import GROUP_FIELDS, Calibration, RoiSpec
from .ocr_engine import TesseractEngine
from .screen import detect_screen_quad, warp_screen

CONFIDENCE_OK = 60.0

_WHITELISTS = {
    "int": "0123456789",
    "decimal": "0123456789.",
    "bp": "0123456789/|",
    # The normal layout's MAP lives in the "MMHG · MAP 74" unit line.
    "map": "0123456789MAPHG",
}


def _isolate_digit_band(binary_inverted: np.ndarray) -> np.ndarray:
    """Crop to the band of the TALLEST glyph components.

    An ROI often contains the big value plus a small label or unit
    line above/below it. Tesseract's single-line mode garbles two-line
    crops, so keep only the row band spanned by the tallest connected
    components (the digits) — smaller text is excluded geometrically,
    never parsed-and-guessed.
    """
    ink = (binary_inverted < 128).astype(np.uint8)
    count, _, stats, _ = cv2.connectedComponentsWithStats(ink, 8)
    if count <= 1:
        return binary_inverted
    areas = stats[1:, cv2.CC_STAT_AREA]
    heights = stats[1:, cv2.CC_STAT_HEIGHT]
    sizeable = areas > max(12.0, 0.001 * ink.size)
    if not sizeable.any():
        return binary_inverted
    tallest = heights[sizeable].max()
    keep = sizeable & (heights >= 0.55 * tallest)
    if not keep.any():
        return binary_inverted
    ys = stats[1:, cv2.CC_STAT_TOP][keep]
    hs = heights[keep]
    xs = stats[1:, cv2.CC_STAT_LEFT][keep]
    ws = stats[1:, cv2.CC_STAT_WIDTH][keep]
    y0 = max(0, int(ys.min()) - 6)
    y1 = min(ink.shape[0], int((ys + hs).max()) + 6)
    x0 = max(0, int(xs.min()) - 10)
    x1 = min(ink.shape[1], int((xs + ws).max()) + 10)
    if y1 - y0 < 8 or x1 - x0 < 8:
        return binary_inverted
    return binary_inverted[y0:y1, x0:x1]


def preprocess_roi(bgr: np.ndarray, adaptive: bool = False,
                   morph: str | None = None) -> np.ndarray:
    """Prepare one ROI crop for Tesseract: bright digits on black ->
    upscaled, thresholded, inverted (dark text on white), isolated to
    the digit band, padded.

    `morph` optionally reshapes strokes before thresholding:
    "dilate" reconnects a digit bar thinned by blur (the classic
    7 -> 1 loss); "erode" thins ultra-bold digits that Tesseract
    merges or misreads. Different frames favour different variants —
    the extractor tries several and keeps the most confident parse.
    """
    value = np.max(bgr, axis=2)  # digits are bright in >= 1 channel
    h = value.shape[0]
    scale = max(2.0, 110.0 / max(h, 1))
    up = cv2.resize(value, None, fx=scale, fy=scale,
                    interpolation=cv2.INTER_CUBIC)
    if morph == "dilate":
        up = cv2.dilate(up, np.ones((3, 3), np.uint8))
    elif morph == "erode":
        up = cv2.erode(up, np.ones((3, 3), np.uint8))
    up = cv2.GaussianBlur(up, (3, 3), 0)
    if adaptive:
        binary = cv2.adaptiveThreshold(
            up, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            cv2.THRESH_BINARY, 41, 8)
    else:
        _, binary = cv2.threshold(up, 0, 255,
                                  cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    inverted = cv2.bitwise_not(binary)  # digits were bright -> now dark
    banded = _isolate_digit_band(inverted)
    padded = cv2.copyMakeBorder(banded, 14, 14, 14, 14,
                                cv2.BORDER_CONSTANT, value=255)
    return padded


@dataclass
class FieldReading:
    group: str
    values: dict[str, float]          # scalar field -> value (may be {})
    raw_text: str
    confidence: float | None
    status: str                       # see module docstring
    detail: str = ""


@dataclass
class ExtractionResult:
    layout: str | None
    layout_confidence: float
    screen_detected: bool
    captured_at: datetime
    frame_source: str
    readings: list[FieldReading] = dc_field(default_factory=list)
    flags: list[str] = dc_field(default_factory=list)

    def values(self) -> dict[str, float]:
        """All parsed scalar values (any status) keyed by field."""
        out: dict[str, float] = {}
        for r in self.readings:
            out.update(r.values)
        return out

    def ok_values(self) -> dict[str, float]:
        out: dict[str, float] = {}
        for r in self.readings:
            if r.status == "OK":
                out.update(r.values)
        return out

    def to_observation(self) -> dict:
        """Normalized, typed observation — the Stage 4 ingest shape.

        Includes units, per-field status/quality, the layout used and
        the agent capture time. Contains NO value for fields that were
        not actually read.
        """
        fields: dict[str, dict] = {}
        for r in self.readings:
            units = GROUP_FIELDS[r.group]
            for name, unit in units.items():
                fields[name] = {
                    "value": r.values.get(name),
                    "unit": unit,
                    "status": r.status,
                    "confidence": r.confidence,
                }
        return {
            "timestamp": self.captured_at.isoformat(),
            "source": "CAMERA_OCR",
            "frame_source": self.frame_source,
            "layout": self.layout,
            "screen_detected": self.screen_detected,
            "fields": fields,
            "flags": list(self.flags),
        }


class VitalSignExtractor:
    def __init__(self, engine: TesseractEngine,
                 calibration: Calibration | None = None):
        self.engine = engine
        self.calibration = calibration or Calibration()

    # -- public ----------------------------------------------------

    def extract(self, image: np.ndarray, layout: str | None = None,
                frame_source: str = "unknown",
                captured_at: datetime | None = None) -> ExtractionResult:
        captured_at = captured_at or datetime.now(timezone.utc)
        quad = detect_screen_quad(image)
        warped, detected = warp_screen(image, quad)

        layout_conf = 1.0
        if layout is None:
            layout, layout_conf = detect_layout(warped)
            if layout is None:
                return ExtractionResult(
                    layout=None, layout_confidence=layout_conf,
                    screen_detected=detected, captured_at=captured_at,
                    frame_source=frame_source, readings=[],
                    flags=["LAYOUT_UNCERTAIN"])
        result = ExtractionResult(
            layout=layout, layout_confidence=layout_conf,
            screen_detected=detected, captured_at=captured_at,
            frame_source=frame_source)

        specs = self.calibration.rois(layout)
        for spec in specs:
            result.readings.append(self._read_field(warped, spec))

        self._apply_consistency(result)
        return result

    # -- internals -------------------------------------------------

    def _read_field(self, warped: np.ndarray, spec: RoiSpec) -> FieldReading:
        reading = self._read_field_once(warped, spec)
        if reading.status != "OK":
            # Rescue pass: warp jitter can push a digit just outside
            # the nominal ROI (the classic lost leading glyph). Retry
            # once with the box grown 30% about its centre, and keep
            # the rescue only when it is strictly better — an OK, or
            # any parsed values where the base read had none.
            from .layouts import RoiAdjust
            grown = RoiAdjust(dx=0.0, dy=0.0, scale=1.3).apply(spec)
            retry = self._read_field_once(warped, grown)
            if retry.status == "OK" or (
                    not reading.values and retry.values):
                retry.detail = ("expanded-ROI retry: "
                                + retry.detail).strip()
                return retry
        return reading

    def _read_field_once(self, warped: np.ndarray,
                         spec: RoiSpec) -> FieldReading:
        h, w = warped.shape[:2]
        x0, y0, x1, y1 = spec.pixels(w, h)
        crop = warped[y0:y1, x0:x1]
        if crop.size == 0:
            return FieldReading(spec.group, {}, "", None, "MISSING",
                                "empty ROI")
        whitelist = _WHITELISTS[spec.kind]
        # Try several preprocessing variants and keep the MOST
        # CONFIDENT parse — first-parse-wins was demonstrably worse
        # (a fast wrong read like "74"->"14" beat the slower correct
        # one). Early-exit only on a very confident parse.
        variants = ((False, None, 7), (False, None, 8), (True, None, 7),
                    (False, "dilate", 7), (False, "erode", 8))
        best_parsed: tuple | None = None  # (Parsed, text, confidence)
        best_text, best_conf = "", None
        missing_seen = False
        for adaptive, morph, psm in variants:
            processed = preprocess_roi(crop, adaptive=adaptive, morph=morph)
            ocr = self.engine.read(processed, whitelist, psm=psm)
            if ocr.text.strip():
                if best_conf is None or (ocr.confidence or 0) > best_conf:
                    best_text, best_conf = ocr.text, ocr.confidence
            if parsing.is_missing_text(ocr.text):
                missing_seen = True
                continue
            parsed = parsing.parse_group(spec.kind, spec.group, ocr.text)
            if parsed is None:
                continue
            conf = ocr.confidence or 0.0
            if best_parsed is None or conf > (best_parsed[2] or 0.0):
                best_parsed = (parsed, ocr.text, ocr.confidence)
            if conf >= 92:
                break
        if best_parsed is None:
            if missing_seen and not best_text.strip():
                return FieldReading(spec.group, {}, best_text, best_conf,
                                    "MISSING", "monitor shows no value")
            status = ("MISSING" if parsing.is_missing_text(best_text)
                      else "MALFORMED")
            return FieldReading(spec.group, {}, best_text, best_conf,
                                status, "no valid reading in OCR text")
        parsed, best_text, best_conf = best_parsed
        # Plausibility per scalar value.
        for name, value in parsed.values.items():
            problem = validation.check_value(name, value)
            if problem:
                return FieldReading(spec.group, dict(parsed.values),
                                    best_text, best_conf, "IMPLAUSIBLE",
                                    problem)
        status = "OK"
        detail = parsed.note
        if best_conf is not None and best_conf < CONFIDENCE_OK:
            status = "LOW_CONFIDENCE"
            detail = (detail + f" tesseract confidence {best_conf:.0f} "
                      f"< {CONFIDENCE_OK:.0f}").strip()
        return FieldReading(spec.group, dict(parsed.values), best_text,
                            best_conf, status, detail)

    def _apply_consistency(self, result: ExtractionResult) -> None:
        values = result.values()
        issues = validation.check_consistency(values)
        for reading in result.readings:
            if not reading.values:
                continue
            hit = [f for f in reading.values if f in issues]
            if hit:
                if reading.status in ("OK", "LOW_CONFIDENCE"):
                    reading.status = "INCONSISTENT"
                    reading.detail = (reading.detail + " " +
                                      issues[hit[0]]).strip()
                continue
            # Corroboration: the normal layout's MAP is tiny print and
            # often low-confidence, but it is read from a DIFFERENT
            # region than the BP digits — if the two independent reads
            # agree, the MAP value is trustworthy despite the token
            # confidence.
            if (reading.group == "map"
                    and reading.status == "LOW_CONFIDENCE"
                    and "systolic_bp" in values
                    and "diastolic_bp" in values):
                reading.status = "OK"
                reading.detail = (reading.detail +
                                  " corroborated by BP-derived MAP").strip()
