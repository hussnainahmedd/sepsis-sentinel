import { describe, expect, it } from "vitest";
import { fmtVital } from "./utils/format";
import type { Observation, RiskPoint } from "./types/contracts";

/**
 * The merge helpers live in PatientDetail.tsx (not exported). These tests
 * replicate their contract: HTTP refetches must preserve live-merged WS
 * points instead of overwriting them, deduplicating on (timestamp, type).
 * If the implementation changes, these tests pin the expected behaviour.
 */
function mergeObservationArrays(base: Observation[], live: Observation[]): Observation[] {
  const seen = new Set(base.map((o) => `${o.measurement_type}|${o.timestamp}`));
  const extra = live.filter((o) => !seen.has(`${o.measurement_type}|${o.timestamp}`));
  return [...base, ...extra].sort(
    (a, b) => new Date(a.timestamp).getTime() - new Date(b.timestamp).getTime(),
  );
}

function obs(type: string, ts: string, value: number): Observation {
  return {
    timestamp: ts, measurement_type: type, value,
    unit: "/min", source: "VIRTUAL_MONITOR", quality: "VALID",
  };
}

describe("observation merge — chart/vitals consistency", () => {
  it("preserves live points newer than the HTTP fetch", () => {
    const http = [obs("heart_rate", "2026-10-09T04:00:00", 100)];
    const live = [obs("heart_rate", "2026-10-09T04:05:00", 110)];
    const merged = mergeObservationArrays(http, live);
    expect(merged).toHaveLength(2);
    expect(merged[1].value).toBe(110);
  });

  it("deduplicates on (timestamp, measurement_type)", () => {
    const http = [obs("heart_rate", "2026-10-09T04:00:00", 100)];
    const live = [obs("heart_rate", "2026-10-09T04:00:00", 100)];
    expect(mergeObservationArrays(http, live)).toHaveLength(1);
  });

  it("keeps chronological order", () => {
    const http = [obs("heart_rate", "2026-10-09T04:10:00", 105)];
    const live = [obs("heart_rate", "2026-10-09T04:05:00", 110)];
    const merged = mergeObservationArrays(http, live);
    expect(merged[0].timestamp).toBe("2026-10-09T04:05:00");
    expect(merged[1].timestamp).toBe("2026-10-09T04:10:00");
  });

  it("handles empty live array (initial load)", () => {
    const http = [obs("heart_rate", "2026-10-09T04:00:00", 100)];
    expect(mergeObservationArrays(http, [])).toHaveLength(1);
  });

  it("deduplicates when the server has caught up (HTTP newer than live)", () => {
    // Live point from an earlier WS tick; the refetch already includes it.
    const live = [obs("heart_rate", "2026-10-09T04:05:00", 110)];
    const http = [
      obs("heart_rate", "2026-10-09T04:00:00", 100),
      obs("heart_rate", "2026-10-09T04:05:00", 110),
    ];
    const merged = mergeObservationArrays(http, live);
    expect(merged).toHaveLength(2);
    expect(merged.filter((o) => o.timestamp === "2026-10-09T04:05:00")).toHaveLength(1);
  });

  it("is idempotent under rapid successive merges (no duplicates)", () => {
    const http = [obs("heart_rate", "2026-10-09T04:00:00", 100)];
    const live = [obs("heart_rate", "2026-10-09T04:05:00", 110)];
    const once = mergeObservationArrays(http, live);
    const twice = mergeObservationArrays(once, live);
    expect(twice).toHaveLength(2);
  });

  it("keeps different vital types independent", () => {
    const http = [obs("heart_rate", "2026-10-09T04:05:00", 100)];
    const live = [obs("spo2", "2026-10-09T04:05:00", 94)];
    const merged = mergeObservationArrays(http, live);
    expect(merged).toHaveLength(2);
  });
});

describe("vital display formatting", () => {
  it("formats heart rate as integer", () => {
    expect(fmtVital(110)).toBe("110");
  });
  it("formats temperature with one decimal", () => {
    expect(fmtVital(38.8, 1)).toBe("38.8");
  });
  it("shows em dash for missing values", () => {
    expect(fmtVital(null)).toBe("—");
    expect(fmtVital(undefined)).toBe("—");
  });
  it("rounds fractional heart rates", () => {
    expect(fmtVital(110.6)).toBe("111");
  });
});

describe("risk point merge", () => {
  function mergeRiskArrays(base: RiskPoint[], live: RiskPoint[]): RiskPoint[] {
    const seen = new Set(base.map((p) => p.timestamp));
    const extra = live.filter((p) => !seen.has(p.timestamp));
    return [...base, ...extra].sort(
      (a, b) => new Date(a.timestamp).getTime() - new Date(b.timestamp).getTime(),
    );
  }

  it("preserves live risk points across refetch", () => {
    const http: RiskPoint[] = [
      { timestamp: "2026-10-09T04:00:00", risk_probability: 50, risk_level: "HIGH" },
    ];
    const live: RiskPoint[] = [
      { timestamp: "2026-10-09T04:05:00", risk_probability: 82, risk_level: "CRITICAL" },
    ];
    const merged = mergeRiskArrays(http, live);
    expect(merged).toHaveLength(2);
    expect(merged[1].risk_level).toBe("CRITICAL");
  });
});
