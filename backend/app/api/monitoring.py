"""Manual monitoring control endpoints.

GET  /api/v1/monitoring/status — current persisted state (open).
POST /api/v1/monitoring/start  — start generating (demo token).
POST /api/v1/monitoring/stop   — stop generating (demo token).

Stopping halts the simulation worker (no new observations,
predictions, V1 scoring, turnover or backfill), auto-resolves any
active camera alerts, and is audit-logged. All existing patient
data and history are preserved. This is a demonstration control
for a simulated hospital — not a clinical safety mechanism.
"""
from __future__ import annotations

import asyncio
from datetime import datetime

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.security import limiter, require_demo_token
from app.database.db import get_session
from app.services import monitoring, worker_control
from app.services.audit import write_audit
from app.services.camera_alerts import registry as camera_registry
from app.simulator.engine import hospital
from app.websocket.manager import manager

router = APIRouter(prefix="/api/v1/monitoring", tags=["monitoring"])


class ActorIn(BaseModel):
    actor: str = "Dashboard Operator"


def _payload(session: Session) -> dict:
    from app.core.config import settings
    from app.models.tables import Observation
    state = monitoring.current_state(session)
    return {
        **state,
        "last_started_at": (state["last_started_at"].isoformat()
                            if state["last_started_at"] else None),
        "last_stopped_at": (state["last_stopped_at"].isoformat()
                            if state["last_stopped_at"] else None),
        "worker_running": worker_control.is_running(),
        # Total stored observations (all channels). On the cleaned
        # database this starts at 0 and grows only while a session
        # is ACTIVE — the number the operator watches against the
        # retention cap.
        "observations_saved": session.query(Observation).count(),
        "retention_max_observations":
            settings.monitoring_max_observations,
        # Storage retention policy (Task 2): newest N complete
        # passes kept; null = retention off. Distinct from the cap.
        "retention_passes": settings.monitoring_retention_passes or None,
        "prototype": "Research Prototype — Not for Clinical Use",
    }


async def _broadcast_state(session: Session) -> dict:
    body = _payload(session)
    await manager.broadcast({
        "type": "monitoring.updated",
        "timestamp": hospital.sim_now,
        "patient_id": None,
        "payload": body,
    })
    return body


@router.get("/status")
def get_status(session: Session = Depends(get_session)):
    return _payload(session)


@router.post("/start", dependencies=[Depends(require_demo_token)])
@limiter.limit("30/minute")
async def start_monitoring(request: Request, payload: ActorIn,
                           session: Session = Depends(get_session)):
    # If the in-memory hospital is empty (e.g. boot-time rehydrate
    # failed, or this process never loaded state), retry the
    # READ-ONLY rehydrate now. Starting against an empty engine
    # would silently generate nothing — refuse instead.
    if not hospital.patients:
        try:
            hospital.rehydrate(session)
        except Exception:
            from fastapi import HTTPException
            raise HTTPException(
                status_code=503,
                detail="Engine state unavailable: patient state "
                       "could not be rehydrated from the database. "
                       "Monitoring was not started.")
    # Housekeeping retention before generation resumes (Task 2):
    # trims whatever a previous session left beyond the policy.
    from app.services import retention
    await asyncio.to_thread(retention.run_retention_guarded)
    monitoring.start(session, payload.actor,
                     speed=hospital.minutes_per_tick * 60,
                     mode=hospital.mode)
    hospital.status = "RUNNING"
    await worker_control.start_now()
    return await _broadcast_state(session)


@router.post("/stop", dependencies=[Depends(require_demo_token)])
@limiter.limit("30/minute")
async def stop_monitoring(request: Request, payload: ActorIn,
                          session: Session = Depends(get_session)):
    # Resolve active camera alerts first: in standby the camera
    # channel must never present a stale alarm as live. Every
    # resolution is audit-logged with its reason.
    now = datetime.utcnow()
    for alert in camera_registry.all_active():
        done = camera_registry.resolve(alert.id, now)
        if done is None:
            continue
        write_audit(session, "CAMERA_ALERT_RESOLVED", now,
                    actor="system",
                    metadata={"alert_pk": alert.id,
                              "reason": "monitoring_stopped"})
        await manager.broadcast({
            "type": "camera.alert.resolved",
            "timestamp": hospital.sim_now,
            "patient_id": alert.patient_id,
            "payload": done.to_dict(),
        })
    monitoring.stop(session, payload.actor)
    hospital.status = "STANDBY"
    await worker_control.stop_now()
    # Bounded storage retention (Task 2): the worker is stopped,
    # so no write transaction is active; trim in a worker thread
    # (guarded — a retention failure never fails the Stop).
    from app.services import retention
    await asyncio.to_thread(retention.run_retention_guarded)
    return await _broadcast_state(session)
