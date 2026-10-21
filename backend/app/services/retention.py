"""Bounded storage retention (Task 2).

Three different things that must never be confused:

- the session CAP (``MONITORING_MAX_OBSERVATIONS``) bounds how
  much a monitoring deployment GENERATES before auto-stopping;
- RETENTION (this module) bounds how much stays STORED;
- the session observation count in the status payload measures
  what has been generated/stored right now.

Retention policy for observations — complete passes only. One
simulation pass writes one row per (patient, vital), all sharing
a single timestamp, and the dashboard + risk engines read the
newest complete set per patient. Deleting "the oldest N rows"
arbitrarily would cut passes in half: some patients would lose
their newest vitals while others kept theirs, silently
misrepresenting patient state. So observations are trimmed by
WHOLE PASSES: keep the newest ``MONITORING_RETENTION_PASSES``
distinct simulator timestamps, delete older simulator rows.
CAMERA_OCR rows are a separate channel and are never touched by
the pass trim.

Companion bounds: risk predictions older than the retained
observation window are deleted (the newest prediction per
patient + model version is ALWAYS kept, so the dashboard can
never lose a patient's current risk to retention); alerts keep
the newest N rows but a NEW (active) alert is never deleted;
audit logs keep the newest N rows.

Safety: every trim runs in its OWN transaction, separate from
the engine's pass transactions, and is invoked between passes
(engine loop cadence), at Start (housekeeping), and at Stop —
never inside an active pass write. A trim failure is logged and
swallowed by the guarded entry point: retention must never break
monitoring. Patient rows are never deleted. The schema that is
trimmed is whichever schema the engine's session is bound to
(``DB_SCHEMA``) — on the staging deployment that is ``staging``
only; ``public`` is unreachable from that process by
construction.
"""
from __future__ import annotations

import logging

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.tables import Alert, AuditLog, Observation, RiskPrediction

log = logging.getLogger("sepsis.retention")

SIMULATOR_SOURCE_EXCLUDE = "CAMERA_OCR"


def _kept_pass_cutoff(session: Session, keep_passes: int):
    """The oldest timestamp that survives a keep-N-passes trim, or
    None when there is nothing to trim."""
    if keep_passes <= 0:
        return None
    stamps = (
        session.query(Observation.timestamp)
        .filter(Observation.source != SIMULATOR_SOURCE_EXCLUDE)
        .distinct()
        .order_by(Observation.timestamp.desc())
        .limit(keep_passes)
        .all()
    )
    if len(stamps) < keep_passes:
        return None
    return stamps[-1][0]


def trim_observations(session: Session, keep_passes: int) -> int:
    """Delete simulator observations older than the newest
    `keep_passes` complete passes. Returns rows deleted."""
    cutoff = _kept_pass_cutoff(session, keep_passes)
    if cutoff is None:
        return 0
    deleted = (
        session.query(Observation)
        .filter(Observation.source != SIMULATOR_SOURCE_EXCLUDE,
                Observation.timestamp < cutoff)
        .delete(synchronize_session=False)
    )
    return int(deleted or 0)


def trim_predictions(session: Session, keep_rows: int,
                     oldest_kept_ts) -> int:
    """Bound risk_predictions: delete rows older than the retained
    observation window, and enforce a hard newest-N bound — while
    ALWAYS keeping the newest prediction per (patient, version)."""
    if keep_rows <= 0 and oldest_kept_ts is None:
        return 0
    newest_ids = (
        session.query(func.max(RiskPrediction.id))
        .group_by(RiskPrediction.patient_id,
                  RiskPrediction.model_version)
    )
    deleted = 0
    if oldest_kept_ts is not None:
        deleted += int(
            session.query(RiskPrediction)
            .filter(RiskPrediction.timestamp < oldest_kept_ts,
                    RiskPrediction.id.notin_(newest_ids))
            .delete(synchronize_session=False) or 0
        )
    if keep_rows > 0:
        total = session.query(RiskPrediction).count()
        excess = total - keep_rows
        if excess > 0:
            old_ids = (
                session.query(RiskPrediction.id)
                .filter(RiskPrediction.id.notin_(newest_ids))
                .order_by(RiskPrediction.id.asc())
                .limit(excess)
                .all()
            )
            if old_ids:
                deleted += int(
                    session.query(RiskPrediction)
                    .filter(RiskPrediction.id.in_(
                        [r[0] for r in old_ids]))
                    .delete(synchronize_session=False) or 0
                )
    return deleted


def trim_alerts(session: Session, keep_rows: int) -> int:
    """Keep the newest `keep_rows` alerts; a NEW (active) alert is
    never deleted, whatever the bound."""
    if keep_rows <= 0:
        return 0
    total = session.query(Alert).count()
    excess = total - keep_rows
    if excess <= 0:
        return 0
    old_ids = (
        session.query(Alert.id)
        .filter(Alert.status != "NEW")
        .order_by(Alert.id.asc())
        .limit(excess)
        .all()
    )
    if not old_ids:
        return 0
    return int(
        session.query(Alert)
        .filter(Alert.id.in_([r[0] for r in old_ids]))
        .delete(synchronize_session=False) or 0
    )


def trim_audit_logs(session: Session, keep_rows: int) -> int:
    """Keep the newest `keep_rows` audit log rows."""
    if keep_rows <= 0:
        return 0
    total = session.query(AuditLog).count()
    excess = total - keep_rows
    if excess <= 0:
        return 0
    old_ids = (
        session.query(AuditLog.id)
        .order_by(AuditLog.id.asc())
        .limit(excess)
        .all()
    )
    if not old_ids:
        return 0
    return int(
        session.query(AuditLog)
        .filter(AuditLog.id.in_([r[0] for r in old_ids]))
        .delete(synchronize_session=False) or 0
    )


def run_retention(session: Session) -> dict[str, int]:
    """Apply the full configured retention policy in the caller's
    session and commit. Returns per-table deleted counts."""
    keep_passes = settings.monitoring_retention_passes
    cutoff = _kept_pass_cutoff(session, keep_passes)
    result = {
        "observations": trim_observations(session, keep_passes),
        "risk_predictions": trim_predictions(
            session, settings.monitoring_retention_predictions, cutoff),
        "alerts": trim_alerts(session, settings.monitoring_retention_alerts),
        "audit_logs": trim_audit_logs(
            session, settings.monitoring_retention_audit_logs),
    }
    session.commit()
    if any(result.values()):
        log.info("retention trim: %s", result)
    return result


def run_retention_guarded() -> dict[str, int] | None:
    """Run retention in a fresh session, swallowing every failure
    (logged). Safe to call from the engine loop and request
    handlers: retention must never break monitoring."""
    from app.database.db import SessionLocal

    session = SessionLocal()
    try:
        return run_retention(session)
    except Exception:
        session.rollback()
        log.exception("retention trim failed; monitoring unaffected")
        return None
    finally:
        session.close()
