"""Audit trail. Every clinically meaningful state change lands here:
alerts created/acknowledged/escalated/resolved, demo controls used.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from app.models.tables import AuditLog


def write_audit(
    session: Session,
    event_type: str,
    at: datetime,
    actor: str = "system",
    patient_id: int | None = None,
    alert_id: int | None = None,
    metadata: dict | None = None,
) -> AuditLog:
    entry = AuditLog(
        timestamp=at, event_type=event_type, actor=actor,
        patient_id=patient_id, alert_id=alert_id,
        event_metadata=metadata or {},
    )
    session.add(entry)
    session.flush()
    return entry
