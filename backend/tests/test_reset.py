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


def test_guarded_reset_coordinates_with_loop(monkeypatch):
    """_guarded_reset waits for an in-flight pass, wipes, reseeds, and
    always clears the resetting flag — without touching real state."""
    calls = []

    class StubHospital:
        resetting = False
        pass_in_flight = True

    stub = StubHospital()
    monkeypatch.setattr(simulation_api, "hospital", stub)
    monkeypatch.setattr(
        simulation_api, "_reset_database",
        lambda session: calls.append("wipe"))
    monkeypatch.setattr(
        simulation_api, "bootstrap", lambda session: calls.append("seed"))

    async def clear_flag():
        await asyncio.sleep(0.05)
        stub.pass_in_flight = False

    async def main():
        await asyncio.gather(simulation_api._guarded_reset(), clear_flag())

    asyncio.run(main())
    assert calls == ["wipe", "seed"]
    assert stub.resetting is False
    assert stub.pass_in_flight is False


def test_guarded_reset_clears_flag_on_wipe_failure(monkeypatch):
    class StubHospital:
        resetting = False
        pass_in_flight = False

    stub = StubHospital()
    monkeypatch.setattr(simulation_api, "hospital", stub)

    def boom(session):
        raise RuntimeError("wipe failed")

    monkeypatch.setattr(simulation_api, "_reset_database", boom)
    with pytest.raises(RuntimeError):
        asyncio.run(simulation_api._guarded_reset())
    assert stub.resetting is False
