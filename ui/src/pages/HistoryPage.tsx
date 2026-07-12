import { useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Trash2, MessagesSquare } from "lucide-react";
import { api, type SessionSummary } from "@/lib/api";
import { relativeTime } from "@/lib/format";

export function HistoryPage() {
  const navigate = useNavigate();
  const qc = useQueryClient();

  const { data, isLoading } = useQuery<{ sessions: SessionSummary[] }>({
    queryKey: ["sessions-full"],
    queryFn: async () => (await api.get("/api/v1/sessions?limit=200")).data,
  });

  const del = useMutation({
    mutationFn: async (id: string) => api.delete(`/api/v1/sessions/${id}`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["sessions-full"] });
      qc.invalidateQueries({ queryKey: ["sessions"] });
    },
  });

  return (
    <div className="mx-auto max-w-5xl p-6">
      <header className="mb-4">
        <h1 className="text-xl font-semibold text-kubecraft-navy">Chat history</h1>
        <p className="text-sm text-kubecraft-slate">
          Every conversation, oldest at the bottom. Click to resume — delete to clear.
        </p>
      </header>
      {isLoading ? (
        <p className="text-sm text-kubecraft-slate">Loading…</p>
      ) : !data || data.sessions.length === 0 ? (
        <div className="card flex flex-col items-center gap-2 p-8 text-kubecraft-slate">
          <MessagesSquare size={28} />
          <p>No conversations yet.</p>
        </div>
      ) : (
        <div className="card divide-y divide-kubecraft-slate/15">
          {data.sessions.map((s) => (
            <div key={s.id} className="flex items-center gap-3 px-4 py-3">
              <button
                type="button"
                onClick={() => navigate(`/chat/${s.id}`)}
                className="flex-1 text-left"
              >
                <div className="text-sm font-medium text-kubecraft-ink">{s.title}</div>
                <div className="text-2xs text-kubecraft-slate">
                  Updated {relativeTime(s.updatedAt)} · created {relativeTime(s.createdAt)}
                </div>
              </button>
              <button
                type="button"
                onClick={() => {
                  if (confirm(`Delete "${s.title}"?`)) del.mutate(s.id);
                }}
                className="btn btn-ghost text-kubecraft-danger"
                aria-label="Delete session"
              >
                <Trash2 size={14} />
              </button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
