import { useCallback, useState } from "react";

/**
 * Returns ([copy, justCopied]).
 *
 * `copy(text)` writes to the clipboard and flips `justCopied` to true for ~1.5s,
 * which lets components show a transient "Copied!" affordance without managing
 * timeouts themselves.
 */
export function useCopy(): [(text: string) => Promise<void>, boolean] {
  const [justCopied, setJustCopied] = useState(false);

  const copy = useCallback(async (text: string) => {
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
      } else {
        // Fallback for non-secure contexts (rare in production, but present in some dev setups)
        const ta = document.createElement("textarea");
        ta.value = text;
        ta.style.position = "fixed";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.select();
        try {
          document.execCommand("copy");
        } finally {
          document.body.removeChild(ta);
        }
      }
      setJustCopied(true);
      window.setTimeout(() => setJustCopied(false), 1500);
    } catch {
      // swallow — the UI will show no confirmation, but at least we don't crash
    }
  }, []);

  return [copy, justCopied];
}
