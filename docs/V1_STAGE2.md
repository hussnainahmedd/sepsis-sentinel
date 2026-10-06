# SEPSIS SENTINEL V1 — Stage 2 developer note

**HOURLY CLINICAL-TIME INFERENCE + PERSISTED SCORES + LOCKED PERSISTENCE POLICY**

Status: implemented locally. NOT deployed. Production default remains DEMO.

This document is the developer reference for Stage 2. The frozen V1
artifacts, Stage-1 feature semantics, and calibration invariant are
documented in `docs/V1_STAGE1.md`.

---

## 1. Objective (what Stage 2 does)

Frozen SEPSIS-SENTINEL-V1 now scores every patient once per clinical
hour, persists the raw XGBoost decision score and the Platt-calibrated
probability as separate columns, and evaluates the locked policy:

- `raw_score >= 0.60` → threshold positive.
- First positive hour → `elevated_state = TRUE` immediately
  (`consecutive_positive_hours = 1`), **no persistent alert yet**.
- Two consecutive positive hours → locked persistent V1 alert fires.

Everything is restart-safe: the database is the single source of truth.

---

## 2. Model semantics (unchanged from Stage 1)

- `raw_score` = frozen XGBoost `binary:logistic` prediction. It is NOT a
  calibrated probability, NOT a percentage, NOT a margin/logit.
- `calibrated_probability` = frozen Platt calibrator applied to raw_score.
  Invariant: `0.60 -> 0.03232222016740531` (exact, re-verified in tests).
- The locked threshold `0.60` is applied to `raw_score` ONLY. Never to
  the calibrated probability.
- Never write "60% sepsis probability". Never call raw score a probability.

## 3. Clinical time, not wall time

- Clinical admission = `patient.created_at - BACKFILL_MINUTES` (6h).
  `created_at` is set once at seed and preserved by rehydrate, so this
  derivation is stable across restarts with no schema change to `patients`.
- Clinical hour H = `[admission + H hours, admission + (H+1) hours)`.
- Hour H is assessed when `sim_now >= admission + (H+1) hours`.
- Pause halts `sim_now` → no new clinical hours → nothing scored.
  Simulation speed (2 min/tick standard, 4 min/tick event demo) does not
  change clinical-hour semantics; only `sim_now` matters.

## 4. Hourly bucketing rule (the exact rule)

The live simulator uses a deterministic hourly adaptation: the latest
valid measurement observed within each clinical-hour window is used as
that hour's raw value. This is an engineering adaptation for the
research simulator and is not claimed to reproduce the original
Challenge acquisition process exactly. The frozen training feature
semantics (Stage 1) are unchanged.

For clinical hour H and variable V:

- `raw_H` = value of the **latest VALID** observation
  (`quality == "VALID"`, value not None) with timestamp inside hour H's
  window. Simulator names map via `SIMULATOR_TO_CHALLENGE`.
- No observation in the window → absent → **NaN** downstream.
- We do NOT forward-fill the raw value and claim `missing=0`: training
  distinguishes raw availability (`X_missing`) from forward-filled
  engineered history (`X_last`, ...). High-frequency vitals populate
  every hour; sparse labs (~100–160 min) are NaN in lab-free hours,
  which mirrors the training pattern without claiming identical
  acquisition.
- Each hourly row carries `iculos = H+1` (ICULOS at the assessment
  boundary — **documented assumption**, verify against training code).
- INVALID-quality observations are excluded (sensor faults), as in DEMO.

Implemented in `app/services/v1_pipeline.py::build_hourly_rows`.

## 5. Context variables (Stage 2 handling)

- **Age**: age-group midpoint (Stage-1 approximation kept; flagged).
- **Gender**: M→1 / F→0 (Stage-1 PhysioNet mapping kept; flagged).
- **Unit1 / Unit2**: NaN — unresolved, deliberately not invented.
- **HospAdmTime**: kept at 0.0. Inspected per contract §7: the simulator
  creates patients directly into ICU/ER/Ward with no pre-unit hospital
  stay to derive from, so 0.0 is the honest value (flagged assumption).
- **ICULOS**: derived from clinical admission + `sim_now` (clinical time),
  never wall-clock runtime.

## 6. Database

New table `v1_hourly_predictions` (created by `Base.metadata.create_all`;
no migration framework exists in this project — new tables are picked up
automatically on SQLite and Supabase/Postgres; **no existing table was
altered**, so no column migration was needed):

| column | meaning |
|---|---|
| patient_id | FK → patients |
| clinical_hour | 0-based hour index from admission |
| clinical_timestamp | assessment boundary (admission + (H+1)h) |
| raw_score | 0..1 XGBoost decision score (NOT a %) |
| calibrated_probability | 0..1 Platt output |
| threshold_positive | raw_score >= 0.60 |
| consecutive_positive_hours | locked counter |
| elevated_state | TRUE on first crossing |
| persistent_alert_state | TRUE when counter >= 2 |
| model_version | "SEPSIS-SENTINEL-V1" |
| created_at | wall-clock write time |

Idempotency: `UNIQUE(patient_id, clinical_hour, model_version)` +
pre-checks + savepoint-guarded inserts. Re-running the loop in the same
clinical hour never duplicates a prediction.

Restart: no in-memory hour tracking exists. `score_due_hours` rebuilds
the counter from persisted rows (previous hour's row must be positive
for the streak to continue; a gap resets it).

## 7. Locked policy state machine

Pure function `apply_policy(prev_row, raw_score)` (`prev_row` = the
persisted row for the immediately preceding hour, or None):

- positive and prev positive → counter = prev.counter + 1
- positive, no positive prev → counter = 1
- negative → counter = 0
- `elevated_state` = positive (first crossing visible immediately)
- `persistent_alert_state` = counter >= 2

Examples: `0.42 → 0.79 → 0.72` gives counters `0, 1, 2` and the alert
fires on the third hour. `0.79 → 0.45 → 0.79` gives `1, 0, 1` — no
persistent alert (non-consecutive positives do not count).

## 8. V1 alerts (distinguishable from DEMO)

- Trigger prefix `V1_PERSISTENT_RISK`.
- **Severity semantics (Stage 3 resolution):** `Alert.severity` is a
  UI/workflow routing field (which badge, route and escalation path the
  dashboard uses), NOT a model-derived clinical severity
  classification. The locked V1 policy validates *persistence* (two
  consecutive hourly raw scores ≥ 0.60); it does not establish that
  "HIGH" is a scientifically validated clinical severity for the
  patient. The value HIGH is retained for schema compatibility with the
  existing alert workflow (documented in `_ensure_v1_alert`); the
  frontend presents V1 alerts through their policy state (persistent
  elevated risk across consecutive hourly assessments), never through
  the generic severity badge alone.
- `Alert.risk_probability` (0–100 column) carries the **calibrated**
  probability ×100 — a genuine probability. The raw score is NEVER
  stored there as a percentage.
- Full metadata (model_version, raw_score, calibrated_probability,
  clinical_hour, consecutive_positive_hours, threshold 0.60, policy)
  goes to the audit log event `V1_PERSISTENT_ALERT`.
- Trigger wording: "V1_PERSISTENT_RISK: persistent elevated
  sepsis-related deterioration risk across 2 consecutive hourly
  assessments (raw …; threshold 0.60). Clinical reassessment
  recommended. Research Prototype — Not for Clinical Use."
- Created once per episode (active-alert dedup). Resolved
  (`V1_ALERT_RESOLVED`) when a later hourly assessment no longer meets
  the persistent condition. DEMO alerts are never touched (prefix filter).
- No SHAP. No heuristic contributors for V1 (`contributors=[]`).

## 9. Activation strategy (`RISK_MODEL_MODE`)

Env var, default **`demo`**. Invalid values fail fast at startup.

- `demo` — existing behavior only; V1 never scores. **Production default.**
- `parallel` — DEMO keeps powering frontend/alerts; V1 scores hourly and
  persists its own predictions/policy state/alerts alongside.
- `v1` — reserved for eventual cutover after verification; currently
  behaves like `parallel` (true V1-driven UI is Stage 3 work).

The clinical loop calls `v1_pipeline.score_due_hours` only in
parallel/v1 modes. V1 returns early once the current clinical hour is
scored — XGBoost never runs per-tick.

## 10. Backend contract additions (frontend untouched)

- `GET /api/v1/patients/{id}` snapshot gains an optional `"v1"` key
  (latest V1 state or null) — additive; existing frontend ignores it.
- `GET /api/v1/health` gains `"risk_model_mode"`.
- No frontend files were changed. No percentage meters, bands, or
  displays were modified.

## 11. Tests

`backend/tests/test_v1_stage2.py` — 24 tests covering contract items
A–Q (policy unit tests + integration through the pipeline with stubbed
predictors so policy logic is isolated from model outputs). DEMO
regression = the full existing suite, all passing.

## 12. Guardrails respected

- No deploy, no push, no retraining, no threshold/policy/feature/
  calibration changes. Test-set metrics used as documentation only.
- Early-warning wording guardrail: "median lead of 19.5 hours relative
  to the first positive Challenge 2019 sepsis label" — never
  "19.5 hours before sepsis".
- Frozen test metrics (6051 patients, AUROC 0.84495, persistence
  sensitivity 0.775 / specificity 0.7876) unchanged, reference only.

## 13. Open items / assumptions (carry into Stage 3)

- ICULOS = H+1 (assessment-boundary) — verify against training code.
- Age midpoint, Gender M→1/F→0, HospAdmTime=0.0 — flagged assumptions.
- Unit1/Unit2 unresolved (NaN).
- V1 alert severity HIGH — Stage-2 choice, revisit in Stage 3.
- `v1` mode currently mirrors `parallel`; true cutover is Stage 3.
- Frontend V1 visualization is Stage 3 (not started).
