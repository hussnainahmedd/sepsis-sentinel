import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ArrowUpRight, MessagesSquare, Send, Stethoscope, Trash2 } from "lucide-react";
import { useClinicalStore } from "../stores/clinicalStore";
import { useAssistantStore } from "../stores/assistantStore";
import {
  answerClinicalQuestion, type AssistantReply,
} from "../services/assistant";
import { selectShowcasePatient, isDeteriorating } from "../utils/demoPatient";
import type { Patient } from "../types/contracts";
import { RiskBadge } from "../components/ui";
import { cn } from "../utils/cn";

/**
 * Suggestion chips. The patient-specific chip is built from the live board:
 * it names the current highest-risk patient, and says "deteriorating" only
 * when that patient's own trend data supports it.
 */
function buildSuggestions(patients: Patient[]): string[] {
  const base = ["Who is critical right now?"];
  const top = selectShowcasePatient(patients);
  if (top) {
    base.push(top.bed);
    base.push(
      isDeteriorating(top)
        ? `Why is ${top.display_id} deteriorating?`
        : `Why is ${top.display_id} high risk?`,
    );
  }
  base.push("ICU round", "Any new alerts?", "Ward round");
  return base;
}

export default function Assistant() {
  const navigate = useNavigate();
  const patients = useClinicalStore((s) => s.patients);
  const alerts = useClinicalStore((s) => s.alerts);
  const sim = useClinicalStore((s) => s.sim);

  // Conversation lives in the assistant store (session-persisted), so it
  // survives navigation between pages — unmounting this component never
  // clears it. Each NEW question still reads the live board fresh.
  const messages = useAssistantStore((s) => s.messages);
  const addMessage = useAssistantStore((s) => s.addMessage);
  const clearMessages = useAssistantStore((s) => s.clearMessages);
  const [draft, setDraft] = useState("");
  const [confirmClear, setConfirmClear] = useState(false);
  const scrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: "smooth" });
  }, [messages]);

  const ask = (raw: string) => {
    const text = raw.trim();
    if (!text) return;
    const reply: AssistantReply = answerClinicalQuestion(text, {
      patients: Object.values(patients),
      alerts,
      simTime: sim?.sim_time ?? null,
    });
    addMessage({ role: "user", text });
    addMessage({ role: "assistant", text: reply.text, patientId: reply.patientId });
    setDraft("");
  };

  const list = Object.values(patients);
  const counts = {
    CRITICAL: list.filter((p) => p.risk_level === "CRITICAL").length,
    HIGH: list.filter((p) => p.risk_level === "HIGH").length,
  };
  const topRisk = [...list].sort((a, b) => b.risk - a.risk).slice(0, 4);

  return (
    <div className="space-y-4">
      {/* header */}
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="font-display text-[22px] font-bold text-fog-100">
            Clinical Assistant
          </h1>
          <p className="mt-0.5 text-[13px] text-fog-400">
            One conversation over the whole board — ask by bed, patient ID or unit.
          </p>
        </div>
        <div className="rounded-lg border border-line bg-ink-900 px-3 py-2 text-right">
          <p className="text-[10.5px] font-semibold uppercase tracking-[0.1em] text-fog-500">
            Model slot
          </p>
          <p className="text-[12px] font-medium text-fog-300">
            Live board + DEMO-RISK-v1 · <span className="text-moderate">SEPSIS-SENTINEL-V1 integrated, parallel mode (not primary yet)</span>
          </p>
        </div>
      </div>

      <div className="grid gap-4 xl:grid-cols-[1fr_300px]">
        {/* chat column */}
        <section className="panel flex min-h-[560px] flex-col overflow-hidden">
          <div className="flex items-center justify-between border-b border-line px-5 py-2.5">
            <p className="text-[11px] font-semibold uppercase tracking-[0.08em] text-fog-500">
              Conversation
            </p>
            <button
              onClick={() => setConfirmClear(true)}
              disabled={messages.length <= 1}
              className="inline-flex items-center gap-1.5 rounded-md px-2 py-1 text-[12px] font-medium text-fog-500 transition-colors hover:bg-ink-800 hover:text-critical disabled:cursor-not-allowed disabled:opacity-40"
              title="Clear conversation history"
              aria-label="Clear conversation history"
            >
              <Trash2 size={13} /> Clear chat
            </button>
          </div>
          <div ref={scrollRef} className="flex-1 space-y-4 overflow-y-auto px-5 py-5">
            {messages.map((m, i) => (
              <div
                key={i}
                className={cn("flex gap-3", m.role === "user" && "flex-row-reverse")}
              >
                <div
                  className={cn(
                    "flex h-8 w-8 shrink-0 items-center justify-center rounded-full",
                    m.role === "assistant"
                      ? "bg-clinical-600 text-white"
                      : "bg-ink-750 text-fog-400",
                  )}
                >
                  {m.role === "assistant" ? <Stethoscope size={15} /> : <MessagesSquare size={15} />}
                </div>
                <div
                  className={cn(
                    "max-w-[85%] rounded-xl px-4 py-3 text-[13.5px] leading-relaxed",
                    m.role === "assistant"
                      ? "bg-ink-800 text-fog-100"
                      : "bg-clinical-600 text-white",
                  )}
                >
                  <p className="whitespace-pre-wrap">{m.text}</p>
                  {m.patientId && (
                    <button
                      onClick={() => navigate(`/patients/${m.patientId}`)}
                      className="mt-2 inline-flex items-center gap-1 rounded-md border border-line bg-ink-900 px-2.5 py-1 text-[12px] font-medium text-clinical-600 hover:border-line-strong"
                    >
                      Open {m.patientId} <ArrowUpRight size={13} />
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>

          {/* suggestions + composer */}
          <div className="border-t border-line px-5 py-3">
            <div className="mb-3 flex flex-wrap gap-1.5">
              {buildSuggestions(Object.values(patients)).map((s) => (
                <button
                  key={s}
                  onClick={() => ask(s)}
                  className="rounded-full border border-line bg-ink-900 px-3 py-1 text-[12px] font-medium text-fog-300 transition-colors hover:border-clinical-500 hover:text-clinical-600"
                >
                  {s}
                </button>
              ))}
            </div>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                ask(draft);
              }}
              className="flex gap-2"
            >
              <input
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                placeholder="Ask about a bed, a patient, a unit… e.g. “How is ICU-07?”"
                aria-label="Ask the clinical assistant"
                className="flex-1 rounded-lg border border-line bg-ink-900 px-3.5 py-2.5 text-[13.5px] text-fog-100 placeholder:text-fog-500 focus:border-clinical-500 focus:outline-none"
              />
              <button
                type="submit"
                disabled={!draft.trim()}
                className="inline-flex items-center gap-2 rounded-lg bg-clinical-600 px-4 py-2.5 text-[13px] font-medium text-white transition-colors hover:bg-clinical-500 disabled:opacity-50"
              >
                <Send size={15} /> Ask
              </button>
            </form>
            <p className="mt-2 text-[11px] leading-relaxed text-fog-500">
              Simulated data only. Answers are generated from the current board state and the
              DEMO-RISK-v1 engine — decision support for a research prototype, not a diagnosis.
            </p>
          </div>
        </section>

        {/* live context rail */}
        <aside className="space-y-4">
          <div className="panel px-4 py-4">
            <p className="text-[11px] font-semibold uppercase tracking-[0.08em] text-fog-500">
              Live context
            </p>
            <div className="mt-3 grid grid-cols-3 gap-2 text-center">
              <div className="rounded-lg bg-ink-800 px-2 py-2.5">
                <p className="tnum font-display text-[18px] font-bold text-fog-100">{list.length}</p>
                <p className="text-[10px] font-medium uppercase tracking-wide text-fog-500">Monitored</p>
              </div>
              <div className="rounded-lg bg-ink-800 px-2 py-2.5">
                <p className="tnum font-display text-[18px] font-bold text-critical">{counts.CRITICAL}</p>
                <p className="text-[10px] font-medium uppercase tracking-wide text-fog-500">Critical</p>
              </div>
              <div className="rounded-lg bg-ink-800 px-2 py-2.5">
                <p className="tnum font-display text-[18px] font-bold text-high">{counts.HIGH}</p>
                <p className="text-[10px] font-medium uppercase tracking-wide text-fog-500">High</p>
              </div>
            </div>
            <p className="mt-3 text-[12px] leading-relaxed text-fog-400">
              The assistant re-reads this board on every question, so its answers track
              deterioration as it happens — it never answers from a stale snapshot.
            </p>
          </div>

          <div className="panel px-4 py-4">
            <p className="text-[11px] font-semibold uppercase tracking-[0.08em] text-fog-500">
              Highest risk now
            </p>
            <div className="mt-2 divide-y divide-line/70">
              {topRisk.map((p) => (
                <button
                  key={p.display_id}
                  onClick={() => ask(p.display_id)}
                  className="flex w-full items-center gap-2 py-2 text-left"
                >
                  <span className="text-[12.5px] font-semibold text-fog-100">{p.bed}</span>
                  <span className="text-[11.5px] text-fog-500">{p.display_id}</span>
                  <span className="ml-auto flex items-center gap-2">
                    <span className="tnum text-[13px] font-bold text-fog-100">{Math.round(p.risk)}%</span>
                    <RiskBadge level={p.risk_level} />
                  </span>
                </button>
              ))}
            </div>
            <p className="mt-1 text-[11px] text-fog-500">Tap a patient to brief the assistant on them.</p>
          </div>

          <div className="panel px-4 py-4">
            <p className="text-[11px] font-semibold uppercase tracking-[0.08em] text-fog-500">
              The trained model is integrated
            </p>
            <p className="mt-2 text-[12px] leading-relaxed text-fog-400">
              SEPSIS-SENTINEL-V1 (XGBoost, trained on the PhysioNet Challenge 2019
              dataset) is integrated and can score hourly in parallel mode. Production
              default remains DEMO-RISK-v1 — V1 cutover has not occurred. Until then,
              answers come from the live board and DEMO-RISK-v1, and this panel will
              keep saying so. Research Prototype — Not for Clinical Use.
            </p>
          </div>
        </aside>
      </div>

      {/* clear-chat confirmation */}
      {confirmClear && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-ink-950/60 p-4"
          role="dialog"
          aria-modal="true"
          aria-labelledby="clear-chat-title"
          onClick={() => setConfirmClear(false)}
        >
          <div
            className="panel w-full max-w-sm p-5"
            onClick={(e) => e.stopPropagation()}
          >
            <h2 id="clear-chat-title" className="font-display text-[15px] font-semibold text-fog-100">
              Clear conversation?
            </h2>
            <p className="mt-2 text-[13px] leading-relaxed text-fog-400">
              This removes the current chat history from this session. Clinical
              records, patients, alerts and audit logs are not affected.
            </p>
            <div className="mt-4 flex justify-end gap-2">
              <button
                onClick={() => setConfirmClear(false)}
                className="rounded-lg border border-line px-4 py-2 text-[13px] font-medium text-fog-300 hover:bg-ink-800"
              >
                Cancel
              </button>
              <button
                onClick={() => {
                  clearMessages();
                  setConfirmClear(false);
                }}
                className="rounded-lg bg-critical px-4 py-2 text-[13px] font-medium text-white hover:bg-critical-deep"
              >
                Clear chat
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
