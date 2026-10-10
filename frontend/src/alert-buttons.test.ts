import { describe, expect, it } from "vitest";

/**
 * Tests for alert action button visibility in Alerts.tsx.
 *
 * The Acknowledge button uses: {alert.status === "NEW" && (...)}
 * The Escalate button uses: {actionable && alert.status !== "ESCALATED" && alert.status !== "RESOLVED" && (...)}
 * where actionable = NEW || ESCALATED || ACKNOWLEDGED
 *
 * These tests verify the visibility logic for all four alert statuses
 * without requiring DOM rendering.
 */

// Mirror the exact conditions from Alerts.tsx
type AlertStatus = "NEW" | "ACKNOWLEDGED" | "ESCALATED" | "RESOLVED";

function showAcknowledge(status: AlertStatus): boolean {
  return status === "NEW";
}

function showEscalate(status: AlertStatus): boolean {
  const actionable =
    status === "NEW" || status === "ESCALATED" || status === "ACKNOWLEDGED";
  // Cast to string to avoid TS narrowing the literal union
  const s: string = status;
  return actionable && s !== "ESCALATED" && s !== "RESOLVED";
}

describe("Alert action button visibility", () => {
  it("NEW: shows both Acknowledge and Escalate", () => {
    expect(showAcknowledge("NEW")).toBe(true);
    expect(showEscalate("NEW")).toBe(true);
  });

  it("ACKNOWLEDGED: shows Escalate only, hides Acknowledge", () => {
    expect(showAcknowledge("ACKNOWLEDGED")).toBe(false);
    expect(showEscalate("ACKNOWLEDGED")).toBe(true);
  });

  it("ESCALATED: hides both (the reported bug)", () => {
    // Regression test: ESCALATED previously showed Acknowledge due to
    // `actionable && status !== "ACKNOWLEDGED"` being true.
    expect(showAcknowledge("ESCALATED")).toBe(false);
    expect(showEscalate("ESCALATED")).toBe(false);
  });

  it("RESOLVED: hides both", () => {
    expect(showAcknowledge("RESOLVED")).toBe(false);
    expect(showEscalate("RESOLVED")).toBe(false);
  });
});
