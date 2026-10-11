import { describe, expect, it } from "vitest";
import {
  activePatients,
  selectShowcasePatient,
  isDeteriorating,
} from "./utils/demoPatient";
import { assistantIntro } from "./stores/assistantStore";
import type { Patient } from "./types/contracts";

function patient(over: Partial<Patient> = {}): Patient {
  return {
    display_id: "P-1047",
    bed: "ICU-07",
    unit: "ICU",
    age_group: "60–69",
    sex: "M",
    scenario: "gradual_deterioration",
    status: "MONITORING",
    vitals: null,
    labs: [],
    risk: 50,
    risk_level: "HIGH",
    risk_trend: 0,
    trend_direction: "stable",
    contributors: [],
    last_update: null,
    model_version: "DEMO-RISK-v1",
    v1: null,
    ...over,
  };
}

describe("selectShowcasePatient", () => {
  it("picks the highest operational-risk patient", () => {
    const low = patient({ display_id: "P-2000", risk_level: "LOW", risk: 10 });
    const high = patient({ display_id: "P-1000", risk_level: "HIGH", risk: 60 });
    const crit = patient({ display_id: "P-3000", risk_level: "CRITICAL", risk: 85 });
    expect(selectShowcasePatient([low, high, crit])?.display_id).toBe("P-3000");
  });

  it("breaks risk ties deterministically by lowest display_id", () => {
    const a = patient({ display_id: "P-2000", risk_level: "HIGH", risk: 60 });
    const b = patient({ display_id: "P-1000", risk_level: "HIGH", risk: 60 });
    expect(selectShowcasePatient([a, b])?.display_id).toBe("P-1000");
    expect(selectShowcasePatient([b, a])?.display_id).toBe("P-1000");
  });

  it("ignores discharged patients", () => {
    const gone = patient({ display_id: "P-1047", status: "DISCHARGED", risk_level: "CRITICAL", risk: 99 });
    const here = patient({ display_id: "P-2000", risk_level: "MODERATE", risk: 30 });
    expect(selectShowcasePatient([gone, here])?.display_id).toBe("P-2000");
  });

  it("returns null for an empty board", () => {
    expect(selectShowcasePatient([])).toBeNull();
  });

  it("returns null when every patient is discharged", () => {
    const gone = patient({ status: "DISCHARGED" });
    expect(selectShowcasePatient([gone])).toBeNull();
  });

  it("updates after turnover: discharged showcase is replaced", () => {
    const before = [
      patient({ display_id: "P-1047", risk_level: "CRITICAL", risk: 90 }),
      patient({ display_id: "P-2000", risk_level: "HIGH", risk: 60 }),
    ];
    expect(selectShowcasePatient(before)?.display_id).toBe("P-1047");
    // P-1047 discharged, new admission arrives with a fresh ID
    const after = [
      patient({ display_id: "P-1047", status: "DISCHARGED", risk_level: "CRITICAL", risk: 90 }),
      patient({ display_id: "P-2000", risk_level: "HIGH", risk: 60 }),
      patient({ display_id: "P-3100", risk_level: "MODERATE", risk: 30 }),
    ];
    expect(selectShowcasePatient(after)?.display_id).toBe("P-2000");
  });
});

describe("activePatients", () => {
  it("keeps only MONITORING patients", () => {
    const list = [
      patient({ display_id: "P-1" }),
      patient({ display_id: "P-2", status: "DISCHARGED" }),
    ];
    expect(activePatients(list).map((p) => p.display_id)).toEqual(["P-1"]);
  });
});

describe("isDeteriorating", () => {
  it("is true only for rising trends", () => {
    expect(isDeteriorating(patient({ trend_direction: "rising" }))).toBe(true);
    expect(isDeteriorating(patient({ trend_direction: "rapidly_rising" }))).toBe(true);
    expect(isDeteriorating(patient({ trend_direction: "stable" }))).toBe(false);
    expect(isDeteriorating(patient({ trend_direction: "falling" }))).toBe(false);
  });
});

describe("assistantIntro — dynamic examples", () => {
  it("names the live showcase patient when the board is populated", () => {
    const text = assistantIntro([
      patient({ display_id: "P-2000", bed: "ICU-03", risk_level: "HIGH", risk: 60 }),
    ]);
    expect(text).toContain("P-2000");
    expect(text).toContain("ICU-03");
    expect(text).not.toContain("P-1047");
  });

  it("falls back to generic phrasing on an empty board", () => {
    const text = assistantIntro([]);
    expect(text).not.toContain("P-1047");
    expect(text).toContain("patient ID");
  });
});
