"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { RefreshCw } from "lucide-react";
import type { CodexProfilePool } from "@dashboard/types";
import { CodexProfileCard } from "@/components/codex-profile-card";
import { useDashboard } from "@/components/dashboard-provider";
import { extractApiError } from "@/lib/format";

export default function CodexProfilesPage() {
  const {
    selectedProfile,
    selectProfile,
    searchQuery,
    profiles,
    profilesLoaded = true,
  } = useDashboard();
  const [testing, setTesting] = useState(false);
  const activeDefaultProfile =
    profiles.find((p) => p.active)?.name ?? profiles[0]?.name ?? null;
  const targetProfile =
    selectedProfile === "all" ? activeDefaultProfile : selectedProfile || null;
  const ready = selectedProfile !== "all" || profilesLoaded;
  const scopeKey = JSON.stringify([ready ? targetProfile : "waiting", testing]);
  const currentKey = useRef(scopeKey);
  const reqSeqRef = useRef(0);
  const inFlightKeyRef = useRef<string | null>(null);
  const [result, setResult] = useState<{ key: string; pool: CodexProfilePool } | null>(null);
  const [error, setError] = useState<{ key: string; message: string } | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [now, setNow] = useState(() => Date.now());
  const pool = result?.key === scopeKey ? result.pool : null;

  const load = useCallback(
    async ({ signal, manual = false }: { signal?: AbortSignal; manual?: boolean } = {}) => {
      if (!ready) return;
      if (!manual && inFlightKeyRef.current === scopeKey) return;
      inFlightKeyRef.current = scopeKey;
      const reqId = ++reqSeqRef.current;
      if (manual) setRefreshing(true);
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
        if (!signal?.aborted && currentKey.current === scopeKey) {
          setError({
            key: scopeKey,
            message: err instanceof Error ? err.message : "Codex profiles unavailable",
          });
        }
      } finally {
        if (reqSeqRef.current === reqId) {
          inFlightKeyRef.current = null;
          setRefreshing(false);
        }
      }
    },
    [ready, targetProfile, testing, scopeKey],
  );

  useEffect(() => {
    currentKey.current = scopeKey;
    const controller = new AbortController();
    const initial = setTimeout(() => void load({ signal: controller.signal }), 0);
    const poll = setInterval(() => void load({ signal: controller.signal }), 3000);
    const clock = setInterval(() => setNow(Date.now()), 1000);
    return () => {
      controller.abort();
      clearTimeout(initial);
      clearInterval(poll);
      clearInterval(clock);
    };
  }, [load, scopeKey]);

  const act = async (path: string) => {
    if (!pool || !ready) return;
    setBusy(scopeKey);
    try {
      const response = await fetch(`/api/codex-admin/${path}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ profile: targetProfile, testing }),
      });
      if (!response.ok) throw new Error((await extractApiError(response)).message);
      await load({ manual: true });
    } catch (err) {
      if (currentKey.current === scopeKey) {
        setError({
          key: scopeKey,
          message: err instanceof Error ? err.message : "Login action failed",
        });
      }
    } finally {
      setBusy((value) => (value === scopeKey ? null : value));
    }
  };

  const query = searchQuery.toLowerCase().trim();

  return (
    <div className="space-y-6">
      <section className="rounded-xl border border-hairline bg-surface-soft p-4 sm:p-5 space-y-3">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0">
            <h1 className="text-xl font-semibold">Codex Profiles</h1>
            <p className="text-sm text-muted mt-1">
              Save ChatGPT sign-ins for sandbox profiles A/C and Quota Refresher profile B.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-3 w-full sm:w-auto">
            <button
              type="button"
              disabled={refreshing || !ready}
              onClick={() => void load({ manual: true })}
              className="w-full sm:w-auto inline-flex items-center justify-center gap-1.5 px-3 py-2 sm:py-1.5 rounded-lg border border-hairline bg-canvas hover:bg-surface-card text-sm font-medium text-ink transition-colors disabled:opacity-50"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${refreshing ? "animate-spin text-primary" : ""}`} />
              <span>{refreshing ? "Refreshing…" : "Refresh"}</span>
            </button>
            <Link href="/quotas" className="text-sm text-primary-active underline">
              View Quotas
            </Link>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-4">
          <label
            htmlFor="codex-modal-profile"
            className="flex flex-wrap items-center gap-2 text-sm w-full sm:w-auto"
          >
            <span className="text-muted">Modal Profile</span>
            <select
              id="codex-modal-profile"
              value={targetProfile ?? ""}
              disabled={profiles.length === 0}
              onChange={(e) => {
                if (e.target.value) selectProfile(e.target.value);
              }}
              className="w-full sm:w-auto min-w-0 rounded-lg border border-hairline bg-canvas px-3 py-2 sm:py-1.5 text-base sm:text-sm font-mono text-ink focus:outline-none focus:ring-2 focus:ring-primary/30 disabled:opacity-60"
            >
              {profiles.length === 0 ? (
                <option value="">Default Modal workspace</option>
              ) : (
                profiles.map((p) => (
                  <option key={p.name} value={p.name}>
                    {p.name}
                    {p.active ? " (active)" : ""}
                  </option>
                ))
              )}
            </select>
          </label>
          <label className="flex items-center gap-2 text-sm min-h-[44px] sm:min-h-0 cursor-pointer">
            <input
              type="checkbox"
              checked={testing}
              onChange={(e) => setTesting(e.target.checked)}
            />
            <span>Testing volumes</span>
          </label>
        </div>
        {pool && (
          <p className="text-sm break-words">
            Destination: <strong>{pool.modal_profile ?? "Default Modal workspace"}</strong> ·
            Environment: <strong>{pool.environment}</strong> ·{" "}
            {pool.testing ? "Testing" : "Production"} ·{" "}
            <code className="break-all">{pool.volume_prefix}-a/b/c</code>
          </p>
        )}
        <p className="text-xs text-muted">
          Enable device-code login in your ChatGPT security settings or workspace permissions.
          Authentication happens on OpenAI’s page.
        </p>
      </section>
      {error?.key === scopeKey && (
        <p role="alert" className="rounded-lg border border-error p-3 text-error break-words">
          {error.message}
        </p>
      )}
      {(!ready || (!pool && error?.key !== scopeKey)) && (
        <p role="status" className="text-muted">
          Loading Codex Profiles…
        </p>
      )}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
        {pool?.profiles
          .filter(
            (row) =>
              !query ||
              `codex ${row.profile} ${row.role} ${row.account ?? ""}`
                .toLowerCase()
                .includes(query),
          )
          .map((row) => (
            <CodexProfileCard
              key={`${scopeKey}:${row.profile}`}
              row={row}
              busy={busy === scopeKey}
              now={now}
              act={act}
            />
          ))}
      </div>
    </div>
  );
}
