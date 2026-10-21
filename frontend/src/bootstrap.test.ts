/**
 * Regression tests for the 2026-10-21 production failure:
 * the Command Center showed a red STATUS ERROR instead of the
 * Monitoring Control card on a healthy backend. Root cause: the
 * app bootstrap fetched patients/alerts/simStatus only — the
 * monitoring state was loaded solely by refreshAll (reset events /
 * the 90 s staleness watchdog), so on a fresh page load in STANDBY
 * `monitoring` stayed null forever and the card rendered ERROR.
 *
 * These tests pin the store bootstrap contract:
 *  - bootstrap() populates monitoring from /monitoring/status;
 *  - a failing monitoring endpoint stays fail-soft (null = unknown,
 *    never guessed) while core slices still load;
 *  - a failing CORE endpoint rejects, so App can show its
 *    load-error state (and monitoring is not half-set).
 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { MonitoringState } from "./types/contracts";

const STANDBY: MonitoringState = {
  state: "STANDBY", session_id: null,
  last_started_at: null, last_stopped_at: "2026-10-21T05:00:00",
  source: "boot_default", worker_running: false,
  observations_saved: 0, retention_max_observations: 5000,
  prototype: "Research Prototype — Not for Clinical Use",
};

const apiMock = {
  patients: vi.fn(),
  alerts: vi.fn(),
  simStatus: vi.fn(),
  cameraAlerts: vi.fn(),
  monitoringStatus: vi.fn(),
};

vi.mock("./services/api", () => ({ api: apiMock }));

// Fresh store per test (zustand module state must not leak).
async function freshStore() {
  vi.resetModules();
  const mod = await import("./stores/clinicalStore");
  return mod.useClinicalStore;
}

beforeEach(() => {
  vi.clearAllMocks();
  apiMock.patients.mockResolvedValue([]);
  apiMock.alerts.mockResolvedValue([]);
  apiMock.simStatus.mockResolvedValue(null);
  apiMock.cameraAlerts.mockResolvedValue([]);
  apiMock.monitoringStatus.mockResolvedValue(STANDBY);
});

describe("store bootstrap — monitoring state (production regression)", () => {
  it("populates monitoring from the status endpoint on load", async () => {
    const useClinicalStore = await freshStore();
    await useClinicalStore.getState().bootstrap();
    expect(apiMock.monitoringStatus).toHaveBeenCalledTimes(1);
    expect(useClinicalStore.getState().monitoring).toEqual(STANDBY);
    expect(useClinicalStore.getState().monitoring?.state)
      .toBe("STANDBY");
  });

  it("fail-soft: monitoring endpoint failure leaves null, core loads", async () => {
    apiMock.monitoringStatus.mockRejectedValue(new Error("HTTP 404"));
    const useClinicalStore = await freshStore();
    await useClinicalStore.getState().bootstrap();
    expect(useClinicalStore.getState().monitoring).toBeNull();
    expect(useClinicalStore.getState().loaded).toBe(false);
  });

  it("core failure rejects and does not half-set monitoring", async () => {
    apiMock.patients.mockRejectedValue(new Error("API 500"));
    const useClinicalStore = await freshStore();
    await expect(useClinicalStore.getState().bootstrap())
      .rejects.toThrow("API 500");
    expect(useClinicalStore.getState().monitoring).toBeNull();
  });
});
