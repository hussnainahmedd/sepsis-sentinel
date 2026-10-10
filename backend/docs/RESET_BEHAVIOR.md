# Reset behavior & recovery — SEPSIS SENTINEL

`POST /api/v1/simulation/reset` and `POST /api/v1/simulation/demo/start`
return **HTTP 202** immediately and run the wipe + reseed + 72-pass backfill
as a supervised background worker. This document describes the lifecycle,
failure handling, and recovery.

## Lifecycle

| State | Meaning |
|---|---|
| `idle` | No reset has run (or the last outcome was consumed by a new request). |
| `running` | A reset is in progress. `started_at` is set; `duration_s` grows. `stage` identifies the phase (`wait-for-clinical-pass` → `wipe` → `backfill` → `audit`); during `backfill` (the 72-pass reseed that includes the V1 hourly inference) `pass_completed`/`pass_total` track progress 0..72. |
| `completed` | The reseed finished; the clinical loop resumed; clients were told to refetch. |
| `failed` | The reset raised. `error` holds a **sanitized** message (phase only, never SQL/traceback). |

Poll `GET /api/v1/simulation/reset/status` (read-only, no token). The
`simulation.status` payload also carries `reset_state`.

Concurrency: an `asyncio.Lock` is held for the whole background reset.
A second POST while one runs gets **HTTP 409** — wipes never overlap.

## Coordination with the clinical loop

1. The request handler sets `hospital.resetting = True` **before** spawning
   the worker (no await in between — atomic in the event loop). New
   clinical passes are skipped from that instant.
2. The worker waits for `hospital.pass_in_flight` to clear — the actual
   finish of any in-flight pass, with **no arbitrary timeout**. The pass
   runs in a worker thread, so the event loop stays free and the wait
   always terminates.
3. The blocking wipe + reseed runs in `asyncio.to_thread`, never the
   event loop: health checks, other API calls and the WebSocket stay
   responsive throughout.
4. Only after success is `resetting` cleared and the loop resumed.

## Failure handling

- On any exception the worker sets `state=failed`, records a sanitized
  error, logs the full traceback server-side, and **keeps
  `resetting=True`**: the loop stays paused so partially rebuilt data is
  never presented as a healthy running sim.
- The lock is always released (`finally`), so a fresh POST retries cleanly —
  the wipe is idempotent, so the retry starts from a blank slate.

## Restart recovery (Render)

**Limitation:** a Render restart (deploy, OOM, manual) terminates an
in-process background reset immediately. The in-memory `resetting` flag
and lock die with the process; the database keeps whatever the wipe +
reseed had committed.

Recovery on next startup (see `lifespan` in `app/main.py`):

- **Wipe finished, reseed did not** → `patients` table is empty →
  lifespan runs a full `bootstrap()` (clean reseed). Self-healing.
- **Reseed partially committed** → patients exist → lifespan tries
  `hospital.rehydrate(session)`; if that fails it falls back to a clean
  reseed rather than serving partial data.
- **Reset finished before the restart** → normal rehydrate; nothing to do.

In all cases the operator can also simply POST the reset again — it is
idempotent by construction.

## What is NOT done

- The frozen SEPSIS-SENTINEL-V1 model, its 172 features, the 0.60 raw
  threshold, the two-hour persistence policy, Platt calibration and
  clinical interpretation are untouched by the reset machinery.
- No step of the reset fabricates data: the reseed runs the same
  simulator → persistence → risk → alert pipeline as live ticks.
