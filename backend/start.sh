#!/usr/bin/env bash
# start.sh — Render start for sepsis-sentinel-backend (native Python runtime).
#
# Puts the vendored Tesseract tree (created by build.sh into
# ./vendor/tesseract) on PATH so the OCR engine's shutil.which("tesseract")
# resolves to it, and points the dynamic loader + Tesseract's data lookup
# at the extracted libraries / traineddata. Then starts the app exactly as
# the previous startCommand did.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")"

VENDOR_DIR="$PWD/vendor/tesseract"
export PATH="$VENDOR_DIR/usr/bin:$PATH"
export LD_LIBRARY_PATH="$VENDOR_DIR/usr/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export TESSDATA_PREFIX="$VENDOR_DIR/usr/share/tesseract-ocr/5/tessdata"

exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-10000}"
