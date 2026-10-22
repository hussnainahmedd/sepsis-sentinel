"""Server-side port of the camera OCR pipeline (Option B, Phase 0).

These modules are the camera agent's verified OCR pipeline (screen
geometry/orientation, layout detection, field extraction, parsing,
validation) copied into the backend so browser-uploaded frames can
be measured without the Windows agent. Differences from the agent
copies are limited to import context plus two Phase 0 hooks:
``Calibration.default()`` (packaged calibration.json with an
OCR_CALIBRATION_PATH env override) and
``VitalSignExtractor.extract(..., prepared=...)`` so the frames
endpoint can time pipeline stages without warping twice.

Phase 0 is measurement only: nothing in this package touches the
database, the camera alert registry, or the ingest path.
"""
