# SEPSIS SENTINEL — Camera Agent

Local camera layer for the V2 camera-monitoring upgrade. Runs **on the
demo laptop only** — it is never deployed to Render/Vercel. The raw
camera feed never leaves the local Wi-Fi network; only extracted,
validated numbers are sent to the backend.

Stage 1 (capture) and Stage 3 (OCR + ingestion + clinical rules) are
implemented. The agent reads the bedside-monitor screen with OCR,
temporally confirms the readings, and posts CONFIRMED values to the
backend, which stores them as `CAMERA_OCR` observations — a parallel
channel that never overwrites the simulator's displayed vitals — and
runs NEWS2 / sepsis / cardiac / trend rules that raise dashboard
alerts with audible alarms.

## Cameras

| Source | Status | Stream |
|---|---|---|
| OnePlus 8 + **IP Webcam** app (Android) | Primary | `http://<phone-ip>:8080/video` (MJPEG) |
| ESP32-CAM (CameraWebServer sketch) | Interface ready, hardware test pending | `http://<ip>:81/stream` (MJPEG) |
| Image files on disk | Working (used by tests) | — |

All cameras implement the same `FrameSource` interface
(`camera_agent/sources.py`), so OCR and later stages never depend on a
specific camera.

### ESP32-CAM test procedure (hardware test still pending)

The adapter (`Esp32CamSource`) and configuration are ready; the
physical board has NOT been tested yet — do not treat this section
as a passed test.

1. Flash the Arduino **CameraWebServer** example to the ESP32-CAM
   (via the MB USB programmer board), set your Wi-Fi credentials,
   and note the IP address from the serial monitor. The stream is
   served on port **81**, path **/stream**.
2. In `.env` set:
   ```
   CAMERA_SOURCE=esp32
   CAMERA_HOST=<esp32-ip>
   ```
   (or pass `--source esp32 --host <esp32-ip>` on the command line).
3. Verify the feed only (no OCR, nothing is sent anywhere):
   ```
   python check_camera.py --source esp32 --duration 60
   ```
   Success = frames counted at a steady FPS with 0 failed reads.
4. Then run OCR print-only: `python run_ocr.py --source esp32`
   and confirm readings appear before ever using `--send`.

## Windows Installation

1. Install **Python 3.12** from python.org (tick "Add python.exe to PATH").
2. Open PowerShell in this `camera-agent` folder:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

3. On the OnePlus 8: install **IP Webcam** (free, Play Store), connect
   the phone to the **same Wi-Fi** as the laptop, open the app, scroll
   down and tap **Start server**. Note the address it shows, e.g.
   `http://192.168.1.105:8080`.

4. Configure the agent — copy `.env.example` to `.env` and set either
   `CAMERA_STREAM_URL` (full URL ending in `/video`) or `CAMERA_HOST`
   (just the phone's IP). The `.env` file is git-ignored; never commit
   real credentials.

## Verify the Feed (Stage 1 acceptance check)

```powershell
.\.venv\Scripts\Activate.ps1
python check_camera.py --duration 60
```

Expected: `RESULT: camera feed is working.` with a frame count, fps,
and frame size — the phone must sustain the feed for the full 60 s.
Exit code is 0 on success, 1 on failure, with plain-language hints.

Quick self-test without a phone (uses sample images):

```powershell
python check_camera.py --source file --path <folder-of-images> --duration 5
```

## Run the Tests

```powershell
.\.venv\Scripts\Activate.ps1
python -m pytest tests -q
```

Tests use the file source and a fake video capture — no phone or
network needed.

## Troubleshooting

- **When reporting any problem**, run with a log file and attach it:
  `python run_ocr.py --log-file run_ocr.log` — the file records the
  camera connection, every frame cycle, OCR results, validation
  failures, and backend responses/failures with timestamps.
- **Could not open stream** — phone and laptop on different Wi-Fi;
  IP Webcam server not started; wrong IP (it changes per network);
  Windows Firewall blocking Python (allow it on Private networks).
- **Feed stalls mid-check** — weak Wi-Fi signal; move the phone closer
  to the router; lower the resolution in IP Webcam (Video preferences).
- **Phone overheats** — keep it plugged in; lower stream resolution/FPS
  in IP Webcam for long demos.

## Safety Notes

- The camera feed stays on the local network. Never expose it through a
  public tunnel or port forwarding.
- Credentials/tokens live only in `.env` or environment variables.
- This is a research-prototype demonstration tool — not a medical device.

## Stage 3 — OCR, ingestion and clinical rules

### Install Tesseract (required for OCR)

- **Windows:** install from https://github.com/UB-Mannheim/tesseract/wiki
  (tick "Add to PATH", or set `TESSERACT_PATH` in `.env`).
- **Linux:** `sudo apt install tesseract-ocr` · **macOS:** `brew install tesseract`

Without Tesseract the agent refuses to guess — it prints install
instructions and exits. There is no fallback OCR and no invented data.

### Commands

```powershell
# 1. Verify the camera feed (Stage 1 acceptance, 60 s)
python check_camera.py

# 2. See the OCR live (print-only, sends NOTHING)
python run_ocr.py
python run_ocr.py --layout ocr          # force a layout if auto-detect is unsure

# 3. Full pipeline: confirmed readings -> backend rules -> alarms
python run_ocr.py --send --patient P-1047
#    (patient = whichever monitored patient the camera watches;
#     add --suspected-infection for the sepsis-screening scenario)

# 4. Calibration: check the ROI boxes land on the digits; nudge if not
python calibrate_ocr.py --layout ocr
python calibrate_ocr.py --layout normal --group heart_rate --dx 0.010 --scale 1.05

# 5. Accuracy benchmark (synthetic suite, or your own photos + expected.json)
python benchmark_ocr.py --generate C:\ocrbench
python benchmark_ocr.py --dir C:\ocrbench
```

`.env` keys for Stage 3: `CAMERA_PATIENT_ID`, `BACKEND_URL`,
`DEMO_TOKEN`, `CAMERA_SUSPECTED_INFECTION` (see `.env.example`).

### How a reading earns trust (safety pipeline)

1. The screen is located by its bright content and rectified; the
   layout (**NORMAL_MONITOR** primary, **OCR_MODE** optional) is
   auto-detected — if uncertain, NOTHING is read or sent.
2. Each vital is OCR'd with several preprocessing variants; the most
   confident parse wins. Unreadable = `MISSING`/`MALFORMED`, never a guess.
3. Values are plausibility-checked (physiological ranges) and
   cross-checked (systolic > diastolic; MAP vs BP-derived MAP).
4. A value is **confirmed** only when 3 of the last 5 cycles agree —
   a single OCR mistake can never confirm anything.
5. Freshness is judged from the pixels (frozen feed / static display
   detection), never from the monitor's own "LIVE" label.
6. Only confirmed values are posted. The backend re-validates them,
   checks the patient is currently monitored, stores them as
   `CAMERA_OCR`, and evaluates the rules.

### Clinical rules (backend, `app/services/`)

- **NEWS2** — the complete official RCP chart, adult SpO₂ Scale 1.
  Camera measures 5 of 7 parameters, so scores are labeled
  **partial** with the missing parameters named (supplemental
  oxygen, consciousness) — never presented as a complete score.
- **Possible sepsis-related deterioration** — suspected infection +
  NEWS2 ≥ 5 (or a red parameter with NEWS2 ≥ 3) raises
  "POSSIBLE SEPSIS-RELATED DETERIORATION — CLINICAL REVIEW REQUIRED".
  qSOFA appears as supplementary context only.
- **Possible cardiac emergency** — severe HR/BP/SpO₂ abnormalities
  or sudden deterioration raise "POSSIBLE CARDIAC EMERGENCY —
  IMMEDIATE ASSESSMENT REQUIRED". Vital signs cannot confirm or
  exclude a heart attack; the alert says so and recommends 12-lead
  ECG + troponin assessment per clinician judgement.
- **Trends** — 5/15/30-minute windows (demonstration thresholds:
  HR +≥20, RR +≥5, SpO₂ −≥3, SBP −≥20 over 15 min) raise early
  warnings before critical bands are reached.
- **Alarms** — Level 1 early warning (single beep), Level 2 urgent
  (repeating), Level 3 emergency (repeating, distinct pattern) in
  the dashboard + patient monitor, with acknowledge / silence /
  resolve — every transition audit-logged. A silenced alarm stays
  visibly active until resolved.

No numerical probability of sepsis or heart attack is ever computed
or displayed from these thresholds. All thresholds are
demonstration values requiring qualified clinical review before
any real hospital use. Research prototype — not for clinical use.

## Known limitations

- **Normal Mode MAP confidence.** In the Normal bedside layout, MAP is
  micro-print inside the NIBP tile ("MMHG · MAP 68") and Tesseract's
  token confidence for it is typically ~0 even when the digits are read
  correctly. Such a read is accepted ONLY when it agrees with the
  BP-derived MAP, (systolic + 2 × diastolic) / 3, within tolerance. A
  MAP accepted this way is a **calculated corroboration, not an
  independently OCR-confirmed value**: the reading's detail string says
  so, and the observation payload carries
  `"derived_corroboration": true` on the MAP field. The derivation
  never substitutes for a read — if the printed MAP cannot be read at
  all, MAP stays MISSING; if it disagrees with the BP calculation, it
  is rejected as INCONSISTENT. In OCR Mode, MAP is large print and is
  read independently at normal confidence.
- OCR accuracy figures in this project are measured on the committed
  real-frame fixtures and the synthetic benchmark; a different monitor,
  camera distance, or lighting can change them. Re-run
  `capture_debug.py` against the actual rig before trusting a new
  setup.
