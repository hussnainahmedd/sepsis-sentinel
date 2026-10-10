"""Frozen V1 (PhysioNet Challenge 2019) feature builder.

STAGE 1 — parallel / inactive integration.
DEMO-RISK-v1 (``app/services/features.py``) remains the live model; nothing
in this module is called by the clinical loop.

Semantics reproduced EXACTLY from the original training pipeline:

* Training data contained ONE ROW PER CLINICAL ICU HOUR. The V1 builder
  therefore works on an hourly grid. Simulator ticks (2 clinical
  minutes) are NOT training rows — callers must supply hourly rows
  (see :func:`bucketize_hourly`).
* Missing values are meaningful. NaN is preserved everywhere; there is
  NO generic imputation step (XGBoost handled NaN natively in training).
  Do NOT replace missing measurements with 0, averages, "normal" values,
  random values, or invented simulator values.
* ``X_last`` uses forward-fill over past/current information only —
  absolutely no future leakage.
* ``X_age`` uses ICULOS (not dataframe row counts): 0.0 when measured at
  the current hour, else current_ICULOS − ICULOS of the last actual
  measurement, NaN when never measured.
* ``shift(1)`` / deltas / rolling windows operate on HOURLY rows.
* Rolling std uses pandas sample std (ddof=1) with min_periods=2,
  matching the training pipeline.
* The final vector is reordered STRICTLY by ``feature_columns.json``.
  Dict insertion order is never trusted.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import pandas as pd

# ---------------------------------------------------------------------------
# Manifest structure (validated against feature_columns.json at build time).
# ---------------------------------------------------------------------------
TEMPORAL_VARS = [
    "HR", "O2Sat", "Temp", "SBP", "MAP", "DBP", "Resp",
    "Lactate", "WBC", "Creatinine", "Platelets",
]
TEMPORAL_SUFFIXES = [
    "missing", "last", "age", "prev_1h",
    "delta_1h", "delta_3h", "delta_6h",
    "mean_3h", "mean_6h", "min_6h", "max_6h", "std_6h",
]
N_FEATURES = 172
N_RAW = 40
N_TEMPORAL = 132

# Contextual Challenge variables supplied by the caller (never invented by
# the builder itself — absent values stay NaN).
CONTEXT_KEYS = ["Age", "Gender", "Unit1", "Unit2", "HospAdmTime"]

# Simulator measurement names -> Challenge names. Only mappings supported
# by actual repository data (app/simulator/engine.py) are listed here.
# NOTE: the simulator DERIVES mean_arterial_pressure from SBP/DBP
# (MAP = (SBP + 2*DBP)/3); that derivation is kept as-is for now.
SIMULATOR_TO_CHALLENGE = {
    "heart_rate": "HR",
    "spo2": "O2Sat",
    "temperature": "Temp",
    "systolic_bp": "SBP",
    "mean_arterial_pressure": "MAP",
    "diastolic_bp": "DBP",
    "respiratory_rate": "Resp",
    "lactate": "Lactate",
    "wbc": "WBC",
    "creatinine": "Creatinine",
    "platelets": "Platelets",
}


class V1FeatureError(ValueError):
    """Raised loudly on any manifest or input contract violation."""


@dataclass(frozen=True)
class V1Manifest:
    """Validated view of the frozen feature manifest."""
    feature_columns: list[str]
    raw_names: list[str]          # the 40 original Challenge predictors
    temporal_names: list[str]     # the 132 engineered temporal predictors


def validate_manifest(feature_columns: list[str]) -> V1Manifest:
    """Fail loudly unless the manifest is exactly the frozen V1 contract."""
    if not isinstance(feature_columns, list) or len(feature_columns) != N_FEATURES:
        raise V1FeatureError(
            f"feature_columns.json must contain exactly {N_FEATURES} features, "
            f"got {len(feature_columns) if isinstance(feature_columns, list) else type(feature_columns)}"
        )
    if len(set(feature_columns)) != N_FEATURES:
        raise V1FeatureError("feature_columns.json contains duplicate feature names")

    expected_temporal = {
        f"{var}_{suffix}" for var in TEMPORAL_VARS for suffix in TEMPORAL_SUFFIXES
    }
    actual_temporal = [c for c in feature_columns if c in expected_temporal]
    if len(actual_temporal) != N_TEMPORAL or set(actual_temporal) != expected_temporal:
        raise V1FeatureError(
            "feature_columns.json does not contain exactly the 132 expected "
            "temporal predictors (11 vars x 12 suffixes)"
        )
    raw_names = [c for c in feature_columns if c not in expected_temporal]
    if len(raw_names) != N_RAW:
        raise V1FeatureError(
            f"expected {N_RAW} raw predictors, found {len(raw_names)}"
        )
    return V1Manifest(
        feature_columns=list(feature_columns),
        raw_names=raw_names,
        temporal_names=[f"{v}_{s}" for v in TEMPORAL_VARS for s in TEMPORAL_SUFFIXES],
    )


def _to_float(value) -> float:
    if value is None:
        return math.nan
    try:
        f = float(value)
    except (TypeError, ValueError):
        return math.nan
    return f


def build_v1_feature_vector(
    hourly_rows: list[dict],
    context: dict,
    feature_columns: list[str],
) -> dict[str, float]:
    """Build the frozen 172-predictor V1 feature vector.

    ``hourly_rows``: one dict per clinical ICU hour, each with ``"iculos"``
    (float hours since ICU admission) plus Challenge raw names
    (``"HR"``, ``"O2Sat"``, ...) with float/None values. Rows are placed on
    a contiguous integer-hour grid (training ICULOS is integer hours);
    missing hours become all-NaN rows, exactly as in training.

    ``context``: must contain ``"iculos"`` (current hour, float). May
    contain ``Age``/``Gender``/``Unit1``/``Unit2``/``HospAdmTime`` — these
    override row values; anything absent stays NaN (never invented).

    Causality: rows with iculos above the current hour are dropped.

    Returns an ORDERED dict of exactly 172 floats keyed by
    ``feature_columns`` order. NaN is preserved wherever training
    produced NaN.
    """
    manifest = validate_manifest(feature_columns)

    if not hourly_rows:
        raise V1FeatureError("hourly_rows is empty: cannot build a V1 vector")
    if "iculos" not in context or context["iculos"] is None:
        raise V1FeatureError('context must contain "iculos" (current hour)')

    current_hour = int(round(float(context["iculos"])))

    # -- causal hourly grid -------------------------------------------------
    grid: dict[int, dict] = {}
    for row in hourly_rows:
        if "iculos" not in row or row["iculos"] is None:
            raise V1FeatureError("every hourly row must contain 'iculos'")
        h = int(round(float(row["iculos"])))
        if h > current_hour:
            continue  # never use future information
        grid[h] = row  # later duplicates overwrite earlier ones
    if not grid:
        raise V1FeatureError("no hourly rows at or before the current hour")

    hours = list(range(min(grid), current_hour + 1))
    frame = pd.DataFrame(
        [{name: _to_float(grid[h].get(name)) for name in manifest.raw_names}
         for h in hours],
        index=hours,
    )

    # -- current raw values (context wins for contextual variables) ---------
    current_raw: dict[str, float] = {}
    last_row = frame.iloc[-1]
    for name in manifest.raw_names:
        if name in CONTEXT_KEYS and context.get(name) is not None:
            current_raw[name] = _to_float(context[name])
        elif name == "ICULOS":
            current_raw[name] = float(current_hour)
        else:
            current_raw[name] = float(last_row[name])

    # -- temporal features (exact training semantics) -----------------------
    temporal: dict[str, float] = {}
    for var in TEMPORAL_VARS:
        s = frame[var]            # raw hourly values, NaN preserved
        filled = s.ffill()        # past/current information only
        cur_raw = s.iloc[-1]
        cur_filled = filled.iloc[-1]

        temporal[f"{var}_missing"] = 0.0 if pd.notna(cur_raw) else 1.0
        temporal[f"{var}_last"] = float(cur_filled)  # NaN if never measured

        if pd.notna(cur_raw):
            temporal[f"{var}_age"] = 0.0
        else:
            measured = s.dropna()
            if len(measured) == 0:
                temporal[f"{var}_age"] = math.nan
            else:
                last_measured_hour = measured.index[-1]
                temporal[f"{var}_age"] = float(current_hour - last_measured_hour)

        temporal[f"{var}_prev_1h"] = float(filled.shift(1).iloc[-1])
        temporal[f"{var}_delta_1h"] = float(cur_filled - filled.shift(1).iloc[-1])
        temporal[f"{var}_delta_3h"] = float(cur_filled - filled.shift(3).iloc[-1])
        temporal[f"{var}_delta_6h"] = float(cur_filled - filled.shift(6).iloc[-1])

        temporal[f"{var}_mean_3h"] = float(
            filled.rolling(window=3, min_periods=1).mean().iloc[-1]
        )
        r6 = filled.rolling(window=6, min_periods=1)
        temporal[f"{var}_mean_6h"] = float(r6.mean().iloc[-1])
        temporal[f"{var}_min_6h"] = float(r6.min().iloc[-1])
        temporal[f"{var}_max_6h"] = float(r6.max().iloc[-1])
        temporal[f"{var}_std_6h"] = float(
            filled.rolling(window=6, min_periods=2).std(ddof=1).iloc[-1]
        )

    # -- assemble + enforce manifest order ----------------------------------
    values: dict[str, float] = {}
    values.update(current_raw)
    values.update(temporal)
    ordered = {name: values[name] for name in manifest.feature_columns}
    if len(ordered) != N_FEATURES:
        raise V1FeatureError("assembled vector does not cover the manifest")
    return ordered


def bucketize_hourly(
    observations: list[dict],
    admission_time,
) -> list[dict]:
    """Collapse simulator observation rows into one dict per clinical hour.

    ``observations``: dicts with ``timestamp`` (datetime),
    ``measurement_type`` (simulator name) and ``value`` (float|None).
    ``admission_time``: datetime of ICU admission (hour 0).

    Rule: hour ``h`` covers ``[admission + h hours, admission + (h+1) hours)``;
    the value kept per variable is the LAST observation in the bucket;
    simulator names are mapped to Challenge names via
    :data:`SIMULATOR_TO_CHALLENGE`; empty buckets stay absent (NaN).
    Only pass observations at or before the prediction time (causality is
    the caller's responsibility).
    """
    buckets: dict[int, dict] = {}
    for obs in observations:
        ts = obs.get("timestamp")
        if ts is None:
            continue
        delta_h = (ts - admission_time).total_seconds() / 3600.0
        if delta_h < 0:
            continue
        h = int(delta_h)
        challenge = SIMULATOR_TO_CHALLENGE.get(obs.get("measurement_type"))
        if challenge is None:
            continue  # do NOT silently map unsupported variables
        value = obs.get("value")
        buckets.setdefault(h, {"iculos": float(h)})
        if value is not None:
            buckets[h][challenge] = float(value)  # last observation wins
    return [buckets[h] for h in sorted(buckets)]


def simulator_context(
    age_group: str | None,
    sex: str | None,
    current_time,
    admission_time,
) -> tuple[dict, list[str]]:
    """Build V1 context from simulator patient data.

    Returns ``(context, assumptions)`` where ``assumptions`` lists every
    documented approximation. Known compatibility limitations:

    * ``Unit1``/``Unit2``: NO mapping from the simulator's unit strings
      ("ICU"/"Emergency"/"Medical Ward") to the Challenge encoding can be
      established — left as NaN and flagged UNRESOLVED.
    * ``Age``: simulator stores age *groups*; the group midpoint is used
      (approximation — verify against the training Age semantics).
    * ``Gender``: "M"->1 / "F"->0 per PhysioNet Challenge convention
      (verify against the training pipeline).
    * ``HospAdmTime``: 0.0 — the simulator has no pre-ICU hospital stay;
      admission == ICU admission (simulator assumption).
    """
    assumptions: list[str] = []
    context: dict = {}

    if age_group:
        import re
        nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", age_group)]
        if len(nums) >= 2:
            context["Age"] = (nums[0] + nums[1]) / 2.0
            assumptions.append(
                f"Age={context['Age']} is the midpoint of age_group "
                f"'{age_group}' (approximation; verify vs training)"
            )
        elif "+" in age_group and nums:
            context["Age"] = nums[0] + 5.0  # e.g. "80+" -> 85.0
            assumptions.append(
                f"Age={context['Age']} is a fixed proxy for age_group "
                f"'{age_group}' (approximation; verify vs training)"
            )

    if sex == "M":
        context["Gender"] = 1
    elif sex == "F":
        context["Gender"] = 0
    if "Gender" in context:
        assumptions.append(
            "Gender M->1/F->0 follows the PhysioNet Challenge convention "
            "(verify against the training pipeline)"
        )

    context["Unit1"] = math.nan
    context["Unit2"] = math.nan
    assumptions.append(
        "Unit1/Unit2 UNRESOLVED: no mapping from simulator unit strings to "
        "the Challenge encoding exists — left as NaN, do NOT invent values"
    )

    context["HospAdmTime"] = 0.0
    assumptions.append(
        "HospAdmTime=0.0: simulator has no pre-ICU hospital stay "
        "(simulator assumption)"
    )

    context["iculos"] = (current_time - admission_time).total_seconds() / 3600.0
    return context, assumptions
