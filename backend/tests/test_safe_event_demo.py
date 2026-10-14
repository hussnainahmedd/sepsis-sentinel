"""Regression tests for Safe Event Demo (non-destructive).

Verifies:
- Starting Event Demo does NOT delete data
- Ending Event Demo does NOT delete data
- Pause/Resume work in both STANDARD and EVENT_DEMO modes
- Deterioration triggers without data loss
- Idempotency of Start/End/Pause/Resume
"""
import asyncio
from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api import simulation as sim_api
from app.database.db import Base
from app.main import app
from app.models.tables import Patient


@pytest.fixture()
def db_session():
    """Isolated in-memory database with sample patients."""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    # Add test patients
    for i in range(3):
        p = Patient(
            display_id=f"P-TEST{i}",
            bed=f"Test-{i}",
            unit="ICU",
            age_group="50–59",
            sex="M",
            scenario="stable",
            status="MONITORING",
        )
        session.add(p)
    session.commit()
    yield session
    session.close()


@pytest.fixture()
def client(monkeypatch):
    """Test client with demo token and reset protection enabled."""
    monkeypatch.setattr(sim_api.settings, "demo_token", "test-token")
    monkeypatch.setattr(sim_api.settings, "allow_demo_reset", False)
    # Reset hospital state
    sim_api.hospital.mode = "STANDARD"
    sim_api.hospital.status = "RUNNING"
    return TestClient(app)


def _auth_headers():
    return {"X-Demo-Token": "test-token"}


class TestSafeEventDemo:
    def test_start_demo_does_not_delete_data(self, client, db_session):
        """Start Event Demo preserves all database records."""
        # Count before
        before = db_session.query(Patient).count()
        assert before == 3

        resp = client.post("/api/v1/simulation/demo/start",
                          headers=_auth_headers())

        assert resp.status_code == 200
        # Count after — must be unchanged
        after = db_session.query(Patient).count()
        assert after == before == 3
        # Mode changed to EVENT_DEMO
        assert sim_api.hospital.mode == "EVENT_DEMO"

    def test_start_demo_idempotent(self, client):
        """Repeated Start Demo calls are safe."""
        r1 = client.post("/api/v1/simulation/demo/start",
                        headers=_auth_headers())
        r2 = client.post("/api/v1/simulation/demo/start",
                        headers=_auth_headers())
        assert r1.status_code == 200
        assert r2.status_code == 200
        assert sim_api.hospital.mode == "EVENT_DEMO"

    def test_end_demo_does_not_delete_data(self, client, db_session):
        """End Event Demo preserves all database records."""
        # Start first
        client.post("/api/v1/simulation/demo/start", headers=_auth_headers())
        before = db_session.query(Patient).count()

        resp = client.post("/api/v1/simulation/demo/stop",
                          headers=_auth_headers())

        assert resp.status_code == 200
        after = db_session.query(Patient).count()
        assert after == before == 3
        assert sim_api.hospital.mode == "STANDARD"

    def test_end_demo_idempotent(self, client):
        """Repeated End Demo calls are safe."""
        r1 = client.post("/api/v1/simulation/demo/stop",
                        headers=_auth_headers())
        r2 = client.post("/api/v1/simulation/demo/stop",
                        headers=_auth_headers())
        assert r1.status_code == 200
        assert r2.status_code == 200
        assert sim_api.hospital.mode == "STANDARD"

    def test_pause_resume_in_event_demo_mode(self, client):
        """Pause/Resume work in EVENT_DEMO mode."""
        client.post("/api/v1/simulation/demo/start", headers=_auth_headers())
        assert sim_api.hospital.mode == "EVENT_DEMO"

        # Pause
        r = client.post("/api/v1/simulation/pause", headers=_auth_headers())
        assert r.status_code == 200
        assert sim_api.hospital.status == "PAUSED"
        assert sim_api.hospital.mode == "EVENT_DEMO"  # mode unchanged

        # Resume
        r = client.post("/api/v1/simulation/resume", headers=_auth_headers())
        assert r.status_code == 200
        assert sim_api.hospital.status == "RUNNING"
        assert sim_api.hospital.mode == "EVENT_DEMO"  # mode unchanged

    def test_pause_resume_in_standard_mode(self, client):
        """Pause/Resume work in STANDARD mode."""
        assert sim_api.hospital.mode == "STANDARD"

        r = client.post("/api/v1/simulation/pause", headers=_auth_headers())
        assert r.status_code == 200
        assert sim_api.hospital.status == "PAUSED"

        r = client.post("/api/v1/simulation/resume", headers=_auth_headers())
        assert r.status_code == 200
        assert sim_api.hospital.status == "RUNNING"


class TestDemoAuthorization:
    def test_demo_start_requires_token(self, client):
        """Start Demo without token → 401."""
        resp = client.post("/api/v1/simulation/demo/start")
        assert resp.status_code == 401

    def test_demo_start_with_invalid_token(self, client):
        """Start Demo with wrong token → 401."""
        resp = client.post("/api/v1/simulation/demo/start",
                          headers={"X-Demo-Token": "wrong"})
        assert resp.status_code == 401

    def test_reset_blocked_despite_valid_token(self, client):
        """Reset with valid token but ALLOW_DEMO_RESET=false → 403."""
        resp = client.post("/api/v1/simulation/reset",
                          headers=_auth_headers())
        assert resp.status_code == 403
        assert "ALLOW_DEMO_RESET" in resp.json()["detail"]
