import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  api,
  DemoResetConflictError,
  DemoResetFailedError,
  demoErrorMessage,
} from "./services/api";
import { waitForResetStatus } from "./services/resetFlow";
import { setDemoToken } from "./services/demoToken";
import type { ResetStatus } from "./types/contracts";

// Node has no sessionStorage: minimal stub (cleared between tests).
const mem = new Map<string, string>();
function stubSessionStorage() {
  vi.stubGlobal("sessionStorage", {
    getItem: (k: string) => (mem.has(k) ? mem.get(k)! : null),
    setItem: (k: string, v: string) => {
      mem.set(k, String(v));
    },
    removeItem: (k: string) => {
      mem.delete(k);
    },
    clear: () => mem.clear(),
  });
}

beforeEach(() => {
  mem.clear();
  vi.unstubAllGlobals();
  stubSessionStorage();
});

function mockFetch(status: number, body: unknown = {}) {
  return vi.fn(
    async (_url: string, _init?: RequestInit): Promise<Response> =>
      ({
        ok: status >= 200 && status < 300,
        status,
        json: async () => body,
      }) as Response,
  );
}

function statusOf(state: ResetStatus["state"], error: string | null = null): ResetStatus {
  return {
    state,
    started_at: "2026-10-09T00:00:00+00:00",
    finished_at: state === "running" ? null : "2026-10-09T00:01:00+00:00",
    duration_s: state === "running" ? null : 60,
    error,
  };
}

describe("async reset API surface", () => {
  it("K. demoStart resolves the 202 accepted payload", async () => {
    setDemoToken("tok");
    vi.stubGlobal("fetch", mockFetch(202, { accepted: true, state: "running" }));
    await expect(api.demoStart()).resolves.toEqual({
      accepted: true,
      state: "running",
    });
  });

  it("L. simReset resolves the 202 accepted payload", async () => {
    setDemoToken("tok");
    vi.stubGlobal("fetch", mockFetch(202, { accepted: true, state: "running" }));
    await expect(api.simReset()).resolves.toEqual({
      accepted: true,
      state: "running",
    });
  });

  it("M. 409 surfaces a reset-conflict error, not a generic failure", async () => {
    setDemoToken("tok");
    vi.stubGlobal("fetch", mockFetch(409, { detail: "A reset is already in progress" }));
    await expect(api.demoStart()).rejects.toBeInstanceOf(DemoResetConflictError);
    await expect(api.simReset()).rejects.toBeInstanceOf(DemoResetConflictError);
    expect(demoErrorMessage(new DemoResetConflictError())).toContain("already in progress");
  });

  it("N. resetStatus is a read-only request (no demo token attached)", async () => {
    setDemoToken("tok");
    const f = mockFetch(200, statusOf("idle"));
    vi.stubGlobal("fetch", f);
    await expect(api.resetStatus()).resolves.toEqual(statusOf("idle"));
    const headers = ((f.mock.calls[0]?.[1] as RequestInit | undefined)?.headers ??
      {}) as Record<string, string>;
    expect(headers["X-Demo-Token"]).toBeUndefined();
    expect(String(f.mock.calls[0]?.[0])).toContain("/api/v1/simulation/reset/status");
  });

  it("O. sanitized reset failure message is surfaced verbatim", () => {
    const msg = "Reset failed during wipe+reseed. Check the server logs for details.";
    expect(demoErrorMessage(new DemoResetFailedError(msg))).toBe(msg);
  });
});

describe("waitForResetStatus polling", () => {
  it("P. resolves once the reset completes", async () => {
    const getStatus = vi
      .fn<() => Promise<ResetStatus>>()
      .mockResolvedValueOnce(statusOf("running"))
      .mockResolvedValueOnce(statusOf("running"))
      .mockResolvedValue(statusOf("completed"));
    const s = await waitForResetStatus(getStatus, { intervalMs: 1 });
    expect(s.state).toBe("completed");
    expect(getStatus).toHaveBeenCalledTimes(3);
  });

  it("Q. returns the failed status (caller maps it to an error)", async () => {
    const getStatus = vi
      .fn<() => Promise<ResetStatus>>()
      .mockResolvedValue(statusOf("failed", "Reset failed during wipe+reseed."));
    const s = await waitForResetStatus(getStatus, { intervalMs: 1 });
    expect(s.state).toBe("failed");
    expect(s.error).toContain("wipe+reseed");
  });

  it("R. resolves immediately on an already-terminal state", async () => {
    const getStatus = vi.fn<() => Promise<ResetStatus>>().mockResolvedValue(statusOf("idle"));
    const s = await waitForResetStatus(getStatus, { intervalMs: 1 });
    expect(s.state).toBe("idle");
    expect(getStatus).toHaveBeenCalledTimes(1);
  });

  it("S. stops polling when cancelled", async () => {
    const getStatus = vi.fn<() => Promise<ResetStatus>>().mockResolvedValue(statusOf("running"));
    await expect(
      waitForResetStatus(getStatus, { intervalMs: 1, isCancelled: () => true }),
    ).rejects.toThrow("cancelled");
  });

  it("T. a failing status fetch propagates (network error surfaces)", async () => {
    const getStatus = vi.fn<() => Promise<ResetStatus>>().mockRejectedValue(new Error("down"));
    await expect(waitForResetStatus(getStatus, { intervalMs: 1 })).rejects.toThrow("down");
  });
});
