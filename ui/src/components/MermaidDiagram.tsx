import { useEffect, useId, useRef, useState } from "react";
import {
  AlertCircle,
  Code2,
  Copy,
  Download,
  Image as ImageIcon,
  Loader2,
  Maximize2,
  X,
} from "lucide-react";
import { useCopy } from "@/lib/copy";

/**
 * Renders a Mermaid diagram from source. Provides a toolbar:
 *   - Copy source       (Mermaid markup)
 *   - Copy as PNG       (clipboard image, falls back to download on insecure contexts)
 *   - Download PNG      (always available)
 *   - Toggle source     (show/hide raw mermaid)
 *   - Fullscreen        (overlay viewer for big diagrams)
 *
 * Mermaid is loaded lazily (dynamic import) so the initial UI bundle stays slim.
 */

let _mermaidLoader: Promise<typeof import("mermaid").default> | null = null;
function loadMermaid() {
  if (!_mermaidLoader) {
    _mermaidLoader = import("mermaid").then((m) => {
      m.default.initialize({
        startOnLoad: false,
        theme: "default",
        securityLevel: "loose",
        fontFamily: "system-ui, -apple-system, sans-serif",
      });
      return m.default;
    });
  }
  return _mermaidLoader;
}

export function MermaidDiagram({ source }: { source: string }) {
  const idBase = useId().replace(/:/g, "_");
  const [svg, setSvg] = useState<string>("");
  const [error, setError] = useState<string>("");
  const [loading, setLoading] = useState(true);
  const [showSource, setShowSource] = useState(false);
  const [fullscreen, setFullscreen] = useState(false);
  const [copy, justCopied] = useCopy();
  const [imageCopyState, setImageCopyState] = useState<"idle" | "copying" | "copied" | "fallback">("idle");

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError("");

    loadMermaid()
      .then(async (mermaid) => {
        try {
          // Validate first to surface clear errors instead of cryptic SVG fragments
          await mermaid.parse(source);
          const renderId = `mermaid-${idBase}-${Math.random().toString(36).slice(2, 8)}`;
          const result = await mermaid.render(renderId, source);
          if (!cancelled) {
            setSvg(result.svg);
            setLoading(false);
          }
        } catch (e) {
          if (!cancelled) {
            setError((e as Error).message || "Failed to render diagram");
            setLoading(false);
          }
        }
      })
      .catch((e) => {
        if (!cancelled) {
          setError(`Failed to load mermaid: ${(e as Error).message}`);
          setLoading(false);
        }
      });

    return () => {
      cancelled = true;
    };
  }, [source, idBase]);

  const downloadPng = async () => {
    if (!svg) return;
    try {
      const blob = await svgToPng(svg);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `kubecraft-diagram-${Date.now()}.png`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
    } catch (e) {
      setError(`PNG export failed: ${(e as Error).message}`);
    }
  };

  const copyAsPng = async () => {
    if (!svg) return;
    setImageCopyState("copying");
    try {
      const blob = await svgToPng(svg);
      // navigator.clipboard.write requires a secure context (https or localhost).
      if (
        typeof ClipboardItem !== "undefined" &&
        navigator.clipboard &&
        "write" in navigator.clipboard
      ) {
        await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]);
        setImageCopyState("copied");
        window.setTimeout(() => setImageCopyState("idle"), 1500);
      } else {
        // No clipboard image support — fall back to a download
        await downloadPng();
        setImageCopyState("fallback");
        window.setTimeout(() => setImageCopyState("idle"), 1800);
      }
    } catch (e) {
      console.warn("Copy as PNG failed, falling back to download:", e);
      await downloadPng();
      setImageCopyState("fallback");
      window.setTimeout(() => setImageCopyState("idle"), 1800);
    }
  };

  return (
    <>
      <figure className="my-3 overflow-hidden rounded-md border border-kubecraft-slate/20 bg-white">
        {/* Toolbar */}
        <div className="flex items-center gap-1 border-b border-kubecraft-slate/15 bg-kubecraft-fog/60 px-2 py-1 text-2xs">
          <span className="px-1 font-mono text-kubecraft-slate">mermaid</span>
          <div className="ml-auto flex items-center gap-1">
            <button
              type="button"
              onClick={() => copy(source)}
              className="btn btn-ghost"
              title="Copy Mermaid source"
            >
              <Copy size={12} />
              <span>{justCopied ? "Copied" : "Source"}</span>
            </button>
            <button
              type="button"
              onClick={copyAsPng}
              disabled={!svg || loading}
              className="btn btn-ghost"
              title="Copy as PNG image"
            >
              <ImageIcon size={12} />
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
              disabled={!svg || loading}
              className="btn btn-ghost"
              title="Download PNG"
            >
              <Download size={12} />
            </button>
            <button
              type="button"
              onClick={() => setShowSource((s) => !s)}
              className="btn btn-ghost"
              title={showSource ? "Hide source" : "Show source"}
            >
              <Code2 size={12} />
            </button>
            <button
              type="button"
              onClick={() => setFullscreen(true)}
              disabled={!svg || loading}
              className="btn btn-ghost"
              title="Fullscreen"
            >
              <Maximize2 size={12} />
            </button>
          </div>
        </div>

        {/* Body */}
        {loading && (
          <div className="flex items-center justify-center gap-2 px-4 py-8 text-xs text-kubecraft-slate">
            <Loader2 size={14} className="animate-spin" /> Rendering diagram…
          </div>
        )}
        {!loading && error && (
          <div className="flex items-start gap-2 bg-kubecraft-danger/10 px-3 py-3 text-xs text-kubecraft-danger">
            <AlertCircle size={14} className="mt-0.5 shrink-0" />
            <div className="flex-1">
              <div className="font-semibold">Could not render Mermaid diagram</div>
              <div className="font-mono text-2xs opacity-80">{error}</div>
              <details className="mt-2 cursor-pointer text-2xs">
                <summary>Show source</summary>
                <pre className="mt-1 overflow-x-auto rounded bg-white/40 p-2 font-mono">
                  {source}
                </pre>
              </details>
            </div>
          </div>
        )}
        {!loading && !error && svg && (
          <div
            className="overflow-x-auto bg-white p-3 [&_svg]:max-w-full [&_svg]:h-auto"
            dangerouslySetInnerHTML={{ __html: svg }}
          />
        )}
        {showSource && (
          <pre className="m-0 max-h-[280px] overflow-auto border-t border-kubecraft-slate/15 bg-[#0d1117] p-3 font-mono text-2xs text-white">
            {source}
          </pre>
        )}
      </figure>

      {fullscreen && svg && (
        <FullscreenViewer
          svg={svg}
          source={source}
          onClose={() => setFullscreen(false)}
          onCopySource={() => copy(source)}
          onCopyPng={copyAsPng}
          onDownload={downloadPng}
        />
      )}
    </>
  );
}

function FullscreenViewer({
  svg,
  source,
  onClose,
  onCopySource,
  onCopyPng,
  onDownload,
}: {
  svg: string;
  source: string;
  onClose: () => void;
  onCopySource: () => void;
  onCopyPng: () => void;
  onDownload: () => void;
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div className="fixed inset-0 z-50 flex flex-col bg-black/80" role="dialog" aria-modal="true">
      <div className="flex items-center gap-2 bg-kubecraft-navy px-4 py-2 text-white">
        <span className="font-mono text-xs">mermaid</span>
        <div className="ml-auto flex items-center gap-1 text-2xs">
          <button onClick={onCopySource} className="btn btn-ghost text-white hover:bg-white/10" title="Copy source">
            <Copy size={12} /> Source
          </button>
          <button onClick={onCopyPng} className="btn btn-ghost text-white hover:bg-white/10" title="Copy PNG">
            <ImageIcon size={12} /> PNG
          </button>
          <button onClick={onDownload} className="btn btn-ghost text-white hover:bg-white/10" title="Download">
            <Download size={12} /> Download
          </button>
          <button onClick={onClose} className="btn btn-ghost text-white hover:bg-white/10" aria-label="Close">
            <X size={14} /> Close
          </button>
        </div>
      </div>
      <div
        className="flex flex-1 items-center justify-center overflow-auto bg-white p-6 [&_svg]:max-h-full [&_svg]:max-w-full"
        dangerouslySetInnerHTML={{ __html: svg }}
      />
    </div>
  );
}

/**
 * Convert an SVG string to a PNG Blob via canvas. Renders at 2× device pixel ratio
 * for crisp output regardless of source size.
 */
async function svgToPng(svg: string): Promise<Blob> {
  // Inline SVGs from mermaid sometimes lack explicit width/height — derive from viewBox.
  const sized = ensureSizedSvg(svg);

  const blob = new Blob([sized], { type: "image/svg+xml;charset=utf-8" });
  const url = URL.createObjectURL(blob);

  try {
    const img = await loadImage(url);
    const scale = (window.devicePixelRatio || 1) * 2;
    const w = img.naturalWidth || img.width || 800;
    const h = img.naturalHeight || img.height || 600;
    const canvas = document.createElement("canvas");
    canvas.width = Math.floor(w * scale);
    canvas.height = Math.floor(h * scale);
    const ctx = canvas.getContext("2d");
    if (!ctx) throw new Error("canvas 2d context unavailable");
    // White background — without it, transparent SVGs look bad on dark targets
    ctx.fillStyle = "white";
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.scale(scale, scale);
    ctx.drawImage(img, 0, 0, w, h);

    return await new Promise<Blob>((resolve, reject) => {
      canvas.toBlob((b) => (b ? resolve(b) : reject(new Error("canvas.toBlob returned null"))), "image/png");
    });
  } finally {
    URL.revokeObjectURL(url);
  }
}

function ensureSizedSvg(svg: string): string {
  // If the SVG already has explicit width/height, return as-is.
  if (/<svg[^>]+\bwidth\s*=/.test(svg) && /<svg[^>]+\bheight\s*=/.test(svg)) {
    return svg;
  }
  // Try to derive from viewBox
  const m = /viewBox\s*=\s*"\s*([\d.\-]+)\s+([\d.\-]+)\s+([\d.\-]+)\s+([\d.\-]+)"/.exec(svg);
  if (!m) return svg;
  const [, , , w, h] = m;
  return svg.replace(/<svg\b/, `<svg width="${w}" height="${h}"`);
}

function loadImage(src: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error("image load failed"));
    img.src = src;
  });
}
