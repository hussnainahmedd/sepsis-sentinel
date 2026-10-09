import { create } from "zustand";

export interface ChatMessage {
  role: "user" | "assistant";
  text: string;
  patientId?: string;
}

export const ASSISTANT_INTRO =
  "I read the live board on every question — every bed, unit and alert. " +
  "Ask me about a patient by bed (ICU-07), by ID (P-1047), or ask for a unit round, " +
  "the critical list, or the latest alerts. Every number I give you comes from the " +
  "current patient state, not from memory of an old reading.";

const STORAGE_KEY = "sepsis.assistant.chat.v1";
const MAX_MESSAGES = 100;

/** Session-scoped persistence: survives navigation and reloads within the
 *  tab session, cleared when the tab closes. Only chat text + patient IDs
 *  (already visible in the UI) — never tokens or credentials. */
function loadMessages(): ChatMessage[] {
  try {
    const raw = sessionStorage.getItem(STORAGE_KEY);
    if (!raw) return [{ role: "assistant", text: ASSISTANT_INTRO }];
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
  return [{ role: "assistant", text: ASSISTANT_INTRO }];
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
    const next: ChatMessage[] = [{ role: "assistant", text: ASSISTANT_INTRO }];
    saveMessages(next);
    set({ messages: next });
  },
}));
