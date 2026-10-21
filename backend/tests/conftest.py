import os
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
# Fresh database per test session. The previous shared file DB
# (test_sepsis.db) persisted across runs while its simulated clock
# kept advancing, so roster patients were progressively discharged
# by turnover and fixed-ID tests failed depending on how often the
# suite had run before — a time bomb, not a product bug. A session
# temp file makes every run start from the same seeded state.
# (Subprocess boot tests pass their own DATABASE_URL and are
# unaffected.)
if "DATABASE_URL" not in os.environ:
    _suite_db = os.path.join(tempfile.mkdtemp(prefix="sepsis-suite-"),
                             "suite.db")
    os.environ["DATABASE_URL"] = f"sqlite:///{_suite_db}"
# Enable demo reset for tests that verify reset functionality.
# The safeguard (ALLOW_DEMO_RESET=false by default) is tested separately.
os.environ.setdefault("ALLOW_DEMO_RESET", "true")
# The suite's fixtures assume a live, generating simulation (the
# historical behavior). The production default is STANDBY on first
# install (see app.services.monitoring); standby behavior itself is
# covered by tests/test_monitoring.py and subprocess boot tests.
os.environ.setdefault("MONITORING_BOOT_STATE", "running")


@pytest.fixture(scope="session", autouse=True)
def _monitoring_running_for_suite():
    """Force a known monitoring state for the whole session.

    Monitoring state persists in the shared test database across
    runs, so a previous run that ended in STANDBY would otherwise
    leak into this one (standby first-install semantics are covered
    separately by subprocess tests with private databases)."""
    from fastapi.testclient import TestClient

    from app.main import app
    with TestClient(app) as client:
        client.post("/api/v1/monitoring/start",
                    json={"actor": "conftest"})
    yield


@pytest.fixture(autouse=True)
def _clear_egress_caches():
    """Clear incremental caches between tests to prevent cross-test pollution.

    The module-level ObservationWindowCache and V1ScoredCache in
    clinical_loop persist across tests in the same process. Without this,
    a test that populates the cache could cause a later test to skip
    its expected database queries.
    """
    yield
    try:
        from app.services.clinical_loop import invalidate_caches
        invalidate_caches()
    except ImportError:
        pass
