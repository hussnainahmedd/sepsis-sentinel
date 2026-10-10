# API Reference

Base: `/api/v1` · Interactive docs at `/docs` (FastAPI OpenAPI).

## System

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/health` | Service, database, simulation and socket status |
| GET | `/system/status` | Service list, simulation status, recent audit entries |

## Patients

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/patients` | All 24 patient snapshots (latest vitals, labs, risk, contributors), attention-sorted |
| GET | `/patients/{id}` | One patient snapshot (e.g. `P-1047`) |
| GET | `/patients/{id}/observations?hours=6&measurement_type=heart_rate` | Tidy observation history |
| GET | `/patients/{id}/risk-history?hours=6` | Risk trajectory points |
| GET | `/patients/{id}/timeline` | Clinical timeline (band changes, alerts, lab sets) |

## Alerts

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/alerts?status=NEW` | Alert list, newest first |
| GET | `/alerts/{id}` | Alert detail |
| POST | `/alerts/{id}/acknowledge` | Body `{actor}` — marks acknowledged, writes audit, broadcasts |
| POST | `/alerts/{id}/escalate` | Escalates; adds the Rapid Response route (simulated) |

## Dashboard & analytics

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/dashboard/summary` | Census by risk band, active/new alert counts, stream status — computed live |
| GET | `/analytics` | Risk distribution, alerts per clinical hour, fastest risers, unit comparison |

## Simulation

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/simulation/status` | RUNNING/PAUSED, mode, speed, simulated clock |
| POST | `/simulation/start` `/pause` `/resume` | Clock control |
| POST | `/simulation/reset` | Full deterministic reset (reseed + 6 h backfill) |
| POST | `/simulation/demo/start` | Event Demo Mode: reset at 240× clinical time |
| POST | `/simulation/demo/stop` | Return to standard mode |
| POST | `/simulation/deteriorate/{patient_id}` | Trigger rapid deterioration for one patient |

## WebSocket

`WS /ws/clinical-stream` — envelope `{type, timestamp, patient_id, payload}`.

Events: `patient.updated` (each tick, per patient), `alert.created`,
`alert.acknowledged`, `alert.escalated`, `alert.resolved`, `simulation.status`.

## Errors

`404 {detail}` for unknown patients/alerts; `5xx` surfaces in the UI as a
connection state, never as invented data.
