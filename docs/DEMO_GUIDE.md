# Demo Guide — Future Innovators Conference 2026

**Total: ~2 minutes. Everything below is generated live by the simulator +
risk engine. Nothing is pre-baked into the interface.**

## Before the judges arrive

1. Start the backend and frontend (README → Run it locally).
2. Open the Command Center and let it sit — the hospital is already alive.
3. Keep a second tab ready on **System** (demo controls + audit log).

## The script

1. **Command Center (20 s).** "Twenty-four patients across ICU, Emergency and
   the Medical Ward are monitored autonomously — no one types in a single
   vital sign. The strip at the top is the live pipeline: data stream,
   processing, AI analysis, risk engine, alert system."
2. **Start the event demo (10 s).** Click **Start Demo**. "Time now runs at
   240× clinical speed, so hours of deterioration play out in about a minute."
3. **Open P-1047 · ICU-07 (30 s).** Show the Risk Trajectory climbing through
   the bands. Open *Why did the risk increase?* — "The engine shows its work:
   temperature and respiratory rate are driving this, with the change over
   the last 30 minutes for each."
4. **The alert (20 s).** When the CRITICAL modal appears: "The moment risk
   crossed the critical threshold, an alert fired with deduplication —
   the simulated routing shows the ICU physician and nursing station being
   notified." Click **Acknowledge Alert**.
5. **Proof (20 s).** Open the **Alert Center**: the alert, its trigger, the
   acknowledgement and the audit trail. Then **System** → audit log.
6. **Reset (10 s).** **Reset Demo** — "The same seeded day replays
   identically, so the demo is repeatable for every judging panel."

## If a judge asks…

- **"Is it accurate?"** — "No performance is claimed yet. The demo engine is
  deterministic and transparent; a trained model needs a labelled dataset
  and a proper evaluation — that's the research roadmap, and the interface
  already has the adapter slot for it." (Research page.)
- **"Is this a medical device?"** — "No. It's a research prototype for
  clinical decision support; it doesn't replace physician diagnosis, and
  it's labelled that way on every screen."
- **"Where does the data come from?"** — "A virtual hospital simulator
  generating correlated physiology for 24 fictional patients. In production
  the same observation contract arrives over HL7/FHIR." (Integration page.)
- **"What if the data feed breaks?"** — "The system says so: the patient
  shows 'Data unavailable', bad readings are excluded from scoring, and if
  the live stream drops the banner reports the connection state honestly
  instead of freezing a fake 'live' screen."
- **"Why will this not cry wolf?"** — "Alerts fire on threshold crossings,
  rapid rises, or persistent elevation — with deduplication and cooldown,
  so one deteriorating patient produces one alert to act on, not forty."

## Recovery moves

- Something looks stale → check the top bar: if it says the backend is
  connected, data is live; if not, restart the backend window.
- Want the arc again from scratch → **Reset Demo** (System page or
  Command Center), ~20 s while history regenerates.
- Event Wi-Fi dies → nothing changes; the whole system is local.
