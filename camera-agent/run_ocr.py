#!/usr/bin/env python3
"""Live camera OCR loop for Sepsis Sentinel V2 (Stage 3).

Reads the bedside-monitor screen from the configured camera,
extracts vitals with the OCR pipeline, temporally confirms them, and
prints each cycle. With --send it also posts CONFIRMED readings to
the backend, which stores them as CAMERA_OCR observations and runs
the NEWS2 / sepsis / cardiac / trend rules — the backend, never this
script, decides alerts.

Nothing here touches the simulator or the displayed vitals; the
camera channel is parallel by design. A disconnected camera is
reported as monitoring-unavailable — never as a normal patient.

Config (.env or environment): CAMERA_SOURCE / CAMERA_STREAM_URL /
CAMERA_HOST / CAMERA_FILE_PATH, BACKEND_URL, DEMO_TOKEN,
CAMERA_PATIENT_ID (the simulator patient this camera watches).

Examples:
  python run_ocr.py                      # print-only live test mode
  python run_ocr.py --send --patient P-1047
  python run_ocr.py --source file --path frame.png --once
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from camera_agent.config import build_source, load_dotenv
from camera_agent.confirmation import FreshnessTracker, TemporalConfirmer
from camera_agent.errors import CameraError
from camera_agent.extractor import VitalSignExtractor
from camera_agent.ingest import IngestClient, IngestError
from camera_agent.layouts import GROUP_FIELDS
from camera_agent.ocr_engine import OcrUnavailableError, TesseractEngine
from camera_agent.screen import detect_screen_quad, warp_screen

_LAYOUT_ARG = {"auto": None, "normal": "NORMAL_MONITOR", "ocr": "OCR_MODE"}
_FIELDS = ("heart_rate", "spo2", "systolic_bp", "diastolic_bp",
           "respiratory_rate", "temperature", "mean_arterial_pressure")
_GROUP_OF = {f: g for g, fields in GROUP_FIELDS.items() for f in fields}


def field_status(res, field: str) -> str:
    for reading in res.readings:
        if reading.group == _GROUP_OF[field]:
            return reading.status
    return "MISSING"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=["android", "esp32", "file"])
    parser.add_argument("--url")
    parser.add_argument("--host")
    parser.add_argument("--path")
    parser.add_argument("--layout", choices=list(_LAYOUT_ARG),
                        default="auto")
    parser.add_argument("--patient",
                        help="simulator patient id this camera watches "
                             "(default: CAMERA_PATIENT_ID)")
    parser.add_argument("--backend",
                        help="backend base URL (default: BACKEND_URL)")
    parser.add_argument("--token",
                        help="demo token (default: DEMO_TOKEN env)")
    parser.add_argument("--send", action="store_true",
                        help="POST confirmed readings to the backend")
    parser.add_argument("--suspected-infection", action="store_true",
                        help="assert suspected infection for this "
                             "patient (or CAMERA_SUSPECTED_INFECTION=1); "
                             "enables the sepsis screening rule")
    parser.add_argument("--send-interval", type=float, default=5.0,
                        help="minimum seconds between sends (default 5)")
    parser.add_argument("--log-file",
                        help="also append the run log (camera status, "
                             "frames, OCR results, validation failures, "
                             "backend responses) to this file — attach "
                             "it when reporting problems")
    parser.add_argument("--duration", type=float, default=0.0,
                        help="stop after N seconds (default: run until "
                             "Ctrl+C)")
    parser.add_argument("--once", action="store_true",
                        help="process a single frame and exit")
    args = parser.parse_args()

    # Run log: every status line goes to the console AND, when
    # --log-file is given, to a persistent file (camera connection,
    # frame acquisition, OCR detections, extracted readings,
    # validation failures, backend ingestion responses, network
    # failures) for troubleshooting.
    _log_fh = (open(args.log_file, "a", encoding="utf-8")
               if args.log_file else None)

    def emit(msg: str = "") -> None:
        print(msg, flush=True)
        if _log_fh:
            _log_fh.write(msg + "\n")
            _log_fh.flush()

    load_dotenv(Path(__file__).resolve().parent / ".env")
    for key, val in (("CAMERA_SOURCE", args.source),
                     ("CAMERA_STREAM_URL", args.url),
                     ("CAMERA_HOST", args.host),
                     ("CAMERA_FILE_PATH", args.path)):
        if val:
            os.environ[key] = val

    patient = args.patient or os.environ.get("CAMERA_PATIENT_ID", "")
    backend = args.backend or os.environ.get("BACKEND_URL", "")
    token = args.token or os.environ.get("DEMO_TOKEN", "")
    ingest = None
    if args.send:
        if not patient:
            print("--send needs --patient or CAMERA_PATIENT_ID.")
            return 2
        if not backend or not token:
            print("--send needs BACKEND_URL and DEMO_TOKEN "
                  "(env or --backend/--token).")
            return 2
        ingest = IngestClient(backend, token)

    try:
        from camera_agent.layouts import Calibration
        extractor = VitalSignExtractor(
            TesseractEngine(),
            Calibration.load(Path(__file__).resolve().parent
                             / "calibration.json"))
    except OcrUnavailableError as exc:
        print(exc)
        return 2

    source = build_source()
    confirmer = TemporalConfirmer()
    freshness = FreshnessTracker()
    emit(f"Camera: {source.name}  layout={args.layout}  "
          f"send={'on -> ' + backend if ingest else 'off (print only)'}")
    started = time.monotonic()
    last_send = 0.0
    cycles = 0
    try:
        source.open()
        while True:
            if args.duration and time.monotonic() - started > args.duration:
                break
            try:
                frame = source.read()
            except CameraError as exc:
                emit(f"[camera] {exc} — retrying in 2s "
                      "(monitoring unavailable, NOT treated as normal)")
                if args.once:
                    return 1
                time.sleep(2.0)
                continue
            now = datetime.now(timezone.utc)
            res = extractor.extract(
                frame.image, layout=_LAYOUT_ARG[args.layout],
                frame_source=source.name, captured_at=now)
            confirmed = confirmer.add(res)
            warped, _ = warp_screen(frame.image,
                                    detect_screen_quad(frame.image))
            fresh, reasons = freshness.add(warped, res.layout, now)
            cycles += 1
            parts = []
            for f in _FIELDS:
                if f in confirmed:
                    c = confirmed[f]
                    conf = (f"{c.confidence:.0f}%"
                            if c.confidence is not None else "?")
                    parts.append(f"{f}={c.value:g}({conf})")
                else:
                    parts.append(f"{f}=--[{field_status(res, f)}]")
            emit(f"[{now.strftime('%H:%M:%S')}] "
                  f"layout={res.layout or 'UNCERTAIN'} fresh={fresh} "
                  + " ".join(parts))
            for reason in reasons:
                emit(f"  ! {reason}")
            if not res.screen_detected:
                emit("  ! SCREEN_NOT_FOUND — monitor quad not detected; "
                     "any readings come from the raw unrectified frame "
                     "and are unreliable — check camera aim/framing")
            if res.orientation_corrected:
                emit(f"  orientation corrected "
                     f"{res.orientation_corrected}deg "
                     "(upside-down frame normalized)")
            if res.layout is None:
                emit("  layout uncertain — sending nothing; check "
                      "camera aim/lighting or pass --layout")
            elif ingest and confirmed and \
                    time.monotonic() - last_send >= args.send_interval:
                payload = {
                    "patient_id": patient,
                    "camera_source": source.name,
                    "layout": res.layout,
                    "screen_detected": res.screen_detected,
                    "orientation_corrected": res.orientation_corrected,
                    "flags": res.flags,
                    "freshness": fresh,
                    "captured_at": now.isoformat(),
                    "confirmed": {
                        f: {"value": c.value, "confidence": c.confidence,
                            "samples": c.samples}
                        for f, c in confirmed.items()},
                    "field_status": {f: field_status(res, f)
                                     for f in _FIELDS},
                    "suspected_infection": bool(
                        args.suspected_infection
                        or os.environ.get("CAMERA_SUSPECTED_INFECTION")
                        == "1"),
                }
                try:
                    summary = ingest.send(payload)
                    last_send = time.monotonic()
                    emit(f"  -> backend: stored={summary.get('stored')} "
                          f"news2={summary.get('news2')} "
                          f"alerts={summary.get('alerts_raised')}")
                except IngestError as exc:
                    emit(f"  -> send failed: {exc}")
            if args.once:
                break
    except KeyboardInterrupt:
        emit("\nStopped by user.")
    finally:
        source.close()
    emit(f"Cycles: {cycles}"
         + (f" | sent={ingest.sent} failed={ingest.failed}"
            if ingest else ""))
    if _log_fh:
        _log_fh.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
