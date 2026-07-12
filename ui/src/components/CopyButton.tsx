import { Check, Copy } from "lucide-react";
import { useCopy } from "@/lib/copy";

/**
 * Compact copy-to-clipboard button. Shows a checkmark for ~1.5s after copy.
 *
 * `getText` is a getter (not a string) so consumers can defer reading until
 * the click, which matters when the source is a streaming buffer.
 */
export function CopyButton({
  getText,
  label = "Copy",
  size = 12,
  className = "",
  title,
}: {
  getText: () => string;
  label?: string;
  size?: number;
  className?: string;
  title?: string;
}) {
  const [copy, justCopied] = useCopy();

  return (
    <button
      type="button"
      onClick={() => copy(getText())}
      className={`btn btn-ghost ${className}`}
      title={title || label}
      aria-label={label}
    >
      {justCopied ? <Check size={size} className="text-kubecraft-success" /> : <Copy size={size} />}
      <span className="text-2xs">{justCopied ? "Copied" : label}</span>
    </button>
  );
}
