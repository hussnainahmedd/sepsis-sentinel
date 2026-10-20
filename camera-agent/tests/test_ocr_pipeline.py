"""Full OCR pipeline over synthetic monitor images (needs tesseract).

Safety contract under test: across both layouts, clean and
photographed, the pipeline may reject readings — it may NOT emit a
wrong value as OK. Confirmed values (3-of-5 temporal agreement)
must equal the ground truth for the primary fields.
"""
import shutil

import pytest

pytestmark = pytest.mark.skipif(
    shutil.which("tesseract") is None,
    reason="tesseract binary not installed")

from camera_agent.confirmation import TemporalConfirmer  # noqa: E402
from camera_agent.extractor import VitalSignExtractor  # noqa: E402
from camera_agent.ocr_engine import TesseractEngine  # noqa: E402
from camera_agent.synthetic import (DEFAULT_VALUES, degrade,  # noqa: E402
                                    embed_in_frame, render_monitor)

STABLE = {"heart_rate": 88, "spo2": 97, "systolic_bp": 118,
          "diastolic_bp": 76, "respiratory_rate": 17,
          "temperature": 37.2, "mean_arterial_pressure": 90}
PRIMARY = ("heart_rate", "spo2", "systolic_bp", "diastolic_bp",
           "respiratory_rate", "temperature")


@pytest.fixture(scope="module")
def extractor():
    return VitalSignExtractor(TesseractEngine())


def check_no_wrong_ok(result, truth):
    for field_name, value in result.ok_values().items():
        tol = 0.15 if field_name == "temperature" else 0.6
        assert abs(value - truth[field_name]) <= tol, (
            f"{field_name}: OK value {value} != truth "
            f"{truth[field_name]} — a wrong value passed as OK")


@pytest.mark.parametrize("layout", ["NORMAL_MONITOR", "OCR_MODE"])
@pytest.mark.parametrize("truth", [DEFAULT_VALUES, STABLE])
def test_clean_layouts(extractor, layout, truth):
    result = extractor.extract(render_monitor(values=truth, layout=layout),
                               frame_source="test")
    assert result.layout == layout
    check_no_wrong_ok(result, truth)


@pytest.mark.parametrize("layout", ["NORMAL_MONITOR", "OCR_MODE"])
def test_photographed_layouts(extractor, layout):
    photo = degrade(
        embed_in_frame(render_monitor(values=DEFAULT_VALUES,
                                      layout=layout), seed=3),
        blur=1, noise=3, glare=0.25, jpeg_q=80, seed=3)
    result = extractor.extract(photo, frame_source="test")
    assert result.layout == layout
    check_no_wrong_ok(result, DEFAULT_VALUES)


def test_ocr_mode_clean_reads_primary_fields(extractor):
    result = extractor.extract(
        render_monitor(values=DEFAULT_VALUES, layout="OCR_MODE"),
        frame_source="test")
    ok = result.ok_values()
    for field_name in PRIMARY:
        assert field_name in ok, f"{field_name} not read OK"
        tol = 0.15 if field_name == "temperature" else 0.6
        assert abs(ok[field_name] - DEFAULT_VALUES[field_name]) <= tol


def test_temporal_confirmation_over_photo_frames(extractor):
    confirmer = TemporalConfirmer()
    confirmed = {}
    for seed in (11, 12, 13, 14, 15):
        photo = degrade(
            embed_in_frame(render_monitor(values=DEFAULT_VALUES,
                                          layout="OCR_MODE"), seed=seed),
            blur=1, noise=3, glare=0.25, jpeg_q=80, seed=seed)
        result = extractor.extract(photo, frame_source="test")
        confirmed = confirmer.add(result)
    for field_name in PRIMARY:
        assert field_name in confirmed, f"{field_name} never confirmed"
        tol = 0.15 if field_name == "temperature" else 0.6
        assert abs(confirmed[field_name].value
                   - DEFAULT_VALUES[field_name]) <= tol


def test_file_source_feeds_same_pipeline(extractor, tmp_path):
    # Scenario-10 shape: whatever FrameSource produced the frame,
    # the downstream extraction is identical. (The ESP32 adapter is
    # exercised at the source level in test_sources.py.)
    import cv2

    from camera_agent.sources import FileImageSource
    path = tmp_path / "frame.png"
    cv2.imwrite(str(path), render_monitor(values=STABLE,
                                          layout="OCR_MODE"))
    source = FileImageSource(str(path))
    source.open()
    try:
        frame = source.read()
    finally:
        source.close()
    result = extractor.extract(frame.image, frame_source=frame.source)
    check_no_wrong_ok(result, STABLE)
    assert result.ok_values().get("heart_rate") == STABLE["heart_rate"]
