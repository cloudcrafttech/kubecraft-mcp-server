import { NavLink } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  BookmarkPlus,
  BookOpenCheck,
  History,
  Lightbulb,
  MessagesSquare,
  Server,
  Settings,
  ShieldCheck,
} from "lucide-react";
import { api, type ConfigResponse, type ContextInfo, type LicenseInfo } from "@/lib/api";
import { ContextPicker } from "./ContextPicker";

export function Header() {
  const { data: cfg } = useQuery<ConfigResponse>({
    queryKey: ["config"],
    queryFn: async () => (await api.get<ConfigResponse>("/api/v1/config")).data,
    staleTime: 60_000,
  });

  const { data: ctx } = useQuery<{ contexts: ContextInfo[] }>({
    queryKey: ["contexts"],
    queryFn: async () => (await api.get("/api/v1/contexts")).data,
    staleTime: 30_000,
  });

  const { data: license } = useQuery<LicenseInfo>({
    queryKey: ["license"],
    queryFn: async () => (await api.get<LicenseInfo>("/api/v1/license")).data,
    staleTime: 60_000,
    retry: false,
  });

  const activeContext = ctx?.contexts.find((c) => c.active)?.name;

  return (
    <header className="sticky top-0 z-20 border-b border-kubecraft-slate/25 bg-white/85 backdrop-blur">
      <div className="flex w-full items-center gap-6 px-6 py-2.5">
        <a href="/" className="flex items-center gap-2.5 font-semibold text-kubecraft-navy">
          <Logo />
          <div className="leading-tight">
            <div className="font-display text-[15px]">KubeCraft</div>
            <div className="text-2xs font-normal text-kubecraft-slate">
              AI Kubernetes operator{cfg?.toolCount ? ` · ${cfg.toolCount} tools` : ""}
            </div>
          </div>
        </a>

        <nav aria-label="primary" className="flex gap-1 text-sm">
          <NavItem to="/chat"      icon={<MessagesSquare size={14} />}>Chat</NavItem>
          <NavItem to="/templates" icon={<Lightbulb size={14} />}>Templates</NavItem>
          <NavItem to="/saved"     icon={<BookmarkPlus size={14} />}>Saved</NavItem>
          <NavItem to="/history"   icon={<History size={14} />}>History</NavItem>
          <NavItem to="/audit"    icon={<BookOpenCheck size={14} />}>Audit</NavItem>
          <NavItem to="/settings" icon={<Settings size={14} />}>Settings</NavItem>
        </nav>

        <div className="ml-auto flex items-center gap-2 text-2xs text-kubecraft-slate">
          <ContextPicker activeContext={activeContext} contexts={ctx?.contexts || []} />
          {cfg?.instanceName && <InstanceNameBadge name={cfg.instanceName} />}
          {cfg?.llmProviderDisplay && (
            <ProviderBadge name={cfg.llmProviderDisplay} configured={cfg.providerConfigured} />
          )}
          {cfg?.providerConfigured && (
            <span
              title={`Grounded by ${cfg.llmModel || "LLM"}`}
              className="badge bg-kubecraft-success/10 text-kubecraft-success"
            >
              <ShieldCheck size={11} /> Grounded
            </span>
          )}
          {license && <LicenseBadge license={license} />}
        </div>
      </div>
    </header>
  );
}

function NavItem({
  to,
  icon,
  children,
}: {
  to: string;
  icon: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <NavLink
      to={to}
      className={({ isActive }) =>
        `nav-link ${isActive ? "nav-link-active" : "nav-link-idle"}`
      }
    >
      <span aria-hidden>{icon}</span>
      <span>{children}</span>
    </NavLink>
  );
}

function InstanceNameBadge({ name }: { name: string }) {
  return (
    <span className="badge bg-kubecraft-navy text-white" title={`Instance — ${name}`}>
      <Server size={11} /> {name}
    </span>
  );
}

function ProviderBadge({ name, configured }: { name: string; configured: boolean }) {
  return (
    <span
      className="badge border border-kubecraft-slate/30 bg-white text-kubecraft-steel"
      title={configured ? "Provider configured" : "Provider not configured"}
    >
      <span
        className={`h-1.5 w-1.5 rounded-full ${
          configured ? "bg-kubecraft-accent" : "bg-kubecraft-warning"
        }`}
        aria-hidden
      />
      {name}
    </span>
  );
}

function LicenseBadge({ license }: { license: LicenseInfo }) {
  const tone = license.valid
    ? "bg-kubecraft-accent/10 text-kubecraft-accent"
    : "bg-kubecraft-warning/10 text-kubecraft-warning";
  return (
    <span className={`badge ${tone}`} title={license.message || license.status}>
      {license.tier} · {license.valid ? "ok" : "issue"}
    </span>
  );
}

function Logo() {
  return (
    <span
      className="inline-flex h-8 w-8 items-center justify-center rounded-lg bg-kubecraft-navy text-white shadow-sm"
      aria-hidden
    >
      <svg viewBox="0 0 24 24" width="20" height="20" fill="none" strokeLinecap="round" strokeLinejoin="round">
        {/* Hex K8s wheel + chat bubble overlay */}
        <path d="M12 2 L20.5 6.5 L20.5 17.5 L12 22 L3.5 17.5 L3.5 6.5 Z" stroke="currentColor" strokeWidth="1.4" />
        <circle cx="12" cy="12" r="3.2" fill="#1FBFBC" />
      </svg>
    </span>
  );
}
