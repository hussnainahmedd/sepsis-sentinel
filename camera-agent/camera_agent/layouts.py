"""Monitor layouts and their vital-sign regions of interest (ROIs).

Two layouts are supported (Stage 3 update — OCR Mode must NOT be
required):

  * NORMAL_MONITOR — the primary target: the standard bedside monitor
    with animated waveforms. Values live in the right-hand tiles of
    each waveform row (HR, SpO2, RESP) and in the bottom tile row
    (NIBP + its MAP figure, TEMP).
  * OCR_MODE — the optional fixed six-tile grid (calibration,
    accuracy testing, fallback). Values sit in the middle band of
    each tile.

All rects are fractions (x0, y0, x1, y1) of the canonical warped
image, whose reference frame is the monitor's CONTENT HULL (see
screen.py): hull x=0 sits at the leftmost bright content (waveform
labels), x=1 at the rightmost (header status text), y=0 at the
header text, y=1 at the bottom unit lines. The fractions below were
converted from the BedsideMonitor component's card geometry through
that hull mapping (hull ≈ card x 0.018..0.956, y 0.020..0.950), NOT
read from the app's data. A phone photographing the screen at a
slight angle is rectified by the warp before these fractions apply.

Per-layout, per-field nudges (calibration.json) translate/scale a
rect about its centre, so a different laptop, browser zoom or camera
position can be calibrated without code changes. See calibrate_ocr.py.

NORMAL_MONITOR MAP note: in the normal layout MAP is printed small in
the NIBP tile's unit line ("MMHG · MAP 90"). Its ROI is attempted like
any other, but small print through a camera is genuinely hard — expect
lower success than the big digits; failures surface as MISSING, never
as invented values.
"""
from __future__ import annotations

import json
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
    kind: str  # "int" | "decimal" | "bp" | "map"

    def pixels(self, width: int, height: int) -> tuple[int, int, int, int]:
        x0, y0, x1, y1 = self.rect
        return (int(x0 * width), int(y0 * height),
                int(x1 * width), int(y1 * height))


_NORMAL = [
    RoiSpec("heart_rate", (0.838, 0.072, 1.000, 0.285), "int"),
    RoiSpec("spo2", (0.838, 0.329, 1.000, 0.541), "int"),
    RoiSpec("respiratory_rate", (0.838, 0.585, 1.000, 0.798), "int"),
    RoiSpec("blood_pressure", (0.000, 0.802, 0.318, 0.970), "bp"),
    RoiSpec("temperature", (0.485, 0.802, 0.765, 0.970), "decimal"),
    RoiSpec("map", (0.000, 0.920, 0.340, 1.000), "map"),
]

_OCR = [
    RoiSpec("heart_rate", (0.000, 0.187, 0.318, 0.410), "int"),
    RoiSpec("spo2", (0.355, 0.187, 0.672, 0.410), "int"),
    RoiSpec("blood_pressure", (0.710, 0.187, 1.000, 0.410), "bp"),
    RoiSpec("respiratory_rate", (0.000, 0.662, 0.318, 0.885), "int"),
    RoiSpec("temperature", (0.355, 0.662, 0.672, 0.885), "decimal"),
    RoiSpec("map", (0.710, 0.662, 1.000, 0.885), "int"),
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
