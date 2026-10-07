import { describe, expect, it } from "vitest";
import type { Patient, V1RiskState, WsEvent } from "./types/contracts";
import { useClinicalStore } from "./stores/clinicalStore";
import {
  fmtCalibrated,
  fmtRawScore,
  isV1Alert,
  v1StateOf,
} from "./utils/format";

function v1(over: Partial<V1RiskState> = {}): V1RiskState {
  return {
    model_version: "SEPSIS-SENTINEL-V1",
    clinical_hour: 3,
    clinical_timestamp: "2026-01-01T03:00:00",
    raw_score: 0.42,
    calibrated_probability: 0.02,
    threshold_positive: false,
    consecutive_positive_hours: 0,
    elevated_state: false,
    persistent_alert_state: false,
    threshold: 0.6,
    ...over,
  };
}

function patient(over: Partial<Patient> = {}): Patient {
  return {
    display_id: "P-T1",
    bed: "ICU-01",
    unit: "ICU",
    age_group: "60–69",
    sex: "M",
    scenario: "stable",
    status: "MONITORING",
    vitals: null,
    labs: [],
    risk: 12,
    risk_level: "LOW",
    risk_trend: 0,
    trend_direction: "stable",
    contributors: [],
    last_update: null,
    model_version: "DEMO-RISK-v1",
    v1: null,
    ...over,
  };
}

describe("K. calibrated display", () => {
  it("0.032322… renders as approximately 3.2%", () => {
    expect(fmtCalibrated(0.03232222016740531)).toBe("3.2%");
  });
  it("missing calibrated value never becomes 0%", () => {
    expect(fmtCalibrated(null)).toBe("—");
    expect(fmtCalibrated(undefined)).toBe("—");
  });
});

describe("L. raw display", () => {
  it("0.60 renders as a technical score, never a percentage", () => {
    const out = fmtRawScore(0.6);
    expect(out).toBe("0.6000");
    expect(out).not.toContain("%");
  });
  it("missing raw score never becomes 0%", () => {
    expect(fmtRawScore(null)).toBe("—");
  });
});

describe("G/H/I/J. V1 attention state derivation", () => {
  it("first crossing (counter=1) => Elevated, NOT Persistent", () => {
    const s = v1({
      raw_score: 0.79,
      threshold_positive: true,
      consecutive_positive_hours: 1,
      elevated_state: true,
      persistent_alert_state: false,
    });
    expect(v1StateOf(s)).toBe("elevated");
  });
  it("two consecutive positives => Persistent elevated risk", () => {
    const s = v1({
      raw_score: 0.72,
      threshold_positive: true,
      consecutive_positive_hours: 2,
      elevated_state: true,
      persistent_alert_state: true,
    });
    expect(v1StateOf(s)).toBe("persistent");
  });
  it("broken streak (latest negative) => normal per backend state", () => {
    const s = v1({ raw_score: 0.45 });
    expect(v1StateOf(s)).toBe("normal");
  });
  it("missing V1 => awaiting assessment, never 0%", () => {
    expect(v1StateOf(null)).toBe("awaiting");
    expect(v1StateOf(undefined)).toBe("awaiting");
  });
});

describe("V1 alert identification", () => {
  it("detects V1 persistent alerts by trigger prefix", () => {
    expect(isV1Alert({ trigger_reason: "V1_PERSISTENT_RISK: persistent elevated…" })).toBe(true);
    expect(isV1Alert({ trigger_reason: "Risk crossed into HIGH band" })).toBe(false);
  });
});

describe("F. zustand merge — REST initial + WS updates", () => {
  it("REST bootstrap seeds v1, WS update advances it, absent key keeps state", () => {
    const store = useClinicalStore;
    store.getState().setPatients([patient({ v1: null })]);
    expect(store.getState().patients["P-T1"].v1).toBeNull();

    // WS: new hourly prediction landed (backend includes v1 key)
    const elevated = v1({
      raw_score: 0.79,
      threshold_positive: true,
      consecutive_positive_hours: 1,
      elevated_state: true,
    });
    const upd = (v: V1RiskState | null | undefined, withKey: boolean): WsEvent => {
      const payload: Record<string, unknown> = {
        display_id: "P-T1",
        vitals: null,
        labs: [],
        risk: 12,
        risk_level: "LOW",
        risk_trend: 0,
        trend_direction: "stable",
        contributors: [],
        last_update: null,
      };
      if (withKey) payload.v1 = v;
      return { type: "patient.updated", timestamp: "t", patient_id: "P-T1", payload };
    };
    store.getState().applyEvent(upd(elevated, true));
    expect(v1StateOf(store.getState().patients["P-T1"].v1)).toBe("elevated");

    // WS: tick with no new V1 hour (backend omits the key) -> state kept
    store.getState().applyEvent(upd(undefined, false));
    expect(v1StateOf(store.getState().patients["P-T1"].v1)).toBe("elevated");

    // WS: persistent hour lands
    const persistent = v1({
      raw_score: 0.72,
      threshold_positive: true,
      consecutive_positive_hours: 2,
      elevated_state: true,
      persistent_alert_state: true,
    });
    store.getState().applyEvent(upd(persistent, true));
    expect(v1StateOf(store.getState().patients["P-T1"].v1)).toBe("persistent");

    // WS: explicit null clears back to awaiting
    store.getState().applyEvent(upd(null, true));
    expect(v1StateOf(store.getState().patients["P-T1"].v1)).toBe("awaiting");
  });
});

describe("T. patient turnover WS events", () => {
  it("patient.admitted inserts the snapshot; patient.discharged removes the patient", () => {
    const store = useClinicalStore;
    store.getState().setPatients([patient({ display_id: "P-T1" })]);
    expect(Object.keys(store.getState().patients)).toEqual(["P-T1"]);

    const newcomer = patient({ display_id: "P-1292", bed: "ICU-01" });
    store.getState().applyEvent({
      type: "patient.admitted",
      timestamp: "t",
      patient_id: "P-1292",
      payload: newcomer as unknown as Record<string, unknown>,
    });
    expect(store.getState().patients["P-1292"].bed).toBe("ICU-01");
    expect(store.getState().patients["P-T1"]).toBeDefined();

    store.getState().applyEvent({
      type: "patient.discharged",
      timestamp: "t",
      patient_id: "P-T1",
      payload: { display_id: "P-T1", bed: "ICU-02" },
    });
    expect(store.getState().patients["P-T1"]).toBeUndefined();
    expect(store.getState().patients["P-1292"]).toBeDefined();
  });

  it("patient.discharged for an unknown patient is a no-op", () => {
    const store = useClinicalStore;
    store.getState().setPatients([patient({ display_id: "P-T1" })]);
    const before = store.getState().patients;
    store.getState().applyEvent({
      type: "patient.discharged",
      timestamp: "t",
      patient_id: "P-XXXX",
      payload: {},
    });
    expect(store.getState().patients).toBe(before);
  });
});
