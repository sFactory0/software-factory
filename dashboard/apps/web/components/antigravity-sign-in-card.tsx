"use client";

import { useState } from "react";
import type { AntigravitySignIn } from "@dashboard/types";

export type AntigravityAction = (path: string, body?: Record<string, string>, method?: string) => Promise<boolean>;
const field = "w-full min-w-0 rounded-lg border border-hairline bg-canvas px-3 py-2 text-base sm:text-sm";
const button = "rounded-lg border border-hairline px-3 py-2 text-sm disabled:opacity-50 hover:bg-surface-card";

export function antigravityRankLabel(index: number): string {
  if (index === 0) return "Primary";
  if (index === 1) return "Secondary";
  if (index === 2) return "Tertiary";
  return `Account ${index + 1}`;
}

export function AntigravitySignInCard({ signIn, rank, isPrimary = true, busy, now, act }: {
  signIn: AntigravitySignIn; rank?: string; isPrimary?: boolean; busy: boolean; now: number; act: AntigravityAction;
}) {
  const [code, setCode] = useState("");
  const [name, setName] = useState(signIn.name);
  const [renaming, setRenaming] = useState(false);
  const [removing, setRemoving] = useState(false);
  const attempt = signIn.attempt;
  const active = !!attempt && ["starting", "waiting", "completing"].includes(attempt.status);
  const remaining = attempt ? Math.max(0, Math.ceil(attempt.expires_at - now / 1000)) : 0;
  const prefix = `/api/antigravity-admin/${encodeURIComponent(signIn.id)}`;

  return <section className="min-w-0 space-y-4 rounded-xl border border-hairline bg-surface-soft p-4" aria-label={signIn.name}>
    <div className="flex flex-wrap items-start justify-between gap-2">
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="break-words font-semibold">{signIn.name}</h3>
          {rank && <span className="rounded-md border border-hairline bg-canvas px-2 py-0.5 text-xs font-medium text-muted">{rank}</span>}
        </div>
        {signIn.email && <p className="break-words text-sm text-muted">{signIn.email}</p>}
      </div>
      <span className={`text-sm ${signIn.signed_in ? "text-success" : "text-muted"}`}>
        {signIn.signed_in ? "Signed in" : signIn.sign_in_required ? "Sign-in required" : "Not signed in"}
      </span>
    </div>
    {renaming ? <form className="flex flex-wrap gap-2" onSubmit={async (event) => {
      event.preventDefault();
      if (await act(`${prefix}/rename`, { name })) setRenaming(false);
    }}>
      <input className={field} aria-label={`Name for ${signIn.name}`} value={name} maxLength={80} required onChange={(event) => setName(event.target.value)} />
      <button className={button} disabled={busy} type="submit">Save name</button>
      <button className={button} type="button" onClick={() => setRenaming(false)}>Cancel rename</button>
    </form> : <div className="flex flex-wrap gap-2">
      <button className={button} disabled={busy || active} type="button" onClick={() => void act(`${prefix}/login`)}>
        {signIn.signed_in || signIn.sign_in_required ? "Sign in again" : "Sign in with Google"}
      </button>
      {!isPrimary && <button className={button} disabled={busy} type="button" onClick={() => void act(`${prefix}/primary`)}>Set primary</button>}
      <button className={button} disabled={busy} type="button" onClick={() => { setName(signIn.name); setRenaming(true); }}>Rename</button>
      <button className={button} disabled={busy} type="button" onClick={() => setRemoving(true)}>Remove</button>
    </div>}
    {removing && <div className="space-y-2 rounded-lg border border-hairline p-3">
      <p className="text-sm">Remove this sign-in from Factory? Future launches and host operations will stop using it. Google authorization is not revoked.</p>
      <div className="flex flex-wrap gap-2">
        <button className={button} disabled={busy} type="button" onClick={() => void act(prefix, undefined, "DELETE")}>Remove from Factory</button>
        <button className={button} type="button" onClick={() => setRemoving(false)}>Keep sign-in</button>
      </div>
    </div>}
    {active && <div className="space-y-3 rounded-lg border border-hairline p-3">
      <p role="status" className="text-sm">{attempt.status === "starting" ? "Preparing Google sign-in…" : attempt.status === "completing" ? "Verifying Google sign-in…" : "Waiting for your Google authorization"} · {Math.floor(remaining / 60)}:{String(remaining % 60).padStart(2, "0")} remaining</p>
      {attempt.status === "waiting" && attempt.authorization_url && <>
        <a href={attempt.authorization_url} target="_blank" rel="noopener noreferrer" referrerPolicy="no-referrer" className="inline-block text-sm text-primary-active underline">Open Google sign-in</a>
        <form className="space-y-2" onSubmit={async (event) => {
          event.preventDefault();
          if (await act(`${prefix}/login/${attempt.id}/complete`, { code })) setCode("");
        }}>
          <label htmlFor={`agy-code-${signIn.id}`} className="block text-sm">Authorization code or final browser URL</label>
          <input id={`agy-code-${signIn.id}`} className={field} type="password" value={code} maxLength={8192} autoComplete="off" spellCheck={false} required onChange={(event) => setCode(event.target.value)} />
          <button className={button} disabled={busy || !code.trim() || remaining === 0} type="submit">Complete sign-in</button>
        </form>
      </>}
      <button className={button} disabled={busy} type="button" onClick={() => { setCode(""); void act(`${prefix}/login/${attempt.id}/cancel`); }}>Cancel login</button>
    </div>}
    {attempt?.error && <p role="alert" className="break-words text-sm text-error">{attempt.error}</p>}
    {attempt && !active && <p role="status" className="text-sm text-muted">Last login: {attempt.status}</p>}
    <p className="break-all text-xs text-muted">Provider: {signIn.instance_id}</p>
  </section>;
}
