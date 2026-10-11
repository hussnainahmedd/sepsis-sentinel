import { create } from "zustand";
import type { Patient } from "../types/contracts";
import { selectShowcasePatient } from "../utils/demoPatient";
import { useClinicalStore } from "./clinicalStore";

export interface ChatMessage {
  role: "user" | "assistant";
  text: string;
  patientId?: string;
}

/**
 * Welcome message. The example bed/ID is drawn from the live board when
 * patients are loaded — never a hardcoded ID that turnover may discharge.
 * Falls back to generic phrasing when the board is empty.
 */
export function assistantIntro(patients: Patient[] = []): string {
  const example = selectShowcasePatient(patients);
  const askBy = example
    ? `Ask me about a patient by bed (${example.bed}), by ID (${example.display_id}), or ask for a unit round, `
    : `Ask me about a patient by bed or by patient ID, or ask for a unit round, `;
  return (
    "I read the live board on every question — every bed, unit and alert. " +
    askBy +
    "the critical list, or the latest alerts. Every number I give you comes from the " +
    "current patient state, not from memory of an old reading."
  );
}

/** Intro built from the current board state (empty board → generic text). */
function freshIntro(): string {
  try {
    return assistantIntro(Object.values(useClinicalStore.getState().patients));
  } catch {
    return assistantIntro([]);
  }
}

const STORAGE_KEY = "sepsis.assistant.chat.v1";
const MAX_MESSAGES = 100;

/** Session-scoped persistence: survives navigation and reloads within the
 *  tab session, cleared when the tab closes. Only chat text + patient IDs
 *  (already visible in the UI) — never tokens or credentials. */
function loadMessages(): ChatMessage[] {
  try {
    const raw = sessionStorage.getItem(STORAGE_KEY);
    if (!raw) return [{ role: "assistant", text: freshIntro() }];
    const parsed = JSON.parse(raw) as ChatMessage[];
    if (
      Array.isArray(parsed) &&
      parsed.length > 0 &&
      parsed.every(
        (m) =>
          m &&
          (m.role === "user" || m.role === "assistant") &&
          typeof m.text === "string",
      )
    ) {
      return parsed.slice(-MAX_MESSAGES);
    }
  } catch {
    /* corrupted storage → start fresh */
  }
  return [{ role: "assistant", text: freshIntro() }];
}

function saveMessages(messages: ChatMessage[]): void {
  try {
    sessionStorage.setItem(STORAGE_KEY, JSON.stringify(messages.slice(-MAX_MESSAGES)));
  } catch {
    /* storage full or unavailable → chat still works in memory */
  }
}

interface AssistantState {
  messages: ChatMessage[];
  /** Append a message (user or assistant). Never re-sends or replays. */
  addMessage: (m: ChatMessage) => void;
  /** Clear history back to the welcome state (with confirmation in UI). */
  clearMessages: () => void;
}

export const useAssistantStore = create<AssistantState>((set) => ({
  messages: loadMessages(),

  addMessage: (m) =>
    set((s) => {
      const next = [...s.messages, m].slice(-MAX_MESSAGES);
      saveMessages(next);
      return { messages: next };
    }),

  clearMessages: () => {
    const next: ChatMessage[] = [{ role: "assistant", text: freshIntro() }];
    saveMessages(next);
    set({ messages: next });
  },
}));
