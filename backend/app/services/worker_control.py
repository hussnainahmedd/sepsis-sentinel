"""Owns the single background simulation-worker task.

The worker is an asyncio task created by the app lifespan. HTTP
endpoints run in worker threads, so start/stop requests are
marshalled onto the event loop with `call_soon_threadsafe` /
`run_coroutine_threadsafe`. There is exactly one task slot:
requesting start while a task is alive is a no-op, which is what
makes duplicate simulation workers impossible in this process.
"""
from __future__ import annotations

import asyncio
import logging
import threading
from collections.abc import Awaitable, Callable

log = logging.getLogger("sepsis.engine")

_lock = threading.Lock()
_loop: asyncio.AbstractEventLoop | None = None
_starter: Callable[[], Awaitable[None]] | None = None
_task: asyncio.Task | None = None


def bind(loop: asyncio.AbstractEventLoop,
         starter: Callable[[], Awaitable[None]]) -> None:
    global _loop, _starter
    with _lock:
        _loop = loop
        _starter = starter


def is_running() -> bool:
    return _task is not None and not _task.done()


async def start_now() -> bool:
    """Start the worker (call from the event loop). True if a new
    task was created."""
    global _task
    with _lock:
        if _task is not None and not _task.done():
            return False
        if _starter is None:
            return False
        _task = asyncio.ensure_future(_starter())
        return True


async def stop_now() -> bool:
    """Cancel the worker and wait for it to finish. True if a live
    task was stopped."""
    global _task
    with _lock:
        task, _task = _task, None
    if task is None or task.done():
        return False
    task.cancel()
    try:
        await task
    except (asyncio.CancelledError, Exception):
        pass
    # Wait (off-loop, bounded) for a pass thread that was in
    # flight at cancel time to actually finish committing, so
    # "stopped" means no further writes can land after return.
    drained = await asyncio.to_thread(_pass_drain.wait, 120.0)
    if not drained:
        log.error("stop: pass drain timed out after 120s")
    return True


def request_start() -> None:
    """Thread-safe: schedule a worker start on the bound loop."""
    with _lock:
        loop = _loop
    if loop is not None:
        asyncio.run_coroutine_threadsafe(start_now(), loop)


def request_stop() -> None:
    """Thread-safe: schedule a worker stop on the bound loop."""
    with _lock:
        loop = _loop
    if loop is not None:
        asyncio.run_coroutine_threadsafe(stop_now(), loop)


def broadcast(coro: Awaitable[None]) -> None:
    """Thread-safe: fire-and-forget a broadcast coroutine on the
    bound loop (used by sync endpoints to emit WS events)."""
    with _lock:
        loop = _loop
    if loop is not None:
        asyncio.run_coroutine_threadsafe(_swallow(coro), loop)


async def _swallow(coro: Awaitable[None]) -> None:
    try:
        await coro
    except Exception:
        log.exception("broadcast failed")


# ── In-flight pass drain (Task 2 root fix) ─────────────────────
# Passes run in worker THREADS (asyncio.to_thread). Cancelling the
# loop task cannot kill a thread mid-pass: without a drain, a pass
# that was in flight when Stop was pressed would commit its
# observations AFTER the stop (and after any stop-time retention
# trim), silently violating "Stop halts generation". The engine
# loop brackets every pass with these notes (thread-side); the
# stop path waits for the drain before returning.
import threading as _threading

_pass_drain = _threading.Event()
_pass_drain.set()  # no pass in flight at boot


def note_pass_started() -> None:
    _pass_drain.clear()


def note_pass_finished() -> None:
    _pass_drain.set()


def pass_in_flight() -> bool:
    return not _pass_drain.is_set()
