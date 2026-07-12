import { memo } from "react";
import { Bot, Pencil, User } from "lucide-react";
import type { ChatTurn } from "@/store/chat";
import { ToolInvocationCard } from "./ToolInvocationCard";
import { CopyButton } from "./CopyButton";
import { MarkdownView } from "./MarkdownView";

const _PENDING_PROMPT_KEY = "kubecraft.pendingPrompt";

export const MessageCard = memo(function MessageCard({ turn }: { turn: ChatTurn }) {
  const isUser = turn.role === "user";

  const editMessage = () => {
    try {
      sessionStorage.setItem(_PENDING_PROMPT_KEY, turn.content);
    } catch {
      // ignore
    }
    // ChatPage's textarea reads from this on next focus / mount; for an in-page edit
    // we also dispatch a custom event so the open ChatPage can refresh immediately.
    window.dispatchEvent(new CustomEvent("kubecraft:fill-input", { detail: turn.content }));
  };

  return (
    <article
      className={`group flex gap-3 ${isUser ? "flex-row-reverse" : "flex-row"}`}
      aria-label={isUser ? "Your message" : "Assistant message"}
    >
      <div
        className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-full ${
          isUser
            ? "bg-kubecraft-navy text-white"
            : "bg-kubecraft-accent/15 text-kubecraft-accent"
        }`}
        aria-hidden
      >
        {isUser ? <User size={14} /> : <Bot size={14} />}
      </div>

      <div className={`flex max-w-[85%] flex-col gap-2 ${isUser ? "items-end" : "items-start"}`}>
        {/* Tool invocations rendered first so the user sees the work-in-progress */}
        {turn.toolInvocations.length > 0 && !isUser && (
          <div className="flex w-full flex-col gap-2">
            {turn.toolInvocations.map((inv) => (
              <ToolInvocationCard key={inv.id} invocation={inv} />
            ))}
          </div>
        )}

        {/* Bubble */}
        {turn.content && (
          <div className={`flex flex-col gap-1 ${isUser ? "items-end" : "items-start"}`}>
            <div
              className={`prose-kc relative rounded-lg px-4 py-3 ${
                isUser
                  ? "bg-kubecraft-navy text-white"
                  : "border border-kubecraft-slate/15 bg-white"
              }`}
            >
              {isUser ? (
                <p className="whitespace-pre-wrap text-white">{turn.content}</p>
              ) : (
                <MarkdownView source={turn.content} />
              )}
            </div>

            {/* Per-message actions — only render once content exists */}
            <div
              className={`flex items-center gap-1 opacity-0 transition-opacity group-hover:opacity-100 ${
                isUser ? "flex-row-reverse" : "flex-row"
              }`}
              aria-label="Message actions"
            >
              <CopyButton
                getText={() => turn.content}
                label="Copy"
                title={isUser ? "Copy your message" : "Copy assistant reply"}
              />
              {isUser && (
                <button
                  type="button"
                  onClick={editMessage}
                  className="btn btn-ghost"
                  title="Edit and re-send"
                  aria-label="Edit message"
                >
                  <Pencil size={12} />
                  <span className="text-2xs">Edit</span>
                </button>
              )}
            </div>
          </div>
        )}
      </div>
    </article>
  );
});
