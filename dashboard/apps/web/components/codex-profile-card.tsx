"use client";

import { useEffect, useRef, useState } from "react";
import type { CodexProfileView } from "@dashboard/types";
import { Check, Copy } from "lucide-react";
import { copyToClipboard, formatDate } from "@/lib/format";

export function CodexProfileCard({ row, busy, now, act }: {
  row: CodexProfileView; busy: boolean; now: number;
  act: (path: string) => Promise<void>;
}) {
  const [copied, setCopied] = useState(false);
  const [copyError, setCopyError] = useState(false);
  const copyTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    return () => {
      if (copyTimerRef.current) clearTimeout(copyTimerRef.current);
    };
  }, []);

  const attempt = row.attempt;
  const pending = attempt?.status === "starting" || attempt?.status === "pending";
  const saving = attempt?.status === "saving";
  const inProgress = pending || saving;
  const seconds = attempt ? Math.max(0, Math.ceil((Date.parse(attempt.expires_at) - now) / 1000)) : 0;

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

  return <section className="rounded-xl border border-hairline bg-surface-soft p-4 sm:p-5 space-y-4 min-w-0">
    <div className="flex justify-between gap-3">
      <div className="min-w-0"><h2 className="text-lg font-semibold">Codex {row.profile}</h2><p className="text-sm text-muted capitalize">{row.role}</p></div>
      <span className="text-xs self-start rounded-full bg-canvas border border-hairline px-2.5 py-1 flex-shrink-0">{row.state}</span>
    </div>
    <dl className="text-sm space-y-2">
      <div><dt className="text-muted">Saved account</dt><dd className="break-all">{row.account ?? "Unknown"}</dd></div>
      <div><dt className="text-muted">Credentials</dt><dd>{row.saved_login ? "Saved sign-in · validity not checked" : "No saved sign-in"}</dd></div>
      <div><dt className="text-muted">Last successful login</dt><dd>{row.last_login_at ? formatDate(row.last_login_at) : "Unknown"}</dd></div>
      {row.owner && <div><dt className="text-muted">In use by</dt><dd className="break-words">{row.owner}</dd></div>}
    </dl>
    {attempt && <div className="border-t border-hairline pt-4 space-y-3" aria-live="polite">
      <p className="text-sm font-medium">Latest login: {attempt.status === "succeeded" ? "Sign-in saved" : attempt.status}</p>
      {attempt.error && <p role="alert" className="text-sm text-error break-words">{attempt.error}</p>}
      {saving && <p className="text-sm text-muted">Saving ChatGPT sign-in…</p>}
      {pending && <>
        <p className="text-sm text-muted">{attempt.user_code ? `Complete sign-in within ${Math.floor(seconds / 60)}m ${seconds % 60}s.` : "Preparing OpenAI sign-in…"}</p>
        {attempt.verification_url && attempt.user_code && <>
          <a href={attempt.verification_url} target="_blank" rel="noopener noreferrer" className="inline-flex text-sm text-primary-active underline underline-offset-4">Open OpenAI sign-in ↗</a>
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg bg-canvas border border-hairline p-3">
            <code className="font-mono text-lg tracking-wider select-all">{attempt.user_code}</code>
            <button type="button" className="inline-flex items-center gap-1.5 rounded-md border border-hairline bg-surface-soft hover:bg-surface-card px-2.5 py-1.5 text-xs font-medium text-ink transition-colors" onClick={() => void handleCopyCode(attempt.user_code!)}>
              {copied ? <><Check className="w-3.5 h-3.5 text-success" /><span>Copied</span></> : <><Copy className="w-3.5 h-3.5" /><span>Copy code</span></>}
            </button>
          </div>
          {copyError && <p className="text-xs text-muted">Select and copy the code above.</p>}
          <p className="text-xs text-muted">Sign in on OpenAI’s page and enter this code. You can leave this page and return to the same attempt.</p>
        </>}
        <button disabled={busy} onClick={() => void act(`${row.profile}/login/${attempt.id}/cancel`)} className="w-full sm:w-auto rounded-lg border border-hairline bg-canvas hover:bg-surface-card px-3 py-2.5 sm:py-2 text-sm disabled:opacity-50">Cancel login for {row.profile}</button>
      </>}
    </div>}
    {!inProgress && <button disabled={busy || row.state !== "available"}
      onClick={() => void act(`${row.profile}/login`)}
      className="w-full sm:w-auto rounded-lg bg-primary hover:bg-primary-active text-on-primary px-4 py-2.5 sm:py-2 text-sm font-medium transition-colors disabled:opacity-50">
      {row.saved_login ? "Re-login" : "Login"} to {row.profile}
    </button>}
    {row.state !== "available" && !inProgress && <p className="text-xs text-muted">Login is unavailable until this profile is free.</p>}
  </section>;
}

