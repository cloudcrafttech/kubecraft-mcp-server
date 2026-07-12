import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { Lightbulb, Search, X, ArrowRight } from "lucide-react";
import { api, type Template, type TemplatesResponse } from "@/lib/api";
import { iconFor } from "@/lib/icons";

/**
 * Inline templates picker that lives above the chat input.
 * Click the lightbulb → popover with searchable templates → click → fills the input.
 */
export function SuggestionsPicker({
  onPick,
  disabled,
}: {
  onPick: (prompt: string) => void;
  disabled?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [activeCategory, setActiveCategory] = useState<string | "all">("all");
  const containerRef = useRef<HTMLDivElement>(null);

  const { data } = useQuery<TemplatesResponse>({
    queryKey: ["templates"],
    queryFn: async () => (await api.get<TemplatesResponse>("/api/v1/templates")).data,
    staleTime: 5 * 60_000,
  });

  // Click-outside to close
  useEffect(() => {
    if (!open) return;
    const onClick = (e: MouseEvent) => {
      if (!containerRef.current) return;
      if (!containerRef.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", onClick);
    return () => document.removeEventListener("mousedown", onClick);
  }, [open]);

  // Esc to close
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open]);

  const filtered = useMemo(() => {
    if (!data) return [];
    const q = query.trim().toLowerCase();
    return data.templates
      .filter((t) => {
        if (activeCategory !== "all" && t.category !== activeCategory) return false;
        if (!q) return true;
        const hay = `${t.title} ${t.prompt} ${t.tools.join(" ")} ${t.tags.join(" ")}`
          .toLowerCase();
        return hay.includes(q);
      })
      .slice(0, 60); // cap for UI perf
  }, [data, query, activeCategory]);

  const totalCount = data?.templates.length ?? 0;

  return (
    <div ref={containerRef} className="relative">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        disabled={disabled}
        className="btn btn-ghost border border-kubecraft-slate/30 hover:bg-kubecraft-mist"
        title={`Browse ${totalCount} prompt templates`}
        aria-haspopup="dialog"
        aria-expanded={open}
      >
        <Lightbulb size={14} /> Suggestions
      </button>

      {open && (
        <div
          className="absolute bottom-full left-0 z-30 mb-2 flex w-[640px] max-w-[90vw] flex-col overflow-hidden rounded-lg border border-kubecraft-slate/25 bg-white shadow-xl"
          role="dialog"
          aria-label="Template suggestions"
        >
          {/* Header */}
          <div className="flex items-center gap-2 border-b border-kubecraft-slate/15 bg-kubecraft-fog/60 px-3 py-2">
            <Search size={14} className="text-kubecraft-slate" aria-hidden />
            <input
              autoFocus
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search templates…"
              className="flex-1 bg-transparent text-sm focus:outline-none"
            />
            <span className="text-2xs text-kubecraft-slate">
              {filtered.length} / {totalCount}
            </span>
            <button
              type="button"
              onClick={() => setOpen(false)}
              className="btn btn-ghost"
              aria-label="Close suggestions"
            >
              <X size={14} />
            </button>
          </div>

          {/* Category chips */}
          {data?.categories && data.categories.length > 0 && (
            <div className="scrollbar-thin flex gap-1 overflow-x-auto border-b border-kubecraft-slate/15 px-3 py-2">
              <CategoryChip
                label="All"
                active={activeCategory === "all"}
                onClick={() => setActiveCategory("all")}
              />
              {data.categories.map((c) => (
                <CategoryChip
                  key={c.id}
                  label={c.name}
                  count={data.counts[c.id]}
                  active={activeCategory === c.id}
                  onClick={() => setActiveCategory(c.id)}
                />
              ))}
            </div>
          )}

          {/* Results */}
          <div className="scrollbar-thin max-h-[340px] overflow-y-auto px-1 py-1">
            {filtered.length === 0 ? (
              <p className="px-3 py-6 text-center text-xs text-kubecraft-slate">
                No matches. Try a broader search or clear the category.
              </p>
            ) : (
              filtered.map((t) => (
                <TemplateRow
                  key={t.id}
                  template={t}
                  onPick={() => {
                    onPick(t.prompt);
                    setOpen(false);
                    setQuery("");
                  }}
                />
              ))
            )}
          </div>

          {/* Footer link */}
          <div className="border-t border-kubecraft-slate/15 bg-kubecraft-fog/60 px-3 py-2 text-2xs">
            <Link
              to="/templates"
              onClick={() => setOpen(false)}
              className="inline-flex items-center gap-1 text-kubecraft-accent hover:underline"
            >
              Browse all {totalCount} templates <ArrowRight size={11} />
            </Link>
          </div>
        </div>
      )}
    </div>
  );
}

function CategoryChip({
  label,
  count,
  active,
  onClick,
}: {
  label: string;
  count?: number;
  active: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`shrink-0 rounded-full px-2.5 py-1 text-2xs font-medium transition-colors ${
        active
          ? "bg-kubecraft-navy text-white"
          : "bg-kubecraft-mist text-kubecraft-steel hover:bg-kubecraft-slate/20"
      }`}
    >
      {label}
      {typeof count === "number" && (
        <span className={`ml-1 ${active ? "text-white/70" : "text-kubecraft-slate"}`}>
          {count}
        </span>
      )}
    </button>
  );
}

function TemplateRow({
  template,
  onPick,
}: {
  template: Template;
  onPick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onPick}
      className="flex w-full items-start gap-3 rounded-md px-3 py-2 text-left transition-colors hover:bg-kubecraft-mist/60"
    >
      <span className="mt-0.5 text-kubecraft-accent">{iconFor(template.icon, 14)}</span>
      <span className="min-w-0 flex-1">
        <span className="block text-sm font-medium text-kubecraft-ink">
          {template.title}
        </span>
        <span className="block truncate text-xs text-kubecraft-steel">
          {template.prompt}
        </span>
        {template.tools.length > 0 && (
          <span className="mt-1 flex flex-wrap gap-1">
            {template.tools.slice(0, 3).map((t) => (
              <span
                key={t}
                className="rounded bg-kubecraft-mist px-1.5 py-0.5 font-mono text-[10px] text-kubecraft-steel"
              >
                {t}
              </span>
            ))}
            {template.tools.length > 3 && (
              <span className="text-[10px] text-kubecraft-slate">
                +{template.tools.length - 3}
              </span>
            )}
          </span>
        )}
      </span>
    </button>
  );
}
