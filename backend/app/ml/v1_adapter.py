"""Frozen V1 model adapter — SEPSIS-SENTINEL-V1.

STAGE 1 — parallel / inactive integration.
DEMO-RISK-v1 (``app/ml/risk_model.py::DemoRiskModel``) remains the live
model; nothing in this module is called by the clinical loop, the alert
engine, or the frontend.

Loads the frozen Experiment 6 XGBoost V1 (PhysioNet Computing in
Cardiology Challenge 2019, target SepsisLabel) plus its frozen Platt
calibrator ONCE per process. ``predict`` returns ``raw_score`` and
``calibrated_probability`` as conceptually separate values — they are
NEVER conflated, and the raw score is NEVER presented as a probability.

Research prototype only. Not for clinical use.
"""
from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

MODEL_VERSION_V1 = "SEPSIS-SENTINEL-V1"

# Resolved relative to the repository structure — never a developer's
# absolute path.
ARTIFACTS_DIR = (
    Path(__file__).resolve().parent / "artifacts" / "sepsis_sentinel_v1"
)

REQUIRED_FILES = [
    "feature_columns.json",
    "manifest.json",
    "model_config.json",
    "platt_calibrator.joblib",
    "test_results.json",
    "xgboost_model.json",
]


class V1AdapterError(RuntimeError):
    """Fail-fast error for any V1 artifact/initialization problem."""


@dataclass(frozen=True)
class V1Prediction:
    """raw_score and calibrated_probability are separate concepts.

    raw_score: frozen XGBoost output (binary:logistic predict() scale).
    calibrated_probability: frozen Platt calibrator output — the only
    value that may ever be interpreted as a probability.
    """

    raw_score: float
    calibrated_probability: float
    model_version: str = MODEL_VERSION_V1


class SepsisSentinelV1:
    """Loads the frozen V1 artifacts once; runs CPU inference."""

    def __init__(self, artifacts_dir: Path = ARTIFACTS_DIR) -> None:
        self.artifacts_dir = Path(artifacts_dir)
        self._load_and_validate()

    # -- loading ---------------------------------------------------------
    def _load_and_validate(self) -> None:
        missing = [
            name for name in REQUIRED_FILES
            if not (self.artifacts_dir / name).is_file()
        ]
        if missing:
            raise V1AdapterError(
                f"missing V1 artifact(s) in {self.artifacts_dir}: {missing}"
            )

        try:
            self.feature_columns: list[str] = json.loads(
                (self.artifacts_dir / "feature_columns.json").read_text()
            )
            self.model_config: dict = json.loads(
                (self.artifacts_dir / "model_config.json").read_text()
            )
            self.manifest: dict = json.loads(
                (self.artifacts_dir / "manifest.json").read_text()
            )
        except (json.JSONDecodeError, OSError, UnicodeDecodeError) as exc:
            raise V1AdapterError(f"corrupt V1 JSON artifact: {exc}") from exc

        if (
            not isinstance(self.feature_columns, list)
            or len(self.feature_columns) != 172
            or len(set(self.feature_columns)) != 172
        ):
            raise V1AdapterError(
                "feature_columns.json must contain exactly 172 unique predictors"
            )
        if self.model_config.get("n_features") != 172:
            raise V1AdapterError(
                "model_config n_features != 172 "
                f"({self.model_config.get('n_features')})"
            )

        try:
            import xgboost as xgb
        except ImportError as exc:
            raise V1AdapterError(
                "xgboost is required for V1 inference"
            ) from exc

        self._booster = xgb.Booster()
        try:
            self._booster.load_model(str(self.artifacts_dir / "xgboost_model.json"))
        except Exception as exc:
            raise V1AdapterError(f"failed to load xgboost_model.json: {exc}") from exc

        # The frozen model stores its own feature names — require an exact
        # match with the authoritative manifest (names AND order).
        booster_names = self._booster.feature_names
        if booster_names is None:
            raise V1AdapterError(
                "frozen model carries no feature names; cannot verify the "
                "model input contract"
            )
        if list(booster_names) != self.feature_columns:
            raise V1AdapterError(
                "frozen model feature names do not match feature_columns.json "
                "(names/order mismatch)"
            )

        try:
            import joblib
        except ImportError as exc:
            raise V1AdapterError(
                "joblib is required to load the Platt calibrator"
            ) from exc
        try:
            self._calibrator = joblib.load(
                self.artifacts_dir / "platt_calibrator.joblib"
            )
        except Exception as exc:
            raise V1AdapterError(
                f"failed to load platt_calibrator.joblib: {exc}"
            ) from exc
        if not hasattr(self._calibrator, "predict_proba"):
            raise V1AdapterError(
                "Platt calibrator does not expose predict_proba"
            )

        # Frozen policy constants — informational only in Stage 1.
        # The 2-hour persistence policy is NOT integrated yet.
        self.raw_alert_threshold = float(self.model_config["raw_alert_threshold"])
        self.persistence_hours = int(self.model_config["persistence_hours"])

    # -- inference --------------------------------------------------------
    def predict(self, feature_vector: Mapping[str, float]) -> V1Prediction:
        """Run one 172-feature vector through the frozen model (CPU).

        ``feature_vector`` must contain all 172 manifest predictors;
        ``None`` values become NaN (XGBoost handles missing natively).
        """
        absent = [c for c in self.feature_columns if c not in feature_vector]
        if absent:
            raise V1AdapterError(
                f"feature vector missing {len(absent)} predictor(s): "
                f"{absent[:5]}{'...' if len(absent) > 5 else ''}"
            )
        import numpy as np
        import xgboost as xgb

        row = [
            float("nan") if feature_vector[c] is None else float(feature_vector[c])
            for c in self.feature_columns
        ]
        dmatrix = xgb.DMatrix(
            np.asarray([row], dtype=np.float64),
            missing=np.nan,
            feature_names=list(self.feature_columns),
        )
        # NOTE (Stage-2 confirmation): the frozen model's objective is
        # binary:logistic, so predict() returns the probability-scale
        # score. This matches the training pipeline's "raw XGBoost score"
        # (threshold 0.60, p000009 fixture raw 0.420193) and the Platt
        # calibrator's expected input scale (0.60 -> 0.03232222016740531).
        raw = float(self._booster.predict(dmatrix)[0])
        calibrated = float(
            self._calibrator.predict_proba([[raw]])[0, 1]
        )
        return V1Prediction(raw_score=raw, calibrated_probability=calibrated)


_lock = threading.Lock()
_instance: SepsisSentinelV1 | None = None


def get_v1_adapter() -> SepsisSentinelV1:
    """Process-wide singleton — the frozen model loads exactly once."""
    global _instance
    if _instance is None:
        with _lock:
            if _instance is None:
                _instance = SepsisSentinelV1()
    return _instance


def v1_adapter_loaded() -> bool:
    """True once the singleton has been initialized (tests/diagnostics)."""
    return _instance is not None
