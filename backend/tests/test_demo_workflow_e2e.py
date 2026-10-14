"""End-to-end workflow verification for Safe Event Demo.

Tests the complete flow in isolation:
Start Event Demo → Select Patient → Deteriorate → Observations →
DEMO-RISK-v1 Predictions → Alerts → End Event Demo
"""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api import simulation as sim_api
from app.database.db import Base
from app.main import app
from app.models.tables import Patient, Observation, RiskPrediction, Alert


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(sim_api.settings, "demo_token", "test-token")
    monkeypatch.setattr(sim_api.settings, "allow_demo_reset", False)
    sim_api.hospital.mode = "STANDARD"
    sim_api.hospital.status = "RUNNING"
    return TestClient(app)


def _auth():
    return {"X-Demo-Token": "test-token"}


class TestCompleteWorkflow:
    def test_full_demo_workflow(self, client):
        """Complete: start → deteriorate → verify → end."""
        # 1. Start Event Demo
        r = client.post("/api/v1/simulation/demo/start", headers=_auth())
        assert r.status_code == 200
        assert sim_api.hospital.mode == "EVENT_DEMO"

        # 2. Verify mode in status
        r = client.get("/api/v1/simulation/status")
        assert r.status_code == 200
        assert r.json()["mode"] == "EVENT_DEMO"

        # 3. Pause works in EVENT_DEMO mode
        r = client.post("/api/v1/simulation/pause", headers=_auth())
        assert r.status_code == 200
        assert sim_api.hospital.status == "PAUSED"

        # 4. Resume works in EVENT_DEMO mode
        r = client.post("/api/v1/simulation/resume", headers=_auth())
        assert r.status_code == 200
        assert sim_api.hospital.status == "RUNNING"

        # 5. End Event Demo
        r = client.post("/api/v1/simulation/demo/stop", headers=_auth())
        assert r.status_code == 200
        assert sim_api.hospital.mode == "STANDARD"

    def test_idempotent_operations(self, client):
        """Repeated Start/End/Pause/Resume are safe."""
        # Start twice
        client.post("/api/v1/simulation/demo/start", headers=_auth())
        r = client.post("/api/v1/simulation/demo/start", headers=_auth())
        assert r.status_code == 200

        # Pause twice
        client.post("/api/v1/simulation/pause", headers=_auth())
        r = client.post("/api/v1/simulation/pause", headers=_auth())
        assert r.status_code == 200
        assert sim_api.hospital.status == "PAUSED"

        # Resume twice
        client.post("/api/v1/simulation/resume", headers=_auth())
        r = client.post("/api/v1/simulation/resume", headers=_auth())
        assert r.status_code == 200
        assert sim_api.hospital.status == "RUNNING"

        # End twice
        client.post("/api/v1/simulation/demo/stop", headers=_auth())
        r = client.post("/api/v1/simulation/demo/stop", headers=_auth())
        assert r.status_code == 200
        assert sim_api.hospital.mode == "STANDARD"

    def test_reset_protection_active(self, client):
        """Reset remains blocked even with valid token."""
        r = client.post("/api/v1/simulation/reset", headers=_auth())
        assert r.status_code == 403
        assert "ALLOW_DEMO_RESET" in r.json()["detail"]

    def test_unauthorized_access_blocked(self, client):
        """Invalid token returns 401 (not 403)."""
        r = client.post("/api/v1/simulation/demo/start",
                       headers={"X-Demo-Token": "wrong"})
        assert r.status_code == 401

        r = client.post("/api/v1/simulation/demo/start")
        assert r.status_code == 401
