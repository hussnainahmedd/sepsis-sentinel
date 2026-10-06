# SEPSIS SENTINEL — Frozen V1 Integration (Stage 1)

> **Research prototype. Not for clinical use.**

## What this is

Stage 1 integrates the **frozen Experiment 6 XGBoost V1** model in a
**parallel / inactive** state. It proves the frozen model loads and can
receive a feature vector built with the SAME semantics used during
training. **DEMO-RISK-v1 remains the live model** — the clinical loop,
alert engine, frontend, API and WebSocket contracts are unchanged.

## Dataset correction

**V1 is PhysioNet Computing in Cardiology Challenge 2019, NOT MIMIC-IV.**
Target: `SepsisLabel`. Earlier planning notes mentioning MIMIC-IV do not
apply to this frozen V1 package.

## Artifacts (frozen — do NOT regenerate or modify)

`backend/app/ml/artifacts/sepsis_sentinel_v1/`:

| File | Purpose |
|------|---------|
| `xgboost_model.json` | Frozen XGBoost classifier (binary:logistic, best_iteration=463) |
| `platt_calibrator.joblib` | Frozen Platt scaler (coef 4.60849484140236, intercept −6.164241140037971) |
| `feature_columns.json` | Authoritative 172-predictor manifest (names + order) |
| `model_config.json` | n_features=172, raw threshold 0.60, 2h persistence (NOT integrated) |
| `manifest.json` | Package metadata (frozen env: sklearn 1.6.1, xgboost 3.4.1, numpy 2.1.3, pandas 2.3.3) |
| `test_results.json` | Untouched test-set results (AUROC 0.845, AUPRC 0.137 — research only) |

## Feature contract — 172 predictors

* **40 original** Challenge predictors (HR … ICULOS), NaN preserved, no imputation.
* **132 engineered temporal** = 11 variables (HR, O2Sat, Temp, SBP, MAP, DBP,
  Resp, Lactate, WBC, Creatinine, Platelets) × 12 features
  (`_missing`, `_last`, `_age`, `_prev_1h`, `_delta_1h/_3h/_6h`,
  `_mean_3h`, `_mean_6h`, `_min_6h`, `_max_6h`, `_std_6h`).
* Training rows were **one row per clinical ICU hour** — simulator ticks
  are NOT training rows. Use `bucketize_hourly()` to collapse ticks.
* `_last` = forward-fill over past/current only (no future leakage).
* `_age` = `current_ICULOS − ICULOS_of_last_measurement` (0.0 if measured
  now, NaN if never); training used ICULOS, not row counts.
* Shifts/deltas/rolling windows operate on the hourly grid; rolling std
  is pandas sample std (`ddof=1`, `min_periods=2`).
* Final vector is reordered **strictly** by `feature_columns.json`.

## Raw score vs calibrated probability

* `raw_score` — frozen XGBoost output (`binary:logistic` predict scale).
  **Not a probability.** Never display it as one.
* `calibrated_probability` — frozen Platt calibrator output. Integrity
  invariant: raw `0.60` → `0.03232222016740531` (tested).
* The 0.60 raw threshold and 2-hour persistence policy are **not**
  integrated in Stage 1 (constants exposed read-only on the adapter).

## Code

* `backend/app/services/v1_features.py` — `build_v1_feature_vector()`,
  `bucketize_hourly()`, `simulator_context()`, `validate_manifest()`.
  Raises `V1FeatureError` loudly on any contract violation.
* `backend/app/ml/v1_adapter.py` — `SepsisSentinelV1` (fail-fast load
  validation; booster feature names must match the manifest exactly),
  `get_v1_adapter()` process-wide singleton (loads once), `V1Prediction`
  with separate `raw_score` / `calibrated_probability`.
* Tests: `backend/tests/test_v1_integration.py` (23 tests, A–K).
  Test L (p000009 fixture: raw ≈ 0.420193, calibrated ≈ 0.014375) could
  NOT be added — the patient fixture data is absent from the repo and
  the frozen package, and fabricating it is forbidden.

## Known compatibility limitations (Stage 1)

* **Unit1/Unit2 UNRESOLVED** — no mapping from simulator unit strings to
  the Challenge encoding; left as NaN by design. Do NOT invent values.
* `Age` uses the age-group midpoint; `Gender` uses M→1/F→0 (PhysioNet
  convention); `HospAdmTime` = 0.0 (no pre-ICU stay in the simulator).
  All flagged as assumptions — verify against the training pipeline.
* Raw-score scale assumption: `binary:logistic` `predict()` output is
  taken as the training "raw XGBoost score" (consistent with the 0.60
  threshold and the p000009 fixture scale); confirm against the original
  training inference code before any live use.
* `render.yaml` pins `PYTHON_VERSION=3.12.10` so the frozen
  sklearn==1.6.1 / xgboost==3.4.1 wheels install on Render.

## Non-goals (explicitly NOT done)

No switch of live scoring to V1, no 2-hour persistence, no alert-policy
changes, no frontend changes, no SHAP, no retraining, no threshold
tuning, no DB migration, no deploy. **Do not proceed to Stage 2**
without explicit instruction.
