"""Security tests: DEMO_TOKEN guard on destructive demo endpoints.

When DEMO_TOKEN is configured, /simulation/reset, /simulation/demo/start,
/simulation/deteriorate/* and /alerts/*/acknowledge|escalate must reject
requests without (or with a wrong) token, and accept the right one.
When DEMO_TOKEN is unset (local dev), the guard stays open.
"""
import pytest
from fastapi.testclient import TestClient

from app.core import config
from app.main import app

TOKEN = "test-token-123"
HEADERS = {"X-Demo-Token": TOKEN}


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def _guard_on(monkeypatch):
    monkeypatch.setattr(config.settings, "demo_token", TOKEN)


def _guard_off(monkeypatch):
    monkeypatch.setattr(config.settings, "demo_token", "")


def test_reset_blocked_without_token(client, monkeypatch):
    _guard_on(monkeypatch)
    r = client.post("/api/v1/simulation/reset")
    assert r.status_code == 403


def test_reset_blocked_with_wrong_token(client, monkeypatch):
    _guard_on(monkeypatch)
    r = client.post("/api/v1/simulation/reset",
                    headers={"X-Demo-Token": "nope"})
    assert r.status_code == 403


def test_acknowledge_blocked_without_token(client, monkeypatch):
    _guard_on(monkeypatch)
    # Guard runs before the alert lookup, so even a bogus id is 403 not 404.
    r = client.post("/api/v1/alerts/99999/acknowledge",
                    json={"actor": "tester"})
    assert r.status_code == 403


def test_escalate_accepts_bearer_token(client, monkeypatch):
    _guard_on(monkeypatch)
    r = client.post("/api/v1/alerts/99999/escalate",
                    headers={"Authorization": f"Bearer {TOKEN}"},
                    json={"actor": "tester"})
    # Token accepted -> falls through to the handler -> 404 for bogus id.
    assert r.status_code == 404


def test_reset_open_when_token_unset(client, monkeypatch):
    _guard_off(monkeypatch)
    r = client.post("/api/v1/simulation/reset", headers=HEADERS)
    assert r.status_code == 200


def test_reset_allowed_with_token(client, monkeypatch):
    _guard_on(monkeypatch)
    r = client.post("/api/v1/simulation/reset", headers=HEADERS)
    assert r.status_code == 200
    assert r.json()["status"] == "RUNNING"
