import { memo, useEffect, useRef } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import hljs from "highlight.js/lib/common";
import "highlight.js/styles/atom-one-dark.css";
import { CopyButton } from "./CopyButton";
import { MermaidDiagram } from "./MermaidDiagram";

/**
 * Beautified markdown renderer used everywhere assistant text or tool output
 * is shown. Adds:
 *  - GFM tables, strikethrough, task lists (via remark-gfm)
 *  - Syntax highlighting on fenced code blocks (highlight.js, common languages bundle)
 *  - A per-codeblock copy-to-clipboard button
 *  - Pretty-printing for raw JSON pasted as a code block
 *  - Status-emoji decorations (✅ ❌ ⚠️ 🟢 🟡 🔴) rendered as tinted chips
 */
export const MarkdownView = memo(function MarkdownView({ source }: { source: string }) {
  const containerRef = useRef<HTMLDivElement>(null);

  // Run highlight.js on every render — react-markdown rebuilds the DOM each time,
  // so we re-highlight unconditionally (cheap; bounded by visible code blocks).
  // Skip language-mermaid blocks since those are replaced by <MermaidDiagram>.
  useEffect(() => {
    if (!containerRef.current) return;
    containerRef.current
      .querySelectorAll("pre code")
      .forEach((el) => {
        if ((el as HTMLElement).classList.contains("language-mermaid")) return;
        if (!(el as HTMLElement).dataset.highlighted) {
          hljs.highlightElement(el as HTMLElement);
          (el as HTMLElement).dataset.highlighted = "true";
        }
      });
  }, [source]);

  return (
    <div ref={containerRef} className="prose-kc max-w-none">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          // Pretty-print JSON inside fenced ```json blocks; render mermaid via the
          // dedicated component; everything else gets highlight.js via the useEffect above.
          code({ className, children, ...props }) {
            const isInline = !className?.startsWith("language-");
            const lang = (className || "").replace("language-", "");
            const raw = String(children ?? "").replace(/\n$/, "");
            if (isInline) {
              return <code {...props}>{children}</code>;
            }
            if (lang === "mermaid") {
              return <MermaidDiagram source={raw} />;
            }
            const display = lang === "json" ? prettyJson(raw) : raw;
            return (
              <code className={`hljs language-${lang || "plaintext"}`}>{display}</code>
            );
          },
          // Wrap each fenced code block in a relative container so we can absolute-position
          // a copy button in the corner. Mermaid blocks bypass this — the component
          // brings its own toolbar — so we detect that case and pass through.
          pre({ children }) {
            if (isMermaidChild(children)) {
              // <MermaidDiagram> already renders a <figure>; don't wrap in <pre>.
              return <>{children}</>;
            }
            const text = extractText(children);
            return (
              <div className="group/pre relative">
                <pre>{children}</pre>
                <span className="absolute right-1.5 top-1.5 opacity-0 transition-opacity group-hover/pre:opacity-100">
                  <CopyButton
                    getText={() => text}
                    label=""
                    title="Copy code"
                    className="bg-white/10 text-white hover:bg-white/20"
                  />
                </span>
              </div>
            );
          },
          // Status emojis → small inline chips so big tables render less spiky.
          // We do this lazily inside text() to avoid disturbing other elements.
          text({ children }) {
            const s = String(children ?? "");
            return <>{decorateStatus(s)}</>;
          },
          // Wider tables get an outer scroller so they don't blow out the column width.
          table({ children }) {
            return (
              <div className="-mx-1 my-3 overflow-x-auto rounded border border-kubecraft-slate/20">
                <table className="m-0">{children}</table>
              </div>
            );
          },
        }}
      >
        {source}
      </ReactMarkdown>
    </div>
  );
});

/** Pretty-print a JSON string; on parse failure return the original. */
function prettyJson(raw: string): string {
  try {
    return JSON.stringify(JSON.parse(raw), null, 2);
  } catch {
    return raw;
  }
}

/** True when the only content inside a <pre> is a fenced ```mermaid block. */
function isMermaidChild(children: React.ReactNode): boolean {
  // react-markdown nests <pre><code class="language-mermaid">...</code></pre>.
  // The `code` handler swaps that <code> for <MermaidDiagram>, but we can also
  // detect by sniffing the original className before the swap.
  let found = false;
  const visit = (n: React.ReactNode): void => {
    if (Array.isArray(n)) {
      n.forEach(visit);
      return;
    }
    if (n && typeof n === "object" && "props" in n) {
      const props = (n as { props: { className?: string; children?: React.ReactNode } }).props;
      if (typeof props.className === "string" && props.className.includes("language-mermaid")) {
        found = true;
        return;
      }
      // The custom `code` handler returns <MermaidDiagram>; detect by displayName.
      const type = (n as { type?: { displayName?: string; name?: string } }).type;
      if (type && (type.name === "MermaidDiagram" || type.displayName === "MermaidDiagram")) {
        found = true;
        return;
      }
      if (props.children) visit(props.children);
    }
  };
  visit(children);
  return found;
}

/** Recursively extract text content for the per-codeblock Copy button. */
function extractText(node: React.ReactNode): string {
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(extractText).join("");
  if (node && typeof node === "object" && "props" in node) {
    return extractText((node as { props: { children?: React.ReactNode } }).props.children);
  }
  return "";
}

/**
 * Replace standalone status emojis with chip spans so the eye can scan them quickly.
 * Conservative — only wraps when the emoji is the leading character of a token.
 */
function decorateStatus(text: string): React.ReactNode[] {
  const RE = /(✅|❌|⚠️|🟢|🟡|🔴|🔵|⏳)/g;
  const parts = text.split(RE);
  return parts.map((p, i) => {
    if (!RE.test(p)) {
      RE.lastIndex = 0; // reset for the next iteration
      return p;
    }
    RE.lastIndex = 0;
    const tone = chipTone(p);
    return (
      <span
        key={i}
        className={`mr-0.5 inline-flex h-[1.1em] min-w-[1.1em] items-center justify-center rounded-full px-1 text-[0.85em] ${tone}`}
      >
        {p}
      </span>
    );
  });
}

function chipTone(emoji: string): string {
  switch (emoji) {
    case "✅":
    case "🟢": return "bg-kubecraft-success/15 text-kubecraft-success";
    case "❌":
    case "🔴": return "bg-kubecraft-danger/15 text-kubecraft-danger";
    case "⚠️":
    case "🟡": return "bg-kubecraft-warning/15 text-kubecraft-warning";
    case "🔵": return "bg-kubecraft-accent/15 text-kubecraft-accent";
    case "⏳": return "bg-kubecraft-mist text-kubecraft-steel";
    default:   return "";
  }
}
