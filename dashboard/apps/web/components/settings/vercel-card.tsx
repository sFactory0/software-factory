"use client";

import { useCallback, useEffect, useState } from "react";
import type { VercelConnection } from "@dashboard/types";
import { vercelApi } from "@/lib/vercel";
import { VercelUsageCard } from "@/components/settings/vercel-usage-card";

const message = (err: unknown, fallback: string) => (err instanceof Error ? err.message : fallback);

/**
 * One host-wide Vercel sign-in through Vercel's official CLI device flow for the Factory Dashboard and
 * Factory Docs releases. The browser never receives the token; the Factory Host keeps it and refreshes it in place.
 */
export function VercelCard() {
  const [connection, setConnection] = useState<VercelConnection | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const run = useCallback(async (key: string, action: () => Promise<VercelConnection>) => {
    setBusy(key);
    setError(null);
    try {
      setConnection(await action());
    } catch (err) {
      setError(message(err, "Vercel request failed"));
    } finally {
      setBusy(null);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    vercelApi.connection(controller.signal).then(
      (next) => setConnection(next),
      (err) => {
        if (!controller.signal.aborted) setError(message(err, "Vercel connection could not be read"));
      },
    );
    return () => controller.abort();
  }, []);

  const pending = connection?.attempt?.status === "pending";
  useEffect(() => {
    if (!pending) return;
    const timer = setInterval(() => {
      vercelApi.pollSignIn().then(setConnection, (err) => setError(message(err, "Vercel sign-in failed")));
    }, 3000);
    return () => clearInterval(timer);
  }, [pending]);

  const attempt = connection?.attempt;
  const connected = connection?.connected === true;

  return (
    <section id="settings-vercel" className="rounded-xl border border-hairline bg-surface-soft p-4 sm:p-5 space-y-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 className="text-xl font-semibold">Vercel</h2>
          <p className="mt-1 text-sm text-muted">
            Sign in once to let Software Factory submit its own Factory Dashboard and Factory Docs releases to Vercel.
            Credentials stay on the Factory Host; pushes never deploy on their own.
          </p>
        </div>
        <span className={`rounded-full px-2 py-1 text-xs ${connected ? "bg-success/10 text-success" : "bg-surface-card text-muted"}`}>
          {connected ? "Connected" : "Not connected"}
        </span>
      </div>

      {error && <p role="alert" className="rounded-lg border border-error p-3 text-sm text-error break-words">{error}</p>}

      {!connected && !attempt && (
        <button
          type="button"
          disabled={busy !== null}
          onClick={() => void run("sign-in", vercelApi.signIn)}
          className="rounded-lg bg-primary px-4 py-2 text-sm font-medium text-on-primary disabled:opacity-50"
        >
          {busy === "sign-in" ? "Starting sign-in…" : "Sign in to Vercel"}
        </button>
      )}

      {attempt && (
        <div className="rounded-lg bg-surface-card p-3 space-y-2 text-sm">
          <p>{attempt.detail || "Waiting for Vercel approval…"}</p>
          {attempt.user_code && <p className="font-mono text-lg font-semibold tracking-wider">{attempt.user_code}</p>}
          {attempt.verification_uri_complete && (
            <a
              className="text-primary-active underline"
              href={attempt.verification_uri_complete}
              target="_blank"
              rel="noreferrer"
            >
              Open the Vercel sign-in page
            </a>
          )}
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              disabled={busy !== null}
              onClick={() => void run("cancel", vercelApi.cancelSignIn)}
              className="rounded-lg border border-hairline px-3 py-1.5 text-sm"
            >
              Cancel
            </button>
            {attempt.status === "pending" ? (
              <button
                type="button"
                disabled={busy !== null}
                onClick={() => void run("poll", vercelApi.pollSignIn)}
                className="rounded-lg border border-hairline px-3 py-1.5 text-sm"
              >
                Check now
              </button>
            ) : (
              <button
                type="button"
                disabled={busy !== null}
                onClick={() => void run("sign-in", vercelApi.signIn)}
                className="rounded-lg border border-hairline px-3 py-1.5 text-sm"
              >
                Try again
              </button>
            )}
          </div>
        </div>
      )}

      {connected && connection && (
        <div className="space-y-3">
          <div className="grid gap-2 text-sm sm:grid-cols-2">
            <p>
              <span className="text-muted">Account: </span>
              {connection.account?.name || connection.account?.email || "Vercel account"}
              {connection.account?.email && connection.account?.name ? ` (${connection.account.email})` : ""}
            </p>
            <label className="flex items-center gap-2">
              <span className="text-muted">Team</span>
              <select
                aria-label="Vercel team"
                value={connection.team?.id ?? ""}
                disabled={busy !== null}
                onChange={(event) => {
                  const teamId = event.target.value || null;
                  void run("team", () => vercelApi.selectTeam(teamId));
                }}
                className="min-w-0 flex-1 rounded-lg border border-hairline bg-canvas px-2 py-1.5"
              >
                <option value="">Personal account</option>
                {connection.teams.map((team) => (
                  <option key={team.id} value={team.id}>{team.name || team.slug || team.id}</option>
                ))}
              </select>
            </label>
          </div>
          <div className="flex flex-wrap gap-2">
            <button type="button" disabled={busy !== null} onClick={() => void run("refresh", vercelApi.refreshAccount)} className="rounded-lg border border-hairline px-3 py-1.5 text-sm disabled:opacity-50">
              Refresh account
            </button>
            <button type="button" disabled={busy !== null} onClick={() => void run("sign-in", vercelApi.signIn)} className="rounded-lg border border-hairline px-3 py-1.5 text-sm disabled:opacity-50">
              Sign in again
            </button>
            <button
              type="button"
              disabled={busy !== null}
              onClick={() => {
                if (!window.confirm("Disconnect Vercel? The Factory Dashboard and Factory Docs cannot deploy until you reconnect.")) return;
                void run("disconnect", vercelApi.disconnect);
              }}
              className="ml-auto rounded-lg border border-hairline px-3 py-1.5 text-sm text-error disabled:opacity-50"
            >
              Disconnect
            </button>
          </div>
          <p className="text-xs text-muted">
            The connection serves the factory&apos;s Factory Dashboard and Factory Docs releases. Vercel Hobby is for personal, non-commercial
            use; confirm the plan fits before relying on it.
          </p>
          <VercelUsageCard key={connection.team?.id ?? "personal"} />
        </div>
      )}
    </section>
  );
}
