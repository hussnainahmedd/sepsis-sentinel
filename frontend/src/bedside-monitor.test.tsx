/**
 * Bedside Monitor (V2 Stage 2) verification.
 *
 * Covers: synthetic waveform math (periodicity, bounds, no-signal),
 * monitor rendering from patient state (values must match the store
 * patient exactly), honest simulated labeling, missing/stale/offline
 * indication, alert banner linkage, and the OCR-friendly layout
 * (fixed data-vital positions, no canvas, no animation).
 */
import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { BedsideMonitor, topActiveAlert } from "./components/BedsideMonitor";
import MonitorPage from "./pages/MonitorPage";
import PatientDetail from "./pages/PatientDetail";
import { patientViewState } from "./utils/patientViewState";
import type { ClinicalAlert, Patient } from "./types/contracts";
import { waveValue } from "./utils/waveforms";

function fixturePatient(overrides: Partial<Patient> = {}): Patient {
  return {
    display_id: "P-1047",
    bed: "ICU-07",
    unit: "ICU",
    age_group: "60–69",
    sex: "M",
    scenario: "gradual_deterioration",
    status: "MONITORING",
    vitals: {
      heart_rate: 88,
      respiratory_rate: 17,
      systolic_bp: 118,
      diastolic_bp: 76,
      mean_arterial_pressure: 90,
      spo2: 97,
      temperature: 37.2,
      measured_at: "2026-11-07T15:18:30",
      data_quality: "VALID",
    },
    labs: [],
    risk: 42.5,
    risk_level: "MODERATE",
    risk_trend: 3.1,
    trend_direction: "rising",
    contributors: [],
    last_update: "2026-11-07T15:18:30",
    model_version: "DEMO-RISK-v1",
    v1: null,
    ...overrides,
  };
}

function fixtureAlert(overrides: Partial<ClinicalAlert> = {}): ClinicalAlert {
  return {
    id: 7,
    patient_id: "P-1047",
    bed: "ICU-07",
    unit: "ICU",
    severity: "CRITICAL",
    risk_probability: 83,
    previous_risk: 40,
    trigger_reason: "Risk crossed into CRITICAL band",
    contributors: [],
    status: "NEW",
    created_at: "2026-11-07T15:18:30",
    acknowledged_at: null,
    acknowledged_by: null,
    escalated_at: null,
    resolved_at: null,
    notification_routes: [],
    ...overrides,
  };
}

function render(patient: Patient, extra: Partial<Parameters<typeof BedsideMonitor>[0]> = {}) {
  return renderToStaticMarkup(
    <BedsideMonitor
      patient={patient}
      simTime="2026-11-07T15:18:30"
      connected
      stale={false}
      activeAlert={null}
      {...extra}
    />,
  );
}

describe("waveform generators", () => {
  it("are periodic at the given rate", () => {
    for (const t of [0, 0.13, 0.37, 0.71, 1.9]) {
      // 60/min -> 1s period; 12/min -> 5s period
      expect(waveValue("ecg", t + 1, 60)).toBeCloseTo(waveValue("ecg", t, 60), 9);
      expect(waveValue("resp", t + 5, 12)).toBeCloseTo(waveValue("resp", t, 12), 9);
    }
  });

  it("stay within sane bounds and contain a dominant ECG R peak", () => {
    let ecgMax = -Infinity;
    for (let i = 0; i <= 1000; i++) {
      const t = i / 100; // 10 s at 60/min = 10 beats
      const e = waveValue("ecg", t, 60);
      const p = waveValue("pleth", t, 60);
      const r = waveValue("resp", t, 12);
      expect(e).toBeGreaterThan(-0.4);
      expect(e).toBeLessThan(1.15);
      expect(p).toBeGreaterThanOrEqual(0);
      expect(p).toBeLessThan(1.15);
      expect(r).toBeGreaterThanOrEqual(0);
      expect(r).toBeLessThanOrEqual(1);
      ecgMax = Math.max(ecgMax, e);
    }
    expect(ecgMax).toBeGreaterThan(0.9); // R spike present in every beat
  });

  it("return a flat trace for missing rates (no signal)", () => {
    expect(waveValue("ecg", 1.23, null)).toBe(0);
    expect(waveValue("ecg", 1.23, 0)).toBe(0);
    expect(waveValue("resp", 1.23, undefined)).toBe(0);
  });
});

describe("BedsideMonitor — standard layout", () => {
  it("renders the patient's exact values from state", () => {
    const html = render(fixturePatient());
    expect(html).toContain("P-1047");
    expect(html).toContain("ICU-07");
    expect(html).toContain("88"); // heart rate
    expect(html).toContain("97"); // SpO2
    expect(html).toContain("118/76"); // blood pressure
    expect(html).toContain("17"); // respiratory rate
    expect(html).toContain("37.2"); // temperature
    expect(html).toContain("MAP 90");
    expect(html).toContain("BPM");
    expect(html).toContain("MMHG");
  });

  it("labels waveforms as simulated illustrations, not measured ECG", () => {
    const html = render(fixturePatient());
    expect(html).toContain("simulated illustrations, not measured ECG signals");
    expect(html).toContain("SIMULATED MONITOR");
    expect(html).toContain("Not for Clinical Use");
    expect(html).toContain("<canvas");
  });

  it("shows LIVE status when connected and fresh", () => {
    expect(render(fixturePatient())).toContain("LIVE");
  });

  it("indicates missing readings as NO SIGNAL with -- placeholders", () => {
    const p = fixturePatient();
    p.vitals = { ...p.vitals!, temperature: null, spo2: null };
    const html = render(p);
    expect(html).toContain("NO SIGNAL");
    expect(html).toContain("--");
  });

  it("indicates stale data and offline states clearly", () => {
    expect(render(fixturePatient(), { stale: true })).toContain("STALE DATA");
    const offline = render(fixturePatient(), { connected: false });
    expect(offline).toContain("MONITOR OFFLINE");
    expect(offline).toContain("OFFLINE");
  });

  it("links the visual alarm state to the existing alert system", () => {
    const html = render(fixturePatient(), { activeAlert: fixtureAlert() });
    expect(html).toContain("CRITICAL ALERT");
    expect(html).toContain("Risk 83%");
    const quiet = render(fixturePatient());
    expect(quiet).not.toContain("ALERT —");
  });
});

describe("BedsideMonitor — OCR mode", () => {
  it("uses fixed data-vital tiles with no canvas and no waveforms", () => {
    const html = render(fixturePatient(), { ocrMode: true });
    for (const vital of [
      "heart_rate",
      "spo2",
      "blood_pressure",
      "respiratory_rate",
      "temperature",
      "mean_arterial_pressure",
    ]) {
      expect(html).toContain(`data-vital="${vital}"`);
    }
    expect(html).not.toContain("<canvas");
    expect(html).toContain("OCR MODE");
    expect(html).toContain("HEART RATE");
    expect(html).toContain("SPO2"); // plain-ASCII label for OCR
  });

  it("keeps the same values as the standard layout", () => {
    const html = render(fixturePatient(), { ocrMode: true });
    expect(html).toContain("88");
    expect(html).toContain("118/76");
    expect(html).toContain("37.2");
  });
});

describe("topActiveAlert", () => {
  it("picks the most severe active alert for the patient", () => {
    const alerts = [
      fixtureAlert({ id: 1, severity: "HIGH" }),
      fixtureAlert({ id: 2, severity: "CRITICAL" }),
      fixtureAlert({ id: 3, severity: "MODERATE" }),
    ];
    expect(topActiveAlert(alerts, "P-1047")?.id).toBe(2);
  });

  it("ignores resolved alerts and other patients", () => {
    const alerts = [
      fixtureAlert({ id: 1, status: "RESOLVED" }),
      fixtureAlert({ id: 2, patient_id: "P-9999" }),
    ];
    expect(topActiveAlert(alerts, "P-1047")).toBeNull();
    expect(topActiveAlert([], "P-1047")).toBeNull();
  });
});

describe("patient view states (preview diagnosis fix)", () => {
  const ERR = "Backend unreachable — start the FastAPI server, then retry.";

  it("classifies found / connection-failed / loading / not-found", () => {
    expect(patientViewState(true, false, null)).toBe("found");
    expect(patientViewState(true, true, ERR)).toBe("found");
    // A failed load must never be reported as a missing patient.
    expect(patientViewState(false, true, ERR)).toBe("connection-failed");
    expect(patientViewState(false, false, ERR)).toBe("connection-failed");
    expect(patientViewState(false, false, null)).toBe("loading");
    expect(patientViewState(false, true, null)).toBe("not-found");
  });

  function renderMonitor(id: string) {
    return renderToStaticMarkup(
      <MemoryRouter initialEntries={[`/patients/${id}/monitor`]}>
        <Routes>
          <Route path="/patients/:id/monitor" element={<MonitorPage />} />
        </Routes>
      </MemoryRouter>,
    );
  }

  function renderDetail(id: string) {
    return renderToStaticMarkup(
      <MemoryRouter initialEntries={[`/patients/${id}`]}>
        <Routes>
          <Route path="/patients/:id" element={<PatientDetail />} />
        </Routes>
      </MemoryRouter>,
    );
  }

  it("pages render the loading state before data arrives (not 'not found')", () => {
    // Static rendering sees the store's initial state: loaded=false.
    const monitor = renderMonitor("P-1047");
    expect(monitor).toContain("Connecting…");
    expect(monitor).not.toContain("Patient not found");
    const detail = renderDetail("P-1047");
    expect(detail).toContain("Loading patient…");
    expect(detail).not.toContain("Patient not found");
  });
});
