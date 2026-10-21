"""Simulation control endpoints — including Event Demo Mode."""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request

from app.core.security import limiter, require_demo_token
from app.core.config import settings
from app.database.db import SessionLocal, get_session
from app.models.tables import (Alert, AuditLog, Observation, Patient,
                               RiskPrediction, SimulationSession,
                               V1HourlyPrediction)
from app.services import clinical_loop
from app.services import monitoring as monitoring_svc
from app.services.audit import write_audit
from app.simulator.engine import hospital
from app.websocket.manager import manager

log = logging.getLogger("sepsis.reset")

RESET_IDLE = "idle"
RESET_RUNNING = "running"
RESET_COMPLETED = "completed"
RESET_FAILED = "failed"

# Exclusive reset lock (single-process). Held for the whole background
# reset so concurrent requests get 409 instead of interleaved wipes.
_reset_lock = asyncio.Lock()


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def reset_status_payload() -> dict:
    """Observable reset lifecycle for GET /reset/status and polling."""
    started = hospital.reset_started_at
    finished = hospital.reset_finished_at
    duration: float | None = None
    if started:
        try:
            end = datetime.fromisoformat(finished) if finished else datetime.now(timezone.utc)
            # fromisoformat handles the trailing "+00:00"; a naive stamp
            # can only come from a bug, never crash the status endpoint.
            start = datetime.fromisoformat(started)
            if start.tzinfo is None:
                start = start.replace(tzinfo=timezone.utc)
            if end.tzinfo is None:
                end = end.replace(tzinfo=timezone.utc)
            duration = round((end - start).total_seconds(), 1)
        except ValueError:
            duration = None
    return {
        "state": hospital.reset_state,
        "started_at": started,
        "finished_at": finished,
        "duration_s": duration,
        "error": hospital.reset_error,
        # Reset progress (additive — older clients ignore these keys):
        # stage is wait-for-clinical-pass | wipe | backfill | audit while a
        # reset runs, None otherwise. "backfill" is the 72-pass reseed that
        # includes the V1 hourly inference; pass_completed/pass_total track
        # it 0..72.
        "stage": hospital.reset_stage,
        "pass_completed": hospital.reset_pass_completed,
        "pass_total": hospital.reset_pass_total,
    }

router = APIRouter(prefix="/api/v1/simulation", tags=["simulation"])


def sim_status_payload() -> dict:
    return {
        "status": hospital.status,
        "mode": hospital.mode,
        "speed_multiplier": hospital.get_speed(),
        "minutes_per_tick": hospital.minutes_per_tick,
        "sim_time": hospital.sim_now,
        "session_started_at": hospital.session_started_at,
        "patient_count": len(hospital.patients),
        # Observable reset lifecycle: a failed reset must never look like
        # a healthy running sim (see _reset_worker failure handling).
        "reset_state": hospital.reset_state,
    }


async def _broadcast_status() -> None:
    await manager.broadcast({
        "type": "simulation.status", "timestamp": hospital.sim_now,
        "patient_id": None, "payload": sim_status_payload(),
    })


def _reset_database(session: Session) -> None:
    # Deletion order follows the FK dependency graph (children first):
    #   audit_logs -> alerts.id, patients.id
    #   risk_predictions, v1_hourly_predictions, observations, alerts -> patients.id
    # Deleting alerts before audit_logs violates audit_logs_alert_id_fkey
    # (the production 500 on /demo/start). Single transaction: any failure
    # rolls the whole wipe back, never a partial delete.
    try:
        for model in (AuditLog, RiskPrediction, V1HourlyPrediction,
                      Observation, Alert, SimulationSession, Patient):
            session.query(model).delete()
        session.commit()
    except Exception:
        session.rollback()
        raise
    # Egress optimization: invalidate incremental caches after wipe.
    # Without this, the caches would serve stale pre-wipe data.
    from app.services.clinical_loop import invalidate_caches
    invalidate_caches()


def bootstrap(session: Session, progress_cb=None, *,
              backfill: bool = True, open_session: bool = True) -> None:
    """Seed the hospital and (by default) generate the 6h history.
    Idempotent: used at startup and by RESET DEMO so every judging
    run starts identically. progress_cb(completed, total) is
    forwarded to the backfill when given (reset progress reporting);
    None keeps the historical behavior.

    backfill=False + open_session=False is the standby first-install
    path: the roster is seeded so the dashboard has patients, but NO
    history is generated and NO monitoring session is opened — a
    fresh deployment produces no data until an operator explicitly
    starts monitoring."""
    sim_start = datetime.now().replace(microsecond=0)
    hospital.seed(session, sim_start)
    if not backfill:
        # seed() pre-positions the clock BACKFILL_MINUTES in the past
        # so the backfill can advance it; without a backfill the
        # clock starts at the live start time instead.
        hospital.sim_now = sim_start
        session.commit()
        return
    clinical_loop.run_backfill(session, hospital, progress_cb=progress_cb)
    if not open_session:
        session.commit()
        return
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


@router.post("/speed/{speed}", dependencies=[Depends(require_demo_token)])
@limiter.limit("10/minute")
async def set_speed(request: Request, speed: int,
                   session: Session = Depends(get_session)):
    """Set simulation speed (1, 120, or 240). Operator-authorized.

    - 1x: Real-time (0.0833 sim-min per 5s tick)
    - 120x: 10 sim-min per 5s tick (1 real sec = 2 sim-min)
    - 240x: 20 sim-min per 5s tick (1 real sec = 4 sim-min)

    Does not reset patients or historical data. Speed change is logged
    in audit trail.
    """
    if speed not in (1, 120, 240):
        raise HTTPException(status_code=400,
                          detail="Speed must be 1, 120, or 240")
    old_speed = hospital.get_speed()
    if not hospital.set_speed(speed):
        raise HTTPException(status_code=400, detail="Invalid speed")
    write_audit(session, "SPEED_CHANGED", hospital.sim_now,
                metadata={"old_speed": old_speed,
                         "new_speed": speed,
                         "minutes_per_tick": hospital.minutes_per_tick})
    session.commit()
    await _broadcast_status()
    return {"speed": speed,
            "minutes_per_tick": hospital.minutes_per_tick,
            "status": "updated"}


async def _broadcast_reset() -> None:
    """Tell WebSocket clients the database was wiped and reseeded so they
    refetch authoritative snapshots instead of showing pre-reset state."""
    await manager.broadcast({
        "type": "simulation.reset", "timestamp": hospital.sim_now,
        "patient_id": None, "payload": sim_status_payload(),
    })


def _do_reset_sync(kind: str) -> None:
    """Blocking half of a reset: wipe + reseed + 6h backfill.

    Plain SYNC function — runs in a worker thread via asyncio.to_thread,
    NEVER the event loop, so health checks, other API requests and the
    WebSocket stay alive during the multi-minute reseed on small
    instances. Uses its own session; the clinical loop cannot interleave
    (resetting=True and the in-flight pass was waited out before this
    starts). Must stay sync: asyncio.to_thread does not await coroutines.
    """
    session = SessionLocal()
    try:
        hospital.reset_stage = "wipe"
        log.info("reset %s: wiping database", kind)
        _reset_database(session)
        log.info("reset %s: wipe complete; reseeding", kind)

        hospital.reset_stage = "backfill"
        hospital.reset_pass_completed = 0

        def _backfill_progress(completed: int, total: int) -> None:
            # Runs in this worker thread; plain attribute writes are
            # atomic under the GIL and safe for the status endpoint to
            # read from the event loop.
            hospital.reset_pass_completed = completed
            hospital.reset_pass_total = total

        bootstrap(session, progress_cb=_backfill_progress)
        log.info("reset %s: reseed complete", kind)
    finally:
        session.close()


async def _reset_worker(kind: str, audit_event: str | None,
                        audit_metadata: dict | None) -> None:
    """Background reset: wait out the clinical loop, reseed, report.

    Holds _reset_lock for its whole lifetime (released in `finally`, even
    on cancellation/shutdown). On failure the loop stays paused
    (resetting=True) so a partially rebuilt DB is never presented as a
    healthy running sim; a fresh reset recovers cleanly because the wipe
    is idempotent. Restart recovery: if the process dies mid-reset, the
    lifespan reseeds from scratch on an empty DB or rehydrates otherwise
    (see docs/RESET_BEHAVIOR.md).
    """
    t_start = time.monotonic()
    # Fallback phase label for failures before _do_reset_sync sets a
    # stage; the thread-owned stages (wipe/backfill) take precedence via
    # hospital.reset_stage whenever present.
    phase = "wait-for-clinical-pass"
    hospital.reset_stage = phase
    try:
        # Wait for an in-flight clinical pass to ACTUALLY finish — no
        # arbitrary timeout. The pass runs in a worker thread, so the
        # event loop stays free and this wait always terminates; deleting
        # rows while a pass writes would corrupt the reseed.
        waited = 0.0
        while hospital.pass_in_flight:
            if waited == 0:
                log.info("reset %s: waiting for in-flight clinical pass", kind)
            await asyncio.sleep(0.05)
            waited += 0.05
            if waited >= 10 and round(waited) == waited:
                log.warning("reset %s: still waiting for clinical pass "
                            "(%.0fs)", kind, waited)
        if waited > 0:
            log.info("reset %s: clinical pass clear after %.1fs", kind, waited)
        await asyncio.to_thread(_do_reset_sync, kind)
        if audit_event:
            phase = "audit"
            hospital.reset_stage = phase
            session = SessionLocal()
            try:
                write_audit(session, audit_event, hospital.sim_now,
                            metadata=audit_metadata or {})
                session.commit()
            finally:
                session.close()
        hospital.resetting = False
        hospital.reset_state = RESET_COMPLETED
        hospital.reset_stage = None
        hospital.reset_finished_at = _utcnow_iso()
        hospital.reset_error = None
        log.info("reset %s: completed in %.1fs",
                 kind, time.monotonic() - t_start)
        await _broadcast_status()
        await _broadcast_reset()
    except Exception:
        # Prefer the live stage (set by the worker thread) over the local
        # fallback so the reported phase is the one that actually failed.
        failed_stage = hospital.reset_stage or phase
        hospital.reset_state = RESET_FAILED
        hospital.reset_stage = None
        hospital.reset_finished_at = _utcnow_iso()
        # Sanitized: phase only, never the traceback/SQL (those stay in
        # the server log below).
        hospital.reset_error = (
            f"Reset failed during {failed_stage}. "
            "Check the server logs for details."
        )
        log.exception("reset %s: FAILED during %s after %.1fs",
                      kind, failed_stage, time.monotonic() - t_start)
    finally:
        if _reset_lock.locked():
            _reset_lock.release()


async def _schedule_reset(kind: str, audit_event: str | None,
                          audit_metadata: dict | None) -> dict:
    """Schedule an exclusive background reset. Returns the 202 payload.

    Raises 409 if a reset is already running. The check-then-acquire is
    atomic: no await point sits between them in the single-threaded
    event loop, so two concurrent requests cannot both acquire.

    Raises 403 if ALLOW_DEMO_RESET is not explicitly enabled. This
    protects recovered/historical data from accidental wipes via
    /demo/start or /reset. Set ALLOW_DEMO_RESET=true when a fresh
    demo wipe is intentionally desired.
    """
    if not settings.allow_demo_reset:
        raise HTTPException(
            status_code=403,
            detail="Database reset is disabled (ALLOW_DEMO_RESET=false). "
                   "This protects recovered data from accidental deletion. "
                   "Set ALLOW_DEMO_RESET=true to enable intentional resets.")
    if _reset_lock.locked() or hospital.reset_state == RESET_RUNNING:
        raise HTTPException(status_code=409,
                            detail="A reset is already in progress")
    await _reset_lock.acquire()
    try:
        hospital.reset_state = RESET_RUNNING
        hospital.reset_stage = "wait-for-clinical-pass"
        hospital.reset_pass_completed = 0
        hospital.reset_pass_total = 0
        hospital.reset_started_at = _utcnow_iso()
        hospital.reset_finished_at = None
        hospital.reset_error = None
        # Pause new clinical passes BEFORE the worker starts. No await
        # between here and create_task, so the loop cannot interleave.
        hospital.resetting = True
        log.info("reset %s: scheduled", kind)
        asyncio.create_task(_reset_worker(kind, audit_event, audit_metadata))
    except Exception:
        hospital.reset_state = RESET_IDLE
        hospital.reset_stage = None
        hospital.resetting = False
        if _reset_lock.locked():
            _reset_lock.release()
        raise
    return {"accepted": True, "state": RESET_RUNNING}


def _require_monitoring(session: Session) -> None:
    """Write-generating operator controls (reset, demo start,
    deterioration) may only run inside an ACTIVE monitoring
    session. In STANDBY they answer 409 — no endpoint may bypass
    the backend's active-session state to create data."""
    if not monitoring_svc.is_running(session):
        raise HTTPException(
            status_code=409,
            detail="Monitoring is in STANDBY — start monitoring "
                   "before using this control.")


@router.post("/reset", dependencies=[Depends(require_demo_token)], status_code=202)
@limiter.limit("20/minute")
async def reset(request: Request, session: Session = Depends(get_session)):
    """Full deterministic reset: wipe, reseed, regenerate history.

    Returns 202 immediately; the reset runs in the background. Poll
    GET /api/v1/simulation/reset/status until completed/failed.
    Concurrent requests get 409 while a reset is running.
    """
    _require_monitoring(session)
    was_mode = hospital.mode
    speed = hospital.minutes_per_tick
    # Configure before scheduling so the worker records the intended mode.
    # All synchronous — no await point, so the loop cannot interleave
    # before _schedule_reset() raises the resetting flag.
    hospital.mode = was_mode
    hospital.status = "RUNNING"
    hospital.minutes_per_tick = speed
    return await _schedule_reset("reset", None, None)


@router.get("/reset/status")
def get_reset_status():
    """Observable reset lifecycle: idle|running|completed|failed, with
    UTC timestamps, duration and a sanitized error."""
    return reset_status_payload()


@router.post("/demo/start", dependencies=[Depends(require_demo_token)])
@limiter.limit("20/minute")
async def demo_start(request: Request, session: Session = Depends(get_session)):
    """SAFE EVENT DEMO MODE: activate demonstration mode using the existing
    simulated hospital state. NON-DESTRUCTIVE — never wipes, reseeds, or
    deletes any database records.

    This endpoint:
    - Sets hospital.mode = "EVENT_DEMO" (enables demo UI features)
    - Ensures hospital.status = "RUNNING" (resumes if paused)
    - Preserves all existing patients, observations, predictions, alerts
    - Writes a DEMO_STARTED audit event

    Use POST /deteriorate/{patient_id} to trigger simulated deterioration
    on a specific patient. Use POST /demo/stop to return to STANDARD mode.

    Idempotent: repeated calls while already in EVENT_DEMO mode return
    the current status without side effects.
    """
    _require_monitoring(session)
    # Idempotency: already in demo mode → return status, no changes
    if hospital.mode == "EVENT_DEMO":
        return sim_status_payload()

    hospital.mode = "EVENT_DEMO"
    hospital.status = "RUNNING"
    # Do NOT change simulation speed automatically. The existing egress
    # optimizations and configured tick rate are preserved. Operators can
    # adjust speed separately if needed for the demonstration.
    write_audit(session, "DEMO_STARTED", hospital.sim_now,
                metadata={"mode": "EVENT_DEMO", "non_destructive": True})
    session.commit()
    await _broadcast_status()
    return sim_status_payload()


@router.post("/demo/stop")
async def demo_stop(session: Session = Depends(get_session)):
    """End Event Demo Mode: return to STANDARD mode without resetting
    the database. All patients, observations, predictions, and alerts
    are preserved.

    Idempotent: repeated calls while already in STANDARD mode return
    the current status without side effects.
    """
    # Idempotency: already in standard mode → return status, no changes
    if hospital.mode == "STANDARD":
        return sim_status_payload()

    hospital.mode = "STANDARD"
    # Do NOT reset minutes_per_tick — preserve the operator's configured speed.
    write_audit(session, "DEMO_STOPPED", hospital.sim_now,
                metadata={"mode": "STANDARD", "non_destructive": True})
    session.commit()
    await _broadcast_status()
    return sim_status_payload()


@router.post("/deteriorate/{patient_id}", dependencies=[Depends(require_demo_token)])
@limiter.limit("20/minute")
async def deteriorate(request: Request, patient_id: str,
                      session: Session = Depends(get_session)):
    _require_monitoring(session)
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


@router.post("/deteriorate-accelerated/{patient_id}", dependencies=[Depends(require_demo_token)])
@limiter.limit("20/minute")
async def deteriorate_accelerated(request: Request, patient_id: str,
                                 session: Session = Depends(get_session)):
    """One-click accelerated simulated deterioration for evaluation demos.

    Works from STANDARD or EVENT_DEMO mode without requiring Start Demo.
    Uses a 60-simulated-minute accelerated scenario for visible results
    within 15-30 real seconds at 120x/240x speed.

    This is a SIMULATED TEST ACTION — the scenario, timing, and labeling
    make clear this is a demonstration control, not a clinical prediction.
    """
    _require_monitoring(session)
    sim = hospital.patients.get(patient_id.upper())
    if sim is None:
        raise HTTPException(status_code=404, detail="Patient not found")
    if not hospital.deteriorate_accelerated(patient_id.upper()):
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
                              "accelerated": True,
                              "duration_min": 60.0,
                              "triggered_by": "demo_control",
                              "label": "SIMULATED TEST ACTION"})
        session.commit()
    await _broadcast_status()
    return {"patient_id": patient_id.upper(),
            "scenario": "rapid_deterioration",
            "accelerated": True,
            "duration_min": 60.0,
            "status": "triggered",
            "label": "SIMULATED TEST ACTION"}
