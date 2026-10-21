"""Temporal confirmation + pixel freshness.

The safety property under test: a single OCR mistake — even a
confident one — confirms NOTHING. Only 3-of-5 agreeing OK samples
confirm a value, and low-confidence samples never count.
"""
from datetime import datetime, timedelta, timezone

import numpy as np

from camera_agent.confirmation import FreshnessTracker, TemporalConfirmer
from camera_agent.extractor import ExtractionResult, FieldReading
from camera_agent.synthetic import render_monitor

T0 = datetime(2026, 10, 20, 12, 0, tzinfo=timezone.utc)


def make_result(values: dict, status: str = "OK",
                confidence: float = 95.0) -> ExtractionResult:
    readings = []
    groups = {"heart_rate": "heart_rate", "spo2": "spo2"}
    for field_name, value in values.items():
        group = groups.get(field_name, field_name)
        readings.append(FieldReading(
            group=group, values={field_name: value}, raw_text=str(value),
            confidence=confidence, status=status, detail=""))
    return ExtractionResult(
        layout="OCR_MODE", layout_confidence=0.9, screen_detected=True,
        captured_at=T0, frame_source="test", readings=readings, flags=[])


def test_three_agreeing_samples_confirm():
    c = TemporalConfirmer()
    out = {}
    for _ in range(3):
        out = c.add(make_result({"heart_rate": 110.0}))
    assert out["heart_rate"].value == 110.0
    assert out["heart_rate"].samples >= 3


def test_two_samples_do_not_confirm():
    c = TemporalConfirmer()
    c.add(make_result({"heart_rate": 110.0}))
    out = c.add(make_result({"heart_rate": 110.0}))
    assert "heart_rate" not in out


def test_single_wrong_sample_never_confirms():
    c = TemporalConfirmer()
    for _ in range(2):
        c.add(make_result({"heart_rate": 110.0}))
    c.add(make_result({"heart_rate": 21.0}))       # the classic 7->1
    out = c.add(make_result({"heart_rate": 110.0}))
    # 110 has 3 agreeing samples; 21 never had a chance.
    assert out["heart_rate"].value == 110.0


def test_low_confidence_never_confirms():
    c = TemporalConfirmer()
    out = {}
    for _ in range(5):
        out = c.add(make_result({"heart_rate": 110.0},
                                status="LOW_CONFIDENCE"))
    assert "heart_rate" not in out


def test_confirmed_confidence_is_the_minimum():
    c = TemporalConfirmer()
    out = {}
    for conf in (97.0, 88.0, 93.0):
        out = c.add(make_result({"heart_rate": 110.0}, confidence=conf))
    assert out["heart_rate"].confidence == 88.0


def test_freshness_identical_frames_go_stale():
    tracker = FreshnessTracker()
    frame = render_monitor(layout="OCR_MODE")
    status, _ = tracker.add(frame, "OCR_MODE", T0)
    assert status == "UNKNOWN"            # first frame
    status, _ = tracker.add(frame, "OCR_MODE", T0 + timedelta(seconds=2))
    assert status == "FRESH"
    status, reasons = tracker.add(frame, "OCR_MODE",
                                  T0 + timedelta(seconds=6))
    assert status == "STALE_FEED"
    assert reasons


def test_freshness_noisy_frames_stay_fresh():
    tracker = FreshnessTracker()
    frame = render_monitor(layout="OCR_MODE")
    tracker.add(frame, "OCR_MODE", T0)
    status = ""
    for i in range(1, 5):
        noisy = np.clip(frame.astype(int)
                        + np.random.default_rng(i).integers(-3, 3, frame.shape),
                        0, 255).astype(np.uint8)
        status, _ = tracker.add(noisy, "OCR_MODE",
                                T0 + timedelta(seconds=2 * i))
    assert status == "FRESH"
