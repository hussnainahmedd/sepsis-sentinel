"""Opt-in clinical-loop performance diagnostics (Phase 4 Stage 3A).

Controlled by the ``CLINICAL_PERF_DIAGNOSTICS`` environment variable
(``"true"`` to enable, anything else disables; default disabled).

Design constraints:
- Zero clinical behavior change when disabled (and none when enabled —
  this module only observes).
- Thread-safe: the clinical loop runs ``run_pass`` inside
  ``asyncio.to_thread``, so per-pass state lives in ``threading.local``.
- No patient identifiers, SQL text, bind parameters, tokens, or clinical
  values are ever logged — aggregates only (counts, durations).
- Bounded memory: the accumulator keeps at most 20 pass records.

Metrics captured per pass (all durations in milliseconds):
- ``pass_ms`` — wall time of ``run_pass`` (perf_counter).
- ``pass_start_interval_ms`` — time since the previous ``begin_pass`` call
  (reveals loop queuing/backpressure).
- ``sql_count`` — number of DB cursor executions during the pass.
- ``sql_ms`` — aggregate cursor elapsed time. This is *database
  interaction* time (server execution + network RTT + driver overhead),
  NOT isolated PostgreSQL server time.
- ``phases`` — named sub-phase durations (produce, batch_prefetch,
  patients, v1, commit). These overlap with ``sql_ms`` and ``pass_ms`` —
  do NOT sum them.
- ``ws_publish_ms`` — WebSocket broadcast time for the *previous* pass's
  events (handed off from the event-loop thread; labelled as such).
- ``ok`` — whether the pass committed successfully.
"""
from __future__ import annotations

import collections
import json
import logging
import os
import statistics
import threading
import time

log = logging.getLogger("sepsis.perf")

_SUMMARY_EVERY = 20

# ---------------------------------------------------------------------------
# Enable flag (cached with TTL; Render env changes need a redeploy/restart)
# ---------------------------------------------------------------------------
_flag_lock = threading.Lock()
_flag_cache = {"value": False, "at": 0.0}
_FLAG_TTL_S = 60.0


def enabled() -> bool:
    """True when CLINICAL_PERF_DIAGNOSTICS=true (cached 60s)."""
    now = time.monotonic()
    with _flag_lock:
        if now - _flag_cache["at"] > _FLAG_TTL_S:
            _flag_cache["value"] = (
                os.getenv("CLINICAL_PERF_DIAGNOSTICS", "").strip().lower() == "true"
            )
            _flag_cache["at"] = now
        return _flag_cache["value"]


# ---------------------------------------------------------------------------
# Thread-local per-pass state
# ---------------------------------------------------------------------------
_tls = threading.local()


def _state() -> dict:
    s = getattr(_tls, "perf", None)
    if s is None:
        s = {
            "active": False,
            "t0": 0.0,
            "phases": {},
            "sql_count": 0,
            "sql_ms": 0.0,
        }
        _tls.perf = s
    return s


class phase:
    """Time a named sub-phase of the current pass. No-op when disabled."""

    def __init__(self, name: str):
        self.name = name

    def __enter__(self):
        self._s = _state()
        self._start = time.perf_counter()
        return self

    def __exit__(self, *exc):
        if self._s.get("active"):
            elapsed_ms = (time.perf_counter() - self._start) * 1000.0
            phases = self._s["phases"]
            phases[self.name] = phases.get(self.name, 0.0) + elapsed_ms
        return False


def start(name: str) -> float:
    """Begin timing a phase without a context manager. Returns the token."""
    return time.perf_counter()


def stop(name: str, token: float) -> None:
    """Finish timing a phase started with start(). No-op when disabled."""
    s = _state()
    if s.get("active"):
        elapsed_ms = (time.perf_counter() - token) * 1000.0
        phases = s["phases"]
        phases[name] = phases.get(name, 0.0) + elapsed_ms


# ---------------------------------------------------------------------------
# Pass lifecycle
# ---------------------------------------------------------------------------
_begin_lock = threading.Lock()
_last_begin: float = 0.0

_ws_lock = threading.Lock()
_pending_ws_ms: float | None = None


def note_ws_publish_ms(ms: float) -> None:
    """Called from the event-loop thread after broadcasting a pass's events.

    The value is attached to the *next* pass record as ``ws_publish_ms``
    and labelled as the previous pass's broadcast time.
    """
    global _pending_ws_ms
    with _ws_lock:
        _pending_ws_ms = ms


def begin_pass() -> None:
    s = _state()
    s["active"] = enabled()
    if not s["active"]:
        return
    global _last_begin, _pending_ws_ms
    now = time.perf_counter()
    with _begin_lock:
        interval_ms = (now - _last_begin) * 1000.0 if _last_begin else 0.0
        _last_begin = now
    with _ws_lock:
        ws_ms, _pending_ws_ms = _pending_ws_ms, None
    s["t0"] = now
    s["interval_ms"] = interval_ms
    s["ws_publish_ms"] = ws_ms
    s["phases"] = {}
    s["sql_count"] = 0
    s["sql_ms"] = 0.0
    s["first_sql_ms"] = 0.0


def end_pass(ok: bool = True) -> dict | None:
    """Finish the current pass. Returns the record (or None if disabled).

    Failed passes are recorded with ``ok: False`` and included in the
    aggregate success/failure counts.
    """
    s = _state()
    if not s.get("active"):
        return None
    s["active"] = False
    total_ms = (time.perf_counter() - s["t0"]) * 1000.0
    record = {
        "ok": ok,
        "pass_ms": round(total_ms, 2),
        "pass_start_interval_ms": round(s.get("interval_ms", 0.0), 2),
        "sql_count": s["sql_count"],
        # Database *interaction* time: server + network + driver.
        "sql_ms": round(s["sql_ms"], 2),
        # First statement includes connection checkout (NullPool). It is
        # part of sql_ms, not additional.
        "first_sql_ms": round(s.get("first_sql_ms", 0.0), 2),
        "ws_publish_ms": (
            round(s["ws_publish_ms"], 2) if s.get("ws_publish_ms") is not None else None
        ),
        "phases": {k: round(v, 2) for k, v in s["phases"].items()},
    }
    _accumulator.add(record)
    return record


# ---------------------------------------------------------------------------
# SQLAlchemy statement counting / timing
# ---------------------------------------------------------------------------
def _before_cursor(conn, cursor, statement, params, context, executemany):
    s = _state()
    if s.get("active"):
        s["sql_t0"] = time.perf_counter()


def _after_cursor(conn, cursor, statement, params, context, executemany):
    s = _state()
    if s.get("active") and "sql_t0" in s:
        s["sql_count"] += 1
        elapsed_ms = (time.perf_counter() - s["sql_t0"]) * 1000.0
        s["sql_ms"] += elapsed_ms
        # The first statement of a pass includes connection checkout
        # (NullPool opens a fresh TCP/TLS connection per pass). Record it
        # separately as the checkout proxy — it is NOT additional time.
        if s["sql_count"] == 1:
            s["first_sql_ms"] = elapsed_ms
        del s["sql_t0"]


def register_listeners(engine) -> None:
    """Attach statement counters to an engine. Safe to call once at startup.

    The handlers check the per-thread ``active`` flag, so overhead when
    disabled is a single dict lookup per statement.
    """
    from sqlalchemy import event

    event.listen(engine, "before_cursor_execute", _before_cursor)
    event.listen(engine, "after_cursor_execute", _after_cursor)


# ---------------------------------------------------------------------------
# Bounded accumulator + structured summaries
# ---------------------------------------------------------------------------
def _stats(values: list[float]) -> dict:
    if not values:
        return {"count": 0}
    ordered = sorted(values)
    return {
        "count": len(ordered),
        "mean": round(statistics.fmean(ordered), 2),
        "median": round(statistics.median(ordered), 2),
        "p95": round(ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))], 2),
        "max": round(ordered[-1], 2),
    }


class _Accumulator:
    def __init__(self, capacity: int = _SUMMARY_EVERY):
        self._buf: collections.deque = collections.deque(maxlen=capacity)
        self._lock = threading.Lock()
        self._capacity = capacity

    def add(self, record: dict) -> None:
        with self._lock:
            self._buf.append(record)
            if len(self._buf) >= self._capacity:
                self._emit_locked()
                self._buf.clear()

    def _emit_locked(self) -> None:
        ok_records = [r for r in self._buf if r["ok"]]
        summary = {
            "passes": len(self._buf),
            "succeeded": len(ok_records),
            "failed": len(self._buf) - len(ok_records),
            "pass_ms": _stats([r["pass_ms"] for r in self._buf]),
            "pass_start_interval_ms": _stats(
                [r["pass_start_interval_ms"] for r in self._buf if r["pass_start_interval_ms"] > 0]
            ),
            "sql_count": _stats([r["sql_count"] for r in ok_records]),
            # NOTE: sql_ms overlaps pass_ms and phases — do not sum them.
            # first_sql_ms is a subset of sql_ms (checkout proxy).
            "sql_ms": _stats([r["sql_ms"] for r in ok_records]),
            "first_sql_ms": _stats([r["first_sql_ms"] for r in ok_records]),
            "commit_ms": _stats(
                [r["phases"].get("commit", 0.0) for r in ok_records]
            ),
            "v1_ms": _stats([r["phases"].get("v1", 0.0) for r in ok_records]),
            "patients_ms": _stats(
                [r["phases"].get("patients", 0.0) for r in ok_records]
            ),
            "ws_publish_ms": _stats(
                [r["ws_publish_ms"] for r in ok_records if r["ws_publish_ms"] is not None]
            ),
        }
        # One structured line per 20 passes. No SQL text, params, patient
        # ids, or clinical values — aggregates only.
        log.info("clinical_perf_summary %s", json.dumps(summary))

    def recent(self) -> list[dict]:
        with self._lock:
            return list(self._buf)


_accumulator = _Accumulator()


def recent_passes() -> list[dict]:
    """Pass records since the last emitted summary (at most 20)."""
    return _accumulator.recent()
