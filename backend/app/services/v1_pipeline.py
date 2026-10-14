"""Stage 2: frozen V1 hourly clinical-time inference + locked persistence policy.

STAGE 2 runs the frozen SEPSIS-SENTINEL-V1 model on HOURLY clinical
boundaries, persists raw_score + calibrated_probability separately, and
evaluates the locked policy (raw >= 0.60, 2 consecutive hourly positives
=> persistent alert).

Design notes:

* CLINICAL TIME, not wall time: hours are derived from each patient's
  clinical admission timestamp and the simulator's canonical sim_now.
  Pausing halts sim_now, so no fake clinical hours are ever created, and
  the logic is independent of simulation speed (2 min/tick standard,
  4 min/tick event demo, ...).
* HOURLY BUCKETING RULE (documented contract): for clinical hour H and
  variable V, the raw hourly value is the LATEST VALID observation
  (quality == "VALID", value not None) with timestamp inside hour H's
  window [admission + H hours, admission + (H+1) hours). If no such
  observation exists the value is NaN. We do NOT forward-fill the raw
  value and claim missing=0: training distinguishes raw availability
  (X_missing) from the forward-filled engineered history (X_last, ...).
* Admission: the simulator starts monitoring at
  ``patient.created_at - BACKFILL_MINUTES``; created_at never changes,
  so this derivation is stable across restarts (seed and rehydrate).
* RESTART SAFETY: the database is the single source of truth. No
  in-memory per-patient hour tracking exists; consecutive-hour state is
  reconstructed from persisted V1HourlyPrediction rows, and the
  UNIQUE(patient_id, clinical_hour, model_version) constraint makes
  re-scoring idempotent.
* ACTIVATION: gated by settings.risk_model_mode ("demo" default,
  "parallel", "v1"). In demo mode every function here is a no-op.

Research prototype only. Not for clinical use.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.alerts.engine import _routes_for
from app.core.config import PROTOTYPE_LABEL, settings
from app.models.tables import (
    Alert,
    Observation,
    Patient,
    V1HourlyPrediction,
)
from app.services.audit import write_audit
from app.services.v1_features import (
    SIMULATOR_TO_CHALLENGE,
    build_v1_feature_vector,
    simulator_context,
)
from app.simulator.engine import BACKFILL_MINUTES

log = logging.getLogger("sepsis.v1")

V1_VERSION = "SEPSIS-SENTINEL-V1"
RAW_THRESHOLD = 0.60
PERSISTENCE_HOURS = 2
# Maximum due clinical hours scored per patient per clinical pass, oldest
# first. Bounds catch-up work when V1 is enabled on a running simulation so
# each pass commits promptly; a large backlog drains over successive passes.
# Steady state (0-1 due hours per pass) is unaffected.
MAX_V1_DUE_HOURS_PER_PASS = 6
V1_ALERT_TRIGGER_PREFIX = "V1_PERSISTENT_RISK"
# Stage-2 design decision (documented): V1 persistent alerts surface at
# HIGH severity — a validated 2-hour early-warning signal, not a crash
# event. Distinguishable from DEMO alerts via the trigger prefix.
V1_ALERT_SEVERITY = "HIGH"

ACTIVE_STATUSES = ("NEW", "ACKNOWLEDGED", "ESCALATED")


# ---------------------------------------------------------------------------
# Clinical time
# ---------------------------------------------------------------------------
def admission_time_for(patient: Patient) -> datetime:
    """Clinical admission = monitoring start.

    Prefers the explicit ``admitted_at`` lifecycle timestamp when present
    (patient turnover admissions). Falls back to the legacy derivation
    (created_at - BACKFILL_MINUTES) for rows admitted before turnover
    existed, so existing patients remain compatible without a backfill.
    """
    admitted_at = getattr(patient, "admitted_at", None)
    if admitted_at is not None:
        return admitted_at
    return patient.created_at - timedelta(minutes=BACKFILL_MINUTES)


def clinical_hour_index(admission: datetime, t: datetime) -> int:
    """0-based clinical hour in progress at time t."""
    return int((t - admission).total_seconds() // 3600)


def hour_boundary(admission: datetime, hour: int) -> datetime:
    """Assessment boundary for clinical hour `hour` (its end)."""
    return admission + timedelta(hours=hour + 1)


# ---------------------------------------------------------------------------
# Hourly representation
# ---------------------------------------------------------------------------
def build_hourly_rows(
    session: Session,
    patient: Patient,
    admission: datetime,
    up_to_hour: int,
) -> list[dict]:
    """Build one causal hourly row per clinical hour 0..up_to_hour.

    BUCKETING RULE: for hour H and variable V, raw_H is the value of the
    LATEST VALID observation (quality == "VALID", value not None) whose
    timestamp falls inside hour H's window
    [admission + H hours, admission + (H+1) hours). Variables with no
    observation in that window are absent from the row (NaN downstream).
    High-frequency vitals therefore always populate their hour; sparse
    labs (every ~100-160 min) are NaN in hours without a draw — exactly
    the training pattern. Simulator names are mapped to Challenge names;
    unmapped measurement types are never silently mapped.

    Each row carries "iculos" = H+1, i.e. ICULOS at the assessment
    boundary (documented assumption; verify against training).
    """
    boundary = hour_boundary(admission, up_to_hour)
    obs_rows = (
        session.query(Observation)
        .filter(
            Observation.patient_id == patient.id,
            Observation.timestamp >= admission,
            Observation.timestamp < boundary,
            Observation.quality == "VALID",
            Observation.value.isnot(None),
            Observation.measurement_type.in_(SIMULATOR_TO_CHALLENGE.keys()),
        )
        .order_by(Observation.timestamp)
        .all()
    )
    buckets: dict[int, dict] = {}
    for r in obs_rows:
        h = int((r.timestamp - admission).total_seconds() // 3600)
        if h < 0 or h > up_to_hour:
            continue
        challenge = SIMULATOR_TO_CHALLENGE[r.measurement_type]
        # rows are time-ordered: the latest observation in the hour wins
        buckets.setdefault(h, {})[challenge] = float(r.value)

    return [
        {"iculos": float(h + 1), **buckets.get(h, {})}
        for h in range(up_to_hour + 1)
    ]


# ---------------------------------------------------------------------------
# Locked persistence policy (pure function — directly unit-testable)
# ---------------------------------------------------------------------------
def apply_policy(
    prev: V1HourlyPrediction | None, raw_score: float
) -> dict:
    """Evaluate the locked V1 policy for one hourly assessment.

    ``prev`` must be the persisted row for the immediately preceding
    clinical hour (or None). Two positives count as consecutive ONLY when
    they are consecutive clinical hours — a gap resets the counter.
    """
    positive = raw_score >= RAW_THRESHOLD
    if positive and prev is not None and prev.threshold_positive:
        consecutive = prev.consecutive_positive_hours + 1
    elif positive:
        consecutive = 1
    else:
        consecutive = 0
    return {
        "threshold_positive": positive,
        "consecutive_positive_hours": consecutive,
        # First crossing is immediately visible as elevated risk, but it
        # is NOT the validated persistent alert.
        "elevated_state": positive,
        "persistent_alert_state": consecutive >= PERSISTENCE_HOURS,
    }


# ---------------------------------------------------------------------------
# Inference orchestration
# ---------------------------------------------------------------------------
def _default_predictor(vector: dict) -> tuple[float, float]:
    from app.ml.v1_adapter import get_v1_adapter

    pred = get_v1_adapter().predict(vector)
    return pred.raw_score, pred.calibrated_probability


def _feature_columns() -> list:
    from app.ml.v1_adapter import get_v1_adapter

    return get_v1_adapter().feature_columns


def score_due_hours(
    session: Session,
    patient: Patient,
    sim_now: datetime,
    predictor=None,
    buffer=None,
    scored_hours: set[int] | None = None,
) -> list[dict]:
    """Score completed clinical hours lacking a V1 prediction, oldest first.

    At most MAX_V1_DUE_HOURS_PER_PASS due hours are scored per patient per
    pass; a larger backlog drains over successive passes, each committing
    promptly. Returns alert events in the same shape as the DEMO alert engine:
    {"type": "alert.created"|"alert.resolved", "alert": Alert}.
    Idempotent: pre-checks plus the UNIQUE(patient_id, clinical_hour,
    model_version) constraint (savepoint-guarded) make re-runs safe.
    The caller commits once per clinical pass; this function only flushes.

    `buffer`: optional BackfillBuffer. When provided, the scored-hours check
    is served from memory. None = query the database.
    """
    if settings.risk_model_mode == "demo":
        return []

    admission = admission_time_for(patient)
    if sim_now < hour_boundary(admission, 0):
        return []  # no completed clinical hour yet

    current_idx = clinical_hour_index(admission, sim_now)
    # Step 4: Use buffer for scored-hours check if available.
    # During backfill, we track all scored hours in memory; the buffer
    # starts empty (fresh backfill) and we add each hour as we score it.
    # Stage 2B: if scored_hours is provided (batched prefetch), use it.
    if buffer is not None:
        scored = buffer.get_v1_scored_hours(patient.id)
    elif scored_hours is not None:
        scored = scored_hours
    else:
        scored = {
            r[0]
            for r in session.query(V1HourlyPrediction.clinical_hour)
            .filter_by(patient_id=patient.id, model_version=V1_VERSION)
            .all()
        }
    due = [h for h in range(0, current_idx) if h not in scored]
    if not due:
        return []
    # Oldest-first, bounded per pass (see MAX_V1_DUE_HOURS_PER_PASS).
    due = due[:MAX_V1_DUE_HOURS_PER_PASS]

    predictor = predictor or _default_predictor
    feature_columns = _feature_columns()
    # Build the hourly history once for the furthest due hour; each hour H
    # is then scored from the causal prefix rows[:H+1].
    hourly_rows = build_hourly_rows(session, patient, admission, max(due))

    events: list[dict] = []
    for hour in sorted(due):
        boundary = hour_boundary(admission, hour)
        context, _assumptions = simulator_context(
            patient.age_group, patient.sex, boundary, admission
        )
        vector = build_v1_feature_vector(
            hourly_rows[: hour + 1], context, feature_columns
        )
        raw_score, calibrated = predictor(vector)

        prev = (
            session.query(V1HourlyPrediction)
            .filter_by(
                patient_id=patient.id,
                clinical_hour=hour - 1,
                model_version=V1_VERSION,
            )
            .first()
        )
        state = apply_policy(prev, raw_score)

        row = V1HourlyPrediction(
            patient_id=patient.id,
            clinical_hour=hour,
            clinical_timestamp=boundary,
            raw_score=float(raw_score),
            calibrated_probability=float(calibrated),
            model_version=V1_VERSION,
            **state,
        )
        try:
            with session.begin_nested():
                session.add(row)
                session.flush()
        except IntegrityError as exc:
            # Already scored (concurrent pass) — idempotent no-op.
            # Logged, never silent: a persistent stream of these in
            # production means V1 inserts are failing for a real reason
            # (not idempotent rescoring) and must be investigated.
            log.warning(
                "V1 prediction insert IntegrityError "
                "patient_id=%s clinical_hour=%s model_version=%s error=%s",
                patient.id, hour, V1_VERSION, getattr(exc, "orig", exc),
            )
            continue

        # Step 4: Record in buffer (goes to pending; merged on commit).
        if buffer is not None:
            buffer.add_v1_scored_hour(patient.id, hour)
            # Cache the latest state for _v1_ws_state (avoids DB query).
            # Build the dict in the same shape as latest_v1_state().
            buffer.set_v1_latest(patient.id, {
                "model_version": V1_VERSION,
                "clinical_hour": hour,
                "clinical_timestamp": boundary,
                "raw_score": float(raw_score),
                "calibrated_probability": float(calibrated),
                "threshold_positive": state["threshold_positive"],
                "consecutive_positive_hours": state["consecutive_positive_hours"],
                "elevated_state": state["elevated_state"],
                "persistent_alert_state": state["persistent_alert_state"],
                "threshold": RAW_THRESHOLD,
            })
        else:
            # Egress optimization: update the in-memory scored-hours cache
            # so the next pass doesn't need a DB query to see this hour.
            # (Deferred import avoids circular dependency.)
            from app.services import clinical_loop as _cl
            _cl._v1_scored_cache.mark_scored(patient.id, hour)

        if state["persistent_alert_state"]:
            events.extend(_ensure_v1_alert(session, patient, row, boundary))
        else:
            events.extend(_resolve_v1_alerts(session, patient, boundary))
    return events


# ---------------------------------------------------------------------------
# V1 alerts (distinguishable from DEMO alerts)
# ---------------------------------------------------------------------------
def _active_v1_alerts(session: Session, patient_id: int) -> list[Alert]:
    return (
        session.query(Alert)
        .filter(
            Alert.patient_id == patient_id,
            Alert.status.in_(ACTIVE_STATUSES),
            Alert.trigger_reason.like(f"{V1_ALERT_TRIGGER_PREFIX}%"),
        )
        .order_by(Alert.created_at.desc())
        .all()
    )


def _ensure_v1_alert(
    session: Session, patient: Patient, row: V1HourlyPrediction, now: datetime
) -> list[dict]:
    """Create the locked persistent V1 alert (once) on 2 consecutive positives.

    SEVERITY SEMANTICS (Stage 3, contract §8): ``Alert.severity`` is a
    UI/workflow routing field — it decides which badge, route and
    escalation path the dashboard uses. It is NOT a model-derived
    clinical severity classification. The locked V1 policy validates
    *persistence* (two consecutive hourly raw scores >= 0.60); it does
    not establish that "HIGH" is a scientifically validated clinical
    severity for the patient. The value HIGH is retained for schema
    compatibility with the existing alert workflow; the frontend must
    present V1 alerts through their policy state (persistent elevated
    risk across consecutive hourly assessments), not through the
    generic severity badge alone.
    """
    if _active_v1_alerts(session, patient.id):
        return []  # already on the board — never duplicate
    prev = (
        session.query(V1HourlyPrediction)
        .filter_by(
            patient_id=patient.id,
            clinical_hour=row.clinical_hour - 1,
            model_version=V1_VERSION,
        )
        .first()
    )
    prev_raw = f"{prev.raw_score:.2f} → " if prev else ""
    reason = (
        f"{V1_ALERT_TRIGGER_PREFIX}: persistent elevated sepsis-related "
        f"deterioration risk across {row.consecutive_positive_hours} "
        f"consecutive hourly assessments (raw {prev_raw}{row.raw_score:.2f}; "
        f"threshold 0.60). Clinical reassessment recommended. "
        f"{PROTOTYPE_LABEL}."
    )[:255]
    # Alert.risk_probability is a 0-100 probability column: it carries the
    # CALIBRATED probability (a genuine probability). The raw decision
    # score must never be stored here as a percentage.
    alert = Alert(
        patient_id=patient.id,
        created_at=now,
        severity=V1_ALERT_SEVERITY,
        risk_probability=round(row.calibrated_probability * 100, 2),
        previous_risk=round(prev.calibrated_probability * 100, 2) if prev else 0.0,
        trigger_reason=reason,
        contributors=[],  # no SHAP yet; no heuristic contributors for V1
        status="NEW",
        notification_routes=_routes_for(patient.unit),
    )
    session.add(alert)
    session.flush()
    write_audit(
        session,
        "V1_PERSISTENT_ALERT",
        now,
        patient_id=patient.id,
        alert_id=alert.id,
        metadata={
            "model_version": row.model_version,
            "raw_score": row.raw_score,
            "calibrated_probability": row.calibrated_probability,
            "clinical_hour": row.clinical_hour,
            "clinical_timestamp": row.clinical_timestamp.isoformat(),
            "consecutive_positive_hours": row.consecutive_positive_hours,
            "threshold": RAW_THRESHOLD,
            "policy": f"{PERSISTENCE_HOURS} consecutive hourly positives",
            "trigger": V1_ALERT_TRIGGER_PREFIX,
        },
    )
    session.flush()  # caller commits once per clinical pass
    return [{"type": "alert.created", "alert": alert}]


def _resolve_v1_alerts(
    session: Session, patient: Patient, now: datetime
) -> list[dict]:
    """Resolve active V1 persistent alerts when the hourly signal clears.

    Stage-2 design decision: a V1 persistent alert reflects the locked
    2-consecutive-hour policy holding at assessment time. When a later
    hourly assessment no longer meets the persistent condition, the alert
    is resolved so the board stays truthful. DEMO alerts are untouched
    (filtered by trigger prefix).
    """
    events = []
    for alert in _active_v1_alerts(session, patient.id):
        alert.status = "RESOLVED"
        alert.resolved_at = now
        write_audit(
            session,
            "V1_ALERT_RESOLVED",
            now,
            patient_id=patient.id,
            alert_id=alert.id,
            metadata={"reason": "hourly V1 signal no longer persistent"},
        )
        events.append({"type": "alert.resolved", "alert": alert})
    if events:
        session.flush()
    return events


# ---------------------------------------------------------------------------
# Domain-level exposure for Stage 3
# ---------------------------------------------------------------------------
def latest_v1_state(session: Session, patient_id: int) -> dict | None:
    """Latest V1 hourly state for a patient (None if never scored).

    Key names match V1RiskStateOut in app/schemas/contracts.py.
    """
    row = (
        session.query(V1HourlyPrediction)
        .filter_by(patient_id=patient_id, model_version=V1_VERSION)
        .order_by(V1HourlyPrediction.clinical_hour.desc())
        .first()
    )
    if row is None:
        return None
    return {
        "model_version": row.model_version,
        "clinical_hour": row.clinical_hour,
        "clinical_timestamp": row.clinical_timestamp,
        "raw_score": row.raw_score,
        "calibrated_probability": row.calibrated_probability,
        "threshold_positive": row.threshold_positive,
        "consecutive_positive_hours": row.consecutive_positive_hours,
        "elevated_state": row.elevated_state,
        "persistent_alert_state": row.persistent_alert_state,
        "threshold": RAW_THRESHOLD,
    }


def debug_manifest() -> dict:
    """Small diagnostic for logs/tests (never clinical)."""
    manifest_path = (
        Path(__file__).resolve().parent.parent
        / "ml" / "artifacts" / "sepsis_sentinel_v1" / "manifest.json"
    )
    return {
        "version": V1_VERSION,
        "raw_threshold": RAW_THRESHOLD,
        "persistence_hours": PERSISTENCE_HOURS,
        "mode": settings.risk_model_mode,
        "artifacts": json.loads(manifest_path.read_text()).get("version"),
    }
