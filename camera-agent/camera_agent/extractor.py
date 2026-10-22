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
from .layouts import (GROUP_FIELDS, OCR_DIGIT_BANDS, OCR_MODE,
                      Calibration, RoiSpec)
from .ocr_engine import TesseractEngine
from .screen import detect_digit_bands, prepare_screen

CONFIDENCE_OK = 60.0

_WHITELISTS = {
    "int": "0123456789",
    "decimal": "0123456789.",
    "bp": "0123456789/|",
    "bp_sys": "0123456789/|",
    "bp_dia": "0123456789/|",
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
                   morph: str | None = None, crisp: bool = False,
                   fixed_threshold: int | None = None) -> np.ndarray:
    """Prepare one ROI crop for Tesseract: bright digits on black ->
    upscaled, thresholded, inverted (dark text on white), isolated to
    the digit band, padded.

    `morph` optionally reshapes strokes before thresholding:
    "dilate" reconnects a digit bar thinned by blur (the classic
    7 -> 1 loss); "erode" thins ultra-bold digits that Tesseract
    merges or misreads. Different frames favour different variants —
    the extractor tries several and keeps the most confident parse.

    `crisp` is the micro-print path (the normal layout's MAP unit
    line): binarize at NATIVE resolution first — a fixed high
    threshold keeps only glyph cores, cutting the glow halo that
    fuses tiny letters — then upscale the BINARY. The standard path
    (upscale, blur, Otsu) demonstrably melts ~14px print into blobs.
    """
    if crisp:
        value = np.max(bgr, axis=2)
        if fixed_threshold is not None:
            binary = np.where(value >= fixed_threshold, 255, 0
                              ).astype(np.uint8)
        else:
            _, binary = cv2.threshold(value, 0, 255,
                                      cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        if morph == "dilate":
            binary = cv2.dilate(binary, np.ones((3, 3), np.uint8))
        elif morph == "erode":
            binary = cv2.erode(binary, np.ones((3, 3), np.uint8))
        scale = max(2.0, 110.0 / max(value.shape[0], 1))
        up = cv2.resize(binary, None, fx=scale, fy=scale,
                        interpolation=cv2.INTER_CUBIC)
        _, up = cv2.threshold(up, 128, 255, cv2.THRESH_BINARY)
        inverted = cv2.bitwise_not(up)
        banded = _isolate_digit_band(inverted)
        return cv2.copyMakeBorder(banded, 14, 14, 14, 14,
                                  cv2.BORDER_CONSTANT, value=255)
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


def _glyph_count(processed: np.ndarray) -> int:
    """Count substantial glyph components in a preprocessed ROI image.

    A glyph is a dark component at least 55% as tall as the tallest
    component and non-trivial in area. Used as independent evidence
    of how many digits a crop contains: a confident parse with
    FEWER digits than visible glyphs means a digit was clipped at
    the ROI edge and only partially read (the classic "27" -> "7"
    wrong-OK). The count can under-report (merged glyphs) but on
    measured frames never over-reports, so it only ever demotes.
    """
    ink = (processed < 128).astype(np.uint8)
    _, _, stats, _ = cv2.connectedComponentsWithStats(ink, 8)
    comps = [s for s in stats[1:] if s[4] >= 200]
    if not comps:
        return 0
    tallest = max(int(s[3]) for s in comps)
    return sum(1 for s in comps
               if s[3] >= 0.55 * tallest and s[2] >= 4)


def _digit_len(text: str) -> int:
    return sum(1 for ch in text if ch.isdigit())


def _variants_for(kind: str) -> list[dict]:
    """Preprocessing variants to try for one ROI kind (kwargs for
    preprocess_roi plus "psm"). The "map" kind is micro-print and
    leads with the crisp fixed-threshold path; everything else uses
    the standard upscale/Otsu family."""
    if kind == "map":
        return [
            {"crisp": True, "fixed_threshold": 180, "psm": 7},
            {"crisp": True, "fixed_threshold": 180, "psm": 8},
            {"crisp": True, "fixed_threshold": 160, "psm": 7},
            {"psm": 7},
            {"psm": 8},
        ]
    return [
        {"psm": 7},
        {"psm": 8},
        {"adaptive": True, "psm": 7},
        {"morph": "dilate", "psm": 7},
        {"morph": "erode", "psm": 8},
    ]


@dataclass
class FieldReading:
    group: str
    values: dict[str, float]          # scalar field -> value (may be {})
    raw_text: str
    confidence: float | None
    status: str                       # see module docstring
    detail: str = ""
    # Every OCR attempt behind this reading (preprocessing variants,
    # rescue retries): raw text + confidence, kept for debugging —
    # a rejected candidate stays visible, never hidden.
    candidates: list[dict] = dc_field(default_factory=list)
    # True only when a low-confidence MAP read was accepted because it
    # agrees with the BP-derived MAP calculation. The value itself
    # always came from the image — the derivation corroborates a read,
    # it never substitutes for one (an unread MAP stays MISSING).
    derived_corroboration: bool = False


@dataclass
class ExtractionResult:
    layout: str | None
    layout_confidence: float
    screen_detected: bool
    captured_at: datetime
    frame_source: str
    readings: list[FieldReading] = dc_field(default_factory=list)
    flags: list[str] = dc_field(default_factory=list)
    orientation_corrected: int = 0    # degrees the warp was rotated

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
                field = {
                    "value": r.values.get(name),
                    "unit": unit,
                    "status": r.status,
                    "confidence": r.confidence,
                }
                if r.derived_corroboration:
                    # A BP-calculated corroboration must never be
                    # mistaken for an independent OCR confirmation.
                    field["derived_corroboration"] = True
                fields[name] = field
        return {
            "timestamp": self.captured_at.isoformat(),
            "source": "CAMERA_OCR",
            "frame_source": self.frame_source,
            "layout": self.layout,
            "screen_detected": self.screen_detected,
            "orientation_corrected": self.orientation_corrected,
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
        warped, detected, rot_deg, _method = prepare_screen(
            image, self.engine)
        flags: list[str] = []
        if not detected:
            # Distinct signal: geometry is unverified and ROIs are
            # being applied to a full-frame resize. Readings from
            # such a frame must be treated with suspicion downstream
            # (temporal confirmation still applies); the operator
            # sees SCREEN NOT FOUND, not silent garbage.
            flags.append("SCREEN_NOT_FOUND")
        if rot_deg:
            flags.append(f"ORIENTATION_CORRECTED_{rot_deg}")

        layout_conf = 1.0
        if layout is None:
            layout, layout_conf = detect_layout(warped)
            if layout is None:
                return ExtractionResult(
                    layout=None, layout_confidence=layout_conf,
                    screen_detected=detected, captured_at=captured_at,
                    frame_source=frame_source, readings=[],
                    flags=flags + ["LAYOUT_UNCERTAIN"],
                    orientation_corrected=rot_deg)
        result = ExtractionResult(
            layout=layout, layout_confidence=layout_conf,
            screen_detected=detected, captured_at=captured_at,
            frame_source=frame_source, flags=flags,
            orientation_corrected=rot_deg)

        specs = self.calibration.rois(layout)
        if layout == OCR_MODE:
            specs = self._anchor_ocr_rows(warped, specs)
        parts = [(spec, self._read_field(warped, spec)) for spec in specs]
        result.readings = self._merge_group_parts(parts)

        self._apply_consistency(result)
        return result

    @staticmethod
    def _anchor_ocr_rows(warped: np.ndarray,
                         specs: list[RoiSpec]) -> list[RoiSpec]:
        """Re-anchor OCR-mode ROI rows to the frame's digit bands.

        The fixed ROI fractions assume the page rendered at the
        geometry they were measured on; another viewport (windowed
        vs fullscreen, a banner/header row present or absent) shifts
        the tile rows — increasingly toward the bottom — and the
        bottom row's ROIs end up slicing through the digits. The
        digit bands detected in THIS frame say where the rows
        actually are: each row's ROIs are mapped by the affine that
        carries the canonical band onto the detected band. Guards
        keep this conservative — a band far from its canonical row,
        or a wild rescale, leaves that row's ROIs untouched, and no
        bands at all leaves every ROI untouched. Validation is not
        involved: anchoring only moves where the reader looks.
        """
        bands = detect_digit_bands(warped)
        if not bands:
            return specs
        out: list[RoiSpec] = []
        for spec in specs:
            x0, y0, x1, y1 = spec.rect
            cy = (y0 + y1) / 2.0
            row = min(range(len(OCR_DIGIT_BANDS)),
                      key=lambda i: abs(sum(OCR_DIGIT_BANDS[i]) / 2 - cy))
            can_top, can_bot = OCR_DIGIT_BANDS[row]
            if abs((can_top + can_bot) / 2 - cy) > 0.20:
                out.append(spec)
                continue
            det_top, det_bot = bands[row]
            if abs((det_top + det_bot) / 2
                   - (can_top + can_bot) / 2) > 0.16:
                out.append(spec)
                continue
            scale = (det_bot - det_top) / (can_bot - can_top)
            if not 0.55 <= scale <= 1.6:
                out.append(spec)
                continue
            ny0 = min(max(det_top + (y0 - can_top) * scale, 0.0), 1.0)
            ny1 = min(max(det_top + (y1 - can_top) * scale, 0.0), 1.0)
            if (ny0, ny1) == (y0, y1):
                out.append(spec)
            else:
                out.append(RoiSpec(spec.group, (x0, ny0, x1, ny1),
                                   spec.kind))
        return out

    # Status severity for merging multi-part groups (blood pressure
    # is read as a systolic part + a diastolic part): the pair is
    # only as trustworthy as its worse half.
    _SEVERITY = {"OK": 0, "LOW_CONFIDENCE": 1, "INCONSISTENT": 2,
                 "IMPLAUSIBLE": 3, "MALFORMED": 4, "MISSING": 5}

    @classmethod
    def _merge_group_parts(cls, parts: list) -> list[FieldReading]:
        """Join per-spec readings into one reading per group.

        Most groups have exactly one spec and pass through untouched.
        Blood pressure has two (bp_sys / bp_dia): their values are
        disjoint scalar fields; the merged reading is OK only when
        BOTH halves parsed plausibly — a half-read pair is reported
        with the failed half's status, never silently completed.
        """
        merged: list[FieldReading] = []
        by_group: dict[str, FieldReading] = {}
        part_status: dict[str, list] = {}
        for spec, reading in parts:
            first = by_group.get(spec.group)
            if first is None:
                by_group[spec.group] = reading
                part_status[spec.group] = [(spec, reading)]
                merged.append(reading)
                continue
            part_status[spec.group].append((spec, reading))
            for key, value in reading.values.items():
                first.values.setdefault(key, value)
            first.candidates = first.candidates + reading.candidates
            raws = [t for t in (first.raw_text, reading.raw_text)
                    if t.strip()]
            first.raw_text = " | ".join(raws)
            confs = [c for c in (first.confidence, reading.confidence)
                     if c is not None]
            first.confidence = min(confs) if confs else None
            group_parts = part_status[spec.group]
            details = [f"{s.kind}: {r.detail}" if r.detail else s.kind
                       for s, r in group_parts
                       if r.status != "OK" or r.detail]
            first.detail = "; ".join(details)
            if all(r.values for _, r in group_parts):
                first.status = max(
                    (r.status for _, r in group_parts),
                    key=lambda s: cls._SEVERITY.get(s, 0))
            else:
                failed = [r for _, r in group_parts if not r.values]
                first.status = max(
                    (r.status for r in failed),
                    key=lambda s: cls._SEVERITY.get(s, 0))
        return merged

    # -- internals -------------------------------------------------

    def _read_field(self, warped: np.ndarray, spec: RoiSpec) -> FieldReading:
        reading = self._read_field_once(warped, spec)
        if reading.status != "OK":
            # Rescue pass: warp jitter can push a digit just outside
            # the nominal ROI (the classic lost leading glyph). Retry
            # once with the box grown 30% about its centre, and keep
            # the rescue only when it is strictly better by status
            # severity — an OK, any parsed values where the base read
            # had none, or an in-range read replacing an implausible
            # one (e.g. a clipped diastolic "61" first read as "1").
            from .layouts import RoiAdjust
            grown = RoiAdjust(dx=0.0, dy=0.0, scale=1.3).apply(spec)
            retry = self._read_field_once(warped, grown)
            if retry.status == "OK" or (
                    not reading.values and retry.values) or (
                    self._SEVERITY.get(retry.status, 9)
                    < self._SEVERITY.get(reading.status, 9)):
                retry.detail = ("expanded-ROI retry: "
                                + retry.detail).strip()
                retry.candidates = reading.candidates + retry.candidates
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
        variants = _variants_for(spec.kind)
        best_parsed: tuple | None = None  # (Parsed, text, confidence)
        parsed_candidates: list[tuple] = []
        glyph_count = 0
        best_text, best_conf = "", None
        missing_seen = False
        candidates: list[dict] = []
        for i, variant in enumerate(variants):
            psm = variant.pop("psm", 7)
            processed = preprocess_roi(crop, **variant)
            if i == 0 and spec.kind in ("int", "decimal"):
                # Glyph evidence comes from the standard variant
                # only — adaptive/morph variants can invent spurious
                # components on degraded frames.
                glyph_count = _glyph_count(processed)
            ocr = self.engine.read(processed, whitelist, psm=psm)
            if ocr.text.strip():
                candidates.append({
                    "text": ocr.text,
                    "confidence": ocr.confidence,
                    "variant": (", ".join(f"{k}={v}" for k, v in
                                          variant.items())
                                + f", psm={psm}"),
                })
                if best_conf is None or (ocr.confidence or 0) > best_conf:
                    best_text, best_conf = ocr.text, ocr.confidence
            if parsing.is_missing_text(ocr.text):
                missing_seen = True
                continue
            parsed = parsing.parse_group(spec.kind, spec.group, ocr.text)
            if parsed is None:
                continue
            parsed_candidates.append((parsed, ocr.text, ocr.confidence))
            conf = ocr.confidence or 0.0
            if best_parsed is None or conf > (best_parsed[2] or 0.0):
                best_parsed = (parsed, ocr.text, ocr.confidence)
            if conf >= 92 and _digit_len(ocr.text) >= glyph_count:
                break
        # Glyph-evidence selection: if any candidate accounts for
        # every glyph the crop visibly contains, prefer the most
        # confident of THOSE over a more confident but shorter parse
        # (a clipped leading digit reads very confidently as a
        # shorter, still-plausible number — a wrong-OK factory).
        short_parse = False
        if parsed_candidates and glyph_count:
            full = [c for c in parsed_candidates
                    if _digit_len(c[1]) >= glyph_count]
            if full:
                best_parsed = max(full, key=lambda c: c[2] or 0.0)
            short_parse = _digit_len(best_parsed[1]) < glyph_count
        if best_parsed is None:
            if missing_seen and not best_text.strip():
                return FieldReading(spec.group, {}, best_text, best_conf,
                                    "MISSING", "monitor shows no value",
                                    candidates=candidates)
            status = ("MISSING" if parsing.is_missing_text(best_text)
                      else "MALFORMED")
            return FieldReading(spec.group, {}, best_text, best_conf,
                                status, "no valid reading in OCR text",
                                candidates=candidates)
        parsed, best_text, best_conf = best_parsed
        # Plausibility per scalar value.
        for name, value in parsed.values.items():
            problem = validation.check_value(name, value)
            if problem:
                return FieldReading(spec.group, dict(parsed.values),
                                    best_text, best_conf, "IMPLAUSIBLE",
                                    problem, candidates=candidates)
        status = "OK"
        detail = parsed.note
        if best_conf is not None and best_conf < CONFIDENCE_OK:
            status = "LOW_CONFIDENCE"
            detail = (detail + f" tesseract confidence {best_conf:.0f} "
                      f"< {CONFIDENCE_OK:.0f}").strip()
        if short_parse and status == "OK":
            # The crop visibly contains more glyphs than the chosen
            # parse accounts for — a digit is probably clipped at
            # the ROI edge. Never let that pass as OK; the rescue
            # pass in _read_field gets a chance with a grown ROI.
            status = "LOW_CONFIDENCE"
            detail = (detail + f" parsed {_digit_len(best_text)} digit(s) "
                      f"but crop shows ~{glyph_count} glyph(s) — "
                      f"possible clipped digit").strip()
        return FieldReading(spec.group, dict(parsed.values), best_text,
                            best_conf, status, detail,
                            candidates=candidates)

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
                reading.derived_corroboration = True
                reading.detail = (reading.detail +
                                  " corroborated by BP-derived MAP"
                                  " calculation — calculated check, not"
                                  " independently OCR-confirmed").strip()
