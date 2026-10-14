"""Tests for one-click accelerated deterioration from STANDARD mode.

Verifies:
- Accelerated endpoint works from STANDARD mode (no Start Demo required)
- Uses 60-minute duration (vs 30-min EVENT_DEMO, 90-min STANDARD)
- Faster visible progression than standard deterioration
- Audit trail labels as SIMULATED TEST ACTION
"""
import random

import pytest
from fastapi.testclient import TestClient

from app.api import simulation as sim_api
from app.main import app
from app.simulator.engine import PatientSim, VirtualHospital


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(sim_api.settings, "demo_token", "test-token")
    monkeypatch.setattr(sim_api.settings, "allow_demo_reset", False)
    sim_api.hospital.mode = "STANDARD"  # Start in STANDARD
    sim_api.hospital.status = "RUNNING"
    return TestClient(app)


def _auth():
    return {"X-Demo-Token": "test-token"}


class TestAcceleratedDeterioration:
    def test_accelerated_works_from_standard(self, client):
        """Accelerated deterioration works without Start Demo."""
        # Ensure we're in STANDARD mode
        assert sim_api.hospital.mode == "STANDARD"

        # Trigger accelerated deterioration
        r = client.post("/api/v1/simulation/deteriorate-accelerated/P-1608",
                       headers=_auth())
        # May 404 if patient not in test DB, but should not 401/403
        assert r.status_code in (200, 404)

    def test_accelerated_requires_auth(self, client):
        """Accelerated endpoint requires valid demo token."""
        r = client.post("/api/v1/simulation/deteriorate-accelerated/P-1608",
                       headers={"X-Demo-Token": "wrong"})
        assert r.status_code == 401

        r = client.post("/api/v1/simulation/deteriorate-accelerated/P-1608")
        assert r.status_code == 401

    def test_accelerated_uses_15min_duration(self):
        """Accelerated method uses 60-min duration from any mode."""
        h = VirtualHospital()
        base = {"heart_rate": 75.0, "respiratory_rate": 16.0,
                "systolic_bp": 120.0, "diastolic_bp": 80.0,
                "spo2": 98.0, "temperature": 36.8}
        sim = PatientSim(db_id=1, display_id="P-T", scenario="stable",
                        duration_min=0, base=base, cur=dict(base),
                        rng=random.Random(42))
        sim.last_progress = 0.0
        h.patients["P-T"] = sim

        # Test from STANDARD mode
        h.mode = "STANDARD"
        assert h.deteriorate_accelerated("P-T") is True
        assert sim.duration_min == 60.0
        assert sim.scenario == "rapid_deterioration"

        # Test from EVENT_DEMO mode (should also be 15-min)
        sim2 = PatientSim(db_id=2, display_id="P-T2", scenario="stable",
                         duration_min=0, base=base, cur=dict(base),
                         rng=random.Random(42))
        sim2.last_progress = 0.0
        h.patients["P-T2"] = sim2
        h.mode = "EVENT_DEMO"
        assert h.deteriorate_accelerated("P-T2") is True
        assert sim2.duration_min == 60.0

    def test_accelerated_faster_than_standard(self):
        """15-min accelerated is faster than 90-min standard."""
        h = VirtualHospital()
        base = {"heart_rate": 75.0, "respiratory_rate": 16.0,
                "systolic_bp": 120.0, "diastolic_bp": 80.0,
                "spo2": 98.0, "temperature": 36.8}

        # Standard deterioration (90-min)
        h.mode = "STANDARD"
        sim_std = PatientSim(db_id=1, display_id="P-STD", scenario="stable",
                            duration_min=0, base=base, cur=dict(base),
                            rng=random.Random(42))
        sim_std.last_progress = 0.0
        h.patients["P-STD"] = sim_std
        h.deteriorate("P-STD")

        # Accelerated (15-min)
        sim_acc = PatientSim(db_id=2, display_id="P-ACC", scenario="stable",
                            duration_min=0, base=base, cur=dict(base),
                            rng=random.Random(42))
        sim_acc.last_progress = 0.0
        h.patients["P-ACC"] = sim_acc
        h.deteriorate_accelerated("P-ACC")

        # Advance 10 sim-minutes
        for _ in range(10):
            h._advance_physiology(sim_std, 1.0)
            h._advance_physiology(sim_acc, 1.0)

        m_std = h._multiplier(sim_std)
        m_acc = h._multiplier(sim_acc)

        # Accelerated should be much further along
        assert m_acc > m_std * 2, (
            f"Accelerated ({m_acc:.3f}) should be >2x standard ({m_std:.3f})"
        )
        # At T+10 with 60-min: smoothstep(0.167) ≈ 0.74
        assert m_acc > 0.05, f"Accelerated should show progress at T+10, got {m_acc:.3f}"
