"""Tesseract OCR engine (subprocess, no extra Python dependency).

The engine reads a small preprocessed ROI image and returns the raw
text plus a mean word confidence (0-100). It knows nothing about vital
signs — parsing and validation live in parsing.py / validation.py.

Tesseract is invoked as `tesseract stdin stdout --psm N -c whitelist
tsv`, reading the PNG from stdin so no temporary files are needed. The
TSV output carries per-word confidences, which the pipeline uses for
low-confidence rejection — a reading Tesseract itself distrusts is
never silently trusted downstream.

If the tesseract binary is missing, OcrUnavailableError is raised with
installation instructions. There is NO fallback OCR and NO guessing.
"""
from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass

import cv2
import numpy as np

from .errors import OcrError, OcrUnavailableError

INSTALL_HINT = (
    "Tesseract OCR is not installed or not on PATH. "
    "Windows: install from https://github.com/UB-Mannheim/tesseract/wiki "
    "(choose 'Add to PATH' or set TESSERACT_PATH in .env). "
    "Linux: sudo apt install tesseract-ocr. macOS: brew install tesseract."
)


@dataclass
class OcrResult:
    text: str                     # words joined with single spaces
    confidence: float | None      # mean word confidence 0-100, None if no words
    words: list[tuple[str, float]]


class TesseractEngine:
    """Runs the tesseract CLI. `binary` may be a full path (Windows)."""

    def __init__(self, binary: str | None = None, timeout_s: float = 10.0):
        self.binary = binary or shutil.which("tesseract") or "tesseract"
        self.timeout_s = timeout_s
        if shutil.which(self.binary) is None and "\\" not in self.binary and "/" not in self.binary:
            raise OcrUnavailableError(INSTALL_HINT)
        if shutil.which(self.binary) is None:
            # An explicit path was given but does not resolve.
            import os
            if not os.path.exists(self.binary):
                raise OcrUnavailableError(
                    f"Tesseract binary not found at {self.binary!r}. {INSTALL_HINT}")

    def read(self, image: np.ndarray, whitelist: str, psm: int = 7) -> OcrResult:
        """OCR one preprocessed (binary, dark-on-light) ROI image."""
        ok, png = cv2.imencode(".png", image)
        if not ok:
            raise OcrError("failed to encode ROI image for tesseract")
        cmd = [self.binary, "stdin", "stdout", "--psm", str(psm)]
        if whitelist:
            cmd += ["-c", f"tessedit_char_whitelist={whitelist}"]
        cmd += ["tsv"]
        try:
            proc = subprocess.run(cmd, input=png.tobytes(),
                                  capture_output=True, timeout=self.timeout_s)
        except subprocess.TimeoutExpired as exc:
            raise OcrError(f"tesseract timed out after {self.timeout_s}s") from exc
        except FileNotFoundError as exc:
            raise OcrUnavailableError(INSTALL_HINT) from exc
        if proc.returncode != 0:
            raise OcrError(
                f"tesseract exited {proc.returncode}: "
                f"{proc.stderr.decode('utf-8', 'replace')[:200]}")
        return parse_tsv(proc.stdout.decode("utf-8", "replace"))


    def orientation(self, image: np.ndarray) -> int | None:
        """Tesseract OSD: degrees to rotate the image CLOCKWISE so its
        text stands upright (0/90/180/270), or None when OSD cannot
        tell. OSD frequently fails on monitor imagery (sparse, huge
        glyphs — "Too few characters"), so None is a normal outcome
        and callers must have a fallback; a number is only returned
        when OSD completed and reported one.
        """
        ok, png = cv2.imencode(".png", image)
        if not ok:
            return None
        try:
            proc = subprocess.run(
                [self.binary, "stdin", "stdout", "--psm", "0"],
                input=png.tobytes(), capture_output=True,
                timeout=self.timeout_s)
        except (subprocess.TimeoutExpired, FileNotFoundError):
            return None
        if proc.returncode != 0:
            return None
        for line in proc.stdout.decode("utf-8", "replace").splitlines():
            key, _, value = line.partition(":")
            if key.strip() == "Rotate":
                try:
                    deg = int(value.strip())
                except ValueError:
                    return None
                return deg if deg in (0, 90, 180, 270) else None
        return None


def parse_tsv(tsv: str) -> OcrResult:
    """Parse tesseract TSV output into text + mean word confidence."""
    words: list[tuple[str, float]] = []
    lines = tsv.splitlines()
    if not lines:
        return OcrResult(text="", confidence=None, words=[])
    header = lines[0].split("\t")
    try:
        i_text = header.index("text")
        i_conf = header.index("conf")
        i_level = header.index("level")
    except ValueError:
        return OcrResult(text="", confidence=None, words=[])
    for line in lines[1:]:
        parts = line.split("\t")
        if len(parts) <= max(i_text, i_conf, i_level):
            continue
        if parts[i_level] != "5":  # word level
            continue
        text = parts[i_text].strip()
        if not text:
            continue
        try:
            conf = float(parts[i_conf])
        except ValueError:
            conf = -1.0
        if conf < 0:
            continue
        words.append((text, conf))
    if not words:
        return OcrResult(text="", confidence=None, words=[])
    mean_conf = sum(c for _, c in words) / len(words)
    return OcrResult(text=" ".join(w for w, _ in words),
                     confidence=mean_conf, words=words)
