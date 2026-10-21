"""Regression test for the Stop drain (Task 2): a pass running in
a worker thread when Stop is pressed must finish BEFORE stop_now
returns — otherwise its commit lands after the stop (and after
the stop-time retention trim), violating "Stop halts generation".
Found on real PostgreSQL: a stop during an in-flight pass left
exactly one extra pass of observations behind."""
import asyncio
import threading
import time

from app.services import worker_control as wc


async def _sleeper():
    await asyncio.sleep(60)


def test_stop_now_waits_for_inflight_pass_thread():
    async def main():
        wc.bind(asyncio.get_running_loop(), _sleeper)
        assert await wc.start_now() is True
        assert wc.is_running()
        # A pass thread starts and holds for 0.4 s.
        wc.note_pass_started()
        assert wc.pass_in_flight()

        def finish_pass():
            time.sleep(0.4)
            wc.note_pass_finished()

        threading.Thread(target=finish_pass).start()
        t0 = time.monotonic()
        stopped = await wc.stop_now()
        elapsed = time.monotonic() - t0
        assert stopped is True
        assert not wc.pass_in_flight()
        # stop_now must have waited for the pass thread (~0.4 s),
        # not returned immediately after cancelling the task.
        assert elapsed >= 0.35
        assert not wc.is_running()

    asyncio.run(main())


def test_drain_is_set_when_no_pass_running():
    assert wc.pass_in_flight() is False
    wc.note_pass_started()
    assert wc.pass_in_flight() is True
    wc.note_pass_finished()
    assert wc.pass_in_flight() is False
