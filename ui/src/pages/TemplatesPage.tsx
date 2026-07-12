import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { Search, Send, Sparkles } from "lucide-react";
import { api, type Template, type TemplatesResponse } from "@/lib/api";
import { iconFor } from "@/lib/icons";

const _PENDING_PROMPT_KEY = "kubecraft.pendingPrompt";

export function TemplatesPage() {
  const navigate = useNavigate();
  const [activeCategory, setActiveCategory] = useState<string | "all">("all");
  const [query, setQuery] = useState("");

  const { data, isLoading } = useQuery<TemplatesResponse>({
    queryKey: ["templates"],
    queryFn: async () => (await api.get<TemplatesResponse>("/api/v1/templates")).data,
    staleTime: 5 * 60_000,
  });

  const filtered = useMemo(() => {
    if (!data) return [];
    const q = query.trim().toLowerCase();
    return data.templates.filter((t) => {
      if (activeCategory !== "all" && t.category !== activeCategory) return false;
      if (!q) return true;
      const hay = `${t.title} ${t.prompt} ${t.description} ${t.tools.join(" ")} ${t.tags.join(" ")}`
        .toLowerCase();
      return hay.includes(q);
    });
  }, [data, activeCategory, query]);

  const useTemplate = (t: Template) => {
    // Stash the prompt so ChatPage can pick it up on load.
    try {
      sessionStorage.setItem(_PENDING_PROMPT_KEY, t.prompt);
    } catch {
      // sessionStorage may be unavailable in some browsers/private modes
    }
    navigate("/chat");
  };

  return (
    <div className="grid h-[calc(100vh-57px)] grid-cols-[260px_1fr]">
      {/* ── Sidebar ─────────────────────────────────────────────── */}
      <aside className="scrollbar-thin overflow-y-auto border-r border-kubecraft-slate/20 bg-white/60">
        <div className="px-4 py-3">
          <h1 className="text-base font-semibold text-kubecraft-navy">Templates</h1>
          <p className="text-2xs text-kubecraft-slate">
            {data?.templates.length ?? 0} curated questions across {data?.categories.length ?? 0} categories
          </p>
        </div>
        <nav className="px-2 pb-6">
          <CategoryButton
            label="All categories"
            count={data?.templates.length ?? 0}
            icon={<Sparkles size={14} />}
            active={activeCategory === "all"}
            onClick={() => setActiveCategory("all")}
          />
          {(data?.categories || []).map((c) => (
            <CategoryButton
              key={c.id}
              label={c.name}
              count={data?.counts[c.id] ?? 0}
              icon={iconFor(c.icon, 14)}
              active={activeCategory === c.id}
              description={c.description}
              onClick={() => setActiveCategory(c.id)}
            />
          ))}
        </nav>
      </aside>

      {/* ── Main pane ───────────────────────────────────────────── */}
      <section className="flex min-h-0 flex-col">
        <div className="border-b border-kubecraft-slate/20 bg-white px-6 py-3">
          <div className="relative max-w-xl">
            <Search
              size={14}
              className="absolute left-3 top-1/2 -translate-y-1/2 text-kubecraft-slate"
              aria-hidden
            />
            <input
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search templates by title, tool name, or keyword…"
              className="w-full rounded-md border border-kubecraft-slate/30 py-2 pl-9 pr-3 text-sm focus:border-kubecraft-accent focus:outline-none"
            />
          </div>
        </div>

        <div className="scrollbar-thin flex-1 overflow-y-auto px-6 py-6">
          {isLoading ? (
            <p className="text-sm text-kubecraft-slate">Loading templates…</p>
          ) : filtered.length === 0 ? (
            <p className="text-sm text-kubecraft-slate">
              No templates match. Try a different category or clear the search.
            </p>
          ) : (
            <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
              {filtered.map((t) => (
                <TemplateCard key={t.id} template={t} onUse={() => useTemplate(t)} />
              ))}
            </div>
          )}
        </div>
      </section>
    </div>
  );
}

function CategoryButton({
  label,
  count,
  icon,
  active,
  description,
  onClick,
}: {
  label: string;
  count: number;
  icon: React.ReactNode;
  active: boolean;
  description?: string;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      title={description}
      className={`flex w-full items-center gap-2 rounded-md px-3 py-2 text-left text-xs transition-colors ${
        active
          ? "bg-kubecraft-navy text-white"
          : "text-kubecraft-steel hover:bg-kubecraft-mist/60"
      }`}
    >
      <span aria-hidden>{icon}</span>
      <span className="flex-1 truncate">{label}</span>
      <span
        className={`text-2xs ${
          active ? "text-white/70" : "text-kubecraft-slate"
        }`}
      >
        {count}
      </span>
    </button>
  );
}

function TemplateCard({ template, onUse }: { template: Template; onUse: () => void }) {
  return (
    <article className="card flex flex-col gap-2 p-4 transition-shadow hover:shadow-md">
      <div className="flex items-center gap-2 text-kubecraft-accent">
        {iconFor(template.icon, 14)}
        <span className="text-2xs uppercase tracking-wide text-kubecraft-slate">
          {template.category}
        </span>
      </div>
      <h3 className="text-sm font-semibold text-kubecraft-ink">{template.title}</h3>
      <p className="line-clamp-3 text-xs text-kubecraft-steel">{template.prompt}</p>
      {template.tools.length > 0 && (
        <div className="flex flex-wrap gap-1">
          {template.tools.slice(0, 4).map((t) => (
            <span
              key={t}
              className="rounded bg-kubecraft-mist px-1.5 py-0.5 font-mono text-[10px] text-kubecraft-steel"
            >
              {t}
            </span>
          ))}
          {template.tools.length > 4 && (
            <span className="text-[10px] text-kubecraft-slate">
              +{template.tools.length - 4}
            </span>
          )}
        </div>
      )}
      <button
        type="button"
        onClick={onUse}
        className="btn btn-primary mt-1 self-start"
      >
        <Send size={12} /> Use
      </button>
    </article>
  );
}

/** Read-and-clear the pending prompt set by Templates → Use. */
export function consumePendingPrompt(): string | null {
  try {
    const v = sessionStorage.getItem(_PENDING_PROMPT_KEY);
    if (v) sessionStorage.removeItem(_PENDING_PROMPT_KEY);
    return v;
  } catch {
    return null;
  }
}
