"""Persisted monitoring state — the master Start/Stop switch.

The state lives in the database (the `simulation_sessions` table),
so it survives process restarts and redeployments:

* an OPEN session row (status RUNNING, ended_at NULL) = RUNNING
* the latest session closed (ended_at set) = STANDBY
* no session rows at all = the configured boot default
  (`MONITORING_BOOT_STATE`, default "standby": a first installation
  generates NOTHING until an operator explicitly starts monitoring)

Every transition is audit-logged. This is a demonstration control
for a simulated hospital — it is not a clinical safety mechanism.
"""
from __future__ import annotations

import threading
from datetime import datetime

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.tables import SimulationSession
from app.services.audit import write_audit

RUNNING = "RUNNING"
STANDBY = "STANDBY"

# Serializes start/stop transitions inside this process (the hosted
# deployment is a single instance; the lock plus the open-session
# check make double-clicks and racing requests idempotent).
_transition_lock = threading.Lock()


def transition_lock() -> threading.Lock:
    return _transition_lock


def _latest_session(session: Session) -> SimulationSession | None:
    return (session.query(SimulationSession)
            .order_by(SimulationSession.id.desc())
            .first())


def _open_session(session: Session) -> SimulationSession | None:
    return (session.query(SimulationSession)
            .filter(SimulationSession.ended_at.is_(None),
                    SimulationSession.status == "RUNNING")
            .order_by(SimulationSession.id.desc())
            .first())


def boot_default_state() -> str:
    return RUNNING if settings.monitoring_boot_state == "running" \
        else STANDBY


def current_state(session: Session) -> dict:
    """The full monitoring state payload (API + health + WS)."""
    latest = _latest_session(session)
    if latest is None:
        state = boot_default_state()
        return {
            "state": state,
            "session_id": None,
            "last_started_at": None,
            "last_stopped_at": None,
            "source": "boot_default",
        }
    if latest.ended_at is None and latest.status == "RUNNING":
        state = RUNNING
    else:
        state = STANDBY
    last_started = latest.started_at if latest else None
    last_stopped = None
    if latest is not None and latest.ended_at is not None:
        last_stopped = latest.ended_at
    else:
        # Most recent closed session, if any, holds the last stop.
        closed = (session.query(SimulationSession)
                  .filter(SimulationSession.ended_at.isnot(None))
                  .order_by(SimulationSession.id.desc())
                  .first())
        if closed is not None:
            last_stopped = closed.ended_at
            if last_started is None:
                last_started = closed.started_at
    return {
        "state": state,
        "session_id": latest.id if latest else None,
        "last_started_at": last_started,
        "last_stopped_at": last_stopped,
        "source": "database",
    }


def is_running(session: Session) -> bool:
    return current_state(session)["state"] == RUNNING


def start(session: Session, actor: str, *, speed: float,
          mode: str) -> dict:
    """Open a monitoring session. Idempotent: if one is already
    open, it is returned unchanged (no duplicate sessions, and the
    caller must not start a duplicate worker either)."""
    with _transition_lock:
        open_rec = _open_session(session)
        if open_rec is not None:
            return current_state(session)
        now = datetime.utcnow()
        rec = SimulationSession(started_at=now, speed=speed, mode=mode,
                                status="RUNNING")
        session.add(rec)
        session.flush()
        write_audit(session, "MONITORING_STARTED", now, actor=actor,
                    metadata={"session_id": rec.id, "mode": mode})
        session.commit()
        return current_state(session)


def stop(session: Session, actor: str,
         reason: str | None = None) -> dict:
    """Close the open monitoring session (if any). Idempotent."""
    with _transition_lock:
        open_rec = _open_session(session)
        if open_rec is None:
            return current_state(session)
        now = datetime.utcnow()
        open_rec.ended_at = now
        open_rec.status = "STOPPED"
        metadata = {"session_id": open_rec.id}
        if reason:
            metadata["reason"] = reason
        write_audit(session, "MONITORING_STOPPED", now, actor=actor,
                    metadata=metadata)
        session.commit()
        return current_state(session)


def reconcile_on_boot(session: Session) -> str:
    """Apply the restart policy and return the effective state.

    Default policy (post-cleanup safety rule): a backend restart
    NEVER resumes generation on its own — an open session left by
    a previous process is closed (audited, reason
    "backend_restart_default_standby") and the backend boots in
    STANDBY until an operator explicitly starts monitoring.

    The one exception is an explicitly configured recovery policy:
    MONITORING_BOOT_STATE=running, under which a persisted open
    session is honored and generation resumes (the pre-cleanup
    behavior, retained as an operator opt-in only)."""
    if settings.monitoring_boot_state == "running":
        return current_state(session)["state"]
    open_rec = _open_session(session)
    if open_rec is not None:
        now = datetime.utcnow()
        open_rec.ended_at = now
        open_rec.status = "STOPPED"
        write_audit(session, "MONITORING_STOPPED", now, actor="system",
                    metadata={"session_id": open_rec.id,
                              "reason": "backend_restart_default_standby"})
        session.commit()
    return STANDBY
