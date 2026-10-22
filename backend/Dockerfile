# SEPSIS SENTINEL backend — Docker runtime (Option B Phase 0).
#
# Exists because the OCR pipeline (app.ocr) shells out to the
# Tesseract system binary, which Render's native Python runtime
# cannot install. Switching the existing service to the Docker
# runtime uses this file; the native runtime ignores it.
# Rollback = switch the service runtime back to Python — the
# native deploy (render.yaml / pip install + uvicorn) is unchanged.
FROM python:3.12-slim

# Tesseract OCR engine binary + its runtime libraries, the English
# language data (eng.traineddata — the OCR language model), and the
# orientation/script data (osd.traineddata — required by the
# pipeline's OSD orientation correction; it ships in its own package
# and is NOT pulled in by tesseract-ocr alone).
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng tesseract-ocr-osd \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Shell form so ${PORT} expands (Render sets PORT; 10000 is its
# default when unset).
CMD uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-10000}
