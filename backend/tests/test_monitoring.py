"""Manual monitoring control — standby default, start/stop,
persistence across restarts, duplicate-worker safety, the camera
gate, and the write-rate proof.

The in-process tests share the suite app/DB, so each one drives
the state explicitly through the API and leaves monitoring RUNNING
behind it (other modules depend on a live simulation). The
subprocess test owns a private database file and verifies the
first-install STANDBY default plus restart recovery — the two
behaviors that cannot be observed inside a shared process.
"""
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.database.db import SessionLocal
from app.main import app
from app.models.tables import (AuditLog, Observation, Patient,
                               SimulationSession)

BACKEND_DIR = Path(__file__).resolve().parent.parent
NORMAL = {"heart_rate": 88, "spo2": 97, "systolic_bp": 118,
          "diastolic_bp": 76, "respiratory_rate": 17, "temperature": 37.2,
          "mean_arterial_pressure": 90}
PATIENT = "P-1051"


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(autouse=True)
def _leave_running(client):
    yield
    client.post("/api/v1/monitoring/start", json={"actor": "test"})


def _counts():
    s = SessionLocal()
    try:
        return (s.query(Patient).count(),
                s.query(Observation).count())
    finally:
        s.close()


def _open_sessions():
    s = SessionLocal()
    try:
        return s.query(SimulationSession).filter(
            SimulationSession.ended_at.is_(None),
            SimulationSession.status == "RUNNING").count()
    finally:
        s.close()


def test_status_reports_running_with_timestamps(client):
    client.post("/api/v1/monitoring/start", json={"actor": "test"})
    body = client.get("/api/v1/monitoring/status").json()
    assert body["state"] == "RUNNING"
    assert body["worker_running"] is True
    assert body["last_started_at"] is not None


def test_stop_then_start_cycle_is_audited(client):
    # Drive a full cycle owned by THIS test: stop first (so the
    # following start must open a fresh session), then start, then
    # stop — both transitions must be in the audit log. (A bare
    # start against an already-open session is idempotent and
    # correctly writes nothing.)
    client.post("/api/v1/monitoring/stop", json={"actor": "test"})
    body = client.post("/api/v1/monitoring/start",
                       json={"actor": "test-op"}).json()
    assert body["state"] == "RUNNING"
    body = client.post("/api/v1/monitoring/stop",
                       json={"actor": "test-op"}).json()
    assert body["state"] == "STANDBY"
    assert body["last_stopped_at"] is not None
    s = SessionLocal()
    try:
        types = {r.event_type for r in s.query(AuditLog).filter(
            AuditLog.event_type.in_(
                ["MONITORING_STARTED", "MONITORING_STOPPED"])).all()}
    finally:
        s.close()
    assert types == {"MONITORING_STARTED", "MONITORING_STOPPED"}
    client.post("/api/v1/monitoring/start", json={"actor": "test"})


def test_double_start_is_idempotent(client):
    client.post("/api/v1/monitoring/start", json={"actor": "test"})
    client.post("/api/v1/monitoring/start", json={"actor": "test"})
    assert _open_sessions() == 1
    body = client.get("/api/v1/monitoring/status").json()
    assert body["state"] == "RUNNING"


def test_write_rate_drops_to_zero_in_standby(client):
    client.post("/api/v1/monitoring/start", json={"actor": "test"})
    time.sleep(2.2)                       # let passes accrue
    _, running_a = _counts()
    time.sleep(2.2)
    _, running_b = _counts()
    assert running_b > running_a          # generation is real

    client.post("/api/v1/monitoring/stop", json={"actor": "test"})
    time.sleep(1.2)                       # let any in-flight pass land
    _, stopped_a = _counts()
    time.sleep(3.2)                       # > 3 tick intervals
    _, stopped_b = _counts()
    assert stopped_b == stopped_a        # zero writes in standby

    client.post("/api/v1/monitoring/start", json={"actor": "test"})
    deadline = time.time() + 12
    grew = False
    while time.time() < deadline:
        time.sleep(0.7)
        _, now_count = _counts()
        if now_count > stopped_b:
            grew = True
            break
    assert grew, "generation did not resume after Start"


def test_data_preserved_across_stop_start(client):
    client.post("/api/v1/monitoring/start", json={"actor": "test"})
    patients_a, obs_a = _counts()
    client.post("/api/v1/monitoring/stop", json={"actor": "test"})
    client.post("/api/v1/monitoring/start", json={"actor": "test"})
    patients_b, obs_b = _counts()
    assert patients_b == patients_a
    assert obs_b >= obs_a                 # history is never deleted


def _live_patient(client) -> str:
    """Any currently-MONITORING patient from the live census.

    A fixed roster id is not safe here: turnover discharges
    patients as sim time accrues during a long suite run, and the
    ingest endpoint correctly answers 409 for a discharged
    patient."""
    patients = client.get("/api/v1/patients").json()
    return patients[0]["display_id"]


def _camera_payload(patient_id: str):
    return {
        "patient_id": patient_id, "camera_source": "android_ipcam",
        "layout": "OCR_MODE", "screen_detected": True,
        "freshness": "FRESH",
        "confirmed": {k: {"value": v, "confidence": 95, "samples": 3}
                      for k, v in NORMAL.items()},
        "field_status": {},
    }


def test_status_payload_includes_observation_count(client):
    body = client.get("/api/v1/monitoring/status").json()
    assert isinstance(body["observations_saved"], int)
    assert body["observations_saved"] >= 0
    assert "retention_max_observations" in body


def test_write_generating_controls_gated_in_standby(client):
    patient = _live_patient(client)
    client.post("/api/v1/monitoring/stop", json={"actor": "test"})
    r = client.post(f"/api/v1/simulation/deteriorate-accelerated/{patient}")
    assert r.status_code == 409
    r = client.post("/api/v1/simulation/demo/start", json={})
    assert r.status_code == 409
    r = client.post("/api/v1/simulation/reset", json={})
    assert r.status_code == 409
    # ...and the same controls work inside an active session.
    client.post("/api/v1/monitoring/start", json={"actor": "test"})
    r = client.post(f"/api/v1/simulation/deteriorate-accelerated/{patient}")
    assert r.status_code == 200


def test_retention_cap_auto_stops_monitoring(client):
    from app.core.config import settings
    client.post("/api/v1/monitoring/start", json={"actor": "test"})
    _, obs_now = _counts()
    # Cap already reached → the very next checked pass must stop
    # monitoring (audited) rather than write one row more.
    settings.monitoring_max_observations = max(obs_now, 1)
    try:
        deadline = time.time() + 25
        state = None
        while time.time() < deadline:
            state = client.get("/api/v1/monitoring/status").json()
            if state["state"] == "STANDBY":
                break
            time.sleep(0.8)
        assert state is not None and state["state"] == "STANDBY"
        s = SessionLocal()
        try:
            reasons = [
                (r.event_metadata or {}).get("reason")
                for r in s.query(AuditLog).filter(
                    AuditLog.event_type == "MONITORING_STOPPED").all()
            ]
        finally:
            s.close()
        assert "retention_cap" in reasons
    finally:
        settings.monitoring_max_observations = 0
        client.post("/api/v1/monitoring/start", json={"actor": "test"})


def test_camera_ingest_blocked_in_standby(client):
    patient = _live_patient(client)
    client.post("/api/v1/monitoring/stop", json={"actor": "test"})
    s = SessionLocal()
    try:
        before = s.query(Observation).filter(
            Observation.source == "CAMERA_OCR").count()
    finally:
        s.close()
    r = client.post("/api/v1/camera/readings",
                    json=_camera_payload(patient))
    assert r.status_code == 503
    status = client.get(f"/api/v1/camera/status/{patient}").json()
    assert status["channel"] == "STANDBY"
    s = SessionLocal()
    try:
        after = s.query(Observation).filter(
            Observation.source == "CAMERA_OCR").count()
    finally:
        s.close()
    assert after == before                # nothing stored in standby

    client.post("/api/v1/monitoring/start", json={"actor": "test"})
    r = client.post("/api/v1/camera/readings",
                    json=_camera_payload(patient))
    assert r.status_code == 200


_BOOT_SCRIPT = """
import os, sys, time
from fastapi.testclient import TestClient
from app.main import app
from app.database.db import SessionLocal
from app.models.tables import Observation

mode = sys.argv[1]
HDR = {'X-Demo-Token': os.environ['DEMO_TOKEN']}
with TestClient(app) as c:
    state = c.get('/api/v1/monitoring/status').json()
    if mode == 'start':
        c.post('/api/v1/monitoring/start', json={'actor': 'boot-test'},
               headers=HDR)
        state = c.get('/api/v1/monitoring/status').json()
        time.sleep(3.0)
    if mode == 'stop':
        c.post('/api/v1/monitoring/stop', json={'actor': 'boot-test'},
               headers=HDR)
        state = c.get('/api/v1/monitoring/status').json()
    patients = len(c.get('/api/v1/patients').json())
    s = SessionLocal()
    obs = s.query(Observation).count()
    s.close()
    print(state['state'], state['worker_running'], obs, patients)
"""


def _boot(db_path: Path, mode: str,
          boot_state: str | None = None) -> tuple[str, bool, int, int]:
    env = dict(os.environ)
    env.pop("MONITORING_BOOT_STATE", None)   # exercise the DEFAULT
    if boot_state is not None:
        env["MONITORING_BOOT_STATE"] = boot_state
    env["DATABASE_URL"] = f"sqlite:///{db_path}"
    env["DEMO_TOKEN"] = "boot-test-token"
    env["SIMULATION_TICK_SECONDS"] = "1"
    proc = subprocess.run(
        [sys.executable, "-c", _BOOT_SCRIPT, mode], env=env,
        cwd=str(BACKEND_DIR), capture_output=True, text=True,
        timeout=180)
    assert proc.returncode == 0, proc.stderr[-2000:]
    state, worker, obs, patients = \
        proc.stdout.strip().splitlines()[-1].split()
    return state, worker == "True", int(obs), int(patients)


def test_first_install_standby_and_restart_policy(tmp_path):
    db = tmp_path / "mon.db"
    # First install: STANDBY by default, roster seeded, and ZERO
    # observations — no backfill burst, no generation.
    state, worker, obs, patients = _boot(db, "status")
    assert state == "STANDBY" and worker is False and obs == 0
    assert patients == 24
    # Operator starts monitoring; generation begins.
    state, worker, obs, _ = _boot(db, "start")
    assert state == "RUNNING" and worker is True and obs > 0
    # DEFAULT restart policy: a restart NEVER resumes on its own.
    # The open session is closed, history is preserved untouched,
    # and no backfill appears.
    state, worker, obs_after, patients = _boot(db, "status")
    assert state == "STANDBY" and worker is False
    assert obs_after == obs and patients == 24
    # Operator starts again after the restart.
    state, worker, obs2, _ = _boot(db, "start")
    assert state == "RUNNING" and worker is True and obs2 > obs_after
    # APPROVED recovery policy (MONITORING_BOOT_STATE=running): the
    # persisted open session IS honored across a restart.
    state, worker, _, _ = _boot(db, "status", boot_state="running")
    assert state == "RUNNING" and worker is True
    # Stop persists as the final word.
    state, worker, _, _ = _boot(db, "stop")
    assert state == "STANDBY" and worker is False


def test_reset_shaped_database_boots_without_backfill(tmp_path):
    """The post-cleanup production shape: 24 patients exist, every
    data table is EMPTY. A restart must rehydrate read-only, keep
    all 24 patients, write nothing, and stay in STANDBY."""
    db = tmp_path / "reset.db"
    # Boot 1 creates exactly that shape via the standby seed
    # (patients only, zero observations by construction).
    state, worker, obs, patients = _boot(db, "status")
    assert (state, worker, obs, patients) == ("STANDBY", False, 0, 24)
    # Boot 2 takes the populated-DB path (rehydrate).
    state, worker, obs, patients = _boot(db, "status")
    assert state == "STANDBY" and worker is False
    assert obs == 0 and patients == 24
    # Boot 3: starting from this shape generates fresh data only —
    # no historical backfill appears (timestamps would still be
    # few; the count after ~3 s of passes is small).
    state, worker, obs, patients = _boot(db, "start")
    assert state == "RUNNING" and worker is True
    assert 0 < obs < 5000 and patients == 24
