"""Stage-2 tests: hourly clinical-time V1 inference + locked persistence policy.

Covers A–Q of the Stage-2 contract. The frozen-model unit tests (A–K of
Stage 1) live in test_v1_integration.py; the DEMO regression (O) is the
full existing suite, run together at the end.
"""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core import config as config_module
from app.database.db import Base
from app.models import tables as _tables  # noqa: F401  (register models)
from app.models.tables import Alert, Observation, Patient, V1HourlyPrediction
from app.services import v1_pipeline as vp

T0 = datetime(2026, 1, 1, 6, 0, 0)  # patient.created_at (live start)
ADMISSION = T0 - timedelta(hours=6)  # clinical admission (monitoring start)

VITALS = ["heart_rate", "respiratory_rate", "systolic_bp", "diastolic_bp",
          "mean_arterial_pressure", "spo2", "temperature"]


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    yield session
    session.close()


@pytest.fixture(autouse=True)
def parallel_mode(monkeypatch):
    monkeypatch.setattr(config_module.settings, "risk_model_mode", "parallel")


def make_patient(session, display_id="P-T1", age_group="60–69", sex="M"):
    p = Patient(display_id=display_id, bed="ICU-01", unit="ICU",
                age_group=age_group, sex=sex, scenario="stable",
                status="MONITORING", created_at=T0)
    session.add(p)
    session.flush()
    return p


def seed_vitals(session, patient, hours, values, tick_min=2):
    """Seed VALID vitals every tick_min for `hours` clinical hours.

    values: dict sim_name -> constant value (or list per hour).
    """
    t = ADMISSION
    end = ADMISSION + timedelta(hours=hours)
    while t < end:
        h = int((t - ADMISSION).total_seconds() // 3600)
        for name in VITALS:
            v = values[name]
            val = v[h] if isinstance(v, list) else v
            session.add(Observation(
                patient_id=patient.id, timestamp=t, measurement_type=name,
                value=float(val), unit="x", source="TEST", quality="VALID"))
        t += timedelta(minutes=tick_min)
    session.flush()


def stub_predictor(scores):
    """Canned (raw_score, calibrated) per successive hourly call."""
    state = {"n": 0}

    def _predict(vector):
        i = min(state["n"], len(scores) - 1)
        state["n"] += 1
        raw = scores[i]
        return (float(raw), float(raw) * 0.05)

    return _predict


def v1_rows(session, patient):
    return (
        session.query(V1HourlyPrediction)
        .filter_by(patient_id=patient.id)
        .order_by(V1HourlyPrediction.clinical_hour)
        .all()
    )


def v1_alerts(session, patient):
    return (
        session.query(Alert)
        .filter(Alert.patient_id == patient.id,
                Alert.trigger_reason.like("V1_PERSISTENT_RISK%"))
        .all()
    )


def const_vitals(v=80.0):
    return {name: v for name in VITALS}


# ---------------------------------------------------------------------------
# Policy unit tests (pure function)
# ---------------------------------------------------------------------------
class TestPolicyUnit:
    def test_negative_hour(self):
        s = vp.apply_policy(None, 0.42)
        assert s == {"threshold_positive": False,
                     "consecutive_positive_hours": 0,
                     "elevated_state": False,
                     "persistent_alert_state": False}

    def test_first_crossing(self):
        s = vp.apply_policy(None, 0.79)
        assert s["threshold_positive"] is True
        assert s["consecutive_positive_hours"] == 1
        assert s["elevated_state"] is True
        assert s["persistent_alert_state"] is False

    def test_second_consecutive(self):
        class Prev:
            threshold_positive = True
            consecutive_positive_hours = 1
        s = vp.apply_policy(Prev(), 0.72)
        assert s["consecutive_positive_hours"] == 2
        assert s["persistent_alert_state"] is True

    def test_broken_streak_resets(self):
        class Prev:
            threshold_positive = True
            consecutive_positive_hours = 1
        s = vp.apply_policy(Prev(), 0.45)
        assert s["consecutive_positive_hours"] == 0
        assert s["persistent_alert_state"] is False

    def test_gap_resets(self):
        # previous hour missing => not consecutive
        s = vp.apply_policy(None, 0.79)
        assert s["consecutive_positive_hours"] == 1


# ---------------------------------------------------------------------------
# A. Hourly bucketing — many ticks, one prediction per hour
# ---------------------------------------------------------------------------
def test_a_hourly_bucketing_one_prediction_per_hour(db):
    p = make_patient(db)
    seed_vitals(db, p, hours=3, values=const_vitals(80.0), tick_min=2)
    sim_now = ADMISSION + timedelta(hours=3, minutes=1)
    events = vp.score_due_hours(db, p, sim_now, predictor=stub_predictor([0.3]))
    rows = v1_rows(db, p)
    assert [r.clinical_hour for r in rows] == [0, 1, 2]
    assert len(events) == 0  # no alerts below threshold


# ---------------------------------------------------------------------------
# B. Simulation-speed independence
# ---------------------------------------------------------------------------
def test_b_speed_independence(db):
    p1 = make_patient(db, "P-S1")
    p2 = make_patient(db, "P-S2")
    # Same hourly values, different tick spacing (2 min vs 4 min).
    seed_vitals(db, p1, hours=2, values=const_vitals(80.0), tick_min=2)
    seed_vitals(db, p2, hours=2, values=const_vitals(80.0), tick_min=4)
    sim_now = ADMISSION + timedelta(hours=2, minutes=1)
    vp.score_due_hours(db, p1, sim_now, predictor=stub_predictor([0.3]))
    vp.score_due_hours(db, p2, sim_now, predictor=stub_predictor([0.3]))
    r1, r2 = v1_rows(db, p1), v1_rows(db, p2)
    assert [r.clinical_hour for r in r1] == [r.clinical_hour for r in r2] == [0, 1]
    assert [r.raw_score for r in r1] == [r.raw_score for r in r2]


# ---------------------------------------------------------------------------
# C. First threshold crossing
# ---------------------------------------------------------------------------
def test_c_first_crossing_elevated_not_persistent(db):
    p = make_patient(db)
    seed_vitals(db, p, hours=2, values=const_vitals(80.0))
    vp.score_due_hours(db, p, ADMISSION + timedelta(hours=2, minutes=1),
                       predictor=stub_predictor([0.42, 0.79]))
    rows = v1_rows(db, p)
    assert rows[0].consecutive_positive_hours == 0
    assert rows[0].elevated_state is False
    r1 = rows[1]
    assert r1.threshold_positive is True
    assert r1.consecutive_positive_hours == 1
    assert r1.elevated_state is True
    assert r1.persistent_alert_state is False
    assert v1_alerts(db, p) == []


# ---------------------------------------------------------------------------
# D. Second consecutive crossing -> persistent alert
# ---------------------------------------------------------------------------
def test_d_second_consecutive_persistent_alert(db):
    p = make_patient(db)
    seed_vitals(db, p, hours=3, values=const_vitals(80.0))
    events = vp.score_due_hours(
        db, p, ADMISSION + timedelta(hours=3, minutes=1),
        predictor=stub_predictor([0.42, 0.79, 0.72]))
    rows = v1_rows(db, p)
    assert rows[2].consecutive_positive_hours == 2
    assert rows[2].persistent_alert_state is True
    alerts = v1_alerts(db, p)
    assert len(alerts) == 1
    a = alerts[0]
    assert a.trigger_reason.startswith("V1_PERSISTENT_RISK")
    assert a.severity == "HIGH"
    assert a.status == "NEW"
    assert "Research Prototype" in a.trigger_reason
    assert "60% sepsis probability" not in a.trigger_reason.lower()
    assert any(e["type"] == "alert.created" for e in events)


# ---------------------------------------------------------------------------
# E. Broken persistence resets
# ---------------------------------------------------------------------------
def test_e_broken_persistence_no_alert(db):
    p = make_patient(db)
    seed_vitals(db, p, hours=2, values=const_vitals(80.0))
    vp.score_due_hours(db, p, ADMISSION + timedelta(hours=2, minutes=1),
                       predictor=stub_predictor([0.79, 0.45]))
    rows = v1_rows(db, p)
    assert rows[1].consecutive_positive_hours == 0
    assert rows[1].persistent_alert_state is False
    assert v1_alerts(db, p) == []


# ---------------------------------------------------------------------------
# F. Non-consecutive positives must not trigger
# ---------------------------------------------------------------------------
def test_f_non_consecutive_no_persistent_alert(db):
    p = make_patient(db)
    seed_vitals(db, p, hours=3, values=const_vitals(80.0))
    vp.score_due_hours(db, p, ADMISSION + timedelta(hours=3, minutes=1),
                       predictor=stub_predictor([0.79, 0.45, 0.79]))
    rows = v1_rows(db, p)
    assert rows[2].consecutive_positive_hours == 1
    assert rows[2].persistent_alert_state is False
    assert v1_alerts(db, p) == []


# ---------------------------------------------------------------------------
# G. Duplicate execution -> one prediction
# ---------------------------------------------------------------------------
def test_g_idempotent_rescoring(db):
    p = make_patient(db)
    seed_vitals(db, p, hours=2, values=const_vitals(80.0))
    sim_now = ADMISSION + timedelta(hours=2, minutes=1)
    vp.score_due_hours(db, p, sim_now, predictor=stub_predictor([0.3]))
    vp.score_due_hours(db, p, sim_now, predictor=stub_predictor([0.9]))
    vp.score_due_hours(db, p, sim_now, predictor=stub_predictor([0.9]))
    rows = v1_rows(db, p)
    assert len(rows) == 2
    assert rows[0].raw_score == 0.3  # first write wins


# ---------------------------------------------------------------------------
# H. Restart recovery from persisted rows
# ---------------------------------------------------------------------------
def test_h_restart_recovers_counter(db):
    p = make_patient(db)
    seed_vitals(db, p, hours=2, values=const_vitals(80.0))
    vp.score_due_hours(db, p, ADMISSION + timedelta(hours=1, minutes=1),
                       predictor=stub_predictor([0.79]))
    # "restart": brand-new session on the same database; the pipeline
    # keeps no in-memory state, so the counter must rebuild from rows.
    engine = db.get_bind()
    from sqlalchemy.orm import sessionmaker
    db2 = sessionmaker(bind=engine)()
    p2 = db2.query(Patient).filter_by(display_id="P-T1").one()
    vp.score_due_hours(db2, p2, ADMISSION + timedelta(hours=2, minutes=1),
                       predictor=stub_predictor([0.72]))
    rows = v1_rows(db2, p2)
    assert rows[1].consecutive_positive_hours == 2
    assert rows[1].persistent_alert_state is True
    assert len(v1_alerts(db2, p2)) == 1
    db2.close()


# ---------------------------------------------------------------------------
# I. Pause/resume — wall time without clinical time creates nothing
# ---------------------------------------------------------------------------
def test_i_pause_creates_no_clinical_hours(db):
    p = make_patient(db)
    seed_vitals(db, p, hours=2, values=const_vitals(80.0))
    sim_now = ADMISSION + timedelta(hours=2, minutes=1)
    vp.score_due_hours(db, p, sim_now, predictor=stub_predictor([0.3]))
    # 20 wall minutes pass with sim_now frozen (paused): no new hours.
    vp.score_due_hours(db, p, sim_now, predictor=stub_predictor([0.9]))
    assert len(v1_rows(db, p)) == 2


# ---------------------------------------------------------------------------
# J. Threshold uses raw_score only
# ---------------------------------------------------------------------------
def test_j_threshold_uses_raw_score_only(db):
    p = make_patient(db, "P-J1")
    q = make_patient(db, "P-J2")
    seed_vitals(db, p, hours=1, values=const_vitals(80.0))
    seed_vitals(db, q, hours=1, values=const_vitals(80.0))
    sim_now = ADMISSION + timedelta(hours=1, minutes=1)
    # raw above threshold, calibrated below it -> still positive
    vp.score_due_hours(db, p, sim_now, predictor=lambda v: (0.61, 0.50))
    # raw below threshold, calibrated above it -> still negative
    vp.score_due_hours(db, q, sim_now, predictor=lambda v: (0.59, 0.99))
    assert v1_rows(db, p)[0].threshold_positive is True
    assert v1_rows(db, q)[0].threshold_positive is False


# ---------------------------------------------------------------------------
# K. Calibration invariant (adapter path)
# ---------------------------------------------------------------------------
def test_k_calibration_invariant():
    from app.ml.v1_adapter import get_v1_adapter
    cal = get_v1_adapter()._calibrator
    got = float(cal.predict_proba([[0.60]])[0, 1])
    assert abs(got - 0.03232222016740531) < 1e-9


# ---------------------------------------------------------------------------
# L. Raw and calibrated stored separately
# ---------------------------------------------------------------------------
def test_l_separate_storage(db):
    p = make_patient(db)
    seed_vitals(db, p, hours=1, values=const_vitals(80.0))
    vp.score_due_hours(db, p, ADMISSION + timedelta(hours=1, minutes=1),
                       predictor=lambda v: (0.79, 0.0323))
    r = v1_rows(db, p)[0]
    assert r.raw_score == 0.79
    assert r.calibrated_probability == 0.0323
    assert r.raw_score != r.calibrated_probability


# ---------------------------------------------------------------------------
# M. Unavailable Challenge predictors stay NaN
# ---------------------------------------------------------------------------
def test_m_missing_raw_features_stay_nan(db):
    import math

    from app.ml.v1_adapter import get_v1_adapter
    from app.services.v1_features import build_v1_feature_vector, simulator_context
    p = make_patient(db)
    seed_vitals(db, p, hours=2, values=const_vitals(80.0))
    rows = vp.build_hourly_rows(db, p, ADMISSION, 1)
    ctx, _ = simulator_context(
        p.age_group, p.sex, vp.hour_boundary(ADMISSION, 1), ADMISSION)
    vec = build_v1_feature_vector(rows, ctx, get_v1_adapter().feature_columns)
    assert math.isnan(vec["EtCO2"])       # not supplied by simulator
    assert math.isnan(vec["Unit1"])       # unresolved by design
    assert vec["HR"] == 80.0              # supplied -> present


# ---------------------------------------------------------------------------
# N. ICULOS advances with clinical time
# ---------------------------------------------------------------------------
def test_n_iculos_clinical_time(db):
    p = make_patient(db)
    seed_vitals(db, p, hours=3, values=const_vitals(80.0))
    rows = vp.build_hourly_rows(db, p, ADMISSION, 2)
    assert [r["iculos"] for r in rows] == [1.0, 2.0, 3.0]
    # admission derivation is stable and clinical, not wall-clock
    assert vp.admission_time_for(p) == ADMISSION
    assert vp.clinical_hour_index(ADMISSION, ADMISSION + timedelta(hours=2, minutes=30)) == 2


# ---------------------------------------------------------------------------
# P. Default mode remains DEMO
# ---------------------------------------------------------------------------
def test_p_default_mode_is_demo(monkeypatch):
    monkeypatch.delenv("RISK_MODEL_MODE", raising=False)
    # Fresh Settings (not the live singleton) must default to demo.
    from app.core.config import Settings
    assert Settings().risk_model_mode == "demo"


def test_p_demo_mode_scores_nothing(db, monkeypatch):
    monkeypatch.setattr(config_module.settings, "risk_model_mode", "demo")
    p = make_patient(db)
    seed_vitals(db, p, hours=2, values=const_vitals(80.0))
    events = vp.score_due_hours(db, p, ADMISSION + timedelta(hours=2, minutes=1),
                                predictor=stub_predictor([0.9]))
    assert events == []
    assert v1_rows(db, p) == []


# ---------------------------------------------------------------------------
# Q. Parallel mode: V1 persists without replacing DEMO
# ---------------------------------------------------------------------------
def test_q_parallel_mode_keeps_demo(db):
    from app.services import risk_service
    p = make_patient(db)
    seed_vitals(db, p, hours=3, values=const_vitals(80.0))
    sim_now = ADMISSION + timedelta(hours=3, minutes=1)
    vp.score_due_hours(db, p, sim_now, predictor=stub_predictor([0.3]))
    evaluation = risk_service.evaluate_patient(db, p, sim_now)
    assert len(v1_rows(db, p)) == 3
    assert evaluation["model_version"] == "DEMO-RISK-v1"
    assert "risk" in evaluation


# ---------------------------------------------------------------------------
# Alert lifecycle: no duplicate alerts; resolution on signal clear
# ---------------------------------------------------------------------------
def test_no_duplicate_v1_alerts_on_rerun(db):
    p = make_patient(db)
    seed_vitals(db, p, hours=3, values=const_vitals(80.0))
    sim_now = ADMISSION + timedelta(hours=3, minutes=1)
    vp.score_due_hours(db, p, sim_now, predictor=stub_predictor([0.79, 0.81, 0.83]))
    vp.score_due_hours(db, p, sim_now, predictor=stub_predictor([0.79, 0.81, 0.83]))
    assert len(v1_alerts(db, p)) == 1


def test_v1_alert_resolves_when_signal_clears(db):
    p = make_patient(db)
    seed_vitals(db, p, hours=3, values=const_vitals(80.0))
    vp.score_due_hours(db, p, ADMISSION + timedelta(hours=2, minutes=1),
                       predictor=stub_predictor([0.79, 0.81]))
    assert v1_alerts(db, p)[0].status == "NEW"
    events = vp.score_due_hours(db, p, ADMISSION + timedelta(hours=3, minutes=1),
                                predictor=stub_predictor([0.20]))
    assert v1_alerts(db, p)[0].status == "RESOLVED"
    assert any(e["type"] == "alert.resolved" for e in events)


# ---------------------------------------------------------------------------
# R. IntegrityError on V1 insert must be LOGGED, never silently swallowed
# ---------------------------------------------------------------------------
def test_r_v1_insert_integrity_error_is_logged(db, caplog, monkeypatch):
    """Regression (production 2026-10-07): V1 inserts were failing silently.

    The savepoint-guarded insert in score_due_hours catches IntegrityError
    for idempotent rescoring. If the insert fails for a REAL reason, the
    failure must be logged with patient/hour/version/error context instead
    of vanishing. Behavior is otherwise unchanged: skip, no raise.
    """
    import logging

    from sqlalchemy.exc import IntegrityError
    from sqlalchemy.orm import Session as SASession

    p = make_patient(db)
    seed_vitals(db, p, hours=1, values=const_vitals(80.0))

    real_flush = SASession.flush

    def boom_flush(self):
        if any(isinstance(o, V1HourlyPrediction) for o in self.new):
            raise IntegrityError(
                "INSERT INTO v1_hourly_predictions",
                {},
                Exception(
                    'duplicate key value violates unique constraint '
                    '"uq_v1_pred_patient_hour_version"'
                ),
            )
        return real_flush(self)

    monkeypatch.setattr(SASession, "flush", boom_flush)

    with caplog.at_level(logging.WARNING, logger="sepsis.v1"):
        events = vp.score_due_hours(
            db, p, ADMISSION + timedelta(hours=1, minutes=1),
            predictor=stub_predictor([0.79]),
        )

    assert events == []            # unchanged behavior: skip, do not raise
    assert v1_rows(db, p) == []    # nothing persisted

    recs = [r for r in caplog.records if r.name == "sepsis.v1"]
    assert len(recs) == 1          # exactly one log record per failed hour
    msg = recs[0].getMessage()
    assert f"patient_id={p.id}" in msg
    assert "clinical_hour=0" in msg
    assert f"model_version={vp.V1_VERSION}" in msg
    assert "uq_v1_pred_patient_hour_version" in msg


# ---------------------------------------------------------------------------
# S. Bounded backfill: at most MAX_V1_DUE_HOURS_PER_PASS due hours per pass
# ---------------------------------------------------------------------------
def test_s_v1_backlog_bounded_per_pass_oldest_first(db):
    """A backlog larger than the per-pass cap drains oldest-first over passes.

    Regression for the production incident (2026-10-07): an unbounded `due`
    list made one clinical pass hold thousands of predictions in a single
    transaction that never committed before the process was terminated, so
    v1_hourly_predictions stayed empty forever. Bounding per-pass work lets
    each pass commit promptly while the backlog drains over successive passes.
    """
    p = make_patient(db)
    seed_vitals(db, p, hours=10, values=const_vitals(80.0))
    sim_now = ADMISSION + timedelta(hours=10, minutes=1)  # 10 due hours: 0..9

    # Pass 1: only the oldest MAX_V1_DUE_HOURS_PER_PASS hours are scored.
    vp.score_due_hours(db, p, sim_now, predictor=stub_predictor([0.79]))
    pass1_hours = sorted(r.clinical_hour for r in v1_rows(db, p))
    assert pass1_hours == [0, 1, 2, 3, 4, 5]
    # Policy engaged within the batch: hour 0 ELEVATED, hours 1-5 PERSISTENT.
    rows1 = {r.clinical_hour: r for r in v1_rows(db, p)}
    assert rows1[0].elevated_state is True and rows1[0].persistent_alert_state is False
    assert all(rows1[h].persistent_alert_state is True for h in range(1, 6))

    # Commit like the production outer commit; the second pass must observe
    # the committed rows through the `scored` pre-check (fresh-session semantics).
    db.commit()
    db.expire_all()

    # Pass 2: the remaining hours drain; nothing is re-scored.
    vp.score_due_hours(db, p, sim_now, predictor=stub_predictor([0.79]))
    all_hours = sorted(r.clinical_hour for r in v1_rows(db, p))
    assert all_hours == list(range(10))
    rows2 = {r.clinical_hour: r for r in v1_rows(db, p)}
    # ELEVATED -> PERSISTENT continuity across the batch boundary: hour 6
    # continues hour 5's committed streak (consecutive_positive_hours 6 -> 7).
    assert rows2[6].consecutive_positive_hours == 7
    assert rows2[6].persistent_alert_state is True
