import * as Lucide from "lucide-react";

/**
 * Resolves a lucide-react icon by string name, falling back to Sparkles.
 * Used by templates, suggestions, and any backend-supplied icon name.
 */
export function iconFor(name: string | undefined, size: number = 16): React.ReactElement {
  const Cmp = (Lucide as unknown as Record<string, React.ComponentType<{ size?: number }>>)[
    name || "Sparkles"
  ];
  if (!Cmp) return <Lucide.Sparkles size={size} />;
  return <Cmp size={size} />;
}
