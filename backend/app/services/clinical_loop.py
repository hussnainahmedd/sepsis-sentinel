"""The clinical loop: simulator -> persistence -> risk -> alerts -> events.

One tick = one pass. Used identically for the 6-hour backfill at startup
and for live ticks, so the system a judge sees at t=0 was produced by
exactly the pipeline that keeps running afterwards.
"""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy.orm import Session

from app.alerts.engine import _UNSET, evaluate_alerts, serialize_alert
from app.core.config import settings
from app.models.tables import Alert, Patient, RiskPrediction
from app.services import risk_service, snapshots, v1_pipeline
from app.services import perf_diagnostics as perf
from app.services.backfill_buffer import BackfillBuffer
from app.simulator.engine import VirtualHospital

# Stage 3: last V1 clinical hour already pushed per patient over the WS
# stream. The database is the source of truth; this only suppresses
# repeated duplicate V1 payloads on ticks where no new hourly V1
# prediction exists. Keyed by patient id -> clinical_hour (None = none).
_last_v1_hour_sent: dict[int, int | None] = {}


def _v1_ws_state(session: Session, patient: Patient,
                 buffer: BackfillBuffer | None = None) -> dict | None:
    """V1 state to include in the patient.updated WS envelope, or None.

    Returns the latest V1 state only when a NEW hourly prediction landed
    since the last broadcast for this patient; otherwise None (the
    frontend keeps its last-known state). Absent key = "no change".

    `buffer`: optional BackfillBuffer. When provided, the latest V1 state
    is read from memory. None = query the database.
    """
    if buffer is not None:
        latest = buffer.get_v1_latest(patient.id)
    else:
        latest = v1_pipeline.latest_v1_state(session, patient.id)
    latest_hour = latest["clinical_hour"] if latest else None
    if latest_hour != _last_v1_hour_sent.get(patient.id):
        _last_v1_hour_sent[patient.id] = latest_hour
        return latest
    return None


def run_pass(session: Session, hospital: VirtualHospital,
             minutes: float, buffer: BackfillBuffer | None = None) -> list[dict]:
    """Advance simulation by `minutes`, evaluate every patient, and
    return WebSocket-ready event envelopes.

    `buffer`: optional BackfillBuffer for the backfill path. When provided,
    historical risk/observation queries are served from memory instead of
    the database. None = live simulation behavior (always query DB).
    """
    # Phase 4 Stage 3A: opt-in perf diagnostics. begin_pass/end_pass are
    # no-ops unless CLINICAL_PERF_DIAGNOSTICS=true. They never alter
    # clinical behavior — timing observation only.
    perf.begin_pass()
    try:
        events = _run_pass_inner(session, hospital, minutes, buffer=buffer)
    except Exception:
        perf.end_pass(ok=False)
        raise
    record = perf.end_pass(ok=True)
    if record is not None:
        # perf.update flows through the existing broadcast path like any
        # other event. Payload is aggregates only — no patient ids, SQL
        # text, parameters, or clinical values.
        sim_now = hospital.sim_now
        events.append({
            "type": "perf.update",
            "timestamp": sim_now,
            "patient_id": None,
            "payload": record,
        })
    return events


def _run_pass_inner(session: Session, hospital: VirtualHospital,
                    minutes: float, buffer: BackfillBuffer | None = None) -> list[dict]:
    """Timed body of run_pass. See run_pass for the contract."""
    with perf.phase("produce"):
        updates, transitions = hospital.produce(session, minutes, buffer=buffer)
    now = hospital.sim_now
    events: list[dict] = []
    # Stage 2 optimization: batch the 30m-ago risk lookups into one query.
    # Uses ROW_NUMBER() window function to get at most one row per patient
    # (the latest with timestamp <= ref). Bounded result: max 24 rows.
    # Tie-breaking: if two predictions share the same timestamp, the
    # database picks arbitrarily — this matches the original per-patient
    # query's behavior (ORDER BY timestamp DESC LIMIT 1), which had the
    # same ambiguity. No new tie-breaking rule introduced.
    # Only for live mode (buffer=None); backfill uses the buffer.
    # Phase 4 Stage 3A: time the three batched prefetches as one phase.
    _t_batch = perf.start("batch_prefetch")
    risk_30m_cache: dict[int, float | None] = {}
    if buffer is None and updates:
        from sqlalchemy import func
        ref = now - timedelta(minutes=30)
        patient_ids = [upd["db_id"] for upd in updates]
        # Subquery: rank predictions per patient by timestamp DESC
        ranked = (
            session.query(
                RiskPrediction.patient_id,
                RiskPrediction.risk_probability,
                func.row_number()
                .over(partition_by=RiskPrediction.patient_id,
                      order_by=RiskPrediction.timestamp.desc())
                .label("rn"),
            )
            .filter(RiskPrediction.patient_id.in_(patient_ids),
                    RiskPrediction.timestamp <= ref)
            .subquery()
        )
        # Select only the latest (rn=1) per patient
        rows = (
            session.query(ranked.c.patient_id, ranked.c.risk_probability)
            .filter(ranked.c.rn == 1)
            .all()
        )
        for pid, prob in rows:
            risk_30m_cache[pid] = prob
        # Patients with no history get None (matches original behavior)
        for pid in patient_ids:
            if pid not in risk_30m_cache:
                risk_30m_cache[pid] = None
    # Stage 2A optimization: batch patient SELECTs into one query.
    # For live mode (buffer=None), fetch all 24 patients upfront instead of
    # 24 individual session.get() calls. Uses a dict for O(1) lookup in the
    # loop below. Missing patients -> None (matches session.get behavior).
    # Only for live mode; backfill uses the buffer cache.
    patient_map: dict[int, Patient | None] = {}
    if buffer is None and updates:
        _pids = [upd["db_id"] for upd in updates]
        _rows = session.query(Patient).filter(Patient.id.in_(_pids)).all()
        _by_id = {p.id: p for p in _rows}
        for _pid in _pids:
            patient_map[_pid] = _by_id.get(_pid)  # None if missing
    # Stage 2B optimization: batch V1 scored-hours checks into one query.
    # For live mode, fetch all scored (patient_id, clinical_hour) pairs upfront
    # instead of 24 individual queries. Maps patient_id -> set of hours.
    # Only for live mode; backfill uses the buffer.
    v1_scored_map: dict[int, set[int]] = {}
    if buffer is None and updates and settings.risk_model_mode in ("parallel", "v1"):
        from app.models.tables import V1HourlyPrediction
        from app.services.v1_pipeline import V1_VERSION
        _vpids = [upd["db_id"] for upd in updates]
        # Initialize all patients with empty sets (handles no-history case)
        for _pid in _vpids:
            v1_scored_map[_pid] = set()
        _vrows = (
            session.query(V1HourlyPrediction.patient_id,
                          V1HourlyPrediction.clinical_hour)
            .filter(V1HourlyPrediction.patient_id.in_(_vpids),
                    V1HourlyPrediction.model_version == V1_VERSION)
            .all()
        )
        for _vpid, _hour in _vrows:
            v1_scored_map[_vpid].add(_hour)
    # Stage 3B Option A: batch previous-risk lookups into one query.
    # For live mode, fetch the latest risk prediction with timestamp < now
    # for all patients upfront instead of 24 individual queries. Uses
    # ROW_NUMBER() like Phase 3. Strict < excludes the just-inserted
    # prediction (timestamp == now); no risk-history writes occur between
    # this prefetch and evaluate_alerts() for the same patient.
    # Only for live mode; backfill uses the buffer.
    # Included in the batch_prefetch phase timing above.
    prev_risk_cache: dict[int, tuple[float, str] | None] = {}
    if buffer is None and updates:
        from sqlalchemy import func as _func
        _ppids = [upd["db_id"] for upd in updates]
        for _pid in _ppids:
            prev_risk_cache[_pid] = None  # None if no previous record
        _pranked = (
            session.query(
                RiskPrediction.patient_id,
                RiskPrediction.risk_probability,
                RiskPrediction.risk_level,
                _func.row_number()
                .over(partition_by=RiskPrediction.patient_id,
                      order_by=(RiskPrediction.timestamp.desc(),
                                RiskPrediction.id.desc()))
                .label("rn"),
            )
            .filter(RiskPrediction.patient_id.in_(_ppids),
                    RiskPrediction.timestamp < now)
            .subquery()
        )
        _prows = (
            session.query(_pranked.c.patient_id,
                          _pranked.c.risk_probability,
                          _pranked.c.risk_level)
            .filter(_pranked.c.rn == 1)
            .all()
        )
        for _ppid, _pprob, _plevel in _prows:
            prev_risk_cache[_ppid] = (_pprob, _plevel)
    # Stage 3B Option B: batch observation-window lookups into one query.
    # For live mode, fetch the 130-minute observation window for all patients
    # upfront instead of 24 individual queries. Must run after
    # hospital.produce() (which bulk-inserts this pass's observations with
    # timestamp == now) so the batch sees them in the same transaction.
    # Only for live mode; backfill uses the buffer.
    # Included in the batch_prefetch phase timing above.
    from app.models.tables import Observation as _Obs
    from app.services.risk_service import FEATURE_WINDOW_MINUTES as _FWM
    obs_window_map: dict[int, list] = {}
    if buffer is None and updates:
        from datetime import timedelta as _td
        _opids = [upd["db_id"] for upd in updates]
        for _pid in _opids:
            obs_window_map[_pid] = []  # empty if no history
        _orows = (
            session.query(_Obs)
            .filter(_Obs.patient_id.in_(_opids),
                    _Obs.timestamp <= now,
                    _Obs.timestamp >= now - _td(minutes=_FWM))
            .order_by(_Obs.patient_id, _Obs.timestamp, _Obs.id)
            .all()
        )
        for _r in _orows:
            obs_window_map[_r.patient_id].append(_r)
    # Stage 4 Candidate 1: batch autoresolve window queries into one query.
    # For live mode, fetch (timestamp, risk_probability) for all patients with
    # timestamp >= window_start. The current pass's predictions are flushed
    # AFTER this batch runs, so the caller appends them in-loop (see below).
    # Only for live mode; backfill uses the buffer.
    # Included in the batch_prefetch phase timing above.
    autoresolve_map: dict[int, list[tuple]] = {}
    if buffer is None and updates:
        _ar_window_start = now - timedelta(
            minutes=settings.alert_rules.auto_resolve_minutes)
        _apids = [upd["db_id"] for upd in updates]
        for _pid in _apids:
            autoresolve_map[_pid] = []  # empty if no history in window
        _arows = (
            session.query(RiskPrediction.patient_id,
                          RiskPrediction.timestamp,
                          RiskPrediction.risk_probability)
            .filter(RiskPrediction.patient_id.in_(_apids),
                    RiskPrediction.timestamp >= _ar_window_start)
            .all()
        )
        for _apid, _ats, _aprob in _arows:
            autoresolve_map[_apid].append((_ats, _aprob))
    perf.stop("batch_prefetch", _t_batch)
    # Turnover transitions -> additive WebSocket events. The frontend store
    # handles patient.admitted / patient.discharged; alert.resolved keeps the
    # alert board honest for discharge-resolved alerts.
    for t in transitions:
        if t["kind"] == "discharged":
            events.append({
                "type": "patient.discharged", "timestamp": now,
                "patient_id": t["display_id"],
                "payload": {"display_id": t["display_id"], "bed": t["bed"]},
            })
        elif t["kind"] == "admitted":
            new_patient = session.get(Patient, t["db_id"])
            events.append({
                "type": "patient.admitted", "timestamp": now,
                "patient_id": t["display_id"],
                "payload": snapshots.patient_snapshot(session, new_patient),
            })
        elif t["kind"] == "alert_resolved":
            alert = session.get(Alert, t["alert_id"])
            pat = session.get(Patient, t["db_id"])
            events.append({
                "type": "alert.resolved", "timestamp": now,
                "patient_id": t["display_id"],
                "payload": serialize_alert(alert, pat),
            })

    _t_patients = perf.start("patients")
    for upd in updates:
        # Patient metadata cache (Step 3): use buffered Patient if available.
        # The cache is populated at backfill start and on turnover; discharged
        # patients are removed. None = fall back to DB query.
        if buffer is not None:
            patient = buffer.get_patient(upd["db_id"])
            if patient is None:
                patient = session.get(Patient, upd["db_id"])
                if patient is not None:
                    buffer.cache_patient(upd["db_id"], patient)
        elif upd["db_id"] in patient_map:
            # Stage 2A: use batched prefetch (live mode)
            patient = patient_map[upd["db_id"]]
        else:
            patient = session.get(Patient, upd["db_id"])
        if patient is None:
            continue
        # Stage 2: frozen V1 hourly scoring. Gated by RISK_MODEL_MODE:
        # "demo" (default) skips V1 entirely; "parallel"/"v1" score each
        # completed clinical hour idempotently. V1 never runs per-tick —
        # score_due_hours no-ops once the current hour is scored.
        # ("v1" currently mirrors "parallel"; true V1-driven UI cutover
        # is Stage 3 work.)
        v1_state: dict | None = None
        if settings.risk_model_mode in ("parallel", "v1"):
            _t_v1 = perf.start("v1")
            # Stage 2B: pass batched scored-hours set if available
            _scored = v1_scored_map.get(patient.id) if buffer is None else None
            for alert_event in v1_pipeline.score_due_hours(session, patient, now,
                                                           buffer=buffer,
                                                           scored_hours=_scored):
                alert = alert_event["alert"]
                events.append({
                    "type": alert_event["type"], "timestamp": now,
                    "patient_id": patient.display_id,
                    "payload": serialize_alert(alert, patient),
                })
            # Stage 3: push V1 state over the existing patient.updated
            # envelope, but only when a NEW hourly prediction landed —
            # the frontend keeps its last-known V1 state otherwise.
            v1_state = _v1_ws_state(session, patient, buffer=buffer)
            perf.stop("v1", _t_v1)
        # Stage 3B Option B: pass batched observations if available.
        # For buffer mode or when batching is disabled, call without
        # prefetched_obs (defaults to _UNSET -> queries as before).
        if buffer is None and patient.id in obs_window_map:
            evaluation = risk_service.evaluate_patient(session, patient, now,
                                                         buffer=buffer,
                                                         prefetched_obs=obs_window_map[patient.id])
        else:
            evaluation = risk_service.evaluate_patient(session, patient, now,
                                                         buffer=buffer)
        # Record in buffer (goes to pending; merged on commit).
        # Must happen after evaluate_patient flushes so the timestamp is set.
        if buffer is not None:
            buffer.add_risk(patient.id, now, evaluation["risk"],
                            evaluation["level"])
        # Stage 2: use batched cache for live mode; query for backfill mode
        if buffer is None:
            risk_prev = risk_30m_cache.get(patient.id)
        else:
            risk_prev = risk_service.risk_30m_ago(session, patient.id, now,
                                                  buffer=buffer)
        trend = evaluation["risk"] - risk_prev if risk_prev is not None else 0.0
        if trend >= 8:
            trend_dir = "rapidly_rising"
        elif trend >= 2:
            trend_dir = "rising"
        elif trend <= -2:
            trend_dir = "falling"
        else:
            trend_dir = "stable"

        payload = {
            "display_id": patient.display_id,
            "bed": patient.bed,
            "unit": patient.unit,
            "vitals": {**upd["vitals"], "measured_at": upd["measured_at"]},
            "data_quality": upd["data_quality"],
            "labs": upd["labs"],
            "risk": evaluation["risk"],
            "risk_level": evaluation["level"],
            "risk_trend": round(trend, 1),
            "trend_direction": trend_dir,
            "contributors": evaluation["contributors"],
            "last_update": now,
        }
        # Stage 3: v1 key present only when a new hourly V1 prediction
        # landed this pass; absent = "no change, keep existing state".
        if v1_state is not None:
            payload["v1"] = v1_state
        events.append({
            "type": "patient.updated", "timestamp": now,
            "patient_id": patient.display_id, "payload": payload,
        })

        # Stage 3B Option A: pass batched prev-risk tuple if available.
        # For buffer mode, evaluate_alerts uses the buffer (prev_data=_UNSET).
        _prev = prev_risk_cache.get(patient.id, _UNSET) if buffer is None else _UNSET
        # Stage 4 Candidate 1: pass batched autoresolve data with current
        # prediction appended (it was flushed after the batch ran).
        # For buffer mode, evaluate_alerts uses the buffer.
        if buffer is None and patient.id in autoresolve_map:
            _ar_data = autoresolve_map[patient.id] + [(now, evaluation["risk"])]
        else:
            _ar_data = _UNSET
        for alert_event in evaluate_alerts(session, patient, evaluation, now,
                                             risk_30m_ago_value=risk_prev,
                                             prev_data=_prev,
                                             autoresolve_data=_ar_data,
                                             buffer=buffer):
            alert = alert_event["alert"]
            events.append({
                "type": alert_event["type"], "timestamp": now,
                "patient_id": patient.display_id,
                "payload": serialize_alert(alert, patient),
            })
    perf.stop("patients", _t_patients)
    try:
        with perf.phase("commit"):
            session.commit()
    except Exception:
        # Roll back buffer pending state to match DB rollback.
        # Without this, the buffer would contain data that was never committed.
        if buffer is not None:
            buffer.rollback_pass()
        raise
    if buffer is not None:
        buffer.commit_pass(now)
    return events


def run_backfill(session: Session, hospital: VirtualHospital,
                 total_minutes: float = 360.0, step_minutes: float = 5.0,
                 progress_cb=None) -> None:
    """Run the 6h history backfill. progress_cb(completed, total) fires
    after each pass when given — used by the reset worker to publish
    backfill progress; None keeps the historical call signature.

    Creates a BackfillBuffer scoped to this backfill operation. The buffer
    is destroyed afterwards (never reused across resets).
    """
    buffer = BackfillBuffer()
    try:
        steps = int(total_minutes / step_minutes)
        for i in range(steps):
            run_pass(session, hospital, step_minutes, buffer=buffer)
            if progress_cb is not None:
                progress_cb(i + 1, steps)
    finally:
        buffer.clear()
