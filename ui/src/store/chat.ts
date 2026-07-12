import { create } from "zustand";
import type { ToolInvocationWire } from "@/lib/api";
import { randomId } from "@/lib/format";

export type ToolStatus = "running" | "ok" | "error";

export type ToolInvocation = ToolInvocationWire;

export type ChatTurn = {
  id: string;
  role: "user" | "assistant";
  content: string;
  toolInvocations: ToolInvocation[];
  createdAt: number;
  inFlight?: boolean;
};

type ChatState = {
  sessionId: string | null;
  turns: ChatTurn[];
  streaming: boolean;
  abortController: AbortController | null;

  // session lifecycle
  setSession(id: string | null): void;
  hydrate(turns: ChatTurn[], sessionId: string | null): void;
  reset(): void;

  // turn lifecycle
  appendUserTurn(content: string): ChatTurn;
  beginAssistantTurn(messageId?: string): ChatTurn;
  appendAssistantText(turnId: string, delta: string): void;
  startTool(turnId: string, inv: ToolInvocation): void;
  finishTool(
    turnId: string,
    update: {
      id: string;
      outputText?: string;
      imageB64?: string;
      htmlB64?: string;
      files?: { label: string; url: string; filename: string; size?: number }[];
      error?: string;
    },
  ): void;
  endAssistantTurn(turnId: string): void;

  // network
  setStreaming(s: boolean, controller?: AbortController | null): void;
  abort(): void;
};

export const useChatStore = create<ChatState>((set, get) => ({
  sessionId: null,
  turns: [],
  streaming: false,
  abortController: null,

  setSession(id) {
    set({ sessionId: id });
  },

  hydrate(turns, sessionId) {
    set({ turns, sessionId, streaming: false });
  },

  reset() {
    get().abort();
    set({ sessionId: null, turns: [], streaming: false, abortController: null });
  },

  appendUserTurn(content) {
    const turn: ChatTurn = {
      id: randomId(),
      role: "user",
      content,
      toolInvocations: [],
      createdAt: Date.now() / 1000,
    };
    set((s) => ({ turns: [...s.turns, turn] }));
    return turn;
  },

  beginAssistantTurn(messageId) {
    const turn: ChatTurn = {
      id: messageId ?? randomId(),
      role: "assistant",
      content: "",
      toolInvocations: [],
      createdAt: Date.now() / 1000,
      inFlight: true,
    };
    set((s) => ({ turns: [...s.turns, turn] }));
    return turn;
  },

  appendAssistantText(turnId, delta) {
    set((s) => ({
      turns: s.turns.map((t) =>
        t.id === turnId ? { ...t, content: t.content + delta } : t,
      ),
    }));
  },

  startTool(turnId, inv) {
    set((s) => ({
      turns: s.turns.map((t) =>
        t.id === turnId
          ? { ...t, toolInvocations: [...t.toolInvocations, { ...inv, status: "running" }] }
          : t,
      ),
    }));
  },

  finishTool(turnId, update) {
    set((s) => ({
      turns: s.turns.map((t) => {
        if (t.id !== turnId) return t;
        return {
          ...t,
          toolInvocations: t.toolInvocations.map((ti) =>
            ti.id === update.id
              ? {
                  ...ti,
                  status: update.error ? "error" : "ok",
                  outputText: update.outputText ?? ti.outputText,
                  imageB64: update.imageB64 ?? ti.imageB64,
                  htmlB64: update.htmlB64 ?? ti.htmlB64,
                  files: update.files ?? ti.files,
                  error: update.error ?? ti.error,
                }
              : ti,
          ),
        };
      }),
    }));
  },

  endAssistantTurn(turnId) {
    set((s) => ({
      turns: s.turns.map((t) => (t.id === turnId ? { ...t, inFlight: false } : t)),
      streaming: false,
      abortController: null,
    }));
  },

  setStreaming(streaming, controller = null) {
    set({ streaming, abortController: controller });
  },

  abort() {
    const c = get().abortController;
    if (c) c.abort();
    set({ streaming: false, abortController: null });
  },
}));
