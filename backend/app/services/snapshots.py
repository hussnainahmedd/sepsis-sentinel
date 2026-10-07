"""Patient snapshots: join the latest observations + risk prediction into
the shape the API serves. Used by /patients, /dashboard and /analytics so
every screen reads the same state — nothing is re-derived per page.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from app.core.config import MODEL_VERSION
from app.models.tables import Observation, Patient, RiskPrediction
from app.services.risk_service import latest_prediction, risk_30m_ago
from app.services.v1_pipeline import latest_v1_state

VITAL_TYPES = ["heart_rate", "respiratory_rate", "systolic_bp", "diastolic_bp",
               "mean_arterial_pressure", "spo2", "temperature"]
LAB_TYPES = ["wbc", "lactate", "creatinine", "platelets"]

LAB_RANGES = {  # (low, high) reference ranges for flagging only
    "wbc": (4.0, 11.0), "lactate": (0.5, 2.0),
    "creatinine": (0.6, 1.2), "platelets": (150.0, 400.0),
}


def lab_flag(name: str, value: float) -> str:
    lo, hi = LAB_RANGES.get(name, (None, None))
    if lo is not None and value < lo:
        return "low"
    if hi is not None and value > hi:
        return "high"
    return "normal"


def _latest_vitals(session: Session, patient_id: int):
    rows = (
        session.query(Observation)
        .filter(Observation.patient_id == patient_id,
                Observation.measurement_type.in_(VITAL_TYPES))
        .order_by(Observation.timestamp.desc())
        .limit(240)
        .all()
    )
    vitals: dict = {t: None for t in VITAL_TYPES}
    measured_at = None
    data_quality = "MISSING"
    if rows:
        measured_at = rows[0].timestamp
        latest_set = [r for r in rows if r.timestamp == measured_at]
        quals = [r.quality for r in latest_set]
        if all(q == "MISSING" for q in quals):
            data_quality = "MISSING"
        elif any(q in ("INVALID", "MISSING") for q in quals):
            data_quality = "DEGRADED"
        else:
            data_quality = "VALID"
        for r in rows:  # newest first; first VALID reading per type wins
            if vitals[r.measurement_type] is None and r.quality == "VALID" \
                    and r.value is not None:
                vitals[r.measurement_type] = r.value
    return vitals, measured_at, data_quality


def _latest_labs(session: Session, patient_id: int) -> list[dict]:
    rows = (
        session.query(Observation)
        .filter(Observation.patient_id == patient_id,
                Observation.measurement_type.in_(LAB_TYPES),
                Observation.quality == "VALID")
        .order_by(Observation.timestamp.desc())
        .limit(60)
        .all()
    )
    seen: dict[str, dict] = {}
    for r in rows:
        if r.measurement_type not in seen:
            seen[r.measurement_type] = {
                "name": r.measurement_type, "value": r.value, "unit": r.unit,
                "measured_at": r.timestamp, "flag": lab_flag(r.measurement_type, r.value),
            }
    return list(seen.values())


def patient_snapshot(session: Session, patient: Patient,
                     now: datetime | None = None) -> dict:
    vitals, measured_at, quality = _latest_vitals(session, patient.id)
    pred = latest_prediction(session, patient.id)
    risk = pred.risk_probability if pred else 0.0
    level = pred.risk_level if pred else "LOW"
    contributors = pred.contributors if pred else []
    ref_time = now or (pred.timestamp if pred else None)
    trend = 0.0
    trend_dir = "stable"
    if pred:
        base = risk_30m_ago(session, patient.id, pred.timestamp)
        if base is not None:
            trend = round(risk - base, 1)
    if trend >= 8:
        trend_dir = "rapidly_rising"
    elif trend >= 2:
        trend_dir = "rising"
    elif trend <= -2:
        trend_dir = "falling"

    return {
        "display_id": patient.display_id,
        "bed": patient.bed,
        "unit": patient.unit,
        "age_group": patient.age_group,
        "sex": patient.sex,
        "scenario": patient.scenario,
        "status": patient.status,
        "vitals": {**vitals, "measured_at": measured_at,
                   "data_quality": quality},
        "labs": _latest_labs(session, patient.id),
        "risk": risk,
        "risk_level": level,
        "risk_trend": trend,
        "trend_direction": trend_dir,
        "contributors": contributors,
        "last_update": measured_at,
        "model_version": pred.model_version if pred else MODEL_VERSION,
        # Stage 2: optional V1 hourly state for Stage-3 display. None until
        # the patient has a scored clinical hour; the existing frontend
        # ignores unknown keys.
        "v1": latest_v1_state(session, patient.id),
    }


def all_snapshots(session: Session, now: datetime | None = None) -> list[dict]:
    # Live board shows current patients only; discharged rows stay in
    # history and remain reachable via the per-patient endpoints.
    patients = (
        session.query(Patient)
        .filter(Patient.status == "MONITORING")
        .order_by(Patient.bed)
        .all()
    )
    snaps = [patient_snapshot(session, p, now) for p in patients]
    # Attention first: critical at the top, then by risk descending.
    rank = {"CRITICAL": 0, "HIGH": 1, "MODERATE": 2, "LOW": 3}
    snaps.sort(key=lambda s: (rank.get(s["risk_level"], 4), -s["risk"]))
    return snaps
