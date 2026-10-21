"""Physiological plausibility and cross-field consistency checks.

OCR can be confidently wrong (a smudge turns 8 into 9 with high
Tesseract confidence). These checks are the second line of defence:
values outside demonstration-plausible physiology, or that contradict
each other, are rejected or flagged — never silently repaired.

Ranges are deliberately wide (a deteriorating simulated patient must
pass) but bounded by what a living patient monitor could ever show.
"""
from __future__ import annotations

RANGES: dict[str, tuple[float, float]] = {
    "heart_rate": (20, 250),
    "spo2": (50, 100),
    "systolic_bp": (50, 260),
    "diastolic_bp": (20, 160),
    "respiratory_rate": (4, 60),
    "temperature": (30.0, 43.0),
    "mean_arterial_pressure": (30, 200),
}

# How far a read MAP may sit from the BP-derived MAP before the pair is
# called inconsistent (mmHg). Real monitors compute MAP themselves;
# OCR noise on either side eats a few mmHg.
MAP_CONSISTENCY_TOLERANCE = 8.0


def check_value(field: str, value: float) -> str | None:
    """None if plausible, else a human-readable rejection reason."""
    lo, hi = RANGES[field]
    if value < lo or value > hi:
        return f"{field}={value:g} outside plausible range {lo:g}-{hi:g}"
    return None


def check_consistency(values: dict[str, float]) -> dict[str, str]:
    """Cross-field issues keyed by the field they incriminate."""
    issues: dict[str, str] = {}
    sbp = values.get("systolic_bp")
    dbp = values.get("diastolic_bp")
    mapv = values.get("mean_arterial_pressure")
    if sbp is not None and dbp is not None and sbp <= dbp:
        issues["systolic_bp"] = (
            f"systolic {sbp:g} not above diastolic {dbp:g}")
    if sbp is not None and dbp is not None and mapv is not None:
        derived = (sbp + 2 * dbp) / 3.0
        if abs(mapv - derived) > MAP_CONSISTENCY_TOLERANCE:
            issues["mean_arterial_pressure"] = (
                f"MAP {mapv:g} inconsistent with BP-derived MAP "
                f"{derived:.0f} from {sbp:g}/{dbp:g}")
    return issues
