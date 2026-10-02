# Risk Engine

## Current mode: DEMO-RISK-v1 (deterministic demo engine)

The engine scores **normalised physiological deviation + adverse temporal
trend**, per system:

| System | Weight | What moves it |
|---|---|---|
| Respiratory rate | 0.24 | Rising rate is the earliest deterioration signal |
| Temperature | 0.22 | Fever (or hypothermia) deviation from 37.1 °C |
| Blood pressure | 0.20 | Falling systolic / MAP below 78 mmHg |
| Heart rate | 0.18 | Sustained tachycardia (or bradycardia) |
| Oxygen saturation | 0.16 | Desaturation below 96.5 % |

Bonuses: adverse-trend alignment (slopes moving the wrong way together),
cross-system involvement (≥3 systems deviating), and sustained multi-system
abnormality duration. Component shoulders are smooth, so risk starts moving
before a value is frankly abnormal.

Inputs per vital: current value, 30-minute delta, trailing-hour slope
(least squares), rolling mean/min/max/std, plus minutes of sustained
multi-system abnormality (`backend/app/services/features.py`).

Missing or invalid readings are **excluded** from scoring — the UI reports
the data quality; the engine never sees an invented zero.

Risk bands (backend-configured, `core/config.py`): LOW < 25 · MODERATE
25–49 · HIGH 50–79 · CRITICAL ≥ 80.

### Behavioural verification (calibration tests, `tests/test_risk_engine.py`)

| Scenario | Expected | Verified |
|---|---|---|
| Stable physiology | LOW (< 10) | ✓ |
| Showcase start (88 / 17 / 118/76 / 97% / 37.2 °C) | LOW (~1) | ✓ |
| Mid-deterioration | HIGH (~63) | ✓ |
| Deterioration endpoint (112 / 28 / 98/61 / 93% / 39.1 °C) | CRITICAL (≥ 80) | ✓ |
| Moderate plateau | MODERATE (25–49) | ✓ |
| Transient single-vital spike | LOW — no alarm | ✓ |

## What is NOT claimed

There is no trained model and **no measured performance**. No sensitivity,
specificity or AUROC exists for this system, and none is displayed anywhere.
The UI states "Model evaluation pending" rather than inventing metrics.

## Future mode: trained model

`RiskModel.predict(features) -> RiskResult` is the swap point. A
`SklearnModelAdapter` placeholder refuses to run until a real artifact is
trained through `ml/` (logistic regression → gradient boosting), calibrated,
and evaluated under a pre-registered protocol. Only then would SHAP
explanations be introduced — attributed to that model, never retro-fitted
onto the demo engine's arithmetic.
