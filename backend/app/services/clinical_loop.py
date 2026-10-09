"""The clinical loop: simulator -> persistence -> risk -> alerts -> events.

One tick = one pass. Used identically for the 6-hour backfill at startup
and for live ticks, so the system a judge sees at t=0 was produced by
exactly the pipeline that keeps running afterwards.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.alerts.engine import evaluate_alerts, serialize_alert
from app.core.config import settings
from app.models.tables import Alert, Patient
from app.services import risk_service, snapshots, v1_pipeline
from app.simulator.engine import VirtualHospital

# Stage 3: last V1 clinical hour already pushed per patient over the WS
# stream. The database is the source of truth; this only suppresses
# repeated duplicate V1 payloads on ticks where no new hourly V1
# prediction exists. Keyed by patient id -> clinical_hour (None = none).
_last_v1_hour_sent: dict[int, int | None] = {}


def _v1_ws_state(session: Session, patient: Patient) -> dict | None:
    """V1 state to include in the patient.updated WS envelope, or None.

    Returns the latest V1 state only when a NEW hourly prediction landed
    since the last broadcast for this patient; otherwise None (the
    frontend keeps its last-known state). Absent key = "no change".
    """
    latest = v1_pipeline.latest_v1_state(session, patient.id)
    latest_hour = latest["clinical_hour"] if latest else None
    if latest_hour != _last_v1_hour_sent.get(patient.id):
        _last_v1_hour_sent[patient.id] = latest_hour
        return latest
    return None


def run_pass(session: Session, hospital: VirtualHospital,
             minutes: float) -> list[dict]:
    """Advance simulation by `minutes`, evaluate every patient, and
    return WebSocket-ready event envelopes."""
    updates, transitions = hospital.produce(session, minutes)
    now = hospital.sim_now
    events: list[dict] = []
    # Turnover transitions -> additive WebSocket events. The frontend store
    # handles patient.admitted / patient.discharged; alert.resolved keeps the
    # alert board honest for discharge-resolved alerts.
    for t in transitions:
        if t["kind"] == "discharged":
            events.append({
                "type": "patient.discharged", "timestamp": now,
                "patient_id": t["display_id"],
                "payload": {"display_id": t["display_id"], "bed": t["bed"]},
            })
        elif t["kind"] == "admitted":
            new_patient = session.get(Patient, t["db_id"])
            events.append({
                "type": "patient.admitted", "timestamp": now,
                "patient_id": t["display_id"],
                "payload": snapshots.patient_snapshot(session, new_patient),
            })
        elif t["kind"] == "alert_resolved":
            alert = session.get(Alert, t["alert_id"])
            pat = session.get(Patient, t["db_id"])
            events.append({
                "type": "alert.resolved", "timestamp": now,
                "patient_id": t["display_id"],
                "payload": serialize_alert(alert, pat),
            })

    for upd in updates:
        patient = session.get(Patient, upd["db_id"])
        if patient is None:
            continue
        # Stage 2: frozen V1 hourly scoring. Gated by RISK_MODEL_MODE:
        # "demo" (default) skips V1 entirely; "parallel"/"v1" score each
        # completed clinical hour idempotently. V1 never runs per-tick —
        # score_due_hours no-ops once the current hour is scored.
        # ("v1" currently mirrors "parallel"; true V1-driven UI cutover
        # is Stage 3 work.)
        v1_state: dict | None = None
        if settings.risk_model_mode in ("parallel", "v1"):
            for alert_event in v1_pipeline.score_due_hours(session, patient, now):
                alert = alert_event["alert"]
                events.append({
                    "type": alert_event["type"], "timestamp": now,
                    "patient_id": patient.display_id,
                    "payload": serialize_alert(alert, patient),
                })
            # Stage 3: push V1 state over the existing patient.updated
            # envelope, but only when a NEW hourly prediction landed —
            # the frontend keeps its last-known V1 state otherwise.
            v1_state = _v1_ws_state(session, patient)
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
        # Stage 3: v1 key present only when a new hourly V1 prediction
        # landed this pass; absent = "no change, keep existing state".
        if v1_state is not None:
            payload["v1"] = v1_state
        events.append({
            "type": "patient.updated", "timestamp": now,
            "patient_id": patient.display_id, "payload": payload,
        })

        for alert_event in evaluate_alerts(session, patient, evaluation, now,
                                             risk_30m_ago_value=risk_prev):
            alert = alert_event["alert"]
            events.append({
                "type": alert_event["type"], "timestamp": now,
                "patient_id": patient.display_id,
                "payload": serialize_alert(alert, patient),
            })
    session.commit()
    return events


def run_backfill(session: Session, hospital: VirtualHospital,
                 total_minutes: float = 360.0, step_minutes: float = 5.0,
                 progress_cb=None) -> None:
    """Run the 6h history backfill. progress_cb(completed, total) fires
    after each pass when given — used by the reset worker to publish
    backfill progress; None keeps the historical call signature."""
    steps = int(total_minutes / step_minutes)
    for i in range(steps):
        run_pass(session, hospital, step_minutes)
        if progress_cb is not None:
            progress_cb(i + 1, steps)
