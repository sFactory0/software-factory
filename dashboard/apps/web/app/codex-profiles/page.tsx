"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import type { CodexProfilePool } from "@dashboard/types";
import { CodexProfileCard } from "@/components/codex-profile-card";
import { useDashboard } from "@/components/dashboard-provider";
import { extractApiError } from "@/lib/format";

export default function CodexProfilesPage() {
  const { selectedProfile, searchQuery, profiles } = useDashboard();
  const [testing, setTesting] = useState(false);
  const chooseProfile = selectedProfile === "all" && profiles.length > 0;
  const targetProfile = selectedProfile === "all" ? null : selectedProfile || null;
  const scopeKey = JSON.stringify([chooseProfile ? "choose" : targetProfile, testing]);
  const currentKey = useRef(scopeKey);
  const [result, setResult] = useState<{ key: string; pool: CodexProfilePool } | null>(null);
  const [error, setError] = useState<{ key: string; message: string } | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [now, setNow] = useState(() => Date.now());
  const pool = result?.key === scopeKey ? result.pool : null;

  const load = useCallback(async (signal?: AbortSignal) => {
    if (chooseProfile) return;
    const query = new URLSearchParams({ testing: String(testing) });
    if (targetProfile) query.set("profile", targetProfile);
    try {
      const response = await fetch(`/api/codex-admin?${query}`, { cache: "no-store", signal });
      if (!response.ok) throw new Error((await extractApiError(response)).message);
      const data: CodexProfilePool = await response.json();
      if (!signal?.aborted && currentKey.current === scopeKey) {
        setResult({ key: scopeKey, pool: data });
        setError(null);
      }
    } catch (err) {
      if (!signal?.aborted && currentKey.current === scopeKey)
        setError({ key: scopeKey, message: err instanceof Error ? err.message : "Codex profiles unavailable" });
    }
  }, [targetProfile, chooseProfile, testing, scopeKey]);

  useEffect(() => {
    currentKey.current = scopeKey;
    const controller = new AbortController();
    const initial = setTimeout(() => void load(controller.signal), 0);
    const poll = setInterval(() => void load(controller.signal), 3000);
    const clock = setInterval(() => setNow(Date.now()), 1000);
    return () => { controller.abort(); clearTimeout(initial); clearInterval(poll); clearInterval(clock); };
  }, [load, scopeKey]);

  const act = async (path: string) => {
    if (!pool || chooseProfile) return;
    setBusy(scopeKey);
    try {
      const response = await fetch(`/api/codex-admin/${path}`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ profile: targetProfile, testing }),
      });
      if (!response.ok) throw new Error((await extractApiError(response)).message);
      await load();
    } catch (err) {
      if (currentKey.current === scopeKey) setError({ key: scopeKey, message: err instanceof Error ? err.message : "Login action failed" });
    } finally {
      setBusy((value) => value === scopeKey ? null : value);
    }
  };

  return <div className="space-y-6">
    <section className="rounded-xl border border-hairline bg-surface-soft p-5 space-y-3">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div><h1 className="text-xl font-semibold">Codex Profiles</h1><p className="text-sm text-muted mt-1">Save ChatGPT sign-ins for sandbox profiles A/C and Quota Refresher profile B.</p></div>
        <Link href="/quotas" className="text-sm text-primary-active underline">View Quotas</Link>
      </div>
      <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={testing} onChange={(e) => setTesting(e.target.checked)} />Testing volumes</label>
      {pool && <p className="text-sm">Destination: <strong>{pool.modal_profile ?? "Default Modal workspace"}</strong> · Environment: <strong>{pool.environment}</strong> · {pool.testing ? "Testing" : "Production"} · <code>{pool.volume_prefix}-a/b/c</code></p>}
      <p className="text-xs text-muted">Enable device-code login in your ChatGPT security settings or workspace permissions. Authentication happens on OpenAI’s page.</p>
    </section>
    {chooseProfile && <p role="status" className="text-muted">Choose one Modal Profile from the header to manage its Codex sign-ins.</p>}
    {error?.key === scopeKey && <p role="alert" className="rounded-lg border border-danger p-3 text-danger">{error.message}</p>}
    {!chooseProfile && !pool && error?.key !== scopeKey && <p role="status" className="text-muted">Loading Codex Profiles…</p>}
    <div className="grid gap-4 lg:grid-cols-3">{pool?.profiles.filter((row) => `codex ${row.profile} ${row.role} ${row.account ?? ""}`.toLowerCase().includes(searchQuery.toLowerCase())).map((row) =>
      <CodexProfileCard key={`${scopeKey}:${row.profile}`} row={row} busy={busy === scopeKey} now={now} act={act} />)}</div>
  </div>;
}
