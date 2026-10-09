/**
 * System architecture diagram for the Integration page.
 *
 * Lightweight inline SVG (no dependencies): four logical layers showing
 * how the research prototype works today, with planned hospital
 * integration clearly marked PLANNED / NOT CONNECTED in dashed boxes.
 *
 * Scientific honesty rules baked into the visual:
 * - DEMO-RISK-v1 is labelled the primary decision engine; V1 runs in parallel.
 * - The Virtual Hospital Simulator is shown as the live source — nothing
 *   implies real hospital data is connected.
 */
const GREEN = "#0d7038";
const TEAL = "#178a46";
const INK = "#1d2b21";
const MUTED = "#5c7466";
const FAINT = "#82968a";
const LINE = "#d6e8d9";
const PANEL = "#ffffff";
const PANEL_SOFT = "#f3faf4";
const AMBER = "#b45309";

interface Box {
  x: number;
  y: number;
  w: number;
  h: number;
  title: string;
  sub?: string;
  tag?: string;
  tagColor?: string;
  planned?: boolean;
}

function Node({ b }: { b: Box }) {
  const tagFill =
    b.tagColor === "green"
      ? "rgba(13,112,56,0.10)"
      : b.tagColor === "amber"
        ? "rgba(180,83,9,0.10)"
        : "rgba(23,138,70,0.10)";
  const tagText =
    b.tagColor === "green" ? GREEN : b.tagColor === "amber" ? AMBER : TEAL;
  return (
    <g>
      <rect
        x={b.x}
        y={b.y}
        width={b.w}
        height={b.h}
        rx={10}
        fill={b.planned ? "#ffffff" : PANEL}
        stroke={b.planned ? FAINT : LINE}
        strokeWidth={b.planned ? 1.5 : 1.25}
        strokeDasharray={b.planned ? "7 5" : undefined}
        opacity={b.planned ? 0.92 : 1}
      />
      {b.planned && (
        <rect
          x={b.x}
          y={b.y}
          width={b.w}
          height={b.h}
          rx={10}
          fill="none"
          stroke={FAINT}
          strokeWidth={1}
          strokeDasharray="7 5"
          opacity={0.35}
        />
      )}
      <text
        x={b.x + 12}
        y={b.y + 22}
        fontSize={12.5}
        fontWeight={650}
        fill={b.planned ? MUTED : INK}
        fontFamily="Inter, system-ui, sans-serif"
      >
        {b.title}
      </text>
      {b.sub && (
        <text
          x={b.x + 12}
          y={b.y + 40}
          fontSize={10.5}
          fill={MUTED}
          fontFamily="Inter, system-ui, sans-serif"
        >
          {b.sub}
        </text>
      )}
      {b.tag && (
        <g>
          <rect
            x={b.x + 12}
            y={b.y + b.h - 26}
            width={b.tag.length * 6.4 + 16}
            height={18}
            rx={5}
            fill={tagFill}
          />
          <text
            x={b.x + 20}
            y={b.y + b.h - 13}
            fontSize={9.5}
            fontWeight={700}
            letterSpacing={0.6}
            fill={tagText}
            fontFamily="Inter, system-ui, sans-serif"
          >
            {b.tag}
          </text>
        </g>
      )}
    </g>
  );
}

function Arrow({ x1, y1, x2, y2, dashed }: { x1: number; y1: number; x2: number; y2: number; dashed?: boolean }) {
  const vertical = x1 === x2;
  const color = dashed ? FAINT : "#a8cbae";
  if (vertical) {
    return (
      <g>
        <line x1={x1} y1={y1} x2={x2} y2={y2 - 7} stroke={color} strokeWidth={1.6} strokeDasharray={dashed ? "5 4" : undefined} />
        <polygon points={`${x2 - 4.5},${y2 - 8} ${x2},${y2} ${x2 + 4.5},${y2 - 8}`} fill={color} />
      </g>
    );
  }
  return (
    <g>
      <line
        x1={x1}
        y1={y1}
        x2={x2 - 7}
        y2={y2}
        stroke={color}
        strokeWidth={1.6}
        strokeDasharray={dashed ? "5 4" : undefined}
      />
      <polygon
        points={`${x2 - 8},${y2 - 4.5} ${x2},${y2} ${x2 - 8},${y2 + 4.5}`}
        fill={color}
      />
    </g>
  );
}

function LayerLabel({ x, y, title, sub }: { x: number; y: number; title: string; sub: string }) {
  return (
    <g>
      <text x={x} y={y} fontSize={11} fontWeight={750} letterSpacing={1.4} fill={GREEN} fontFamily="Inter, system-ui, sans-serif">
        {title}
      </text>
      <text x={x} y={y + 15} fontSize={10} fill={FAINT} fontFamily="Inter, system-ui, sans-serif">
        {sub}
      </text>
    </g>
  );
}

export function ArchitectureDiagram() {
  // Four layers, left → right. Column geometry:
  const C1 = 16, C2 = 264, C3 = 512, C4 = 760, W = 220;
  return (
    <svg
      viewBox="0 0 996 660"
      className="h-auto w-full min-w-[720px]"
      role="img"
      aria-labelledby="arch-title arch-desc"
    >
      <title id="arch-title">SEPSIS SENTINEL system architecture</title>
      <desc id="arch-desc">
        Layered diagram: simulated data sources feed a clinical data pipeline,
        which feeds two parallel risk engines (DEMO-RISK-v1 as the primary
        decision engine and SEPSIS-SENTINEL-V1 as parallel research scoring),
        then risk classification, alerting, and the clinical applications.
        Planned hospital integration (EHR, HL7, FHIR) is marked as not connected.
        An audit trail spans all layers.
      </desc>

      {/* layer headers */}
      <LayerLabel x={C1} y={30} title="DATA SOURCES" sub="where observations originate" />
      <LayerLabel x={C2} y={30} title="CLINICAL PIPELINE" sub="ingest · validate · normalise" />
      <LayerLabel x={C3} y={30} title="RISK INTELLIGENCE" sub="parallel scoring engines" />
      <LayerLabel x={C4} y={30} title="ACTION & CARE TEAM" sub="alerts · applications" />

      {/* ── Column 1: sources ─────────────────────────────── */}
      <Node b={{ x: C1, y: 56, w: W, h: 86, title: "Virtual Hospital Simulator", sub: "24 beds · monitors + lab", tag: "SIMULATED · ACTIVE", tagColor: "teal" }} />
      <text x={C1 + 12} y={168} fontSize={10} fill={FAINT} fontFamily="Inter, system-ui, sans-serif">
        emits the observation contract:
      </text>
      <text x={C1 + 12} y={182} fontSize={10} fill={FAINT} fontFamily="Inter, system-ui, sans-serif">
        patient · time · source · value · unit
      </text>

      {/* planned hospital sources */}
      <rect x={C1 - 8} y={204} width={W + 16} height={196} rx={12} fill="none" stroke={FAINT} strokeWidth={1.2} strokeDasharray="7 5" />
      <text x={C1 + 4} y={226} fontSize={10} fontWeight={700} letterSpacing={1} fill={FAINT} fontFamily="Inter, system-ui, sans-serif">
        PLANNED — NOT CONNECTED
      </text>
      <Node b={{ x: C1, y: 238, w: W, h: 72, title: "Hospital EHR / HIS", sub: "admissions · context", tag: "PLANNED", planned: true }} />
      <Node b={{ x: C1, y: 318, w: W, h: 72, title: "HL7 v2 · FHIR R4", sub: "interface engine feed", tag: "PLANNED", planned: true }} />

      {/* ── Column 2: pipeline ────────────────────────────── */}
      <Node b={{ x: C2, y: 56, w: W, h: 72, title: "Observation Ingestion", sub: "HL7/FHIR-shaped contract", tag: "LIVE", tagColor: "green" }} />
      <Node b={{ x: C2, y: 136, w: W, h: 72, title: "Data Quality Validation", sub: "range · plausibility checks", tag: "LIVE", tagColor: "green" }} />
      <Node b={{ x: C2, y: 216, w: W, h: 72, title: "Clinical Normalisation", sub: "units · coding · alignment", tag: "LIVE", tagColor: "green" }} />
      <Node b={{ x: C2, y: 296, w: W, h: 86, title: "Temporal Feature Engineering", sub: "172 features · trends · deltas", tag: "LIVE", tagColor: "green" }} />

      {/* ── Column 3: intelligence ────────────────────────── */}
      <Node b={{ x: C3, y: 56, w: W, h: 92, title: "DEMO-RISK-v1", sub: "primary decision engine", tag: "PRIMARY · LIVE", tagColor: "green" }} />
      <Node b={{ x: C3, y: 156, w: W, h: 92, title: "SEPSIS-SENTINEL-V1", sub: "XGBoost · parallel research", tag: "RESEARCH · PARALLEL", tagColor: "teal" }} />
      <Node b={{ x: C3, y: 264, w: W, h: 92, title: "Risk Classification", sub: "+ persistence policy", tag: "2 CONSECUTIVE HOURS", tagColor: "amber" }} />
      <text x={C3 + 12} y={382} fontSize={10} fill={FAINT} fontFamily="Inter, system-ui, sans-serif">
        V1 runs alongside — it never
      </text>
      <text x={C3 + 12} y={396} fontSize={10} fill={FAINT} fontFamily="Inter, system-ui, sans-serif">
        overrides the primary engine.
      </text>

      {/* ── Column 4: action ──────────────────────────────── */}
      <Node b={{ x: C4, y: 56, w: W, h: 72, title: "Alert Generation", sub: "dedup + cooldown", tag: "LIVE", tagColor: "green" }} />
      <Node b={{ x: C4, y: 136, w: W, h: 72, title: "Escalation Routes", sub: "simulated care team", tag: "SIMULATED", tagColor: "teal" }} />
      <Node b={{ x: C4, y: 216, w: W, h: 62, title: "Command Center", sub: "live operations board" }} />
      <Node b={{ x: C4, y: 286, w: W, h: 62, title: "Clinical Assistant", sub: "conversational queries" }} />
      <Node b={{ x: C4, y: 356, w: W, h: 62, title: "Analytics · Research", sub: "trends · evaluation" }} />

      {/* ── connectors: live path ─────────────────────────── */}
      <Arrow x1={C1 + W} y1={99} x2={C2} y2={92} />
      <Arrow x1={C2 + W} y1={339} x2={C3} y2={102} />
      <Arrow x1={C2 + W} y1={339} x2={C3} y2={202} />
      {/* parallel engines merge into classification via a right-side bus */}
      <line x1={C3 + W} y1={102} x2={C3 + W + 8} y2={102} stroke="#a8cbae" strokeWidth={1.6} />
      <line x1={C3 + W} y1={202} x2={C3 + W + 8} y2={202} stroke="#a8cbae" strokeWidth={1.6} />
      <line x1={C3 + W + 8} y1={102} x2={C3 + W + 8} y2={300} stroke="#a8cbae" strokeWidth={1.6} />
      <line x1={C3 + W + 8} y1={300} x2={C3 + W} y2={300} stroke="#a8cbae" strokeWidth={1.6} />
      <polygon points={`${C3 + W},${295.5} ${C3 + W - 8},${300} ${C3 + W},${304.5}`} fill="#a8cbae" />
      {/* classification → alert generation via elbow */}
      <polyline
        points={`${C3 + W},330 ${C3 + W + 22},330 ${C3 + W + 22},92 ${C4 - 7},92`}
        fill="none"
        stroke="#a8cbae"
        strokeWidth={1.6}
      />
      <polygon points={`${C4 - 8},${87.5} ${C4},${92} ${C4 - 8},${96.5}`} fill="#a8cbae" />
      {/* column 4 vertical flow */}
      <Arrow x1={C4 + W / 2} y1={128} x2={C4 + W / 2} y2={136} />
      <Arrow x1={C4 + W / 2} y1={208} x2={C4 + W / 2} y2={216} />
      <Arrow x1={C4 + W / 2} y1={278} x2={C4 + W / 2} y2={286} />
      <Arrow x1={C4 + W / 2} y1={348} x2={C4 + W / 2} y2={356} />
      {/* planned connectors */}
      <Arrow x1={C1 + W} y1={274} x2={C2} y2={92} dashed />
      <Arrow x1={C1 + W} y1={354} x2={C2} y2={92} dashed />

      {/* ── audit spine ───────────────────────────────────── */}
      <rect x={16} y={440} width={964} height={88} rx={12} fill={PANEL_SOFT} stroke={LINE} strokeWidth={1.25} />
      <text x={32} y={468} fontSize={12.5} fontWeight={650} fill={INK} fontFamily="Inter, system-ui, sans-serif">
        Audit Trail + Immutable Storage
      </text>
      <text x={32} y={488} fontSize={11} fill={MUTED} fontFamily="Inter, system-ui, sans-serif">
        Every observation, risk score, alert decision and acknowledgement is written to the audit log —
      </text>
      <text x={32} y={504} fontSize={11} fill={MUTED} fontFamily="Inter, system-ui, sans-serif">
        the same trail a hospital pilot would review. No real patient data is stored.
      </text>
      <g>
        <rect x={832} y={462} width={132} height={44} rx={8} fill={PANEL} stroke={LINE} strokeWidth={1.25} />
        <text x={898} y={480} fontSize={11} fontWeight={650} fill={INK} textAnchor="middle" fontFamily="Inter, system-ui, sans-serif">PostgreSQL</text>
        <text x={898} y={496} fontSize={10} fill={MUTED} textAnchor="middle" fontFamily="Inter, system-ui, sans-serif">SQLite (event-local)</text>
      </g>
      {/* audit taps */}
      {[126, 374, 622, 870].map((x) => (
        <line key={x} x1={x} y1={418} x2={x} y2={440} stroke="#a8cbae" strokeWidth={1.4} strokeDasharray="4 3" />
      ))}

      {/* ── future integration strip ──────────────────────── */}
      <rect x={16} y={544} width={964} height={100} rx={12} fill="none" stroke={FAINT} strokeWidth={1.2} strokeDasharray="7 5" />
      <text x={32} y={568} fontSize={10.5} fontWeight={700} letterSpacing={1} fill={FAINT} fontFamily="Inter, system-ui, sans-serif">
        FUTURE HOSPITAL INTEGRATION — PLANNED, NOT CONNECTED
      </text>
      <text x={32} y={588} fontSize={11} fill={MUTED} fontFamily="Inter, system-ui, sans-serif">
        Identity &amp; access management
      </text>
      <text x={32} y={604} fontSize={11} fill={MUTED} fontFamily="Inter, system-ui, sans-serif">
        Clinical integration validation
      </text>
      <text x={360} y={588} fontSize={11} fill={MUTED} fontFamily="Inter, system-ui, sans-serif">
        Data-governance review
      </text>
      <text x={360} y={604} fontSize={11} fill={MUTED} fontFamily="Inter, system-ui, sans-serif">
        Prospective silent-mode evaluation
      </text>
      <text x={688} y={588} fontSize={11} fill={MUTED} fontFamily="Inter, system-ui, sans-serif">
        Attach at the pipeline boundary —
      </text>
      <text x={688} y={604} fontSize={11} fill={MUTED} fontFamily="Inter, system-ui, sans-serif">
        the decision-support boundary does not move.
      </text>
    </svg>
  );
}
