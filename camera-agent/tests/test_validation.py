"""Plausibility + consistency: the second line of defence."""
from camera_agent import validation


def test_range_edges():
    assert validation.check_value("heart_rate", 20) is None
    assert validation.check_value("heart_rate", 250) is None
    assert validation.check_value("heart_rate", 19) is not None
    assert validation.check_value("heart_rate", 251) is not None
    assert validation.check_value("spo2", 100) is None
    assert validation.check_value("spo2", 101) is not None
    assert validation.check_value("temperature", 43.0) is None
    assert validation.check_value("temperature", 43.1) is not None


def test_sbp_must_exceed_dbp():
    issues = validation.check_consistency(
        {"systolic_bp": 80, "diastolic_bp": 95})
    assert "systolic_bp" in issues


def test_map_consistent_with_bp():
    issues = validation.check_consistency(
        {"systolic_bp": 118, "diastolic_bp": 76,
         "mean_arterial_pressure": 90})
    assert issues == {}


def test_map_inconsistent_flagged():
    # BP-derived MAP is 90; a read of 99 is 9 away (> 8 tolerance).
    issues = validation.check_consistency(
        {"systolic_bp": 118, "diastolic_bp": 76,
         "mean_arterial_pressure": 99})
    assert "mean_arterial_pressure" in issues


def test_consistent_full_set_passes():
    issues = validation.check_consistency({
        "heart_rate": 110, "spo2": 93, "systolic_bp": 99,
        "diastolic_bp": 61, "respiratory_rate": 27,
        "temperature": 39.1, "mean_arterial_pressure": 74})
    assert issues == {}
