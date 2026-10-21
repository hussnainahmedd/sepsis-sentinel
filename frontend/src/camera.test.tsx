/**
 * Stage 3 camera channel (frontend) verification.
 *
 * Covers: the three alarm patterns are distinct and correctly
 * shaped (L1 one-shot, L2/L3 repeating at different cycles); the
 * sounding rule (only server-ACTIVE alerts sound — acknowledged or
 * silenced alerts stay visible but quiet); camera alert store
 * helpers; the camera panel's honest states (values shown when
 * live, UNAVAILABLE — never "normal" — when there is no camera
 * data); and the alert card carrying everything the clinician
 * needs (patient, source, previous → current, threshold, NEWS2,
 * recommendation, acknowledge/silence actions).
 */
import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import {
  CameraAlertBanner, CameraAlertCard, CameraPanel,
} from "./components/CameraAlerts";
import {
  ALARM_PATTERNS, patternForLevel, soundingLevel,
} from "./utils/alarmAudio";
import {
  removeCameraAlert, upsertCameraAlert,
} from "./stores/clinicalStore";
import type { CameraAlert, CameraReading } from "./types/contracts";

function fixtureAlert(overrides: Partial<CameraAlert> = {}): CameraAlert {
  return {
    id: "abc123",
    patient_id: "P-1047",
    camera_source: "android_ipcam",
    kind: "sepsis",
    level: 3,
    level_label: "EMERGENCY",
    title: "POSSIBLE SEPSIS-RELATED DETERIORATION — CLINICAL REVIEW REQUIRED",
    recommendation: "Urgent clinical review now.",
    triggers: [{
      field: "heart_rate", current: 132, previous: 88,
      threshold: "NEWS2 parameter score 3",
      detail: "heart_rate scored 3 (red) on NEWS2",
    }],
    news2: {
      total: 13, complete: false, basis: "partial NEWS2 over measured parameters",
      per_parameter: { heart_rate: 3 }, missing: ["supplemental_oxygen", "consciousness"],
    },
    snapshot: { heart_rate: 132 },
    status: "ACTIVE",
    raised_at: "2026-10-20T07:00:00",
    updated_at: "2026-10-20T07:00:00",
    acknowledged_by: null,
    silenced_by: null,
    channel: "CAMERA_OCR",
    ...overrides,
  };
}

describe("alarm patterns", () => {
  it("three distinct levels; L1 one-shot, L2/L3 repeat differently", () => {
    expect(ALARM_PATTERNS[1].cycleMs).toBeNull();
    expect(ALARM_PATTERNS[2].cycleMs).toBe(4000);
    expect(ALARM_PATTERNS[3].cycleMs).toBe(2500);
    const freqs = (l: 1 | 2 | 3) =>
      ALARM_PATTERNS[l].notes.map((n) => n.freq).join(",");
    expect(freqs(1)).not.toBe(freqs(2));
    expect(freqs(2)).not.toBe(freqs(3));
    expect(patternForLevel(9)).toBeNull();
  });

  it("only ACTIVE alerts sound; ack/silence quiet but stay listed", () => {
    expect(soundingLevel([])).toBe(0);
    expect(soundingLevel([fixtureAlert({ level: 2 })])).toBe(2);
    expect(soundingLevel([
      fixtureAlert({ level: 3, status: "SILENCED" }),
      fixtureAlert({ id: "x", level: 1 }),
    ])).toBe(1);
    expect(soundingLevel([
      fixtureAlert({ status: "ACKNOWLEDGED" }),
    ])).toBe(0);
  });
});

describe("camera alert list helpers", () => {
  it("upsert replaces by id; remove drops by id", () => {
    const a = fixtureAlert();
    const b = fixtureAlert({ id: "def456", level: 1 });
    let list = upsertCameraAlert([], a);
    list = upsertCameraAlert(list, b);
    expect(list).toHaveLength(2);
    list = upsertCameraAlert(list, fixtureAlert({ title: "updated" }));
    expect(list).toHaveLength(2);
    expect(list.find((x) => x.id === "abc123")?.title).toBe("updated");
    list = removeCameraAlert(list, "abc123");
    expect(list.map((x) => x.id)).toEqual(["def456"]);
  });
});

describe("camera panel", () => {
  it("shows live OCR values as a parallel channel", () => {
    const reading: CameraReading = {
      patient_id: "P-1047", channel: "LIVE",
      camera_source: "android_ipcam", layout: "OCR_MODE",
      freshness: "FRESH",
      values: { heart_rate: 132, spo2: 90 },
      field_status: { heart_rate: "OK", spo2: "OK" },
      news2: {
        total: 13, complete: false,
        basis: "partial NEWS2 over measured parameters",
        per_parameter: {}, missing: [],
      },
    };
    const html = renderToStaticMarkup(
      <CameraPanel reading={reading} alerts={[]} />);
    expect(html).toContain("Camera Monitoring (OCR)");
    expect(html).toContain("LIVE");
    expect(html).toContain("132");
    expect(html).toContain("never overwrite the simulator vitals");
  });

  it("no camera data is UNAVAILABLE, never presented as normal", () => {
    const html = renderToStaticMarkup(
      <CameraPanel reading={null} alerts={[]} />);
    expect(html).toContain("UNAVAILABLE");
    expect(html).toContain("never");
    expect(html).toContain("treated as a normal reading");
  });
});

describe("camera alert card + banner", () => {
  it("card carries source, prev→current, threshold, NEWS2, actions", () => {
    const html = renderToStaticMarkup(
      <MemoryRouter>
        <CameraAlertCard
          alert={fixtureAlert()}
          patientLabel="P-1047 · Bed ICU-07 · ICU"
          onAcknowledge={() => {}}
          onSilence={() => {}}
          onResolve={() => {}}
        />
      </MemoryRouter>);
    expect(html).toContain("POSSIBLE SEPSIS-RELATED DETERIORATION");
    expect(html).toContain("LEVEL 3 — EMERGENCY");
    expect(html).toContain("android_ipcam");
    expect(html).toContain("88 → 132");
    expect(html).toContain("NEWS2 parameter score 3");
    expect(html).toContain("NEWS2 13");
    expect(html).toContain("partial NEWS2");
    expect(html).toContain("supplemental_oxygen");
    expect(html).toContain("Acknowledge");
    expect(html).toContain("Silence alarm");
    expect(html).toContain("Recommended reassessment");
    expect(html.toLowerCase()).not.toContain("probability of sepsis");
  });

  it("acknowledged alert hides ack/silence but stays resolvable", () => {
    const html = renderToStaticMarkup(
      <MemoryRouter>
        <CameraAlertCard
          alert={fixtureAlert({ status: "ACKNOWLEDGED",
                                 acknowledged_by: "Dr A" })}
          patientLabel="P-1047"
          onAcknowledge={() => {}}
          onSilence={() => {}}
          onResolve={() => {}}
        />
      </MemoryRouter>);
    expect(html).not.toContain(">Acknowledge<");
    expect(html).toContain("ACKNOWLEDGED by Dr A");
    expect(html).toContain("Mark resolved");
  });

  it("banner renders nothing when no camera alerts are active", () => {
    expect(renderToStaticMarkup(
      <MemoryRouter><CameraAlertBanner alerts={[]} /></MemoryRouter>,
    )).toBe("");
    const html = renderToStaticMarkup(
      <MemoryRouter>
        <CameraAlertBanner alerts={[fixtureAlert()]} />
      </MemoryRouter>);
    expect(html).toContain("POSSIBLE SEPSIS-RELATED");
    expect(html).toContain("P-1047");
  });
});
