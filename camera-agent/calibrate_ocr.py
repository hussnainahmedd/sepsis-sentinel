#!/usr/bin/env python3
"""OCR calibration helper for Sepsis Sentinel V2 (Stage 3).

Captures one frame (or reads --file), rectifies it, and saves an
annotated image with every ROI drawn and labeled, so the operator
can SEE whether the boxes land on the digits. If a box is off, nudge
it and the adjustment is saved to calibration.json (read by the
extractor on every run):

  python calibrate_ocr.py --layout ocr
  python calibrate_ocr.py --layout normal --group heart_rate \
      --dx 0.010 --dy -0.005 --scale 1.05
  python calibrate_ocr.py --file frame.png --layout ocr

dx/dy are in fractions of the warped image; scale grows/shrinks the
box about its centre. Output: calibration_preview.png next to this
script (or --out).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import cv2

from camera_agent.config import build_source, load_dotenv
from camera_agent.debug_draw import annotate_warped
from camera_agent.errors import CameraError
from camera_agent.extractor import VitalSignExtractor
from camera_agent.layouts import Calibration, RoiAdjust
from camera_agent.ocr_engine import TesseractEngine
from camera_agent.screen import prepare_screen

_LAYOUT_ARG = {"normal": "NORMAL_MONITOR", "ocr": "OCR_MODE"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--layout", choices=list(_LAYOUT_ARG),
                        required=True)
    parser.add_argument("--file", help="use this image instead of "
                                       "the camera")
    parser.add_argument("--source", choices=["android", "esp32", "file"])
    parser.add_argument("--url")
    parser.add_argument("--host")
    parser.add_argument("--path")
    parser.add_argument("--group", help="ROI group to nudge")
    parser.add_argument("--dx", type=float, default=0.0)
    parser.add_argument("--dy", type=float, default=0.0)
    parser.add_argument("--scale", type=float, default=1.0)
    parser.add_argument("--clear", action="store_true",
                        help="remove all saved adjustments")
    parser.add_argument("--out", default=str(
        Path(__file__).resolve().parent / "calibration_preview.png"))
    args = parser.parse_args()

    cal_path = Path(__file__).resolve().parent / "calibration.json"
    calibration = Calibration.load(cal_path)

    def save_cal() -> None:
        import json
        cal_path.write_text(json.dumps(calibration.to_json(), indent=2),
                            encoding="utf-8")

    if args.clear:
        calibration.adjusts.clear()
        save_cal()
        print("Calibration adjustments cleared.")
    if args.group:
        key = _LAYOUT_ARG[args.layout]
        calibration.adjusts.setdefault(key, {})[args.group] = RoiAdjust(
            dx=args.dx, dy=args.dy, scale=args.scale)
        save_cal()
        print(f"Saved nudge for {key}/{args.group}: "
              f"dx={args.dx} dy={args.dy} scale={args.scale}")

    import os
    load_dotenv(Path(__file__).resolve().parent / ".env")
    for key, val in (("CAMERA_SOURCE", args.source),
                     ("CAMERA_STREAM_URL", args.url),
                     ("CAMERA_HOST", args.host),
                     ("CAMERA_FILE_PATH", args.path)):
        if val:
            os.environ[key] = val

    if args.file:
        image = cv2.imread(args.file)
        if image is None:
            print(f"Could not read image: {args.file}")
            return 2
    else:
        source = build_source()
        try:
            source.open()
            image = source.read().image
        except CameraError as exc:
            print(exc)
            return 1
        finally:
            source.close()

    layout = _LAYOUT_ARG[args.layout]
    engine = TesseractEngine()
    extractor = VitalSignExtractor(engine, calibration)
    result = extractor.extract(image, layout=layout,
                               frame_source="calibration")
    warped, detected, degrees, _m = prepare_screen(image, engine)
    annotated = annotate_warped(warped, result, calibration)
    cv2.imwrite(args.out, annotated)
    print(f"screen_detected={detected} layout={layout} "
          f"orientation_corrected={degrees}deg"
          + ("" if detected else "  [SCREEN_NOT_FOUND]"))
    for r in result.readings:
        print(f"  {r.group:18} {str(r.values):42} [{r.status}] "
              f"raw={r.raw_text!r}")
    print(f"Annotated preview: {args.out}")
    print("If a box misses its digits, re-run with --group/--dx/--dy/"
          "--scale to nudge it.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
