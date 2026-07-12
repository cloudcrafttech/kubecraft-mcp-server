import { useEffect, useState } from "react";
import {
  Copy,
  Download,
  ExternalLink,
  Image as ImageIcon,
  Maximize2,
  X,
} from "lucide-react";

/**
 * Renders a base64 PNG with the same toolbar treatment as <MermaidDiagram>:
 *   - Copy PNG       (clipboard image, falls back to download)
 *   - Download       (saves a .png file)
 *   - Open in tab    (opens the image in a new browser tab)
 *   - Fullscreen     (overlay with the same actions)
 *
 * Used for outputs of every render_* tool (cluster_topology, namespace, network,
 * app_architecture, app_architecture_premium, gpu_dashboard, gpu_metrics, gpu_sparkline).
 */
export function ImageViewer({
  base64,
  toolName,
}: {
  base64: string;
  toolName: string;
}) {
  const [imageCopyState, setImageCopyState] = useState<"idle" | "copying" | "copied" | "fallback">(
    "idle",
  );
  const [fullscreen, setFullscreen] = useState(false);

  const dataUri = `data:image/png;base64,${base64}`;

  const downloadPng = () => {
    try {
      const blob = base64ToBlob(base64, "image/png");
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${sanitizeFilename(toolName)}-${Date.now()}.png`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
    } catch (e) {
      console.warn("PNG download failed:", e);
    }
  };

  const copyPng = async () => {
    setImageCopyState("copying");
    try {
      const blob = base64ToBlob(base64, "image/png");
      if (
        typeof ClipboardItem !== "undefined" &&
        navigator.clipboard &&
        "write" in navigator.clipboard
      ) {
        await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]);
        setImageCopyState("copied");
        window.setTimeout(() => setImageCopyState("idle"), 1500);
      } else {
        downloadPng();
        setImageCopyState("fallback");
        window.setTimeout(() => setImageCopyState("idle"), 1800);
      }
    } catch (e) {
      console.warn("Copy PNG failed, falling back to download:", e);
      downloadPng();
      setImageCopyState("fallback");
      window.setTimeout(() => setImageCopyState("idle"), 1800);
    }
  };

  const openInTab = () => {
    // Open the data URI in a new tab. Some browsers block large data URIs;
    // for those, build a blob URL instead.
    try {
      const blob = base64ToBlob(base64, "image/png");
      const url = URL.createObjectURL(blob);
      window.open(url, "_blank", "noopener,noreferrer");
      // Don't revoke immediately — the new tab still needs the URL.
      window.setTimeout(() => URL.revokeObjectURL(url), 30_000);
    } catch {
      window.open(dataUri, "_blank", "noopener,noreferrer");
    }
  };

  return (
    <>
      <figure className="my-3 overflow-hidden rounded-md border border-kubecraft-slate/20 bg-white">
        {/* Toolbar */}
        <div className="flex items-center gap-1 border-b border-kubecraft-slate/15 bg-kubecraft-fog/60 px-2 py-1 text-2xs">
          <span className="inline-flex items-center gap-1 px-1 font-mono text-kubecraft-slate">
            <ImageIcon size={11} aria-hidden /> png
          </span>
          <div className="ml-auto flex items-center gap-1">
            <button
              type="button"
              onClick={copyPng}
              className="btn btn-ghost"
              title="Copy PNG to clipboard"
            >
              <Copy size={12} />
              <span>
                {imageCopyState === "copied"
                  ? "Copied PNG"
                  : imageCopyState === "fallback"
                  ? "Downloaded"
                  : imageCopyState === "copying"
                  ? "Copying…"
                  : "Copy PNG"}
              </span>
            </button>
            <button
              type="button"
              onClick={downloadPng}
              className="btn btn-ghost"
              title="Download PNG"
            >
              <Download size={12} />
            </button>
            <button
              type="button"
              onClick={openInTab}
              className="btn btn-ghost"
              title="Open in new tab"
            >
              <ExternalLink size={12} />
            </button>
            <button
              type="button"
              onClick={() => setFullscreen(true)}
              className="btn btn-ghost"
              title="Fullscreen"
            >
              <Maximize2 size={12} />
            </button>
          </div>
        </div>

        {/* Body */}
        <button
          type="button"
          onClick={() => setFullscreen(true)}
          className="block w-full"
          title="Click to view fullscreen"
          aria-label="View fullscreen"
        >
          <img
            src={dataUri}
            alt={`Output of ${toolName}`}
            className="block h-auto w-full"
            loading="lazy"
          />
        </button>
      </figure>

      {fullscreen && (
        <FullscreenImageViewer
          dataUri={dataUri}
          toolName={toolName}
          onClose={() => setFullscreen(false)}
          onCopyPng={copyPng}
          onDownload={downloadPng}
          onOpenTab={openInTab}
        />
      )}
    </>
  );
}

function FullscreenImageViewer({
  dataUri,
  toolName,
  onClose,
  onCopyPng,
  onDownload,
  onOpenTab,
}: {
  dataUri: string;
  toolName: string;
  onClose: () => void;
  onCopyPng: () => void;
  onDownload: () => void;
  onOpenTab: () => void;
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div className="fixed inset-0 z-50 flex flex-col bg-black/85" role="dialog" aria-modal="true">
      <div className="flex items-center gap-2 bg-kubecraft-navy px-4 py-2 text-white">
        <span className="font-mono text-xs">{toolName}</span>
        <div className="ml-auto flex items-center gap-1 text-2xs">
          <button onClick={onCopyPng} className="btn btn-ghost text-white hover:bg-white/10" title="Copy PNG">
            <Copy size={12} /> PNG
          </button>
          <button onClick={onDownload} className="btn btn-ghost text-white hover:bg-white/10" title="Download">
            <Download size={12} /> Download
          </button>
          <button onClick={onOpenTab} className="btn btn-ghost text-white hover:bg-white/10" title="Open in new tab">
            <ExternalLink size={12} /> Tab
          </button>
          <button onClick={onClose} className="btn btn-ghost text-white hover:bg-white/10" aria-label="Close">
            <X size={14} /> Close
          </button>
        </div>
      </div>
      <div
        className="flex flex-1 items-center justify-center overflow-auto p-4"
        onClick={(e) => {
          // Click outside the image dismisses (backdrop pattern)
          if (e.target === e.currentTarget) onClose();
        }}
      >
        <img
          src={dataUri}
          alt={`Output of ${toolName}`}
          className="max-h-full max-w-full object-contain"
        />
      </div>
    </div>
  );
}

/** Decode a base64 string into a Blob with the given MIME type. */
function base64ToBlob(b64: string, mime: string): Blob {
  const binary = atob(b64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
  return new Blob([bytes], { type: mime });
}

/** Strip path-unfriendly characters from a tool name for download filenames. */
function sanitizeFilename(name: string): string {
  return name.replace(/[^a-zA-Z0-9_\-]+/g, "-").replace(/^-+|-+$/g, "") || "kubecraft-image";
}
