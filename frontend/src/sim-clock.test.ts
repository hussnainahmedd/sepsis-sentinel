import { describe, expect, it, vi, beforeEach, afterEach } from "vitest";
import { createSimPoller } from "./services/simClock";
import { api } from "./services/api";
import type { SimStatus } from "./types/contracts";

vi.mock("./services/api", () => ({
  api: { simStatus: vi.fn() },
}));

// window for setInterval/clearInterval (node test env has none).
vi.stubGlobal("window", {
  setInterval: (...args: [() => void, number]) =>
    setInterval(...args) as unknown as number,
  clearInterval: (id: unknown) => clearInterval(id as number),
});

const mockSimStatus = api.simStatus as unknown as ReturnType<typeof vi.fn>;

function sim(time: string): SimStatus {
  return {
    status: "RUNNING",
    mode: "STANDARD",
    speed_multiplier: 2,
    sim_time: time,
    session_started_at: "2026-10-09T04:00:00",
    patient_count: 24,
  };
}

describe("simClock poller — race conditions", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    mockSimStatus.mockReset();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("does not stack overlapping requests (in-flight guard)", async () => {
    let resolveFirst!: (s: SimStatus) => void;
    mockSimStatus.mockImplementationOnce(
      () => new Promise<SimStatus>((r) => (resolveFirst = r)),
    );
    const seen: string[] = [];
    const poller = createSimPoller({
      intervalMs: 5000,
      onSim: (s) => seen.push(s.sim_time ?? ""),
      isVisible: () => true,
    });

    // First tick starts a slow request…
    const t1 = poller.tick();
    // …second tick fires while it's still in flight → must be skipped.
    const t2 = poller.tick();
    await t2;
    expect(mockSimStatus).toHaveBeenCalledTimes(1);

    // Slow request resolves; clock updates exactly once.
    resolveFirst(sim("2026-10-09T05:00:00"));
    await t1;
    expect(seen).toEqual(["2026-10-09T05:00:00"]);

    // Next tick proceeds normally.
    mockSimStatus.mockResolvedValueOnce(sim("2026-10-09T05:05:00"));
    await poller.tick();
    expect(seen).toEqual(["2026-10-09T05:00:00", "2026-10-09T05:05:00"]);
    poller.stop();
  });

  it("never applies a response after stop (unmount safety)", async () => {
    let resolveReq!: (s: SimStatus) => void;
    mockSimStatus.mockImplementationOnce(
      () => new Promise<SimStatus>((r) => (resolveReq = r)),
    );
    const seen: string[] = [];
    const poller = createSimPoller({
      onSim: (s) => seen.push(s.sim_time ?? ""),
      isVisible: () => true,
    });
    const t = poller.tick();
    poller.stop();
    resolveReq(sim("2026-10-09T05:00:00"));
    await t;
    expect(seen).toEqual([]);
  });

  it("skips ticks while the tab is hidden", async () => {
    const poller = createSimPoller({
      onSim: () => {},
      isVisible: () => false,
    });
    await poller.tick();
    expect(mockSimStatus).not.toHaveBeenCalled();
    poller.stop();
  });

  it("keeps last-known state when the request fails", async () => {
    mockSimStatus.mockRejectedValueOnce(new Error("offline"));
    const seen: string[] = [];
    const poller = createSimPoller({
      onSim: (s) => seen.push(s.sim_time ?? ""),
      isVisible: () => true,
    });
    await poller.tick(); // must not throw
    expect(seen).toEqual([]);
    // Recovers on the next tick.
    mockSimStatus.mockResolvedValueOnce(sim("2026-10-09T05:00:00"));
    await poller.tick();
    expect(seen).toEqual(["2026-10-09T05:00:00"]);
    poller.stop();
  });

  it("start/stop/start does not create duplicate timers", () => {
    const poller = createSimPoller({
      intervalMs: 5000,
      onSim: () => {},
      isVisible: () => true,
    });
    mockSimStatus.mockResolvedValue(sim("2026-10-09T05:00:00"));
    poller.start();
    poller.start(); // restart must clear the previous timer
    vi.advanceTimersByTime(5000);
    // One tick per interval, not two.
    expect(mockSimStatus.mock.calls.length).toBeLessThanOrEqual(2);
    poller.stop();
    vi.advanceTimersByTime(20000);
    const afterStop = mockSimStatus.mock.calls.length;
    vi.advanceTimersByTime(20000);
    expect(mockSimStatus.mock.calls.length).toBe(afterStop);
  });
});
