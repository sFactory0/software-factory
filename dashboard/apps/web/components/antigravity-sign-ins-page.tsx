"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { AntigravitySignInsSchema, type AntigravitySignIn } from "@dashboard/types";
import { AntigravitySignInCard, antigravityRankLabel, type AntigravityAction } from "@/components/antigravity-sign-in-card";
import { useSearchQuery } from "@/components/search-query";
import { extractApiError } from "@/lib/format";

export function AntigravitySignInsPage() {
  const { searchQuery } = useSearchQuery();
  const [signIns, setSignIns] = useState<AntigravitySignIn[] | null>(null);
  const [error, setError] = useState("");
  const [loadError, setLoadError] = useState("");
  const [busy, setBusy] = useState(false);
  const [name, setName] = useState("");
  const [now, setNow] = useState(() => Date.now());
  const sequence = useRef(0);
  const mounted = useRef(false);
  const actionPending = useRef(false);
  const loading = useRef(false);

  const load = useCallback(async (signal?: AbortSignal) => {
    const request = ++sequence.current;
    loading.current = true;
    try {
      const response = await fetch("/api/antigravity-admin", { cache: "no-store", signal });
      if (!response.ok) throw new Error((await extractApiError(response)).message);
      const result = AntigravitySignInsSchema.parse(await response.json());
      if (mounted.current && request === sequence.current) { setSignIns(result.accounts); setLoadError(""); }
    } catch (err) {
      if (mounted.current && !signal?.aborted && request === sequence.current) {
        setLoadError(err instanceof Error ? err.message : "Antigravity Sign-ins unavailable.");
      }
    } finally {
      if (request === sequence.current) loading.current = false;
    }
  }, []);

  useEffect(() => {
    mounted.current = true;
    const controller = new AbortController();
    const initial = setTimeout(() => void load(controller.signal), 0);
    const polling = setInterval(() => { if (!actionPending.current && !loading.current) void load(controller.signal); }, 3000);
    const clock = setInterval(() => setNow(Date.now()), 1000);
    return () => { mounted.current = false; controller.abort(); clearTimeout(initial); clearInterval(polling); clearInterval(clock); };
  }, [load]);

  const act: AntigravityAction = async (path, body, method = "POST") => {
    if (actionPending.current) return false;
    actionPending.current = true;
    setBusy(true); setError("");
    try {
      const response = await fetch(path, { method, headers: { "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : undefined });
      if (!response.ok) throw new Error((await extractApiError(response)).message);
      await load();
      return true;
    } catch (err) {
      if (mounted.current) setError(err instanceof Error ? err.message : "Antigravity Sign-in update failed.");
      return false;
    } finally {
      actionPending.current = false;
      if (mounted.current) setBusy(false);
    }
  };

  const filtered = signIns
    ?.map((signIn, index) => ({ signIn, index }))
    .filter(({ signIn }) => `${signIn.name} ${signIn.email ?? ""}`.toLowerCase().includes(searchQuery.toLowerCase()));
  return <div className="space-y-5">
    <section className="space-y-3 rounded-xl border border-hairline bg-surface-soft p-4 sm:p-5">
      <h2 className="text-xl font-semibold">Antigravity Sign-ins</h2>
      <p className="text-sm text-muted">Save Google sign-ins shared by new T3 sandboxes and Factory operations across all Modal Profiles.</p>
      <p className="text-sm text-muted">Open Google sign-in, authorize Antigravity, and paste the authorization code or final browser URL back here.</p>
      <form className="flex flex-wrap items-end gap-2" onSubmit={async (event) => {
        event.preventDefault();
        if (await act("/api/antigravity-admin", { name })) setName("");
      }}>
        <label className="flex-1 min-w-0 text-sm">Sign-in name
          <input className="mt-1 block w-full rounded-lg border border-hairline bg-canvas px-3 py-2 text-base sm:text-sm" value={name} maxLength={80} required placeholder="e.g. Personal" onChange={(event) => setName(event.target.value)} />
        </label>
        <button className="rounded-lg bg-primary px-4 py-2 text-sm font-semibold text-on-primary disabled:opacity-50" disabled={busy || !name.trim()} type="submit">Add sign-in</button>
        <button className="rounded-lg border border-hairline px-3 py-2 text-sm disabled:opacity-50" disabled={busy} type="button" onClick={() => { setError(""); void load(); }}>Refresh</button>
      </form>
      <Link className="inline-block text-sm text-primary-active underline" href="/quotas">View quota status</Link>
    </section>
    {(error || loadError) && <p role="alert" className="break-words rounded-lg border border-error p-3 text-error">{error || loadError}</p>}
    {!signIns && !error && !loadError && <p role="status" className="text-muted">Loading Antigravity Sign-ins…</p>}
    {signIns?.length === 0 && <p className="text-muted">No saved Antigravity sign-ins. Add a sign-in, then authorize it with Google.</p>}
    <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
      {filtered?.map(({ signIn, index }) => (
        <AntigravitySignInCard key={signIn.id} signIn={signIn} rank={antigravityRankLabel(index)} isPrimary={index === 0} busy={busy} now={now} act={act} />
      ))}
    </div>
  </div>;
}
