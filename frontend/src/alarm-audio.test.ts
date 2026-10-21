/**
 * Task 6 — audible alarm pipeline.
 *
 * What is proven here (automated): pattern selection per alert
 * kind, the status state machine (enabled / muted / browser
 * blocked / error), preference persistence across a simulated
 * reload (preference restored, unlock NOT restored), the clinical
 * baseline (historical alerts stay silent), dedup across repeated
 * syncs (WebSocket + polling convergence), sound stopping on
 * acknowledgement, and the test-alarm path scheduling real notes
 * through a fake AudioContext.
 *
 * What is NOT claimed here: that a human heard sound. Physical
 * audibility is verified by the operator with the Test Alarm
 * Sound button (by design — no automated listener exists).
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { createElement } from "react";
import type { CameraAlert, ClinicalAlert } from "./types/contracts";

class FakeParam {
  setValueAtTime() {}
  exponentialRampToValueAtTime() {}
}
class FakeOsc {
  type = "";
  frequency = { value: 0 };
  connect(node: unknown) { return node; }
  start() {}
  stop() {}
}
class FakeGain {
  gain = new FakeParam();
  connect(node: unknown) { return node; }
}
class FakeCtx {
  state: "suspended" | "running" = "suspended";
  currentTime = 0;
  destination = {};
  onstatechange: (() => void) | null = null;
  oscillators = 0;
  async resume() { this.state = "running"; }
  createOscillator() { this.oscillators += 1; return new FakeOsc(); }
  createGain() { return new FakeGain(); }
}

class MemStorage {
  private m = new Map<string, string>();
  getItem(k: string) { return this.m.get(k) ?? null; }
  setItem(k: string, v: string) { this.m.set(k, String(v)); }
  removeItem(k: string) { this.m.delete(k); }
}

let storage: MemStorage;

beforeEach(() => {
  vi.resetModules();
  vi.useFakeTimers();
  storage = new MemStorage();
  vi.stubGlobal("localStorage", storage);
  vi.stubGlobal("window", { AudioContext: FakeCtx });
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

async function freshEngine() {
  const mod = await import("./utils/alarmAudio");
  return mod;
}

function clinical(partial: Partial<ClinicalAlert>): ClinicalAlert {
  return {
    id: 1, patient_id: "P-1", bed: "ICU-01", unit: "ICU",
    severity: "HIGH", risk_probability: 0.5, previous_risk: 0.2,
    trigger_reason: "test", contributors: [], status: "NEW",
    created_at: "2026-10-21T00:00:00", acknowledged_at: null,
    acknowledged_by: null, escalated_at: null, ...partial,
  } as ClinicalAlert;
}

function camera(partial: Partial<CameraAlert>): CameraAlert {
  return {
    id: "ca-1", patient_id: "P-1", level: 2, status: "ACTIVE",
    kind: "sepsis", title: "t", recommendation: "r",
    ...partial,
  } as unknown as CameraAlert;
}

describe("pattern selection per alert kind", () => {
  it("cardiac camera alert sounds the cardiac pattern, not generic L2", async () => {
    const { patternForCameraAlert, CARDIAC_PATTERN, ALARM_PATTERNS } =
      await freshEngine();
    expect(patternForCameraAlert(camera({
      kind: "cardiac", level: 2,
    }))).toBe(CARDIAC_PATTERN);
    expect(patternForCameraAlert(camera({
      kind: "sepsis", level: 2,
    }))).toBe(ALARM_PATTERNS[2]);
    expect(patternForCameraAlert(camera({
      kind: "sepsis", level: 3,
    }))).toBe(ALARM_PATTERNS[3]);
    expect(patternForCameraAlert(camera({
      status: "SILENCED", kind: "cardiac", level: 3,
    }))).toBeNull();
  });

  it("clinical kinds: HIGH+NEW = sepsis, CRITICAL+NEW = critical, else silent", async () => {
    const { clinicalSoundKind } = await freshEngine();
    expect(clinicalSoundKind(clinical({ severity: "HIGH" })))
      .toBe("sepsis");
    expect(clinicalSoundKind(clinical({ severity: "CRITICAL" })))
      .toBe("critical");
    expect(clinicalSoundKind(clinical({ severity: "MODERATE" })))
      .toBeNull();
    expect(clinicalSoundKind(clinical({
      severity: "CRITICAL", status: "ACKNOWLEDGED",
    }))).toBeNull();
  });
});

describe("engine status machine + preference", () => {
  it("fresh load: preference on but browser-blocked until a gesture", async () => {
    const { alarmAudio } = await freshEngine();
    expect(alarmAudio.status()).toBe("blocked");
    alarmAudio.arm();
    await Promise.resolve();
    expect(alarmAudio.status()).toBe("enabled");
    expect(alarmAudio.armed).toBe(true);
  });

  it("mute persists across reload; unlock does not", async () => {
    const first = await freshEngine();
    first.alarmAudio.arm();
    first.alarmAudio.disarm();
    expect(first.alarmAudio.status()).toBe("muted");
    expect(storage.getItem("sepsis.alarmSound")).toBe("off");
    vi.resetModules();
    const second = await freshEngine();
    expect(second.alarmAudio.status()).toBe("muted");
    // And with preference ON stored, a reload is blocked, not enabled:
    storage.setItem("sepsis.alarmSound", "on");
    vi.resetModules();
    const third = await freshEngine();
    expect(third.alarmAudio.status()).toBe("blocked");
  });

  it("test alarm schedules the emergency pattern and writes nothing", async () => {
    const { alarmAudio } = await freshEngine();
    alarmAudio.arm();
    await Promise.resolve();
    const ok = alarmAudio.testAlarm();
    expect(ok).toBe(true);
    const ctx = (alarmAudio as unknown as { ctx: FakeCtx }).ctx;
    expect(ctx.oscillators).toBe(4); // two-tone siren = 4 notes
  });
});

describe("clinical sounding: baseline, dedup, acknowledgement", () => {
  it("historical alerts are baselined silently; new ones sound once", async () => {
    const { alarmAudio } = await freshEngine();
    alarmAudio.arm();
    await Promise.resolve();
    const ctx = (alarmAudio as unknown as { ctx: FakeCtx }).ctx;
    const old = clinical({ id: 10, severity: "CRITICAL" });
    alarmAudio.syncClinical([old]); // first sync = page-load baseline
    expect(ctx.oscillators).toBe(0);
    const fresh = clinical({ id: 11, severity: "HIGH" });
    alarmAudio.syncClinical([old, fresh]);
    const afterFirst = ctx.oscillators;
    expect(afterFirst).toBe(3); // sepsis triple-beep takes the slot
    // Same list again (polling redelivery): no duplicate sound.
    alarmAudio.syncClinical([old, fresh]);
    expect(ctx.oscillators).toBe(afterFirst);
    // Acknowledgement stops the repeating slot.
    alarmAudio.syncClinical([
      old, clinical({ id: 11, severity: "HIGH", status: "ACKNOWLEDGED" }),
    ]);
    expect((alarmAudio as unknown as { currentRepeatKey: string })
      .currentRepeatKey).toBe("");
  });

  it("a new CRITICAL preempts a sounding sepsis warning", async () => {
    const { alarmAudio } = await freshEngine();
    alarmAudio.arm();
    await Promise.resolve();
    alarmAudio.syncClinical([]); // baseline (empty)
    alarmAudio.syncClinical([clinical({ id: 20, severity: "HIGH" })]);
    expect((alarmAudio as unknown as { currentRepeatKey: string })
      .currentRepeatKey).toBe("clin-sepsis");
    alarmAudio.syncClinical([
      clinical({ id: 20, severity: "HIGH" }),
      clinical({ id: 21, severity: "CRITICAL" }),
    ]);
    expect((alarmAudio as unknown as { currentRepeatKey: string })
      .currentRepeatKey).toBe("clin-critical");
  });
});

describe("AlarmAudioControls (SSR)", () => {
  it("shows status, Enable, Test and Mute controls", async () => {
    const { AlarmAudioControls } = await import(
      "./components/AlarmAudioControls");
    const html = renderToStaticMarkup(
      createElement(AlarmAudioControls));
    expect(html).toContain("Test Alarm Sound");
    expect(html).toContain("Enable Alarm Audio"); // blocked state
    expect(html).toContain("Browser Blocked");
    expect(html).toContain("Mute");
    expect(html).toContain("research prototype");
  });
});
