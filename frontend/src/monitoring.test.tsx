/**
 * Manual monitoring control (frontend) verification.
 *
 * Covers: the store's monitoring state + monitoring.updated event;
 * the System page panel rendering RUNNING and STANDBY honestly
 * (status chip, last started/stopped, what runs vs what stops,
 * the camera note, the demonstration-only label, Start vs Stop
 * affordances); and the camera panel's STANDBY state — readings
 * paused, explicitly NOT a normal reading.
 */
import { beforeEach, describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { MonitoringPanel } from "./pages/SystemPage";
import {
  MonitoringControlCard, MonitoringStandbyBanner,
} from "./components/MonitoringControls";
import { CameraPanel } from "./components/CameraAlerts";
import { useClinicalStore } from "./stores/clinicalStore";
import type { MonitoringState } from "./types/contracts";

const RUNNING: MonitoringState = {
  state: "RUNNING", session_id: 7,
  last_started_at: "2026-10-21T10:00:00", last_stopped_at: null,
  source: "database", worker_running: true, prototype: "x",
};
const STANDBY: MonitoringState = {
  state: "STANDBY", session_id: 7,
  last_started_at: "2026-10-21T09:00:00",
  last_stopped_at: "2026-10-21T09:30:00",
  source: "database", worker_running: false, prototype: "x",
};

beforeEach(() => {
  useClinicalStore.setState({ monitoring: null, cameraAlerts: [],
                              cameraByPatient: {} });
});

describe("monitoring store", () => {
  it("applies monitoring.updated events", () => {
    useClinicalStore.getState().applyEvent({
      type: "monitoring.updated", timestamp: "2026-10-21T10:00:00",
      patient_id: null, payload: RUNNING,
    } as never);
    expect(useClinicalStore.getState().monitoring?.state)
      .toBe("RUNNING");
    useClinicalStore.getState().applyEvent({
      type: "monitoring.updated", timestamp: "2026-10-21T10:05:00",
      patient_id: null, payload: STANDBY,
    } as never);
    expect(useClinicalStore.getState().monitoring?.state)
      .toBe("STANDBY");
  });
});

describe("MonitoringPanel", () => {
  it("RUNNING: status, stop affordance, explanation", () => {
    const html = renderToStaticMarkup(<MonitoringPanel state={RUNNING} />);
    expect(html).toContain("MONITORING RUNNING");
    expect(html).toContain("Stop Monitoring");
    expect(html).not.toContain("Start Monitoring");
    expect(html).toContain("Last started");
    expect(html).toContain("Demonstration only");
    expect(html).toContain("not a clinical safety mechanism");
  });

  it("STANDBY: honest status, start affordance, camera note", () => {
    const html = renderToStaticMarkup(<MonitoringPanel state={STANDBY} />);
    expect(html).toContain("STANDBY — NOT MONITORING");
    expect(html).toContain("Start Monitoring");
    expect(html).not.toContain("Stop Monitoring");
    expect(html).toContain("Last stopped");
    expect(html).toContain("no database growth");
    expect(html).toContain("never shown as normal");
  });
});

describe("MonitoringControlCard (dashboard)", () => {
  it("ACTIVE: status, elapsed, observations saved, stop", () => {
    const active: MonitoringState = {
      ...RUNNING, observations_saved: 1234,
      retention_max_observations: 500000,
    };
    const html = renderToStaticMarkup(
      <MonitoringControlCard state={active} />);
    expect(html).toContain("MONITORING ACTIVE");
    expect(html).toContain("Started:");
    expect(html).toContain("Observations saved:");
    expect(html).toContain("1,234");
    expect(html).toContain("cap 500,000");
    expect(html).toContain("Stop Monitoring");
    expect(html).not.toContain("Start Monitoring");
  });

  it("STANDBY: start affordance + no-generation note", () => {
    const html = renderToStaticMarkup(
      <MonitoringControlCard state={STANDBY} />);
    expect(html).toContain("STANDBY");
    expect(html).toContain("Start Monitoring");
    expect(html).toContain(
      "No data is being generated or stored while in standby.");
    expect(html).toContain("Last stopped:");
  });

  it("ERROR: unknown state is shown as an error, never standby", () => {
    const html = renderToStaticMarkup(
      <MonitoringControlCard state={null} />);
    expect(html).toContain("STATUS ERROR");
    expect(html).toContain("unknown, not assumed");
  });
});

describe("MonitoringStandbyBanner (patient views)", () => {
  it("renders in STANDBY with a start action", () => {
    const html = renderToStaticMarkup(
      <MonitoringStandbyBanner state={STANDBY} />);
    expect(html).toContain("STANDBY — monitoring is stopped");
    expect(html).toContain("Start Monitoring");
    expect(html).toContain("Historical data below is preserved");
  });

  it("renders nothing while ACTIVE", () => {
    const html = renderToStaticMarkup(
      <MonitoringStandbyBanner state={RUNNING} />);
    expect(html).toBe("");
  });
});

describe("CameraPanel in standby", () => {
  it("shows STANDBY instead of values or a normal state", () => {
    const html = renderToStaticMarkup(
      <CameraPanel reading={null} alerts={[]}
                   monitoringState={STANDBY} />);
    expect(html).toContain("STANDBY — monitoring is stopped");
    expect(html).toContain("NOT a normal reading");
  });
});

describe("DemoTokenPrompt (Stop-auth recovery)", () => {
  it("required: explains the token, offers save & retry", async () => {
    const { DemoTokenPrompt } = await import(
      "./components/MonitoringControls");
    const html = renderToStaticMarkup(
      <DemoTokenPrompt issue="required" busy={false}
                       onSubmit={() => {}} onDismiss={() => {}} />,
    );
    expect(html).toContain("Demo Access token");
    expect(html).toContain("Save token &amp; retry");
    expect(html).toContain('type="password"');
    expect(html).toContain("browser tab session");
  });

  it("denied: says the token was rejected and offers re-entry", async () => {
    const { DemoTokenPrompt } = await import(
      "./components/MonitoringControls");
    const html = renderToStaticMarkup(
      <DemoTokenPrompt issue="denied" busy={false}
                       onSubmit={() => {}} onDismiss={() => {}} />,
    );
    expect(html).toContain("rejected by the backend");
    expect(html).toContain("Save token &amp; retry");
  });
});

describe("one-click stop (owner directive 2026-10-21)", () => {
  it("RUNNING card shows a direct Stop button and NO confirm step", () => {
    const html = renderToStaticMarkup(
      <MonitoringControlCard state={RUNNING} />);
    expect(html).toContain("Stop Monitoring");
    expect(html).not.toContain("Confirm Stop");
    expect(html).not.toContain("Stop all monitoring");
  });

  it("RUNNING system panel likewise has no confirm step", async () => {
    const { MonitoringPanel } = await import("./pages/SystemPage");
    const html = renderToStaticMarkup(
      <MonitoringPanel state={RUNNING} />);
    expect(html).toContain("Stop Monitoring");
    expect(html).not.toContain("Confirm Stop");
  });
});

describe("retention policy display (Task 2)", () => {
  it("card shows the retention policy when configured", () => {
    const html = renderToStaticMarkup(
      <MonitoringControlCard
        state={{ ...RUNNING, retention_passes: 15 }} />);
    expect(html).toContain("Retention:");
    expect(html).toContain("newest 15 passes kept");
  });

  it("card omits the retention line when retention is off", () => {
    const html = renderToStaticMarkup(
      <MonitoringControlCard state={RUNNING} />);
    expect(html).not.toContain("passes kept");
  });
});
