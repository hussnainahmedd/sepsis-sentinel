"""Parse raw OCR text into typed vital-sign values.

Rules that keep the pipeline honest:
  * Missing markers ("--", "—", empty) parse to NOTHING — a missing
    reading is reported missing, never replaced by a guess.
  * Common OCR glyph confusions are corrected ONLY inside numeric
    context (O->0, l/I->1, S->5, B->8, comma->point for decimals).
  * A value that cannot be parsed is malformed, not "close enough".
  * No rescaling tricks: a temperature read as "372" stays 372 and is
    rejected later as implausible — the parser does not invent the
    decimal point Tesseract failed to see.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# Confusions seen when segment-style / LED-like digits go through OCR.
_CONFUSIONS = str.maketrans({
    "O": "0", "o": "0", "Q": "0",
    "l": "1", "I": "1",
    "S": "5", "s": "5",
    "B": "8",
    "Z": "2",
})

_MISSING_MARKERS = {"", "--", "—", "-", "..", ".", "%", "BPM", "MMHG"}


@dataclass
class Parsed:
    values: dict[str, float]  # scalar field -> value
    note: str = ""


def is_missing_text(text: str) -> bool:
    t = text.strip().strip("·•").strip()
    return t in _MISSING_MARKERS or bool(re.fullmatch(r"[-—\s.]*", t))


def _numeric_text(text: str) -> str:
    return text.translate(_CONFUSIONS)


def _first_int(text: str) -> int | None:
    m = re.search(r"\d{1,3}", _numeric_text(text))
    return int(m.group(0)) if m else None


def parse_int_group(text: str, field: str) -> Parsed | None:
    v = _first_int(text)
    if v is None:
        return None
    return Parsed({field: float(v)})


def parse_decimal_group(text: str, field: str) -> Parsed | None:
    t = _numeric_text(text).replace(",", ".")
    m = re.search(r"\d{1,3}(?:\.\d)?", t)
    if not m:
        return None
    try:
        return Parsed({field: float(m.group(0))})
    except ValueError:
        return None


_BP_PATTERN = re.compile(r"(\d{2,3})\s*[/|\\]\s*(\d{2,3})")


def parse_bp_group(text: str) -> Parsed | None:
    t = _numeric_text(text)
    m = _BP_PATTERN.search(t)
    if m:
        return Parsed({"systolic_bp": float(m.group(1)),
                       "diastolic_bp": float(m.group(2))})
    # Fallback: two bare numbers, systolic first (monitor prints S/D).
    nums = re.findall(r"\d{2,3}", t)
    if len(nums) >= 2:
        return Parsed({"systolic_bp": float(nums[0]),
                       "diastolic_bp": float(nums[1])},
                      note="bp separator not seen; positional parse")
    return None


def parse_bp_part(text: str, part: str) -> Parsed | None:
    """Parse ONE side of the BP pair from its sub-region crop.

    The systolic and diastolic sub-region crops overlap at the
    separator, so each side's text may contain the other side's
    digits. The separator is the anchor: systolic is the number
    BEFORE the first "/", diastolic the number AFTER it. Only when
    no separator is visible does the parser fall back to the first
    number in the crop (the crop is positioned over that side).
    """
    t = _numeric_text(text)
    if part == "sys":
        m = re.search(r"(\d{2,3})\s*[/|\\]", t)
        if m:
            return Parsed({"systolic_bp": float(m.group(1))})
        v = _first_int(t)
        return Parsed({"systolic_bp": float(v)}) if v is not None else None
    m = re.search(r"[/|\\]\s*(\d{2,3})", t)
    if m:
        return Parsed({"diastolic_bp": float(m.group(1))})
    v = _first_int(t)
    return Parsed({"diastolic_bp": float(v)}) if v is not None else None


def parse_map_group(text: str) -> Parsed | None:
    t = _numeric_text(text.upper().replace("MAP", " MAP "))
    m = re.search(r"MAP[^0-9]*(\d{2,3})", t)
    if m:
        return Parsed({"mean_arterial_pressure": float(m.group(1))})
    v = _first_int(text)
    if v is not None:
        return Parsed({"mean_arterial_pressure": float(v)},
                      note="MAP label not seen; positional parse")
    return None


def parse_group(kind: str, group: str, text: str) -> Parsed | None:
    """Dispatch on the ROI kind. `group` selects the scalar field(s)."""
    if kind == "int":
        field = next(iter(_group_fields(group)))
        return parse_int_group(text, field)
    if kind == "decimal":
        field = next(iter(_group_fields(group)))
        return parse_decimal_group(text, field)
    if kind == "bp":
        return parse_bp_group(text)
    if kind == "bp_sys":
        return parse_bp_part(text, "sys")
    if kind == "bp_dia":
        return parse_bp_part(text, "dia")
    if kind == "map":
        return parse_map_group(text)
    return None


def _group_fields(group: str) -> dict[str, str]:
    from .layouts import GROUP_FIELDS
    return GROUP_FIELDS[group]
