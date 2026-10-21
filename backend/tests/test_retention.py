"""Task 2 — bounded storage retention.

Pins the policy end to end at the service layer:
- observations trim by COMPLETE passes (never mid-pass), and
  never touch CAMERA_OCR rows;
- predictions: window trim + hard bound, newest per
  (patient, version) always survives;
- alerts: newest N kept, a NEW alert is never deleted;
- audit logs: newest N kept;
- retention off (passes=0 + generous bounds) deletes nothing;
- patients are never deleted.

Runs against a PRIVATE in-memory database: the retention service
takes any session, and the shared suite DB must never be disturbed
(a wiped roster changes the app's boot path for later tests).
"""
from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.models.tables import (
    Alert, AuditLog, Base, Observation, Patient, RiskPrediction,
)
from app.services import retention

BASE = datetime(2026, 10, 21, 8, 0, 0)
VITALS = ["heart_rate", "respiratory_rate", "systolic_bp",
          "diastolic_bp", "mean_arterial_pressure", "spo2",
          "temperature"]


def _patient(session) -> Patient:
    p = Patient(display_id="P-RET-1", bed="ICU-01", unit="ICU",
                age_group="ADULT", sex="M", scenario="STABLE",
                status="MONITORING", admitted_at=BASE)
    session.add(p)
    session.commit()
    return p


def _pass(session, patient_id: int, when: datetime,
          source: str = "VIRTUAL_MONITOR") -> None:
    for v in VITALS:
        session.add(Observation(
            patient_id=patient_id, timestamp=when,
            measurement_type=v, value=1.0, unit="x", source=source))
    session.commit()


@pytest.fixture()
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()
    engine.dispose()


def test_pass_trim_keeps_complete_newest_passes_and_camera_rows(db):
    p = _patient(db)
    for i in range(5):  # 5 simulator passes
        _pass(db, p.id, BASE + timedelta(minutes=10 * i))
    for i in range(2):  # camera rows at other times: separate channel
        _pass(db, p.id, BASE + timedelta(minutes=3 * i),
              source="CAMERA_OCR")
    assert db.query(Observation).count() == 49
    deleted = retention.trim_observations(db, keep_passes=2)
    db.commit()
    assert deleted == 21  # 3 oldest simulator passes
    sim = (db.query(Observation)
           .filter(Observation.source != "CAMERA_OCR").all())
    assert len(sim) == 14  # exactly 2 complete passes
    stamps = {o.timestamp for o in sim}
    assert stamps == {BASE + timedelta(minutes=30),
                      BASE + timedelta(minutes=40)}
    cam = (db.query(Observation)
           .filter(Observation.source == "CAMERA_OCR").count())
    assert cam == 14  # camera channel untouched


def test_pass_trim_noop_when_fewer_passes_than_kept(db):
    p = _patient(db)
    _pass(db, p.id, BASE)
    assert retention.trim_observations(db, keep_passes=5) == 0
    assert retention.trim_observations(db, keep_passes=0) == 0
    assert db.query(Observation).count() == 7


def test_predictions_trim_keeps_newest_per_patient(db):
    p = _patient(db)
    for i in range(6):
        db.add(RiskPrediction(
            patient_id=p.id, timestamp=BASE + timedelta(hours=i),
            risk_probability=0.1 * i, risk_level="LOW",
            model_version="DEMO-RISK-v1"))
    db.commit()
    deleted = retention.trim_predictions(
        db, keep_rows=2, oldest_kept_ts=BASE + timedelta(hours=4))
    db.commit()
    assert deleted >= 3
    rows = db.query(RiskPrediction).all()
    # The newest prediction survives no matter what.
    assert max(r.timestamp for r in rows) == BASE + timedelta(hours=5)
    assert len(rows) <= 2 or all(
        r.timestamp >= BASE + timedelta(hours=4) for r in rows)


def test_alerts_trim_never_deletes_new_alerts(db):
    p = _patient(db)
    for i in range(5):
        db.add(Alert(patient_id=p.id, severity="HIGH",
                     risk_probability=0.5, previous_risk=0.2,
                     trigger_reason="t", status="ACKNOWLEDGED",
                     created_at=BASE + timedelta(minutes=i)))
    db.add(Alert(patient_id=p.id, severity="CRITICAL",
                 risk_probability=0.9, previous_risk=0.4,
                 trigger_reason="t", status="NEW",
                 created_at=BASE - timedelta(days=1)))  # oldest, but NEW
    db.commit()
    retention.trim_alerts(db, keep_rows=2)
    db.commit()
    remaining = db.query(Alert).all()
    assert any(a.status == "NEW" for a in remaining)
    assert len(remaining) <= 3  # 2 newest + the protected NEW one


def test_audit_trim_keeps_newest(db):
    for i in range(10):
        db.add(AuditLog(timestamp=BASE + timedelta(minutes=i),
                        event_type="X", actor="test"))
    db.commit()
    assert retention.trim_audit_logs(db, keep_rows=3) == 7
    db.commit()
    left = db.query(AuditLog).order_by(AuditLog.id).all()
    assert len(left) == 3
    assert left[-1].timestamp == BASE + timedelta(minutes=9)


def test_run_retention_respects_settings_and_keeps_patients(db, monkeypatch):
    p = _patient(db)
    for i in range(4):
        _pass(db, p.id, BASE + timedelta(minutes=10 * i))
    monkeypatch.setattr(settings, "monitoring_retention_passes", 1)
    result = retention.run_retention(db)
    assert result["observations"] == 21
    assert db.query(Observation).count() == 7
    assert db.query(Patient).count() == 1  # patients never deleted
