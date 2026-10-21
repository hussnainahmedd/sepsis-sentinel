import { useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ArrowLeft, Maximize, Minimize, ScanText } from "lucide-react";
import { BedsideMonitor, topActiveAlert } from "../components/BedsideMonitor";
import { useClinicalStore } from "../stores/clinicalStore";
import { patientViewState } from "../utils/patientViewState";
import { cn } from "../utils/cn";

/**
 * Dedicated full-screen bedside monitor (rendered outside the app shell
 * — see App.tsx). Built for the physical camera demonstration: open it
 * on the laptop, point the OnePlus 8 at it, and use OCR MODE for a
 * fixed, high-contrast, calibration-friendly display.
 *
 * Simulator-driven only: renders the same store state as every other
 * page. Camera OCR readings never feed back into this display.
 */
export default function MonitorPage() {
  const { id } = useParams<{ id: string }>();
  const patient = useClinicalStore((s) => (id ? s.patients[id] : undefined));
  const simTime = useClinicalStore((s) => s.sim?.sim_time ?? null);
  const connected = useClinicalStore((s) => s.connected);
  const lastDataAt = useClinicalStore((s) => s.lastDataAt);
  const alerts = useClinicalStore((s) => s.alerts);
  const loaded = useClinicalStore((s) => s.loaded);
  const loadError = useClinicalStore((s) => s.loadError);

  const [ocrMode, setOcrMode] = useState(false);
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [nowMs, setNowMs] = useState(() => Date.now());

  // Slow tick so the stale indicator stays honest between WS updates.
  useEffect(() => {
    const t = window.setInterval(() => setNowMs(Date.now()), 5000);
    return () => window.clearInterval(t);
  }, []);

  useEffect(() => {
    const onChange = () => setIsFullscreen(Boolean(document.fullscreenElement));
    document.addEventListener("fullscreenchange", onChange);
    return () => document.removeEventListener("fullscreenchange", onChange);
  }, []);

  const activeAlert = useMemo(
    () => (id ? topActiveAlert(alerts, id) : null),
    [alerts, id],
  );
  const stale = !connected || nowMs - lastDataAt > 90_000;
  const view = patientViewState(Boolean(patient), loaded, loadError);

  const toggleFullscreen = () => {
    if (document.fullscreenElement) {
      void document.exitFullscreen().catch(() => {});
    } else {
      void document.documentElement.requestFullscreen().catch(() => {});
    }
  };

  return (
    <div className="flex min-h-screen flex-col bg-black p-3 sm:p-4">
      <div className="mb-3 flex items-center justify-between gap-3">
        <Link
          to={id ? `/patients/${id}` : "/patients"}
          className="inline-flex items-center gap-1.5 text-[13px] text-white/60 hover:text-white"
        >
          <ArrowLeft size={14} /> Patient detail
        </Link>
        <div className="flex items-center gap-2">
          <button
            onClick={() => setOcrMode((m) => !m)}
            aria-pressed={ocrMode}
            className={cn(
              "inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-[13px] font-medium",
              ocrMode
                ? "border-emerald-400/60 bg-emerald-400/15 text-emerald-200"
                : "border-white/20 text-white/70 hover:text-white",
            )}
          >
            <ScanText size={14} /> OCR Mode {ocrMode ? "On" : "Off"}
          </button>
          <button
            onClick={toggleFullscreen}
            className="inline-flex items-center gap-1.5 rounded-lg border border-white/20 px-3 py-1.5 text-[13px] font-medium text-white/70 hover:text-white"
          >
            {isFullscreen ? <Minimize size={14} /> : <Maximize size={14} />}
            {isFullscreen ? "Exit full screen" : "Full screen"}
          </button>
        </div>
      </div>

      <div className="flex flex-1 flex-col justify-center">
        {view === "found" && patient ? (
          <BedsideMonitor
            patient={patient}
            simTime={simTime}
            connected={connected}
            stale={stale}
            activeAlert={activeAlert}
            ocrMode={ocrMode}
            fullScreen
          />
        ) : view === "connection-failed" ? (
          <div className="rounded-xl bg-black p-10 text-center text-white/60 ring-1 ring-white/15">
            <p className="text-lg font-semibold text-white">Connection failed</p>
            <p className="mx-auto mt-1 max-w-md text-sm">
              Live patient data could not be loaded, so this patient's status
              is unknown — this is a connection problem, not a missing
              patient. {loadError}
            </p>
          </div>
        ) : view === "loading" ? (
          <div className="rounded-xl bg-black p-10 text-center text-white/60 ring-1 ring-white/15">
            <p className="text-lg font-semibold text-white">Connecting…</p>
            <p className="mt-1 text-sm">Loading live patient data.</p>
          </div>
        ) : (
          <div className="rounded-xl bg-black p-10 text-center text-white/60 ring-1 ring-white/15">
            <p className="text-lg font-semibold text-white">Patient not found</p>
            <p className="mt-1 text-sm">
              This bed is not part of the simulated hospital census.
            </p>
          </div>
        )}
      </div>

      <p className="mt-3 text-center text-[11px] text-white/35">
        SEPSIS SENTINEL — simulated bedside monitor for the camera
        demonstration. Not a medical device.
      </p>
    </div>
  );
}
