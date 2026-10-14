import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_sepsis.db")
# Enable demo reset for tests that verify reset functionality.
# The safeguard (ALLOW_DEMO_RESET=false by default) is tested separately.
os.environ.setdefault("ALLOW_DEMO_RESET", "true")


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
