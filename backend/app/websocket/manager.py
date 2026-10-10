"""WebSocket connection manager for the clinical event stream.

One broadcast channel; the frontend keeps a single socket open and
applies incremental events. Envelope format:

  {"type": "risk.updated", "timestamp": "...", "patient_id": "P-1047",
   "payload": {...}}
"""
from __future__ import annotations

import asyncio
import json

from fastapi import WebSocket


class ConnectionManager:
    def __init__(self) -> None:
        self.active: set[WebSocket] = set()

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self.active.add(ws)

    def disconnect(self, ws: WebSocket) -> None:
        self.active.discard(ws)

    async def broadcast(self, event: dict) -> None:
        if not self.active:
            return
        message = json.dumps(event, default=str)
        dead = []
        for ws in list(self.active):
            try:
                # A half-open socket (closed tab, dropped network) can
                # block send_text effectively forever; without a timeout
                # one dead dashboard wedges the whole clinical loop.
                await asyncio.wait_for(ws.send_text(message), timeout=3.0)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(ws)

    @property
    def connection_count(self) -> int:
        return len(self.active)


manager = ConnectionManager()
