"""Synthetic bedside-monitor images for tests and benchmarks.

Renders representative versions of the two real BedsideMonitor
layouts (NORMAL_MONITOR and OCR_MODE) with known vital-sign values,
at the same geometry layouts.py expects, using PIL and a monospace
font similar to the frontend's. Camera effects (perspective, blur,
glare, noise, JPEG artefacts) can then be layered on to approximate
what the OnePlus 8 actually delivers.

These images stand in for camera frames in automated tests. They are
NOT a substitute for the physical acceptance run (phone pointed at
the real screen) — benchmark_ocr.py measures that on the real rig.
"""
from __future__ import annotations

import math
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .layouts import NORMAL_MONITOR, OCR_MODE

W, H = 1280, 720

_FONT_CANDIDATES = {
    "mono_bold": [
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
        "C:/Windows/Fonts/consolab.ttf",
    ],
    "sans": [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "C:/Windows/Fonts/arial.ttf",
    ],
    "sans_bold": [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
    ],
}


def _font(kind: str, size: int):
    for path in _FONT_CANDIDATES[kind]:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


# RGB versions of the frontend monitor colours.
C_HR = (61, 255, 115)
C_SPO2 = (56, 200, 255)
C_RESP = (255, 210, 62)
C_NIBP = (255, 107, 107)
C_TEMP = (255, 169, 77)
C_DIM = (150, 150, 150)
C_FAINT = (90, 90, 90)

DEFAULT_VALUES = {
    "heart_rate": 110,
    "spo2": 93,
    "systolic_bp": 99,
    "diastolic_bp": 61,
    "respiratory_rate": 27,
    "temperature": 39.1,
    "mean_arterial_pressure": 74,
}


def _fmt(values: dict, field: str, digits: int = 0) -> str:
    v = values.get(field)
    if v is None:
        return "--"
    return f"{v:.{digits}f}" if digits else f"{int(round(v))}"


def _bp_text(values: dict) -> str:
    s, d = values.get("systolic_bp"), values.get("diastolic_bp")
    if s is None or d is None:
        return "--/--"
    return f"{int(round(s))}/{int(round(d))}"


def _wave_points(kind: str, x0: int, x1: int, cy: int, amp: int,
                 phase: float = 0.0) -> list[tuple[float, float]]:
    pts = []
    n = x1 - x0
    for i in range(0, n, 6):
        t = i / n
        if kind == "ecg":
            p = (t * 3 + phase) % 1.0
            if p < 0.55:
                y = 0.05 * math.sin(p / 0.55 * math.pi)
            elif p < 0.62:
                y = -0.15
            elif p < 0.68:
                y = 1.0
            elif p < 0.74:
                y = -0.25
            else:
                y = 0.25 * math.sin((p - 0.74) / 0.26 * math.pi)
        elif kind == "pleth":
            p = (t * 3 + phase) % 1.0
            y = math.sin(min(p * 1.6, 1.0) * math.pi) ** 1.2
        else:  # resp
            y = 0.5 - 0.5 * math.cos((t * 1.5 + phase) * 2 * math.pi)
        pts.append((x0 + i, cy - y * amp))
    return pts


def render_monitor(values: dict | None = None, layout: str = NORMAL_MONITOR,
                   alarm: bool = False,
                   size: tuple[int, int] = (W, H)) -> np.ndarray:
    """Render one monitor screen image (BGR ndarray, like a Frame)."""
    values = {**DEFAULT_VALUES, **(values or {})}
    w, h = size
    sx, sy = w / W, h / H
    img = Image.new("RGB", size, (0, 0, 0))
    d = ImageDraw.Draw(img)

    def X(v: float) -> float:
        return v * w

    def Y(v: float) -> float:
        return v * h

    # Card outline + header
    d.rectangle([X(0.012), Y(0.095), X(0.988), Y(0.955)],
                outline=(45, 45, 45), width=2)
    d.text((X(0.025), Y(0.115)), "ICU-07", font=_font("sans_bold", int(20 * sy)),
           fill=(255, 255, 255))
    d.text((X(0.10), Y(0.118)), "P-1047 · ICU", font=_font("sans", int(15 * sy)),
           fill=C_DIM)
    d.text((X(0.90), Y(0.118)), "LIVE", font=_font("sans_bold", int(14 * sy)),
           fill=(80, 255, 140))
    yy = 0.152
    if alarm:
        d.rectangle([X(0.012), Y(yy), X(0.988), Y(yy + 0.046)],
                    fill=(190, 20, 30))
        d.text((X(0.025), Y(yy + 0.008)), "CRITICAL ALERT — Sepsis risk rising",
               font=_font("sans_bold", int(16 * sy)), fill=(255, 255, 255))
        yy += 0.046

    if layout == OCR_MODE:
        _render_ocr(d, values, X, Y, sy, yy)
        footer = ("SIMULATED MONITOR — values from the Virtual Hospital "
                  "Simulator · OCR MODE: fixed reading positions · "
                  "Research Prototype — Not for Clinical Use")
    else:
        _render_normal(d, values, X, Y, sy, yy)
        footer = ("SIMULATED MONITOR — values from the Virtual Hospital "
                  "Simulator · Waveforms are simulated illustrations, not "
                  "measured ECG signals · Research Prototype — Not for "
                  "Clinical Use")
    d.text((X(0.5), Y(0.968)), footer, font=_font("sans", int(11 * sy)),
           fill=C_FAINT, anchor="ma")
    return cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)


def _render_normal(d: ImageDraw.ImageDraw, values: dict, X, Y, sy,
                   top: float) -> None:
    rows = [
        ("ECG", "ecg", C_HR, _fmt(values, "heart_rate"), "BPM", 0.254),
        ("SpO2", "pleth", C_SPO2, _fmt(values, "spo2"), "%", 0.458),
        ("RESP", "resp", C_RESP, _fmt(values, "respiratory_rate"),
         "BREATHS/MIN", 0.662),
    ]
    big = _font("mono_bold", int(74 * sy))
    small = _font("sans_bold", int(13 * sy))
    for label, kind, color, value, unit, cy_frac in rows:
        cy = Y(cy_frac + (top - 0.152))
        pts = _wave_points(kind, int(X(0.03)), int(X(0.80)), int(cy),
                           int(52 * sy))
        d.line(pts, fill=color, width=max(2, int(2.4 * sy)))
        d.text((X(0.03), cy - 78 * sy), label, font=small, fill=color)
        d.text((X(0.832), cy), value, font=big, fill=color, anchor="lm")
        d.text((X(0.832), cy + 52 * sy), unit, font=small, fill=color)
    # Bottom tiles: NIBP (+ MAP in the unit line), TEMP
    mid = _font("mono_bold", int(62 * sy))
    unit_font = _font("sans", int(15 * sy))
    by = Y(0.838)
    d.text((X(0.03), by - 58 * sy), "NIBP", font=small, fill=C_NIBP)
    d.text((X(0.03), by), _bp_text(values), font=mid, fill=C_NIBP,
           anchor="lm")
    mapv = values.get("mean_arterial_pressure")
    map_txt = f"MMHG · MAP {int(round(mapv))}" if mapv is not None else "MMHG"
    d.text((X(0.03), Y(0.90)), map_txt, font=unit_font, fill=C_NIBP)
    d.text((X(0.515), by - 58 * sy), "TEMP", font=small, fill=C_TEMP)
    d.text((X(0.515), by), _fmt(values, "temperature", 1), font=mid,
           fill=C_TEMP, anchor="lm")
    d.text((X(0.515), by + 50 * sy), "°C", font=small, fill=C_TEMP)


def _render_ocr(d: ImageDraw.ImageDraw, values: dict, X, Y, sy,
                top: float) -> None:
    grid_top = top
    grid_h = 0.913 - grid_top
    tile_h = grid_h / 2
    tile_w = (0.988 - 0.012) / 3
    tiles = [
        ("HEART RATE", _fmt(values, "heart_rate"), "BPM", C_HR),
        ("SPO2", _fmt(values, "spo2"), "%", C_SPO2),
        ("BLOOD PRESSURE", _bp_text(values), "MMHG", C_NIBP),
        ("RESP RATE", _fmt(values, "respiratory_rate"), "/MIN", C_RESP),
        ("TEMPERATURE", _fmt(values, "temperature", 1), "°C", C_TEMP),
        ("MAP", _fmt(values, "mean_arterial_pressure"), "MMHG", C_NIBP),
    ]
    label_f = _font("sans_bold", int(17 * sy))
    value_f = _font("mono_bold", int(96 * sy))
    unit_f = _font("sans_bold", int(15 * sy))
    for i, (label, value, unit, color) in enumerate(tiles):
        col, row = i % 3, i // 3
        x0 = 0.012 + col * tile_w
        y0 = grid_top + row * tile_h
        d.rectangle([X(x0), Y(y0), X(x0 + tile_w), Y(y0 + tile_h)],
                    outline=(38, 38, 38), width=2)
        d.text((X(x0 + 0.016), Y(y0 + 0.02)), label, font=label_f,
               fill=color)
        d.text((X(x0 + 0.016), Y(y0 + tile_h * 0.52)), value,
               font=value_f, fill=color, anchor="lm")
        d.text((X(x0 + 0.016), Y(y0 + tile_h - 0.045)), unit,
               font=unit_f, fill=color)


# ---------------------------------------------------------------------
# Camera-effect simulation: turn a clean screen render into something
# that looks photographed (perspective, glare, blur, noise, JPEG).
# ---------------------------------------------------------------------

def embed_in_frame(screen_bgr: np.ndarray,
                   frame_size: tuple[int, int] = (1280, 720),
                   inset: float = 0.06,
                   jitter: float = 0.035,
                   seed: int = 0) -> np.ndarray:
    """Paste the screen into a dim 'room' frame at a slight angle."""
    rng = np.random.default_rng(seed)
    fw, fh = frame_size
    frame = np.full((fh, fw, 3), 16, dtype=np.uint8)
    # A lighter backdrop (wall) so the screen edges have contrast.
    frame[:, :] = (24, 22, 20)
    j = jitter * fw
    src = np.array([[0, 0], [screen_bgr.shape[1] - 1, 0],
                    [screen_bgr.shape[1] - 1, screen_bgr.shape[0] - 1],
                    [0, screen_bgr.shape[0] - 1]], dtype=np.float32)
    ix, iy = inset * fw, inset * fh
    dst = np.array([
        [ix + rng.uniform(-j, j), iy + rng.uniform(-j, j)],
        [fw - ix + rng.uniform(-j, j), iy + rng.uniform(-j, j)],
        [fw - ix + rng.uniform(-j, j), fh - iy + rng.uniform(-j, j)],
        [ix + rng.uniform(-j, j), fh - iy + rng.uniform(-j, j)],
    ], dtype=np.float32)
    m = cv2.getPerspectiveTransform(src, dst)
    warped = cv2.warpPerspective(screen_bgr, m, (fw, fh))
    mask = cv2.warpPerspective(
        np.full(screen_bgr.shape[:2], 255, dtype=np.uint8), m, (fw, fh))
    frame[mask > 0] = warped[mask > 0]
    return frame


def degrade(image: np.ndarray, blur: float = 0.0, noise: float = 0.0,
            brightness: float = 1.0, glare: float = 0.0,
            jpeg_q: int | None = None, seed: int = 0) -> np.ndarray:
    out = image.astype(np.float32) * brightness
    if glare > 0:
        h, w = image.shape[:2]
        yy, xx = np.mgrid[0:h, 0:w]
        dist = np.sqrt(((xx - w * 0.7) / w) ** 2 + ((yy - h * 0.25) / h) ** 2)
        veil = np.clip(1.0 - dist, 0, 1) ** 2 * glare * 255
        out += veil[:, :, None]
    out = np.clip(out, 0, 255).astype(np.uint8)
    if blur > 0:
        k = int(blur) * 2 + 1
        out = cv2.GaussianBlur(out, (k, k), 0)
    if noise > 0:
        rng = np.random.default_rng(seed)
        n = rng.normal(0, noise, out.shape).astype(np.float32)
        out = np.clip(out.astype(np.float32) + n, 0, 255).astype(np.uint8)
    if jpeg_q is not None:
        ok, enc = cv2.imencode(".jpg", out,
                               [cv2.IMWRITE_JPEG_QUALITY, jpeg_q])
        if ok:
            out = cv2.imdecode(enc, cv2.IMREAD_COLOR)
    return out
