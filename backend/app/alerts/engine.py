"""Alert engine.

Turns risk predictions into alert objects with deduplication, cooldown,
acknowledgement, escalation and an audit trail. Notifications in the
event prototype are SIMULATED routes — no real clinician is contacted.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.tables import Alert, Patient, RiskPrediction
from app.services.audit import write_audit

RANK = {"LOW": 0, "MODERATE": 1, "HIGH": 2, "CRITICAL": 3}
ACTIVE_STATUSES = ("NEW", "ACKNOWLEDGED", "ESCALATED")

ROUTES_BY_UNIT = {
    "ICU": ["ICU Physician route (simulated)", "ICU Nursing Station route (simulated)"],
    "Emergency": ["Emergency Physician route (simulated)", "ER Nursing Station route (simulated)"],
    "Medical Ward": ["Ward Physician route (simulated)", "Ward Nursing Station route (simulated)"],
}


def _routes_for(unit: str) -> list[str]:
    return ROUTES_BY_UNIT.get(unit, ["Attending Physician route (simulated)"]) + [
        "Command dashboard", "Alert log",
    ]


def serialize_alert(alert: Alert, patient: Patient) -> dict:
    return {
        "id": alert.id,
        "patient_id": patient.display_id,
        "bed": patient.bed,
        "unit": patient.unit,
        "severity": alert.severity,
        "risk_probability": alert.risk_probability,
        "previous_risk": alert.previous_risk,
        "trigger_reason": alert.trigger_reason,
        "contributors": alert.contributors or [],
        "status": alert.status,
        "created_at": alert.created_at,
        "acknowledged_at": alert.acknowledged_at,
        "acknowledged_by": alert.acknowledged_by,
        "escalated_at": alert.escalated_at,
        "resolved_at": alert.resolved_at,
        "notification_routes": alert.notification_routes or [],
    }


def _recent_alert(session: Session, patient_id: int, since: datetime) -> Alert | None:
    return (
        session.query(Alert)
        .filter(Alert.patient_id == patient_id, Alert.created_at >= since)
        .order_by(Alert.created_at.desc())
        .first()
    )


def _create_alert(session: Session, patient: Patient, now: datetime,
                  severity: str, risk: float, previous_risk: float,
                  reason: str, contributors: list) -> Alert:
    alert = Alert(
        patient_id=patient.id, created_at=now, severity=severity,
        risk_probability=risk, previous_risk=previous_risk,
        trigger_reason=reason, contributors=contributors, status="NEW",
        notification_routes=_routes_for(patient.unit),
    )
    session.add(alert)
    session.flush()
    write_audit(session, "ALERT_CREATED", now, patient_id=patient.id,
                alert_id=alert.id,
                metadata={"severity": severity, "risk": risk, "reason": reason,
                          "routes": alert.notification_routes})
    session.flush()  # caller commits once per clinical pass
    return alert


_UNSET: Any = object()  # sentinel: distinguishes "not passed" from None


def evaluate_alerts(session: Session, patient: Patient, evaluation: dict,
                    now: datetime,
                    risk_30m_ago_value: float | None | Any = _UNSET,
                    prev_data: tuple[float, str] | None | Any = _UNSET,
                    autoresolve_data: list[tuple] | None | Any = _UNSET,
                    buffer: Any | None = None) -> list[dict]:
    """Apply alert rules after a fresh prediction. Returns WS-ready events.

    `risk_30m_ago_value`: optional pre-computed risk_30m_ago result. The
    caller (run_pass) already queries this for trend calculation with
    identical (patient, now) and no intervening risk-history writes, so
    passing it avoids a duplicate query. _UNSET = query as before.

    `prev_data`: optional pre-computed (risk_probability, risk_level) of
    the latest prediction with timestamp < now, or None if none exists.
    The caller (run_pass) batches this for all patients with identical
    (patient, now); no risk-history writes for this patient occur between
    the batch and this call (the just-inserted prediction has
    timestamp == now, excluded by strict <). _UNSET = query as before.

    `autoresolve_data`: optional pre-computed list of (timestamp,
    risk_probability) tuples for this patient with timestamp >= window_start,
    EXCLUDING the current pass's prediction (which is flushed after the
    batch runs). The caller appends the current prediction before passing.
    _UNSET = query as before.

    `buffer`: optional BackfillBuffer. When provided, the previous-prediction
    and auto-resolve window queries are served from memory. None = query DB.
    """
    rules = settings.alert_rules
    thresholds = settings.risk_thresholds
    risk: float = evaluation["risk"]
    level: str = evaluation["level"]
    events: list[dict] = []

    # Previous prediction (the one before the just-persisted current one).
    # Step 1: Use buffer if available (matches SQL exactly).
    # Step 1b: Use batched prev_data if provided (Stage 3B Option A).
    if prev_data is not _UNSET:
        if prev_data is not None:
            prev_risk_val, prev_level = prev_data
            # Create a lightweight stand-in for the ORM object.
            # Only risk_level and risk_probability are accessed below.
            class _Prev:
                pass
            prev = _Prev()
            prev.risk_level = prev_level
            prev.risk_probability = prev_risk_val
        else:
            prev = None
    elif buffer is not None:
        prev_data = buffer.get_prev_prediction(patient.id, now)
        if prev_data is not None:
            prev_risk_val, prev_level = prev_data
            # Create a lightweight stand-in for the ORM object.
            # Only risk_level and risk_probability are accessed below.
            class _Prev:
                pass
            prev = _Prev()
            prev.risk_level = prev_level
            prev.risk_probability = prev_risk_val
        else:
            prev = None
    else:
        prev = (
            session.query(RiskPrediction)
            .filter(RiskPrediction.patient_id == patient.id,
                    RiskPrediction.timestamp < now)
            .order_by(RiskPrediction.timestamp.desc(),
                      RiskPrediction.id.desc())
            .first()
        )
    prev_level = prev.risk_level if prev else "LOW"
    prev_risk_val = prev.risk_probability if prev else risk

    from app.services.risk_service import risk_30m_ago
    # Reuse the caller's value when provided (identical patient/now, no
    # risk-history writes between the two call sites in run_pass).
    # _UNSET (not None) means "not provided" — None is a valid cached result.
    risk_30m = (risk_30m_ago_value if risk_30m_ago_value is not _UNSET
                else risk_30m_ago(session, patient.id, now))

    trigger_reason: str | None = None
    if RANK[level] >= RANK["HIGH"] and RANK[level] > RANK[prev_level]:
        trigger_reason = f"Risk crossed into {level} band"
    elif (risk_30m is not None
          and risk - risk_30m >= rules.rapid_rise_delta
          and risk >= thresholds.moderate):
        trigger_reason = (f"Rapid risk increase "
                          f"(+{risk - risk_30m:.0f} points in 30 min)")
    elif RANK[level] >= RANK["HIGH"]:
        last = _recent_alert(session, patient.id,
                             now - timedelta(minutes=rules.cooldown_minutes))
        if last is None:
            trigger_reason = "Persistent elevated risk"

    if trigger_reason:
        cooldown_since = now - timedelta(minutes=rules.cooldown_minutes)
        active = (
            session.query(Alert)
            .filter(Alert.patient_id == patient.id,
                    Alert.status.in_(ACTIVE_STATUSES))
            .order_by(Alert.created_at.desc())
            .first()
        )
        # An unacknowledged alert of the same or higher severity is
        # already on the board — never duplicate it. After an
        # acknowledgement, a persistent-elevation reminder may fire
        # once the cooldown has passed.
        suppressed = (
            active is not None
            and RANK[active.severity] >= RANK[level]
            and (active.status in ("NEW", "ESCALATED")
                 or active.created_at >= cooldown_since)
        )
        if not suppressed:
            alert = _create_alert(
                session, patient, now, level, risk, prev_risk_val,
                trigger_reason, evaluation["contributors"])
            events.append({"type": "alert.created", "alert": alert})

    # Auto-resolution: sustained low risk closes the loop.
    if risk < rules.auto_resolve_below:
        window_start = now - timedelta(minutes=rules.auto_resolve_minutes)
        # Step 1: Use buffer if available (matches SQL exactly).
        # Step 1b: Use batched autoresolve_data if provided (Stage 4).
        if autoresolve_data is not _UNSET:
            # autoresolve_data contains historical (timestamp, prob) tuples;
            # the caller appends the current prediction (timestamp=now).
            # Build stand-ins matching what the logic below expects.
            class _RiskPoint:
                pass
            recent = []
            for ts, prob in autoresolve_data:
                rp = _RiskPoint()
                rp.timestamp = ts
                rp.risk_probability = prob
                recent.append(rp)
        elif buffer is not None:
            recent_data = buffer.get_risk_window(patient.id, window_start)
            # Convert to stand-ins with timestamp and risk_probability.
            # The logic below uses min(p.timestamp) and p.risk_probability.
            class _RiskPoint:
                pass
            recent = []
            for ts, prob, _ in recent_data:
                rp = _RiskPoint()
                rp.timestamp = ts
                rp.risk_probability = prob
                recent.append(rp)
        else:
            recent = (
                session.query(RiskPrediction)
                .filter(RiskPrediction.patient_id == patient.id,
                        RiskPrediction.timestamp >= window_start)
                .all()
            )
        spans = (recent and min(p.timestamp for p in recent) <= window_start
                 and all(p.risk_probability < rules.auto_resolve_below
                         for p in recent))
        if spans:
            actives = (
                session.query(Alert)
                .filter(Alert.patient_id == patient.id,
                        Alert.status.in_(ACTIVE_STATUSES))
                .all()
            )
            for alert in actives:
                alert.status = "RESOLVED"
                alert.resolved_at = now
                write_audit(session, "ALERT_RESOLVED", now,
                            patient_id=patient.id, alert_id=alert.id,
                            metadata={"risk": risk})
                events.append({"type": "alert.resolved", "alert": alert})
            if actives:
                session.flush()

    return events


def acknowledge_alert(session: Session, alert_id: int, actor: str,
                      now: datetime) -> Alert | None:
    alert = session.get(Alert, alert_id)
    if alert is None:
        return None
    if alert.status in ("NEW", "ESCALATED"):
        alert.status = "ACKNOWLEDGED"
        alert.acknowledged_at = now
        alert.acknowledged_by = actor
        write_audit(session, "ALERT_ACKNOWLEDGED", now, actor=actor,
                    patient_id=alert.patient_id, alert_id=alert.id)
        session.commit()
    return alert


def escalate_alert(session: Session, alert_id: int, actor: str,
                   now: datetime) -> Alert | None:
    alert = session.get(Alert, alert_id)
    if alert is None:
        return None
    if alert.status in ("NEW", "ACKNOWLEDGED"):
        alert.status = "ESCALATED"
        alert.escalated_at = now
        routes = list(alert.notification_routes or [])
        rapid = "Rapid Response Team route (simulated)"
        if rapid not in routes:
            routes.append(rapid)
        alert.notification_routes = routes
        write_audit(session, "ALERT_ESCALATED", now, actor=actor,
                    patient_id=alert.patient_id, alert_id=alert.id,
                    metadata={"routes": routes})
        session.commit()
    return alert
