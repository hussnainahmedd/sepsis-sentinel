"""Risk service: observations -> features -> model -> persisted prediction.

This is the single place risk is computed. API handlers and the alert
engine read the results; nothing else re-implements scoring.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import settings
from app.ml.risk_model import get_risk_model
from app.models.tables import Observation, Patient, RiskPrediction
from app.services.features import build_features, features_to_dict

_UNSET: Any = object()  # sentinel: distinguishes "not passed" from None/[]

_model = get_risk_model()
FEATURE_WINDOW_MINUTES = 130  # covers delta_30m, 60m slopes, 120m duration


def evaluate_patient(session: Session, patient: Patient, now: datetime,
                     buffer=None, prefetched_obs: list | Any = _UNSET) -> dict:
    """Compute and persist a risk prediction for one patient at `now`.

    `buffer`: optional BackfillBuffer. When provided, the 130-minute
    observation history is read from memory instead of the database.
    None = query the database (live simulation behavior).

    `prefetched_obs`: optional pre-fetched list of Observation rows for this
    patient (Stage 3B Option B). The caller (run_pass) batches the 130-minute
    window for all patients after hospital.produce(), so the batch sees this
    pass's observations in the same transaction. _UNSET = query as before.
    """
    if buffer is not None:
        # Step 2: observation buffer. Must match the SQL query exactly:
        # WHERE patient_id=X AND timestamp<=now AND timestamp>=now-130min
        # ORDER BY timestamp
        rows = buffer.get_observations(
            patient.id, now - timedelta(minutes=FEATURE_WINDOW_MINUTES), now)
        obs = [{"timestamp": r["timestamp"], "measurement_type": r["measurement_type"],
                "value": r["value"], "quality": r["quality"]} for r in rows]
    elif prefetched_obs is not _UNSET:
        # Stage 3B Option B: use batched observations. The batch query uses
        # identical filters and ordering (plus id tie-break); rows are ORM
        # Observation objects like the individual query returns.
        obs = [{"timestamp": r.timestamp, "measurement_type": r.measurement_type,
                "value": r.value, "quality": r.quality} for r in prefetched_obs]
    else:
        rows = (
            session.query(Observation)
            .filter(
                Observation.patient_id == patient.id,
                Observation.timestamp <= now,
                Observation.timestamp >= now - timedelta(minutes=FEATURE_WINDOW_MINUTES),
            )
            .order_by(Observation.timestamp)
            .all()
        )
        obs = [{"timestamp": r.timestamp, "measurement_type": r.measurement_type,
                "value": r.value, "quality": r.quality} for r in rows]
    feats = build_features(obs, now)
    result = _model.predict(feats)
    risk = round(result.risk_probability * 100, 1)
    level = settings.risk_thresholds.classify(risk)

    pred = RiskPrediction(
        patient_id=patient.id, timestamp=now, risk_probability=risk,
        risk_level=level, model_version=result.model_version,
        contributors=[c.to_dict() for c in result.contributors],
        features=features_to_dict(feats),
    )
    session.add(pred)
    session.flush()  # caller commits once per clinical pass
    return {
        "risk": risk, "level": level, "model_version": result.model_version,
        "contributors": [c.to_dict() for c in result.contributors],
        "features": feats, "prediction_id": pred.id,
    }


def risk_30m_ago(session: Session, patient_id: int, now: datetime,
                 buffer=None) -> float | None:
    """Return risk probability from 30 minutes ago, or None.

    `buffer`: optional BackfillBuffer. When provided, reads from memory.
    None = query the database.
    """
    if buffer is not None:
        return buffer.get_risk_30m_ago(patient_id, now)
    ref = now - timedelta(minutes=30)
    row = (
        session.query(RiskPrediction)
        .filter(RiskPrediction.patient_id == patient_id,
                RiskPrediction.timestamp <= ref)
        .order_by(RiskPrediction.timestamp.desc())
        .first()
    )
    return row.risk_probability if row else None


def latest_prediction(session: Session, patient_id: int) -> RiskPrediction | None:
    return (
        session.query(RiskPrediction)
        .filter(RiskPrediction.patient_id == patient_id)
        .order_by(RiskPrediction.timestamp.desc())
        .first()
    )
