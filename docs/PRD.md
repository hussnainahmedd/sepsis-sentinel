# SEPSIS SENTINEL — Product Requirements Document

> **Research Prototype — Not for Clinical Use.** No real patient data is used.
> No clinical performance (accuracy, sensitivity, AUROC) is claimed.

**Version:** v1 (as built and deployed 2026-10-03/04) · **Last verified:** 2026-10-05
**Repo:** github.com/hussnainahmedd/sepsis-sentinel (PRIVATE)
**Developers:** Hussnain Ahmad, Waleed Abdullah (BSCS, Air University, Islamabad)
**Venue:** Future Innovators Conference 2026 — Move & Pick, Centaurus Hall, Islamabad (event date TBC)

## 1. Purpose

A live demo prototype of an autonomous early-warning system for sepsis-related
deterioration: it continuously monitors simulated hospital patients, scores the
**trajectory** of their vitals with a transparent demo risk engine, explains
every score, and routes alerts to the care team. Its purpose is a **conference
demonstration** — proving the pipeline (simulation → temporal features →
risk → explainability → alerts → real-time UI) works end to end, not a medical
product.

## 2. Users

| User | Needs from the product |
|---|---|
| Conference judges / audience | Watch a 2-minute repeatable demo: deterioration → risk climb → CRITICAL alert → acknowledge → audit trail |
| Doctors / clinicians (future, not current) | Explainable scores, alert audit, unit rounds — only once a real trained model replaces the demo engine |
| Developers (Hussnain, Waleed) | Deterministic demo, modular pipeline so the trained ML model plugs in later without UI rebuild |

## 3. Current feature list (verified against the working copy 2026-10-05)

**Virtual Hospital Simulator** (`backend/app/simulator/engine.py`)
- 24 fictional patients across 3 units (ICU, Emergency, Medical Ward)
- 7 scenario types: stable · moderate · gradual_deterioration ·
  rapid_deterioration · recovery · transient · noisy
- Standard speed 120× clinical time; Event Demo Mode 240×; deterministic
  seeded reset (identical on every run); 6-hour clinical history backfilled
  on (re)start

**DEMO-RISK-v1 temporal risk engine** (`backend/app/ml/risk_model.py`,
`backend/app/services/features.py`)
- Scores normalised physiological deviation + adverse temporal trend per
  system (RR 0.24, Temp 0.22, BP 0.20, HR 0.18, SpO2 0.16)
- Per vital: current value, 30-minute delta, trailing-hour slope (least
  squares), rolling mean/min/max/std, sustained multi-system abnormality
- Missing/invalid readings excluded from scoring — never replaced with
  invented values
- Bands: LOW < 25 · MODERATE 25–49 · HIGH 50–79 · CRITICAL ≥ 80
- **Labeled "DEMO RISK ENGINE" in the UI. It is NOT a trained ML model.**

**Alert engine** (`backend/app/alerts/engine.py`)
- Threshold crossings, rapid rises, persistent elevation
- Dedup, 15-min cooldown, acknowledge (with actor), escalate to Rapid
  Response (simulated), auto-resolve, full audit trail
- Notification routes are simulated and labeled as such

**Real-time layer**
- WebSocket `WS /ws/clinical-stream`: `patient.updated` (per tick),
  `alert.created/.acknowledged/.escalated/.resolved`, `simulation.status`
- UI detects stream drops and falls back to polling — stale data is never
  shown as live

**Frontend (9 routes)** — `/` Command Center · `/patients` ·
`/patients/:id` Patient Intelligence (risk trajectory + "Why did the risk
increase?") · `/alerts` · `/assistant` · `/analytics` · `/integration` ·
`/research` · `/system`

**Clinical Assistant** (`/assistant`) — chat page answering by bed (e.g.
ICU-07), patient ID (e.g. P-1047), unit round (ICU/Ward/Emergency), critical
list, and alerts; re-reads the live patient store on every question (no
invented numbers). UI labels the model slot *"Live board + DEMO-RISK-v1 ·
SEPSIS-SENTINEL-V1 integrated, parallel mode (not primary yet)"* — the slot the
frozen trained model plugs into.

**Infrastructure**
- Backend: FastAPI on Render (`sepsis-sentinel-backend.onrender.com`);
  Frontend: React+TS+Tailwind on Vercel (`sepsis-sentinel-brown.vercel.app`);
  DB: Supabase Postgres via transaction pooler (port 6543); event local mode
  = SQLite on one laptop, no Wi-Fi dependency
- Backend tests: 25/25 pass (risk calibration, alert dedup/cooldown/
  escalation/resolution, simulator determinism, API smoke, restart resilience)
- UI theme: light-green clinical (mint `#edf5ee`, deep green `#0d7038`) with
  red/amber reserved for risk semantics; patient cards grouped ICU /
  Emergency / Medical Ward

## 4. Non-goals (explicitly out of scope)

- Any clinical use, diagnosis, or treatment guidance
- Presenting the frozen model as the live production scorer —
  SEPSIS-SENTINEL-V1 (XGBoost, trained on the PhysioNet Computing in
  Cardiology Challenge 2019 dataset — NOT MIMIC-IV; the older MIMIC-IV
  research plan is superseded for the frozen V1) is integrated and can run in
  parallel mode, but production default remains DEMO-RISK-v1 and cutover has
  not occurred
- User authentication — this is a public demo prototype, no login
- Real notifications (WhatsApp/SMS/push) — routes are simulated
- Multi-tenant data or real hospital integration (HL7/FHIR)

## 5. Success criteria

1. A judge runs the 2-minute demo (RESET → deterioration → alert →
   acknowledge → audit) and it behaves identically every time
2. Every risk score shown has visible contributing factors ("why did it
   rise?")
3. "Research Prototype — Not for Clinical Use" labeling is present in UI
   and README; no medical claims anywhere in the product or demo script
4. Backend (Render) + frontend (Vercel) + DB (Supabase) all reachable live,
   with event local mode (SQLite) as the no-network fallback

## 6. Known limitations

- Risk engine is a demo heuristic — it must not be presented as trained ML
- 24 fixed fictional patients; no real data, no new-patient admission flow
- No authentication — anyone with the URL can trigger resets/deterioration
- No rate limiting on the public backend
- Event date not yet confirmed by the organizers
