"""API smoke tests — boots the real app (lifespan runs the 6h backfill)."""
import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def test_health(client):
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok" and body["database"] == "ONLINE"


def test_patients_seeded(client):
    r = client.get("/api/v1/patients")
    assert r.status_code == 200
    patients = r.json()
    assert len(patients) == 24
    p1047 = next(p for p in patients if p["display_id"] == "P-1047")
    assert p1047["bed"] == "ICU-07" and p1047["unit"] == "ICU"
    assert p1047["vitals"]["heart_rate"] is not None
    assert 0 <= p1047["risk"] <= 100
    assert p1047["model_version"] == "DEMO-RISK-v1"


def test_summary_matches_patient_state(client):
    summary = client.get("/api/v1/dashboard/summary").json()
    assert summary["total_patients"] == 24
    assert sum(summary["by_level"].values()) == 24


def test_risk_history_exists_for_showcase(client):
    r = client.get("/api/v1/patients/P-1047/risk-history?hours=3")
    assert r.status_code == 200
    points = r.json()
    assert len(points) > 10
    # Verify data structure, not trend direction (simulation state varies
    # between test runs; P-1047's gradual_deterioration may be at different
    # phases). The endpoint's contract is to return valid history points.
    for p in points[:3]:
        assert "risk_probability" in p
        assert 0 <= p["risk_probability"] <= 100


def test_unknown_patient_404(client):
    assert client.get("/api/v1/patients/P-9999").status_code == 404
