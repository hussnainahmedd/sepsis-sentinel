import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Bell, Search, Wifi, WifiOff } from "lucide-react";
import { useClinicalStore } from "../stores/clinicalStore";
import { fmtClock } from "../utils/format";
import { RiskBadge } from "../components/ui";

export function Topbar() {
  const navigate = useNavigate();
  const patients = useClinicalStore((s) => s.patients);
  const sim = useClinicalStore((s) => s.sim);
  const connected = useClinicalStore((s) => s.connected);
  const newAlerts = useClinicalStore(
    (s) => s.alerts.filter((a) => a.status === "NEW").length,
  );

  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const boxRef = useRef<HTMLDivElement>(null);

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

  const go = (id: string) => {
    setOpen(false);
    setQuery("");
    navigate(`/patients/${id}`);
  };

  return (
    <header className="sticky top-0 z-30 border-b border-line bg-ink-950/90 backdrop-blur">
      <div className="frame-accent" />
      <div className="flex items-center gap-4 px-4 py-3 sm:px-6">
        {/* patient search with autocomplete */}
        <div ref={boxRef} className="relative w-full max-w-sm">
          <Search
            size={16}
            className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-fog-500"
          />
          <input
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setOpen(true);
            }}
            onFocus={() => setOpen(true)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && results[0]) go(results[0].display_id);
            }}
            placeholder="Search patient, bed or unit…"
            aria-label="Search patients"
            className="w-full rounded-lg border border-line bg-ink-900 py-2 pl-9 pr-3 text-[13.5px] text-fog-100 placeholder:text-fog-500 focus:border-line-strong focus:outline-none"
          />
          {open && results.length > 0 && (
            <div className="absolute left-0 right-0 top-full z-40 mt-1.5 overflow-hidden rounded-lg border border-line bg-ink-900 shadow-2xl">
              {results.map((p) => (
                <button
                  key={p.display_id}
                  onClick={() => go(p.display_id)}
                  className="flex w-full items-center gap-3 px-3 py-2 text-left text-[13px] hover:bg-ink-800"
                >
                  <span className="font-medium text-fog-100">{p.display_id}</span>
                  <span className="text-fog-400">{p.bed}</span>
                  <span className="text-fog-500">{p.unit}</span>
                  <span className="ml-auto">
                    <RiskBadge level={p.risk_level} />
                  </span>
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="ml-auto flex items-center gap-4">
          {/* virtual hospital feed status */}
          <div className="hidden items-center gap-2 md:flex" title="Virtual Hospital Simulator feed">
            <span className={`h-2 w-2 rounded-full ${connected ? "bg-low" : "bg-fog-500"}`} />
            <span className="text-xs text-fog-400">
              Virtual Hospital · <span className="font-medium text-fog-300">SIMULATED FEED</span>
            </span>
          </div>

          {/* backend connectivity */}
          <div
            className="hidden items-center gap-1.5 sm:flex"
            title={connected ? "Live WebSocket stream connected" : "Stream interrupted — showing last known state"}
          >
            {connected ? (
              <Wifi size={15} className="text-low" />
            ) : (
              <WifiOff size={15} className="text-critical" />
            )}
            <span className="text-xs text-fog-400">
              {connected ? "Backend connected" : "Connection lost"}
            </span>
          </div>

          {/* simulated clinical clock */}
          <div className="text-right" title="Simulated clinical time">
            <p className="tnum font-mono text-[15px] font-semibold leading-none text-fog-100">
              {fmtClock(sim?.sim_time, true)}
            </p>
            <p className="mt-1 text-[10px] font-medium uppercase tracking-[0.12em] text-fog-500">
              Simulated time · {sim ? `${sim.speed_multiplier * 60}×` : "—"}
              {sim?.mode === "EVENT_DEMO" && (
                <span className="ml-1.5 font-semibold text-moderate">DEMO MODE</span>
              )}
            </p>
          </div>

          <button
            onClick={() => navigate("/alerts")}
            className="relative rounded-lg border border-line bg-ink-900 p-2 text-fog-300 transition-colors hover:bg-ink-800 hover:text-fog-100"
            aria-label="Open alerts"
          >
            <Bell size={17} />
            {newAlerts > 0 && (
              <span className="tnum absolute -right-1.5 -top-1.5 rounded-md bg-critical-deep px-1 py-px text-[10px] font-bold text-white">
                {newAlerts}
              </span>
            )}
          </button>
        </div>
      </div>
    </header>
  );
}
