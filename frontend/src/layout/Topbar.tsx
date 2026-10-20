import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Bell, ChevronRight, Search, Wifi, WifiOff } from "lucide-react";
import { useClinicalStore } from "../stores/clinicalStore";
import { AlarmSoundToggle } from "../components/CameraAlerts";
import { fmtClock } from "../utils/format";
import { RiskBadge } from "../components/ui";
import { cn } from "../utils/cn";

/** V2 — Clinical command bar.
 *
 *  A deliberate re-composition, not a re-skin:
 *  - Warm-white neutral surface (not the app's pale green) for strong separation
 *  - Left: command-style search
 *  - Center: unified system-status instrument module
 *  - Right: dark signature clock module + notification control
 *
 *  All data behavior preserved — presentation only. */
export function Topbar() {
  const navigate = useNavigate();
  const patients = useClinicalStore((s) => s.patients);
  const sim = useClinicalStore((s) => s.sim);
  const connected = useClinicalStore((s) => s.connected);
  const monitoring = useClinicalStore((s) => s.monitoring);
  const newAlerts = useClinicalStore(
    (s) => s.alerts.filter((a) => a.status === "NEW").length,
  );

  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const boxRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  const results = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return [];
    return Object.values(patients)
      .filter(
        (p) =>
          p.display_id.toLowerCase().includes(q) ||
          p.bed.toLowerCase().includes(q) ||
          p.unit.toLowerCase().includes(q),
      )
      .slice(0, 6);
  }, [patients, query]);

  useEffect(() => {
    const onClick = (e: MouseEvent) => {
      if (boxRef.current && !boxRef.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", onClick);
    return () => document.removeEventListener("mousedown", onClick);
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement;
      const typing = target.tagName === "INPUT" || target.tagName === "TEXTAREA";
      if (e.key === "/" && !typing && !e.metaKey && !e.ctrlKey) {
        e.preventDefault();
        inputRef.current?.focus();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);

  const go = (id: string) => {
    setOpen(false);
    setQuery("");
    navigate(`/patients/${id}`);
  };

  // Derive a three-state connection indicator from the boolean socket
  // status plus bootstrap progress. Honest: CONNECTING only while the
  // app is still attempting its initial load.
  const loaded = useClinicalStore((s) => s.loaded);
  const loadError = useClinicalStore((s) => s.loadError);
  const connState: "live" | "connecting" | "offline" = connected
    ? "live"
    : !loaded && !loadError
      ? "connecting"
      : "offline";
  const displaySim = sim;
  const displayAlerts = newAlerts;
  const speedLabel = displaySim ? `${displaySim.speed_multiplier * 60}×` : "—";

  return (
    <header className="sticky top-0 z-30 border-b border-stone-200 bg-[#fafaf9]">
      <div className="mx-auto grid h-16 max-w-[1600px] grid-cols-[1fr_auto_1fr] items-center gap-4 px-4 sm:px-6">
        {/* ═══ LEFT · command search ═══ */}
        <div ref={boxRef} className="relative w-64 justify-self-start sm:w-72">
          <div
            className={cn(
              "flex h-10 items-center gap-2.5 rounded-lg border bg-white pl-3 pr-2 transition-all duration-150",
              "border-stone-200 shadow-[0_1px_2px_rgba(0,0,0,0.04)]",
              "hover:border-stone-300",
              "focus-within:border-emerald-600 focus-within:ring-[3px] focus-within:ring-emerald-600/10",
            )}
          >
            <Search size={15} className="shrink-0 text-stone-400" />
            <input
              ref={inputRef}
              value={query}
              onChange={(e) => {
                setQuery(e.target.value);
                setOpen(true);
              }}
              onFocus={() => setOpen(true)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && results[0]) go(results[0].display_id);
                if (e.key === "Escape") setOpen(false);
              }}
              placeholder="Search patients, beds, units"
              aria-label="Search patients"
              className="w-full bg-transparent text-[13.5px] text-stone-900 placeholder:text-stone-400 focus:outline-none"
            />
            <kbd className="hidden shrink-0 rounded border border-stone-200 bg-stone-50 px-1.5 py-0.5 font-mono text-[11px] font-semibold text-stone-400 sm:block">
              /
            </kbd>
          </div>
          {open && results.length > 0 && (
            <div className="absolute left-0 right-0 top-full z-40 mt-2 overflow-hidden rounded-xl border border-stone-200 bg-white shadow-[0_16px_40px_rgba(0,0,0,0.12)]">
              <p className="border-b border-stone-100 px-3.5 py-2 text-[10px] font-bold uppercase tracking-[0.12em] text-stone-400">
                Patients
              </p>
              {results.map((p) => (
                <button
                  key={p.display_id}
                  onClick={() => go(p.display_id)}
                  className="group flex w-full items-center gap-3 px-3.5 py-2.5 text-left transition-colors hover:bg-stone-50"
                >
                  <span className="font-mono text-[13px] font-semibold text-stone-900">
                    {p.display_id}
                  </span>
                  <span className="text-[12.5px] text-stone-500">{p.bed} · {p.unit}</span>
                  <span className="ml-auto flex items-center gap-2">
                    <RiskBadge level={p.risk_level} />
                    <ChevronRight
                      size={14}
                      className="text-stone-300 transition-transform group-hover:translate-x-0.5 group-hover:text-stone-500"
                    />
                  </span>
                </button>
              ))}
            </div>
          )}
        </div>

        {/* ═══ CENTER · system status instrument ═══ */}
        <div className="hidden justify-self-center lg:block">
          <div
            className="flex items-center gap-0 rounded-lg border border-stone-200 bg-white shadow-[0_1px_2px_rgba(0,0,0,0.04)]"
            title="Virtual Hospital Simulator — live system status"
            role="status"
            aria-live="polite"
          >
            {/* virtual hospital */}
            <div className="flex items-center gap-2.5 px-4 py-2">
              <span className="relative flex h-2 w-2">
                <span
                  className={cn(
                    "absolute inline-flex h-full w-full rounded-full opacity-50 motion-safe:animate-ping",
                    connState === "live" ? "bg-emerald-500" : "bg-stone-400",
                  )}
                  style={{ animationDuration: "2.5s" }}
                />
                <span
                  className={cn(
                    "relative inline-flex h-2 w-2 rounded-full",
                    connState === "live" ? "bg-emerald-500" : "bg-stone-400",
                  )}
                />
              </span>
              <div className="leading-none">
                <p className="text-[11px] font-bold uppercase tracking-[0.1em] text-stone-800">
                  Virtual Hospital
                </p>
                <p className="mt-1 text-[9px] font-semibold uppercase tracking-[0.16em] text-stone-400">
                  Simulated environment
                </p>
              </div>
            </div>

            <div className="h-8 w-px bg-stone-200" aria-hidden />

            {/* backend connection — three states */}
            <div className="flex items-center gap-2 px-4 py-2">
              <span
                className={cn(
                  "flex h-6 w-6 items-center justify-center rounded-md transition-colors",
                  connState === "live" && "bg-emerald-50 text-emerald-600",
                  connState === "connecting" && "bg-amber-50 text-amber-600",
                  connState === "offline" && "bg-red-50 text-red-500",
                )}
              >
                {connState === "live" ? (
                  <Wifi size={13} />
                ) : connState === "connecting" ? (
                  <Wifi size={13} className="motion-safe:animate-pulse" />
                ) : (
                  <WifiOff size={13} />
                )}
              </span>
              <div className="leading-none">
                <p
                  className={cn(
                    "text-[11px] font-bold uppercase tracking-[0.1em]",
                    connState === "live" && "text-emerald-700",
                    connState === "connecting" && "text-amber-600",
                    connState === "offline" && "text-red-600",
                  )}
                >
                  {connState === "live" ? "Live" : connState === "connecting" ? "Connecting" : "Offline"}
                </p>
                <p className="mt-1 text-[9px] font-semibold uppercase tracking-[0.16em] text-stone-400">
                  Backend stream
                </p>
              </div>
            </div>

            <div className="h-8 w-px bg-stone-200" aria-hidden />

            {/* monitoring master switch state — STANDBY must be
                visible from every page, never hidden behind System */}
            <div className="flex items-center gap-2 px-4 py-2">
              <span
                className={cn(
                  "h-2 w-2 rounded-full",
                  monitoring?.state === "RUNNING"
                    ? "bg-emerald-500"
                    : monitoring?.state === "STANDBY"
                      ? "bg-amber-500"
                      : "bg-stone-300",
                )}
              />
              <div className="leading-none">
                <p
                  className={cn(
                    "text-[11px] font-bold uppercase tracking-[0.1em]",
                    monitoring?.state === "RUNNING" && "text-emerald-700",
                    monitoring?.state === "STANDBY" && "text-amber-600",
                    !monitoring && "text-stone-400",
                  )}
                >
                  {monitoring?.state === "RUNNING"
                    ? "Monitoring"
                    : monitoring?.state === "STANDBY"
                      ? "Standby"
                      : "—"}
                </p>
                <p className="mt-1 text-[9px] font-semibold uppercase tracking-[0.16em] text-stone-400">
                  Data generation
                </p>
              </div>
            </div>
          </div>
        </div>

        {/* ═══ RIGHT · clock instrument + notifications ═══ */}
        <div className="flex items-center gap-2.5 justify-self-end">
          {/* Stage 3: audible camera-alarm arming (browser gesture) */}
          <AlarmSoundToggle />
          {/* signature clock module — dark instrument panel */}
          <div
            className="hidden rounded-lg bg-stone-900 px-4 py-1.5 shadow-[0_2px_8px_rgba(0,0,0,0.15)] sm:block"
            title="Simulated clinical time (configured speed, not measured throughput)"
          >
            <div className="flex items-baseline gap-2.5">
              <p className="tnum font-mono text-[17px] font-semibold tracking-tight text-stone-50">
                {displaySim?.sim_time ? fmtClock(displaySim.sim_time, true) : "--:--:--"}
              </p>
              <span className="rounded bg-stone-800 px-1.5 py-0.5 font-mono text-[10.5px] font-bold text-emerald-400">
                {speedLabel}
              </span>
            </div>
            <p className="mt-0.5 flex items-center gap-1.5 text-[8.5px] font-bold uppercase tracking-[0.18em] text-stone-500">
              Sim time
              {displaySim?.mode === "EVENT_DEMO" && (
                <span className="text-amber-400">· Demo</span>
              )}
            </p>
          </div>

          {/* mobile clock — compact, hidden until sim data loads */}
          {displaySim?.sim_time && (
            <p className="tnum font-mono text-[13px] font-semibold text-stone-800 sm:hidden">
              {fmtClock(displaySim.sim_time, true)}
            </p>
          )}

          {/* notifications — instrument-matched control */}
          <button
            onClick={() => navigate("/alerts")}
            className={cn(
              "relative flex h-10 items-center gap-2 rounded-lg border px-3 transition-all duration-150",
              "border-stone-200 bg-white text-stone-500 shadow-[0_1px_2px_rgba(0,0,0,0.04)]",
              "hover:-translate-y-[1px] hover:border-stone-300 hover:text-stone-800 hover:shadow-[0_4px_12px_rgba(0,0,0,0.08)]",
              "focus:outline-none focus:ring-[3px] focus:ring-emerald-600/10 active:translate-y-0",
              displayAlerts > 0 && "border-stone-300",
            )}
            aria-label={displayAlerts > 0 ? `${displayAlerts} new alerts — open alerts` : "Open alerts"}
          >
            <Bell size={16} strokeWidth={1.75} />
            <span className="hidden text-[10px] font-bold uppercase tracking-[0.14em] lg:block">
              Alerts
            </span>
            {displayAlerts > 0 ? (
              <span className="tnum flex h-[18px] min-w-[18px] items-center justify-center rounded-full bg-red-600 px-1 text-[10px] font-bold leading-none text-white">
                {displayAlerts > 99 ? "99+" : displayAlerts}
              </span>
            ) : (
              <span className="tnum hidden h-[18px] min-w-[18px] items-center justify-center rounded-full bg-stone-100 px-1 text-[10px] font-bold leading-none text-stone-400 lg:flex">
                0
              </span>
            )}
          </button>
        </div>
      </div>
    </header>
  );
}
