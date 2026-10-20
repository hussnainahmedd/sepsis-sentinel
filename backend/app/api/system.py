"""Health + system status endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import DATA_LABEL, PROTOTYPE_LABEL, settings
from app.database.db import get_session
from app.models.tables import AuditLog
from app.services import perf_diagnostics
from app.simulator.engine import hospital
from app.websocket.manager import manager

router = APIRouter(prefix="/api/v1", tags=["system"])


@router.get("/health")
def health(session: Session = Depends(get_session)):
    try:
        session.execute(text("SELECT 1"))
        db = "ONLINE"
    except Exception:
        db = "ERROR"
    try:
        from app.services import monitoring as monitoring_svc
        mon = monitoring_svc.current_state(session)["state"]
    except Exception:
        mon = "UNKNOWN"
    return {
        "status": "ok",
        "database": db,
        "simulation": hospital.status,
        "monitoring": mon,
        "websocket_clients": manager.connection_count,
        "prototype": PROTOTYPE_LABEL,
        "risk_model_mode": settings.risk_model_mode,
        # Phase 4 Stage 3A: lets the diagnostics page know whether the
        # backend is emitting perf.update events. Render env changes need
        # a service restart/redeploy to take effect.
        "perf_diagnostics": perf_diagnostics.enabled(),
    }


@router.get("/system/status")
def system_status(session: Session = Depends(get_session)):
    try:
        session.execute(text("SELECT 1"))
        db_status, db_detail = "ONLINE", "Local SQLite (event mode) or Supabase PostgreSQL"
    except Exception:
        db_status, db_detail = "ERROR", "Database unreachable"

    services = [
        {"name": "Virtual Hospital Simulator", "status": "ONLINE"
         if hospital.status == "RUNNING" else "PAUSED",
         "detail": f"{len(hospital.patients)} patients streaming · "
                   f"{hospital.minutes_per_tick:g} clinical min/s"},
        {"name": "Clinical Data Pipeline", "status": "ACTIVE",
         "detail": "Observation ingestion → feature engineering"},
        {"name": "AI Risk Engines", "status": "ACTIVE",
         "detail": "DEMO-RISK-v1 (operational) + SEPSIS-SENTINEL-V1 (research, 172 features)"},
        {"name": "Alert Engine", "status": "ACTIVE",
         "detail": "Deduplication + cooldown active"},
        {"name": "Database", "status": db_status, "detail": db_detail},
        {"name": "Real-time Stream", "status": "CONNECTED",
         "detail": f"{manager.connection_count} dashboard(s) connected"},
    ]

    audit = (
        session.query(AuditLog)
        .order_by(AuditLog.timestamp.desc())
        .limit(20)
        .all()
    )
    recent_audit = [
        {"timestamp": a.timestamp, "event_type": a.event_type,
         "actor": a.actor, "metadata": a.event_metadata or {}}
        for a in audit
    ]

    from app.api.simulation import sim_status_payload
    return {
        "services": services,
        "simulation": sim_status_payload(),
        "recent_audit": recent_audit,
        "prototype_label": PROTOTYPE_LABEL,
        "data_label": DATA_LABEL,
    }
