"""Monitor layouts and their vital-sign regions of interest (ROIs).

Two layouts are supported (Stage 3 update — OCR Mode must NOT be
required):

  * NORMAL_MONITOR — the primary target: the standard bedside monitor
    with animated waveforms. Values live in the right-hand tiles of
    each waveform row (HR, SpO2, RESP) and in the bottom tile row
    (NIBP + its MAP figure, TEMP).
  * OCR_MODE — the optional fixed grid (calibration, accuracy
    testing, fallback): TWO columns x THREE rows — HEART RATE | SPO2,
    BLOOD PRESSURE | RESP RATE, TEMPERATURE | MAP — with the label
    above and the unit below each left-aligned value.

All rects are fractions (x0, y0, x1, y1) of the canonical warped
image, whose reference frame is the monitor's CONTENT HULL (see
screen.py): hull x=0 sits at the leftmost bright content (waveform
labels), x=1 at the rightmost (header status text), y=0 at the
header text, y=1 at the bottom unit lines.

The fractions below were MEASURED on real camera frames from the
physical rig (OnePlus 8 photographing the deployed app, warped by
this pipeline) — digit bounding boxes per field — and cross-checked
against the synthetic renders, which mimic the same geometry. An
earlier table derived from design geometry alone misread the real
frames: it assumed a 3x2 OCR grid and wrong tile positions.

Blood pressure is read as TWO sub-regions (systolic / diastolic,
kinds "bp_sys" / "bp_dia") whose crops overlap at the separator;
the parsers are slash-aware (systolic = number before "/",
diastolic = number after "/"), so the overlap is harmless and the
pair is joined back into one blood_pressure reading by the
extractor. Fixed split fractions alone would misplace the boundary
whenever the digit count changes ("99/61" vs "118/76").

Per-layout, per-field nudges (calibration.json) translate/scale a
rect about its centre, so a different laptop, browser zoom or camera
position can be calibrated without code changes. See calibrate_ocr.py.

NORMAL_MONITOR MAP note: in the normal layout MAP is printed small
in the NIBP tile's unit line ("MMHG · MAP 90"), directly under the
BP digits. Its ROI is the thin slice below the digit bottoms, read
with a dedicated crisp/fixed-threshold preprocessing variant (see
extractor.py). Small print through a camera is genuinely hard —
expect lower success than the big digits; failures surface as
MISSING/MALFORMED, never as invented values, and a low-confidence
MAP that agrees with the BP-derived MAP is corroborated (see
extractor._apply_consistency).
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, replace
from pathlib import Path

NORMAL_MONITOR = "NORMAL_MONITOR"
OCR_MODE = "OCR_MODE"
LAYOUTS = (NORMAL_MONITOR, OCR_MODE)

# Scalar output fields each reading group produces, with units.
GROUP_FIELDS: dict[str, dict[str, str]] = {
    "heart_rate": {"heart_rate": "BPM"},
    "spo2": {"spo2": "%"},
    "blood_pressure": {"systolic_bp": "mmHg", "diastolic_bp": "mmHg"},
    "respiratory_rate": {"respiratory_rate": "breaths/min"},
    "temperature": {"temperature": "°C"},
    "map": {"mean_arterial_pressure": "mmHg"},
}

# Digit colours from the frontend theme (BGR) — used for debug drawing
# and as a preprocessing hint, never as a data source.
GROUP_COLORS: dict[str, tuple[int, int, int]] = {
    "heart_rate": (115, 255, 61),      # #3dff73 green
    "spo2": (255, 200, 56),            # #38c8ff cyan
    "blood_pressure": (107, 107, 255),  # #ff6b6b red
    "respiratory_rate": (62, 210, 255),  # #ffd23e yellow
    "temperature": (77, 169, 255),     # #ffa94d orange
    "map": (107, 107, 255),
}


@dataclass(frozen=True)
class RoiSpec:
    group: str
    rect: tuple[float, float, float, float]  # x0, y0, x1, y1 fractions
    kind: str  # "int" | "decimal" | "bp" | "bp_sys" | "bp_dia" | "map"

    def pixels(self, width: int, height: int) -> tuple[int, int, int, int]:
        x0, y0, x1, y1 = self.rect
        return (int(x0 * width), int(y0 * height),
                int(x1 * width), int(y1 * height))


# Measured on the real rig's warped frames (digit bboxes, with
# margins). Waveform-row values sit at hull x 0.75-0.92; the bottom
# tiles hold the BP pair (x 0.06-0.34) and TEMP (x 0.54-0.72).
_NORMAL = [
    RoiSpec("heart_rate", (0.725, 0.200, 0.945, 0.350), "int"),
    RoiSpec("spo2", (0.725, 0.425, 0.935, 0.565), "int"),
    RoiSpec("respiratory_rate", (0.725, 0.640, 0.945, 0.790), "int"),
    RoiSpec("blood_pressure", (0.015, 0.845, 0.320, 0.985), "bp_sys"),
    RoiSpec("blood_pressure", (0.100, 0.845, 0.365, 0.985), "bp_dia"),
    RoiSpec("temperature", (0.510, 0.855, 0.750, 0.985), "decimal"),
    # The "MMHG · MAP 68" micro-print line under the BP digits.
    RoiSpec("map", (0.020, 0.970, 0.280, 1.000), "map"),
]

# Real OCR grid: 2 columns x 3 rows; values left-aligned in tiles.
# Digit bands (hull fractions): rows y 0.22-0.34 / 0.51-0.65 /
# 0.83-0.94; left column x from 0.06, right column x from 0.54.
_OCR = [
    RoiSpec("heart_rate", (0.030, 0.190, 0.270, 0.365), "int"),
    RoiSpec("spo2", (0.490, 0.190, 0.720, 0.360), "int"),
    RoiSpec("blood_pressure", (0.035, 0.485, 0.330, 0.680), "bp_sys"),
    RoiSpec("blood_pressure", (0.130, 0.485, 0.455, 0.680), "bp_dia"),
    RoiSpec("respiratory_rate", (0.490, 0.495, 0.720, 0.665), "int"),
    RoiSpec("temperature", (0.030, 0.800, 0.335, 0.970), "decimal"),
    RoiSpec("map", (0.490, 0.800, 0.720, 0.970), "int"),
]

LAYOUT_ROIS: dict[str, list[RoiSpec]] = {
    NORMAL_MONITOR: _NORMAL,
    OCR_MODE: _OCR,
}


@dataclass(frozen=True)
class RoiAdjust:
    dx: float = 0.0     # fraction of screen width to shift the rect
    dy: float = 0.0     # fraction of screen height
    scale: float = 1.0  # size multiplier about the rect centre

    def apply(self, spec: RoiSpec) -> RoiSpec:
        x0, y0, x1, y1 = spec.rect
        cx, cy = (x0 + x1) / 2 + self.dx, (y0 + y1) / 2 + self.dy
        w = (x1 - x0) * self.scale
        h = (y1 - y0) * self.scale
        rect = (
            min(max(cx - w / 2, 0.0), 1.0), min(max(cy - h / 2, 0.0), 1.0),
            min(max(cx + w / 2, 0.0), 1.0), min(max(cy + h / 2, 0.0), 1.0),
        )
        return replace(spec, rect=rect)


class Calibration:
    """Per-layout ROI adjustments loaded from calibration.json."""

    def __init__(self, adjusts: dict[str, dict[str, RoiAdjust]] | None = None):
        self.adjusts = adjusts or {}

    @classmethod
    def load(cls, path: str | Path | None) -> "Calibration":
        if path is None:
            return cls()
        p = Path(path)
        if not p.exists():
            return cls()
        raw = json.loads(p.read_text(encoding="utf-8"))
        adjusts: dict[str, dict[str, RoiAdjust]] = {}
        for layout, groups in raw.items():
            adjusts[layout] = {
                g: RoiAdjust(dx=float(a.get("dx", 0.0)),
                             dy=float(a.get("dy", 0.0)),
                             scale=float(a.get("scale", 1.0)))
                for g, a in groups.items()
            }
        return cls(adjusts)

    @classmethod
    def default(cls) -> "Calibration":
        """Packaged-default calibration (server port).

        OCR_CALIBRATION_PATH, when set, wins; otherwise the
        calibration.json shipped inside this package is loaded.
        A missing/unreadable file degrades to no adjustments —
        exactly the agent's behavior when its calibration.json
        is absent."""
        override = os.getenv("OCR_CALIBRATION_PATH", "").strip()
        if override:
            return cls.load(override)
        return cls.load(Path(__file__).with_name("calibration.json"))

    def rois(self, layout: str) -> list[RoiSpec]:
        specs = LAYOUT_ROIS[layout]
        layout_adj = self.adjusts.get(layout, {})
        return [layout_adj[g].apply(s) if g in layout_adj else s
                for s in specs for g in [s.group]]

    def to_json(self) -> dict:
        return {
            layout: {g: {"dx": a.dx, "dy": a.dy, "scale": a.scale}
                     for g, a in groups.items()}
            for layout, groups in self.adjusts.items()
        }
