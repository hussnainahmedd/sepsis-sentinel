"""Backend ingestion client for CONFIRMED camera readings.

The agent sends only temporally-confirmed values (see
confirmation.py) to the backend's camera endpoint. The backend
stores them as observations with source=CAMERA_OCR — a parallel
channel that never overwrites the simulator's displayed vitals —
and runs the NEWS2 / sepsis / cardiac / trend rules over them.

Failure policy: a failed send is counted and reported, never
retried in a hot loop and never allowed to stall the OCR loop; the
next cycle sends the freshest snapshot anyway (readings are a live
stream, not a transaction log).
"""
from __future__ import annotations

import json
import urllib.request
import urllib.error

from .errors import CameraError


class IngestError(CameraError):
    """A readings snapshot could not be delivered to the backend."""


class IngestClient:
    def __init__(self, backend_url: str, token: str,
                 timeout: float = 5.0):
        self.url = backend_url.rstrip("/") + "/api/v1/camera/readings"
        self.token = token
        self.timeout = timeout
        self.sent = 0
        self.failed = 0
        self.last_error: str | None = None

    def send(self, payload: dict) -> dict:
        """POST one snapshot; returns the backend's JSON summary."""
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            self.url, data=data, method="POST",
            headers={"Content-Type": "application/json",
                     "X-Demo-Token": self.token})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                body = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            self.failed += 1
            self.last_error = f"backend returned HTTP {exc.code}"
            raise IngestError(self.last_error) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            self.failed += 1
            self.last_error = f"backend unreachable: {exc}"
            raise IngestError(self.last_error) from exc
        self.sent += 1
        self.last_error = None
        return body
