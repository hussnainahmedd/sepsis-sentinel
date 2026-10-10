"""Patient snapshots: join the latest observations + risk prediction into
the shape the API serves. Used by /patients, /dashboard and /analytics so
every screen reads the same state — nothing is re-derived per page.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session, aliased
from sqlalchemy import func, select

from app.core.config import MODEL_VERSION
from app.models.tables import Observation, Patient, RiskPrediction
from app.models.tables import V1HourlyPrediction
from app.services.risk_service import latest_prediction, risk_30m_ago
from app.services.v1_pipeline import latest_v1_state, V1_VERSION, RAW_THRESHOLD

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


# ---------------------------------------------------------------------------
# Batched snapshot retrieval (analytics optimization).
#
# all_snapshots() above issues ~5 queries per patient (121 for 24 patients).
# Over a high-latency link (Supabase) that is ~16s. These batched equivalents
# issue 6 queries total regardless of patient count, preserving the exact
# filters, ordering, and Python-side assembly logic of patient_snapshot().
# patient_snapshot() itself is unchanged and remains the standalone path.
# ---------------------------------------------------------------------------

def _batch_latest_vitals(session: Session, patient_ids: list[int]):
    """patient_id -> (vitals dict, measured_at, data_quality).

    Mirrors _latest_vitals(): latest 240 vital observations per patient,
    newest timestamp wins for measured_at/quality, first VALID per type wins.
    """
    rn = func.row_number().over(
        partition_by=Observation.patient_id,
        order_by=(Observation.timestamp.desc(), Observation.id.desc()),
    ).label("rn")
    subq = (
        select(Observation, rn)
        .where(Observation.patient_id.in_(patient_ids),
               Observation.measurement_type.in_(VITAL_TYPES))
        .order_by(Observation.patient_id, Observation.timestamp.desc())
        .subquery()
    )
    ObsA = aliased(Observation, subq)
    rows = (
        session.query(ObsA)
        .filter(subq.c.rn <= 240)
        .order_by(ObsA.patient_id, ObsA.timestamp.desc(), ObsA.id.desc())
        .all()
    )
    by_patient: dict[int, list] = {}
    for r in rows:
        by_patient.setdefault(r.patient_id, []).append(r)
    result = {}
    for pid in patient_ids:
        prows = by_patient.get(pid, [])
        vitals: dict = {t: None for t in VITAL_TYPES}
        measured_at = None
        data_quality = "MISSING"
        if prows:
            measured_at = prows[0].timestamp
            latest_set = [r for r in prows if r.timestamp == measured_at]
            quals = [r.quality for r in latest_set]
            if all(q == "MISSING" for q in quals):
                data_quality = "MISSING"
            elif any(q in ("INVALID", "MISSING") for q in quals):
                data_quality = "DEGRADED"
            else:
                data_quality = "VALID"
            for r in prows:  # newest first; first VALID reading per type wins
                if vitals[r.measurement_type] is None and r.quality == "VALID" \
                        and r.value is not None:
                    vitals[r.measurement_type] = r.value
        result[pid] = (vitals, measured_at, data_quality)
    return result


def _batch_latest_predictions(session: Session, patient_ids: list[int]):
    """patient_id -> latest RiskPrediction or None.

    Mirrors latest_prediction(): ORDER BY timestamp DESC, first row wins.
    """
    rn = func.row_number().over(
        partition_by=RiskPrediction.patient_id,
        order_by=(RiskPrediction.timestamp.desc(),
                  RiskPrediction.id.desc()),
    ).label("rn")
    subq = (
        select(RiskPrediction, rn)
        .where(RiskPrediction.patient_id.in_(patient_ids))
        .subquery()
    )
    PredA = aliased(RiskPrediction, subq)
    rows = (
        session.query(PredA)
        .filter(subq.c.rn == 1)
        .all()
    )
    result = {pid: None for pid in patient_ids}
    for r in rows:
        result[r.patient_id] = r
    return result


def _batch_risk_30m_ago(session: Session, preds: dict):
    """patient_id -> risk probability from 30 min ago, or None.

    Mirrors risk_30m_ago(): latest prediction with timestamp <=
    (pred.timestamp - 30 minutes). Single query bounded above by the
    maximum ref time; per-patient filtering applied in Python.
    """
    from datetime import timedelta
    refs = {}
    for pid, pred in preds.items():
        if pred is not None:
            refs[pid] = pred.timestamp - timedelta(minutes=30)
    if not refs:
        return {pid: None for pid in preds}
    max_ref = max(refs.values())
    rows = (
        session.query(RiskPrediction)
        .filter(RiskPrediction.patient_id.in_(list(refs.keys())),
                RiskPrediction.timestamp <= max_ref)
        .order_by(RiskPrediction.patient_id,
                  RiskPrediction.timestamp.desc(),
                  RiskPrediction.id.desc())
        .all()
    )
    result = {pid: None for pid in preds}
    for r in rows:
        if result[r.patient_id] is None and r.timestamp <= refs[r.patient_id]:
            result[r.patient_id] = r.risk_probability
    return result


def _batch_latest_labs(session: Session, patient_ids: list[int]):
    """patient_id -> list of latest-valid lab dicts (one per type).

    Mirrors _latest_labs(): newest VALID observation per lab type wins.
    """
    rn = func.row_number().over(
        partition_by=(Observation.patient_id, Observation.measurement_type),
        order_by=(Observation.timestamp.desc(), Observation.id.desc()),
    ).label("rn")
    subq = (
        select(Observation, rn)
        .where(Observation.patient_id.in_(patient_ids),
               Observation.measurement_type.in_(LAB_TYPES),
               Observation.quality == "VALID")
        .subquery()
    )
    ObsA = aliased(Observation, subq)
    rows = (
        session.query(ObsA)
        .filter(subq.c.rn == 1)
        .order_by(ObsA.timestamp.desc(), ObsA.id.desc())
        .all()
    )
    result: dict[int, list] = {pid: [] for pid in patient_ids}
    for r in rows:
        result[r.patient_id].append({
            "name": r.measurement_type, "value": r.value, "unit": r.unit,
            "measured_at": r.timestamp,
            "flag": lab_flag(r.measurement_type, r.value),
        })
    return result


def _batch_v1_states(session: Session, patient_ids: list[int]):
    """patient_id -> latest V1 hourly state dict or None.

    Mirrors latest_v1_state(): ORDER BY clinical_hour DESC, first row wins.
    """
    rn = func.row_number().over(
        partition_by=V1HourlyPrediction.patient_id,
        order_by=(V1HourlyPrediction.clinical_hour.desc(),
                  V1HourlyPrediction.id.desc()),
    ).label("rn")
    subq = (
        select(V1HourlyPrediction, rn)
        .where(V1HourlyPrediction.patient_id.in_(patient_ids),
               V1HourlyPrediction.model_version == V1_VERSION)
        .subquery()
    )
    V1A = aliased(V1HourlyPrediction, subq)
    rows = (
        session.query(V1A)
        .filter(subq.c.rn == 1)
        .all()
    )
    result = {pid: None for pid in patient_ids}
    for r in rows:
        result[r.patient_id] = {
            "model_version": r.model_version,
            "clinical_hour": r.clinical_hour,
            "clinical_timestamp": r.clinical_timestamp,
            "raw_score": r.raw_score,
            "calibrated_probability": r.calibrated_probability,
            "threshold_positive": r.threshold_positive,
            "consecutive_positive_hours": r.consecutive_positive_hours,
            "elevated_state": r.elevated_state,
            "persistent_alert_state": r.persistent_alert_state,
            "threshold": RAW_THRESHOLD,
        }
    return result


def _assemble_snapshot(patient: Patient, vitals_data, pred,
                       base_risk, labs: list, v1_state,
                       now: datetime | None = None) -> dict:
    """Build the snapshot dict from pre-fetched components.

    Applies the identical Python logic as patient_snapshot().
    """
    vitals, measured_at, quality = vitals_data
    risk = pred.risk_probability if pred else 0.0
    level = pred.risk_level if pred else "LOW"
    contributors = pred.contributors if pred else []
    trend = 0.0
    trend_dir = "stable"
    if pred and base_risk is not None:
        trend = round(risk - base_risk, 1)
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
        "labs": labs,
        "risk": risk,
        "risk_level": level,
        "risk_trend": trend,
        "trend_direction": trend_dir,
        "contributors": contributors,
        "last_update": measured_at,
        "model_version": pred.model_version if pred else MODEL_VERSION,
        "v1": v1_state,
    }


def all_snapshots_batched(session: Session,
                          now: datetime | None = None) -> list[dict]:
    """Batched equivalent of all_snapshots(): 6 queries total.

    Same patient set, same ordering, same snapshot dicts.
    """
    patients = (
        session.query(Patient)
        .filter(Patient.status == "MONITORING")
        .order_by(Patient.bed)
        .all()
    )
    if not patients:
        return []
    patient_ids = [p.id for p in patients]

    vitals_by_pid = _batch_latest_vitals(session, patient_ids)
    preds_by_pid = _batch_latest_predictions(session, patient_ids)
    base_by_pid = _batch_risk_30m_ago(session, preds_by_pid)
    labs_by_pid = _batch_latest_labs(session, patient_ids)
    v1_by_pid = _batch_v1_states(session, patient_ids)

    snaps = [
        _assemble_snapshot(
            p,
            vitals_by_pid[p.id],
            preds_by_pid[p.id],
            base_by_pid[p.id],
            labs_by_pid[p.id],
            v1_by_pid[p.id],
            now,
        )
        for p in patients
    ]
    rank = {"CRITICAL": 0, "HIGH": 1, "MODERATE": 2, "LOW": 3}
    snaps.sort(key=lambda s: (rank.get(s["risk_level"], 4), -s["risk"]))
    return snaps
