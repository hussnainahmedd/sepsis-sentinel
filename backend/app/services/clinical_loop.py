"""The clinical loop: simulator -> persistence -> risk -> alerts -> events.

One tick = one pass. Used identically for the 6-hour backfill at startup
and for live ticks, so the system a judge sees at t=0 was produced by
exactly the pipeline that keeps running afterwards.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.alerts.engine import evaluate_alerts, serialize_alert
from app.models.tables import Patient
from app.services import risk_service
from app.simulator.engine import VirtualHospital


def run_pass(session: Session, hospital: VirtualHospital,
             minutes: float) -> list[dict]:
    """Advance simulation by `minutes`, evaluate every patient, and
    return WebSocket-ready event envelopes."""
    updates = hospital.produce(session, minutes)
    now = hospital.sim_now
    events: list[dict] = []

    for upd in updates:
        patient = session.get(Patient, upd["db_id"])
        if patient is None:
            continue
        evaluation = risk_service.evaluate_patient(session, patient, now)
        risk_prev = risk_service.risk_30m_ago(session, patient.id, now)
        trend = evaluation["risk"] - risk_prev if risk_prev is not None else 0.0
        if trend >= 8:
            trend_dir = "rapidly_rising"
        elif trend >= 2:
            trend_dir = "rising"
        elif trend <= -2:
            trend_dir = "falling"
        else:
            trend_dir = "stable"

        payload = {
            "display_id": patient.display_id,
            "bed": patient.bed,
            "unit": patient.unit,
            "vitals": {**upd["vitals"], "measured_at": upd["measured_at"]},
            "data_quality": upd["data_quality"],
            "labs": upd["labs"],
            "risk": evaluation["risk"],
            "risk_level": evaluation["level"],
            "risk_trend": round(trend, 1),
            "trend_direction": trend_dir,
            "contributors": evaluation["contributors"],
            "last_update": now,
        }
        events.append({
            "type": "patient.updated", "timestamp": now,
            "patient_id": patient.display_id, "payload": payload,
        })

        for alert_event in evaluate_alerts(session, patient, evaluation, now):
            alert = alert_event["alert"]
            events.append({
                "type": alert_event["type"], "timestamp": now,
                "patient_id": patient.display_id,
                "payload": serialize_alert(alert, patient),
            })
    session.commit()
    return events


def run_backfill(session: Session, hospital: VirtualHospital,
                 total_minutes: float = 360.0, step_minutes: float = 5.0) -> None:
    steps = int(total_minutes / step_minutes)
    for _ in range(steps):
        run_pass(session, hospital, step_minutes)
