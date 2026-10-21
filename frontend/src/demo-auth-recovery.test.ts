/**
 * Demo Access recovery for monitoring actions (2026-10-21: Stop
 * Monitoring dead-ended when the tab had no token). Pins the
 * service-layer contract the inline DemoTokenPrompt relies on:
 *  - no token → DemoTokenRequiredError, and NO request is sent;
 *  - token saved via the existing sessionStorage mechanism → the
 *    Stop request carries X-Demo-Token (never in the URL);
 *  - backend 401 → DemoAccessDeniedError; saving the right token
 *    afterwards makes the same call succeed (recovery).
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

class MemoryStorage {
  private m = new Map<string, string>();
  getItem(k: string) { return this.m.get(k) ?? null; }
  setItem(k: string, v: string) { this.m.set(k, String(v)); }
  removeItem(k: string) { this.m.delete(k); }
  clear() { this.m.clear(); }
}

const fetchMock = vi.fn();

beforeEach(() => {
  vi.resetModules();
  vi.stubGlobal("sessionStorage", new MemoryStorage());
  vi.stubGlobal("fetch", fetchMock);
  fetchMock.mockReset();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

const STANDBY = {
  state: "STANDBY", session_id: 1, last_started_at: null,
  last_stopped_at: "2026-10-21T08:31:30", source: "database",
  worker_running: false, observations_saved: 168,
  retention_max_observations: 5000,
  prototype: "Research Prototype — Not for Clinical Use",
};

function okJson(body: unknown, status = 200) {
  return {
    ok: status >= 200 && status < 300, status,
    json: async () => body,
  } as Response;
}

describe("monitoring Stop — auth failure and recovery", () => {
  it("missing token: DemoTokenRequiredError, request never sent", async () => {
    const { api, DemoTokenRequiredError } = await import("./services/api");
    await expect(api.monitoringStop()).rejects
      .toBeInstanceOf(DemoTokenRequiredError);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("saved token: Stop sends X-Demo-Token header, never the URL", async () => {
    const { api } = await import("./services/api");
    const { setDemoToken } = await import("./services/demoToken");
    expect(setDemoToken("staging-token")).toBe(true);
    fetchMock.mockResolvedValue(okJson(STANDBY));
    const m = await api.monitoringStop();
    expect(m.state).toBe("STANDBY");
    const [url, init] = fetchMock.mock.calls[0];
    expect(String(url)).toContain("/api/v1/monitoring/stop");
    expect(String(url)).not.toContain("staging-token");
    expect((init.headers as Record<string, string>)["X-Demo-Token"])
      .toBe("staging-token");
  });

  it("401 → DemoAccessDeniedError; corrected token recovers", async () => {
    const { api, DemoAccessDeniedError } = await import("./services/api");
    const { setDemoToken } = await import("./services/demoToken");
    setDemoToken("wrong-token");
    fetchMock.mockResolvedValue(okJson({ detail: "no" }, 401));
    await expect(api.monitoringStop()).rejects
      .toBeInstanceOf(DemoAccessDeniedError);
    setDemoToken("staging-token");
    fetchMock.mockResolvedValue(okJson(STANDBY));
    await expect(api.monitoringStop()).resolves.toMatchObject({
      state: "STANDBY",
    });
  });
});
