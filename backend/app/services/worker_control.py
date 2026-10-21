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
