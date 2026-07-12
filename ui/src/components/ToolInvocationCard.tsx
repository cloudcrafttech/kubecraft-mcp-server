import { useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Cog,
  Code2,
  Download,
  FileCode,
  FileDown,
  Loader2,
  Maximize2,
  X,
} from "lucide-react";
import type { ToolInvocation } from "@/store/chat";
import { MarkdownView } from "./MarkdownView";
import { CopyButton } from "./CopyButton";
import { ImageViewer } from "./ImageViewer";

export function ToolInvocationCard({ invocation }: { invocation: ToolInvocation }) {
  const [open, setOpen] = useState(invocation.status === "running");
  const [showHtml, setShowHtml] = useState(false);

  const hasImage = !!invocation.imageB64;
  const hasHtml = !!invocation.htmlB64;
  const hasOutput = !!invocation.outputText;

  const statusIcon = (() => {
    if (invocation.status === "running")
      return <Loader2 size={12} className="animate-spin text-kubecraft-accent" />;
    if (invocation.status === "error")
      return <AlertCircle size={12} className="text-kubecraft-danger" />;
    return <CheckCircle2 size={12} className="text-kubecraft-success" />;
  })();

  const statusLabel = invocation.status === "running"
    ? "running"
    : invocation.status === "error" ? "error" : "ok";

  return (
    <div className="card overflow-hidden">
      <div className="flex items-stretch">
        <button
          type="button"
          onClick={() => setOpen((o) => !o)}
          className="flex flex-1 items-center gap-2 px-3 py-2 text-left text-xs hover:bg-kubecraft-mist/40"
        >
          {open ? (
            <ChevronDown size={12} className="text-kubecraft-slate" />
          ) : (
            <ChevronRight size={12} className="text-kubecraft-slate" />
          )}
          <Cog size={12} className="text-kubecraft-steel" />
          <span className="font-mono font-semibold text-kubecraft-ink">{invocation.name}</span>
          {Object.keys(invocation.arguments).length > 0 && (
            <span className="truncate text-2xs text-kubecraft-slate">
              ({truncateArgs(invocation.arguments)})
            </span>
          )}
          <span className="ml-auto inline-flex items-center gap-1 text-2xs">
            {statusIcon}
            <span className="text-kubecraft-slate">{statusLabel}</span>
          </span>
        </button>
        {hasOutput && (
          <div className="flex items-center border-l border-kubecraft-slate/15">
            <CopyButton
              getText={() => invocation.outputText || ""}
              label=""
              title="Copy tool output"
              className="px-2"
            />
          </div>
        )}
      </div>

      {open && (
        <div className="border-t border-kubecraft-slate/15 bg-kubecraft-fog/40 px-3 py-3">
          {invocation.error ? (
            <div className="flex items-start justify-between gap-2 rounded-md bg-kubecraft-danger/10 px-3 py-2 text-xs text-kubecraft-danger">
              <span className="whitespace-pre-wrap">{invocation.error}</span>
              <CopyButton getText={() => invocation.error || ""} label="" title="Copy error" />
            </div>
          ) : (
            <>
              {invocation.outputText && (
                <div className="max-h-[480px] overflow-y-auto">
                  <MarkdownView source={invocation.outputText} />
                </div>
              )}

              {hasImage && (
                <ImageViewer base64={invocation.imageB64!} toolName={invocation.name} />
              )}

              {hasHtml && (
                <HtmlOutputPanel
                  htmlB64={invocation.htmlB64!}
                  toolName={invocation.name}
                  onOpen={() => setShowHtml(true)}
                />
              )}

              {invocation.files && invocation.files.length > 0 && (
                <DownloadsPanel files={invocation.files} />
              )}
            </>
          )}
        </div>
      )}

      {showHtml && hasHtml && (
        <HtmlViewerOverlay
          htmlB64={invocation.htmlB64!}
          title={invocation.name}
          onClose={() => setShowHtml(false)}
        />
      )}
    </div>
  );
}

/**
 * Downloads panel for tool-generated artifacts (compliance reports, etc.).
 * Renders one button per file. Uses anchor `download` attribute and explicit
 * `href` so React Router never intercepts the click.
 */
function DownloadsPanel({
  files,
}: {
  files: { label: string; url: string; filename: string; size?: number }[];
}) {
  return (
    <figure className="my-3 overflow-hidden rounded-md border border-kubecraft-slate/20 bg-white">
      <div className="flex items-center gap-1 border-b border-kubecraft-slate/15 bg-kubecraft-fog/60 px-2 py-1 text-2xs">
        <span className="inline-flex items-center gap-1 px-1 font-mono text-kubecraft-slate">
          <FileDown size={11} aria-hidden /> downloads
        </span>
        <span className="ml-auto text-kubecraft-slate">{files.length} file(s)</span>
      </div>
      <div className="flex flex-col gap-1 p-2">
        {files.map((f, i) => (
          <a
            key={`${f.url}-${i}`}
            href={f.url}
            download={f.filename}
            target="_blank"
            rel="noopener noreferrer"
            className="flex items-center gap-2 rounded-md px-2 py-1.5 text-xs text-kubecraft-ink hover:bg-kubecraft-mist"
          >
            <Download size={13} className="text-kubecraft-accent" />
            <span className="font-semibold">{f.label}</span>
            <span className="font-mono text-2xs text-kubecraft-slate">{f.filename}</span>
            {typeof f.size === "number" && f.size > 0 && (
              <span className="ml-auto text-2xs text-kubecraft-slate">{formatBytes(f.size)}</span>
            )}
          </a>
        ))}
      </div>
    </figure>
  );
}

function formatBytes(b: number): string {
  if (b < 1024) return `${b} B`;
  if (b < 1024 * 1024) return `${(b / 1024).toFixed(1)} KB`;
  if (b < 1024 * 1024 * 1024) return `${(b / 1024 / 1024).toFixed(1)} MB`;
  return `${(b / 1024 / 1024 / 1024).toFixed(2)} GB`;
}


/**
 * Toolbar wrapper for HTML outputs (currently `render_3d_topology`).
 * Mirrors ImageViewer's toolbar pattern: Open viewer / Download HTML / Copy source.
 */
function HtmlOutputPanel({
  htmlB64,
  toolName,
  onOpen,
}: {
  htmlB64: string;
  toolName: string;
  onOpen: () => void;
}) {
  const html = (() => {
    try {
      return atob(htmlB64);
    } catch {
      return "";
    }
  })();

  const downloadHtml = () => {
    try {
      const blob = new Blob([html], { type: "text/html;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${toolName}-${Date.now()}.html`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
    } catch (e) {
      console.warn("HTML download failed:", e);
    }
  };

  const openInTab = () => {
    try {
      const blob = new Blob([html], { type: "text/html;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      window.open(url, "_blank", "noopener,noreferrer");
      window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch (e) {
      console.warn("Open in tab failed:", e);
    }
  };

  return (
    <figure className="my-3 overflow-hidden rounded-md border border-kubecraft-slate/20 bg-white">
      <div className="flex items-center gap-1 border-b border-kubecraft-slate/15 bg-kubecraft-fog/60 px-2 py-1 text-2xs">
        <span className="inline-flex items-center gap-1 px-1 font-mono text-kubecraft-slate">
          <FileCode size={11} aria-hidden /> html · 3D
        </span>
        <div className="ml-auto flex items-center gap-1">
          <button type="button" onClick={onOpen} className="btn btn-ghost" title="Open 3D viewer in overlay">
            <Maximize2 size={12} /> <span>Open viewer</span>
          </button>
          <button type="button" onClick={openInTab} className="btn btn-ghost" title="Open in new tab">
            <Code2 size={12} /> <span>New tab</span>
          </button>
          <button type="button" onClick={downloadHtml} className="btn btn-ghost" title="Download .html">
            <Download size={12} />
          </button>
          <CopyButton getText={() => html} label="" title="Copy HTML source" />
        </div>
      </div>
      <div className="px-3 py-3 text-xs text-kubecraft-steel">
        <p className="m-0">
          Interactive 3D cluster topology — orbit, zoom, pan, namespace filtering, click-to-inspect.
        </p>
        <p className="m-0 text-2xs text-kubecraft-slate">
          {Math.round(html.length / 1024).toLocaleString()} KB · self-contained Three.js HTML
        </p>
      </div>
    </figure>
  );
}

function truncateArgs(args: Record<string, unknown>): string {
  try {
    const json = JSON.stringify(args);
    if (json.length <= 80) return json.replace(/[{}"]/g, "");
    return json.slice(0, 80).replace(/[{}"]/g, "") + "…";
  } catch {
    return "…";
  }
}

function HtmlViewerOverlay({
  htmlB64,
  title,
  onClose,
}: {
  htmlB64: string;
  title: string;
  onClose: () => void;
}) {
  const html = atob(htmlB64);
  return (
    <div
      className="fixed inset-0 z-50 flex flex-col bg-black/70"
      role="dialog"
      aria-modal="true"
    >
      <div className="flex items-center justify-between bg-kubecraft-navy px-4 py-2 text-white">
        <span className="font-mono text-sm">{title}</span>
        <button
          type="button"
          onClick={onClose}
          className="btn btn-ghost text-white hover:bg-white/10"
          aria-label="Close 3D viewer"
        >
          <X size={14} /> Close
        </button>
      </div>
      <iframe
        title={title}
        srcDoc={html}
        sandbox="allow-scripts allow-same-origin"
        className="h-full w-full flex-1 border-0 bg-white"
      />
    </div>
  );
}
