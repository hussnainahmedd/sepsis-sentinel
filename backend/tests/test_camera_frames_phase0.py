"""Phase 0 (Option B) — POST /api/v1/camera/frames, measurement only.

Covers the feasibility endpoint contract:
  * CAMERA_FRAMES_ENABLED off (default) -> 404 before anything else.
  * On + missing/wrong demo token -> 401 (existing auth semantics).
  * On + token + a real camera frame -> 200 with stage timings and
    OCR fields equal to the verified ground truth, for BOTH real
    fixtures (Normal Monitor and OCR Mode layouts).
  * Upload guards: >2 MB -> 413, non-image content type -> 415,
    undecodable bytes -> 422.
  * Phase 0 stores NOTHING: CAMERA_OCR observation count and the
    camera alert registry are byte-identical before/after posts.
"""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.database.db import SessionLocal
from app.main import app
from app.models.tables import Observation
from app.services import camera_alerts

TOKEN = "phase0-test-token"
FIXTURES = (Path(__file__).resolve().parents[2]
            / "camera-agent" / "tests" / "fixtures")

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
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def frames_enabled(monkeypatch):
    monkeypatch.setattr(settings, "camera_frames_enabled", True)
    monkeypatch.setattr(settings, "demo_token", TOKEN)


@pytest.fixture()
def frames_disabled(monkeypatch):
    monkeypatch.setattr(settings, "camera_frames_enabled", False)
    monkeypatch.setattr(settings, "demo_token", TOKEN)


def _post(client, fixture_name, token=TOKEN, **kwargs):
    data = (FIXTURES / fixture_name).read_bytes()
    headers = {"X-Demo-Token": token} if token is not None else {}
    return client.post(
        "/api/v1/camera/frames",
        files={"image": (fixture_name, data, "image/jpeg")},
        headers=headers, **kwargs)


def _camera_ocr_count() -> int:
    session = SessionLocal()
    try:
        return (session.query(Observation)
                .filter(Observation.source == "CAMERA_OCR").count())
    finally:
        session.close()


# ------------------------------------------------------------------
# Gate + auth
# ------------------------------------------------------------------

def test_flag_off_returns_404_before_anything(client, frames_disabled):
    """Even a perfectly valid request 404s while the flag is off —
    and so does an unauthenticated one (gate precedes auth)."""
    assert _post(client, "real_frame_normal.jpg").status_code == 404
    assert _post(client, "real_frame_normal.jpg",
                 token=None).status_code == 404


def test_flag_on_requires_demo_token(client, frames_enabled):
    assert _post(client, "real_frame_normal.jpg",
                 token=None).status_code == 401
    assert _post(client, "real_frame_normal.jpg",
                 token="wrong-token").status_code == 401


def test_flag_defaults_off():
    """The shipped default must be disabled (fresh Settings read of
    an environment without CAMERA_FRAMES_ENABLED)."""
    import os
    from app.core.config import Settings
    saved = os.environ.pop("CAMERA_FRAMES_ENABLED", None)
    try:
        assert Settings().camera_frames_enabled is False
    finally:
        if saved is not None:
            os.environ["CAMERA_FRAMES_ENABLED"] = saved


# ------------------------------------------------------------------
# Happy path — both real fixtures at verified ground truth
# ------------------------------------------------------------------

@pytest.mark.parametrize("fixture,layout", [
    ("real_frame_normal.jpg", "NORMAL_MONITOR"),
    ("real_frame_ocrmode.jpg", "OCR_MODE"),
])
def test_frame_extracts_ground_truth(client, frames_enabled,
                                     fixture, layout):
    r = _post(client, fixture)
    assert r.status_code == 200, r.text[:300]
    body = r.json()
    assert body["layout"] == layout
    assert body["layout_confidence"] > 0.9
    assert body["screen_detected"] is True
    # Both owner frames were captured upside down.
    assert body["orientation_corrected"] == 180
    timings = body["timings_ms"]
    for stage in ("decode_ms", "screen_warp_ms", "extract_ms",
                  "total_ms"):
        assert timings[stage] >= 0
    assert timings["total_ms"] > 0
    fields = body["fields"]
    assert set(fields) == set(GROUND_TRUTH)
    for name, expected in GROUND_TRUTH.items():
        assert fields[name]["status"] == "OK", (name, fields[name])
        assert fields[name]["value"] == expected, (name, fields[name])


# ------------------------------------------------------------------
# Upload guards
# ------------------------------------------------------------------

def test_oversized_upload_413(client, frames_enabled):
    big = b"\xff\xd8" + b"0" * 2_000_001
    r = client.post(
        "/api/v1/camera/frames",
        files={"image": ("big.jpg", big, "image/jpeg")},
        headers={"X-Demo-Token": TOKEN})
    assert r.status_code == 413


def test_wrong_content_type_415(client, frames_enabled):
    r = client.post(
        "/api/v1/camera/frames",
        files={"image": ("note.txt", b"hello", "text/plain")},
        headers={"X-Demo-Token": TOKEN})
    assert r.status_code == 415


def test_garbage_bytes_422(client, frames_enabled):
    r = client.post(
        "/api/v1/camera/frames",
        files={"image": ("fake.jpg", b"definitely not an image",
                         "image/jpeg")},
        headers={"X-Demo-Token": TOKEN})
    assert r.status_code == 422


# ------------------------------------------------------------------
# Phase 0 stores nothing
# ------------------------------------------------------------------

def test_posts_store_nothing(client, frames_enabled):
    before_obs = _camera_ocr_count()
    before_alerts = len(camera_alerts.registry.all_active())
    before_seen = dict(camera_alerts.last_seen)

    assert _post(client, "real_frame_normal.jpg").status_code == 200
    assert _post(client, "real_frame_ocrmode.jpg").status_code == 200

    assert _camera_ocr_count() == before_obs
    assert len(camera_alerts.registry.all_active()) == before_alerts
    assert dict(camera_alerts.last_seen) == before_seen
