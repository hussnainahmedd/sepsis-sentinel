# Architecture

## Principle: fake nothing

The frontend never invents state. Every number on screen is derived from
backend state that flows through one pipeline:

```
Simulator → Observation persistence → Feature engineering → Risk engine
          → Risk classification → Alert engine → WebSocket / REST → UI
```

The UI displays; it never classifies risk, edits scores, or stages data.

## The clinical loop (one tick per second)

`backend/app/services/clinical_loop.py` runs one pass per real second:

1. **Produce** — the Virtual Hospital Simulator advances simulated clinical
   time (2 min/s standard, 4 min/s in Event Demo Mode) and generates one
   vitals set per patient plus occasional laboratory sets. Observations are
   persisted (patient, timestamp, source, measurement, value, unit, quality).
2. **Evaluate** — for each patient, temporal features are built from the
   stored observations (current, 30-min delta, 1-hour slope, rolling stats,
   sustained multi-system abnormality) and scored by the risk engine. The
   prediction, its contributors and the feature snapshot are persisted.
3. **Alert** — the alert engine applies threshold / rapid-rise / persistence
   rules with deduplication and cooldown, writes alerts and audit entries.
4. **Broadcast** — every patient update and alert event is pushed over
   `/ws/clinical-stream` in the envelope `{type, timestamp, patient_id, payload}`.

At startup the same loop backfills six hours of history, so the hospital is
already alive — with rising, recovering and stable patients — when the first
judge looks at the screen.

## State ownership

| Concern | Owner |
|---|---|
| Simulated physiology | `simulator/engine.py` (Virtual Hospital) |
| Risk scoring + contributors | `ml/risk_model.py` (DEMO-RISK-v1) behind a `RiskModel` interface |
| Risk levels | Backend thresholds only (`core/config.py`: 25 / 50 / 80) |
| Alert lifecycle | `alerts/engine.py` |
| Audit trail | `services/audit.py` (alerts, acknowledgements, escalations, demo controls) |
| Live UI state | Zustand store fed by WebSocket events, REST for initial load |

## Failure honesty

- WebSocket drops → top bar shows "Connection lost", the store falls back to
  5-second REST polling, and the pipeline strip marks the stream interrupted.
- Missing sensor feed → patient shows "Data unavailable"; missing values are
  excluded from scoring, never replaced with zeros.
- Backend down at load → a plain-language error screen with retry.

## Swap points (production path)

- `ClinicalDataSource` — the simulator's observation contract matches what an
  HL7 ORU / FHIR Observation normaliser would emit; swapping the source does
  not touch the risk engine.
- `RiskModel` interface — a trained model (logistic regression / gradient
  boosting) replaces DEMO-RISK-v1 without API or UI changes. SHAP explanations
  belong to that future model only; the demo engine's deterministic
  contributions are never presented as SHAP.
