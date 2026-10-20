"""DB_SCHEMA isolation (staging inside the production project).

The Postgresql-only wiring (translate map + search_path listener)
is covered at the SQLAlchemy level with an ATTACHed second SQLite
database standing in for the `staging` schema: table placement,
create_all routing, foreign keys and ORM reads/writes through the
map are dialect-independent mechanics. Live-Postgres verification
happens at staging deploy time (information_schema checks in the
deployment guide)."""
from __future__ import annotations

from datetime import datetime

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings
from app.database.db import (
    Base, _validate_schema, schema_translate_map,
)
from app.models.tables import Observation, Patient

EXPECTED_TABLES = {
    "patients", "observations", "risk_predictions",
    "v1_hourly_predictions", "alerts", "simulation_sessions",
    "audit_logs",
}


def test_schema_name_validation():
    assert _validate_schema(None) is None
    assert _validate_schema("staging") == "staging"
    assert _validate_schema("stg_2") == "stg_2"
    for bad in ("Staging", "1abc", "a;b", "a b", "", "a" * 64,
                'x"; DROP TABLE patients; --', "public, staging"):
        with pytest.raises(ValueError):
            _validate_schema(bad)


def test_config_db_schema_from_env(monkeypatch):
    monkeypatch.setenv("DB_SCHEMA", "staging")
    assert Settings().db_schema == "staging"
    monkeypatch.setenv("DB_SCHEMA", "   ")
    assert Settings().db_schema is None
    monkeypatch.delenv("DB_SCHEMA")
    assert Settings().db_schema is None


def test_translate_map_default_off():
    # The suite runs without DB_SCHEMA: production behavior.
    assert schema_translate_map() is None


def test_translate_map_isolates_tables_and_fk(tmp_path):
    main_db = tmp_path / "main.db"
    stg_db = tmp_path / "staging.db"
    eng = create_engine(
        f"sqlite:///{main_db}",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        execution_options={
            "schema_translate_map": {None: "staging"}},
    )

    @event.listens_for(eng, "connect")
    def _attach(dbapi_conn, _record):
        cur = dbapi_conn.cursor()
        cur.execute(f"ATTACH DATABASE '{stg_db}' AS staging")
        cur.close()

    Base.metadata.create_all(bind=eng)
    with eng.connect() as conn:
        in_staging = set(conn.execute(text(
            "SELECT name FROM staging.sqlite_master "
            "WHERE type='table'")).scalars())
        in_main = set(conn.execute(text(
            "SELECT name FROM main.sqlite_master "
            "WHERE type='table'")).scalars())
    # All application tables created in the isolated schema only.
    assert EXPECTED_TABLES <= in_staging
    assert EXPECTED_TABLES.isdisjoint(in_main)

    # ORM write/read through the map, incl. the patients FK.
    Session = sessionmaker(bind=eng, expire_on_commit=False)
    s = Session()
    p = Patient(display_id="P-9001", bed="ICU-01", unit="ICU",
                age_group="60-69", sex="F", scenario="stable")
    s.add(p)
    s.flush()
    s.add(Observation(patient_id=p.id, timestamp=datetime.utcnow(),
                      measurement_type="heart_rate", value=88.0,
                      unit="bpm", source="CAMERA_OCR"))
    s.commit()
    got = s.query(Observation).filter_by(
        measurement_type="heart_rate").one()
    assert got.patient.display_id == "P-9001"
    assert s.query(Patient).count() == 1
    s.close()
    eng.dispose()
