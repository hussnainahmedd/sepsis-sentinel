"""Risk engine calibration tests — the clinical story must hold:
stable stays LOW, moderate plateaus MODERATE, the deterioration
trajectory crosses HIGH and reaches CRITICAL, transients don't alarm.
"""
from datetime import datetime, timedelta

import pytest

from app.ml.risk_model import DemoRiskModel, SklearnModelAdapter
from app.services.features import build_features

T0 = datetime(2026, 10, 2, 6, 0, 0)
MODEL = DemoRiskModel()

STABLE = {"heart_rate": 76, "respiratory_rate": 14, "systolic_bp": 120,
          "diastolic_bp": 78, "spo2": 98, "temperature": 36.8}
START = {"heart_rate": 88, "respiratory_rate": 17, "systolic_bp": 118,
         "diastolic_bp": 76, "spo2": 97, "temperature": 37.2}
END = {"heart_rate": 112, "respiratory_rate": 28, "systolic_bp": 98,
       "diastolic_bp": 61, "spo2": 93, "temperature": 39.1}
MODERATE = {"heart_rate": 100, "respiratory_rate": 22, "systolic_bp": 108,
            "diastolic_bp": 70, "spo2": 95.5, "temperature": 38.0}


def rows_for(fn, hours=3.5, step_min=5):
    rows, t = [], T0
    end = T0 + timedelta(hours=hours)
    while t <= end:
        for mt, val in fn((t - T0).total_seconds() / 60).items():
            rows.append({"timestamp": t, "measurement_type": mt,
                         "value": val, "quality": "VALID"})
        t += timedelta(minutes=step_min)
    return rows


def risk(rows, at_min=None):
    end = max(r["timestamp"] for r in rows)
    at = T0 + timedelta(minutes=at_min) if at_min is not None else end
    return MODEL.predict(build_features(rows, at)).risk_probability * 100


def test_stable_patient_is_low():
    assert risk(rows_for(lambda m: STABLE)) < 10


def test_showcase_start_is_low():
    assert risk(rows_for(lambda m: START)) < 10


def test_deterioration_trajectory_crosses_bands():
    def ramp(m):
        p = min(1.0, m / 210)
        p = p * p * (3 - 2 * p)
        return {k: START[k] + (END[k] - START[k]) * p for k in START}

    rows = rows_for(ramp)
    assert risk(rows, at_min=105) >= 50          # HIGH mid-trajectory
    assert risk(rows) >= 80                       # CRITICAL at endpoint


def test_endpoint_sustained_is_critical():
    assert risk(rows_for(lambda m: END, hours=2)) >= 80


def test_moderate_plateau_is_moderate():
    r = risk(rows_for(lambda m: MODERATE))
    assert 25 <= r < 50


def test_transient_spike_does_not_alarm():
    def spike(m):
        v = dict(STABLE)
        if 60 <= m <= 75:
            v["heart_rate"] = 130
        return v

    assert risk(rows_for(spike, hours=2)) < 25


def test_contributors_are_explainable():
    res = MODEL.predict(build_features(rows_for(lambda m: END, hours=2),
                                       T0 + timedelta(hours=2)))
    assert res.model_version == "DEMO-RISK-v1"
    assert res.contributors, "endpoint physiology must produce contributors"
    shares = [c.contribution for c in res.contributors]
    assert shares == sorted(shares, reverse=True)
    assert sum(shares) <= 1.0
    assert all(0 <= c.contribution <= 1 for c in res.contributors)


def test_untrained_model_adapter_refuses_to_fake_metrics():
    adapter = SklearnModelAdapter("ml/artifacts/none.pkl")
    feats = build_features(rows_for(lambda m: STABLE), T0 + timedelta(hours=3))
    with pytest.raises(NotImplementedError):
        adapter.predict(feats)
