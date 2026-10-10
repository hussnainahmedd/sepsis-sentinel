"""Alert endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.alerts.engine import acknowledge_alert, escalate_alert, serialize_alert
from app.core.security import limiter, require_demo_token
from app.database.db import get_session
from app.models.tables import Alert, Patient
from app.schemas.contracts import AcknowledgeRequest
from app.simulator.engine import hospital
from app.websocket.manager import manager

router = APIRouter(prefix="/api/v1/alerts", tags=["alerts"])


def _serialize(session: Session, alert: Alert) -> dict:
    patient = session.get(Patient, alert.patient_id)
    return serialize_alert(alert, patient)


@router.get("")
def list_alerts(status: str | None = None, limit: int = 100,
                session: Session = Depends(get_session)):
    q = session.query(Alert)
    if status:
        q = q.filter(Alert.status == status.upper())
    rows = q.order_by(Alert.created_at.desc()).limit(limit).all()
    return [_serialize(session, a) for a in rows]


@router.get("/{alert_id}")
def get_alert(alert_id: int, session: Session = Depends(get_session)):
    alert = session.get(Alert, alert_id)
    if alert is None:
        raise HTTPException(status_code=404, detail="Alert not found")
    return _serialize(session, alert)


@router.post("/{alert_id}/acknowledge", dependencies=[Depends(require_demo_token)])
@limiter.limit("60/minute")
async def acknowledge(request: Request, alert_id: int, body: AcknowledgeRequest,
                      session: Session = Depends(get_session)):
    alert = acknowledge_alert(session, alert_id, body.actor,
                              hospital.sim_now)
    if alert is None:
        raise HTTPException(status_code=404, detail="Alert not found")
    payload = _serialize(session, alert)
    await manager.broadcast({
        "type": "alert.acknowledged", "timestamp": hospital.sim_now,
        "patient_id": payload["patient_id"], "payload": payload,
    })
    return payload


@router.post("/{alert_id}/escalate", dependencies=[Depends(require_demo_token)])
@limiter.limit("60/minute")
async def escalate(request: Request, alert_id: int, body: AcknowledgeRequest,
                   session: Session = Depends(get_session)):
    alert = escalate_alert(session, alert_id, body.actor, hospital.sim_now)
    if alert is None:
        raise HTTPException(status_code=404, detail="Alert not found")
    payload = _serialize(session, alert)
    await manager.broadcast({
        "type": "alert.escalated", "timestamp": hospital.sim_now,
        "patient_id": payload["patient_id"], "payload": payload,
    })
    return payload
