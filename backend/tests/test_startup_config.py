"""Regression tests for the Stage 3 branch startup failure.

Incident (2026-10-20): on a fresh checkout of
feature/camera-monitoring the backend crashed in lifespan —

    if app_settings.simulation.enabled:
    AttributeError: 'SimulationConfig' object has no attribute 'enabled'

Root cause: main.py carried the SIMULATION_ENABLED lifespan gate
(from the standby-backend work) while config.py's SimulationConfig
never gained the matching `enabled` field on that branch — the two
halves of one change were split across branches. These tests pin
the contract: the field exists, defaults to enabled (existing
behaviour preserved), honours SIMULATION_ENABLED=false, and the
app boots cleanly in both modes.
"""
import os
import subprocess
import sys

from fastapi.testclient import TestClient

from app.core.config import SimulationConfig, settings
from app.main import app


def test_app_settings_expose_simulation_enabled():
    # The exact attribute the lifespan dereferences.
    assert hasattr(settings.simulation, "enabled")
    assert isinstance(settings.simulation.enabled, bool)


def test_simulation_enabled_by_default(monkeypatch):
    monkeypatch.delenv("SIMULATION_ENABLED", raising=False)
    assert SimulationConfig().enabled is True


def test_simulation_disabled_by_env(monkeypatch):
    monkeypatch.setenv("SIMULATION_ENABLED", "false")
    assert SimulationConfig().enabled is False
    monkeypatch.setenv("SIMULATION_ENABLED", "FALSE")
    assert SimulationConfig().enabled is False


def test_simulation_enabled_explicit_true(monkeypatch):
    monkeypatch.setenv("SIMULATION_ENABLED", "true")
    assert SimulationConfig().enabled is True


def test_app_boots_and_health_ok():
    with TestClient(app) as client:
        resp = client.get("/api/v1/health")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "ok"
        assert body["simulation"] == "RUNNING"


def test_app_boots_with_simulation_disabled():
    # Env must be set before the app module is imported, so this
    # boots a fresh interpreter — the same path uvicorn takes.
    code = (
        "from fastapi.testclient import TestClient\n"
        "from app.main import app\n"
        "with TestClient(app) as c:\n"
        "    b = c.get('/api/v1/health').json()\n"
        "    print(b['status'], b['simulation'])\n"
    )
    env = dict(os.environ, SIMULATION_ENABLED="false",
               DATABASE_URL="sqlite://", DEMO_TOKEN="test-token")
    proc = subprocess.run([sys.executable, "-c", code], env=env,
                          capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stderr[-2000:]
    assert "AttributeError" not in proc.stderr
    status, _simulation = proc.stdout.strip().splitlines()[-1].split()
    assert status == "ok"
    # Note: health's "simulation" field reports hospital.status (a
    # state label) in both modes; the gate's real effect — no worker,
    # no new observations — is recorded by the startup log line
    # "SIMULATION_ENABLED=false: background simulation worker
    # disabled", verified manually against uvicorn on 2026-10-20.
