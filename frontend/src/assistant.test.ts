import { describe, expect, it, beforeEach, vi } from "vitest";
import { fmtDelta, answerClinicalQuestion } from "./services/assistant";
import { useAssistantStore, assistantIntro } from "./stores/assistantStore";
import type { Patient } from "./types/contracts";

// Minimal sessionStorage for the node test environment.
const storage = new Map<string, string>();
vi.stubGlobal("sessionStorage", {
  getItem: (k: string) => storage.get(k) ?? null,
  setItem: (k: string, v: string) => void storage.set(k, v),
  removeItem: (k: string) => void storage.delete(k),
  clear: () => storage.clear(),
});

function patient(over: Partial<Patient> = {}): Patient {
  return {
    display_id: "P-1047",
    bed: "ICU-07",
    unit: "ICU",
    age_group: "60–69",
    sex: "M",
    scenario: "gradual_deterioration",
    status: "MONITORING",
    vitals: {
      heart_rate: 110, respiratory_rate: 28, systolic_bp: 95, diastolic_bp: 60,
      spo2: 94, temperature: 38.8, mean_arterial_pressure: 72,
      measured_at: "2026-10-09T05:00:00", data_quality: "VALID",
    },
    labs: [],
    risk: 82,
    risk_level: "CRITICAL",
    risk_trend: 12,
    trend_direction: "rising",
    contributors: [
      { key: "hr", label: "Heart rate", direction: "up", value: 110, unit: "/min", delta: 0.10000000000000142, contribution: 0.35, severity: "high" },
      { key: "lactate", label: "Lactate", direction: "down", value: 3.2, unit: "mmol/L", delta: -0.5, contribution: 0.25, severity: "moderate" },
    ],
    last_update: "2026-10-09T05:00:00",
    model_version: "DEMO-RISK-v1",
    v1: null,
    ...over,
  };
}

describe("fmtDelta — floating-point display", () => {
  it("formats +0.10000000000000142 as +0.1", () => {
    expect(fmtDelta(0.10000000000000142)).toBe("+0.1");
  });
  it("formats +0.3000000000000007 as +0.3", () => {
    expect(fmtDelta(0.3000000000000007)).toBe("+0.3");
  });
  it("formats -0.5 as -0.5", () => {
    expect(fmtDelta(-0.5)).toBe("-0.5");
  });
  it("normalises -0 to 0.0", () => {
    expect(fmtDelta(-0.00001)).toBe("0.0");
  });
  it("keeps integer deltas readable", () => {
    expect(fmtDelta(3)).toBe("+3.0");
  });
});

describe("assistant floating-point in answers", () => {
  it("why-brief renders deltas without FP noise", () => {
    const reply = answerClinicalQuestion("why is P-1047 deteriorating?", {
      patients: [patient()],
      alerts: [],
      simTime: null,
    });
    expect(reply.text).toContain("+0.1 in 30 min");
    expect(reply.text).not.toContain("0.10000000000000142");
    expect(reply.text).toContain("-0.5 in 30 min");
  });
});

describe("assistant chat store — persistence", () => {
  beforeEach(() => {
    sessionStorage.clear();
    // Reset store to a fresh instance state
    useAssistantStore.setState({
      messages: [{ role: "assistant", text: assistantIntro([]) }],
    });
  });

  it("starts with the welcome message", () => {
    const { messages } = useAssistantStore.getState();
    expect(messages).toHaveLength(1);
    expect(messages[0].role).toBe("assistant");
  });

  it("appends user and assistant messages in order", () => {
    const { addMessage } = useAssistantStore.getState();
    addMessage({ role: "user", text: "Who is critical?" });
    addMessage({ role: "assistant", text: "ICU-07 is critical." });
    const { messages } = useAssistantStore.getState();
    expect(messages).toHaveLength(3);
    expect(messages[1]).toMatchObject({ role: "user", text: "Who is critical?" });
    expect(messages[2]).toMatchObject({ role: "assistant", text: "ICU-07 is critical." });
  });

  it("persists to sessionStorage and reloads", () => {
    const { addMessage } = useAssistantStore.getState();
    addMessage({ role: "user", text: "test question" });
    const raw = sessionStorage.getItem("sepsis.assistant.chat.v1");
    expect(raw).toBeTruthy();
    const parsed = JSON.parse(raw!);
    expect(parsed.some((m: { text: string }) => m.text === "test question")).toBe(true);
  });

  it("clearMessages resets to welcome and clears storage", () => {
    const { addMessage, clearMessages } = useAssistantStore.getState();
    addMessage({ role: "user", text: "hello" });
    clearMessages();
    const { messages } = useAssistantStore.getState();
    expect(messages).toHaveLength(1);
    expect(messages[0].text).toBe(assistantIntro([]));
    const raw = sessionStorage.getItem("sepsis.assistant.chat.v1");
    expect(JSON.parse(raw!).some((m: { role: string }) => m.role === "user")).toBe(false);
  });

  it("never stores tokens or credentials", () => {
    const { addMessage } = useAssistantStore.getState();
    addMessage({ role: "user", text: "normal question" });
    const raw = sessionStorage.getItem("sepsis.assistant.chat.v1") ?? "";
    expect(raw.toLowerCase()).not.toContain("token");
    expect(raw.toLowerCase()).not.toContain("password");
    expect(raw.toLowerCase()).not.toContain("bearer");
  });
});
