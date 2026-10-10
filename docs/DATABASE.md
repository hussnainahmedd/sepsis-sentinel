# Database

SQLAlchemy models (`backend/app/models/tables.py`) run unchanged on SQLite
(event local mode) and Supabase PostgreSQL — only `DATABASE_URL` differs.

| Table | Contents |
|---|---|
| `patients` | display_id, bed, unit, age_group, sex, scenario, status |
| `observations` | tidy measurements: patient, timestamp, type, value, unit, source, quality |
| `risk_predictions` | risk 0–100, level, model_version, contributors (JSON), feature snapshot (JSON) |
| `alerts` | severity, trigger, risk at trigger, status lifecycle timestamps, notification routes (JSON) |
| `simulation_sessions` | demo/session bookkeeping |
| `audit_logs` | every clinically meaningful state change with actor + metadata |

Indexes on `(patient_id, timestamp)` for observations and predictions keep
the 130-minute feature window cheap; alert and level columns are indexed
for the Alert Center and analytics.

Notes for scale (documented, deliberately not "solved" in a prototype):
~24 observations/second across the census is trivial for SQLite WAL and
comfortable for Postgres; a production deployment would add a time-series
retention/downsampling policy.
