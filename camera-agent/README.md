# SEPSIS SENTINEL — Camera Agent (Stage 1)

Local camera layer for the V2 camera-monitoring upgrade. Runs **on the
demo laptop only** — it is never deployed to Render/Vercel. The raw
camera feed never leaves the local Wi-Fi network; later stages send
only extracted numbers to the backend.

Stage 1 scope: capture frames from an interchangeable camera source and
verify the feed. **No OCR, no backend connection, no alerts yet.**

## Cameras

| Source | Status | Stream |
|---|---|---|
| OnePlus 8 + **IP Webcam** app (Android) | Primary | `http://<phone-ip>:8080/video` (MJPEG) |
| ESP32-CAM (CameraWebServer sketch) | Interface ready, hardware test pending | `http://<ip>:81/stream` (MJPEG) |
| Image files on disk | Working (used by tests) | — |

All cameras implement the same `FrameSource` interface
(`camera_agent/sources.py`), so OCR and later stages never depend on a
specific camera.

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
