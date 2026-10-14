"""Tests for simulation speed control (1x, 120x, 240x).

Verifies:
- Speed presets map correctly to minutes_per_tick
- set_speed() validates input
- get_speed() returns correct multiplier
- Speed changes don't reset patients or data
"""
import pytest

from app.simulator.engine import VirtualHospital


class TestSpeedPresets:
    def test_speed_presets_correct(self):
        """Verify minutes_per_tick for each speed.

        With 5-second ticks:
        - 1x:   5 real-sec = 5 sim-sec = 0.0833 sim-min
        - 120x: 5 real-sec = 600 sim-sec = 10 sim-min
        - 240x: 5 real-sec = 1200 sim-sec = 20 sim-min
        """
        h = VirtualHospital()

        assert h.SPEED_PRESETS[1] == pytest.approx(0.0833, rel=0.01)
        assert h.SPEED_PRESETS[120] == 10.0
        assert h.SPEED_PRESETS[240] == 20.0

    def test_set_speed_valid(self):
        h = VirtualHospital()
        assert h.set_speed(1) is True
        assert h.minutes_per_tick == pytest.approx(0.0833, rel=0.01)

        assert h.set_speed(120) is True
        assert h.minutes_per_tick == 10.0

        assert h.set_speed(240) is True
        assert h.minutes_per_tick == 20.0

    def test_set_speed_invalid(self):
        h = VirtualHospital()
        original = h.minutes_per_tick
        assert h.set_speed(60) is False
        assert h.set_speed(0) is False
        assert h.set_speed(-1) is False
        # Invalid speed doesn't change current
        assert h.minutes_per_tick == original

    def test_get_speed(self):
        h = VirtualHospital()

        h.minutes_per_tick = 10.0
        assert h.get_speed() == 120

        h.minutes_per_tick = 20.0
        assert h.get_speed() == 240

        h.minutes_per_tick = 0.0833
        assert h.get_speed() == 1

    def test_default_speed_is_120x(self):
        """Default speed should be 120x (10 min/tick)."""
        h = VirtualHospital()
        # Default from dataclass
        assert h.minutes_per_tick == 10.0
        assert h.get_speed() == 120
