# SEPSIS SENTINEL

**AI-Powered Autonomous Early Warning System for Sepsis**
*Interactive clinical command-center prototype*

> 🎤 Built for presentation at **Future Innovators Conference 2026** · Move & Pick · Centaurus Hall, Islamabad

> ⚠️ **Research Prototype — Not for Clinical Use.**
> This is a software-based clinical decision-support prototype, not a medical device.
> All patient IDs, vital signs and alerts are entirely fictional and simulated in-browser.
> It does not diagnose sepsis and does not replace physician judgment. Not FDA approved.

---

## What it is

SEPSIS SENTINEL integrates with a hospital's existing patient monitoring and clinical information
systems. It continuously receives patient vital signs automatically, analyzes how each patient's
condition changes over time, estimates early sepsis/deterioration risk, and alerts doctors and nurses
when a dangerous pattern develops.

**There is no manual vital-sign entry in the normal workflow** — a simulated hospital data server
streams realistic measurements into the dashboard every few seconds.

## Run it

No build step, no dependencies, works offline. Just open the file:

```
index.html
```

or serve it locally:

```bash
cd sepsis-sentinel
python3 -m http.server 8000
# open http://localhost:8000
```

Tip for the exhibition: open in Chrome/Edge, press **F** (or the ⛶ button) for fullscreen.

## Screens

| View | What it shows |
|---|---|
| **Overview** | Hospital Intelligence Dashboard — system status, risk summary cards (18 low / 3 moderate / 2 high / 1 critical), live 24-patient surveillance table, "AI Alerts — Last 60 Minutes" panel |
| **Patients** | Full surveillance list with risk-band filters and bed/ID search; click any row for AI analysis |
| **Patient AI Analysis** | Per-patient deep dive: current AI assessment, 6-hour risk trajectory chart, live vital cards, separate time-series charts for HR / RR / BP / SpO₂ / temperature, and an explainability panel ("Why did SEPSIS SENTINEL trigger this alert?") |
| **Alerts** | Full alert feed with acknowledge / view / open-patient actions |
| **Integration** | End-to-end data pipeline (bedside monitors → HL7/FHIR → integration server → temporal AI risk engine → alerts) plus connected-source status |
| **About System** | Project description, capabilities and medical-safety notices |

**Automatic clinical alert (Screen 3):** when a patient's risk crosses the critical threshold (≥ 80%),
a critical deterioration alert fires automatically — showing risk vs. previous risk, key changes,
recommendation, auto-notification status (doctor ✓, nursing station ✓, logged ✓), and
**Acknowledge / Open Patient / Escalate** actions.

## 🎬 Conference demo script (3 minutes)

1. **Hook (30s)** — Overview: "24 patients under surveillance, zero manual data entry. The AI scores every patient every minute." Point at ICU-07's red CRITICAL row.
2. **Drill in (45s)** — Click ICU-07 → Patient AI Analysis. Show the risk trajectory climbing 14% → 82%, the live vital cards, and the explainability panel: "It doesn't just say *risk* — it says *why*."
3. **The money moment (60s)** — Click **▶ Demo: Simulate Patient Deterioration**. The scenario rewinds ICU-07 to 57% and accelerates time. Watch vitals worsen live until risk crosses 80% — the **critical alert fires automatically**. Walk through Acknowledge → Open Patient → Escalate to Clinical Team.
4. **Architecture (30s)** — Integration tab: "In a real pilot this plugs into existing monitors via HL7/FHIR — no rip-and-replace."
5. **Close (15s)** — About tab: "Research prototype, not a medical device — built for clinical validation, not claims."

**If a judge asks…**
- *"How accurate is it?"* → "It's a research prototype — accuracy claims require clinical validation, which is the planned next step. The demo shows the workflow, not a validated model."
- *"Does it diagnose sepsis?"* → "No. It surfaces temporal patterns associated with elevated deterioration risk. The physician always decides."
- *"Where does data come from?"* → "In production: bedside monitors and HIS via HL7/FHIR. Here: a built-in simulator — no real patient data anywhere."

## How the simulation works

- 24 fictional patients (ICU + ward beds), each with 6 hours of 1-minute-resolution vital history.
- Every 3 seconds of real time = 1 simulated minute; vitals random-walk realistically.
- A transparent scoring function converts vital deviations (tachycardia, tachypnea, hypotension, desaturation, fever) into a 0–99% risk score with per-variable contributions driving the explainability panel.
- Risk bands: **Low <25% · Moderate 25–49% · High 50–79% · Critical ≥80%**.
- Crossing ≥80% fires the automatic clinical alert (once per patient per scenario).
- **Demo mode** resets ICU-07 to a pre-critical state and runs the simulation ~9× faster so the full deterioration → alert arc plays out in ~15 seconds.

## Tech

- Single self-contained `index.html` — vanilla HTML/CSS/JS, zero dependencies, zero network calls
  (Google Fonts load progressively with system-font fallback, so it also works fully offline).
- **Glassmorphism design system**: frosted-glass cards (`backdrop-filter` blur + saturation),
  layered ambient glows, gradient hairline borders, inner highlights — professional clinical look.
- **Typography**: Sora for display numerals/headings, Inter for UI text, tabular numerals throughout.
- Custom canvas charting engine (devicePixelRatio-aware, hover crosshair + tooltips, risk-band backgrounds).
- Deterministic seeded data generator so the demo looks identical every run.

## Project structure

```
sepsis-sentinel/
├── index.html   # the entire prototype (markup + styles + simulation + charts)
└── README.md    # this file
```

## License / notices

Prototype built for academic presentation. Not for clinical use. No real patient data.
