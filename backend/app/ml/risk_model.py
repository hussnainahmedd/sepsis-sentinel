"""Sepsis risk models.

Two modes share one interface so a trained model can replace the demo
engine without touching the rest of the system:

  RiskModel.predict(features) -> RiskResult
      risk_probability  0..1
      contributors      transparent per-vital contributions
      model_version

MODE A (active): DemoRiskModel — a deterministic research-demo engine
scoring normalised physiological deviations + adverse temporal trends.
It is NOT a clinically trained model and is labelled DEMO-RISK-v1
everywhere it surfaces.

MODE B (future): SklearnModelAdapter — loads a trained pipeline artifact
(logistic regression / random forest / XGBoost) from ml/artifacts.
Until a model is actually trained and evaluated, this mode is disabled
and the Research page reports "Evaluation Pending". No performance
numbers are fabricated anywhere in this system.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from app.core.config import MODEL_VERSION
from app.services.features import FeatureSet


def _clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


@dataclass
class Contributor:
    key: str
    label: str
    direction: str          # up / down / stable
    value: float | None
    unit: str
    delta: float | None
    contribution: float     # 0..1 share of total score
    severity: str           # high / moderate / contributing

    def to_dict(self) -> dict:
        return {
            "key": self.key, "label": self.label, "direction": self.direction,
            "value": self.value, "unit": self.unit, "delta": self.delta,
            "contribution": round(self.contribution, 3), "severity": self.severity,
        }


@dataclass
class RiskResult:
    risk_probability: float           # 0..1
    contributors: list[Contributor] = field(default_factory=list)
    model_version: str = MODEL_VERSION
    components: dict = field(default_factory=dict)  # debug breakdown


class RiskModel(ABC):
    version: str = "unknown"

    @abstractmethod
    def predict(self, feats: FeatureSet) -> RiskResult:
        ...


# Component weights (documented in docs/RISK_ENGINE.md). Respiratory rate
# and temperature carry the most weight in early deterioration patterns;
# blood pressure falls later, so it weighs less early but is decisive
# when it moves — the trend terms capture that.
WEIGHTS = {
    "respiratory_rate": 0.24,
    "temperature": 0.22,
    "blood_pressure": 0.20,
    "heart_rate": 0.18,
    "spo2": 0.16,
}

LABELS = {
    "heart_rate": ("Heart Rate", "/min"),
    "respiratory_rate": ("Respiratory Rate", "/min"),
    "blood_pressure": ("Blood Pressure", "mmHg"),
    "spo2": ("Oxygen Saturation", "%"),
    "temperature": ("Temperature", "°C"),
}

# slope (per hour) that counts as a fully adverse trend, per vital
TREND_SCALE = {
    "heart_rate": 6.0, "respiratory_rate": 3.0, "blood_pressure": 6.0,
    "spo2": 1.2, "temperature": 0.35,
}
DIRECTION_EPS = {
    "heart_rate": 0.8, "respiratory_rate": 0.4, "blood_pressure": 0.8,
    "spo2": 0.15, "temperature": 0.05,
}


def _component_scores(feats: FeatureSet) -> dict[str, float]:
    """Normalised 0..1 deviation per scored system. Smooth shoulders so
    risk starts moving before a value is frankly abnormal."""
    hr = feats.vitals["heart_rate"].current
    rr = feats.vitals["respiratory_rate"].current
    sbp = feats.vitals["systolic_bp"].current
    spo2 = feats.vitals["spo2"].current
    temp = feats.vitals["temperature"].current
    mapv = feats.map_current

    scores: dict[str, float] = {}
    scores["heart_rate"] = 0.0 if hr is None else max(
        _clamp((hr - 92) / 44), _clamp((58 - hr) / 26))
    scores["respiratory_rate"] = 0.0 if rr is None else max(
        _clamp((rr - 17) / 18), _clamp((10 - rr) / 8))
    bp_parts = []
    if sbp is not None:
        bp_parts += [_clamp((112 - sbp) / 55), _clamp((sbp - 142) / 60)]
    if mapv is not None:
        bp_parts.append(_clamp((78 - mapv) / 30))
    scores["blood_pressure"] = max(bp_parts) if bp_parts else 0.0
    scores["spo2"] = 0.0 if spo2 is None else _clamp((96.5 - spo2) / 8.5)
    scores["temperature"] = 0.0 if temp is None else max(
        _clamp((temp - 37.1) / 2.2), _clamp((35.9 - temp) / 1.6))
    return scores


def _adverse_trend(feats: FeatureSet) -> dict[str, float]:
    """0..1 per system: is the trajectory moving the wrong way, and how fast?"""
    def slope(key: str):
        return feats.vitals[key].slope_per_hour

    hr_s, rr_s = slope("heart_rate"), slope("respiratory_rate")
    sbp_s, spo2_s = slope("systolic_bp"), slope("spo2")
    temp_s = slope("temperature")
    return {
        "heart_rate": 0.0 if hr_s is None else _clamp(hr_s / TREND_SCALE["heart_rate"]),
        "respiratory_rate": 0.0 if rr_s is None else _clamp(rr_s / TREND_SCALE["respiratory_rate"]),
        "blood_pressure": 0.0 if sbp_s is None else _clamp(-sbp_s / TREND_SCALE["blood_pressure"]),
        "spo2": 0.0 if spo2_s is None else _clamp(-spo2_s / TREND_SCALE["spo2"]),
        "temperature": 0.0 if temp_s is None else _clamp(temp_s / TREND_SCALE["temperature"]),
    }


class DemoRiskModel(RiskModel):
    """DEMO RISK ENGINE — deterministic, transparent, not clinically trained."""

    version = MODEL_VERSION

    def predict(self, feats: FeatureSet) -> RiskResult:
        comps = _component_scores(feats)
        trends = _adverse_trend(feats)

        base = sum(WEIGHTS[k] * comps[k] for k in WEIGHTS)
        trend_component = sum(WEIGHTS[k] * trends[k] for k in WEIGHTS)
        trend_bonus = 0.20 * trend_component

        involved = sum(1 for v in comps.values() if v >= 0.15)
        multi_bonus = min(0.20, 0.07 * max(0, involved - 2))
        sustained_bonus = 0.08 * min(1.0, feats.minutes_multi_abnormal / 90.0)

        total = _clamp(base + trend_bonus + multi_bonus + sustained_bonus, 0, 0.995)

        contributors: list[Contributor] = []
        for key in WEIGHTS:
            if comps[key] <= 0.02 and trends[key] <= 0.05:
                continue
            share = (WEIGHTS[key] * comps[key]) / total if total > 0 else 0.0
            severity = "high" if share >= 0.15 else "moderate" if share >= 0.08 else "contributing"
            vf = feats.vitals["systolic_bp" if key == "blood_pressure" else key]
            slope = vf.slope_per_hour or 0.0
            if abs(slope) < DIRECTION_EPS[key]:
                direction = "stable"
            else:
                direction = "up" if slope > 0 else "down"
            label, unit = LABELS[key]
            contributors.append(Contributor(
                key=key, label=label, direction=direction,
                value=vf.current, unit=unit, delta=vf.delta_30m,
                contribution=share, severity=severity,
            ))
        contributors.sort(key=lambda c: c.contribution, reverse=True)

        return RiskResult(
            risk_probability=total,
            contributors=contributors,
            model_version=self.version,
            components={
                "base": round(base, 4), "trend_bonus": round(trend_bonus, 4),
                "multi_system_bonus": round(multi_bonus, 4),
                "sustained_bonus": round(sustained_bonus, 4),
                "component_scores": {k: round(v, 3) for k, v in comps.items()},
            },
        )


class SklearnModelAdapter(RiskModel):
    """MODE B placeholder: wrap a trained sklearn pipeline from ml/artifacts.

    Intentionally not wired to any artifact yet — no model has been
    trained or evaluated, so the system must not pretend otherwise.
    """

    version = "ML-MODEL (not trained)"

    def __init__(self, artifact_path: str):
        self.artifact_path = artifact_path

    def predict(self, feats: FeatureSet) -> RiskResult:  # pragma: no cover
        raise NotImplementedError(
            "No trained model artifact is available. The system runs the "
            "transparent DEMO RISK ENGINE until a model is trained and "
            "evaluated through the ml/ research pipeline."
        )


def get_risk_model() -> RiskModel:
    """Factory — swap point for a future trained model."""
    return DemoRiskModel()
