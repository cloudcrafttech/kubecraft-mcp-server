import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, KeyRound, RefreshCw } from "lucide-react";
import { api, type ConfigResponse, type LicenseInfo } from "@/lib/api";

type ToolListResponse = {
  tools: { name: string; title: string; description: string }[];
  count: number;
};

export function SettingsPage() {
  const qc = useQueryClient();

  const { data: cfg } = useQuery<ConfigResponse>({
    queryKey: ["config"],
    queryFn: async () => (await api.get<ConfigResponse>("/api/v1/config")).data,
  });

  const { data: license } = useQuery<LicenseInfo>({
    queryKey: ["license"],
    queryFn: async () => (await api.get<LicenseInfo>("/api/v1/license")).data,
    retry: false,
  });

  const { data: toolsData } = useQuery<ToolListResponse>({
    queryKey: ["tools"],
    queryFn: async () => (await api.get<ToolListResponse>("/api/v1/tools")).data,
  });

  const [email, setEmail] = useState("");
  const [licenseKey, setLicenseKey] = useState("");

  const register = useMutation({
    mutationFn: async () =>
      api.post("/api/v1/license/register", {
        email,
        licenseKey: licenseKey || null,
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["license"] });
    },
  });

  return (
    <div className="mx-auto max-w-4xl space-y-6 p-6">
      <header>
        <h1 className="text-xl font-semibold text-kubecraft-navy">Settings</h1>
        <p className="text-sm text-kubecraft-slate">
          Provider configuration is set via environment variables; license is editable here.
        </p>
      </header>

      {/* Provider */}
      <section className="card p-4">
        <h2 className="mb-3 text-sm font-semibold text-kubecraft-ink">LLM provider</h2>
        <dl className="grid grid-cols-[140px_1fr] gap-y-2 text-sm">
          <dt className="text-kubecraft-slate">Provider</dt>
          <dd className="font-mono text-kubecraft-ink">{cfg?.llmProvider || "—"}</dd>
          <dt className="text-kubecraft-slate">Model</dt>
          <dd className="font-mono text-kubecraft-ink">{cfg?.llmModel || "—"}</dd>
          <dt className="text-kubecraft-slate">Configured</dt>
          <dd>
            {cfg?.providerConfigured ? (
              <span className="inline-flex items-center gap-1 text-kubecraft-success">
                <CheckCircle2 size={12} /> Yes
              </span>
            ) : (
              <span className="text-kubecraft-warning">
                No — set the provider's API key env var
              </span>
            )}
          </dd>
          <dt className="text-kubecraft-slate">Supported</dt>
          <dd className="text-kubecraft-steel">
            {(cfg?.supportedProviders || []).join(", ")}
          </dd>
        </dl>
        <p className="mt-3 rounded-md bg-kubecraft-mist/60 p-3 text-xs text-kubecraft-steel">
          To switch providers, set <code className="font-mono">KUBECRAFT_LLM_PROVIDER</code>
          {" "}(<code>anthropic</code> | <code>openai</code> | <code>azure-openai</code>) and the matching API key
          (<code>ANTHROPIC_API_KEY</code> / <code>OPENAI_API_KEY</code> / <code>AZURE_OPENAI_KEY</code> +
          {" "}<code>AZURE_OPENAI_ENDPOINT</code> + <code>AZURE_OPENAI_DEPLOYMENT</code>), then restart the container.
        </p>
      </section>

      {/* License */}
      <section className="card p-4">
        <h2 className="mb-3 text-sm font-semibold text-kubecraft-ink">License</h2>
        <dl className="grid grid-cols-[140px_1fr] gap-y-2 text-sm">
          <dt className="text-kubecraft-slate">Status</dt>
          <dd className="text-kubecraft-ink">{license?.status || "—"}</dd>
          <dt className="text-kubecraft-slate">Tier</dt>
          <dd className="font-mono text-kubecraft-ink">{license?.tier || "—"}</dd>
          {license?.email && (
            <>
              <dt className="text-kubecraft-slate">Email</dt>
              <dd className="text-kubecraft-ink">{license.email}</dd>
            </>
          )}
        </dl>

        <div className="mt-4 grid grid-cols-1 gap-2 sm:grid-cols-2">
          <input
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="Email (required)"
            className="rounded-md border border-kubecraft-slate/30 px-3 py-2 text-sm focus:border-kubecraft-accent focus:outline-none"
          />
          <input
            value={licenseKey}
            onChange={(e) => setLicenseKey(e.target.value)}
            placeholder="License key (leave blank to start trial)"
            className="rounded-md border border-kubecraft-slate/30 px-3 py-2 text-sm focus:border-kubecraft-accent focus:outline-none"
          />
        </div>
        <button
          type="button"
          onClick={() => email && register.mutate()}
          disabled={!email || register.isPending}
          className="btn btn-primary mt-3"
        >
          <KeyRound size={14} />
          {register.isPending ? "Registering…" : "Register license"}
        </button>
        {register.error && (
          <p className="mt-2 text-xs text-kubecraft-danger">
            {(register.error as Error).message}
          </p>
        )}
      </section>

      {/* Tool inventory */}
      <section className="card p-4">
        <h2 className="mb-3 flex items-center gap-2 text-sm font-semibold text-kubecraft-ink">
          Tool inventory{" "}
          <span className="badge bg-kubecraft-mist text-kubecraft-steel">
            {toolsData?.count ?? 0}
          </span>
          <button
            type="button"
            onClick={() => qc.invalidateQueries({ queryKey: ["tools"] })}
            className="btn btn-ghost ml-auto"
            aria-label="Refresh tool list"
          >
            <RefreshCw size={12} />
          </button>
        </h2>
        <div className="scrollbar-thin max-h-[400px] overflow-y-auto rounded-md border border-kubecraft-slate/15">
          <table className="w-full text-xs">
            <thead className="sticky top-0 bg-kubecraft-mist text-left">
              <tr>
                <th className="px-3 py-2 font-semibold">Tool</th>
                <th className="px-3 py-2 font-semibold">Description</th>
              </tr>
            </thead>
            <tbody>
              {(toolsData?.tools || []).map((t) => (
                <tr key={t.name} className="border-t border-kubecraft-slate/15">
                  <td className="px-3 py-2 font-mono font-semibold text-kubecraft-ink">{t.name}</td>
                  <td className="px-3 py-2 text-kubecraft-steel">{t.description}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
