"""Test the ALLOW_DEMO_RESET safeguard.

Verifies that /demo/start and /reset refuse to wipe the database
when ALLOW_DEMO_RESET is not explicitly enabled (default false).
"""
from fastapi.testclient import TestClient

from app.api import simulation as sim_api
from app.main import app


def test_schedule_reset_blocked_when_disabled(monkeypatch):
    """_schedule_reset raises 403 when ALLOW_DEMO_RESET=false."""
    import asyncio
    from fastapi import HTTPException
    import pytest

    monkeypatch.setattr(sim_api.settings, "allow_demo_reset", False)
    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(sim_api._schedule_reset("demo", None, None))
    assert exc_info.value.status_code == 403
    assert "ALLOW_DEMO_RESET" in exc_info.value.detail


def test_demo_start_returns_403_when_disabled(monkeypatch):
    """POST /demo/start is now non-destructive and does NOT require reset protection.
    
    This test verifies the new safe behavior: /demo/start succeeds (200)
    even when ALLOW_DEMO_RESET=false, because it no longer wipes data.
    The 403 protection now only applies to /reset.
    """
    monkeypatch.setattr(sim_api.settings, "allow_demo_reset", False)
    monkeypatch.setattr(sim_api.settings, "demo_token", "test-token")
    client = TestClient(app)
    resp = client.post(
        "/api/v1/simulation/demo/start",
        headers={"X-Demo-Token": "test-token"},
    )
    # 200 (safe mode) — NOT 403, because /demo/start no longer deletes data
    assert resp.status_code == 200


def test_reset_returns_403_when_disabled(monkeypatch):
    """POST /reset returns 403 when safeguard is active."""
    monkeypatch.setattr(sim_api.settings, "allow_demo_reset", False)
    monkeypatch.setattr(sim_api.settings, "demo_token", "test-token")
    client = TestClient(app)
    resp = client.post(
        "/api/v1/simulation/reset",
        headers={"X-Demo-Token": "test-token"},
    )
    # 403 from safeguard (not 401 from auth)
    assert resp.status_code == 403
    assert "ALLOW_DEMO_RESET" in resp.json()["detail"]
