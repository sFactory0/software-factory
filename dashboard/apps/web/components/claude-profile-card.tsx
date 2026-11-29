"use client";

import { useState } from "react";
import type { ClaudeProfileView } from "@dashboard/types";
import { ProviderProfileCardFrame } from "@/components/provider-profile-card";

export function ClaudeProfileCard({
  row,
  busy,
  now,
  act,
}: {
  row: ClaudeProfileView;
  busy: boolean;
  now: number;
  act: (path: string, extraBody?: Record<string, unknown>) => Promise<unknown>;
}) {
  const [codeState, setCodeState] = useState<{ attemptId: string; value: string }>({
    attemptId: row.attempt?.id ?? "",
    value: "",
  });
  const attemptId = row.attempt?.id ?? "";
  const code = codeState.attemptId === attemptId ? codeState.value : "";

  return (
    <ProviderProfileCardFrame
      providerLabel="Claude"
      savingLabel="Saving Anthropic sign-in…"
      row={row}
      busy={busy}
      act={act}
      onStartLogin={() => void act(`${row.profile}/login`)}
      renderPending={(attempt) => {
        const seconds = Math.max(0, Math.ceil((Date.parse(attempt.expires_at) - now) / 1000));
        return (
          <>
            <p className="text-sm text-muted">
              {attempt.authorization_url
                ? `Complete sign-in within ${Math.floor(seconds / 60)}m ${seconds % 60}s.`
                : "Preparing Anthropic sign-in…"}
            </p>
            {attempt.authorization_url && (
              <>
                <a
                  href={attempt.authorization_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex text-sm text-primary-active underline underline-offset-4"
                >
                  Open Anthropic sign-in ↗
                </a>
                <p className="text-xs text-muted">
                  Sign in on Anthropic’s page, copy the code#state shown there, and paste it below.
                  You can leave this page and return to the same attempt.
                </p>
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    const trimmed = code.trim();
                    if (!trimmed) return;
                    void act(`${row.profile}/login/${attempt.id}/complete`, { code: trimmed }).then(
                      (ok) => {
                        if (ok) {
                          setCodeState({ attemptId: attempt.id, value: "" });
                        }
                      },
                    );
                  }}
                  className="space-y-2"
                >
                  <input
                    type="text"
                    aria-label={`Authorization code for ${row.profile}`}
                    placeholder="Paste authorization code (code#state)"
                    value={code}
                    onChange={(e) => setCodeState({ attemptId: attempt.id, value: e.target.value })}
                    className="w-full rounded-lg border border-hairline bg-canvas px-3 py-2 text-sm font-mono text-ink focus:outline-none focus:ring-2 focus:ring-primary/30"
                  />
                  <button
                    type="submit"
                    disabled={busy || !code.trim()}
                    className="w-full sm:w-auto rounded-lg bg-primary hover:bg-primary-active px-3 py-2.5 sm:py-2 text-sm font-medium text-on-primary transition-colors disabled:opacity-50"
                  >
                    Complete login for {row.profile}
                  </button>
                </form>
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
