"""Async reset regression tests (production 502 fix).

POST /api/v1/simulation/demo/start and /reset now return 202 immediately
and run the wipe+reseed+backfill in a background worker thread. These
tests verify, over HTTP:

- 202 returns promptly (long before the reset finishes)
- health/status stay responsive during a reset (event loop not blocked)
- concurrent resets get 409, never overlapping wipes
- the reset waits for an in-flight clinical pass (no arbitrary timeout)
- failures are observable and never silently healthy; retry recovers
- the demo-token guard still runs before scheduling
- a full end-to-end reset still reseeds deterministically

The blocking reseed is monkeypatched to a short sleep in most tests so
the suite stays fast; one end-to-end test runs the real 72-pass backfill.
"""
import time

import pytest
from fastapi.testclient import TestClient

from app.api import simulation as simulation_api
from app.core import config
from app.main import app
from app.simulator.engine import hospital

TOKEN = "async-test-token"
HEADERS = {"X-Demo-Token": TOKEN}


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(autouse=True)
def _quiesce(monkeypatch):
    """Hermetic reset coordination state; clinical loop idled."""
    monkeypatch.setattr(config.settings, "demo_token", "")
    hospital.status = "PAUSED"
    hospital.resetting = False
    hospital.pass_in_flight = False
    hospital.reset_state = "idle"
    hospital.reset_stage = None
    hospital.reset_pass_completed = 0
    hospital.reset_pass_total = 0
    hospital.reset_started_at = None
    hospital.reset_finished_at = None
    hospital.reset_error = None
    assert not simulation_api._reset_lock.locked()
    yield
    hospital.resetting = False
    hospital.pass_in_flight = False
    assert not simulation_api._reset_lock.locked()


def _slow_sync(monkeypatch, seconds=3, calls=None):
    def fake(kind):
        if calls is not None:
            calls.append(kind)
        time.sleep(seconds)

    monkeypatch.setattr(simulation_api, "_do_reset_sync", fake)


def _wait_for_state(client, want=("completed", "failed"), timeout=30.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        s = client.get("/api/v1/simulation/reset/status").json()
        if s["state"] in want:
            return s
        time.sleep(0.5)
    raise AssertionError(
        f"reset never reached {want}: {client.get('/api/v1/simulation/reset/status').json()}")


def test_reset_status_initial_shape(client):
    s = client.get("/api/v1/simulation/reset/status").json()
    assert s["state"] == "idle"
    assert s["started_at"] is None
    assert s["finished_at"] is None
    assert s["duration_s"] is None
    assert s["error"] is None
    # Reset progress keys are always present (additive, backward
    # compatible): no stage and zeroed counters when idle.
    assert s["stage"] is None
    assert s["pass_completed"] == 0
    assert s["pass_total"] == 0


def test_reset_status_reports_stage_while_running(client, monkeypatch):
    """The stage is observable mid-reset and clears on completion."""
    _slow_sync(monkeypatch, seconds=3)
    r = client.post("/api/v1/simulation/demo/start")
    assert r.status_code == 202
    # The worker may already have advanced past the wait phase by the
    # time this GET lands — either in-flight stage is fine.
    s = client.get("/api/v1/simulation/reset/status").json()
    assert s["state"] == "running"
    assert s["stage"] in ("wait-for-clinical-pass", "wipe+reseed")
    assert s["pass_completed"] == 0
    assert s["pass_total"] == 0
    done = _wait_for_state(client)
    assert done["state"] == "completed"
    assert done["stage"] is None


def test_run_backfill_reports_progress(monkeypatch):
    """progress_cb(completed, total) fires once per pass; the default
    None keeps the historical behavior."""
    from app.services import clinical_loop

    calls: list = []
    monkeypatch.setattr(clinical_loop, "run_pass", lambda *a, **k: [])
    clinical_loop.run_backfill(
        session=None, hospital=hospital,
        total_minutes=10.0, step_minutes=5.0,
        progress_cb=lambda c, t: calls.append((c, t)))
    assert calls == [(1, 2), (2, 2)]
    # No callback: still runs every pass without error.
    clinical_loop.run_backfill(
        session=None, hospital=hospital,
        total_minutes=10.0, step_minutes=5.0)


def test_demo_start_returns_202_promptly(client, monkeypatch):
    """202 lands long before the (3s fake) reset finishes."""
    _slow_sync(monkeypatch, seconds=3)
    t0 = time.monotonic()
    r = client.post("/api/v1/simulation/demo/start")
    dt = time.monotonic() - t0
    assert r.status_code == 202, r.text
    assert r.json() == {"accepted": True, "state": "running"}
    assert dt < 2.0, f"202 took {dt:.1f}s — the request blocked on the reset"
    s = client.get("/api/v1/simulation/reset/status").json()
    assert s["state"] == "running"
    assert s["started_at"] is not None
    done = _wait_for_state(client)
    assert done["state"] == "completed"
    assert done["duration_s"] is not None and done["duration_s"] >= 0
    assert hospital.resetting is False


def test_health_responsive_during_reset(client, monkeypatch):
    """The event loop is not blocked: health + status answer mid-reset."""
    _slow_sync(monkeypatch, seconds=4)
    r = client.post("/api/v1/simulation/reset")
    assert r.status_code == 202
    t0 = time.monotonic()
    h = client.get("/api/v1/health")
    dt = time.monotonic() - t0
    assert h.status_code == 200
    assert dt < 2.0, f"health took {dt:.1f}s during reset — loop is blocked"
    st = client.get("/api/v1/simulation/status")
    assert st.status_code == 200
    assert st.json()["reset_state"] == "running"
    done = _wait_for_state(client)
    assert done["state"] == "completed"


def test_concurrent_resets_conflict(client, monkeypatch):
    """A second reset while one runs gets 409; wipes never overlap."""
    calls: list = []
    _slow_sync(monkeypatch, seconds=3, calls=calls)
    r1 = client.post("/api/v1/simulation/demo/start")
    assert r1.status_code == 202
    r2 = client.post("/api/v1/simulation/demo/start")
    assert r2.status_code == 409, r2.text
    assert "already in progress" in r2.json()["detail"]
    r3 = client.post("/api/v1/simulation/reset")
    assert r3.status_code == 409
    done = _wait_for_state(client)
    assert done["state"] == "completed"
    assert calls == ["demo"], f"overlapping wipes detected: {calls}"
    # Lock released: a new reset is accepted after completion.
    r4 = client.post("/api/v1/simulation/reset")
    assert r4.status_code == 202
    done = _wait_for_state(client)
    assert done["state"] == "completed"
    assert calls == ["demo", "reset"]


def test_reset_waits_for_in_flight_pass(client, monkeypatch):
    """No arbitrary timeout: the wipe does not start while a clinical
    pass is flagged in-flight, however long it takes."""
    started: list = []

    def fake(kind):
        started.append(kind)

    monkeypatch.setattr(simulation_api, "_do_reset_sync", fake)
    hospital.pass_in_flight = True  # simulate a slow clinical pass
    r = client.post("/api/v1/simulation/demo/start")
    assert r.status_code == 202
    time.sleep(0.6)
    assert started == [], "wipe started while a clinical pass was in-flight"
    s = client.get("/api/v1/simulation/reset/status").json()
    assert s["state"] == "running"
    hospital.pass_in_flight = False  # the pass finally lands
    done = _wait_for_state(client)
    assert done["state"] == "completed"
    assert started == ["demo"]


def test_reset_failure_observable_and_recoverable(client, monkeypatch):
    """Failures surface via /reset/status with a sanitized error, the
    loop stays paused (never silently healthy), and a retry recovers."""

    def boom(kind):
        # Mirror the real _do_reset_sync: stage is "wipe" when the wipe blows up.
        hospital.reset_stage = "wipe"
        raise RuntimeError("simulated catastrophic wipe failure")

    monkeypatch.setattr(simulation_api, "_do_reset_sync", boom)
    r = client.post("/api/v1/simulation/reset")
    assert r.status_code == 202
    done = _wait_for_state(client)
    assert done["state"] == "failed"
    assert done["error"] is not None
    assert "wipe" in done["error"]
    assert "catastrophic" not in done["error"]
    assert "Traceback" not in done["error"]
    # Never silently healthy: the clinical loop remains paused.
    assert hospital.resetting is True
    # A fresh reset recovers (lock was released, wipe is idempotent).
    _slow_sync(monkeypatch, seconds=1)
    r2 = client.post("/api/v1/simulation/reset")
    assert r2.status_code == 202
    done2 = _wait_for_state(client)
    assert done2["state"] == "completed"
    assert hospital.resetting is False


def test_demo_start_guard_still_enforced(client, monkeypatch):
    """The demo-token guard runs before any reset is scheduled."""
    monkeypatch.setattr(config.settings, "demo_token", TOKEN)
    r = client.post("/api/v1/simulation/demo/start")
    assert r.status_code == 403
    r = client.post("/api/v1/simulation/demo/start",
                    headers={"X-Demo-Token": "wrong"})
    assert r.status_code == 403
    assert hospital.reset_state == "idle"
    r = client.post("/api/v1/simulation/demo/start", headers=HEADERS)
    assert r.status_code == 202
    done = _wait_for_state(client, timeout=120.0)
    assert done["state"] == "completed"


def test_demo_start_end_to_end_deterministic(client):
    """Full real reseed through the async path: 202 fast, eventual
    completion, deterministic 24-patient census. While running,
    reset/status explicitly identifies the backfill phase and the pass
    counter increases throughout it."""
    t0 = time.monotonic()
    r = client.post("/api/v1/simulation/demo/start")
    dt = time.monotonic() - t0
    assert r.status_code == 202, r.text
    assert dt < 5.0, f"202 took {dt:.1f}s"

    # Sample progress mid-flight: the V1 backfill phase must be
    # explicitly identified and pass_completed must increase.
    samples: list[tuple] = []
    deadline = time.monotonic() + 180.0
    done = None
    while time.monotonic() < deadline:
        s = client.get("/api/v1/simulation/reset/status").json()
        samples.append((s["stage"], s["pass_completed"], s["pass_total"]))
        if s["state"] in ("completed", "failed"):
            done = s
            break
        time.sleep(1.0)
    assert done is not None, "reset never reached a terminal state"
    assert done["state"] == "completed", done
    assert done["duration_s"] is not None and done["duration_s"] > 0

    stages = {stage for stage, _, _ in samples}
    assert "backfill" in stages, f"backfill phase never identified: {stages}"
    counts = [c for _, c, _ in samples]
    assert max(counts) > min(counts), "pass_completed never increased"
    assert done["pass_completed"] == 72 == done["pass_total"]

    patients = client.get("/api/v1/patients").json()
    assert len(patients) == 24
    assert hospital.mode == "EVENT_DEMO"
    assert hospital.resetting is False
