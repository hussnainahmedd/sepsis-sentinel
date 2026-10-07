"""Simulation control endpoints — including Event Demo Mode."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request

from app.core.security import limiter, require_demo_token
from app.database.db import SessionLocal, get_session
from app.models.tables import (Alert, AuditLog, Observation, Patient,
                               RiskPrediction, SimulationSession,
                               V1HourlyPrediction)
from app.services import clinical_loop
from app.services.audit import write_audit
from app.simulator.engine import hospital
from app.websocket.manager import manager

router = APIRouter(prefix="/api/v1/simulation", tags=["simulation"])


def sim_status_payload() -> dict:
    return {
        "status": hospital.status,
        "mode": hospital.mode,
        "speed_multiplier": hospital.minutes_per_tick,
        "sim_time": hospital.sim_now,
        "session_started_at": hospital.session_started_at,
        "patient_count": len(hospital.patients),
    }


async def _broadcast_status() -> None:
    await manager.broadcast({
        "type": "simulation.status", "timestamp": hospital.sim_now,
        "patient_id": None, "payload": sim_status_payload(),
    })


def _reset_database(session: Session) -> None:
    # Dependency order: all patient-dependent rows before patients.
    # V1HourlyPrediction must be cleared here — otherwise the FK to
    # patients.id blocks the patient wipe once V1 rows exist.
    for model in (RiskPrediction, Alert, V1HourlyPrediction, Observation,
                  AuditLog, SimulationSession, Patient):
        session.query(model).delete()
    session.commit()


def bootstrap(session: Session) -> None:
    """Seed the hospital and generate the 6h history. Idempotent: used at
    startup and by RESET DEMO so every judging run starts identically."""
    sim_start = datetime.now().replace(microsecond=0)
    hospital.seed(session, sim_start)
    clinical_loop.run_backfill(session, hospital)
    session_rec = SimulationSession(
        started_at=sim_start,
        speed=hospital.minutes_per_tick * 60,
        mode=hospital.mode, status="RUNNING",
    )
    session.add(session_rec)
    write_audit(session, "SIMULATION_STARTED", sim_start,
                metadata={"mode": hospital.mode,
                          "patients": len(hospital.patients)})
    session.commit()


@router.get("/status")
def get_status():
    return sim_status_payload()


@router.post("/start")
async def start(session: Session = Depends(get_session)):
    hospital.status = "RUNNING"
    hospital.mode = "STANDARD"
    hospital.minutes_per_tick = 2.0
    write_audit(session, "SIMULATION_STARTED", hospital.sim_now,
                metadata={"mode": "STANDARD"})
    session.commit()
    await _broadcast_status()
    return sim_status_payload()


@router.post("/pause")
async def pause(session: Session = Depends(get_session)):
    hospital.status = "PAUSED"
    write_audit(session, "SIMULATION_PAUSED", hospital.sim_now)
    session.commit()
    await _broadcast_status()
    return sim_status_payload()


@router.post("/resume")
async def resume(session: Session = Depends(get_session)):
    hospital.status = "RUNNING"
    write_audit(session, "SIMULATION_RESUMED", hospital.sim_now,
                metadata={"mode": hospital.mode})
    session.commit()
    await _broadcast_status()
    return sim_status_payload()


@router.post("/reset", dependencies=[Depends(require_demo_token)])
@limiter.limit("20/minute")
async def reset(request: Request):
    """Full deterministic reset: wipe, reseed, regenerate history."""
    was_mode = hospital.mode
    speed = hospital.minutes_per_tick
    session = SessionLocal()
    try:
        _reset_database(session)
        hospital.mode = was_mode
        hospital.status = "RUNNING"
        hospital.minutes_per_tick = speed
        bootstrap(session)
    finally:
        session.close()
    await _broadcast_status()
    return sim_status_payload()


@router.post("/demo/start", dependencies=[Depends(require_demo_token)])
@limiter.limit("20/minute")
async def demo_start(request: Request):
    """EVENT DEMO MODE: fresh reset, 240x clinical time, showcase patient
    armed. The full deterioration arc plays in ~60–90 real seconds."""
    session = SessionLocal()
    try:
        _reset_database(session)
        hospital.mode = "EVENT_DEMO"
        hospital.status = "RUNNING"
        hospital.minutes_per_tick = 4.0
        bootstrap(session)
        write_audit(session, "DEMO_STARTED", hospital.sim_now,
                    metadata={"speed": "240x", "showcase_patient": "P-1047"})
        session.commit()
    finally:
        session.close()
    await _broadcast_status()
    return sim_status_payload()


@router.post("/demo/stop")
async def demo_stop(session: Session = Depends(get_session)):
    hospital.mode = "STANDARD"
    hospital.minutes_per_tick = 2.0
    write_audit(session, "DEMO_STOPPED", hospital.sim_now)
    session.commit()
    await _broadcast_status()
    return sim_status_payload()


@router.post("/deteriorate/{patient_id}", dependencies=[Depends(require_demo_token)])
@limiter.limit("20/minute")
async def deteriorate(request: Request, patient_id: str,
                      session: Session = Depends(get_session)):
    sim = hospital.patients.get(patient_id.upper())
    if sim is None:
        raise HTTPException(status_code=404, detail="Patient not found")
    if not hospital.deteriorate(patient_id.upper()):
        raise HTTPException(status_code=404, detail="Patient not found")
    patient = (
        session.query(Patient)
        .filter(Patient.display_id == patient_id.upper())
        .first()
    )
    if patient is not None:
        patient.scenario = "rapid_deterioration"
        write_audit(session, "SCENARIO_TRIGGERED", hospital.sim_now,
                    patient_id=patient.id,
                    metadata={"scenario": "rapid_deterioration",
                              "triggered_by": "demo_control"})
        session.commit()
    await _broadcast_status()
    return {"patient_id": patient_id.upper(),
            "scenario": "rapid_deterioration", "status": "triggered"}
