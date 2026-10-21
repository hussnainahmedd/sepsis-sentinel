import { useEffect } from "react";
import { BrowserRouter, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { api } from "./services/api";
import { clinicalSocket } from "./services/socket";
import { createSimPoller } from "./services/simClock";
import type { WsEvent } from "./types/contracts";
import { useClinicalStore } from "./stores/clinicalStore";
import { Sidebar, MobileNav } from "./layout/Sidebar";
import { Topbar } from "./layout/Topbar";
import { CriticalAlertModal } from "./components/CriticalAlertModal";
import {
  CameraAlertModal, useCameraAlarmSync, useClinicalAlarmSync,
} from "./components/CameraAlerts";
import { Skeleton } from "./components/ui";
import CommandCenter from "./pages/CommandCenter";
import Patients from "./pages/Patients";
import PatientDetail from "./pages/PatientDetail";
import MonitorPage from "./pages/MonitorPage";
import Alerts from "./pages/Alerts";
import Analytics from "./pages/Analytics";
import Integration from "./pages/Integration";
import Research from "./pages/Research";
import SystemPage from "./pages/SystemPage";
import DiagnosticsPage from "./pages/DiagnosticsPage";
import Assistant from "./pages/Assistant";

function useBootstrap() {
  const setPatients = useClinicalStore((s) => s.setPatients);
  const setAlerts = useClinicalStore((s) => s.setAlerts);
  const setSim = useClinicalStore((s) => s.setSim);
  const setLoaded = useClinicalStore((s) => s.setLoaded);
  const setConnected = useClinicalStore((s) => s.setConnected);
  const applyEvent = useClinicalStore((s) => s.applyEvent);
  const connected = useClinicalStore((s) => s.connected);
  const bumpPoll = useClinicalStore((s) => s.bumpPoll);
  const refreshAll = useClinicalStore((s) => s.refreshAll);
  const bootstrap = useClinicalStore((s) => s.bootstrap);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        // Store bootstrap loads patients/alerts/sim PLUS camera
        // alerts and the monitoring state (fail-soft). Loading
        // monitoring HERE is what puts the Monitoring Control card
        // into STANDBY/ACTIVE on first paint — previously it was
        // only ever loaded by refreshAll (reset events / watchdog),
        // so a fresh load in standby showed STATUS ERROR forever.
        await bootstrap();
        if (cancelled) return;
        setLoaded();
      } catch (err) {
        if (cancelled) return;
        const msg = err instanceof Error && err.name === "ApiTimeoutError"
          ? "Backend is taking too long to respond (timeout). The server may be starting up or overloaded — retry in a moment."
          : "Backend unreachable — start the FastAPI server, then retry.";
        setLoaded(msg);
      }
    })();

    clinicalSocket.connect();
    const handleEvent = (event: WsEvent) => {
      applyEvent(event);
      if (event.type === "simulation.reset") {
        // Server wiped and reseeded: refetch authoritative snapshots so
        // the board cannot show pre-reset patients or alerts.
        useClinicalStore.getState().refreshAll().catch(() => {
          /* keep last-known state; live passes will overwrite */
        });
      }
    };
    const offEvent = clinicalSocket.onEvent(handleEvent);
    const offStatus = clinicalSocket.onStatus(setConnected);
    return () => {
      cancelled = true;
      offEvent();
      offStatus();
      clinicalSocket.disconnect();
    };
  }, [applyEvent, bootstrap, setAlerts, setConnected, setLoaded, setPatients, setSim]);

  // Live simulation clock: the backend broadcasts `simulation.status`
  // only on discrete transitions (start/pause/resume/reset), so a
  // WS-only clock freezes between them. Poll the authoritative simStatus
  // while the tab is visible — WS events still land instantly for
  // pause/resume. See services/simClock.ts for the overlap guard.
  useEffect(() => {
    const poller = createSimPoller({
      onSim: setSim,
      isVisible: () => document.visibilityState === "visible",
    });
    poller.start();
    return () => poller.stop();
  }, [setSim]);

  // Polling fallback: if the socket drops, keep patients/alerts honest.
  // Egress-optimized: 30s base interval with exponential backoff on
  // failures (max 5 min). Previously 5s fixed — too aggressive for
  // Supabase Free quota. (simStatus is covered by the live-clock poll above.)
  useEffect(() => {
    if (connected) return;
    let timer: number | undefined;
    let failures = 0;
    let cancelled = false;
    const BASE_MS = 30000;
    const MAX_MS = 300000;
    const poll = async () => {
      if (cancelled) return;
      try {
        const [patients, alerts] = await Promise.all([
          api.patients(), api.alerts(),
        ]);
        if (cancelled) return;
        setPatients(patients);
        setAlerts(alerts);
        bumpPoll();
        failures = 0; // reset backoff on success
      } catch {
        failures += 1; // exponential backoff on failure
      }
      if (!cancelled) {
        const delay = Math.min(MAX_MS, BASE_MS * Math.pow(2, failures));
        timer = window.setTimeout(poll, delay);
      }
    };
    timer = window.setTimeout(poll, BASE_MS);
    return () => {
      cancelled = true;
      if (timer !== undefined) window.clearTimeout(timer);
    };
  }, [connected, bumpPoll, setAlerts, setPatients]);

  // Data-freshness watchdog: detects silent WebSocket (connected but no
  // fresh patient data). If no patient.updated event or API refresh for
  // 90 seconds, trigger a safe incremental refresh via bounded APIs.
  // This handles the case where WS is technically connected but the
  // backend isn't sending fresh data — the polling fallback above only
  // runs when WS is disconnected.
  useEffect(() => {
    const WATCHDOG_INTERVAL_MS = 30000; // Check every 30s
    const STALE_THRESHOLD_MS = 90000;   // 90s without fresh data = stale
    let cancelled = false;

    const check = async () => {
      if (cancelled) return;
      // Only check when tab is visible to avoid background-tab wakeups
      if (document.visibilityState !== "visible") return;

      const state = useClinicalStore.getState();
      const ageMs = Date.now() - state.lastDataAt;

      // Also self-heal a null monitoring state (e.g. the backend
      // was cold-starting during the initial bootstrap fetch): one
      // watchdog cycle must be enough to recover the real state
      // instead of showing STATUS ERROR indefinitely.
      if (ageMs > STALE_THRESHOLD_MS || state.monitoring === null) {
        // Stale data detected — refresh via bounded APIs (same as
        // refreshAll, which uses existing egress-optimized endpoints)
        try {
          await refreshAll();
        } catch {
          // Refresh failed; watchdog will retry on next interval.
          // Exponential backoff is handled by the polling fallback
          // if WS is also down.
        }
      }
    };

    const timer = window.setInterval(check, WATCHDOG_INTERVAL_MS);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [refreshAll]);
}

function BootScreen() {
  return (
    <div className="mx-auto w-full max-w-[1440px] space-y-4 px-6 py-6">
      <div className="grid grid-cols-2 gap-4 xl:grid-cols-4">
        {[...Array(4)].map((_, i) => (
          <Skeleton key={i} className="h-[92px]" />
        ))}
      </div>
      <Skeleton className="h-[68px]" />
      <Skeleton className="h-[420px]" />
      <p className="text-center text-[13px] text-fog-500">
        Connecting to the virtual hospital — generating six hours of clinical history…
      </p>
    </div>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <AppShell />
    </BrowserRouter>
  );
}

function AppShell() {
  useBootstrap();
  useCameraAlarmSync();
  useClinicalAlarmSync();
  const loaded = useClinicalStore((s) => s.loaded);
  const loadError = useClinicalStore((s) => s.loadError);
  const location = useLocation();
  // Diagnostics needs no patient/alert/sim bootstrap — it only uses the
  // WebSocket perf stream. Let it render immediately to avoid blocking
  // on slow snapshot queries.
  const isDiagnostics = location.pathname === "/diagnostics";
  const ready = loaded || isDiagnostics;

  // The full-screen bedside monitor renders OUTSIDE the app shell (no
  // sidebar/topbar) so it can fill a laptop screen for the camera
  // demonstration. It still needs the bootstrapped store, so it waits
  // for `loaded` like every other page.
  const isMonitor = /^\/patients\/[^/]+\/monitor$/.test(location.pathname);
  if (isMonitor) {
    return (
      <>
        {!loaded ? (
          <div className="flex min-h-screen items-center justify-center bg-black">
            <BootScreen />
          </div>
        ) : (
          <Routes>
            <Route path="/patients/:id/monitor" element={<MonitorPage />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        )}
        <CriticalAlertModal />
        <CameraAlertModal />
      </>
    );
  }

  return (
    <>
    <div className="flex min-h-screen">
      <Sidebar />
      <div className="min-w-0 flex-1">
        <Topbar />
        <MobileNav />
        {!ready ? (
          <BootScreen />
        ) : loadError && !isDiagnostics ? (
            <div className="mx-auto max-w-lg px-6 py-20 text-center">
              <p className="font-display text-lg font-semibold text-fog-100">
                Connection lost — live data connection interrupted
              </p>
              <p className="mt-2 text-sm leading-relaxed text-fog-400">{loadError}</p>
              <button
                onClick={() => window.location.reload()}
                className="mt-5 rounded-lg bg-clinical-600 px-4 py-2 text-sm font-medium text-white hover:bg-clinical-500"
              >
                Retry connection
              </button>
            </div>
          ) : (
            <main className="mx-auto w-full max-w-[1500px] px-4 py-5 sm:px-6">
              <Routes>
                <Route path="/" element={<CommandCenter />} />
                <Route path="/patients" element={<Patients />} />
                <Route path="/patients/:id" element={<PatientDetail />} />
                <Route path="/alerts" element={<Alerts />} />
                <Route path="/assistant" element={<Assistant />} />
                <Route path="/analytics" element={<Analytics />} />
                <Route path="/integration" element={<Integration />} />
                <Route path="/integrations" element={<Navigate to="/integration" replace />} />
                <Route path="/research" element={<Research />} />
                <Route path="/system" element={<SystemPage />} />
                <Route path="/diagnostics" element={<DiagnosticsPage />} />
                <Route path="*" element={<Navigate to="/" replace />} />
              </Routes>
              <footer className="mt-10 border-t border-line pt-4 pb-2">
                <p className="text-[11.5px] leading-relaxed text-fog-500">
                  SEPSIS SENTINEL is a research prototype for clinical decision support. It does not
                  replace physician diagnosis and is not for clinical use. Every patient, measurement
                  and alert on this system is generated by the Virtual Hospital Simulator — no real
                  patient data is used.
                </p>
              </footer>
            </main>
          )}
      </div>
    </div>
    <CriticalAlertModal />
    <CameraAlertModal />
    </>
  );
}
