import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Boxes, Check, ChevronDown } from "lucide-react";
import { api, type ContextInfo } from "@/lib/api";

export function ContextPicker({
  activeContext,
  contexts,
}: {
  activeContext?: string;
  contexts: ContextInfo[];
}) {
  const [open, setOpen] = useState(false);
  const qc = useQueryClient();

  const switchCtx = useMutation({
    mutationFn: async (name: string) => {
      await api.post("/api/v1/contexts/switch", { context: name });
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["contexts"] });
      setOpen(false);
    },
  });

  if (contexts.length === 0) return null;

  return (
    <div className="relative">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="badge border border-kubecraft-slate/30 bg-white text-kubecraft-steel hover:bg-kubecraft-mist"
        title="Active kubeconfig context"
      >
        <Boxes size={11} />
        <span className="max-w-[160px] truncate">{activeContext || "context"}</span>
        <ChevronDown size={11} />
      </button>
      {open && (
        <div
          className="absolute right-0 top-full z-30 mt-1 w-72 overflow-hidden rounded-md border border-kubecraft-slate/20 bg-white shadow-lg"
          onMouseLeave={() => setOpen(false)}
        >
          {contexts.map((c) => (
            <button
              key={c.name}
              type="button"
              onClick={() => switchCtx.mutate(c.name)}
              className="flex w-full items-center gap-2 px-3 py-2 text-left text-xs hover:bg-kubecraft-mist"
            >
              <span className="w-4">
                {c.active ? <Check size={12} className="text-kubecraft-accent" /> : null}
              </span>
              <span className="flex-1">
                <span className="font-medium text-kubecraft-ink">{c.name}</span>
                <span className="block text-2xs text-kubecraft-slate">
                  cluster: {c.cluster || "—"} · ns: {c.namespace}
                </span>
              </span>
            </button>
          ))}
          {switchCtx.isPending && (
            <div className="border-t border-kubecraft-slate/15 bg-kubecraft-fog px-3 py-2 text-2xs text-kubecraft-slate">
              Switching context…
            </div>
          )}
          {switchCtx.error && (
            <div className="border-t border-kubecraft-slate/15 bg-kubecraft-danger/10 px-3 py-2 text-2xs text-kubecraft-danger">
              Failed: {(switchCtx.error as Error).message}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
