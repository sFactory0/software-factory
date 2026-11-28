"use client";

import { useState } from "react";
import type { CodexProfileView } from "@dashboard/types";
import { formatDate } from "@/lib/format";

export function CodexProfileCard({ row, busy, now, act }: {
  row: CodexProfileView; busy: boolean; now: number;
  act: (path: string) => Promise<void>;
}) {
  const [copyError, setCopyError] = useState(false);
  const attempt = row.attempt;
  const pending = attempt?.status === "starting" || attempt?.status === "pending";
  const seconds = attempt ? Math.max(0, Math.ceil((Date.parse(attempt.expires_at) - now) / 1000)) : 0;
  return <section className="rounded-xl border border-hairline bg-surface-soft p-5 space-y-4">
    <div className="flex justify-between gap-3">
      <div><h2 className="text-lg font-semibold">Codex {row.profile}</h2><p className="text-sm text-muted capitalize">{row.role}</p></div>
      <span className="text-xs self-start rounded-full bg-canvas border border-hairline px-2.5 py-1">{row.state}</span>
    </div>
    <dl className="text-sm space-y-2">
      <div><dt className="text-muted">Saved account</dt><dd className="break-all">{row.account ?? "Unknown"}</dd></div>
      <div><dt className="text-muted">Credentials</dt><dd>{row.saved_login ? "Saved sign-in · validity not checked" : "No saved sign-in"}</dd></div>
      <div><dt className="text-muted">Last successful login</dt><dd>{row.last_login_at ? formatDate(row.last_login_at) : "Unknown"}</dd></div>
      {row.owner && <div><dt className="text-muted">In use by</dt><dd>{row.owner}</dd></div>}
    </dl>
    {attempt && <div className="border-t border-hairline pt-4 space-y-3" aria-live="polite">
      <p className="text-sm font-medium">Latest login: {attempt.status === "succeeded" ? "Sign-in saved" : attempt.status}</p>
      {attempt.error && <p role="alert" className="text-sm text-danger">{attempt.error}</p>}
      {pending && <>
        <p className="text-sm text-muted">{attempt.user_code ? `Complete sign-in within ${Math.floor(seconds / 60)}m ${seconds % 60}s.` : "Preparing OpenAI sign-in…"}</p>
        {attempt.verification_url && attempt.user_code && <>
          <a href={attempt.verification_url} target="_blank" rel="noopener noreferrer" className="inline-flex text-sm text-primary-active underline underline-offset-4">Open OpenAI sign-in ↗</a>
          <div className="flex flex-wrap items-center gap-3 rounded-lg bg-canvas border border-hairline p-3">
            <code className="font-mono text-lg tracking-wider select-all">{attempt.user_code}</code>
            <button type="button" className="text-sm underline" onClick={async () => {
              try { await navigator.clipboard.writeText(attempt.user_code!); setCopyError(false); }
              catch { setCopyError(true); }
            }}>Copy code</button>
          </div>
          {copyError && <p className="text-xs text-muted">Select and copy the code above.</p>}
          <p className="text-xs text-muted">Sign in on OpenAI’s page and enter this code. You can leave this page and return to the same attempt.</p>
        </>}
        <button disabled={busy} onClick={() => void act(`${row.profile}/login/${attempt.id}/cancel`)} className="rounded-lg border border-hairline px-3 py-2 text-sm disabled:opacity-50">Cancel login for {row.profile}</button>
      </>}
    </div>}
    {!pending && <button disabled={busy || row.state !== "available"}
      onClick={() => void act(`${row.profile}/login`)}
      className="rounded-lg bg-primary text-on-primary px-4 py-2 text-sm font-medium disabled:opacity-50">
      {row.saved_login ? "Re-login" : "Login"} to {row.profile}
    </button>}
    {row.state !== "available" && !pending && <p className="text-xs text-muted">Login is unavailable until this profile is free.</p>}
  </section>;
}

