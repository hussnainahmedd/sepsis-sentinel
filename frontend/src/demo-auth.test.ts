import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  api,
  DemoAccessDeniedError,
  DemoRequestFailedError,
  DemoResetDisabledError,
  DemoServerError,
  DemoTokenRequiredError,
  demoErrorMessage,
} from "./services/api";
import {
  clearDemoToken,
  getDemoToken,
  hasDemoToken,
  setDemoToken,
} from "./services/demoToken";

// Node has no sessionStorage: minimal stub (cleared between tests).
const mem = new Map<string, string>();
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

beforeEach(() => {
  mem.clear();
  vi.unstubAllGlobals();
  // re-stub sessionStorage after unstubAllGlobals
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

type FetchMock = ReturnType<typeof mockFetch>;

function sentHeaders(f: FetchMock): Record<string, string> {
  return ((f.mock.calls[0]?.[1] as RequestInit | undefined)?.headers ??
    {}) as Record<string, string>;
}

function calledUrl(f: FetchMock): string {
  return String(f.mock.calls[0]?.[0] ?? "");
}

describe("demo access token storage", () => {
  it("A. token saved to sessionStorage", () => {
    expect(setDemoToken("s3cret")).toBe(true);
    expect(getDemoToken()).toBe("s3cret");
    expect(hasDemoToken()).toBe(true);
  });

  it("B. token can be cleared", () => {
    setDemoToken("s3cret");
    clearDemoToken();
    expect(getDemoToken()).toBeNull();
    expect(hasDemoToken()).toBe(false);
  });

  it("blank token is not stored", () => {
    expect(setDemoToken("   ")).toBe(false);
    expect(hasDemoToken()).toBe(false);
  });
});

describe("protected demo-control requests", () => {
  it("C. protected request sends X-Demo-Token", async () => {
    setDemoToken("tok123");
    const f = mockFetch(200, { status: "RUNNING" });
    vi.stubGlobal("fetch", f);
    await api.simReset();
    expect(f).toHaveBeenCalledOnce();
    expect(sentHeaders(f)["X-Demo-Token"]).toBe("tok123");
  });

  it("D. ordinary read request does not leak X-Demo-Token", async () => {
    setDemoToken("tok123");
    const f = mockFetch(200, []);
    vi.stubGlobal("fetch", f);
    await api.patients();
    expect(f).toHaveBeenCalledOnce();
    expect(sentHeaders(f)["X-Demo-Token"]).toBeUndefined();
  });

  it("E. missing token prevents the request and surfaces useful feedback", async () => {
    const f = mockFetch(200, {});
    vi.stubGlobal("fetch", f);
    await expect(api.simReset()).rejects.toBeInstanceOf(DemoTokenRequiredError);
    expect(f).not.toHaveBeenCalled();
    expect(demoErrorMessage(new DemoTokenRequiredError())).toContain(
      "Demo access token required",
    );
  });

  it("F. 403 surfaces reset-disabled feedback", async () => {
    setDemoToken("tok");
    vi.stubGlobal("fetch", mockFetch(403, { detail: "reset disabled" }));
    await expect(api.deteriorate("P-1047")).rejects.toBeInstanceOf(
      DemoResetDisabledError,
    );
    expect(demoErrorMessage(new DemoResetDisabledError())).toContain("disabled");
  });

  it("F2. 401 surfaces authorization feedback", async () => {
    setDemoToken("wrong");
    vi.stubGlobal("fetch", mockFetch(401, { detail: "unauthorized" }));
    await expect(api.deteriorate("P-1047")).rejects.toBeInstanceOf(
      DemoAccessDeniedError,
    );
    expect(demoErrorMessage(new DemoAccessDeniedError())).toContain("rejected");
  });

  it("G. network failure surfaces failure feedback", async () => {
    setDemoToken("tok");
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw new Error("network down");
      }),
    );
    await expect(api.demoStart()).rejects.toBeInstanceOf(DemoRequestFailedError);
    const msg = demoErrorMessage(new DemoRequestFailedError());
    expect(msg).toContain("failed");
    expect(msg).not.toContain("network down");
  });

  it("G2. backend 5xx is distinguished from network failure", async () => {
    setDemoToken("tok");
    vi.stubGlobal("fetch", mockFetch(500, { detail: "Internal server error" }));
    await expect(api.demoStart()).rejects.toBeInstanceOf(DemoServerError);
    const msg = demoErrorMessage(new DemoServerError());
    expect(msg).toContain("backend");
    expect(msg).not.toContain("Internal server error");
  });

  it("H. successful protected action resolves with the payload", async () => {
    setDemoToken("tok");
    vi.stubGlobal("fetch", mockFetch(200, { status: "RUNNING" }));
    await expect(api.simReset()).resolves.toEqual({ status: "RUNNING" });
  });

  it("I. acknowledge uses the protected mechanism", async () => {
    const f = mockFetch(200, { id: 7, status: "ACKNOWLEDGED" });
    vi.stubGlobal("fetch", f);
    await expect(api.acknowledge(7)).rejects.toBeInstanceOf(
      DemoTokenRequiredError,
    );
    expect(f).not.toHaveBeenCalled();

    setDemoToken("tok");
    await api.acknowledge(7);
    expect(calledUrl(f)).toContain("/api/v1/alerts/7/acknowledge");
    expect(sentHeaders(f)["X-Demo-Token"]).toBe("tok");
  });

  it("J. escalate uses the protected mechanism", async () => {
    const f = mockFetch(200, { id: 7, status: "ESCALATED" });
    vi.stubGlobal("fetch", f);
    await expect(api.escalate(7)).rejects.toBeInstanceOf(
      DemoTokenRequiredError,
    );
    expect(f).not.toHaveBeenCalled();

    setDemoToken("tok");
    await api.escalate(7);
    expect(calledUrl(f)).toContain("/api/v1/alerts/7/escalate");
    expect(sentHeaders(f)["X-Demo-Token"]).toBe("tok");
  });
});
