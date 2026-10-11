"""Patient endpoints."""
from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.database.db import get_session
from app.models.tables import Alert, Observation, Patient, RiskPrediction
from app.services import snapshots as snap
from app.services.snapshots import lab_flag

router = APIRouter(prefix="/api/v1/patients", tags=["patients"])


def _get_patient(session: Session, display_id: str) -> Patient:
    patient = (
        session.query(Patient)
        .filter(Patient.display_id == display_id.upper())
        .first()
    )
    if patient is None:
        raise HTTPException(status_code=404, detail=f"Patient {display_id} not found")
    return patient


@router.get("")
def list_patients(session: Session = Depends(get_session)):
    return snap.all_snapshots_batched(session)


@router.get("/{display_id}")
def get_patient(display_id: str, session: Session = Depends(get_session)):
    patient = _get_patient(session, display_id)
    return snap.patient_snapshot(session, patient)


@router.get("/{display_id}/observations")
def get_observations(
    display_id: str,
    hours: float = Query(6.0, gt=0, le=48),
    measurement_type: str | None = None,
    session: Session = Depends(get_session),
):
    patient = _get_patient(session, display_id)
    latest = (
        session.query(Observation.timestamp)
        .filter(Observation.patient_id == patient.id)
        .order_by(Observation.timestamp.desc())
        .first()
    )
    if latest is None:
        return []
    since = latest[0] - timedelta(hours=hours)
    q = session.query(Observation).filter(
        Observation.patient_id == patient.id,
        Observation.timestamp >= since,
    )
    if measurement_type:
        q = q.filter(Observation.measurement_type == measurement_type)
    rows = q.order_by(Observation.timestamp).all()
    if len(rows) > 900:  # stride-sample: charts stay light
        stride = -(-len(rows) // 900)
        sampled = rows[::stride]
        # Never drop the newest point: the chart endpoint must agree with
        # the header vitals, which read this same latest observation.
        if sampled[-1] is not rows[-1]:
            sampled.append(rows[-1])
        rows = sampled
    return [
        {"timestamp": r.timestamp, "measurement_type": r.measurement_type,
         "value": r.value, "unit": r.unit, "source": r.source,
         "quality": r.quality}
        for r in rows
    ]


@router.get("/{display_id}/risk-history")
def get_risk_history(
    display_id: str,
    hours: float = Query(6.0, gt=0, le=48),
    session: Session = Depends(get_session),
):
    patient = _get_patient(session, display_id)
    latest = (
        session.query(RiskPrediction.timestamp)
        .filter(RiskPrediction.patient_id == patient.id)
        .order_by(RiskPrediction.timestamp.desc())
        .first()
    )
    if latest is None:
        return []
    since = latest[0] - timedelta(hours=hours)
    rows = (
        session.query(RiskPrediction)
        .filter(RiskPrediction.patient_id == patient.id,
                RiskPrediction.timestamp >= since)
        .order_by(RiskPrediction.timestamp)
        .all()
    )
    if len(rows) > 720:
        stride = -(-len(rows) // 720)
        sampled = rows[::stride]
        # Never drop the newest point: the trajectory endpoint must agree
        # with the header risk, which reads this same latest prediction.
        if sampled[-1] is not rows[-1]:
            sampled.append(rows[-1])
        rows = sampled
    return [
        {"timestamp": r.timestamp, "risk_probability": r.risk_probability,
         "risk_level": r.risk_level}
        for r in rows
    ]


@router.get("/{display_id}/timeline")
def get_timeline(display_id: str, session: Session = Depends(get_session)):
    """Clinical timeline assembled from real stored events: risk band
    changes, alerts and laboratory sets."""
    patient = _get_patient(session, display_id)
    events: list[dict] = []

    preds = (
        session.query(RiskPrediction)
        .filter(RiskPrediction.patient_id == patient.id)
        .order_by(RiskPrediction.timestamp)
        .all()
    )
    level_rank = {"LOW": 0, "MODERATE": 1, "HIGH": 2, "CRITICAL": 3}
    prev_rank = 0
    for p in preds:
        r = level_rank[p.risk_level]
        if r != prev_rank:
            top = (p.contributors or [{}])[0]
            events.append({
                "timestamp": p.timestamp,
                "kind": "risk",
                "title": f"Risk {'increased' if r > prev_rank else 'decreased'} "
                         f"to {p.risk_level} ({p.risk_probability:.0f}%)",
                "detail": f"Leading contributor: {top.get('label', '—')}"
                          if top.get("label") else "",
                "severity": p.risk_level.lower(),
            })
            prev_rank = r

    alerts = (
        session.query(Alert)
        .filter(Alert.patient_id == patient.id)
        .order_by(Alert.created_at)
        .all()
    )
    for a in alerts:
        events.append({
            "timestamp": a.created_at, "kind": "alert",
            "title": f"{a.severity} alert generated",
            "detail": a.trigger_reason, "severity": a.severity.lower(),
        })
        if a.acknowledged_at:
            events.append({
                "timestamp": a.acknowledged_at, "kind": "alert",
                "title": "Alert acknowledged",
                "detail": f"by {a.acknowledged_by or 'clinical team'}",
                "severity": "info",
            })
        if a.escalated_at:
            events.append({
                "timestamp": a.escalated_at, "kind": "alert",
                "title": "Alert escalated",
                "detail": "Rapid Response Team route triggered (simulated)",
                "severity": "high",
            })
        if a.resolved_at:
            events.append({
                "timestamp": a.resolved_at, "kind": "alert",
                "title": "Alert resolved",
                "detail": "Risk returned below the moderate threshold",
                "severity": "info",
            })

    lab_rows = (
        session.query(Observation)
        .filter(Observation.patient_id == patient.id,
                Observation.measurement_type.in_(snap.LAB_TYPES),
                Observation.quality == "VALID")
        .order_by(Observation.timestamp)
        .all()
    )
    by_time: dict = {}
    for r in lab_rows:
        by_time.setdefault(r.timestamp, []).append(r)
    for ts, rs in by_time.items():
        detail = " · ".join(
            f"{r.measurement_type.upper()} {r.value:g}"
            f"{' ↑' if lab_flag(r.measurement_type, r.value) == 'high' else ' ↓' if lab_flag(r.measurement_type, r.value) == 'low' else ''}"
            for r in rs
        )
        events.append({
            "timestamp": ts, "kind": "lab",
            "title": "Laboratory results received",
            "detail": detail, "severity": "info",
        })

    events.sort(key=lambda e: e["timestamp"], reverse=True)
    return events[:60]
