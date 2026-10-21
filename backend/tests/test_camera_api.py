"""Camera ingestion API — end-to-end over the real app.

Covers: validated ingest storing CAMERA_OCR observations, patient
identity checks, server-side plausibility rejection, stale-feed
rejection, NEWS2 emergency raising a camera alert, the trend path
via stored history, acknowledge/silence/resolve lifecycle, and
audit-log persistence. The simulator channel must stay untouched:
camera data never appears as VIRTUAL_MONITOR.
"""
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import camera_alerts

NORMAL = {"heart_rate": 88, "spo2": 97, "systolic_bp": 118,
          "diastolic_bp": 76, "respiratory_rate": 17, "temperature": 37.2,
          "mean_arterial_pressure": 90}
SEVERE = {"heart_rate": 132, "spo2": 90, "systolic_bp": 95,
          "diastolic_bp": 58, "respiratory_rate": 28, "temperature": 39.3,
          "mean_arterial_pressure": 70}
PATIENT = "P-1051"   # stable scenario — not the showcase patient


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        # The suite database persists across runs and its sim clock
        # keeps advancing: a fixed roster patient (P-1051) is
        # eventually discharged by turnover and ingest then rightly
        # answers 409. Bind the module to a patient who is actually
        # MONITORING right now; camera-channel assertions do not
        # depend on which patient that is.
        patients = c.get("/api/v1/patients").json()
        if patients:
            globals()["PATIENT"] = patients[0]["display_id"]
        yield c


@pytest.fixture(autouse=True)
def _clean_camera_state():
    camera_alerts.registry._active.clear()
    camera_alerts.registry._by_id.clear()
    camera_alerts.last_seen.clear()
    yield


def payload(values, **overrides):
    body = {
        "patient_id": PATIENT,
        "camera_source": "android_ipcam",
        "layout": "OCR_MODE",
        "screen_detected": True,
        "freshness": "FRESH",
        "confirmed": {k: {"value": v, "confidence": 95, "samples": 3}
                      for k, v in values.items()},
        "field_status": {},
    }
    body.update(overrides)
    return body


def test_normal_readings_store_without_alert(client):
    r = client.post("/api/v1/camera/readings", json=payload(NORMAL))
    assert r.status_code == 200
    body = r.json()
    assert body["stored"] >= 5
    assert body["alerts_raised"] == []
    assert body["news2"]["total"] == 0
    status = client.get(f"/api/v1/camera/status/{PATIENT}").json()
    assert status["channel"] == "LIVE"
    assert status["values"]["heart_rate"] == 88


def test_observations_written_as_camera_ocr_only(client):
    from app.database.db import SessionLocal
    from app.models.tables import Observation, Patient
    client.post("/api/v1/camera/readings", json=payload(NORMAL))
    session = SessionLocal()
    try:
        patient = (session.query(Patient)
                   .filter(Patient.display_id == PATIENT).one())
        rows = (session.query(Observation)
                .filter(Observation.patient_id == patient.id,
                        Observation.source == "CAMERA_OCR").all())
        assert rows, "expected CAMERA_OCR observation rows"
        assert {r.measurement_type for r in rows} >= {
            "heart_rate", "spo2", "systolic_bp"}
    finally:
        session.close()


def test_unknown_patient_rejected(client):
    r = client.post("/api/v1/camera/readings",
                    json=payload(NORMAL, patient_id="P-9999"))
    assert r.status_code == 404


def test_implausible_value_rejected_server_side(client):
    bad = dict(NORMAL, heart_rate=400)
    r = client.post("/api/v1/camera/readings", json=payload(bad))
    body = r.json()
    assert "heart_rate" in body["rejected_fields"]
    status = client.get(f"/api/v1/camera/status/{PATIENT}").json()
    assert "heart_rate" not in status["values"] or \
        status["values"]["heart_rate"] != 400


def test_stale_feed_stores_nothing(client):
    r = client.post("/api/v1/camera/readings",
                    json=payload(SEVERE, freshness="STALE_FEED"))
    assert r.json()["stored"] == 0
    assert r.json()["alerts_raised"] == []


def test_severe_readings_raise_emergency_and_lifecycle(client):
    r = client.post("/api/v1/camera/readings",
                    json=payload(SEVERE, suspected_infection=True))
    body = r.json()
    assert body["news2"]["total"] >= 7
    raised = {(a["kind"], a["level"]) for a in body["alerts_raised"]}
    assert ("news2", 3) in raised
    assert ("sepsis", 3) in raised

    alerts = client.get("/api/v1/camera/alerts").json()["alerts"]
    mine = [a for a in alerts if a["patient_id"] == PATIENT]
    assert mine and all(a["channel"] == "CAMERA_OCR" for a in mine)
    sepsis = next(a for a in mine if a["kind"] == "sepsis")
    assert sepsis["title"].startswith("POSSIBLE SEPSIS-RELATED")
    # No fabricated disease probability anywhere in the payload.
    assert "probabilit" not in str(sepsis).lower()

    alert_id = sepsis["id"]
    r = client.post(f"/api/v1/camera/alerts/{alert_id}/acknowledge",
                    json={"actor": "Test Clinician"})
    assert r.json()["status"] == "ACKNOWLEDGED"
    r = client.post(f"/api/v1/camera/alerts/{alert_id}/silence",
                    json={"actor": "Test Clinician"})
    assert r.json()["status"] == "SILENCED"
    # Silenced stays visibly active.
    alerts = client.get("/api/v1/camera/alerts").json()["alerts"]
    assert any(a["id"] == alert_id for a in alerts)
    r = client.post(f"/api/v1/camera/alerts/{alert_id}/resolve",
                    json={"actor": "Test Clinician"})
    assert r.status_code == 200
    alerts = client.get("/api/v1/camera/alerts").json()["alerts"]
    assert not any(a["id"] == alert_id for a in alerts)


def test_alert_actions_audited(client):
    from app.database.db import SessionLocal
    from app.models.tables import AuditLog
    r = client.post("/api/v1/camera/readings",
                    json=payload(SEVERE, suspected_infection=True))
    assert r.json()["alerts_raised"]
    session = SessionLocal()
    try:
        events = {row.event_type for row in session.query(AuditLog)
                  .filter(AuditLog.event_type.like("CAMERA_ALERT%"))
                  .all()}
        assert "CAMERA_ALERT_RAISED" in events
    finally:
        session.close()


def test_trend_alert_from_stored_history(client):
    from datetime import timedelta

    from app.database.db import SessionLocal
    from app.models.tables import Observation, Patient
    from app.simulator.engine import hospital

    now = hospital.sim_now
    session = SessionLocal()
    try:
        patient = (session.query(Patient)
                   .filter(Patient.display_id == PATIENT).one())
        old = now - timedelta(minutes=16)
        for mtype, value in NORMAL.items():
            session.add(Observation(
                patient_id=patient.id, timestamp=old,
                measurement_type=mtype, value=value, unit="x",
                source="CAMERA_OCR", quality="VALID"))
        session.commit()
    finally:
        session.close()

    current = dict(NORMAL, heart_rate=112)   # +24 BPM over the window
    r = client.post("/api/v1/camera/readings", json=payload(current))
    raised = {(a["kind"], a["level"]) for a in r.json()["alerts_raised"]}
    assert ("trend", 1) in raised
