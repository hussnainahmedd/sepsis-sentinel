"""Simulator: roster, deterministic replay, deterioration direction."""
from datetime import datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database.db import Base
from app.models.tables import Observation, Patient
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


def test_roster_has_24_patients_across_units(session):
    h = seeded(session)
    assert len(h.patients) == 24
    units = {p.unit for p in session.query(Patient).all()}
    assert units == {"ICU", "Emergency", "Medical Ward"}
    p1047 = session.query(Patient).filter_by(display_id="P-1047").one()
    assert p1047.bed == "ICU-07" and p1047.unit == "ICU"


def test_produce_persists_observations_and_advances_clock(session):
    h = seeded(session)
    start_now = h.sim_now
    updates, _ = h.produce(session, 5)
    assert h.sim_now > start_now
    assert len(updates) == 24
    assert session.query(Observation).count() >= 24 * 7


def test_deterioration_moves_showcase_patient(session):
    h = seeded(session)
    before = h.patients["P-1047"].cur["heart_rate"]
    for _ in range(80):  # 400 clinical minutes
        h.produce(session, 5)
    sim = h.patients["P-1047"]
    assert sim.cur["heart_rate"] > before + 10
    assert sim.cur["temperature"] > 38.0


def test_deterministic_replay(session):
    a, b = seeded(session), None
    engine2 = create_engine("sqlite://")
    Base.metadata.create_all(engine2)
    s2 = sessionmaker(bind=engine2)()
    b = seeded(s2)
    for _ in range(3):
        ua, _ = a.produce(session, 5)
        ub, _ = b.produce(s2, 5)
    va = next(u["vitals"]["heart_rate"] for u in ua if u["display_id"] == "P-1047")
    vb = next(u["vitals"]["heart_rate"] for u in ub if u["display_id"] == "P-1047")
    assert va == vb
    s2.close()
