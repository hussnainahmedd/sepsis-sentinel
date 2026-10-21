"""NEWS2 scoring — verified band-by-band against the official
Royal College of Physicians NEWS2 chart (adult, SpO2 Scale 1).

Every boundary value on both sides of every band edge is asserted,
including the ones called out for Stage 3: SBP 90/91, SpO2 91/92,
HR 130/131, and temperature >=39.1 scoring 2 (not 3).
"""
import pytest

from app.services.news2 import score_news2


def score(param: str, value: float) -> int:
    return score_news2({param: value}).per_parameter[param]


@pytest.mark.parametrize("value,expected", [
    (40, 3), (41, 1), (50, 1), (51, 0), (90, 0), (91, 1),
    (110, 1), (111, 2), (130, 2), (131, 3), (180, 3),
])
def test_heart_rate_bands(value, expected):
    assert score("heart_rate", value) == expected


@pytest.mark.parametrize("value,expected", [
    (8, 3), (9, 1), (11, 1), (12, 0), (20, 0), (21, 2),
    (24, 2), (25, 3), (40, 3),
])
def test_respiratory_rate_bands(value, expected):
    assert score("respiratory_rate", value) == expected


@pytest.mark.parametrize("value,expected", [
    (88, 3), (91, 3), (92, 2), (93, 2), (94, 1), (95, 1), (96, 0),
    (100, 0),
])
def test_spo2_scale1_bands(value, expected):
    assert score("spo2", value) == expected


@pytest.mark.parametrize("value,expected", [
    (85, 3), (90, 3), (91, 2), (100, 2), (101, 1), (110, 1),
    (111, 0), (219, 0), (220, 3),
])
def test_systolic_bp_bands(value, expected):
    assert score("systolic_bp", value) == expected


@pytest.mark.parametrize("value,expected", [
    (34.5, 3), (35.0, 3), (35.1, 1), (36.0, 1), (36.1, 0),
    (38.0, 0), (38.1, 1), (39.0, 1), (39.1, 2), (40.5, 2),
])
def test_temperature_bands(value, expected):
    # >=39.1 scores 2 — NEWS2 has no 3-point temperature band above.
    assert score("temperature", value) == expected


def test_partial_score_is_labeled_and_names_missing():
    result = score_news2({"heart_rate": 110, "spo2": 93,
                          "respiratory_rate": 27, "systolic_bp": 99,
                          "temperature": 39.1})
    # HR 110->1, SpO2 93->2, RR 27->3, SBP 99->2, Temp 39.1->2
    assert result.total == 1 + 2 + 3 + 2 + 2
    assert result.complete is False
    assert set(result.missing) == {"supplemental_oxygen", "consciousness"}
    assert result.to_dict()["basis"].startswith("partial")


def test_complete_score_with_oxygen_and_consciousness():
    result = score_news2(
        {"heart_rate": 70, "spo2": 98, "respiratory_rate": 14,
         "systolic_bp": 120, "temperature": 36.8},
        supplemental_oxygen=True, consciousness="V")
    assert result.per_parameter["supplemental_oxygen"] == 2
    assert result.per_parameter["consciousness"] == 3
    assert result.complete is True
    assert result.total == 5


def test_alert_consciousness_scores_zero():
    result = score_news2({}, consciousness="A")
    assert result.per_parameter["consciousness"] == 0


def test_single_red_flag():
    result = score_news2({"heart_rate": 135, "spo2": 98,
                          "respiratory_rate": 14, "systolic_bp": 120,
                          "temperature": 36.8})
    assert result.red_single is True
    assert result.max_single == 3
    assert result.total == 3


def test_no_parameters_no_fake_score():
    result = score_news2({})
    assert result.total == 0
    assert result.complete is False
    assert len(result.missing) == 7
