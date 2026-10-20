"""Camera OCR ingestion + camera alert endpoints (Stage 3).

The camera agent posts temporally-confirmed readings here. They are
stored as observations with source=CAMERA_OCR — a parallel channel:
the simulator's displayed vitals, DEMO-RISK model, XGBoost V1 model
and the existing alert engine are never touched by this router.

Safety behaviour:
  * Token-protected and rate-limited like every mutating endpoint.
  * Patient identity is validated (must exist and be MONITORING).
  * Values are re-validated server-side against plausibility ranges;
    implausible values are rejected, never stored, never scored.
  * A stale feed stores nothing and scores nothing — missing or
    stale data is never treated as a normal patient.
  * NEWS2 / sepsis / cardiac / trend rules run over confirmed
    camera readings only; lifecycle transitions are audit-logged
    and broadcast over the existing WebSocket.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.security import limiter, require_demo_token
from app.database.db import get_session
from app.models.tables import Observation, Patient
from app.services import camera_alerts
from app.services.audit import write_audit
from app.services.camera_rules import evaluate_camera_rules, qsofa_partial
from app.services.news2 import score_news2
from app.simulator.engine import hospital
from app.websocket.manager import manager

router = APIRouter(prefix="/api/v1/camera", tags=["camera"])

# Server-side plausibility — mirrors camera-agent validation.RANGES
# (keep in sync; defence in depth so a rogue/buggy agent cannot push
# impossible physiology into the record).
PLAUSIBLE_RANGES: dict[str, tuple[float, float]] = {
    "heart_rate": (20, 250),
    "spo2": (50, 100),
    "systolic_bp": (50, 260),
    "diastolic_bp": (20, 160),
    "respiratory_rate": (4, 60),
    "temperature": (30.0, 43.0),
    "mean_arterial_pressure": (30, 200),
}
UNITS = {
    "heart_rate": "BPM", "spo2": "%", "systolic_bp": "mmHg",
    "diastolic_bp": "mmHg", "respiratory_rate": "breaths/min",
    "temperature": "°C", "mean_arterial_pressure": "mmHg",
}
CAMERA_FIELDS = tuple(PLAUSIBLE_RANGES.keys())
HISTORY_WINDOW_MIN = 40.0     # trend windows need up to 30 min + slack
DEDUPE_WINDOW_MIN = 1.0       # skip identical re-stores within 1 sim-min


class ConfirmedField(BaseModel):
    value: float
    confidence: float | None = None
    samples: int | None = None


class CameraReadingsIn(BaseModel):
    patient_id: str
    camera_source: str = "unknown"
    layout: str | None = None
    screen_detected: bool = False
    freshness: str = "UNKNOWN"
    captured_at: str | None = None
    confirmed: dict[str, ConfirmedField] = Field(default_factory=dict)
    field_status: dict[str, str] = Field(default_factory=dict)
    suspected_infection: bool = False


class CameraActionIn(BaseModel):
    actor: str = "Demo Clinician"


def _now() -> datetime:
    return hospital.sim_now or datetime.utcnow()


def _history(session: Session, patient_pk: int,
             now: datetime) -> list[tuple[datetime, dict[str, float]]]:
    """Prior CAMERA_OCR snapshots (oldest first), current excluded."""
    rows = (session.query(Observation)
            .filter(Observation.patient_id == patient_pk,
                    Observation.source == "CAMERA_OCR",
                    Observation.timestamp >= now - timedelta(
                        minutes=HISTORY_WINDOW_MIN),
                    Observation.timestamp < now)
            .order_by(Observation.timestamp)
            .all())
    snapshots: dict[datetime, dict[str, float]] = {}
    for row in rows:
        if row.value is not None:
            snapshots.setdefault(row.timestamp, {})[
                row.measurement_type] = row.value
    return sorted(snapshots.items())


def _store_snapshot(session: Session, patient_pk: int,
                    snapshot: dict[str, float], quality: str,
                    now: datetime) -> int:
    stored = 0
    for field_name, value in snapshot.items():
        last = (session.query(Observation)
                .filter(Observation.patient_id == patient_pk,
                        Observation.source == "CAMERA_OCR",
                        Observation.measurement_type == field_name)
                .order_by(Observation.timestamp.desc())
                .first())
        if (last is not None and last.value == value
                and (now - last.timestamp) < timedelta(
                    minutes=DEDUPE_WINDOW_MIN)):
            continue
        session.add(Observation(
            patient_id=patient_pk, timestamp=now,
            measurement_type=field_name, value=value,
            unit=UNITS[field_name], source="CAMERA_OCR",
            quality=quality))
        stored += 1
    session.flush()
    return stored


@router.post("/readings", dependencies=[Depends(require_demo_token)])
@limiter.limit("120/minute")
async def post_readings(request: Request, body: CameraReadingsIn,
                        session: Session = Depends(get_session)):
    # Master monitoring gate: in STANDBY nothing is accepted,
    # stored or evaluated — and standby is never dressed up as a
    # normal/no-data state.
    from app.services import monitoring as monitoring_svc
    if not monitoring_svc.is_running(session):
        raise HTTPException(
            status_code=503,
            detail="Monitoring is in STANDBY — camera readings are "
                   "not accepted while monitoring is stopped.")
    patient = (session.query(Patient)
               .filter(Patient.display_id == body.patient_id)
               .first())
    if patient is None:
        raise HTTPException(status_code=404,
                            detail="Patient not found")
    if patient.status != "MONITORING":
        raise HTTPException(status_code=409,
                            detail="Patient is not currently monitored")
    now = _now()

    if body.freshness == "STALE_FEED":
        return {"stored": 0, "rejected": "stale feed",
                "news2": None, "alerts_raised": [],
                "active_alerts": [a.to_dict() for a in
                                  camera_alerts.registry.active_for(
                                      body.patient_id)]}

    # Server-side re-validation of every confirmed value.
    snapshot: dict[str, float] = {}
    rejected: dict[str, str] = {}
    for field_name, item in body.confirmed.items():
        if field_name not in PLAUSIBLE_RANGES:
            rejected[field_name] = "unknown field"
            continue
        lo, hi = PLAUSIBLE_RANGES[field_name]
        if not (lo <= item.value <= hi):
            rejected[field_name] = f"outside plausible range {lo:g}-{hi:g}"
            continue
        snapshot[field_name] = float(item.value)

    quality = ("DELAYED" if body.freshness == "STALE_DISPLAY_SUSPECT"
               else "VALID")
    history = _history(session, patient.id, now)
    stored = _store_snapshot(session, patient.id, snapshot, quality, now)

    news2 = score_news2(snapshot)
    candidates = []
    if snapshot:
        candidates = evaluate_camera_rules(
            snapshot, history, now,
            suspected_infection=body.suspected_infection)
    events = camera_alerts.registry.apply_evaluation(
        body.patient_id, body.camera_source, candidates, snapshot, now)

    for event in events:
        write_audit(
            session, f"CAMERA_ALERT_{event.event.upper()}", now,
            actor="camera-rules", patient_id=patient.id,
            metadata={"camera_alert_id": event.alert.id,
                      "kind": event.alert.kind,
                      "level": event.alert.level,
                      "title": event.alert.title,
                      "auto": event.auto,
                      "camera_source": body.camera_source})
        await manager.broadcast({
            "type": ("camera.alert.resolved" if event.event == "resolved"
                     else "camera.alert"),
            "timestamp": now.isoformat(),
            "patient_id": body.patient_id,
            "payload": event.alert.to_dict(),
        })

    camera_alerts.last_seen[body.patient_id] = {
        "received_at_real": datetime.now(timezone.utc).isoformat(),
        "sim_now": now.isoformat(),
        "camera_source": body.camera_source,
        "layout": body.layout,
        "freshness": body.freshness,
        "values": snapshot,
        "field_status": body.field_status,
        "news2": news2.to_dict(),
    }
    session.commit()

    if snapshot:
        await manager.broadcast({
            "type": "camera.reading",
            "timestamp": now.isoformat(),
            "patient_id": body.patient_id,
            "payload": camera_alerts.last_seen[body.patient_id],
        })

    return {
        "stored": stored,
        "rejected_fields": rejected,
        "news2": news2.to_dict() if snapshot else None,
        "qsofa_partial": qsofa_partial(snapshot) if snapshot else None,
        "alerts_raised": [
            {"kind": e.alert.kind, "level": e.alert.level,
             "event": e.event}
            for e in events if e.event in ("raised", "escalated")],
        "active_alerts": [a.to_dict() for a in
                          camera_alerts.registry.active_for(
                              body.patient_id)],
    }


@router.get("/status/{patient_id}")
def camera_status(patient_id: str,
                    session: Session = Depends(get_session)):
    from app.services import monitoring as monitoring_svc
    mon = monitoring_svc.current_state(session)["state"]
    seen = camera_alerts.last_seen.get(patient_id)
    active = [a.to_dict()
              for a in camera_alerts.registry.active_for(patient_id)]
    if mon != monitoring_svc.RUNNING:
        return {"patient_id": patient_id, "channel": "STANDBY",
                "monitoring": mon, "values": {}, "active_alerts": active,
                "note": "monitoring is in STANDBY — camera readings "
                        "are paused, not normal"}
    if seen is None:
        return {"patient_id": patient_id, "channel": "OFFLINE",
                "monitoring": mon,
                "values": {}, "active_alerts": active,
                "note": "no camera readings received"}
    age = (datetime.now(timezone.utc)
           - datetime.fromisoformat(seen["received_at_real"])
           ).total_seconds()
    channel = ("LIVE" if age < 30 else "STALE" if age < 120
               else "OFFLINE")
    return {"patient_id": patient_id, "channel": channel,
            "monitoring": mon,
            "age_seconds": round(age, 1), **seen,
            "active_alerts": active}


@router.get("/alerts")
def camera_alerts_list():
    return {"alerts": [a.to_dict()
                       for a in camera_alerts.registry.all_active()]}


async def _camera_action(alert_id: str, action: str, actor: str,
                         session: Session):
    reg = camera_alerts.registry
    now = _now()
    if action == "acknowledge":
        alert = reg.acknowledge(alert_id, actor, now)
    elif action == "silence":
        alert = reg.silence(alert_id, actor, now)
    else:
        alert = reg.resolve(alert_id, now)
    if alert is None:
        raise HTTPException(status_code=404,
                            detail="Camera alert not found")
    patient = (session.query(Patient)
               .filter(Patient.display_id == alert.patient_id).first())
    write_audit(session, f"CAMERA_ALERT_{action.upper()}", now,
                actor=actor,
                patient_id=patient.id if patient else None,
                metadata={"camera_alert_id": alert.id,
                          "kind": alert.kind, "level": alert.level})
    session.commit()
    payload = alert.to_dict()
    await manager.broadcast({
        "type": ("camera.alert.resolved" if action == "resolve"
                 else "camera.alert.updated"),
        "timestamp": now.isoformat(),
        "patient_id": alert.patient_id,
        "payload": payload,
    })
    return payload


@router.post("/alerts/{alert_id}/acknowledge",
             dependencies=[Depends(require_demo_token)])
@limiter.limit("60/minute")
async def camera_acknowledge(request: Request, alert_id: str,
                             body: CameraActionIn,
                             session: Session = Depends(get_session)):
    return await _camera_action(alert_id, "acknowledge", body.actor,
                                session)


@router.post("/alerts/{alert_id}/silence",
             dependencies=[Depends(require_demo_token)])
@limiter.limit("60/minute")
async def camera_silence(request: Request, alert_id: str,
                         body: CameraActionIn,
                         session: Session = Depends(get_session)):
    return await _camera_action(alert_id, "silence", body.actor, session)


@router.post("/alerts/{alert_id}/resolve",
             dependencies=[Depends(require_demo_token)])
@limiter.limit("60/minute")
async def camera_resolve(request: Request, alert_id: str,
                         body: CameraActionIn,
                         session: Session = Depends(get_session)):
    return await _camera_action(alert_id, "resolve", body.actor, session)
