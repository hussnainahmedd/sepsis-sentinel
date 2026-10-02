"""Alert engine: dedup, cooldown, escalation, acknowledgement, audit."""
from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.alerts.engine import acknowledge_alert, escalate_alert, evaluate_alerts
from app.database.db import Base
from app.models.tables import Alert, AuditLog, Patient, RiskPrediction

T0 = datetime(2026, 10, 2, 6, 0, 0)


@pytest.fixture()
def session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    yield s
    s.close()


def make_patient(session) -> Patient:
    p = Patient(display_id="P-1047", bed="ICU-07", unit="ICU",
                age_group="60–69", sex="M", scenario="gradual_deterioration",
                status="MONITORING", created_at=T0)
    session.add(p)
    session.commit()
    return p


def add_prediction(session, patient_id, at, risk, level):
    session.add(RiskPrediction(patient_id=patient_id, timestamp=at,
                               risk_probability=risk, risk_level=level,
                               model_version="DEMO-RISK-v1",
                               contributors=[], features={}))
    session.commit()


def ev(risk, level):
    return {"risk": risk, "level": level, "contributors": [],
            "model_version": "DEMO-RISK-v1"}


def test_threshold_crossing_creates_alert(session):
    p = make_patient(session)
    events = evaluate_alerts(session, p, ev(62, "HIGH"), T0)
    assert len(events) == 1 and events[0]["type"] == "alert.created"
    alert = session.query(Alert).one()
    assert alert.status == "NEW" and alert.severity == "HIGH"
    assert any("simulated" in r for r in alert.notification_routes)
    assert session.query(AuditLog).filter_by(event_type="ALERT_CREATED").count() == 1


def test_duplicate_suppressed_within_cooldown(session):
    p = make_patient(session)
    evaluate_alerts(session, p, ev(62, "HIGH"), T0)
    events = evaluate_alerts(session, p, ev(64, "HIGH"), T0 + timedelta(minutes=4))
    assert events == []
    assert session.query(Alert).count() == 1


def test_severity_escalation_creates_new_alert(session):
    p = make_patient(session)
    evaluate_alerts(session, p, ev(62, "HIGH"), T0)
    events = evaluate_alerts(session, p, ev(88, "CRITICAL"),
                             T0 + timedelta(minutes=4))
    assert len(events) == 1
    assert events[0]["alert"].severity == "CRITICAL"
    assert session.query(Alert).count() == 2


def test_rapid_rise_triggers_below_high_band(session):
    p = make_patient(session)
    add_prediction(session, p.id, T0 - timedelta(minutes=30), 20, "LOW")
    add_prediction(session, p.id, T0 - timedelta(minutes=1), 41, "MODERATE")
    events = evaluate_alerts(session, p, ev(42, "MODERATE"), T0)
    assert len(events) == 1
    assert "Rapid risk increase" in events[0]["alert"].trigger_reason


def test_acknowledge_and_escalate_write_audit(session):
    p = make_patient(session)
    evaluate_alerts(session, p, ev(62, "HIGH"), T0)
    alert = session.query(Alert).one()
    acked = acknowledge_alert(session, alert.id, "Demo Clinician",
                              T0 + timedelta(minutes=3))
    assert acked.status == "ACKNOWLEDGED" and acked.acknowledged_by == "Demo Clinician"
    esc = escalate_alert(session, alert.id, "Demo Clinician",
                         T0 + timedelta(minutes=6))
    assert esc.status == "ESCALATED"
    assert any("Rapid Response" in r for r in esc.notification_routes)
    types = {a.event_type for a in session.query(AuditLog).all()}
    assert {"ALERT_CREATED", "ALERT_ACKNOWLEDGED", "ALERT_ESCALATED"} <= types


def test_auto_resolve_after_sustained_low_risk(session):
    p = make_patient(session)
    evaluate_alerts(session, p, ev(62, "HIGH"), T0)
    for i in range(7):  # 30 minutes of low predictions
        add_prediction(session, p.id, T0 + timedelta(minutes=5 * i), 10, "LOW")
    now = T0 + timedelta(minutes=30)
    events = evaluate_alerts(session, p, ev(10, "LOW"), now)
    alert = session.query(Alert).one()
    assert alert.status == "RESOLVED" and alert.resolved_at == now
    assert any(e["type"] == "alert.resolved" for e in events)
