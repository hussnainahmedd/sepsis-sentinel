#!/usr/bin/env python3
"""OCR accuracy benchmark for Sepsis Sentinel V2 (Stage 3).

Two uses:

1. Synthetic suite (development / CI):
     python benchmark_ocr.py --generate /tmp/ocrbench
     python benchmark_ocr.py --dir /tmp/ocrbench

2. Real-camera rig (the number that actually matters): point the
   phone camera at the bedside monitor showing KNOWN simulator
   values, save frames, write an expected.json next to them:
     {"frame1.jpg": {"layout": "OCR_MODE",
                     "values": {"heart_rate": 110, "spo2": 93,
                                "systolic_bp": 99, "diastolic_bp": 61,
                                "respiratory_rate": 27,
                                "temperature": 39.1,
                                "mean_arterial_pressure": 74}}}
   then:  python benchmark_ocr.py --dir <that folder>

Per field the benchmark reports three outcomes:
  correct   — status OK and value matches ground truth
  WRONG-OK  — status OK but value differs (the dangerous failure;
              the run fails if this is ever non-zero)
  rejected  — any non-OK status or no reading (safe failure)

Accuracy claims in the Stage 3 report come from THIS tool's output;
synthetic numbers are labeled synthetic and are not a substitute
for the real-rig run.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import cv2

from camera_agent.extractor import VitalSignExtractor
from camera_agent.layouts import Calibration
from camera_agent.ocr_engine import TesseractEngine
from camera_agent.synthetic import (DEFAULT_VALUES, degrade,
                                    embed_in_frame, render_monitor)

STABLE_VALUES = {"heart_rate": 88, "spo2": 97, "systolic_bp": 118,
                 "diastolic_bp": 76, "respiratory_rate": 17,
                 "temperature": 37.2, "mean_arterial_pressure": 90}
FIELDS = tuple(DEFAULT_VALUES.keys())


def generate(out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    expected: dict[str, dict] = {}
    cases = []
    for layout in ("NORMAL_MONITOR", "OCR_MODE"):
        for name, values in (("deteriorating", DEFAULT_VALUES),
                             ("stable", STABLE_VALUES)):
            clean = render_monitor(values=values, layout=layout)
            cases.append((f"{layout}_{name}_clean.png", clean,
                          layout, values))
            for seed in (3, 7):
                photo = degrade(embed_in_frame(clean, seed=seed),
                                blur=1, noise=3, glare=0.3,
                                jpeg_q=78, seed=seed)
                cases.append((f"{layout}_{name}_photo{seed}.png",
                              photo, layout, values))
    for fname, image, layout, values in cases:
        cv2.imwrite(str(out_dir / fname), image)
        expected[fname] = {"layout": layout, "values": values}
    (out_dir / "expected.json").write_text(json.dumps(expected, indent=2),
                                           encoding="utf-8")
    print(f"Wrote {len(cases)} images + expected.json to {out_dir}")


def evaluate(extractor: VitalSignExtractor, image_path: Path,
             layout: str | None, truth: dict) -> dict[str, str]:
    image = cv2.imread(str(image_path))
    if image is None:
        return {f: "unreadable-image" for f in FIELDS}
    res = extractor.extract(image, layout=layout,
                            frame_source=f"benchmark:{image_path.name}")
    outcomes: dict[str, str] = {}
    got = res.values()
    ok = res.ok_values()
    for f in FIELDS:
        if f not in truth:
            outcomes[f] = "no-truth"
        elif f in ok:
            tol = 0.15 if f == "temperature" else 0.6
            outcomes[f] = ("correct" if abs(ok[f] - truth[f]) <= tol
                           else "WRONG-OK")
        elif f in got:
            outcomes[f] = "rejected"   # read but flagged non-OK
        else:
            outcomes[f] = "rejected"   # missing/malformed/implausible
    return outcomes


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--generate", metavar="DIR",
                        help="write the synthetic suite to DIR and exit")
    parser.add_argument("--dir", metavar="DIR",
                        help="evaluate every image listed in "
                             "DIR/expected.json")
    parser.add_argument("--file", help="evaluate a single image")
    parser.add_argument("--expected",
                        help="JSON of true values for --file")
    parser.add_argument("--layout",
                        choices=["NORMAL_MONITOR", "OCR_MODE"],
                        help="force a layout for --file")
    args = parser.parse_args()

    if args.generate:
        generate(Path(args.generate))
        return 0

    calibration = Calibration.load(
        Path(__file__).resolve().parent / "calibration.json")
    extractor = VitalSignExtractor(TesseractEngine(), calibration)

    jobs: list[tuple[Path, str | None, dict]] = []
    if args.dir:
        d = Path(args.dir)
        expected = json.loads((d / "expected.json").read_text(
            encoding="utf-8"))
        for fname, spec in expected.items():
            jobs.append((d / fname, spec.get("layout"),
                         spec.get("values", {})))
    elif args.file:
        if not args.expected:
            print("--file needs --expected '<json of true values>'")
            return 2
        jobs.append((Path(args.file), args.layout,
                     json.loads(args.expected)))
    else:
        parser.print_help()
        return 2

    totals = {f: {"correct": 0, "WRONG-OK": 0, "rejected": 0}
              for f in FIELDS}
    wrong_ok_total = 0
    for path, layout, truth in jobs:
        outcomes = evaluate(extractor, path, layout, truth)
        line = " ".join(f"{f}={outcomes[f]}" for f in FIELDS
                        if outcomes[f] != "no-truth")
        print(f"{path.name}: {line}")
        for f in FIELDS:
            outcome = outcomes[f]
            if outcome in totals[f]:
                totals[f][outcome] += 1
                if outcome == "WRONG-OK":
                    wrong_ok_total += 1
    print("\nPer-field totals over "
          f"{len(jobs)} image(s):")
    for f in FIELDS:
        t = totals[f]
        n = t["correct"] + t["WRONG-OK"] + t["rejected"]
        acc = (100.0 * t["correct"] / n) if n else 0.0
        print(f"  {f:26} correct {t['correct']:3}/{n:<3} "
              f"({acc:5.1f}%)  WRONG-OK {t['WRONG-OK']}  "
              f"rejected {t['rejected']}")
    print(f"\nWRONG-OK total (must be 0): {wrong_ok_total}")
    return 2 if wrong_ok_total else 0


if __name__ == "__main__":
    raise SystemExit(main())
