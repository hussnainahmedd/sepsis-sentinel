"""Locate the monitor's bright content in a camera frame and rectify.

The camera looks at a laptop screen at an angle, so vital-sign
regions cannot be cropped from the raw frame directly. This module
rectifies the frame into a canonical 1280x720 image whose reference
is the monitor's bright CONTENT (digits, waveforms, labels): the
minimum-area rectangle enclosing it.

Why content, and why a fitted rectangle: the screen is mostly black,
so its physical edges are nearly invisible in a dim room, and the
card's 1px border is thinner than camera blur. The bright content
spans the card almost edge to edge in a stable pattern (header text
top, unit lines bottom, waveform labels left, header status text
right), so its extent is a repeatable reference. A fitted RECTANGLE
is used rather than the four extreme content points on purpose:
extremes are individual glyphs (the footer's corner, one tile's
last digit), and a quad through them shears the image — digits lean
and break. A rectangle fit keeps digits upright; its uniform scale
error is absorbed by generous ROIs and the calibration nudges
(calibration.json). For the near-frontal camera angles of the demo
this approximation is well within tolerance.

If the content is implausible (too small, wrong aspect), the
function returns None and the caller falls back to the full frame
(manual alignment); the extraction result records
screen_detected=False so the operator knows the geometry is
unverified.

Orientation: a phone mounted upside down delivers 180°-rotated
frames. The content rectangle is identical either way up, so the
warp cannot tell — the TEXT can. normalize_orientation() asks
Tesseract OSD first; OSD usually refuses monitor imagery, so the
decider is a label-legibility probe: OCR the warped screen under
both hypotheses and count confident matches against the monitor's
own label vocabulary. Upside-down text never OCRs into real words
("BLOOD", "PRESSURE", "MONITORING"...), so a single confident word
settles it; when neither orientation produces one, the image is
left as-is (upright is the safe assumption) and extraction's own
validation remains the guard.
"""
from __future__ import annotations

import re
from typing import TYPE_CHECKING

import cv2
import numpy as np

if TYPE_CHECKING:
    from .ocr_engine import TesseractEngine

CANONICAL_W = 1280
CANONICAL_H = 720

# Bright-content threshold: digits/waveforms/labels are V>=150; the
# dim page footer (~89) and card border (~45) stay below this, so the
# reference tracks the monitor content, not the page furniture.
_CONTENT_THRESHOLD = 110


def content_mask(image: np.ndarray) -> np.ndarray:
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    _, mask = cv2.threshold(gray, _CONTENT_THRESHOLD, 255,
                            cv2.THRESH_BINARY)
    return mask


def _order_corners(pts: np.ndarray) -> np.ndarray:
    """Order 4 points as top-left, top-right, bottom-right, bottom-left."""
    pts = pts.reshape(4, 2).astype(np.float32)
    s = pts.sum(axis=1)
    d = np.diff(pts, axis=1).ravel()
    return np.array([
        pts[np.argmin(s)],   # tl: smallest x+y
        pts[np.argmin(d)],   # tr: smallest y-x
        pts[np.argmax(s)],   # br: largest x+y
        pts[np.argmax(d)],   # bl: largest y-x
    ], dtype=np.float32)


def _content_quad(mask: np.ndarray) -> np.ndarray | None:
    """Minimum-area rectangle around all bright content, as a quad."""
    points = cv2.findNonZero(mask)
    if points is None or len(points) < 200:
        return None
    rect = cv2.minAreaRect(points)
    box = cv2.boxPoints(rect)
    return _order_corners(box)


def _content_quad_peeled(mask: np.ndarray) -> np.ndarray | None:
    """Content quad with page furniture peeled off top and bottom.

    A photograph of the real app page contains bright text OUTSIDE
    the monitor card: the page nav above it and the disclaimer line
    below it. Those lines stretch the content hull until its aspect
    fails the plausibility gate, even though the card itself is
    plainly visible. The furniture is separated from the card by
    dark gaps (rows carrying only a few bright pixels — the screen's
    edge glow), so: find the first long dark gap below some content
    in the top part of the frame and the last long dark gap above
    some content in the bottom part, drop everything outside them,
    and fit the rectangle to what remains — the card's content.
    """
    frame_h, frame_w = mask.shape
    rows = np.count_nonzero(mask, axis=1)
    # A row belongs to content when it carries more than the edge
    # glow (a few px); furniture text rows carry hundreds.
    row_is_content = rows > max(6.0, 0.004 * frame_w)
    min_gap = max(8, int(0.012 * frame_h))

    def gaps() -> list[tuple[int, int]]:
        out: list[tuple[int, int]] = []
        start: int | None = None
        for y in range(frame_h):
            if not row_is_content[y]:
                if start is None:
                    start = y
            elif start is not None:
                out.append((start, y))
                start = None
        if start is not None:
            out.append((start, frame_h))
        return [(a, b) for a, b in out if b - a >= min_gap]

    content_rows = np.nonzero(row_is_content)[0]
    if len(content_rows) == 0:
        return None
    y_lo, y_hi = 0, frame_h
    for a, b in gaps():
        if a > content_rows[0] and b <= int(0.40 * frame_h):
            y_lo = b  # first long gap under some top content
            break
    for a, b in reversed(gaps()):
        if b < content_rows[-1] + 1 and a >= int(0.60 * frame_h):
            y_hi = a  # last long gap above some bottom content
            break
    if y_hi - y_lo < 0.25 * frame_h:
        return None
    strip = np.zeros_like(mask)
    strip[y_lo:y_hi, :] = mask[y_lo:y_hi, :]
    return _content_quad(strip)


def _smooth(d: np.ndarray, win: int) -> np.ndarray:
    """Moving average with windows clipped (not zero-padded) at edges."""
    n = len(d)
    if n == 0 or win <= 1:
        return d.astype(np.float64)
    cs = np.concatenate([[0.0], np.cumsum(d, dtype=np.float64)])
    half = win // 2
    idx = np.arange(n)
    a = np.maximum(0, idx - half)
    b = np.minimum(n, idx + half + 1)
    return (cs[b] - cs[a]) / (b - a)


# A foreign bright surface photographed beside the monitor — the
# wooden desk in the evaluation rig — is uniformly bright, so its
# columns carry a high, flat bright-pixel density (>=45% of the
# column) from the frame edge inward. Between it and the screen sits
# the bezel: a valley where density collapses (<=22%) before the
# screen's own glyph columns resume (>=30%). The screen's hazy right
# edge also forms a dense slab, but glyph columns bridge it to the
# tiles (most columns in between stay >=30%), so the bridge test
# below rejects it — only a slab separated from content by a clean
# valley is stripped.
_SLAB_DENSITY = 0.45
_SLAB_MIN_FRAC = 0.03     # slab must hug the edge for >= 3% of width
_SLAB_MAX_FRAC = 0.45     # ...but never cover more than 45% of it
_VALLEY_DENSITY = 0.22
_RESUME_DENSITY = 0.30
_SEARCH_FRAC = 0.12       # valley + resume must complete within 12%
_BRIDGE_MAX = 0.25        # <=25% of valley-span columns may be dense


def _slab_cut(d: np.ndarray, width: int) -> int | None:
    """Cut index for a foreign slab hugging the profile's left edge.

    `d` is the smoothed bright-column density. Returns the first
    content column after the slab's bezel valley, or None when the
    edge is genuine screen content.
    """
    slab = 0
    while slab < width and d[slab] >= _SLAB_DENSITY:
        slab += 1
    if slab < _SLAB_MIN_FRAC * width or slab > _SLAB_MAX_FRAC * width:
        return None
    horizon = min(width, slab + int(_SEARCH_FRAC * width))
    if horizon - slab < 4:
        return None
    m = slab + int(np.argmin(d[slab:horizon]))
    if d[m] > _VALLEY_DENSITY:
        return None
    cut = next((i for i in range(m, width) if d[i] >= _RESUME_DENSITY),
               None)
    if cut is None or cut - slab > int(_SEARCH_FRAC * width):
        return None
    bridge = d[slab:cut]
    if len(bridge) and float(np.mean(bridge >= _RESUME_DENSITY)) \
            > _BRIDGE_MAX:
        return None  # glyph columns bridge slab to content: it IS the
        # screen (e.g. a washed-out panel edge), not a foreign surface
    return cut


def _strip_edge_slabs(mask: np.ndarray) -> np.ndarray:
    """Zero mask columns belonging to foreign edge slabs (see above)."""
    h, w = mask.shape
    if h == 0 or w == 0:
        return mask
    d = np.count_nonzero(mask, axis=0) / float(h)
    d = _smooth(d, max(5, int(0.012 * w)))
    cut_l = _slab_cut(d, w)
    cut_r = _slab_cut(d[::-1].copy(), w)
    if cut_l is None and cut_r is None:
        return mask
    out = mask.copy()
    if cut_l is not None:
        out[:, :cut_l] = 0
    if cut_r is not None:
        out[:, w - cut_r:] = 0
    return out


def _plausible(quad: np.ndarray, frame_w: int, frame_h: int) -> bool:
    area = cv2.contourArea(quad.reshape(-1, 1, 2))
    if area < 0.15 * frame_w * frame_h:
        return False
    (tl, tr, br, bl) = quad
    width = max(np.linalg.norm(tr - tl), np.linalg.norm(br - bl))
    height = max(np.linalg.norm(bl - tl), np.linalg.norm(br - tr))
    if height <= 0:
        return False
    return 1.15 <= width / height <= 2.4


def detect_screen_quad(image: np.ndarray) -> np.ndarray | None:
    """Return the content reference quad (tl, tr, br, bl) or None."""
    frame_h, frame_w = image.shape[:2]
    mask = _strip_edge_slabs(content_mask(image))
    quad = _content_quad(mask)
    if quad is None or not _plausible(quad, frame_w, frame_h):
        # The plain hull failed — on photographs of the real page the
        # usual cause is bright page furniture (nav / disclaimer)
        # stretching the hull. Retry with the furniture peeled off.
        quad = _content_quad_peeled(mask)
        if quad is None or not _plausible(quad, frame_w, frame_h):
            return None
    return quad


def warp_screen(image: np.ndarray,
                quad: np.ndarray | None) -> tuple[np.ndarray, bool]:
    """Warp the content quad to the canonical 1280x720 image.

    Returns (warped, detected). With quad=None the full frame is
    resized instead (manual-alignment fallback).
    """
    if quad is None:
        resized = cv2.resize(image, (CANONICAL_W, CANONICAL_H),
                             interpolation=cv2.INTER_AREA)
        return resized, False
    dst = np.array([[0, 0], [CANONICAL_W - 1, 0],
                    [CANONICAL_W - 1, CANONICAL_H - 1],
                    [0, CANONICAL_H - 1]], dtype=np.float32)
    matrix = cv2.getPerspectiveTransform(quad.astype(np.float32), dst)
    warped = cv2.warpPerspective(image, matrix, (CANONICAL_W, CANONICAL_H))
    return warped, True


# ---------------------------------------------------------------------
# Orientation: the warp cannot tell upside down from upright — the
# monitor's own printed labels can.
# ---------------------------------------------------------------------

# Words printed on the monitor UI in BOTH layouts (tile/row labels,
# header, banners). Upside-down, none of them OCR into themselves.
_LABEL_VOCAB = frozenset({
    "HEART", "RATE", "SPO2", "BLOOD", "PRESSURE", "RESP", "RESPIRATION",
    "TEMPERATURE", "TEMP", "MAP", "NIBP", "MMHG", "BPM", "ECG",
    "MONITORING", "ICU", "SIMULATED", "MONITOR", "LIVE", "STALE",
    "ALERT", "RISK", "PULSE", "BREATHS", "CRITICAL", "HOSPITAL",
    "SIMULATOR", "VIRTUAL", "RESEARCH",
})

_PROBE_WIDTH = 800        # probe image width: labels stay legible
_PROBE_MIN_CONF = 30.0    # a "confident" vocabulary word

_ROTATE_CODES = {90: cv2.ROTATE_90_CLOCKWISE,
                 180: cv2.ROTATE_180,
                 270: cv2.ROTATE_90_COUNTERCLOCKWISE}


def _probe_image(image: np.ndarray) -> np.ndarray:
    """Downscaled, inverted-grayscale probe (dark text on white)."""
    h, w = image.shape[:2]
    scale = _PROBE_WIDTH / max(w, 1)
    small = cv2.resize(image, (_PROBE_WIDTH, max(1, int(h * scale))),
                       interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    return cv2.bitwise_not(gray)


def _label_score(engine: "TesseractEngine", image: np.ndarray) -> float:
    """Summed confidence of monitor-label words found in the image."""
    try:
        result = engine.read(_probe_image(image), "", psm=11)
    except Exception:
        return 0.0
    score = 0.0
    for text, conf in result.words:
        norm = re.sub(r"[^A-Z0-9]", "", text.upper())
        if norm in _LABEL_VOCAB and conf >= _PROBE_MIN_CONF:
            score += conf
    return score


def normalize_orientation(warped: np.ndarray,
                          engine: "TesseractEngine"
                          ) -> tuple[np.ndarray, int, str]:
    """Return (image, degrees_rotated, method) with text upright.

    method is "osd" (Tesseract orientation detection), "labels"
    (the vocabulary probe decided) or "assumed" (no evidence either
    way — image returned unchanged). Rotating is the ONLY change
    ever made here; a wrong decision is still caught downstream by
    per-field plausibility validation, never silently trusted.
    """
    deg = engine.orientation(_probe_image(warped))
    if deg is not None:
        if deg == 0:
            return warped, 0, "osd"
        return cv2.rotate(warped, _ROTATE_CODES[deg]), deg, "osd"
    if _label_score(engine, warped) > 0:
        return warped, 0, "labels"
    flipped = cv2.rotate(warped, cv2.ROTATE_180)
    if _label_score(engine, flipped) > 0:
        return flipped, 180, "labels"
    return warped, 0, "assumed"


def prepare_screen(image: np.ndarray, engine: "TesseractEngine"
                   ) -> tuple[np.ndarray, bool, int, str]:
    """Detect + warp + orient: the canonical screen for extraction.

    Returns (warped_upright, screen_detected, degrees_rotated,
    orientation_method).
    """
    quad = detect_screen_quad(image)
    warped, detected = warp_screen(image, quad)
    warped, deg, method = normalize_orientation(warped, engine)
    return warped, detected, deg, method


def detect_digit_bands(warped: np.ndarray) -> list[tuple[float, float]] | None:
    """Locate the three digit bands of the OCR-mode tile grid.

    The bedside page does not always render at the geometry the fixed
    ROI fractions were measured on (a different viewport height —
    fullscreen vs windowed, a header/banner row present or absent —
    shifts the tile rows, increasingly toward the bottom). The digits
    themselves are the ground truth: they are large, saturated glyphs,
    so a saturation-gated row profile separates the three digit bands
    cleanly from the thin label rows above them, the banner rows at
    the top, and the footer. Returns the bands as (y0, y1) height
    fractions sorted top-to-bottom, or None when exactly three
    plausible bands are not found (the caller then keeps the fixed
    ROIs — detection failure must never move a reading).
    """
    h, w = warped.shape[:2]
    if h == 0 or w == 0:
        return None
    hsv = cv2.cvtColor(warped, cv2.COLOR_BGR2HSV)
    glyph = (hsv[:, :, 1] > 80) & (hsv[:, :, 2] > 110)
    x0, x1 = int(0.02 * w), int(0.98 * w)
    prof = glyph[:, x0:x1].sum(axis=1).astype(np.float64)
    prof = _smooth(prof, 9)
    thr = 0.04 * w
    lo, hi = int(0.12 * h), int(0.97 * h)
    bands: list[tuple[float, float]] = []
    y = 0
    while y < h:
        if prof[y] > thr:
            a = y
            while y < h and prof[y] > thr:
                y += 1
            b = y - 1
            if a >= lo and b <= hi and 0.05 * h <= (b - a + 1) <= 0.22 * h:
                bands.append((a / h, b / h))
        else:
            y += 1
    return bands if len(bands) == 3 else None
