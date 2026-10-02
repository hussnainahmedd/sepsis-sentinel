"""Restart resilience: rehydrate after host spin-down, dead sockets."""
import asyncio
from datetime import datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database.db import Base
from app.simulator.engine import VirtualHospital
from app.websocket.manager import ConnectionManager

T0 = datetime(2026, 10, 2, 6, 0, 0)


@pytest.fixture()
def session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    yield s
    s.close()


def test_rehydrate_restores_patients_and_clock_advances(session):
    h1 = VirtualHospital()
    h1.seed(session, T0)
    for _ in range(4):
        h1.produce(session, 5)
    last = h1.sim_now

    # Simulate a host restart: brand-new in-memory hospital, same DB.
    h2 = VirtualHospital()
    assert h2.patients == {}
    h2.rehydrate(session)
    assert len(h2.patients) == 24
    assert h2.status == "RUNNING"
    assert h2.sim_now == last
    h2.produce(session, 2)
    assert h2.sim_now > last
    # Current physiology was carried over, not reset to baseline.
    assert abs(h2.patients["P-1047"].cur["heart_rate"]
               - h1.patients["P-1047"].cur["heart_rate"]) < 6.0


class _DeadSocket:
    async def send_text(self, _msg):
        raise RuntimeError("socket closed")


class _HangingSocket:
    async def send_text(self, _msg):
        await asyncio.sleep(30)


def test_broadcast_drops_dead_and_hanging_sockets():
    mgr = ConnectionManager()
    mgr.active.add(_DeadSocket())
    mgr.active.add(_HangingSocket())

    async def run():
        await asyncio.wait_for(
            mgr.broadcast({"type": "ping"}), timeout=10)

    asyncio.run(run())
    assert mgr.connection_count == 0
