import { describe, expect, it, beforeEach } from "vitest";
import { useClinicalStore } from "./stores/clinicalStore";
import type { SimStatus, WsEvent } from "./types/contracts";

function sim(over: Partial<SimStatus> = {}): SimStatus {
  return {
    status: "RUNNING",
    mode: "STANDARD",
    speed_multiplier: 2,
    sim_time: "2026-10-09T05:00:00",
    session_started_at: "2026-10-09T04:00:00",
    patient_count: 24,
    ...over,
  };
}

describe("simulation clock — store synchronization", () => {
  beforeEach(() => {
    useClinicalStore.setState({ sim: null });
  });

  it("setSim updates the clock from the authoritative API response", () => {
    const { setSim } = useClinicalStore.getState();
    setSim(sim({ sim_time: "2026-10-09T05:01:18" }));
    expect(useClinicalStore.getState().sim?.sim_time).toBe("2026-10-09T05:01:18");
  });

  it("advances the clock on successive polls (resume scenario)", () => {
    const { setSim } = useClinicalStore.getState();
    // Pause state
    setSim(sim({ status: "PAUSED", sim_time: "2026-10-09T04:37:18" }));
    expect(useClinicalStore.getState().sim?.sim_time).toBe("2026-10-09T04:37:18");
    // Resume + subsequent polls advance the clock without refresh
    setSim(sim({ status: "RUNNING", sim_time: "2026-10-09T04:37:18" }));
    setSim(sim({ status: "RUNNING", sim_time: "2026-10-09T04:57:18" }));
    setSim(sim({ status: "RUNNING", sim_time: "2026-10-09T05:01:18" }));
    const s = useClinicalStore.getState().sim;
    expect(s?.status).toBe("RUNNING");
    expect(s?.sim_time).toBe("2026-10-09T05:01:18");
  });

  it("WS simulation.status events update the clock instantly", () => {
    const { applyEvent } = useClinicalStore.getState();
    const event = {
      type: "simulation.status",
      timestamp: "2026-10-09T05:02:00",
      patient_id: null,
      payload: sim({ sim_time: "2026-10-09T05:02:00" }),
    } as unknown as WsEvent;
    applyEvent(event);
    expect(useClinicalStore.getState().sim?.sim_time).toBe("2026-10-09T05:02:00");
  });

  it("paused clock stays put (no invented progression)", () => {
    const { setSim } = useClinicalStore.getState();
    setSim(sim({ status: "PAUSED", sim_time: "2026-10-09T04:37:18" }));
    // A later poll while paused returns the same time — the UI must show it as-is
    setSim(sim({ status: "PAUSED", sim_time: "2026-10-09T04:37:18" }));
    expect(useClinicalStore.getState().sim?.sim_time).toBe("2026-10-09T04:37:18");
  });
});

describe("integration diagram — honest labelling", () => {
  it("marks planned integration as not connected and V1 as parallel", async () => {
    const src: string = (await import("./components/ArchitectureDiagram.tsx?raw")).default;
    expect(src).toContain("PLANNED");
    expect(src).toContain("NOT CONNECTED");
    expect(src).toContain("DEMO-RISK-v1");
    // Operational engine drives the live board (primary decision engine concept)
    expect(src).toContain("drives the live board");
    // V1 is independent research, not combined with operational scoring
    expect(src).toContain("Independent — not combined");
    expect(src).toContain("Virtual Hospital");
    // Must not claim real hospital data is connected
    expect(src.toLowerCase()).not.toContain("live hospital connection");
  });
});
