"""Temporal confirmation and freshness tracking.

One OCR frame is never trusted: a vital sign is CONFIRMED only when
`needed` of the last `window` extraction cycles produced an OK reading
agreeing within a per-field tolerance. The confirmed value is the
median of the agreeing samples; its confidence is the LOWEST sample
confidence among them (conservative). LOW_CONFIDENCE / implausible /
inconsistent samples never confirm anything — they stay visible in the
raw extraction stream only.

Freshness is judged from the PIXELS, never from the monitor's own
"LIVE" label (which this pipeline deliberately does not read):
  * STALE_FEED — the camera feed itself is frozen: consecutive frames
    are essentially bit-identical (a live camera pointed at ANY real
    scene produces sensor noise; a stalled stream does not).
  * STALE_DISPLAY_SUSPECT — the feed is alive but the waveform area of
    a NORMAL_MONITOR screen shows no motion for several seconds: the
    displayed page itself may be frozen (hung tab, static screenshot).
    Reported as SUSPECT — a suspicion with a stated basis, not a fact.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import datetime

import cv2
import numpy as np

from .extractor import ExtractionResult
from .layouts import NORMAL_MONITOR

TOLERANCES: dict[str, float] = {
    "heart_rate": 3,
    "spo2": 2,
    "systolic_bp": 4,
    "diastolic_bp": 4,
    "respiratory_rate": 2,
    "temperature": 0.2,
    "mean_arterial_pressure": 4,
}

# Waveform area of the normal layout (fractions of the warped image).
_WAVEFORM_RECT = (0.000, 0.072, 0.841, 0.810)


@dataclass
class ConfirmedValue:
    value: float
    confidence: float | None   # lowest confidence among agreeing samples
    samples: int               # how many samples agreed


class TemporalConfirmer:
    def __init__(self, window: int = 5, needed: int = 3):
        self.window = window
        self.needed = needed
        # field -> deque of (value, confidence) or (None, None) per cycle
        self._history: dict[str, deque] = {}

    def add(self, result: ExtractionResult) -> dict[str, ConfirmedValue]:
        ok = result.ok_values()
        conf_by_field: dict[str, float | None] = {}
        for reading in result.readings:
            if reading.status == "OK":
                for name in reading.values:
                    conf_by_field[name] = reading.confidence
        confirmed: dict[str, ConfirmedValue] = {}
        for name in set(ok) | set(self._history):
            hist = self._history.setdefault(name, deque(maxlen=self.window))
            hist.append((ok.get(name), conf_by_field.get(name)))
            present = [(v, c) for v, c in hist if v is not None]
            if len(present) < self.needed:
                continue
            median = float(np.median([v for v, _ in present]))
            tol = TOLERANCES.get(name, 3)
            agreeing = [(v, c) for v, c in present
                        if abs(v - median) <= tol]
            if len(agreeing) >= self.needed:
                confs = [c for _, c in agreeing if c is not None]
                confirmed[name] = ConfirmedValue(
                    value=float(np.median([v for v, _ in agreeing])),
                    confidence=min(confs) if confs else None,
                    samples=len(agreeing))
        return confirmed


class FreshnessTracker:
    """Pixel-based staleness detection (see module docstring)."""

    def __init__(self, feed_frozen_s: float = 4.0,
                 display_static_s: float = 5.0):
        self.feed_frozen_s = feed_frozen_s
        self.display_static_s = display_static_s
        self._prev_small: np.ndarray | None = None
        self._prev_wave: np.ndarray | None = None
        self._last_feed_motion: datetime | None = None
        self._last_wave_motion: datetime | None = None

    def add(self, warped: np.ndarray, layout: str | None,
            now: datetime) -> tuple[str, list[str]]:
        small = cv2.resize(cv2.cvtColor(warped, cv2.COLOR_BGR2GRAY),
                           (160, 90))
        if self._prev_small is None:
            self._prev_small = small
            self._last_feed_motion = now
            self._last_wave_motion = now
            return "UNKNOWN", ["first frame"]
        feed_diff = float(np.mean(np.abs(
            small.astype(np.int16) - self._prev_small.astype(np.int16))))
        self._prev_small = small
        if feed_diff > 0.02:
            self._last_feed_motion = now

        if (self._last_feed_motion is not None
                and (now - self._last_feed_motion).total_seconds()
                > self.feed_frozen_s):
            return "STALE_FEED", [
                f"camera frames identical for "
                f">{self.feed_frozen_s:.0f}s — feed appears frozen"]

        if layout == NORMAL_MONITOR:
            h, w = warped.shape[:2]
            x0, y0, x1, y1 = (int(_WAVEFORM_RECT[0] * w),
                              int(_WAVEFORM_RECT[1] * h),
                              int(_WAVEFORM_RECT[2] * w),
                              int(_WAVEFORM_RECT[3] * h))
            wave = cv2.cvtColor(warped[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
            if self._prev_wave is not None and wave.shape == self._prev_wave.shape:
                changed = float(np.mean(np.abs(
                    wave.astype(np.int16)
                    - self._prev_wave.astype(np.int16)) > 25))
                if changed > 0.005:
                    self._last_wave_motion = now
            self._prev_wave = wave
            if (self._last_wave_motion is not None
                    and (now - self._last_wave_motion).total_seconds()
                    > self.display_static_s):
                return "STALE_DISPLAY_SUSPECT", [
                    f"no waveform motion for "
                    f">{self.display_static_s:.0f}s — displayed page may "
                    "be frozen (feed itself is live)"]
        return "FRESH", []
