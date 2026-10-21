#!/usr/bin/env python3
"""One-frame OCR debug capture for Sepsis Sentinel V2 (Stage 3).

Grabs ONE frame from the configured camera (or a file), runs the
full extraction pipeline locally, and writes a self-contained debug
bundle to --out-dir:

  raw_frame.jpg          the frame exactly as captured
  warped_screen.jpg      the rectified screen (orientation-corrected)
  annotated_regions.jpg  warped screen with every ROI + reading drawn
  report.json            layout / detection / orientation decisions
                         and, per field: every raw OCR candidate with
                         its confidence, the chosen value, the status
                         and the validation/rejection detail

This tool NEVER sends anything to the backend — it exists so a bad
read can be diagnosed from evidence instead of guesses:

  python capture_debug.py --source file --path frame.jpg
  python capture_debug.py --source android --host 192.168.1.15:8080
  python capture_debug.py --layout ocr --out-dir debug-capture/run1
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import cv2

from camera_agent.config import build_source, load_dotenv
from camera_agent.debug_draw import annotate_frame, annotate_warped
from camera_agent.errors import CameraError
from camera_agent.extractor import VitalSignExtractor
from camera_agent.layouts import Calibration
from camera_agent.ocr_engine import TesseractEngine
from camera_agent.screen import detect_screen_quad, prepare_screen

_LAYOUT_ARG = {"auto": None, "normal": "NORMAL_MONITOR", "ocr": "OCR_MODE"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=["android", "esp32", "file"],
                        help="frame source (default: .env CAMERA_SOURCE)")
    parser.add_argument("--url", help="full stream URL (android/esp32)")
    parser.add_argument("--host", help="camera host[:port]")
    parser.add_argument("--path", help="image path (file source)")
    parser.add_argument("--layout", choices=list(_LAYOUT_ARG),
                        default="auto",
                        help="auto-detect (default) or force a layout")
    parser.add_argument("--out-dir", default="debug-capture",
                        help="where to write the bundle "
                             "(default: debug-capture/)")
    args = parser.parse_args()

    root = Path(__file__).resolve().parent
    load_dotenv(root / ".env")
    for key, val in (("CAMERA_SOURCE", args.source),
                     ("CAMERA_STREAM_URL", args.url),
                     ("CAMERA_HOST", args.host),
                     ("CAMERA_FILE_PATH", args.path)):
        if val:
            os.environ[key] = val

    try:
        source = build_source()
    except CameraError as exc:
        print(exc)
        return 2
    try:
        source.open()
        frame = source.read()
    except CameraError as exc:
        print(f"[camera] {exc}")
        return 1
    finally:
        source.close()

    image = frame.image
    engine = TesseractEngine()
    calibration = Calibration.load(root / "calibration.json")
    extractor = VitalSignExtractor(engine, calibration)

    quad = detect_screen_quad(image)
    warped, detected, degrees, method = prepare_screen(image, engine)
    result = extractor.extract(image, layout=_LAYOUT_ARG[args.layout],
                               frame_source=source.name)

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out_dir / "raw_frame.jpg"), image)
    cv2.imwrite(str(out_dir / "warped_screen.jpg"), warped)
    cv2.imwrite(str(out_dir / "annotated_regions.jpg"),
                annotate_warped(warped, result, calibration))
    cv2.imwrite(str(out_dir / "frame_quad.jpg"),
                annotate_frame(image, quad))

    report = {
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "source": source.name,
        "layout_requested": args.layout,
        "layout": result.layout,
        "layout_confidence": round(result.layout_confidence, 3),
        "screen_detected": result.screen_detected,
        "screen_quad": (None if quad is None
                        else [[float(x), float(y)] for x, y in quad]),
        "orientation": {"corrected_degrees": degrees, "method": method},
        "flags": result.flags,
        "fields": {
            r.group: {
                "values": r.values,
                "status": r.status,
                "confidence": (None if r.confidence is None
                               else round(r.confidence, 1)),
                "raw_text": r.raw_text,
                "detail": r.detail,
                "candidates": r.candidates,
            }
            for r in result.readings
        },
    }
    (out_dir / "report.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8")

    print(f"capture: source={source.name} "
          f"layout={result.layout or 'UNCERTAIN'} "
          f"(conf {result.layout_confidence:.2f}) "
          f"screen={'detected' if result.screen_detected else 'NOT FOUND'} "
          f"orientation_corrected={degrees}deg via {method}")
    for r in result.readings:
        vals = (", ".join(f"{k}={v:g}" for k, v in r.values.items())
                if r.values else "—")
        conf = (f"{r.confidence:.0f}%" if r.confidence is not None
                else "—")
        print(f"  {r.group:18} {vals:32} [{r.status} c={conf}] "
              f"raw={r.raw_text!r}")
        if r.detail:
            print(f"  {'':18} detail: {r.detail}")
    print(f"bundle written to {out_dir}/ "
          "(raw_frame.jpg, warped_screen.jpg, annotated_regions.jpg, "
          "frame_quad.jpg, report.json)")
    print("nothing was sent to the backend (debug capture is local only)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
