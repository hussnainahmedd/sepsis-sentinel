"""Patient turnover: discharge/admission lifecycle, reset V1 cleanup, rehydrate."""
from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api.simulation import _reset_database
from app.database.db import Base
from app.models.tables import Alert, Observation, Patient, V1HourlyPrediction
from app.services import clinical_loop
from app.services.v1_pipeline import admission_time_for
from app.simulator.engine import VirtualHospital

T0 = datetime(2026, 10, 2, 6, 0, 0)


@pytest.fixture()
def session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    yield s
    s.close()


def seeded(session) -> VirtualHospital:
    h = VirtualHospital()
    h.seed(session, T0)
    return h


def _force_due(h: VirtualHospital, *displays: str) -> None:
    for d in displays:
        h.patients[d].discharge_at = h.sim_now - timedelta(minutes=1)


def _admit_until(h, session, limit=120):
    """Run ticks until at least one admission lands (bed turnover delay)."""
    for _ in range(limit):
        _, transitions = h.produce(session, 5)
        adm = [t for t in transitions if t["kind"] == "admitted"]
        if adm:
            return adm
    raise AssertionError("no admission within tick limit")


# -- reset V1 FK cleanup ----------------------------------------------------

def test_reset_database_clears_v1_predictions(session):
    h = seeded(session)
    p = session.query(Patient).filter_by(display_id="P-1051").one()
    session.add(V1HourlyPrediction(
        patient_id=p.id, clinical_hour=0,
        clinical_timestamp=datetime(2026, 10, 2, 1, 0, 0),
        raw_score=0.7, calibrated_probability=0.05,
        threshold_positive=True, consecutive_positive_hours=1,
        elevated_state=True, persistent_alert_state=False))
    session.commit()
    assert session.query(V1HourlyPrediction).count() == 1
    # Regression: this used to blow up on the patients FK once V1 rows exist.
    _reset_database(session)
    assert session.query(V1HourlyPrediction).count() == 0
    assert session.query(Patient).count() == 0


# -- discharge ---------------------------------------------------------------

def test_discharge_marks_row_frees_bed_no_delete(session):
    h = seeded(session)
    _force_due(h, "P-1051")
    _, transitions = h.produce(session, 5)
    kinds = [t["kind"] for t in transitions]
    assert kinds == ["discharged"]
    assert "P-1051" not in h.patients
    row = session.query(Patient).filter_by(display_id="P-1051").one()
    assert row.status == "DISCHARGED"
    assert row.discharged_at is not None
    # Bed is freed for future readmission (after turnover delay).
    assert row.bed in h._free_beds
    # History preserved: row not deleted.
    assert session.query(Patient).filter_by(display_id="P-1051").count() == 1


def test_discharge_capped_at_two_per_pass(session):
    h = seeded(session)
    _force_due(h, "P-1051", "P-1078", "P-1104")
    _, transitions = h.produce(session, 5)
    discharged = [t for t in transitions if t["kind"] == "discharged"]
    assert len(discharged) == 2
    assert len(h.patients) == 22
    # Third patient still waiting next pass.
    _, transitions2 = h.produce(session, 5)
    discharged2 = [t for t in transitions2 if t["kind"] == "discharged"]
    assert len(discharged2) == 1
    assert len(h.patients) == 21


def test_active_alert_blocks_discharge(session):
    h = seeded(session)
    p = session.query(Patient).filter_by(display_id="P-1051").one()
    session.add(Alert(patient_id=p.id, created_at=h.sim_now,
                      severity="HIGH", risk_probability=80.0,
                      previous_risk=50.0, trigger_reason="test",
                      status="NEW"))
    session.commit()
    _force_due(h, "P-1051")
    _, transitions = h.produce(session, 5)
    assert transitions == []
    assert "P-1051" in h.patients
    assert session.query(Patient).filter_by(display_id="P-1051").one().status == "MONITORING"


def test_incomplete_deterioration_never_discharged(session):
    h = seeded(session)
    sim = h.patients["P-1047"]  # gradual_deterioration showcase
    assert sim.scenario_elapsed < sim.duration_min
    sim.discharge_at = h.sim_now - timedelta(minutes=1)
    _, transitions = h.produce(session, 5)
    assert transitions == []
    assert "P-1047" in h.patients


def test_discharge_resolves_active_alerts_with_events(session):
    h = seeded(session)
    p = session.query(Patient).filter_by(display_id="P-1051").one()
    # ACKNOWLEDGED is active too; NEW would block discharge, so use a
    # scenario where the alert exists but discharge is still due: resolve
    # path is exercised via direct _discharge_patient.
    session.add(Alert(patient_id=p.id, created_at=h.sim_now,
                      severity="MODERATE", risk_probability=60.0,
                      previous_risk=40.0, trigger_reason="test",
                      status="ACKNOWLEDGED"))
    session.commit()
    # ACKNOWLEDGED blocks discharge per _discharge_due; bypass the guard to
    # test the resolution mechanics directly.
    sim = h.patients["P-1051"]
    transitions: list = []
    h._discharge_patient(session, sim, h.sim_now, transitions)
    kinds = [t["kind"] for t in transitions]
    assert "alert_resolved" in kinds and "discharged" in kinds
    alert = session.query(Alert).filter_by(patient_id=p.id).one()
    assert alert.status == "RESOLVED" and alert.resolved_at is not None


# -- admission ----------------------------------------------------------------

def test_admission_is_fresh_patient(session):
    h = seeded(session)
    old = session.query(Patient).filter_by(display_id="P-1051").one()
    old_id, old_bed = old.id, old.bed
    _force_due(h, "P-1051")
    h.produce(session, 5)
    adm = _admit_until(h, session)
    assert len(adm) == 1
    new = session.query(Patient).filter_by(display_id=adm[0]["display_id"]).one()
    # New database identity, truthful timestamps, same bed recycled.
    assert new.id != old_id
    assert new.status == "MONITORING"
    assert new.bed == old_bed
    assert new.created_at == new.admitted_at
    assert new.discharged_at is None
    # ICULOS restarts: admission_time_for uses the explicit timestamp.
    assert admission_time_for(new) == new.admitted_at
    # Fresh simulation state present in the live dict (a few ticks may have
    # elapsed since the admission tick inside _admit_until).
    sim = h.patients[new.display_id]
    assert sim.scenario_elapsed < 60.0
    assert sim.db_id == new.id
    # No inheritance: no V1 rows, no alerts, only this admission's observations.
    assert session.query(V1HourlyPrediction).filter_by(patient_id=new.id).count() == 0
    assert session.query(Alert).filter_by(patient_id=new.id).count() == 0
    assert session.query(Observation).filter_by(patient_id=new.id).count() > 0
    # New patient is scored in the same tick it was admitted.
    # (updates include it because admission precedes the physiology loop.)


def test_no_v1_history_inheritance(session):
    h = seeded(session)
    old = session.query(Patient).filter_by(display_id="P-1051").one()
    session.add(V1HourlyPrediction(
        patient_id=old.id, clinical_hour=5,
        clinical_timestamp=datetime(2026, 10, 2, 6, 0, 0),
        raw_score=0.75, calibrated_probability=0.06,
        threshold_positive=True, consecutive_positive_hours=2,
        elevated_state=True, persistent_alert_state=True))
    session.commit()
    _force_due(h, "P-1051")
    h.produce(session, 5)
    adm = _admit_until(h, session)
    new = session.query(Patient).filter_by(display_id=adm[0]["display_id"]).one()
    # Old patient's V1 history intact; new patient starts clean.
    assert session.query(V1HourlyPrediction).filter_by(patient_id=old.id).count() == 1
    assert session.query(V1HourlyPrediction).filter_by(patient_id=new.id).count() == 0


def test_display_ids_never_reused(session):
    h = seeded(session)
    _force_due(h, "P-1051", "P-1078")
    h.produce(session, 5)
    seen = set()
    for _ in range(200):
        _, transitions = h.produce(session, 5)
        for t in transitions:
            if t["kind"] == "admitted":
                assert t["display_id"] not in seen
                seen.add(t["display_id"])
        if len(seen) >= 2:
            break
    assert len(seen) == 2
    assert "P-1051" not in seen and "P-1078" not in seen


# -- rehydrate ------------------------------------------------------------------

def test_rehydrate_skips_discharged_resumes_admissions(session):
    h = seeded(session)
    _force_due(h, "P-1051")
    h.produce(session, 5)
    adm = _admit_until(h, session)
    new_disp = adm[0]["display_id"]

    h2 = VirtualHospital()
    h2.rehydrate(session)
    assert "P-1051" not in h2.patients  # discharged: not resurrected
    assert new_disp in h2.patients       # admission: resumes
    sim = h2.patients[new_disp]
    assert sim.db_id == session.query(Patient).filter_by(display_id=new_disp).one().id
    # Scenario clock positioned from the true admission time.
    assert sim.scenario_elapsed >= 0.0
    updates, _ = h2.produce(session, 5)
    assert any(u["display_id"] == new_disp for u in updates)


def test_los_targets_deterministic_across_seeds(session):
    h1, h2 = seeded(session), None
    engine2 = create_engine("sqlite://")
    Base.metadata.create_all(engine2)
    s2 = sessionmaker(bind=engine2)()
    try:
        h2 = seeded(s2)
    finally:
        s2.close()
    a = {d: h1.patients[d].discharge_at for d in h1.patients}
    b = {d: h2.patients[d].discharge_at for d in h2.patients}
    assert a == b
    assert all(v is not None for v in a.values())


# -- clinical_loop WS events ------------------------------------------------------

def test_run_pass_emits_turnover_events(session):
    h = seeded(session)
    _force_due(h, "P-1051")
    events = clinical_loop.run_pass(session, h, 5)
    types = [e["type"] for e in events]
    assert "patient.discharged" in types
    disc = next(e for e in events if e["type"] == "patient.discharged")
    assert disc["patient_id"] == "P-1051"
    assert disc["payload"]["display_id"] == "P-1051"


def test_run_pass_emits_admitted_event_with_snapshot(session):
    h = seeded(session)
    _force_due(h, "P-1051")
    events = None
    for _ in range(120):  # bed turnover delay must elapse before readmission
        events = clinical_loop.run_pass(session, h, 5)
        if any(e["type"] == "patient.admitted" for e in events):
            break
    adm = next(e for e in events if e["type"] == "patient.admitted")
    snap = adm["payload"]
    assert snap["display_id"] == adm["patient_id"]
    assert snap["status"] == "MONITORING"
    assert snap["vitals"] is not None


# -- discharge alert recency (stale-alert lifecycle fix) -----------------------
from app.models.tables import AuditLog  # noqa: E402


def _recency_alert(session, patient_id, now, status="NEW",
                   created_hours_ago=0.0, ack_hours_ago=None, esc_hours_ago=None):
    a = Alert(
        patient_id=patient_id, severity="HIGH",
        created_at=now - timedelta(hours=created_hours_ago),
        risk_probability=80.0, previous_risk=50.0,
        trigger_reason="recency-test", status=status,
        acknowledged_at=(now - timedelta(hours=ack_hours_ago)
                         if ack_hours_ago is not None else None),
        escalated_at=(now - timedelta(hours=esc_hours_ago)
                      if esc_hours_ago is not None else None),
    )
    session.add(a)
    session.commit()
    return a


def _due_patient(session, h, display_id="P-1051"):
    p = session.query(Patient).filter_by(display_id=display_id).one()
    h.patients[display_id].discharge_at = h.sim_now - timedelta(minutes=1)
    return p


def test_A_fresh_new_alert_blocks_discharge(session):
    h = seeded(session)
    p = _due_patient(session, h)
    _recency_alert(session, p.id, h.sim_now, status="NEW", created_hours_ago=1.0)
    _, transitions = h.produce(session, 5)
    assert transitions == []
    assert "P-1051" in h.patients


def test_B_fresh_acknowledged_alert_blocks_discharge(session):
    h = seeded(session)
    p = _due_patient(session, h)
    _recency_alert(session, p.id, h.sim_now, status="ACKNOWLEDGED",
                   created_hours_ago=5.0, ack_hours_ago=0.5)
    _, transitions = h.produce(session, 5)
    assert transitions == []
    assert "P-1051" in h.patients


def test_C_fresh_escalated_alert_blocks_discharge(session):
    h = seeded(session)
    p = _due_patient(session, h)
    _recency_alert(session, p.id, h.sim_now, status="ESCALATED",
                   created_hours_ago=10.0, esc_hours_ago=1.0)
    _, transitions = h.produce(session, 5)
    assert transitions == []
    assert "P-1051" in h.patients


def test_D_stale_new_alert_no_longer_blocks_discharge(session):
    h = seeded(session)
    p = _due_patient(session, h)
    _recency_alert(session, p.id, h.sim_now, status="NEW", created_hours_ago=30.0)
    _, transitions = h.produce(session, 5)
    assert any(t["kind"] == "discharged" for t in transitions)
    assert "P-1051" not in h.patients


def test_E_recent_ack_or_escalation_refreshes_block(session):
    h = seeded(session)
    p = _due_patient(session, h)
    # Old creation, but acknowledgement 2h ago -> still blocks.
    _recency_alert(session, p.id, h.sim_now, status="ACKNOWLEDGED",
                   created_hours_ago=30.0, ack_hours_ago=2.0)
    _, transitions = h.produce(session, 5)
    assert transitions == []
    assert "P-1051" in h.patients

    # Old creation, but escalation 2h ago -> still blocks.
    a = session.query(Alert).filter_by(patient_id=p.id).one()
    a.status = "ESCALATED"
    a.acknowledged_at = None
    a.escalated_at = h.sim_now - timedelta(hours=2.0)
    session.commit()
    _, transitions = h.produce(session, 5)
    assert transitions == []
    assert "P-1051" in h.patients


def test_F_stale_alert_resolved_at_discharge_with_timestamp(session):
    h = seeded(session)
    p = _due_patient(session, h)
    a = _recency_alert(session, p.id, h.sim_now, status="NEW", created_hours_ago=30.0)
    h.produce(session, 5)
    a = session.get(Alert, a.id)
    assert a.status == "RESOLVED"
    assert a.resolved_at is not None


def test_G_stale_resolution_writes_audit_entry(session):
    h = seeded(session)
    p = _due_patient(session, h)
    a = _recency_alert(session, p.id, h.sim_now, status="NEW", created_hours_ago=30.0)
    h.produce(session, 5)
    entries = (
        session.query(AuditLog)
        .filter(AuditLog.event_type == "ALERT_RESOLVED",
                AuditLog.alert_id == a.id)
        .all()
    )
    assert len(entries) == 1
    reason = entries[0].event_metadata.get("reason", "")
    assert "simulated discharge" in reason and "stale" in reason
    # Must not claim risk normalized.
    assert "normalized" not in reason.lower()


def test_H_historical_alert_row_preserved_not_deleted(session):
    h = seeded(session)
    p = _due_patient(session, h)
    a = _recency_alert(session, p.id, h.sim_now, status="NEW", created_hours_ago=30.0)
    n_before = session.query(Alert).count()
    h.produce(session, 5)
    assert session.query(Alert).count() == n_before
    assert session.get(Alert, a.id) is not None


def test_K_boundary_exactly_24h_blocks_beyond_is_stale(session):
    h = seeded(session)
    p = _due_patient(session, h)
    sim = h.patients["P-1051"]
    now = h.sim_now
    # Boundary semantics: activity at exactly 24h is still "within the last
    # 24h" (inclusive, >= cutoff) -> blocks. Deterministic. Checked via
    # _discharge_due with an explicit now (produce() advances the clock
    # before checking, so the boundary is only exact this way).
    a = _recency_alert(session, p.id, now, status="NEW", created_hours_ago=24.0)
    assert h._discharge_due(session, sim, now) is False
    # One minute older -> stale -> no longer blocks.
    a.created_at = now - timedelta(hours=24, minutes=1)
    session.commit()
    assert h._discharge_due(session, sim, now) is True
