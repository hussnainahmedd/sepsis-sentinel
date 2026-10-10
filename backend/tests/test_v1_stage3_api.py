"""Stage-3 backend tests: V1 API serialization + WebSocket update semantics.

Covers contract items A–E (API/WS) at the backend level; frontend
presentation items F–O are covered by the vitest suite.
"""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core import config as config_module
from app.database.db import Base
from app.models import tables as _tables  # noqa: F401
from app.models.tables import Observation, Patient, V1HourlyPrediction
from app.schemas.contracts import PatientOut, V1RiskStateOut
from app.services import clinical_loop, snapshots as snap
from app.services import v1_pipeline as vp

T0 = datetime(2026, 1, 1, 6, 0, 0)
ADMISSION = T0 - timedelta(hours=6)

VITALS = ["heart_rate", "respiratory_rate", "systolic_bp", "diastolic_bp",
          "mean_arterial_pressure", "spo2", "temperature"]


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


@pytest.fixture(autouse=True)
def parallel_mode(monkeypatch):
    monkeypatch.setattr(config_module.settings, "risk_model_mode", "parallel")
    clinical_loop._last_v1_hour_sent.clear()
    yield
    clinical_loop._last_v1_hour_sent.clear()


def make_patient(session, display_id="P-T1"):
    p = Patient(display_id=display_id, bed="ICU-01", unit="ICU",
                age_group="60–69", sex="M", scenario="stable",
                status="MONITORING", created_at=T0)
    session.add(p)
    session.flush()
    return p


def seed_vitals(session, patient, hours, value=80.0, tick_min=2):
    t = ADMISSION
    end = ADMISSION + timedelta(hours=hours)
    while t < end:
        for name in VITALS:
            session.add(Observation(
                patient_id=patient.id, timestamp=t, measurement_type=name,
                value=float(value), unit="x", source="TEST", quality="VALID"))
        t += timedelta(minutes=tick_min)
    session.flush()


def stub(scores):
    state = {"n": 0}

    def _predict(vector):
        i = min(state["n"], len(scores) - 1)
        state["n"] += 1
        raw = scores[i]
        return (float(raw), float(raw) * 0.05)

    return _predict


# ---------------------------------------------------------------------------
# A. V1 API serialization — all contract fields present and valid
# ---------------------------------------------------------------------------
def test_a_v1_api_serialization(db):
    p = make_patient(db)
    seed_vitals(db, p, hours=2)
    vp.score_due_hours(db, p, ADMISSION + timedelta(hours=2, minutes=1),
                       predictor=stub([0.42, 0.79]))
    snap_out = snap.patient_snapshot(db, p)
    v1 = snap_out["v1"]
    assert v1 is not None
    # every contract field present
    parsed = V1RiskStateOut(**v1)  # pydantic validation
    assert parsed.model_version == "SEPSIS-SENTINEL-V1"
    assert parsed.clinical_hour == 1
    assert parsed.raw_score == 0.79
    assert parsed.calibrated_probability == pytest.approx(0.79 * 0.05)
    assert parsed.threshold_positive is True
    assert parsed.consecutive_positive_hours == 1
    assert parsed.elevated_state is True
    assert parsed.persistent_alert_state is False
    assert parsed.threshold == 0.60
    assert isinstance(parsed.clinical_timestamp, datetime)
    # full patient contract still validates with v1 attached
    PatientOut(**{**snap_out, "vitals": None, "labs": []})


# ---------------------------------------------------------------------------
# B. Null V1 state — no assessment must not become 0% risk
# ---------------------------------------------------------------------------
def test_b_null_v1_state(db):
    p = make_patient(db)
    seed_vitals(db, p, hours=1)
    snap_out = snap.patient_snapshot(db, p)
    assert snap_out["v1"] is None
    parsed = PatientOut(**{**snap_out, "vitals": None, "labs": []})
    assert parsed.v1 is None


# ---------------------------------------------------------------------------
# C. Raw/calibrated separation through the API
# ---------------------------------------------------------------------------
def test_c_raw_calibrated_distinct_through_api(db):
    p = make_patient(db)
    seed_vitals(db, p, hours=1)
    vp.score_due_hours(db, p, ADMISSION + timedelta(hours=1, minutes=1),
                       predictor=lambda v: (0.60, 0.03232222016740531))
    v1 = snap.patient_snapshot(db, p)["v1"]
    assert v1["raw_score"] == 0.60
    assert v1["calibrated_probability"] == pytest.approx(0.03232222016740531)
    assert v1["raw_score"] != v1["calibrated_probability"]
    # raw 0.60 is a decision score, never rendered as "60%" by the contract
    assert v1["threshold"] == 0.60


# ---------------------------------------------------------------------------
# D. WebSocket V1 update — new hourly prediction reaches the envelope
# ---------------------------------------------------------------------------
def test_d_ws_v1_update_on_new_hour(db):
    p = make_patient(db)
    seed_vitals(db, p, hours=2)
    # first call: hour 0 is new -> state returned for the WS envelope
    vp.score_due_hours(db, p, ADMISSION + timedelta(hours=1, minutes=1),
                       predictor=stub([0.30]))
    state = clinical_loop._v1_ws_state(db, p)
    assert state is not None
    assert state["clinical_hour"] == 0
    assert state["raw_score"] == 0.30


# ---------------------------------------------------------------------------
# E. No duplicate semantic updates — same hour does not re-push
# ---------------------------------------------------------------------------
def test_e_ws_no_duplicate_v1(db):
    p = make_patient(db)
    seed_vitals(db, p, hours=2)
    vp.score_due_hours(db, p, ADMISSION + timedelta(hours=1, minutes=1),
                       predictor=stub([0.30]))
    assert clinical_loop._v1_ws_state(db, p) is not None
    # second tick, no new hour -> no v1 in the envelope (frontend keeps state)
    assert clinical_loop._v1_ws_state(db, p) is None
    # a new hour landing re-arms the push exactly once
    vp.score_due_hours(db, p, ADMISSION + timedelta(hours=2, minutes=1),
                       predictor=stub([0.30]))
    nxt = clinical_loop._v1_ws_state(db, p)
    assert nxt is not None and nxt["clinical_hour"] == 1
    assert clinical_loop._v1_ws_state(db, p) is None


def test_ws_dedup_state_is_send_only(db):
    """The dedup dict must not affect scoring truth (DB is authoritative)."""
    p = make_patient(db)
    seed_vitals(db, p, hours=1)
    vp.score_due_hours(db, p, ADMISSION + timedelta(hours=1, minutes=1),
                       predictor=stub([0.79]))
    clinical_loop._v1_ws_state(db, p)  # consume the push
    rows = db.query(V1HourlyPrediction).filter_by(patient_id=p.id).all()
    assert len(rows) == 1 and rows[0].threshold_positive is True
