import { describe, expect, it } from "vitest";
import { alertLabel, alertSeveritySource, isV1Alert } from "./utils/format";

describe("alertLabel", () => {
  it("maps V1_PERSISTENT_RISK to human-readable label", () => {
    expect(alertLabel("V1_PERSISTENT_RISK")).toBe(
      "Persistent elevated risk (research model)",
    );
  });

  it("preserves numeric details after V1 code", () => {
    const out = alertLabel("V1_PERSISTENT_RISK: persistent elevated signal");
    expect(out).toContain("Persistent elevated risk (research model)");
    expect(out).toContain("persistent elevated signal");
  });

  it("maps RISK_SPIKE to human-readable label with details", () => {
    const out = alertLabel("RISK_SPIKE: Rapid risk increase (+16 points in 30m)");
    expect(out).toContain("Rapid operational risk increase");
    expect(out).toContain("+16 points in 30m");
  });

  it("maps V1_ELEVATED_RISK", () => {
    expect(alertLabel("V1_ELEVATED_RISK")).toContain("Elevated risk (research model)");
  });

  it("falls back to raw reason for unknown codes", () => {
    const raw = "SOME_FUTURE_CODE: something happened";
    expect(alertLabel(raw)).toBe(raw);
  });

  it("handles empty string safely", () => {
    expect(alertLabel("")).toBe("");
  });
});

describe("alertSeveritySource", () => {
  it("explains V1 policy for research-model alerts", () => {
    const src = alertSeveritySource({
      trigger_reason: "V1_PERSISTENT_RISK: x",
      severity: "HIGH",
    });
    expect(src).toContain("V1 persistence policy");
    expect(src).not.toContain("DEMO-RISK");
  });

  it("explains DEMO-RISK for operational alerts", () => {
    const src = alertSeveritySource({
      trigger_reason: "RISK_SPIKE: y",
      severity: "HIGH",
    });
    expect(src).toContain("DEMO-RISK-v1");
    expect(src).not.toMatch(/V1 calibrated probability is.*severity driver/);
  });

  it("never implies V1 probability drives operational severity", () => {
    const src = alertSeveritySource({
      trigger_reason: "HIGH_RISK: z",
      severity: "CRITICAL",
    });
    expect(src).toContain("Independent of the V1 research model");
  });
});

describe("isV1Alert consistency", () => {
  it("detects V1 alerts by prefix", () => {
    expect(isV1Alert({ trigger_reason: "V1_PERSISTENT_RISK: abc" })).toBe(true);
    expect(isV1Alert({ trigger_reason: "RISK_SPIKE: abc" })).toBe(false);
  });
});
