import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  Flame,
  GitBranch,
  KeyRound,
  Layers,
  Loader2,
  Network,
  Plus,
  Search,
  Send,
  ShieldAlert,
  Sparkles,
  Square,
  TrendingUp,
} from "lucide-react";
import {
  api,
  type ConfigResponse,
  type SessionMessage,
  type SessionSummary,
  type Suggestion,
} from "@/lib/api";
import { askStream } from "@/lib/stream";
import { useChatStore, type ChatTurn, type ToolInvocation } from "@/store/chat";
import { ChatNavigator } from "@/components/ChatNavigator";
import { MessageCard } from "@/components/MessageCard";
import { SuggestionsPicker } from "@/components/SuggestionsPicker";
import { consumePendingPrompt } from "./TemplatesPage";
import { relativeTime } from "@/lib/format";

export function ChatPage() {
  const { sessionId: routeSessionId } = useParams();
  const navigate = useNavigate();

  const turns = useChatStore((s) => s.turns);
  const sessionId = useChatStore((s) => s.sessionId);
  const streaming = useChatStore((s) => s.streaming);
  const reset = useChatStore((s) => s.reset);
  const hydrate = useChatStore((s) => s.hydrate);
  const appendUserTurn = useChatStore((s) => s.appendUserTurn);
  const beginAssistantTurn = useChatStore((s) => s.beginAssistantTurn);
  const appendAssistantText = useChatStore((s) => s.appendAssistantText);
  const startTool = useChatStore((s) => s.startTool);
  const finishTool = useChatStore((s) => s.finishTool);
  const endAssistantTurn = useChatStore((s) => s.endAssistantTurn);
  const setStreaming = useChatStore((s) => s.setStreaming);
  const setSession = useChatStore((s) => s.setSession);
  const abort = useChatStore((s) => s.abort);

  const [input, setInput] = useState("");
  const scrollRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);

  // Pick up a prompt set by /templates → "Use" (sessionStorage handoff).
  useEffect(() => {
    const pending = consumePendingPrompt();
    if (pending) {
      setInput(pending);
      requestAnimationFrame(() => inputRef.current?.focus());
    }
  }, []);

  // Listen for in-page "fill-input" events (Edit button on user messages).
  useEffect(() => {
    const handler = (e: Event) => {
      const text = (e as CustomEvent<string>).detail;
      if (typeof text !== "string") return;
      setInput(text);
      requestAnimationFrame(() => inputRef.current?.focus());
    };
    window.addEventListener("kubecraft:fill-input", handler);
    return () => window.removeEventListener("kubecraft:fill-input", handler);
  }, []);

  // Load session on route change
  useEffect(() => {
    if (!routeSessionId) {
      reset();
      return;
    }
    if (sessionId === routeSessionId) return;
    (async () => {
      try {
        const { data } = await api.get<{ session: any; messages: SessionMessage[] }>(
          `/api/v1/sessions/${routeSessionId}`,
        );
        const restored: ChatTurn[] = data.messages.map((m) => ({
          id: m.id,
          role: m.role,
          content: m.content,
          toolInvocations: m.toolInvocations as ToolInvocation[],
          createdAt: m.createdAt,
        }));
        hydrate(restored, data.session.id);
      } catch {
        reset();
      }
    })();
  }, [routeSessionId]);

  // Auto-scroll to bottom on new turns
  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: "smooth" });
  }, [turns.length]);

  const { data: sessionsData, refetch: refetchSessions } = useQuery<{ sessions: SessionSummary[] }>({
    queryKey: ["sessions"],
    queryFn: async () => (await api.get("/api/v1/sessions?limit=30")).data,
    staleTime: 10_000,
  });

  const { data: suggestionsData } = useQuery<{ suggestions: Suggestion[] }>({
    queryKey: ["suggestions"],
    queryFn: async () => (await api.get("/api/v1/suggested-questions")).data,
    staleTime: 5 * 60_000,
  });

  const handleAsk = async (text: string) => {
    if (!text.trim() || streaming) return;
    setInput("");

    appendUserTurn(text);
    const assistantTurn = beginAssistantTurn();
    const controller = new AbortController();
    setStreaming(true, controller);

    try {
      await askStream(
        text,
        sessionId ?? undefined,
        (event, data: any) => {
          if (event === "session") {
            if (!sessionId && data.sessionId) {
              setSession(data.sessionId);
              navigate(`/chat/${data.sessionId}`, { replace: true });
            }
          } else if (event === "text") {
            appendAssistantText(assistantTurn.id, data.text || "");
          } else if (event === "tool_start") {
            startTool(assistantTurn.id, {
              id: data.id,
              name: data.name,
              arguments: data.arguments || {},
              status: "running",
            });
          } else if (event === "tool_result") {
            finishTool(assistantTurn.id, {
              id: data.id,
              outputText: data.outputText,
              imageB64: data.imageB64,
              htmlB64: data.htmlB64,
              files: data.files,
              error: data.error,
            });
          } else if (event === "error") {
            appendAssistantText(assistantTurn.id, `\n\n_⚠ ${data.message}_\n`);
          } else if (event === "done") {
            endAssistantTurn(assistantTurn.id);
          }
        },
        controller.signal,
      );
    } catch (err) {
      if ((err as Error).name !== "AbortError") {
        appendAssistantText(assistantTurn.id, `\n\n_Error: ${(err as Error).message}_\n`);
      }
      endAssistantTurn(assistantTurn.id);
    } finally {
      refetchSessions();
    }
  };

  const newChat = () => {
    abort();
    reset();
    navigate("/chat", { replace: true });
  };

  const showStarter = turns.length === 0 && !streaming;

  return (
    <div className="grid h-[calc(100vh-57px)] grid-cols-[280px_1fr]">
      {/* ── Sidebar ─────────────────────────────────────────────── */}
      <aside className="border-r border-kubecraft-slate/20 bg-white/60">
        <div className="flex flex-col gap-2 p-3">
          <button
            type="button"
            onClick={newChat}
            className="btn btn-primary w-full justify-start"
          >
            <Plus size={14} /> New chat
          </button>
        </div>
        <div className="px-3 pb-2 text-2xs font-semibold uppercase tracking-wide text-kubecraft-slate">
          Recent
        </div>
        <nav className="scrollbar-thin overflow-y-auto px-2 pb-6">
          {(sessionsData?.sessions || []).map((s) => (
            <button
              key={s.id}
              type="button"
              onClick={() => navigate(`/chat/${s.id}`)}
              className={`block w-full rounded-md px-3 py-2 text-left text-xs transition-colors ${
                routeSessionId === s.id
                  ? "bg-kubecraft-mist font-semibold text-kubecraft-ink"
                  : "text-kubecraft-steel hover:bg-kubecraft-mist/60"
              }`}
            >
              <div className="line-clamp-1">{s.title}</div>
              <div className="text-2xs text-kubecraft-slate">{relativeTime(s.updatedAt)}</div>
            </button>
          ))}
          {(!sessionsData || sessionsData.sessions.length === 0) && (
            <div className="px-3 py-6 text-center text-2xs text-kubecraft-slate">
              No previous chats yet.
            </div>
          )}
        </nav>
      </aside>

      {/* ── Conversation pane ───────────────────────────────────── */}
      <section className="relative flex min-h-0 flex-col">
        <div ref={scrollRef} className="scrollbar-thin flex-1 overflow-y-auto px-6 py-6">
          {showStarter ? (
            <StarterPanel
              suggestions={suggestionsData?.suggestions || []}
              onPick={(s) => handleAsk(s.text)}
            />
          ) : (
            <div className="mx-auto flex max-w-4xl flex-col gap-5">
              {turns.map((t) => (
                <div key={t.id} data-turn-id={t.id} className="scroll-mt-4">
                  <MessageCard turn={t} />
                </div>
              ))}
              {streaming && (
                <div className="flex items-center gap-2 text-xs text-kubecraft-slate">
                  <Loader2 size={12} className="animate-spin" />
                  Streaming…
                </div>
              )}
            </div>
          )}
        </div>
        {/* Navigator is a sibling of the scroll container so it anchors to the
            section (viewport-stable) rather than scrolling away with content. */}
        <ChatNavigator scrollContainerRef={scrollRef} turnCount={turns.length} />

        {/* Input */}
        <div className="border-t border-kubecraft-slate/20 bg-white p-4">
          <div className="mx-auto flex max-w-4xl items-end gap-2">
            <SuggestionsPicker
              disabled={streaming}
              onPick={(prompt) => {
                setInput(prompt);
                requestAnimationFrame(() => inputRef.current?.focus());
              }}
            />
            <textarea
              ref={inputRef}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  handleAsk(input);
                }
              }}
              placeholder="Ask about your cluster — or pick a Suggestion to start…"
              rows={1}
              className="min-h-[40px] flex-1 resize-none rounded-md border border-kubecraft-slate/30 px-3 py-2 text-sm focus:border-kubecraft-accent focus:outline-none"
              disabled={streaming}
            />
            {streaming ? (
              <button type="button" onClick={abort} className="btn bg-kubecraft-danger text-white hover:bg-red-700">
                <Square size={14} /> Stop
              </button>
            ) : (
              <button
                type="button"
                onClick={() => handleAsk(input)}
                disabled={!input.trim()}
                className="btn btn-primary"
              >
                <Send size={14} /> Send
              </button>
            )}
          </div>
        </div>
      </section>
    </div>
  );
}

function iconForName(name: string): React.ReactNode {
  const props = { size: 16 };
  switch (name) {
    case "Search":      return <Search {...props} />;
    case "Layers":      return <Layers {...props} />;
    case "KeyRound":    return <KeyRound {...props} />;
    case "TrendingUp":  return <TrendingUp {...props} />;
    case "Flame":       return <Flame {...props} />;
    case "ShieldAlert": return <ShieldAlert {...props} />;
    case "Network":     return <Network {...props} />;
    case "GitBranch":   return <GitBranch {...props} />;
    default:            return <Sparkles {...props} />;
  }
}

function StarterPanel({
  suggestions,
  onPick,
}: {
  suggestions: Suggestion[];
  onPick: (s: Suggestion) => void;
}) {
  const list = useMemo(() => suggestions.slice(0, 8), [suggestions]);
  // Reuses the cached "config" query already fetched by Header — no double request.
  const { data: cfg } = useQuery<ConfigResponse>({
    queryKey: ["config"],
    queryFn: async () => (await api.get<ConfigResponse>("/api/v1/config")).data,
    staleTime: 60_000,
  });
  const toolCountStr = cfg?.toolCount ? `${cfg.toolCount} specialized tools` : "specialized tools";
  return (
    <div className="mx-auto max-w-3xl">
      <div className="mb-6 text-center">
        <h1 className="font-display text-2xl font-semibold text-kubecraft-navy">
          Ask anything about your cluster.
        </h1>
        <p className="mt-1 text-sm text-kubecraft-slate">
          KubeCraft has {toolCountStr} and uses them to ground every answer in real cluster state.
        </p>
      </div>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        {list.map((s) => (
          <button
            key={s.id}
            type="button"
            onClick={() => onPick(s)}
            className="card p-4 text-left transition-shadow hover:shadow-md"
          >
            <div className="mb-2 inline-flex items-center gap-2 text-kubecraft-accent">
              {iconForName(s.icon)}
              <span className="text-2xs uppercase tracking-wide">{s.hint}</span>
            </div>
            <div className="text-sm font-medium text-kubecraft-ink">{s.text}</div>
          </button>
        ))}
      </div>
    </div>
  );
}
