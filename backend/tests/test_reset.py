"""Reset / Event Demo regression tests (BUG 1).

Uses SQLite with FK enforcement ON so the suite reproduces the production
PostgreSQL failure: deleting `alerts` while `audit_logs.alert_id` still
references them raised
    psycopg.errors.ForeignKeyViolation: audit_logs_alert_id_fkey
on POST /api/v1/simulation/demo/start.

NEVER run against production: all fixtures are isolated in-memory or the
local test database file.
"""
import asyncio
from datetime import datetime

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.api import simulation as simulation_api
from app.database.db import Base
from app.models.tables import (Alert, AuditLog, Observation, Patient,
                               RiskPrediction, SimulationSession,
                               V1HourlyPrediction)

T0 = datetime(2026, 10, 2, 6, 0, 0)


@pytest.fixture()
def fk_session():
    """Isolated session with FOREIGN KEY enforcement (like PostgreSQL)."""
    engine = create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def _fk_on(dbapi_conn, _record):
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    yield s
    s.close()


def _seed_full(s):
    """Patients + every dependent row type, incl. audit rows that reference
    alerts (the exact production failure shape)."""
    p1 = Patient(display_id="P-9001", bed="ICU-01", unit="ICU",
                 age_group="65+", sex="M", scenario="stable",
                 status="MONITORING", created_at=T0)
    p2 = Patient(display_id="P-9002", bed="ICU-02", unit="ICU",
                 age_group="65+", sex="F", scenario="stable",
                 status="MONITORING", created_at=T0)
    s.add_all([p1, p2])
    s.flush()
    a1 = Alert(patient_id=p1.id, created_at=T0, severity="CRITICAL",
               risk_probability=90.0, previous_risk=40.0,
               trigger_reason="test", status="ACKNOWLEDGED")
    a2 = Alert(patient_id=p2.id, created_at=T0, severity="HIGH",
               risk_probability=70.0, previous_risk=40.0,
               trigger_reason="test", status="NEW")
    s.add_all([a1, a2])
    s.flush()
    s.add_all([
        # audit row referencing an alert: the production FK violation
        AuditLog(timestamp=T0, event_type="ALERT_ACKNOWLEDGED", actor="test",
                 patient_id=p1.id, alert_id=a1.id,
                 event_metadata={"note": "fk-repro"}),
        AuditLog(timestamp=T0, event_type="ALERT_CREATED", actor="system",
                 patient_id=p2.id, alert_id=a2.id, event_metadata={}),
        AuditLog(timestamp=T0, event_type="SIMULATION_STARTED", actor="system",
                 event_metadata={}),
        Observation(patient_id=p1.id, timestamp=T0,
                    measurement_type="heart_rate", value=88.0, unit="/min",
                    source="VIRTUAL_MONITOR", quality="VALID"),
        RiskPrediction(patient_id=p1.id, timestamp=T0, risk_probability=55.0,
                       risk_level="HIGH", model_version="DEMO-RISK-v1",
                       contributors=[], features={}),
        V1HourlyPrediction(patient_id=p2.id, clinical_hour=3,
                           clinical_timestamp=T0, raw_score=0.5,
                           calibrated_probability=0.02,
                           threshold_positive=False,
                           consecutive_positive_hours=0,
                           elevated_state=False,
                           persistent_alert_state=False),
        SimulationSession(started_at=T0, speed=120.0, mode="STANDARD",
                          status="RUNNING"),
    ])
    s.commit()
    return p1, p2, a1, a2


def _counts(s):
    return {
        m.__tablename__: s.query(m).count()
        for m in (Patient, Alert, AuditLog, Observation, RiskPrediction,
                  V1HourlyPrediction, SimulationSession)
    }


def test_reset_with_alert_referencing_audit_logs(fk_session):
    """Production repro: audit_logs.alert_id -> alerts.id must not block."""
    _seed_full(fk_session)
    assert _counts(fk_session)["audit_logs"] == 3
    simulation_api._reset_database(fk_session)  # raised ForeignKeyViolation
    assert all(v == 0 for v in _counts(fk_session).values())


def test_reset_with_v1_predictions(fk_session):
    _seed_full(fk_session)
    assert _counts(fk_session)["v1_hourly_predictions"] == 1
    simulation_api._reset_database(fk_session)
    assert _counts(fk_session)["v1_hourly_predictions"] == 0
    assert _counts(fk_session)["patients"] == 0


def test_reset_is_repeatable(fk_session):
    _seed_full(fk_session)
    simulation_api._reset_database(fk_session)
    _seed_full(fk_session)
    simulation_api._reset_database(fk_session)
    assert all(v == 0 for v in _counts(fk_session).values())


def test_reset_rolls_back_on_failure(fk_session, monkeypatch):
    """A failed wipe must not leave a partially deleted database."""
    _seed_full(fk_session)
    before = _counts(fk_session)

    real_delete = fk_session.query

    calls = {"n": 0}

    def flaky_query(model):
        calls["n"] += 1
        if calls["n"] == 3:
            raise RuntimeError("simulated mid-wipe failure")
        return real_delete(model)

    monkeypatch.setattr(fk_session, "query", flaky_query)
    with pytest.raises(RuntimeError):
        simulation_api._reset_database(fk_session)
    assert _counts(fk_session) == before


def _stub_hospital(**overrides):
    """Minimal hospital double carrying the reset-coordination fields."""

    class StubHospital:
        resetting = False
        pass_in_flight = True
        reset_state = "idle"
        reset_stage = None
        reset_pass_completed = 0
        reset_pass_total = 0
        reset_started_at = None
        reset_finished_at = None
        reset_error = None
        # Fields read by sim_status_payload() during the worker's
        # completion broadcast.
        status = "RUNNING"
        mode = "STANDARD"
        minutes_per_tick = 2.0
        sim_now = None
        session_started_at = None
        patients = {}

        def get_speed(self):
            # Stub for sim_status_payload(); 2.0 min/tick = 24x
            return 24

    stub = StubHospital()
    for k, v in overrides.items():
        setattr(stub, k, v)
    return stub


def _run_worker(stub, monkeypatch, kind="reset", sync_fn=None):
    """Run _reset_worker against a stub hospital with the lock pre-held
    and resetting=True (as _schedule_reset leaves them). Returns the stub."""
    monkeypatch.setattr(simulation_api, "hospital", stub)
    if sync_fn is not None:
        monkeypatch.setattr(simulation_api, "_do_reset_sync", sync_fn)
    lock = simulation_api._reset_lock
    assert not lock.locked()
    stub.resetting = True  # scheduler raises this before spawning the worker
    stub.reset_stage = "wait-for-clinical-pass"  # as _schedule_reset sets it

    async def main():
        await lock.acquire()
        await simulation_api._reset_worker(kind, None, None)

    asyncio.run(main())
    assert not lock.locked()
    return stub


def test_reset_worker_waits_for_in_flight_pass(monkeypatch):
    """_reset_worker waits (no arbitrary timeout) for an in-flight pass,
    then wipes, reseeds, marks completed and clears the resetting flag."""
    calls = []
    stub = _stub_hospital()
    stub.resetting = True  # scheduler raises this before spawning the worker
    monkeypatch.setattr(simulation_api, "hospital", stub)
    monkeypatch.setattr(
        simulation_api, "_do_reset_sync",
        lambda kind: calls.append("wipe+seed"))
    lock = simulation_api._reset_lock

    async def clear_flag():
        await asyncio.sleep(0.05)
        stub.pass_in_flight = False

    async def main():
        # Lock pre-held, as _schedule_reset leaves it for the worker.
        await lock.acquire()
        await asyncio.gather(
            simulation_api._reset_worker("reset", None, None),
            clear_flag(),
        )

    asyncio.run(main())
    assert not lock.locked()
    assert calls == ["wipe+seed"]
    assert stub.resetting is False
    assert stub.pass_in_flight is False
    assert stub.reset_state == "completed"
    assert stub.reset_error is None
    assert stub.reset_finished_at is not None


def test_reset_worker_failure_is_observable_and_safe(monkeypatch):
    """A failed reset is observable (state=failed, sanitized error) and
    never silently healthy: the loop stays paused so partial data is not
    presented as a running sim. The lock is released for a retry."""
    stub = _stub_hospital(pass_in_flight=False)

    def boom(kind):
        raise RuntimeError("simulated wipe explosion")

    _run_worker(stub, monkeypatch, sync_fn=boom)
    assert stub.reset_state == "failed"
    assert stub.resetting is True  # loop stays paused, not silently healthy
    assert stub.reset_finished_at is not None
    assert stub.reset_error is not None
    # The boom replaced _do_reset_sync wholesale, so the stage never
    # advanced past the scheduler-set wait-for-clinical-pass — and the
    # failure message names it (sanitized, no traceback content).
    assert "wait-for-clinical-pass" in stub.reset_error
    assert "simulated wipe explosion" not in stub.reset_error
    assert "Traceback" not in stub.reset_error
