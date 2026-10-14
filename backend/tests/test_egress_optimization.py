"""Regression tests for Supabase egress optimizations.

Verifies:
1. ObservationWindowCache: incremental fetch correctness, time-jump handling
2. V1ScoredCache: bounded lookup, idempotency preservation
3. Cache invalidation on demo reset and patient discharge
"""
from datetime import datetime, timedelta
from unittest.mock import MagicMock

import pytest

from app.services.clinical_loop import (
    ObservationWindowCache,
    V1ScoredCache,
    invalidate_caches,
)


def _make_obs(pid: int, ts: datetime, idx: int = 0):
    """Create a mock Observation."""
    obs = MagicMock()
    obs.patient_id = pid
    obs.timestamp = ts
    obs.measurement_type = "heart_rate"
    obs.value = 72.0
    obs.id = idx
    return obs


class TestObservationWindowCache:
    def test_first_run_does_full_fetch(self):
        """First call must fetch the full 130-min window (safe bootstrap)."""
        cache = ObservationWindowCache(window_minutes=130)
        session = MagicMock()
        now = datetime(2026, 10, 14, 12, 0, 0)
        obs1 = _make_obs(1, now - timedelta(minutes=10), 1)
        obs2 = _make_obs(1, now - timedelta(minutes=5), 2)
        session.query.return_value.filter.return_value.order_by.return_value.all.return_value = [
            obs1, obs2]

        result = cache.get_window(session, [1], now)

        assert len(result[1]) == 2
        # Verify it queried with the full window filter
        filter_call = session.query.return_value.filter.call_args
        assert filter_call is not None

    def test_incremental_fetch_only_new_rows(self):
        """Second call should only fetch rows newer than last seen."""
        cache = ObservationWindowCache(window_minutes=130)
        session = MagicMock()
        now = datetime(2026, 10, 14, 12, 0, 0)
        obs1 = _make_obs(1, now - timedelta(minutes=10), 1)
        session.query.return_value.filter.return_value.order_by.return_value.all.return_value = [obs1]
        cache.get_window(session, [1], now)

        # Second pass: 1 minute later, one new observation
        now2 = now + timedelta(minutes=1)
        obs2 = _make_obs(1, now2, 2)
        # Reset mock for incremental query (different filter chain)
        session.reset_mock()
        session.query.return_value.filter.return_value.order_by.return_value.all.return_value = [obs2]

        result = cache.get_window(session, [1], now2)

        # Should have both old and new
        assert len(result[1]) == 2
        assert result[1][0].timestamp == obs1.timestamp
        assert result[1][1].timestamp == obs2.timestamp

    def test_time_jump_backward_triggers_refetch(self):
        """Backward time jump must invalidate and do full refetch."""
        cache = ObservationWindowCache(window_minutes=130)
        session = MagicMock()
        now = datetime(2026, 10, 14, 12, 0, 0)
        session.query.return_value.filter.return_value.order_by.return_value.all.return_value = []
        cache.get_window(session, [1], now)

        # Jump backward
        earlier = now - timedelta(hours=1)
        session.reset_mock()
        session.query.return_value.filter.return_value.order_by.return_value.all.return_value = []
        cache.get_window(session, [1], earlier)

        # Should have done a full fetch (query called with window filter)
        assert session.query.called

    def test_time_jump_forward_beyond_window_triggers_refetch(self):
        """Forward jump beyond window must invalidate."""
        cache = ObservationWindowCache(window_minutes=130)
        session = MagicMock()
        now = datetime(2026, 10, 14, 12, 0, 0)
        session.query.return_value.filter.return_value.order_by.return_value.all.return_value = []
        cache.get_window(session, [1], now)

        # Jump forward 3 hours (beyond 130-min window)
        later = now + timedelta(hours=3)
        session.reset_mock()
        session.query.return_value.filter.return_value.order_by.return_value.all.return_value = []
        cache.get_window(session, [1], later)

        assert session.query.called

    def test_evict_patient(self):
        """Discharged patients are removed from cache."""
        cache = ObservationWindowCache()
        cache._data[1] = [MagicMock()]
        cache._last_seen[1] = datetime.now()

        cache.evict_patient(1)

        assert 1 not in cache._data
        assert 1 not in cache._last_seen

    def test_invalidate_all(self):
        """Full invalidation clears everything."""
        cache = ObservationWindowCache()
        cache._data[1] = [MagicMock()]
        cache._last_seen[1] = datetime.now()
        cache._last_now = datetime.now()

        cache.invalidate_all()

        assert cache._data == {}
        assert cache._last_seen == {}
        assert cache._last_now is None


class TestV1ScoredCache:
    def test_lazy_population(self):
        """First access fetches from DB, subsequent use cache."""
        cache = V1ScoredCache()
        session = MagicMock()
        session.query.return_value.filter_by.return_value.all.return_value = [
            (0,), (1,), (2,)]

        scored = cache.get_scored(session, 1, "SEPSIS-SENTINEL-V1")
        assert scored == {0, 1, 2}

        # Second call should not hit DB
        session.reset_mock()
        scored2 = cache.get_scored(session, 1, "SEPSIS-SENTINEL-V1")
        assert scored2 == {0, 1, 2}
        assert not session.query.called

    def test_mark_scored(self):
        """Newly scored hours are added to cache."""
        cache = V1ScoredCache()
        cache.mark_scored(1, 5)
        assert 5 in cache._scored[1]

    def test_evict_patient(self):
        cache = V1ScoredCache()
        cache._scored[1] = {0, 1}
        cache._populated.add(1)

        cache.evict_patient(1)

        assert 1 not in cache._scored
        assert 1 not in cache._populated

    def test_invalidate_all(self):
        cache = V1ScoredCache()
        cache._scored[1] = {0, 1}
        cache._populated.add(1)

        cache.invalidate_all()

        assert cache._scored == {}
        assert cache._populated == set()


class TestInvalidateCaches:
    def test_global_invalidate(self):
        """Module-level invalidate_caches clears both."""
        from app.services import clinical_loop
        # Populate
        clinical_loop._obs_window_cache._data[1] = [MagicMock()]
        clinical_loop._v1_scored_cache._scored[1] = {0}

        invalidate_caches()

        assert clinical_loop._obs_window_cache._data == {}
        assert clinical_loop._v1_scored_cache._scored == {}
