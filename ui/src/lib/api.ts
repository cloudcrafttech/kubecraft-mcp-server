import axios from "axios";

export const api = axios.create({
  baseURL: "/",
  timeout: 30_000,
});

// ── Wire types (mirror the Python pydantic models) ──────────────────

export type ConfigResponse = {
  instanceName: string | null;
  llmProvider: string;
  llmProviderDisplay: string | null;
  llmModel: string | null;
  providerConfigured: boolean;
  supportedProviders: string[];
  toolCount: number;
  version: string;
};

export type SessionSummary = {
  id: string;
  title: string;
  createdAt: number;
  updatedAt: number;
  scope: unknown | null;
};

export type ToolFile = {
  label: string;        // human label, e.g. "PDF" / "DOCX" / "Markdown"
  url: string;          // absolute root path, e.g. /api/v1/files/compliance/foo.pdf
  filename: string;     // display name in the download UI
  size?: number;        // bytes, optional
};

export type ToolInvocationWire = {
  id: string;
  name: string;
  arguments: Record<string, unknown>;
  status: "running" | "ok" | "error";
  outputText?: string;
  imageB64?: string;
  htmlB64?: string;
  files?: ToolFile[];
  error?: string;
};

export type SessionMessage = {
  id: string;
  role: "user" | "assistant";
  content: string;
  toolInvocations: ToolInvocationWire[];
  createdAt: number;
};

export type AuditEvent = {
  id: number;
  sessionId: string | null;
  toolName: string;
  arguments: Record<string, unknown>;
  durationMs: number;
  error: boolean;
  errorMessage: string | null;
  createdAt: number;
};

export type SavedQuestion = {
  id: string;
  text: string;
  description: string;
  createdAt: number;
};

export type Suggestion = {
  id: string;
  icon: string;
  text: string;
  hint: string;
};

export type Template = {
  id: string;
  category: string;
  title: string;
  prompt: string;
  tools: string[];
  icon: string;
  description: string;
  tags: string[];
};

export type TemplateCategory = {
  id: string;
  name: string;
  icon: string;
  description: string;
};

export type TemplatesResponse = {
  templates: Template[];
  categories: TemplateCategory[];
  counts: Record<string, number>;
};

export type ContextInfo = {
  name: string;
  cluster: string;
  user: string;
  namespace: string;
  active: boolean;
};

export type LicenseInfo = {
  valid: boolean;
  status: string;
  tier: string; // "trial" | "paid" | etc.
  email: string | null;
  daysRemaining: number | null;
  hardwareMatch: boolean;
  message: string;
};
