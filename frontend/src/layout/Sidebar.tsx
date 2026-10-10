import { NavLink } from "react-router-dom";
import {
  BarChart3, BellRing, FlaskConical, Gauge, LayoutDashboard,
  MessagesSquare, Server, Users, Workflow,
} from "lucide-react";
import { useClinicalStore } from "../stores/clinicalStore";
import { cn } from "../utils/cn";
import { SentinelMark } from "../components/Brand";

const NAV_GROUPS = [
  {
    label: "Monitor",
    items: [
      { to: "/", label: "Command Center", icon: LayoutDashboard, end: true },
      { to: "/patients", label: "Patients", icon: Users },
      { to: "/alerts", label: "Alerts", icon: BellRing, badge: true },
      { to: "/assistant", label: "Assistant", icon: MessagesSquare },
    ],
  },
  {
    label: "Insight",
    items: [
      { to: "/analytics", label: "Analytics", icon: BarChart3 },
      { to: "/research", label: "Research", icon: FlaskConical },
    ],
  },
  {
    label: "System",
    items: [
      { to: "/integration", label: "Integration", icon: Workflow },
      { to: "/system", label: "System", icon: Server },
      { to: "/diagnostics", label: "Diagnostics", icon: Gauge },
    ],
  },
];

function NavItems({ onNavigate }: { onNavigate?: () => void }) {
  const newAlerts = useClinicalStore(
    (s) => s.alerts.filter((a) => a.status === "NEW").length,
  );
  return (
    <>
      {NAV_GROUPS.map((group) => (
        <div key={group.label} className="mb-4">
          <p className="px-3 pb-1.5 text-[10.5px] font-semibold uppercase tracking-[0.12em] text-fog-500">
            {group.label}
          </p>
          <div className="flex flex-col gap-0.5">
            {group.items.map(({ to, label, icon: Icon, end, badge }) => (
              <NavLink
                key={to}
                to={to}
                end={end}
                onClick={onNavigate}
                className={({ isActive }) =>
                  cn(
                    "flex items-center gap-3 rounded-lg px-3 py-2 text-[13.5px] font-medium transition-colors",
                    isActive
                      ? "bg-clinical-500/10 text-clinical-600 shadow-[inset_2px_0_0_#0d7038]"
                      : "text-fog-400 hover:bg-ink-800 hover:text-fog-100",
                  )
                }
              >
                <Icon size={17} strokeWidth={1.9} />
                <span className="flex-1">{label}</span>
                {badge && newAlerts > 0 && (
                  <span className="tnum rounded-md bg-critical-deep px-1.5 py-0.5 text-[11px] font-semibold text-white">
                    {newAlerts}
                  </span>
                )}
              </NavLink>
            ))}
          </div>
        </div>
      ))}
    </>
  );
}

export function Sidebar() {
  return (
    <aside className="sticky top-0 hidden h-screen w-[228px] shrink-0 flex-col border-r border-line bg-ink-900 lg:flex">
      <div className="flex items-center gap-3 px-5 pb-5 pt-6">
        <SentinelMark size={40} className="shrink-0 rounded-[10px]" />
        <div>
          <p className="font-display text-[14.5px] font-bold leading-tight tracking-wide text-fog-100">
            SEPSIS SENTINEL
          </p>
          <p className="text-[10.5px] font-medium uppercase tracking-[0.14em] text-fog-500">
            Early Warning System
          </p>
        </div>
      </div>
      <nav className="flex flex-col px-3" aria-label="Primary">
        <NavItems />
      </nav>
      <div className="mt-auto space-y-3 px-5 pb-6">
        <div className="rounded-lg border border-line bg-ink-800 px-3 py-2.5">
          <p className="text-[11px] font-semibold text-fog-300">
            Research Prototype
          </p>
          <p className="text-[11px] leading-snug text-fog-500">Not for Clinical Use</p>
        </div>
        <p className="text-[11px] leading-relaxed text-fog-500">
          Future Innovators Conference 2026
          <br />
          Air University, Islamabad
        </p>
      </div>
    </aside>
  );
}

export function MobileNav() {
  return (
    <nav
      className="flex gap-1 overflow-x-auto border-b border-line bg-ink-900 px-3 py-2 lg:hidden"
      aria-label="Primary"
    >
      <span className="flex shrink-0 items-center gap-2 pr-2">
        <SentinelMark size={28} className="rounded-[7px]" />
        <span className="whitespace-nowrap font-display text-[12px] font-bold tracking-wide text-fog-100">
          SEPSIS SENTINEL
        </span>
      </span>
      {NAV_GROUPS.flatMap((g) => g.items).map(({ to, label, icon: Icon, end }) => (
        <NavLink
          key={to}
          to={to}
          end={end}
          className={({ isActive }) =>
            cn(
              "flex shrink-0 items-center gap-2 rounded-lg px-3 py-2 text-[13px] font-medium transition-colors",
              isActive
                ? "bg-clinical-500/10 text-clinical-600"
                : "text-fog-400 hover:bg-ink-800 hover:text-fog-100",
            )
          }
        >
          <Icon size={16} strokeWidth={1.9} />
          {label}
        </NavLink>
      ))}
    </nav>
  );
}
