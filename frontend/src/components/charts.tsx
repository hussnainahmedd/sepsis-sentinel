import {
  Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, Line, LineChart,
  ReferenceArea, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import type { Observation, RiskPoint } from "../types/contracts";
import { fmtClock } from "../utils/format";

const GRID = "#1c2c47";
const TICK = { fill: "#64769a", fontSize: 11 } as const;

function ChartTip({ active, payload, label, unit }: any) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-lg border border-line bg-ink-900 px-3 py-2 shadow-xl">
      <p className="text-[11px] text-fog-500">{fmtClock(label, true)}</p>
      {payload.map((p: any) => (
        <p key={p.dataKey} className="tnum text-[13px] font-medium" style={{ color: p.color || "#e8effa" }}>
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
            <stop offset="0%" stopColor="#fb923c" stopOpacity={0.35} />
            <stop offset="55%" stopColor="#fbbf24" stopOpacity={0.12} />
            <stop offset="100%" stopColor="#4c8dff" stopOpacity={0.04} />
          </linearGradient>
        </defs>
        <CartesianGrid stroke={GRID} strokeDasharray="3 6" vertical={false} />
        <XAxis dataKey="t" tickFormatter={(t) => fmtClock(t)} tick={TICK} axisLine={{ stroke: GRID }} tickLine={false} minTickGap={48} />
        <YAxis domain={[0, 100]} tick={TICK} axisLine={false} tickLine={false} />
        <ReferenceArea y1={25} y2={50} fill="#fbbf24" fillOpacity={0.045} />
        <ReferenceArea y1={50} y2={80} fill="#fb923c" fillOpacity={0.05} />
        <ReferenceArea y1={80} y2={100} fill="#f87171" fillOpacity={0.06} />
        <Tooltip content={<ChartTip unit="%" />} />
        <Area type="monotone" dataKey="risk" stroke="#f5c069" strokeWidth={2}
          fill="url(#riskFill)" isAnimationActive={false} />
      </AreaChart>
    </ResponsiveContainer>
  );
}

const VITAL_STYLE: Record<string, { color: string; unit: string; digits: number; domain?: [number, number] }> = {
  heart_rate: { color: "#f87171", unit: "/min", digits: 0 },
  respiratory_rate: { color: "#38bdf8", unit: "/min", digits: 0 },
  systolic_bp: { color: "#a78bfa", unit: "mmHg", digits: 0 },
  spo2: { color: "#34d399", unit: "%", digits: 0, domain: [80, 100] },
  temperature: { color: "#fbbf24", unit: "°C", digits: 1, domain: [35, 41] },
};

export function VitalChart({ data, type, height = 132 }: { data: Observation[]; type: string; height?: number }) {
  const style = VITAL_STYLE[type] ?? { color: "#6aa6ff", unit: "", digits: 0 };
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
        <Tooltip content={<ChartTip />} cursor={{ fill: "rgba(76,141,255,0.06)" }} />
        <Bar dataKey="count" fill="#4c8dff" radius={[4, 4, 0, 0]} maxBarSize={26} />
      </BarChart>
    </ResponsiveContainer>
  );
}

export function RiskDistributionChart({ byLevel }: { byLevel: Record<string, number> }) {
  const colors: Record<string, string> = {
    LOW: "#34d399", MODERATE: "#fbbf24", HIGH: "#fb923c", CRITICAL: "#f87171",
  };
  const rows = Object.entries(byLevel).map(([level, count]) => ({ level, count }));
  return (
    <ResponsiveContainer width="100%" height={190}>
      <BarChart data={rows} layout="vertical" margin={{ top: 4, right: 16, bottom: 0, left: 8 }}>
        <CartesianGrid stroke={GRID} strokeDasharray="3 6" horizontal={false} />
        <XAxis type="number" allowDecimals={false} tick={TICK} axisLine={false} tickLine={false} />
        <YAxis type="category" dataKey="level" tick={{ ...TICK, fontSize: 12 }} axisLine={false} tickLine={false} width={76} />
        <Tooltip content={<ChartTip />} cursor={{ fill: "rgba(76,141,255,0.06)" }} />
        <Bar dataKey="count" radius={[0, 4, 4, 0]} maxBarSize={22}>
          {rows.map((r) => (
            <Cell key={r.level} fill={colors[r.level]} fillOpacity={0.85} />
          ))}
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  );
}
