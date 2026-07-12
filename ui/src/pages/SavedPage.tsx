import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BookmarkPlus, Play, Trash2 } from "lucide-react";
import { api, type SavedQuestion } from "@/lib/api";
import { useChatStore } from "@/store/chat";

export function SavedPage() {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const reset = useChatStore((s) => s.reset);

  const [text, setText] = useState("");
  const [description, setDescription] = useState("");

  const { data } = useQuery<{ items: SavedQuestion[] }>({
    queryKey: ["saved"],
    queryFn: async () => (await api.get("/api/v1/saved")).data,
  });

  const add = useMutation({
    mutationFn: async () => api.post("/api/v1/saved", { text, description }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["saved"] });
      setText("");
      setDescription("");
    },
  });

  const del = useMutation({
    mutationFn: async (id: string) => api.delete(`/api/v1/saved/${id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["saved"] }),
  });

  const runQuestion = (q: SavedQuestion) => {
    reset();
    try {
      sessionStorage.setItem("kubecraft.pendingPrompt", q.text);
    } catch {
      // ignore — sessionStorage may be unavailable
    }
    navigate("/chat");
  };

  return (
    <div className="mx-auto max-w-4xl p-6">
      <header className="mb-4">
        <h1 className="text-xl font-semibold text-kubecraft-navy">Saved questions</h1>
        <p className="text-sm text-kubecraft-slate">
          Save reusable playbooks — pre-canned questions for routine cluster checks.
        </p>
      </header>

      <div className="card mb-6 p-4">
        <h2 className="mb-2 text-sm font-semibold text-kubecraft-ink">Save a new question</h2>
        <div className="flex flex-col gap-2">
          <input
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="Question text"
            className="rounded-md border border-kubecraft-slate/30 px-3 py-2 text-sm focus:border-kubecraft-accent focus:outline-none"
          />
          <input
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="Description (optional)"
            className="rounded-md border border-kubecraft-slate/30 px-3 py-2 text-sm focus:border-kubecraft-accent focus:outline-none"
          />
          <button
            type="button"
            onClick={() => text.trim() && add.mutate()}
            disabled={!text.trim() || add.isPending}
            className="btn btn-primary self-start"
          >
            <BookmarkPlus size={14} /> Save
          </button>
        </div>
      </div>

      {!data || data.items.length === 0 ? (
        <p className="text-sm text-kubecraft-slate">No saved questions yet.</p>
      ) : (
        <div className="card divide-y divide-kubecraft-slate/15">
          {data.items.map((q) => (
            <div key={q.id} className="flex items-start gap-3 px-4 py-3">
              <div className="flex-1">
                <div className="text-sm font-medium text-kubecraft-ink">{q.text}</div>
                {q.description && (
                  <div className="text-2xs text-kubecraft-slate">{q.description}</div>
                )}
              </div>
              <button
                type="button"
                onClick={() => runQuestion(q)}
                className="btn btn-ghost border border-kubecraft-slate/30"
                aria-label="Run question"
              >
                <Play size={12} /> Run
              </button>
              <button
                type="button"
                onClick={() => del.mutate(q.id)}
                className="btn btn-ghost text-kubecraft-danger"
                aria-label="Delete saved question"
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
