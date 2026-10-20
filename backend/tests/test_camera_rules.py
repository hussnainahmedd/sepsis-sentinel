"""Camera rule engine — the Stage 3 scenario matrix at rules level.

Scenarios: normal (no alert), NEWS2 urgent/emergency, single red
parameter, suspected infection + deterioration (sepsis wording),
severe cardiovascular abnormality (cardiac wording), trend early
warning, multi-trend upgrade, and the missing-data guard (missing
is never scored as normal).
"""
from datetime import datetime, timedelta

from app.services.camera_rules import (CARDIAC_TITLE, SEPSIS_TITLE,
                                       evaluate_camera_rules,
                                       qsofa_partial)

NOW = datetime(2026, 10, 20, 12, 0, 0)
NORMAL = {"heart_rate": 88, "spo2": 97, "systolic_bp": 118,
          "diastolic_bp": 76, "respiratory_rate": 17, "temperature": 37.2,
          "mean_arterial_pressure": 90}
SEVERE = {"heart_rate": 132, "spo2": 90, "systolic_bp": 95,
          "diastolic_bp": 58, "respiratory_rate": 28, "temperature": 39.3,
          "mean_arterial_pressure": 70}


def kinds(candidates):
    return {c.kind: c for c in candidates}


def test_normal_vitals_no_alert():
    assert evaluate_camera_rules(NORMAL, [], NOW) == []


def test_news2_urgent_band():
    # HR 105 (1) + RR 23 (2) + SpO2 94 (1) + SBP 105 (1) + T 38.5 (1) = 6
    vitals = {"heart_rate": 105, "respiratory_rate": 23, "spo2": 94,
              "systolic_bp": 105, "temperature": 38.5}
    found = kinds(evaluate_camera_rules(vitals, [], NOW))
    assert found["news2"].level == 2
    assert found["news2"].news2.total == 6


def test_news2_emergency_band():
    found = kinds(evaluate_camera_rules(SEVERE, [], NOW))
    assert found["news2"].level == 3
    assert found["news2"].news2.total >= 7


def test_single_red_parameter_urgent():
    vitals = dict(NORMAL, heart_rate=135)   # HR scores 3, total 3
    found = kinds(evaluate_camera_rules(vitals, [], NOW))
    assert found["news2"].level == 2
    assert "SINGLE PARAMETER" in found["news2"].title


def test_sepsis_wording_requires_infection_plus_deterioration():
    found = kinds(evaluate_camera_rules(SEVERE, [], NOW,
                                        suspected_infection=True))
    assert found["sepsis"].title == SEPSIS_TITLE
    assert found["sepsis"].level == 3
    # Same vitals, no suspected infection -> no sepsis banner.
    found2 = kinds(evaluate_camera_rules(SEVERE, [], NOW,
                                         suspected_infection=False))
    assert "sepsis" not in found2


def test_cardiac_emergency_wording_and_no_mi_claim():
    vitals = dict(NORMAL, heart_rate=165)
    found = kinds(evaluate_camera_rules(vitals, [], NOW))
    assert found["cardiac"].title == CARDIAC_TITLE
    assert found["cardiac"].level == 3
    assert "cannot confirm or exclude" in found["cardiac"].recommendation


def test_cardiac_severe_hypotension_and_desaturation():
    vitals = dict(NORMAL, systolic_bp=75, spo2=86)
    found = kinds(evaluate_camera_rules(vitals, [], NOW))
    assert found["cardiac"].level == 3


def _history(base: dict, minutes_ago: float = 15.0):
    return [(NOW - timedelta(minutes=minutes_ago), dict(base))]


def test_trend_early_warning_hr_rise():
    current = dict(NORMAL, heart_rate=110)   # +22 over 15 min
    found = kinds(evaluate_camera_rules(current, _history(NORMAL), NOW))
    assert found["trend"].level == 1
    trigger = found["trend"].triggers[0]
    assert trigger.field == "heart_rate"
    assert trigger.previous == 88 and trigger.current == 110


def test_trend_multi_parameter_upgrade():
    current = {"heart_rate": 112, "respiratory_rate": 24, "spo2": 93,
               "systolic_bp": 96, "temperature": 38.0}
    base = {"heart_rate": 88, "respiratory_rate": 17, "spo2": 97,
            "systolic_bp": 118, "temperature": 37.2}
    found = kinds(evaluate_camera_rules(current, _history(base), NOW))
    assert found["trend"].level == 2   # HR+24, RR+7, SpO2-4, SBP-22


def test_small_drift_is_not_a_trend():
    current = dict(NORMAL, heart_rate=95, spo2=96)
    assert evaluate_camera_rules(current, _history(NORMAL), NOW) == []


def test_missing_data_never_scored_as_normal():
    # Only two parameters present: NEWS2 escalation must not fire,
    # and no candidate may claim the patient is fine.
    assert evaluate_camera_rules({"heart_rate": 88, "spo2": 97},
                                 [], NOW) == []
    assert evaluate_camera_rules({}, [], NOW) == []


def test_qsofa_partial_is_context_only():
    q = qsofa_partial(SEVERE)
    assert q["met"] == 2 and q["measurable"] == 2
    assert "never a sole screening method" in q["note"]
