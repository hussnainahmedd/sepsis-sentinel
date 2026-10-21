"""REAL PostgreSQL 17 schema-isolation verification.

Skipped unless SEPSIS_TEST_PG_URL points at a throwaway
PostgreSQL server (e.g. a local embedded instance):

    SEPSIS_TEST_PG_URL=postgresql://postgres@127.0.0.1:55432/postgres

Drives the REAL FastAPI application in subprocesses against the
real server and asserts with direct SQL that:

  * with DB_SCHEMA=staging, all 7 tables are created in `staging`
    and NO application tables exist in `public`;
  * a standby boot seeds the roster into staging only and writes
    zero observations;
  * Start Monitoring generates observations + predictions in
    staging only; the dashboard patient list (raw-SQL LATERAL fast
    path, resolved via search_path) returns live vitals;
  * camera ingest lands in staging while ACTIVE;
  * a restart boots STANDBY and adds nothing (no backfill);
  * with DB_SCHEMA unset (production mode), the same server gets
    the tables in `public` — the env gate works in both directions.

The server is throwaway; the test drops what it created.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

PG_URL = os.environ.get("SEPSIS_TEST_PG_URL")
pytestmark = pytest.mark.skipif(
    not PG_URL, reason="SEPSIS_TEST_PG_URL not set (needs a real "
                       "throwaway PostgreSQL server)")

BACKEND_DIR = Path(__file__).resolve().parent.parent
APP_TABLES = {"patients", "observations", "risk_predictions",
              "v1_hourly_predictions", "alerts",
              "simulation_sessions", "audit_logs"}

_BOOT = """
import json, sys, time
from fastapi.testclient import TestClient
from app.main import app

mode = sys.argv[1]
out = {}
with TestClient(app) as c:
    st = c.get('/api/v1/monitoring/status').json()
    out['boot_state'] = st['state']
    out['boot_obs_saved'] = st.get('observations_saved')
    if mode == 'cycle':
        hdr = {'X-Demo-Token': 'pg-test-token'}
        r = c.post('/api/v1/monitoring/start',
                   json={'actor': 'pg-test'}, headers=hdr)
        out['start_state'] = r.json()['state']
        time.sleep(4.0)
        patients = c.get('/api/v1/patients').json()
        out['patients'] = len(patients)
        out['with_vitals'] = sum(
            1 for p in patients
            if p['vitals'].get('heart_rate') is not None)
        pid = patients[0]['display_id']
        r = c.post('/api/v1/camera/readings', headers=hdr, json={
            'patient_id': pid, 'camera_source': 'pg-test',
            'screen_detected': True, 'freshness': 'FRESH',
            'confirmed': {'heart_rate': {'value': 91,
                                         'confidence': 95}}})
        out['camera_status'] = r.status_code
        st = c.get('/api/v1/monitoring/status').json()
        out['running_obs_saved'] = st.get('observations_saved')
        c.post('/api/v1/monitoring/stop',
               json={'actor': 'pg-test'}, headers=hdr)
        out['stopped_state'] = c.get(
            '/api/v1/monitoring/status').json()['state']
    if mode == 'standby-check':
        time.sleep(3.0)
        st = c.get('/api/v1/monitoring/status').json()
        out['after_wait_state'] = st['state']
        out['after_wait_obs_saved'] = st.get('observations_saved')
        out['patients'] = len(c.get('/api/v1/patients').json())
    if mode == 'retention-cycle':
        hdr = {'X-Demo-Token': 'pg-test-token'}
        r = c.post('/api/v1/monitoring/start',
                   json={'actor': 'pg-test'}, headers=hdr)
        out['start_state'] = r.json()['state']
        time.sleep(9.0)  # several passes at tick=1 on local PG
        st = c.get('/api/v1/monitoring/status').json()
        out['running_obs_saved'] = st.get('observations_saved')
        out['retention_passes'] = st.get('retention_passes')
        c.post('/api/v1/monitoring/stop',
               json={'actor': 'pg-test'}, headers=hdr)
        out['stopped_state'] = c.get(
            '/api/v1/monitoring/status').json()['state']
        out['after_stop_obs_saved'] = c.get(
            '/api/v1/monitoring/status').json()['observations_saved']
print('RESULT ' + json.dumps(out))
"""


def _boot(mode: str, schema: str | None,
          extra_env: dict | None = None) -> dict:
    env = dict(os.environ)
    env["DATABASE_URL"] = PG_URL
    env["DEMO_TOKEN"] = "pg-test-token"
    env["SIMULATION_TICK_SECONDS"] = "1"
    env.pop("DB_SCHEMA", None)
    # The suite's conftest exports MONITORING_BOOT_STATE=running for
    # the in-process tests; these boots must exercise the DEFAULT
    # (standby) policy, so scrub it.
    env.pop("MONITORING_BOOT_STATE", None)
    if schema:
        env["DB_SCHEMA"] = schema
    if extra_env:
        env.update(extra_env)
    proc = subprocess.run(
        [sys.executable, "-c", _BOOT, mode], env=env,
        cwd=str(BACKEND_DIR), capture_output=True, text=True,
        timeout=300)
    assert proc.returncode == 0, proc.stderr[-2500:]
    line = [ln for ln in proc.stdout.splitlines()
            if ln.startswith("RESULT ")][-1]
    return json.loads(line[len("RESULT "):])


def _sql(query: str, params: tuple = ()) -> list:
    import psycopg
    with psycopg.connect(PG_URL) as conn:
        cur = conn.execute(query, params)
        if cur.description is None:   # DDL: no result set to fetch
            return []
        return cur.fetchall()


def _tables(schema: str) -> set:
    rows = _sql("SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = %s", (schema,))
    return {r[0] for r in rows} & APP_TABLES


def _count(schema: str, table: str) -> int:
    return _sql(f'SELECT COUNT(*) FROM "{schema}"."{table}"')[0][0]


def test_real_postgres_schema_isolation_end_to_end():
    _sql("DROP SCHEMA IF EXISTS staging CASCADE")
    _sql("DROP TABLE IF EXISTS public.patients, public.observations,"
         " public.risk_predictions, public.v1_hourly_predictions,"
         " public.alerts, public.simulation_sessions,"
         " public.audit_logs CASCADE")

    # ── Boot 1 (staging): standby, isolation, full cycle ──────
    out = _boot("cycle", "staging")
    assert out["boot_state"] == "STANDBY"
    assert out["boot_obs_saved"] == 0
    assert out["start_state"] == "RUNNING"
    assert out["patients"] == 24
    assert out["with_vitals"] >= 20, out  # raw-SQL path under search_path
    assert out["camera_status"] == 200
    assert out["running_obs_saved"] > 0
    assert out["stopped_state"] == "STANDBY"

    assert _tables("staging") == APP_TABLES
    assert _tables("public") == set(), "public must stay untouched"
    assert _count("staging", "patients") == 24
    obs_after_cycle = _count("staging", "observations")
    preds_after_cycle = _count("staging", "risk_predictions")
    assert obs_after_cycle > 0 and preds_after_cycle > 0
    cam_rows = _sql("SELECT COUNT(*) FROM staging.observations "
                    "WHERE source = 'CAMERA_OCR'")[0][0]
    assert cam_rows >= 1

    # ── Boot 2 (restart): STANDBY, nothing added, no backfill ─
    out = _boot("standby-check", "staging")
    assert out["boot_state"] == "STANDBY"
    assert out["after_wait_state"] == "STANDBY"
    assert out["patients"] == 24
    assert _count("staging", "observations") == obs_after_cycle
    assert _count("staging", "risk_predictions") == preds_after_cycle
    assert _tables("public") == set()

    # ── Boot 3 (no DB_SCHEMA = production mode): public ───────
    _sql("DROP SCHEMA staging CASCADE")
    out = _boot("standby-check", None)
    assert out["boot_state"] == "STANDBY"
    assert out["after_wait_obs_saved"] == 0
    assert _tables("public") == APP_TABLES
    assert _count("public", "patients") == 24
    assert _count("public", "observations") == 0

    _sql("DROP TABLE IF EXISTS public.patients, public.observations,"
         " public.risk_predictions, public.v1_hourly_predictions,"
         " public.alerts, public.simulation_sessions,"
         " public.audit_logs CASCADE")


def test_real_postgres_retention_trims_staging_to_one_pass():
    """Task 2 on real PostgreSQL: with MONITORING_RETENTION_PASSES=1,
    a Start -> several passes -> Stop cycle leaves AT MOST one
    complete pass of simulator observations in `staging` (Stop runs
    the retention trim), predictions stay present, and `public`
    never gains a single table or row."""
    _sql("DROP SCHEMA IF EXISTS staging CASCADE")
    out = _boot("retention-cycle", "staging",
                extra_env={"MONITORING_RETENTION_PASSES": "1"})
    assert out["start_state"] == "RUNNING"
    assert out["retention_passes"] == 1
    assert out["running_obs_saved"] > 168, out  # several passes ran
    assert out["stopped_state"] == "STANDBY"
    kept = _count("staging", "observations")
    assert 0 < kept <= 168, kept  # at most one complete pass (24 x 7)
    stamps = _sql(
        "SELECT COUNT(DISTINCT timestamp) FROM staging.observations "
        "WHERE source != 'CAMERA_OCR'")[0][0]
    assert stamps == 1  # exactly one complete pass survives
    assert _count("staging", "risk_predictions") > 0
    assert _count("staging", "patients") == 24
    assert _tables("public") == set()
    _sql("DROP SCHEMA IF EXISTS staging CASCADE")
