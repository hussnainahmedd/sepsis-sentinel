import {
  Activity,
  ArrowRight,
  Bell,
  Brain,
  Building2,
  Cpu,
  Database,
  HeartPulse,
  MonitorSmartphone,
  Server,
  ShieldCheck,
  Workflow,
  Zap,
} from "lucide-react";
import { cn } from "../utils/cn";

/* ═══════════════════════════════════════════════════════════════
   Premium system architecture diagram — SEPSIS SENTINEL (v2)

   Landscape infographic layout: 4 balanced columns with overlay
   arrows, compact cards, larger typography. No overflow wrappers —
   the grid fits its container at every breakpoint.

   Layout strategy:
   - Desktop (lg+): 4 equal columns, arrows absolutely positioned
     in the gaps between columns (no separate grid tracks)
   - Tablet (md): 2 columns, arrows hidden (flow is top-to-bottom)
   - Mobile: single column stack, vertical arrows between sections

   Understandability: plain-language headings, one-sentence
   explanations, technical terms as secondary detail.

   Technical accuracy (verified against implementation):
   - HL7/FHIR is PLANNED, not in live ingestion
   - No "combined risk view" — models stay visually separate
   - No feedback loop implying retraining (model is frozen)
   - XGBoost shown as backend research component, not downstream service
   - DEMO-RISK-v1 is threshold-based operational scoring
   ═══════════════════════════════════════════════════════════════ */

type BadgeTone = "live" | "simulated" | "research" | "planned";

function Badge({ tone, children }: { tone: BadgeTone; children: React.ReactNode }) {
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-md px-2 py-0.5 text-[11px] font-bold tracking-[0.06em]",
        tone === "live" && "bg-emerald-100 text-emerald-700",
        tone === "simulated" && "bg-sky-100 text-sky-700",
        tone === "research" && "bg-violet-100 text-violet-700",
        tone === "planned" && "bg-stone-200 text-stone-500",
      )}
    >
      {children}
    </span>
  );
}

function Card({
  icon: Icon,
  iconBg,
  title,
  children,
  badge,
  dashed,
}: {
  icon: React.ElementType;
  iconBg: string;
  title: string;
  children: React.ReactNode;
  badge?: React.ReactNode;
  dashed?: boolean;
}) {
  return (
    <div
      className={cn(
        "flex flex-col rounded-xl border bg-white p-4 shadow-[0_1px_3px_rgba(0,0,0,0.06)]",
        dashed ? "border-dashed border-stone-300" : "border-stone-200/80",
      )}
    >
      <div className="flex items-center gap-2.5">
        <span className={cn("flex h-10 w-10 shrink-0 items-center justify-center rounded-xl", iconBg)}>
          <Icon size={20} strokeWidth={1.8} />
        </span>
        <h4 className="text-[15px] font-bold leading-tight text-stone-800">{title}</h4>
      </div>
      <div className="mt-2.5 flex-1 space-y-1.5 text-[13.5px] leading-relaxed text-stone-600">
        {children}
      </div>
      {badge && <div className="mt-3 flex flex-wrap gap-1.5">{badge}</div>}
    </div>
  );
}

function Section({
  number,
  color,
  title,
  subtitle,
  children,
}: {
  number: string;
  color: string;
  title: string;
  subtitle: string;
  children: React.ReactNode;
}) {
  return (
    <div className={cn("flex flex-col rounded-2xl border p-4", color)}>
      <div className="mb-3.5 flex items-center gap-3">
        <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-white text-[15px] font-bold shadow-sm">
          {number}
        </span>
        <div className="min-w-0">
          <h3 className="text-[14px] font-bold uppercase tracking-[0.05em] text-stone-700">{title}</h3>
          <p className="truncate text-[12.5px] text-stone-500">{subtitle}</p>
        </div>
      </div>
      <div className="grid flex-1 content-start gap-3">{children}</div>
    </div>
  );
}

/** Vertical arrow for mobile/tablet stacked layout */
function StackArrow() {
  return (
    <div className="flex items-center justify-center py-0.5 lg:hidden" aria-hidden>
      <ArrowRight size={20} className="rotate-90 text-stone-300" />
    </div>
  );
}

export function ArchitectureDiagram() {
  return (
    <div className="w-full min-w-0 select-text">
      {/* legend */}
      <div className="mb-4 flex flex-wrap items-center gap-x-5 gap-y-2 text-[12.5px] text-stone-500">
        <span className="flex items-center gap-1.5">
          <ArrowRight size={15} className="text-stone-500" /> Live data flow
        </span>
        <span className="flex items-center gap-1.5">
          <ArrowRight size={15} className="text-stone-300" strokeDasharray="4 3" /> Planned / future
        </span>
        <Badge tone="live">LIVE</Badge>
        <Badge tone="simulated">SIMULATED</Badge>
        <Badge tone="research">RESEARCH</Badge>
        <Badge tone="planned">PLANNED</Badge>
      </div>

      {/* ═══ 4-column pipeline with overlay arrows ═══ */}
      <div className="relative">
        <div className="grid min-w-0 gap-3 md:grid-cols-2 lg:grid-cols-4 lg:gap-6">
          {/* ── 1 · PATIENT DATA (blue) ── */}
          <Section
            number="1"
            color="border-sky-200/70 bg-sky-50/60"
            title="Patient Data"
            subtitle="Where patient info comes from"
          >
            <Card
              icon={HeartPulse}
              iconBg="bg-sky-100 text-sky-600"
              title="Virtual Hospital"
              badge={<Badge tone="simulated">SIMULATED • ACTIVE</Badge>}
            >
              <p>24-bed simulated hospital with realistic vitals and lab results.</p>
            </Card>
            <Card
              icon={Building2}
              iconBg="bg-stone-100 text-stone-400"
              title="Real Hospital Systems"
              dashed
              badge={<Badge tone="planned">PLANNED — NOT CONNECTED</Badge>}
            >
              <p>Future EHR, HL7 v2, FHIR R4, and bedside device connections.</p>
            </Card>
          </Section>

          <div className="md:hidden">
            <StackArrow />
          </div>

          {/* ── 2 · DATA PROCESSING (mint) ── */}
          <Section
            number="2"
            color="border-emerald-200/70 bg-emerald-50/60"
            title="Data Processing"
            subtitle="Cleaning measurements"
          >
            <Card
              icon={Activity}
              iconBg="bg-emerald-100 text-emerald-600"
              title="Collect & Check"
              badge={<Badge tone="live">LIVE</Badge>}
            >
              <p>Ingests observations, validates ranges, handles gaps.</p>
            </Card>
            <Card
              icon={Workflow}
              iconBg="bg-emerald-100 text-emerald-600"
              title="Prepare Features"
              badge={<Badge tone="live">LIVE</Badge>}
            >
              <p>Builds 172 time-based clinical features — trends, deltas, windows.</p>
            </Card>
          </Section>

          <div className="md:hidden">
            <StackArrow />
          </div>

          {/* ── 3 · RISK ASSESSMENT (violet) ── */}
          <Section
            number="3"
            color="border-violet-200/70 bg-violet-50/60"
            title="Risk Assessment"
            subtitle="Two independent scores"
          >
            <Card
              icon={Zap}
              iconBg="bg-violet-100 text-violet-600"
              title="DEMO-RISK-v1"
              badge={<Badge tone="live">LIVE • OPERATIONAL</Badge>}
            >
              <p>
                <strong className="font-semibold text-stone-700">Triage score (0–100).</strong> Drives
                the live board — badges, order, alerts.
              </p>
            </Card>
            <div className="flex items-center gap-2 px-1" aria-hidden>
              <div className="h-px flex-1 bg-violet-200" />
              <span className="whitespace-nowrap text-[10px] font-bold uppercase tracking-[0.1em] text-violet-400">
                Independent — not combined
              </span>
              <div className="h-px flex-1 bg-violet-200" />
            </div>
            <Card
              icon={Brain}
              iconBg="bg-violet-100 text-violet-600"
              title="SEPSIS-SENTINEL-V1"
              badge={
                <>
                  <Badge tone="research">RESEARCH</Badge>
                  <Badge tone="research">FROZEN • NOT RETRAINED</Badge>
                </>
              }
            >
              <p>
                <strong className="font-semibold text-stone-700">Research model.</strong> Frozen XGBoost,
                hourly scoring. Two elevated hours trigger a research alert.
              </p>
            </Card>
          </Section>

          <div className="md:hidden">
            <StackArrow />
          </div>

          {/* ── 4 · ALERTS & CARE TEAM (amber) ── */}
          <Section
            number="4"
            color="border-amber-200/70 bg-amber-50/60"
            title="Alerts & Care Team"
            subtitle="Signals to clinicians"
          >
            <Card
              icon={Bell}
              iconBg="bg-amber-100 text-amber-600"
              title="Smart Alerts"
              badge={<Badge tone="live">LIVE</Badge>}
            >
              <p>Plain-language alerts with clear severity — no cryptic codes.</p>
            </Card>
            <Card
              icon={MonitorSmartphone}
              iconBg="bg-amber-100 text-amber-600"
              title="Care Team Tools"
              badge={
                <>
                  <Badge tone="live">LIVE</Badge>
                  <Badge tone="simulated">SIMULATED WORKFLOW</Badge>
                </>
              }
            >
              <p>Command Center, clinical assistant, analytics. Escalation is simulated.</p>
            </Card>
          </Section>
        </div>

        {/* overlay arrows in column gaps (desktop only) */}
        <div className="pointer-events-none absolute inset-0 hidden lg:block" aria-hidden>
          <div className="absolute left-1/4 top-1/2 -translate-x-1/2 -translate-y-1/2">
            <div className="flex flex-col items-center gap-1 rounded-full bg-white px-2.5 py-2 shadow-md ring-1 ring-stone-200">
              <ArrowRight size={18} className="text-stone-500" />
            </div>
          </div>
          <div className="absolute left-2/4 top-1/2 -translate-x-1/2 -translate-y-1/2">
            <div className="flex flex-col items-center gap-1 rounded-full bg-white px-2.5 py-2 shadow-md ring-1 ring-stone-200">
              <ArrowRight size={18} className="text-stone-500" />
            </div>
          </div>
          <div className="absolute left-3/4 top-1/2 -translate-x-1/2 -translate-y-1/2">
            <div className="flex flex-col items-center gap-1 rounded-full bg-white px-2.5 py-2 shadow-md ring-1 ring-stone-200">
              <ArrowRight size={18} className="text-stone-500" />
            </div>
          </div>
        </div>
      </div>

      {/* ═══ infrastructure strip ═══ */}
      <div className="mt-5 min-w-0 rounded-2xl border border-stone-200 bg-stone-50/80 p-4">
        <div className="mb-3.5 flex items-center gap-3">
          <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-white text-[15px] font-bold shadow-sm">
            5
          </span>
          <div className="min-w-0">
            <h3 className="text-[14px] font-bold uppercase tracking-[0.05em] text-stone-700">
              Technical Infrastructure
            </h3>
            <p className="text-[12.5px] text-stone-500">How the prototype is built and hosted</p>
          </div>
        </div>
        <div className="grid min-w-0 gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <Card icon={MonitorSmartphone} iconBg="bg-sky-100 text-sky-600" title="Frontend">
            <p>React + TypeScript dashboard with live WebSocket updates.</p>
            <p className="text-[12px] text-stone-400">Hosted on Vercel</p>
          </Card>
          <Card icon={Server} iconBg="bg-emerald-100 text-emerald-600" title="Backend">
            <p>FastAPI — simulator, both risk engines, alert logic.</p>
            <p className="text-[12px] text-stone-400">Hosted on Render</p>
          </Card>
          <Card icon={Database} iconBg="bg-emerald-100 text-emerald-600" title="Database">
            <p>PostgreSQL — patients, vitals, alerts, audit trail.</p>
            <p className="text-[12px] text-stone-400">Hosted on Supabase</p>
          </Card>
          <Card icon={Cpu} iconBg="bg-violet-100 text-violet-600" title="Research Model">
            <p>Frozen XGBoost scoring inside the backend — not a separate service.</p>
            <p className="text-[12px] text-stone-400">Versioned · Never retrained</p>
          </Card>
        </div>
      </div>

      {/* responsibility note */}
      <div className="mt-4 flex items-start gap-2.5 rounded-xl border border-stone-200 bg-white p-4">
        <ShieldCheck size={20} className="mt-0.5 shrink-0 text-stone-400" />
        <p className="text-[13.5px] leading-relaxed text-stone-500">
          <strong className="font-semibold text-stone-700">Research prototype.</strong> Every patient,
          vital sign, and alert is synthetic. The two risk systems are independent — the research
          model&apos;s probability never sets operational alert severity. Planned hospital
          connections are not active. Not a medical device; not for clinical use.
        </p>
      </div>
    </div>
  );
}
