# ML Research Track

Placeholder for the trained-model track that replaces the deterministic
demo engine. **Nothing here is trained yet, and no performance numbers
exist** — see `docs/RISK_ENGINE.md`.

Planned pipeline (each directory is a stub until the work is real):

- `notebooks/` — exploration of a labelled retrospective cohort (public
  research datasets only; never real patient data in this repo).
- `preprocessing/` — windowing, missingness handling, feature parity with
  `backend/app/services/features.py`.
- `training/` — logistic regression baseline → gradient boosting; strict
  train/validation separation, calibration, threshold selection with
  clinician input.
- `evaluation/` — AUROC, sensitivity/specificity at the chosen operating
  point, alert-burden analysis. Reported only when actually measured.
- `artifacts/` — versioned model artifacts consumed by the backend's
  `SklearnModelAdapter`.

Contract with the backend: the trained model must accept the same
`FeatureSet` the demo engine uses, so swapping models changes no API,
no database schema, and no UI code.
