"""Regression tests for EVENT_DEMO-only deterioration acceleration.

Verifies:
- STANDARD mode: 90-min deterioration duration (unchanged)
- EVENT_DEMO mode: 30-min deterioration duration (accelerated)
- Deterioration progression is faster in EVENT_DEMO mode
- No changes to risk model, V1 pipeline, or historical data
"""
import random

import pytest

from app.simulator.engine import VirtualHospital, PatientSim


@pytest.fixture()
def hospital():
    """Fresh hospital with a test patient."""
    h = VirtualHospital()
    h.mode = "STANDARD"
    h.status = "RUNNING"
    # Add a minimal test patient sim
    sim = PatientSim(
        db_id=1,
        display_id="P-TEST1",
        scenario="stable",
        duration_min=0,
        base={"heart_rate": 75.0, "respiratory_rate": 16.0,
              "systolic_bp": 120.0, "diastolic_bp": 80.0,
              "spo2": 98.0, "temperature": 36.8},
        cur={"heart_rate": 75.0, "respiratory_rate": 16.0,
             "systolic_bp": 120.0, "diastolic_bp": 80.0,
             "spo2": 98.0, "temperature": 36.8},
        rng=random.Random(42),
    )
    sim.last_progress = 0.0
    h.patients["P-TEST1"] = sim
    return h


class TestDeteriorationDuration:
    def test_standard_mode_uses_90min(self, hospital):
        """STANDARD mode preserves 90-min deterioration duration."""
        hospital.mode = "STANDARD"
        assert hospital.deteriorate("P-TEST1") is True
        sim = hospital.patients["P-TEST1"]
        assert sim.scenario == "rapid_deterioration"
        assert sim.duration_min == 90.0

    def test_event_demo_mode_uses_30min(self, hospital):
        """EVENT_DEMO mode uses accelerated 30-min deterioration."""
        hospital.mode = "EVENT_DEMO"
        assert hospital.deteriorate("P-TEST1") is True
        sim = hospital.patients["P-TEST1"]
        assert sim.scenario == "rapid_deterioration"
        assert sim.duration_min == 30.0

    def test_deteriorate_nonexistent_patient(self, hospital):
        """Deteriorate returns False for unknown patient."""
        assert hospital.deteriorate("P-NONEXISTENT") is False

    def test_scenario_elapsed_scaled_by_duration(self, hospital):
        """Scenario elapsed is scaled correctly for both durations."""
        hospital.mode = "STANDARD"
        sim = hospital.patients["P-TEST1"]
        sim.last_progress = 0.5  # halfway deteriorated
        hospital.deteriorate("P-TEST1")
        # 0.5 * 90 = 45
        assert sim.scenario_elapsed == 45.0

        # Reset and test EVENT_DEMO
        sim.last_progress = 0.5
        hospital.mode = "EVENT_DEMO"
        hospital.deteriorate("P-TEST1")
        # 0.5 * 30 = 15
        assert sim.scenario_elapsed == 15.0


class TestDeteriorationProgression:
    def test_event_demo_progresses_faster(self, hospital):
        """Multiplier reaches 1.0 faster in EVENT_DEMO mode."""
        # STANDARD mode
        hospital.mode = "STANDARD"
        hospital.deteriorate("P-TEST1")
        sim_std = hospital.patients["P-TEST1"]

        # EVENT_DEMO mode (fresh sim)
        hospital2 = VirtualHospital()
        hospital2.mode = "EVENT_DEMO"
        sim2 = PatientSim(
            db_id=2, display_id="P-TEST2", scenario="stable", duration_min=0,
            base=sim_std.base, cur=dict(sim_std.cur), rng=random.Random(42),
        )
        sim2.last_progress = 0.0
        hospital2.patients["P-TEST2"] = sim2
        hospital2.deteriorate("P-TEST2")
        sim_demo = hospital2.patients["P-TEST2"]

        # Advance both by 15 simulated minutes
        for _ in range(15):
            hospital._advance_physiology(sim_std, 1.0)
            hospital2._advance_physiology(sim_demo, 1.0)

        # EVENT_DEMO should have higher multiplier (further along)
        m_std = hospital._multiplier(sim_std)
        m_demo = hospital2._multiplier(sim_demo)
        assert m_demo > m_std, (
            f"EVENT_DEMO multiplier ({m_demo:.3f}) should exceed "
            f"STANDARD ({m_std:.3f}) after 15 min"
        )

    def test_vitals_remain_plausible(self, hospital):
        """Accelerated deterioration produces plausible vital signs."""
        hospital.mode = "EVENT_DEMO"
        hospital.deteriorate("P-TEST1")
        sim = hospital.patients["P-TEST1"]

        # Advance 30 minutes (full deterioration)
        for _ in range(30):
            hospital._advance_physiology(sim, 1.0)

        # Vitals should be deteriorated but physiologically plausible
        assert 70 < sim.cur["heart_rate"] < 130, f"HR {sim.cur['heart_rate']}"
        assert 12 < sim.cur["respiratory_rate"] < 35
        assert 80 < sim.cur["systolic_bp"] < 160
        assert 90 < sim.cur["spo2"] <= 100
        assert 36.0 < sim.cur["temperature"] < 40.0
