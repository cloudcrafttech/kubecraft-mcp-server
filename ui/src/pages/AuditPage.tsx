import { useQuery } from "@tanstack/react-query";
import { AlertCircle, CheckCircle2 } from "lucide-react";
import { api, type AuditEvent } from "@/lib/api";
import { relativeTime, shortDuration } from "@/lib/format";

export function AuditPage() {
  const { data, isLoading } = useQuery<{ events: AuditEvent[] }>({
    queryKey: ["audit"],
    queryFn: async () => (await api.get("/api/v1/audit?limit=300")).data,
    refetchInterval: 30_000,
  });

  return (
    <div className="mx-auto max-w-6xl p-6">
      <header className="mb-4">
        <h1 className="text-xl font-semibold text-kubecraft-navy">Tool audit log</h1>
        <p className="text-sm text-kubecraft-slate">
          Every MCP tool invocation made by the assistant — for compliance and debugging.
        </p>
      </header>

      {isLoading ? (
        <p className="text-sm text-kubecraft-slate">Loading…</p>
      ) : !data || data.events.length === 0 ? (
        <p className="text-sm text-kubecraft-slate">No tool calls recorded yet.</p>
      ) : (
        <div className="card overflow-hidden">
          <table className="w-full text-xs">
            <thead className="bg-kubecraft-mist text-left">
              <tr>
                <th className="px-3 py-2 font-semibold">When</th>
                <th className="px-3 py-2 font-semibold">Tool</th>
                <th className="px-3 py-2 font-semibold">Arguments</th>
                <th className="px-3 py-2 font-semibold">Duration</th>
                <th className="px-3 py-2 font-semibold">Status</th>
              </tr>
            </thead>
            <tbody>
              {data.events.map((e) => (
                <tr key={e.id} className="border-t border-kubecraft-slate/15">
                  <td className="px-3 py-2 text-kubecraft-slate">{relativeTime(e.createdAt)}</td>
                  <td className="px-3 py-2 font-mono font-semibold text-kubecraft-ink">
                    {e.toolName}
                  </td>
                  <td className="px-3 py-2 text-kubecraft-slate">
                    <code className="break-all text-2xs">
                      {Object.keys(e.arguments).length
                        ? JSON.stringify(e.arguments)
                        : "—"}
                    </code>
                  </td>
                  <td className="px-3 py-2 text-kubecraft-steel">
                    {shortDuration(e.durationMs)}
                  </td>
                  <td className="px-3 py-2">
                    {e.error ? (
                      <span className="inline-flex items-center gap-1 text-kubecraft-danger">
                        <AlertCircle size={12} /> {e.errorMessage || "error"}
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1 text-kubecraft-success">
                        <CheckCircle2 size={12} /> ok
                      </span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
