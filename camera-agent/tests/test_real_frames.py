"""Regression tests on REAL camera frames (Stage 3 OCR fix pack).

Fixtures are photographs from the physical rig (OnePlus 8 -> IP
Webcam) of the deployed monitor app, captured 2026-10-21. Both were
taken with the phone mounted upside down, so the raw frames are
180°-rotated — the pipeline must normalize orientation, find the
screen inside the room backdrop, detect the layout, and read every
vital at the value the screen actually shows:

    HR 110 · SpO2 94 · BP 101/51 · MAP 68 · RR 26 · Temp 38.8

These are extractor-level assertions (before temporal confirmation).
The same images previously produced screen_detected=False and
implausible/garbage fields (HR 7, SpO2 missing, BP '|'...).
"""
from __future__ import annotations

from pathlib import Path

import cv2
import pytest

from camera_agent import parsing
from camera_agent.extractor import (ExtractionResult, FieldReading,
                                    VitalSignExtractor)
from camera_agent.layouts import Calibration, RoiSpec
from camera_agent.ocr_engine import TesseractEngine

FIXTURES = Path(__file__).resolve().parent / "fixtures"

GROUND_TRUTH = {
    "heart_rate": 110.0,
    "spo2": 94.0,
    "systolic_bp": 101.0,
    "diastolic_bp": 51.0,
    "mean_arterial_pressure": 68.0,
    "respiratory_rate": 26.0,
    "temperature": 38.8,
}


@pytest.fixture(scope="module")
def extractor() -> VitalSignExtractor:
    return VitalSignExtractor(TesseractEngine(), Calibration())


def _assert_ground_truth(result: ExtractionResult, layout: str) -> None:
    assert result.layout == layout
    assert result.screen_detected is True
    assert "SCREEN_NOT_FOUND" not in result.flags
    values: dict[str, float] = {}
    for reading in result.readings:
        assert reading.status == "OK", (
            f"{reading.group}: status {reading.status} "
            f"(raw={reading.raw_text!r}, detail={reading.detail!r})")
        values.update(reading.values)
    assert set(values) == set(GROUND_TRUTH), (
        f"missing/extra fields: {sorted(values)}")
    for field, expected in GROUND_TRUTH.items():
        assert values[field] == pytest.approx(expected, abs=0.05), (
            f"{field}: got {values[field]}, screen shows {expected}")


def _load(name: str):
    img = cv2.imread(str(FIXTURES / name))
    assert img is not None, f"fixture missing: {name}"
    return img


def test_real_frame_ocr_mode(extractor):
    result = extractor.extract(_load("real_frame_ocrmode.jpg"))
    # The captured frame is upside down: correction must be flagged.
    assert result.orientation_corrected == 180
    assert "ORIENTATION_CORRECTED_180" in result.flags
    _assert_ground_truth(result, "OCR_MODE")


def test_real_frame_normal_monitor(extractor):
    result = extractor.extract(_load("real_frame_normal.jpg"))
    assert result.orientation_corrected == 180
    _assert_ground_truth(result, "NORMAL_MONITOR")
    # The Normal layout's MAP is micro-print: on this frame it is only
    # acceptable via the BP-derived corroboration, and it must carry
    # that identification (never pose as an independent OCR read).
    mp = next(r for r in result.readings if r.group == "map")
    assert mp.derived_corroboration is True
    obs = result.to_observation()
    assert obs["fields"]["mean_arterial_pressure"][
        "derived_corroboration"] is True


def test_real_frame_ocr_mode_rotated_180(extractor):
    """The same scene with the phone mounted the other way up."""
    img = cv2.rotate(_load("real_frame_ocrmode.jpg"),
                     cv2.ROTATE_180)
    result = extractor.extract(img)
    assert result.orientation_corrected == 0
    _assert_ground_truth(result, "OCR_MODE")


def test_real_frame_normal_rotated_180(extractor):
    img = cv2.rotate(_load("real_frame_normal.jpg"),
                     cv2.ROTATE_180)
    result = extractor.extract(img)
    assert result.orientation_corrected == 0
    _assert_ground_truth(result, "NORMAL_MONITOR")


CAMERA_DEBUG_TRUTH = {
    "heart_rate": 112.0,
    "spo2": 94.0,
    "systolic_bp": 96.0,
    "diastolic_bp": 62.0,
    "mean_arterial_pressure": 73.0,
    "respiratory_rate": 28.0,
    "temperature": 39.0,
}


def test_real_frame_camera_debug_oblique(extractor):
    """Oblique photo on the evaluation rig (2026-10-22): the display
    fills only the right ~72% of the frame beside a bright wooden
    desk, the page carries BOTH the critical-alert and stale-data
    banners, a glare streak crosses the BP digits, and the page
    rendered at a viewport whose tile rows sit higher than the fixed
    ROI fractions assume. Regression for two geometry failures: the
    desk was absorbed into the screen hull (warp = the raw frame,
    every ROI on desk/bezel) and the bottom tile row fell below its
    ROIs (temp/MAP sliced). Screen detection must strip the desk
    slab at the bezel valley, and OCR-mode ROI rows must anchor to
    the detected digit bands — all seven fields at ground truth."""
    result = extractor.extract(_load("real_frame_camera_debug.jpg"))
    assert result.layout == "OCR_MODE"
    assert result.screen_detected is True
    assert result.orientation_corrected == 0
    values: dict[str, float] = {}
    for reading in result.readings:
        assert reading.status == "OK", (
            f"{reading.group}: status {reading.status} "
            f"(raw={reading.raw_text!r}, detail={reading.detail!r})")
        values.update(reading.values)
    assert set(values) == set(CAMERA_DEBUG_TRUTH)
    for field, expected in CAMERA_DEBUG_TRUTH.items():
        assert values[field] == pytest.approx(expected, abs=0.05), (
            f"{field}: got {values[field]}, screen shows {expected}")


def test_screen_not_found_is_flagged(extractor):
    """A frame with no monitor must surface SCREEN_NOT_FOUND instead
    of silently 'extracting' from the raw frame."""
    import numpy as np
    black = np.zeros((720, 1280, 3), dtype=np.uint8)
    result = extractor.extract(black)
    assert result.screen_detected is False
    assert "SCREEN_NOT_FOUND" in result.flags


# ---- BP split-read parsing ----------------------------------------

def test_parse_bp_part_with_separator():
    assert parsing.parse_bp_part("101/", "sys").values == {
        "systolic_bp": 101.0}
    assert parsing.parse_bp_part("/51", "dia").values == {
        "diastolic_bp": 51.0}


def test_parse_bp_part_overlapping_crops():
    """Each sub-region crop may contain the whole pair; the
    separator decides which side belongs to which part."""
    assert parsing.parse_bp_part("101/51", "sys").values == {
        "systolic_bp": 101.0}
    assert parsing.parse_bp_part("101/51", "dia").values == {
        "diastolic_bp": 51.0}
    # Two-digit systolic: "99/61" — dia crop sees "9/61".
    assert parsing.parse_bp_part("9/61", "dia").values == {
        "diastolic_bp": 61.0}
    assert parsing.parse_bp_part("99/", "sys").values == {
        "systolic_bp": 99.0}


def test_parse_bp_part_without_separator_falls_back_to_first_int():
    assert parsing.parse_bp_part("118", "sys").values == {
        "systolic_bp": 118.0}
    assert parsing.parse_bp_part("76", "dia").values == {
        "diastolic_bp": 76.0}


def test_parse_bp_part_garbage_is_none():
    assert parsing.parse_bp_part("", "sys") is None
    assert parsing.parse_bp_part("xyz", "dia") is None
    assert parsing.parse_bp_part("/", "sys") is None


# ---- BP group merge ------------------------------------------------

def _reading(group: str, values: dict, status: str = "OK",
             confidence: float | None = 90.0) -> FieldReading:
    return FieldReading(group=group, values=dict(values), status=status,
                        confidence=confidence, raw_text="test")


def _spec(kind: str) -> RoiSpec:
    return RoiSpec("blood_pressure", (0.0, 0.0, 0.5, 0.5), kind)


def test_bp_merge_both_parts_ok():
    parts = [(_spec("bp_sys"),
              _reading("blood_pressure", {"systolic_bp": 101.0})),
             (_spec("bp_dia"),
              _reading("blood_pressure", {"diastolic_bp": 51.0}))]
    (merged,) = VitalSignExtractor._merge_group_parts(parts)
    assert merged.status == "OK"
    assert merged.values == {"systolic_bp": 101.0, "diastolic_bp": 51.0}
    assert merged.confidence == 90.0


def test_bp_merge_missing_part_is_not_ok():
    """A half-read pair must never pass as a complete reading."""
    parts = [(_spec("bp_sys"),
              _reading("blood_pressure", {"systolic_bp": 101.0})),
             (_spec("bp_dia"),
              _reading("blood_pressure", {}, status="MISSING",
                       confidence=None))]
    (merged,) = VitalSignExtractor._merge_group_parts(parts)
    assert merged.status == "MISSING"
    assert merged.values == {"systolic_bp": 101.0}
    assert "bp_dia" in merged.detail


def test_bp_merge_low_confidence_part_dominates():
    parts = [(_spec("bp_sys"),
              _reading("blood_pressure", {"systolic_bp": 101.0})),
             (_spec("bp_dia"),
              _reading("blood_pressure", {"diastolic_bp": 51.0},
                       status="LOW_CONFIDENCE", confidence=42.0))]
    (merged,) = VitalSignExtractor._merge_group_parts(parts)
    assert merged.status == "LOW_CONFIDENCE"
    assert merged.confidence == 42.0


# ---- Consistency rules on merged readings --------------------------

def _result_with(*readings: FieldReading) -> ExtractionResult:
    result = ExtractionResult(layout="NORMAL_MONITOR",
                              layout_confidence=1.0,
                              screen_detected=True, captured_at=None,
                              frame_source="test")
    result.readings = list(readings)
    return result


def test_consistency_rejects_systolic_not_above_diastolic(extractor):
    result = _result_with(_reading(
        "blood_pressure", {"systolic_bp": 90.0, "diastolic_bp": 110.0}))
    extractor._apply_consistency(result)
    (bp,) = result.readings
    assert bp.status == "INCONSISTENT"


def test_consistency_rejects_map_far_from_bp(extractor):
    result = _result_with(
        _reading("blood_pressure",
                 {"systolic_bp": 101.0, "diastolic_bp": 51.0}),
        _reading("map", {"mean_arterial_pressure": 30.0}))
    extractor._apply_consistency(result)
    bp, mp = result.readings
    assert mp.status == "INCONSISTENT"
    assert bp.status == "OK"  # BP itself is not blamed


def test_consistency_corroborates_low_confidence_map(extractor):
    """The normal layout's MAP micro-print reads at low token
    confidence; agreement with the BP-derived MAP is what may clear
    it — never a substituted value."""
    result = _result_with(
        _reading("blood_pressure",
                 {"systolic_bp": 101.0, "diastolic_bp": 51.0}),
        _reading("map", {"mean_arterial_pressure": 68.0},
                 status="LOW_CONFIDENCE", confidence=0.0))
    extractor._apply_consistency(result)
    bp, mp = result.readings
    assert mp.status == "OK"
    assert mp.values == {"mean_arterial_pressure": 68.0}
    assert "corroborated" in mp.detail
    # A corroborated MAP is CALCULATED-checked, never an independent
    # OCR confirmation — and it must say so, in detail and as a flag.
    assert mp.derived_corroboration is True
    assert "not independently OCR-confirmed" in mp.detail
