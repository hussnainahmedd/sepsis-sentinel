"""Stage-1 tests for the frozen V1 (PhysioNet Challenge 2019) integration.

Covers: artifact loading, the exact 172-feature manifest, missingness,
forward-fill causality, ICULOS-based measurement age, hourly deltas,
rolling windows (pandas semantics), early-history NaN behavior, manifest
ordering, the calibration invariant, and a CPU inference smoke test.

Test L (p000009 regression fixture) is intentionally NOT included: the
patient fixture data is present neither in this repository nor in the
frozen package, and the Stage-1 contract forbids fabricating it.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import pandas as pd
import pytest

from app.ml import v1_adapter as va
from app.services import v1_features as vf

ART_DIR = va.ARTIFACTS_DIR


def _feature_columns() -> list[str]:
    return json.loads((ART_DIR / "feature_columns.json").read_text())


def _rows(schedule: dict[str, list], start_hour: int = 0) -> list[dict]:
    """Build hourly rows from {challenge_name: [values per hour]}."""
    n = max(len(v) for v in schedule.values())
    rows = []
    for h in range(start_hour, start_hour + n):
        row: dict = {"iculos": float(h)}
        for var, vals in schedule.items():
            i = h - start_hour
            if i < len(vals) and vals[i] is not None:
                row[var] = float(vals[i])
        rows.append(row)
    return rows


def _ctx(iculos: float, **kw) -> dict:
    ctx = {"iculos": float(iculos)}
    ctx.update(kw)
    return ctx


def _isclose(a: float, b: float, tol: float = 1e-9) -> bool:
    if math.isnan(a) and math.isnan(b):
        return True
    if math.isnan(a) or math.isnan(b):
        return False
    return math.isclose(a, b, rel_tol=tol, abs_tol=tol)


# ---------------------------------------------------------------------------
# A. Artifact loading
# ---------------------------------------------------------------------------
class TestArtifactLoading:
    def test_all_required_files_exist(self):
        for name in va.REQUIRED_FILES:
            assert (ART_DIR / name).is_file(), f"missing {name}"

    def test_model_loads_on_cpu(self):
        adapter = va.SepsisSentinelV1()
        assert adapter._booster is not None

    def test_calibrator_loads(self):
        adapter = va.SepsisSentinelV1()
        assert hasattr(adapter._calibrator, "predict_proba")

    def test_manifest_and_config_lengths(self):
        adapter = va.SepsisSentinelV1()
        assert len(adapter.feature_columns) == 172
        assert adapter.model_config["n_features"] == 172

    def test_singleton_loads_once(self):
        assert va.get_v1_adapter() is va.get_v1_adapter()
        assert va.v1_adapter_loaded()


# ---------------------------------------------------------------------------
# B. Exact feature manifest
# ---------------------------------------------------------------------------
class TestFeatureManifest:
    EXPECTED_RAW_40 = [
        "HR", "O2Sat", "Temp", "SBP", "MAP", "DBP", "Resp", "EtCO2",
        "BaseExcess", "HCO3", "FiO2", "pH", "PaCO2", "SaO2", "AST", "BUN",
        "Alkalinephos", "Calcium", "Chloride", "Creatinine",
        "Bilirubin_direct", "Glucose", "Lactate", "Magnesium", "Phosphate",
        "Potassium", "Bilirubin_total", "TroponinI", "Hct", "Hgb", "PTT",
        "WBC", "Fibrinogen", "Platelets", "Age", "Gender", "Unit1", "Unit2",
        "HospAdmTime", "ICULOS",
    ]

    def test_exactly_172_unique_in_order(self):
        fc = _feature_columns()
        assert len(fc) == 172
        assert len(set(fc)) == 172
        assert fc[:40] == self.EXPECTED_RAW_40
        expected_eng = [
            f"{v}_{s}"
            for v in vf.TEMPORAL_VARS
            for s in vf.TEMPORAL_SUFFIXES
        ]
        assert fc[40:] == expected_eng

    def test_validate_manifest_rejects_bad_input(self):
        fc = _feature_columns()
        with pytest.raises(vf.V1FeatureError):
            vf.validate_manifest(fc[:171])
        with pytest.raises(vf.V1FeatureError):
            vf.validate_manifest(fc + [fc[0]])


# ---------------------------------------------------------------------------
# C. Missingness
# ---------------------------------------------------------------------------
class TestMissingness:
    def test_missing_flag_and_no_invented_value(self):
        fc = _feature_columns()
        vec = vf.build_v1_feature_vector(
            _rows({"HR": [80.0, None]}), _ctx(1), fc
        )
        assert vec["HR_missing"] == 1.0
        assert vec["HR_last"] == 80.0  # forward-filled, not invented
        assert vec["HR_age"] == 1.0

    def test_measured_flag(self):
        fc = _feature_columns()
        vec = vf.build_v1_feature_vector(_rows({"HR": [80.0]}), _ctx(0), fc)
        assert vec["HR_missing"] == 0.0
        assert vec["HR_last"] == 80.0

    def test_never_measured_stays_nan(self):
        fc = _feature_columns()
        vec = vf.build_v1_feature_vector(_rows({"HR": [80.0]}), _ctx(0), fc)
        assert vec["Temp_missing"] == 1.0
        assert math.isnan(vec["Temp_last"])
        assert math.isnan(vec["Temp_age"])


# ---------------------------------------------------------------------------
# D. Forward-fill causality (no future leakage)
# ---------------------------------------------------------------------------
class TestCausality:
    def test_future_rows_do_not_leak(self):
        fc = _feature_columns()
        rows = _rows({"HR": [80.0, None, None, 90.0, None, 200.0]})
        vec = vf.build_v1_feature_vector(rows, _ctx(4), fc)
        assert vec["HR_last"] == 90.0
        assert vec["HR_prev_1h"] == 90.0
        assert vec["HR_missing"] == 1.0

    def test_ffill_uses_past_only(self):
        fc = _feature_columns()
        vec = vf.build_v1_feature_vector(
            _rows({"HR": [70.0, None, 74.0]}), _ctx(1), fc
        )
        # At hour 1 only hours 0..1 may contribute: filled = [70, 70].
        assert vec["HR_last"] == 70.0
        assert vec["HR_prev_1h"] == 70.0
        assert vec["HR_delta_1h"] == 0.0


# ---------------------------------------------------------------------------
# E. Measurement age (ICULOS-based)
# ---------------------------------------------------------------------------
class TestMeasurementAge:
    def test_age_contract_example(self):
        fc = _feature_columns()
        rows = _rows({"HR": [None, None, 90.0, None, None]})
        assert vf.build_v1_feature_vector(rows, _ctx(2), fc)["HR_age"] == 0.0
        assert vf.build_v1_feature_vector(rows, _ctx(3), fc)["HR_age"] == 1.0
        assert vf.build_v1_feature_vector(rows, _ctx(4), fc)["HR_age"] == 2.0

    def test_age_nan_when_never_measured(self):
        fc = _feature_columns()
        vec = vf.build_v1_feature_vector(_rows({"HR": [80.0]}), _ctx(0), fc)
        assert math.isnan(vec["Temp_age"])


# ---------------------------------------------------------------------------
# F. Temporal deltas
# ---------------------------------------------------------------------------
class TestDeltas:
    def test_exact_hourly_deltas(self):
        fc = _feature_columns()
        vec = vf.build_v1_feature_vector(
            _rows({"HR": [70.0, 72.0, 74.0, 76.0]}), _ctx(3), fc
        )
        assert vec["HR_prev_1h"] == 74.0
        assert _isclose(vec["HR_delta_1h"], 2.0)
        assert _isclose(vec["HR_delta_3h"], 6.0)
        assert math.isnan(vec["HR_delta_6h"])  # insufficient history

    def test_deltas_use_ffilled_values(self):
        fc = _feature_columns()
        vec = vf.build_v1_feature_vector(
            _rows({"HR": [70.0, None, 74.0]}), _ctx(2), fc
        )
        # filled = [70, 70, 74]; only 3 hourly rows exist, so shift(3)
        # is entirely NaN -> delta_3h is NaN (no invented history).
        assert _isclose(vec["HR_delta_1h"], 4.0)
        assert math.isnan(vec["HR_delta_3h"])


# ---------------------------------------------------------------------------
# G. Rolling windows (pandas semantics)
# ---------------------------------------------------------------------------
class TestRollingWindows:
    def test_rolling_matches_pandas(self):
        fc = _feature_columns()
        vals = [70.0, 72.0, 74.0, 76.0, 78.0, 80.0]
        vec = vf.build_v1_feature_vector(_rows({"HR": vals}), _ctx(5), fc)
        s = pd.Series(vals)
        assert _isclose(vec["HR_mean_3h"], s.rolling(3, min_periods=1).mean().iloc[-1])
        assert _isclose(vec["HR_mean_6h"], s.rolling(6, min_periods=1).mean().iloc[-1])
        assert _isclose(vec["HR_min_6h"], s.rolling(6, min_periods=1).min().iloc[-1])
        assert _isclose(vec["HR_max_6h"], s.rolling(6, min_periods=1).max().iloc[-1])
        assert _isclose(
            vec["HR_std_6h"], s.rolling(6, min_periods=2).std(ddof=1).iloc[-1]
        )
        # spot values
        assert _isclose(vec["HR_mean_3h"], 78.0)
        assert _isclose(vec["HR_mean_6h"], 75.0)
        assert _isclose(vec["HR_std_6h"], math.sqrt(14.0))


# ---------------------------------------------------------------------------
# H. Early patient history
# ---------------------------------------------------------------------------
class TestEarlyHistory:
    def test_first_hour_nans(self):
        fc = _feature_columns()
        vec = vf.build_v1_feature_vector(_rows({"HR": [70.0]}), _ctx(0), fc)
        assert vec["HR_missing"] == 0.0
        assert vec["HR_last"] == 70.0
        assert vec["HR_age"] == 0.0
        assert math.isnan(vec["HR_prev_1h"])
        assert math.isnan(vec["HR_delta_1h"])
        assert math.isnan(vec["HR_delta_6h"])
        assert _isclose(vec["HR_mean_3h"], 70.0)
        assert _isclose(vec["HR_mean_6h"], 70.0)
        assert math.isnan(vec["HR_std_6h"])  # min_periods=2, one value


# ---------------------------------------------------------------------------
# I. Feature ordering
# ---------------------------------------------------------------------------
class TestFeatureOrdering:
    def test_scrambled_input_still_follows_manifest(self):
        fc = _feature_columns()
        rows = _rows({"HR": [70.0, 72.0], "Temp": [37.0, 37.2], "WBC": [7.0, None]})
        vec = vf.build_v1_feature_vector(rows, _ctx(1, Age=64.5, Gender=1), fc)

        scrambled_rows = [
            {k: r[k] for k in reversed(list(r.keys()))} for r in reversed(rows)
        ]
        vec2 = vf.build_v1_feature_vector(
            scrambled_rows, _ctx(1, Gender=1, Age=64.5), fc
        )

        assert list(vec.keys()) == fc
        assert list(vec2.keys()) == fc
        for k in fc:
            assert _isclose(vec[k], vec2[k]), f"mismatch on {k}"

    def test_context_overrides_and_nan_defaults(self):
        fc = _feature_columns()
        vec = vf.build_v1_feature_vector(
            _rows({"HR": [70.0]}), _ctx(0, Age=64.5, Gender=1), fc
        )
        assert vec["Age"] == 64.5
        assert vec["Gender"] == 1
        assert math.isnan(vec["HospAdmTime"])  # not invented
        assert math.isnan(vec["Unit1"])        # unresolved by design
        assert math.isnan(vec["Unit2"])
        assert vec["ICULOS"] == 0.0


# ---------------------------------------------------------------------------
# J. Calibration invariant
# ---------------------------------------------------------------------------
class TestCalibrationInvariant:
    def test_raw_060_maps_to_expected_probability(self):
        adapter = va.SepsisSentinelV1()
        calibrated = float(adapter._calibrator.predict_proba([[0.60]])[0, 1])
        assert _isclose(calibrated, 0.03232222016740531, tol=1e-9)


# ---------------------------------------------------------------------------
# K. CPU inference smoke test
# ---------------------------------------------------------------------------
class TestInferenceSmoke:
    def test_end_to_end_vector_through_frozen_model(self):
        fc = _feature_columns()
        rows = _rows(
            {
                "HR": [88.0, 92.0, 96.0, 101.0, 105.0, 108.0],
                "O2Sat": [97.0, 96.0, 96.0, 95.0, 94.0, 93.0],
                "Temp": [37.2, 37.5, 37.8, 38.1, 38.4, 38.6],
                "SBP": [118.0, 115.0, 112.0, 108.0, 104.0, 100.0],
                "MAP": [88.0, 86.0, 84.0, 81.0, 78.0, 75.0],
                "DBP": [76.0, 74.0, 72.0, 70.0, 68.0, 66.0],
                "Resp": [17.0, 19.0, 21.0, 23.0, 25.0, 27.0],
                "Lactate": [None, None, 1.2, None, None, 2.1],
                "WBC": [None, 7.5, None, None, 9.8, None],
                "Creatinine": [None, None, None, 1.0, None, None],
                "Platelets": [None, 240.0, None, None, None, 190.0],
            }
        )
        vec = vf.build_v1_feature_vector(
            rows,
            _ctx(5, Age=64.5, Gender=1, HospAdmTime=0.0),
            fc,
        )
        adapter = va.get_v1_adapter()
        pred = adapter.predict(vec)
        assert pred.model_version == "SEPSIS-SENTINEL-V1"
        assert math.isfinite(pred.raw_score)
        assert math.isfinite(pred.calibrated_probability)
        assert 0.0 <= pred.raw_score <= 1.0
        assert 0.0 <= pred.calibrated_probability <= 1.0
        # raw score and calibrated probability are never conflated
        assert pred.raw_score != pred.calibrated_probability

    def test_predict_rejects_incomplete_vector(self):
        adapter = va.SepsisSentinelV1()
        with pytest.raises(va.V1AdapterError):
            adapter.predict({"HR": 80.0})
