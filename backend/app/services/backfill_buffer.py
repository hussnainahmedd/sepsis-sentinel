"""Backfill-scoped in-memory buffers for Phase 2 optimization.

These buffers eliminate redundant historical database queries during the
72-pass backfill by keeping recent history in memory. They are ONLY used
in the backfill path (run_backfill -> run_pass) and NEVER in live simulation.

Design:
- Two-phase: pending (current pass) + committed (previous passes)
- On commit: pending merges into committed
- On rollback: pending is discarded (buffer matches DB)
- Buffers are created fresh per backfill and destroyed afterwards
- Keyed by patient database ID (unique per admission)

Scientific equivalence: buffers contain exact copies of what the database
queries would return. All values, timestamps, and ordering preserved.
"""
from __future__ import annotations

from datetime import datetime, timedelta


class BackfillBuffer:
    """In-memory historical state for the backfill operation.

    Risk history: 30-minute retention (covers risk_30m_ago, prev prediction,
    and 20-minute auto-resolve window).
    Observations: 130-minute retention (covers FEATURE_WINDOW_MINUTES).

    Thread-safety: Single-threaded use only (reset worker thread).
    """

    # Retention windows (must match the SQL query boundaries exactly)
    RISK_WINDOW_MINUTES = 30
    OBS_WINDOW_MINUTES = 130

    def __init__(self) -> None:
        # Risk: patient_id -> list of (timestamp, risk_prob, level), sorted
        self._risk_committed: dict[int, list[tuple]] = {}
        self._risk_pending: dict[int, list[tuple]] = {}
        # Observations: patient_id -> list of dicts, sorted by timestamp
        self._obs_committed: dict[int, list[dict]] = {}
        self._obs_pending: dict[int, list[dict]] = {}
        # Patient metadata cache: db_id -> Patient ORM object
        self._patients: dict[int, object] = {}
        # V1 state: patient_id -> set of scored hours / latest state dict
        self._v1_scored: dict[int, set[int]] = {}
        self._v1_scored_pending: dict[int, set[int]] = {}
        self._v1_latest: dict[int, dict] = {}
        self._v1_latest_pending: dict[int, dict] = {}

    # -- risk history -----------------------------------------------------

    def add_risk(self, patient_id: int, timestamp: datetime,
                 risk_prob: float, level: str) -> None:
        """Record a newly flushed risk prediction (goes to pending)."""
        self._risk_pending.setdefault(patient_id, []).append(
            (timestamp, risk_prob, level))

    def get_risk_30m_ago(self, patient_id: int, now: datetime) -> float | None:
        """Replace risk_service.risk_30m_ago during backfill.

        Returns the risk_probability of the latest prediction with
        timestamp <= now - 30min, or None if none exists.
        Matches SQL: WHERE timestamp <= ref ORDER BY timestamp DESC LIMIT 1
        """
        ref = now - timedelta(minutes=30)
        best: tuple | None = None
        for ts, prob, _ in self._all_risk(patient_id):
            if ts <= ref and (best is None or ts > best[0]):
                best = (ts, prob)
        return best[1] if best else None

    def get_prev_prediction(self, patient_id: int, now: datetime
                            ) -> tuple[float, str] | None:
        """Replace the prev-prediction query in evaluate_alerts.

        Returns (risk_prob, level) of the latest prediction with
        timestamp < now, or None.
        Matches SQL: WHERE timestamp < now ORDER BY timestamp DESC LIMIT 1
        """
        best: tuple | None = None
        for ts, prob, level in self._all_risk(patient_id):
            if ts < now and (best is None or ts > best[0]):
                best = (ts, prob, level)
        return (best[1], best[2]) if best else None

    def get_risk_window(self, patient_id: int, since: datetime) -> list[tuple]:
        """Replace the auto-resolve window query in evaluate_alerts.

        Returns all (timestamp, risk_prob, level) with timestamp >= since,
        ordered by timestamp ascending.
        Matches SQL: WHERE timestamp >= since (no ORDER BY in original,
        but caller uses min() and all(), order-independent)
        """
        return [(ts, prob, level) for ts, prob, level in self._all_risk(patient_id)
                if ts >= since]

    def _all_risk(self, patient_id: int):
        """Committed + pending risk entries for a patient."""
        yield from self._risk_committed.get(patient_id, [])
        yield from self._risk_pending.get(patient_id, [])

    # -- observations -----------------------------------------------------

    def add_observations(self, rows: list[dict]) -> None:
        """Record newly inserted observations (goes to pending).

        Rows are the same dicts passed to bulk_insert_mappings.
        """
        for r in rows:
            self._obs_pending.setdefault(r["patient_id"], []).append(r)

    def get_observations(self, patient_id: int, since: datetime,
                         until: datetime) -> list[dict]:
        """Replace the historical observation query in evaluate_patient.

        Returns all observations with since <= timestamp <= until,
        ordered by timestamp ascending.
        Matches SQL: WHERE patient_id=X AND timestamp<=now
                     AND timestamp>=now-130min ORDER BY timestamp
        """
        result = [
            r for r in self._all_obs(patient_id)
            if since <= r["timestamp"] <= until
        ]
        # Stable sort by timestamp (insertion order is chronological,
        # but be explicit for equivalence with ORDER BY)
        result.sort(key=lambda r: r["timestamp"])
        return result

    def _all_obs(self, patient_id: int):
        yield from self._obs_committed.get(patient_id, [])
        yield from self._obs_pending.get(patient_id, [])

    # -- V1 state ---------------------------------------------------------
    # v1_scored_hours: patient_id -> set of scored clinical hours
    # v1_latest: patient_id -> latest V1 state dict (for WS broadcast)
    # These are only populated during backfill; empty means "none scored".
    def get_v1_scored_hours(self, patient_id: int) -> set[int]:
        """Return cached scored hours (committed + pending)."""
        result = set(self._v1_scored.get(patient_id, set()))
        result.update(self._v1_scored_pending.get(patient_id, set()))
        return result

    def add_v1_scored_hour(self, patient_id: int, hour: int) -> None:
        """Record a newly scored V1 hour (goes to pending)."""
        self._v1_scored_pending.setdefault(patient_id, set()).add(hour)

    def set_v1_latest(self, patient_id: int, state: dict) -> None:
        """Cache the latest V1 state (goes to pending)."""
        self._v1_latest_pending[patient_id] = state

    def get_v1_latest(self, patient_id: int) -> dict | None:
        """Return cached latest V1 state, or None if none scored."""
        # Check pending first (current pass), then committed
        if patient_id in self._v1_latest_pending:
            return self._v1_latest_pending[patient_id]
        return self._v1_latest.get(patient_id)

    # -- patient metadata -------------------------------------------------

    def cache_patient(self, patient_id: int, patient: object) -> None:
        """Cache a Patient ORM object by database ID."""
        self._patients[patient_id] = patient

    def get_patient(self, patient_id: int) -> object | None:
        """Return cached Patient, or None if not cached."""
        return self._patients.get(patient_id)

    def remove_patient(self, patient_id: int) -> None:
        """Drop all buffered state for a discharged patient."""
        self._risk_committed.pop(patient_id, None)
        self._risk_pending.pop(patient_id, None)
        self._obs_committed.pop(patient_id, None)
        self._obs_pending.pop(patient_id, None)
        self._patients.pop(patient_id, None)
        self._v1_scored.pop(patient_id, None)
        self._v1_scored_pending.pop(patient_id, None)
        self._v1_latest.pop(patient_id, None)
        self._v1_latest_pending.pop(patient_id, None)

    # -- transaction boundaries -------------------------------------------

    def commit_pass(self, now: datetime) -> None:
        """Merge pending into committed, prune old entries.

        Called after successful session.commit() in run_pass.
        """
        risk_cutoff = now - timedelta(minutes=self.RISK_WINDOW_MINUTES)
        obs_cutoff = now - timedelta(minutes=self.OBS_WINDOW_MINUTES)

        for pid, pending in self._risk_pending.items():
            committed = self._risk_committed.setdefault(pid, [])
            committed.extend(pending)
            # Prune and keep sorted
            self._risk_committed[pid] = sorted(
                [r for r in committed if r[0] >= risk_cutoff],
                key=lambda r: r[0])
        self._risk_pending.clear()

        for pid, pending in self._obs_pending.items():
            committed = self._obs_committed.setdefault(pid, [])
            committed.extend(pending)
            self._obs_committed[pid] = sorted(
                [r for r in committed if r["timestamp"] >= obs_cutoff],
                key=lambda r: r["timestamp"])
        self._obs_pending.clear()

        # V1 state: merge pending into committed (no pruning; hours accumulate)
        for pid, hours in self._v1_scored_pending.items():
            self._v1_scored.setdefault(pid, set()).update(hours)
        self._v1_scored_pending.clear()
        for pid, state in self._v1_latest_pending.items():
            self._v1_latest[pid] = state
        self._v1_latest_pending.clear()

    def rollback_pass(self) -> None:
        """Discard pending entries. Buffer matches DB after rollback."""
        self._risk_pending.clear()
        self._obs_pending.clear()
        self._v1_scored_pending.clear()
        self._v1_latest_pending.clear()

    def clear(self) -> None:
        """Destroy all buffered state (end of backfill or reset)."""
        self._risk_committed.clear()
        self._risk_pending.clear()
        self._obs_committed.clear()
        self._obs_pending.clear()
        self._patients.clear()
        self._v1_scored.clear()
        self._v1_scored_pending.clear()
        self._v1_latest.clear()
        self._v1_latest_pending.clear()
        self._patients.clear()
