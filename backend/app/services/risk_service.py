"""Risk service: observations -> features -> model -> persisted prediction.

This is the single place risk is computed. API handlers and the alert
engine read the results; nothing else re-implements scoring.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.core.config import settings
from app.ml.risk_model import get_risk_model
from app.models.tables import Observation, Patient, RiskPrediction
from app.services.features import build_features, features_to_dict

_model = get_risk_model()
FEATURE_WINDOW_MINUTES = 130  # covers delta_30m, 60m slopes, 120m duration


def evaluate_patient(session: Session, patient: Patient, now: datetime) -> dict:
    """Compute and persist a risk prediction for one patient at `now`."""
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


def risk_30m_ago(session: Session, patient_id: int, now: datetime) -> float | None:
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
