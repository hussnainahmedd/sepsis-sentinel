import {
  Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, Line, LineChart,
  ReferenceArea, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import type { Observation, RiskPoint } from "../types/contracts";
import { fmtClock } from "../utils/format";

const GRID = "#dbe5e9";
const TICK = { fill: "#8496a0", fontSize: 11 } as const;

function ChartTip({ active, payload, label, unit }: any) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-lg border border-line bg-ink-900 px-3 py-2 shadow-xl">
      <p className="text-[11px] text-fog-500">{fmtClock(label, true)}</p>
      {payload.map((p: any) => (
        <p key={p.dataKey} className="tnum text-[13px] font-medium" style={{ color: p.color || "#1d2b33" }}>
          {typeof p.value === "number" ? p.value.toFixed(p.payload?.digits ?? 0) : p.value}
          {unit ? ` ${unit}` : ""}
        </p>
      ))}
    </div>
  );
}

/** Risk trajectory with clinical band shading (25 / 50 / 80). */
export function RiskTrajectoryChart({ data, height = 240 }: { data: RiskPoint[]; height?: number }) {
  const rows = data.map((d) => ({
    t: d.timestamp, risk: Math.round(d.risk_probability * 10) / 10,
  }));
  return (
    <ResponsiveContainer width="100%" height={height}>
      <AreaChart data={rows} margin={{ top: 8, right: 12, bottom: 0, left: -18 }}>
        <defs>
          <linearGradient id="riskFill" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#d96c1e" stopOpacity={0.30} />
            <stop offset="55%" stopColor="#d97706" stopOpacity={0.12} />
            <stop offset="100%" stopColor="#17808f" stopOpacity={0.05} />
          </linearGradient>
        </defs>
        <CartesianGrid stroke={GRID} strokeDasharray="3 6" vertical={false} />
        <XAxis dataKey="t" tickFormatter={(t) => fmtClock(t)} tick={TICK} axisLine={{ stroke: GRID }} tickLine={false} minTickGap={48} />
        <YAxis domain={[0, 100]} tick={TICK} axisLine={false} tickLine={false} />
        <ReferenceArea y1={25} y2={50} fill="#d97706" fillOpacity={0.05} />
        <ReferenceArea y1={50} y2={80} fill="#d96c1e" fillOpacity={0.055} />
        <ReferenceArea y1={80} y2={100} fill="#cf3527" fillOpacity={0.06} />
        <Tooltip content={<ChartTip unit="%" />} />
        <Area type="monotone" dataKey="risk" stroke="#d96c1e" strokeWidth={2}
          fill="url(#riskFill)" isAnimationActive={false} />
      </AreaChart>
    </ResponsiveContainer>
  );
}

const VITAL_STYLE: Record<string, { color: string; unit: string; digits: number; domain?: [number, number] }> = {
  heart_rate: { color: "#d64541", unit: "/min", digits: 0 },
  respiratory_rate: { color: "#1f8ac0", unit: "/min", digits: 0 },
  systolic_bp: { color: "#7c5cbf", unit: "mmHg", digits: 0 },
  spo2: { color: "#1e9e6a", unit: "%", digits: 0, domain: [80, 100] },
  temperature: { color: "#d97706", unit: "°C", digits: 1, domain: [35, 41] },
};

export function VitalChart({ data, type, height = 132 }: { data: Observation[]; type: string; height?: number }) {
  const style = VITAL_STYLE[type] ?? { color: "#17808f", unit: "", digits: 0 };
  const rows = data
    .filter((d) => d.measurement_type === type)
    .map((d) => ({ t: d.timestamp, v: d.value, digits: style.digits }));
  return (
    <ResponsiveContainer width="100%" height={height}>
      <LineChart data={rows} margin={{ top: 6, right: 10, bottom: 0, left: -22 }}>
        <CartesianGrid stroke={GRID} strokeDasharray="3 6" vertical={false} />
        <XAxis dataKey="t" tickFormatter={(t) => fmtClock(t)} tick={TICK} axisLine={{ stroke: GRID }} tickLine={false} minTickGap={56} />
        <YAxis domain={style.domain ?? ["auto", "auto"]} tick={TICK} axisLine={false} tickLine={false} />
        <Tooltip content={<ChartTip unit={style.unit} />} />
        <Line type="monotone" dataKey="v" stroke={style.color} strokeWidth={1.8}
          dot={false} connectNulls isAnimationActive={false} />
      </LineChart>
    </ResponsiveContainer>
  );
}

export function AlertsBarChart({ data }: { data: { timestamp: string; count: number }[] }) {
  const rows = data.map((d) => ({ t: d.timestamp, count: d.count }));
  return (
    <ResponsiveContainer width="100%" height={190}>
      <BarChart data={rows} margin={{ top: 8, right: 12, bottom: 0, left: -24 }}>
        <CartesianGrid stroke={GRID} strokeDasharray="3 6" vertical={false} />
        <XAxis dataKey="t" tickFormatter={(t) => fmtClock(t)} tick={TICK} axisLine={{ stroke: GRID }} tickLine={false} minTickGap={40} />
        <YAxis allowDecimals={false} tick={TICK} axisLine={false} tickLine={false} />
        <Tooltip content={<ChartTip />} cursor={{ fill: "rgba(23,128,143,0.07)" }} />
        <Bar dataKey="count" fill="#17808f" radius={[4, 4, 0, 0]} maxBarSize={26} />
      </BarChart>
    </ResponsiveContainer>
  );
}

export function RiskDistributionChart({ byLevel }: { byLevel: Record<string, number> }) {
  const colors: Record<string, string> = {
    LOW: "#1e9e6a", MODERATE: "#d97706", HIGH: "#d96c1e", CRITICAL: "#cf3527",
  };
  const rows = Object.entries(byLevel).map(([level, count]) => ({ level, count }));
  return (
    <ResponsiveContainer width="100%" height={190}>
      <BarChart data={rows} layout="vertical" margin={{ top: 4, right: 16, bottom: 0, left: 8 }}>
        <CartesianGrid stroke={GRID} strokeDasharray="3 6" horizontal={false} />
        <XAxis type="number" allowDecimals={false} tick={TICK} axisLine={false} tickLine={false} />
        <YAxis type="category" dataKey="level" tick={{ ...TICK, fontSize: 12 }} axisLine={false} tickLine={false} width={76} />
        <Tooltip content={<ChartTip />} cursor={{ fill: "rgba(23,128,143,0.07)" }} />
        <Bar dataKey="count" radius={[0, 4, 4, 0]} maxBarSize={22}>
          {rows.map((r) => (
            <Cell key={r.level} fill={colors[r.level]} fillOpacity={0.85} />
          ))}
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  );
}
