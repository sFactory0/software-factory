"use client";

import { useEffect, useRef, useState } from "react";
import type { CodexProfileView } from "@dashboard/types";
import { Check, Copy } from "lucide-react";
import { ProviderProfileCardFrame } from "@/components/provider-profile-card";
import { copyToClipboard } from "@/lib/format";

export function CodexProfileCard({
  row,
  busy,
  now,
  act,
}: {
  row: CodexProfileView;
  busy: boolean;
  now: number;
  act: (path: string) => Promise<unknown>;
}) {
  const [copied, setCopied] = useState(false);
  const [copyError, setCopyError] = useState(false);
  const copyTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    return () => {
      if (copyTimerRef.current) clearTimeout(copyTimerRef.current);
    };
  }, []);

  async function handleCopyCode(code: string) {
    const ok = await copyToClipboard(code);
    if (!ok) {
      setCopied(false);
      setCopyError(true);
      return;
    }
    setCopyError(false);
    setCopied(true);
    if (copyTimerRef.current) clearTimeout(copyTimerRef.current);
    copyTimerRef.current = setTimeout(() => setCopied(false), 1500);
  }

  return (
    <ProviderProfileCardFrame
      providerLabel="Codex"
      savingLabel="Saving ChatGPT sign-in…"
      row={row}
      busy={busy}
      act={act}
      onStartLogin={() => void act(`${row.profile}/login`)}
      renderPending={(attempt) => {
        const seconds = Math.max(0, Math.ceil((Date.parse(attempt.expires_at) - now) / 1000));
        return (
          <>
            <p className="text-sm text-muted">
              {attempt.user_code
                ? `Complete sign-in within ${Math.floor(seconds / 60)}m ${seconds % 60}s.`
                : "Preparing OpenAI sign-in…"}
            </p>
            {attempt.verification_url && attempt.user_code && (
              <>
                <a
                  href={attempt.verification_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex text-sm text-primary-active underline underline-offset-4"
                >
                  Open OpenAI sign-in ↗
                </a>
                <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg bg-canvas border border-hairline p-3">
                  <code className="font-mono text-lg tracking-wider select-all">
                    {attempt.user_code}
                  </code>
                  <button
                    type="button"
                    className="inline-flex items-center gap-1.5 rounded-md border border-hairline bg-surface-soft hover:bg-surface-card px-2.5 py-1.5 text-xs font-medium text-ink transition-colors"
                    onClick={() => void handleCopyCode(attempt.user_code!)}
                  >
                    {copied ? (
                      <>
                        <Check className="w-3.5 h-3.5 text-success" />
                        <span>Copied</span>
                      </>
                    ) : (
                      <>
                        <Copy className="w-3.5 h-3.5" />
                        <span>Copy code</span>
                      </>
                    )}
                  </button>
                </div>
                {copyError && <p className="text-xs text-muted">Select and copy the code above.</p>}
                <p className="text-xs text-muted">
                  Sign in on OpenAI’s page and enter this code. You can leave this page and return
                  to the same attempt.
                </p>
              </>
            )}
            <button
              type="button"
              disabled={busy}
              onClick={() => void act(`${row.profile}/login/${attempt.id}/cancel`)}
              className="w-full sm:w-auto rounded-lg border border-hairline bg-canvas hover:bg-surface-card px-3 py-2.5 sm:py-2 text-sm disabled:opacity-50"
            >
              Cancel login for {row.profile}
            </button>
          </>
        );
      }}
    />
  );
}
