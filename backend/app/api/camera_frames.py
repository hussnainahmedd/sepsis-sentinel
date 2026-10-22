"""Browser camera-frame OCR endpoint — Option B, Phase 0 (measurement).

Phase 0 answers exactly one question: can this backend process a
browser-uploaded monitor frame through the verified OCR pipeline
(app.ocr — the camera agent's pipeline, ported) fast enough, on
this instance class, without disturbing the API or the simulator?

Hard Phase 0 rules (do not relax without a new phase approval):
  * Feature-flagged OFF by default (CAMERA_FRAMES_ENABLED). While
    disabled the route answers 404 before auth or any other work.
  * NOTHING is stored: no database session is opened, no camera
    observation is created, no camera alert is evaluated. The OCR
    result is computed in memory and returned to the caller only.
  * Frames are never written to disk.
  * One frame at a time (single-flight). A frame that arrives while
    another is being processed is dropped with 429 dropped_busy —
    backpressure by refusal, never by queueing.
  * Work runs in a worker thread (asyncio.to_thread) so the event
    loop stays responsive; note this does NOT isolate CPU/memory
    from the rest of the process — measuring that contention is
    the point of the phase.

Auth: the same demo-token dependency as every mutating camera
route (app.core.security.require_demo_token).
"""
from __future__ import annotations

import asyncio
import threading
import time

import cv2
import numpy as np
from fastapi import (APIRouter, Depends, File, Form, HTTPException,
                     Request, UploadFile)
from fastapi.responses import JSONResponse

from app.core.config import settings
from app.core.security import limiter, require_demo_token
from app.ocr.errors import OcrUnavailableError
from app.ocr.extractor import VitalSignExtractor
from app.ocr.layout_detect import detect_layout
from app.ocr.layouts import Calibration
from app.ocr.ocr_engine import TesseractEngine
from app.ocr.screen import prepare_screen

router = APIRouter(prefix="/api/v1/camera", tags=["camera-frames"])

MAX_FRAME_BYTES = 2_000_000
ALLOWED_CONTENT_TYPES = {"image/jpeg", "image/png"}

# --- single-flight state (process-local, Phase 0 measurement) ----
_flight_lock = threading.Lock()
_dropped_busy_count = 0

# --- lazily built OCR pipeline (tesseract presence is only known
# at construction time; building it must never break app startup) --
_extractor: VitalSignExtractor | None = None
_extractor_lock = threading.Lock()


def _get_extractor() -> VitalSignExtractor:
    global _extractor
    if _extractor is None:
        with _extractor_lock:
            if _extractor is None:
                _extractor = VitalSignExtractor(
                    TesseractEngine(), Calibration.default())
    return _extractor


def _require_frames_enabled() -> None:
    """Phase 0 gate: 404 before anything else while disabled."""
    if not settings.camera_frames_enabled:
        raise HTTPException(status_code=404, detail="Not Found")


class _DecodeError(Exception):
    """Uploaded bytes could not be decoded as an image."""


def _process_frame(data: bytes) -> dict:
    """Decode → screen → extract, timing each stage. Pure compute:
    no I/O besides the tesseract subprocess, no storage, ever."""
    timings: dict[str, float] = {}

    t0 = time.perf_counter()
    image = cv2.imdecode(np.frombuffer(data, dtype=np.uint8),
                         cv2.IMREAD_COLOR)
    t1 = time.perf_counter()
    timings["decode_ms"] = round((t1 - t0) * 1000, 1)
    if image is None:
        raise _DecodeError()

    extractor = _get_extractor()
    warped, detected, rot_deg, method = prepare_screen(
        image, extractor.engine)
    layout, layout_conf = detect_layout(warped)
    t2 = time.perf_counter()
    timings["screen_warp_ms"] = round((t2 - t1) * 1000, 1)

    result = extractor.extract(
        image, layout=layout, frame_source="browser-frames-phase0",
        prepared=(warped, detected, rot_deg, method))
    t3 = time.perf_counter()
    timings["extract_ms"] = round((t3 - t2) * 1000, 1)
    timings["total_ms"] = round((t3 - t0) * 1000, 1)

    return {
        "timings_ms": timings,
        "layout": result.layout,
        "layout_confidence": result.layout_confidence,
        "screen_detected": result.screen_detected,
        "orientation_corrected": result.orientation_corrected,
        "fields": result.to_observation()["fields"],
    }


@router.post("/frames",
             dependencies=[Depends(_require_frames_enabled),
                           Depends(require_demo_token)])
@limiter.limit("30/minute")
async def post_frame(request: Request,
                     image: UploadFile = File(...),
                     patient_id: str | None = Form(None),
                     suspected_infection: bool | None = Form(None)):
    """Measure one browser-uploaded frame through the OCR pipeline.

    patient_id / suspected_infection are accepted for shape parity
    with the eventual Phase 1 contract and are IGNORED in Phase 0 —
    nothing is stored and no rules run.
    """
    global _dropped_busy_count

    if image.content_type not in ALLOWED_CONTENT_TYPES:
        raise HTTPException(
            status_code=415,
            detail=f"Unsupported media type: {image.content_type!r} "
                   "(image/jpeg or image/png only)")

    # Read at most MAX+1 bytes: enough to enforce the cap without
    # ever buffering an unbounded upload.
    data = await image.read(MAX_FRAME_BYTES + 1)
    if len(data) > MAX_FRAME_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"Frame exceeds {MAX_FRAME_BYTES} bytes")

    if not _flight_lock.acquire(blocking=False):
        _dropped_busy_count += 1
        return JSONResponse(
            status_code=429,
            content={"detail": "dropped_busy",
                     "dropped_busy_count": _dropped_busy_count})

    try:
        try:
            payload = await asyncio.to_thread(_process_frame, data)
        except _DecodeError:
            raise HTTPException(
                status_code=422,
                detail="Uploaded bytes are not a decodable image")
        except OcrUnavailableError as exc:
            raise HTTPException(status_code=503, detail=str(exc))
    finally:
        _flight_lock.release()

    payload["dropped_busy_count"] = _dropped_busy_count
    return payload
