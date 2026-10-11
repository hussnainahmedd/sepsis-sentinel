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
   Premium system architecture diagram — SEPSIS SENTINEL

   Visual language: four color-coded pipeline sections (blue → mint →
   violet → amber) plus an infrastructure strip, matching the approved
   infographic reference.

   Understandability first: plain-language headings, one-sentence
   explanations, technical terms as secondary detail.

   Technical accuracy corrections vs the reference image:
   - HL7/FHIR is PLANNED, not in live ingestion
   - No "combined risk view" — the two models stay visually separate
   - No feedback loop implying retraining (model is frozen)
   - XGBoost shown as a backend research component, not a downstream service
   - DEMO-RISK-v1 is threshold-based operational scoring (not "ML hybrid")
   ═══════════════════════════════════════════════════════════════ */

type BadgeTone = "live" | "simulated" | "research" | "planned" | "frozen";

function Badge({ tone, children }: { tone: BadgeTone; children: React.ReactNode }) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-[10px] font-bold tracking-[0.08em]",
        tone === "live" && "bg-emerald-100 text-emerald-700",
        tone === "simulated" && "bg-sky-100 text-sky-700",
        tone === "research" && "bg-violet-100 text-violet-700",
        tone === "planned" && "bg-stone-200 text-stone-500",
        tone === "frozen" && "bg-violet-100 text-violet-700",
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
        "rounded-xl border bg-white p-3.5 shadow-[0_1px_3px_rgba(0,0,0,0.06)]",
        dashed ? "border-dashed border-stone-300" : "border-stone-200/80",
      )}
    >
      <div className="flex items-center gap-2.5">
        <span className={cn("flex h-9 w-9 shrink-0 items-center justify-center rounded-lg", iconBg)}>
          <Icon size={18} strokeWidth={1.8} />
        </span>
        <h4 className="text-[13.5px] font-bold text-stone-800">{title}</h4>
      </div>
      <div className="mt-2 space-y-1 text-[12px] leading-relaxed text-stone-500">{children}</div>
      {badge && <div className="mt-2.5">{badge}</div>}
    </div>
  );
}

function Section({
  number,
  color,
  title,
  subtitle,
  children,
  className,
}: {
  number: string;
  color: string;
  title: string;
  subtitle: string;
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <div className={cn("rounded-2xl border p-4", color, className)}>
      <div className="mb-3 flex items-center gap-2.5">
        <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-white text-[13px] font-bold shadow-sm">
          {number}
        </span>
        <div>
          <h3 className="text-[13px] font-bold uppercase tracking-[0.06em] text-stone-700">{title}</h3>
          <p className="text-[11.5px] text-stone-500">{subtitle}</p>
        </div>
      </div>
      <div className="space-y-3">{children}</div>
    </div>
  );
}

function FlowArrow({ label, dashed }: { label?: string; dashed?: boolean }) {
  return (
    <div className="flex items-center justify-center px-1 py-1 lg:py-0">
      <div className="flex flex-col items-center gap-1 lg:flex-row lg:gap-2">
        {label && (
          <span className="whitespace-nowrap text-[10px] font-semibold uppercase tracking-[0.08em] text-stone-400">
            {label}
          </span>
        )}
        <ArrowRight
          size={20}
          className={cn("rotate-90 lg:rotate-0", dashed ? "text-stone-300" : "text-stone-400")}
          strokeDasharray={dashed ? "4 3" : undefined}
        />
      </div>
    </div>
  );
}

export function ArchitectureDiagram() {
  return (
    <div className="select-text">
      {/* legend */}
      <div className="mb-4 flex flex-wrap items-center gap-x-5 gap-y-2 text-[11.5px] text-stone-500">
        <span className="flex items-center gap-1.5">
          <ArrowRight size={14} className="text-stone-500" /> Live data flow
        </span>
        <span className="flex items-center gap-1.5">
          <ArrowRight size={14} className="text-stone-300" strokeDasharray="4 3" /> Planned / future
        </span>
        <Badge tone="live">LIVE</Badge>
        <Badge tone="simulated">SIMULATED</Badge>
        <Badge tone="research">RESEARCH</Badge>
        <Badge tone="planned">PLANNED</Badge>
      </div>

      {/* ═══ 4-section pipeline ═══ */}
      <div className="grid gap-2 lg:grid-cols-[1fr_auto_1fr_auto_1fr_auto_1fr]">
        {/* ── 1 · PATIENT DATA (blue) ── */}
        <Section
          number="1"
          color="border-sky-200/70 bg-sky-50/60"
          title="Patient Data"
          subtitle="Where patient information comes from"
        >
          <Card
            icon={HeartPulse}
            iconBg="bg-sky-100 text-sky-600"
            title="Virtual Hospital"
            badge={<Badge tone="simulated">SIMULATED • ACTIVE</Badge>}
          >
            <p>A 24-bed simulated hospital generating realistic vitals and lab results.</p>
            <p className="text-stone-400">Virtual monitors · Virtual laboratory</p>
          </Card>
          <Card
            icon={Building2}
            iconBg="bg-stone-100 text-stone-400"
            title="Real Hospital Systems"
            dashed
            badge={<Badge tone="planned">PLANNED — NOT CONNECTED</Badge>}
          >
            <p>Future connection to hospital records and bedside devices.</p>
            <p className="text-stone-400">EHR · HL7 v2 · FHIR R4 · Monitors</p>
          </Card>
        </Section>

        <FlowArrow label="Patient data" />

        {/* ── 2 · DATA PROCESSING (mint) ── */}
        <Section
          number="2"
          color="border-emerald-200/70 bg-emerald-50/60"
          title="Data Processing"
          subtitle="Cleaning and preparing measurements"
        >
          <Card
            icon={Activity}
            iconBg="bg-emerald-100 text-emerald-600"
            title="Collect & Check"
            badge={<Badge tone="live">LIVE</Badge>}
          >
            <p>Ingests observations, validates ranges, handles missing data.</p>
          </Card>
          <Card
            icon={Workflow}
            iconBg="bg-emerald-100 text-emerald-600"
            title="Prepare Features"
            badge={<Badge tone="live">LIVE</Badge>}
          >
            <p>Standardises units and builds 172 time-based clinical features.</p>
            <p className="text-stone-400">Trends · Deltas · Rolling windows</p>
          </Card>
        </Section>

        <FlowArrow label="Clinical features" />

        {/* ── 3 · RISK ASSESSMENT (violet) ── */}
        <Section
          number="3"
          color="border-violet-200/70 bg-violet-50/60"
          title="Risk Assessment"
          subtitle="Two independent scoring systems"
        >
          <Card
            icon={Zap}
            iconBg="bg-violet-100 text-violet-600"
            title="DEMO-RISK-v1"
            badge={<Badge tone="live">LIVE • OPERATIONAL</Badge>}
          >
            <p>
              <strong className="font-semibold text-stone-700">Triage score (0–100).</strong>{" "}
              Threshold-based scoring that drives the live board — badges, patient order, alerts.
            </p>
          </Card>
          <div className="flex items-center gap-2 px-1" aria-hidden>
            <div className="h-px flex-1 bg-violet-200" />
            <span className="text-[10px] font-bold uppercase tracking-[0.1em] text-violet-400">
              Independent — not combined
            </span>
            <div className="h-px flex-1 bg-violet-200" />
          </div>
          <Card
            icon={Brain}
            iconBg="bg-violet-100 text-violet-600"
            title="SEPSIS-SENTINEL-V1"
            badge={
              <span className="flex flex-wrap gap-1.5">
                <Badge tone="research">RESEARCH</Badge>
                <Badge tone="frozen">FROZEN • NOT RETRAINED</Badge>
              </span>
            }
          >
            <p>
              <strong className="font-semibold text-stone-700">Research model.</strong> Frozen XGBoost
              assessed hourly; two consecutive elevated hours trigger a research alert.
            </p>
            <p className="text-stone-400">Retrospective evaluation only — not clinically validated</p>
          </Card>
        </Section>

        <FlowArrow label="Risk scores & alerts" />

        {/* ── 4 · ALERTS & CARE TEAM (amber) ── */}
        <Section
          number="4"
          color="border-amber-200/70 bg-amber-50/60"
          title="Alerts & Care Team"
          subtitle="Getting the right signal to clinicians"
        >
          <Card
            icon={Bell}
            iconBg="bg-amber-100 text-amber-600"
            title="Smart Alerts"
            badge={<Badge tone="live">LIVE</Badge>}
          >
            <p>Plain-language alerts with clear severity explanations — no cryptic codes.</p>
          </Card>
          <Card
            icon={MonitorSmartphone}
            iconBg="bg-amber-100 text-amber-600"
            title="Care Team Tools"
            badge={
              <span className="flex flex-wrap gap-1.5">
                <Badge tone="live">LIVE</Badge>
                <Badge tone="simulated">SIMULATED WORKFLOW</Badge>
              </span>
            }
          >
            <p>Command Center board, clinical assistant, analytics — escalation is simulated.</p>
          </Card>
        </Section>
      </div>

      {/* ═══ infrastructure strip ═══ */}
      <div className="mt-4 rounded-2xl border border-stone-200 bg-stone-50/80 p-4">
        <div className="mb-3 flex items-center gap-2.5">
          <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-white text-[13px] font-bold shadow-sm">
            5
          </span>
          <div>
            <h3 className="text-[13px] font-bold uppercase tracking-[0.06em] text-stone-700">
              Technical Infrastructure
            </h3>
            <p className="text-[11.5px] text-stone-500">How the prototype is built and hosted</p>
          </div>
        </div>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <Card icon={MonitorSmartphone} iconBg="bg-sky-100 text-sky-600" title="Frontend">
            <p>React + TypeScript dashboard</p>
            <p className="text-stone-400">Hosted on Vercel · WebSocket live updates</p>
          </Card>
          <Card icon={Server} iconBg="bg-emerald-100 text-emerald-600" title="Backend">
            <p>FastAPI service with the simulator, both risk engines, and alert logic</p>
            <p className="text-stone-400">Hosted on Render · REST + WebSocket</p>
          </Card>
          <Card icon={Database} iconBg="bg-emerald-100 text-emerald-600" title="Database">
            <p>PostgreSQL storing patients, vitals, alerts, and audit trail</p>
            <p className="text-stone-400">Hosted on Supabase</p>
          </Card>
          <Card icon={Cpu} iconBg="bg-violet-100 text-violet-600" title="Research Model">
            <p>Frozen XGBoost artifact scoring inside the backend — not a separate service</p>
            <p className="text-stone-400">Versioned · Never retrained by app activity</p>
          </Card>
        </div>
      </div>

      {/* responsibility note */}
      <div className="mt-4 flex items-start gap-2.5 rounded-xl border border-stone-200 bg-white p-4">
        <ShieldCheck size={18} className="mt-0.5 shrink-0 text-stone-400" />
        <p className="text-[12.5px] leading-relaxed text-stone-500">
          <strong className="font-semibold text-stone-700">Research prototype.</strong> Every patient,
          vital sign, and alert is synthetic. The two risk systems are independent — the research
          model&apos;s probability never sets operational alert severity. Planned hospital
          connections are not active. Not a medical device; not for clinical use.
        </p>
      </div>
    </div>
  );
}
