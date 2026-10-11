"""Patient snapshots: join the latest observations + risk prediction into
the shape the API serves. Used by /patients, /dashboard and /analytics so
every screen reads the same state — nothing is re-derived per page.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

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
# Batched snapshot retrieval (analytics optimization V2).
#
# V1 used ROW_NUMBER() window functions (6 queries). On PostgreSQL with a
# large observations table, the window sorts are CPU-heavy (10-13s).
# V2 uses LATERAL joins which leverage the composite indexes
# (ix_obs_patient_time, ix_risk_patient_time, ix_v1_pred_patient_hour)
# for efficient per-patient Top-N index scans.
#
# patient_snapshot() itself is unchanged and remains the standalone path.
# ---------------------------------------------------------------------------

from sqlalchemy import text as _sa_text


def _is_postgres(session: Session) -> bool:
    """True if the session binds to PostgreSQL (supports LATERAL/unnest)."""
    try:
        return session.bind.dialect.name == "postgresql"
    except Exception:
        return False


def _batch_latest_vitals(session: Session, patient_ids: list[int]):
    """patient_id -> (vitals dict, measured_at, data_quality).

    Mirrors _latest_vitals(). LATERAL join uses ix_obs_patient_time
    for efficient per-patient Top-240 index scans (PostgreSQL).
    Falls back to per-patient queries on SQLite.
    """
    if not patient_ids:
        return {}
    if not _is_postgres(session):
        return {pid: _latest_vitals(session, pid) for pid in patient_ids}
    pids_str = ",".join(str(int(pid)) for pid in patient_ids)
    sql = _sa_text(f"""
        SELECT o.patient_id, o.timestamp, o.measurement_type, o.value, o.quality
        FROM unnest(ARRAY[{pids_str}]) AS p(pid)
        CROSS JOIN LATERAL (
            SELECT patient_id, timestamp, measurement_type, value, quality
            FROM observations
            WHERE patient_id = p.pid
              AND measurement_type IN ('heart_rate','respiratory_rate','systolic_bp','diastolic_bp','mean_arterial_pressure','spo2','temperature')
            ORDER BY timestamp DESC, id DESC
            LIMIT 240
        ) o
        ORDER BY o.patient_id, o.timestamp DESC
    """)
    rows = session.execute(sql).fetchall()
    by_patient: dict[int, list] = {}
    for r in rows:
        obj = type("Obs", (), {
            "timestamp": r[1], "measurement_type": r[2],
            "value": r[3], "quality": r[4],
        })()
        by_patient.setdefault(r[0], []).append(obj)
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
            for r in prows:
                if vitals[r.measurement_type] is None and r.quality == "VALID" \
                        and r.value is not None:
                    vitals[r.measurement_type] = r.value
        result[pid] = (vitals, measured_at, data_quality)
    return result


def _batch_latest_predictions(session: Session, patient_ids: list[int]):
    """patient_id -> latest RiskPrediction or None.

    Mirrors latest_prediction(). LATERAL uses ix_risk_patient_time.
    Falls back to per-patient queries on SQLite.
    """
    if not patient_ids:
        return {pid: None for pid in patient_ids}
    if not _is_postgres(session):
        return {pid: latest_prediction(session, pid) for pid in patient_ids}
    pids_str = ",".join(str(int(pid)) for pid in patient_ids)
    sql = _sa_text(f"""
        SELECT r.id, r.patient_id, r.timestamp, r.risk_probability,
               r.risk_level, r.contributors, r.model_version
        FROM unnest(ARRAY[{pids_str}]) AS p(pid)
        CROSS JOIN LATERAL (
            SELECT id, patient_id, timestamp, risk_probability,
                   risk_level, contributors, model_version
            FROM risk_predictions
            WHERE patient_id = p.pid
            ORDER BY timestamp DESC, id DESC
            LIMIT 1
        ) r
    """)
    rows = session.execute(sql, {}).fetchall()
    result = {pid: None for pid in patient_ids}
    for r in rows:
        obj = type("Pred", (), {
            "patient_id": r[1], "timestamp": r[2], "risk_probability": r[3],
            "risk_level": r[4], "contributors": r[5] or [],
            "model_version": r[6],
        })()
        result[r[1]] = obj
    return result


def _batch_risk_30m_ago(session: Session, preds: dict):
    """patient_id -> risk probability from 30 min ago, or None.

    Mirrors risk_30m_ago(). LATERAL with per-patient ref timestamps.
    Falls back to per-patient queries on SQLite.
    """
    if not _is_postgres(session):
        result = {}
        for pid, pred in preds.items():
            if pred is None:
                result[pid] = None
            else:
                result[pid] = risk_30m_ago(session, pid, pred.timestamp)
        return result
    from datetime import timedelta
    refs = {}
    for pid, pred in preds.items():
        if pred is not None:
            refs[pid] = pred.timestamp - timedelta(minutes=30)
    if not refs:
        return {pid: None for pid in preds}
    pids = list(refs.keys())
    # Format timestamps for SQL
    tvals = ", ".join(
        f"({pid}, '{refs[pid].isoformat()}')" for pid in pids
    )
    sql = _sa_text(f"""
        SELECT r.patient_id, r.risk_probability
        FROM (VALUES {tvals}) AS p(pid, ref)
        CROSS JOIN LATERAL (
            SELECT patient_id, risk_probability
            FROM risk_predictions
            WHERE patient_id = p.pid AND timestamp <= p.ref::timestamp
            ORDER BY timestamp DESC, id DESC
            LIMIT 1
        ) r
    """)
    rows = session.execute(sql).fetchall()
    result = {pid: None for pid in preds}
    for r in rows:
        result[r[0]] = r[1]
    return result


def _batch_latest_labs(session: Session, patient_ids: list[int]):
    """patient_id -> list of latest-valid lab dicts (one per type).

    Mirrors _latest_labs(): newest VALID observation per lab type wins.
    LATERAL fetches latest 60 per patient; Python-side dedup matches original.
    Falls back to per-patient queries on SQLite.
    """
    if not patient_ids:
        return {pid: [] for pid in patient_ids}
    if not _is_postgres(session):
        return {pid: _latest_labs(session, pid) for pid in patient_ids}
    pids_str = ",".join(str(int(pid)) for pid in patient_ids)
    sql = _sa_text(f"""
        SELECT o.patient_id, o.measurement_type, o.value, o.unit, o.timestamp
        FROM unnest(ARRAY[{pids_str}]) AS p(pid)
        CROSS JOIN LATERAL (
            SELECT patient_id, measurement_type, value, unit, timestamp
            FROM observations
            WHERE patient_id = p.pid
              AND measurement_type IN ('wbc','lactate','creatinine','platelets')
              AND quality = 'VALID'
            ORDER BY timestamp DESC, id ASC
            LIMIT 60
        ) o
        ORDER BY o.patient_id, o.timestamp DESC
    """)
    rows = session.execute(sql).fetchall()
    by_patient: dict[int, list] = {pid: [] for pid in patient_ids}
    for r in rows:
        by_patient[r[0]].append(r)
    result: dict[int, list] = {}
    for pid in patient_ids:
        seen: dict[str, dict] = {}
        for r in by_patient[pid]:
            mtype = r[1]
            if mtype not in seen:
                seen[mtype] = {
                    "name": mtype, "value": r[2], "unit": r[3],
                    "measured_at": r[4], "flag": lab_flag(mtype, r[2]),
                }
        result[pid] = list(seen.values())
    return result


def _batch_v1_states(session: Session, patient_ids: list[int]):
    """patient_id -> latest V1 hourly state dict or None.

    Mirrors latest_v1_state(). LATERAL uses ix_v1_pred_patient_hour.
    Falls back to per-patient queries on SQLite.
    """
    if not patient_ids:
        return {pid: None for pid in patient_ids}
    if not _is_postgres(session):
        return {pid: latest_v1_state(session, pid) for pid in patient_ids}
    pids_str = ",".join(str(int(pid)) for pid in patient_ids)
    sql = _sa_text(f"""
        SELECT v.patient_id, v.model_version, v.clinical_hour,
               v.clinical_timestamp, v.raw_score, v.calibrated_probability,
               v.threshold_positive, v.consecutive_positive_hours,
               v.elevated_state, v.persistent_alert_state
        FROM unnest(ARRAY[{pids_str}]) AS p(pid)
        CROSS JOIN LATERAL (
            SELECT patient_id, model_version, clinical_hour,
                   clinical_timestamp, raw_score, calibrated_probability,
                   threshold_positive, consecutive_positive_hours,
                   elevated_state, persistent_alert_state
            FROM v1_hourly_predictions
            WHERE patient_id = p.pid AND model_version = :vver
            ORDER BY clinical_hour DESC, id DESC
            LIMIT 1
        ) v
    """)
    rows = session.execute(sql, {"vver": V1_VERSION}).fetchall()
    result = {pid: None for pid in patient_ids}
    for r in rows:
        result[r[0]] = {
            "model_version": r[1], "clinical_hour": r[2],
            "clinical_timestamp": r[3], "raw_score": r[4],
            "calibrated_probability": r[5], "threshold_positive": r[6],
            "consecutive_positive_hours": r[7], "elevated_state": r[8],
            "persistent_alert_state": r[9], "threshold": RAW_THRESHOLD,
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
