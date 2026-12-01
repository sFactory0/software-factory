"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { ExternalLink, GitCommitHorizontal, Loader2, RefreshCw } from "lucide-react";
import {
  buildCommitPanel,
  type BadgeTone,
  type CommitSideView,
} from "@/lib/commit-comparison";
import {
  CommitComparisonSchema,
  extractApiError,
  type CommitComparison,
} from "@/lib/deploy-types";

const BADGE_STYLES: Record<BadgeTone, string> = {
  ok: "bg-success/15 text-success border-success/30",
  warn: "bg-warning/15 text-warning border-warning/30",
  info: "bg-primary/15 text-primary-active border-primary/30",
};

const NEEDS_UPGRADE = "Unavailable — Deployment Backend needs upgrading.";
const NOT_CONFIGURED = "Unavailable — Deployment Backend has no GH_ORG_NAME; upgrade it to set one.";

function CommitSide({ heading, side }: { heading: string; side: CommitSideView }) {
  return (
    <div className="rounded-xl bg-surface-soft border border-hairline p-3.5 space-y-1.5 min-w-0">
      <div className="text-xs text-muted">{heading}</div>
      {side.hash ? (
        <div className="flex flex-wrap items-center gap-2">
          {side.url ? (
            <a
              href={side.url}
              target="_blank"
              rel="noreferrer"
              title={side.fullHash ?? undefined}
              className="inline-flex items-center gap-1 font-mono text-sm font-medium text-primary-active hover:underline"
            >
              {side.hash}
              <ExternalLink className="w-3 h-3" />
            </a>
          ) : (
            <span className="font-mono text-sm font-medium text-ink">{side.hash}</span>
          )}
          {side.modified && (
            <span className="text-[11px] px-2 py-0.5 rounded-full bg-warning/15 text-warning border border-warning/30">
              local modifications
            </span>
          )}
        </div>
      ) : null}
      {side.status === "ready" ? (
        <>
          <div className="text-sm text-ink truncate" title={side.fullMessage ?? undefined}>
            {side.subject}
          </div>
          <div className="text-xs text-muted">{side.committedAt}</div>
        </>
      ) : (
        <div className={`text-sm ${side.status === "unavailable" ? "text-error" : "text-muted"}`}>
          {side.status === "unavailable" ? `Unavailable — ${side.note}` : side.note}
        </div>
      )}
    </div>
  );
}

interface CommitComparisonPanelProps {
  liveCommit: string | null;
  liveReachable: boolean;
  /** Changes whenever the console reloads its status; the saved comparison is then re-read. */
  reloadSignal: unknown;
  /** Called after a successful refresh so the console re-reads the live commit. */
  onRefreshed: () => void;
}

export function CommitComparisonPanel({
  liveCommit,
  liveReachable,
  reloadSignal,
  onRefreshed,
}: CommitComparisonPanelProps) {
  const [saved, setSaved] = useState<CommitComparison | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [unsupported, setUnsupported] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Reads only the saved comparison from Deployment Backend. It never reaches GitHub.
  useEffect(() => {
    let cancelled = false;
    fetch("/api/commits", { cache: "no-store" })
      .then(async (res) => {
        if (res.status === 404) return "unsupported" as const;
        if (!res.ok) throw new Error(await extractApiError(res));
        return CommitComparisonSchema.parse(await res.json());
      })
      .then((result) => {
        if (cancelled) return;
        if (result === "unsupported") {
          setUnsupported(true);
          return;
        }
        setSaved(result);
        setUnsupported(false);
        setError(null);
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : String(err));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [reloadSignal]);

  const refresh = useCallback(async () => {
    setRefreshing(true);
    setError(null);
    try {
      const res = await fetch("/api/commits/refresh", { method: "POST", cache: "no-store" });
      if (res.status === 404) {
        setUnsupported(true);
        return;
      }
      if (!res.ok) throw new Error(await extractApiError(res));
      setSaved(CommitComparisonSchema.parse(await res.json()));
      setUnsupported(false);
      onRefreshed();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setRefreshing(false);
    }
  }, [onRefreshed]);

  const view = useMemo(
    () => buildCommitPanel({ liveCommit, liveReachable, saved }),
    [liveCommit, liveReachable, saved],
  );
  const notConfigured = saved?.configured === false;
  const blocked = unsupported || notConfigured;

  return (
    <div className="rounded-2xl border border-hairline bg-canvas p-4 sm:p-5 space-y-4" aria-busy={loading || refreshing}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="space-y-0.5">
          <h3 className="inline-flex items-center gap-2 text-base font-semibold text-ink">
            <GitCommitHorizontal className="w-4 h-4 text-muted" />
            Commit Comparison
          </h3>
          <p className="text-xs text-muted">
            {blocked
              ? unsupported ? NEEDS_UPGRADE : NOT_CONFIGURED
              : loading ? "Loading saved result..." : view.lastChecked}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {!blocked && view.badge && (
            <span className={`inline-flex items-center px-2.5 py-1 rounded-full text-xs font-medium border ${BADGE_STYLES[view.badge.tone]}`}>
              {view.badge.text}
            </span>
          )}
          <button
            type="button"
            disabled={loading || refreshing || blocked}
            onClick={() => void refresh()}
            title="Look up commits on GitHub now. Nothing else on this page contacts GitHub."
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-canvas hover:bg-surface-card border border-hairline text-xs sm:text-sm font-medium text-ink transition-colors disabled:opacity-50"
          >
            {refreshing ? <Loader2 className="w-4 h-4 animate-spin text-primary" /> : <RefreshCw className="w-4 h-4" />}
            <span>{refreshing ? "Checking GitHub..." : "Refresh from GitHub"}</span>
          </button>
        </div>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <CommitSide heading="Deployed (Factory Dashboard)" side={view.deployed} />
        <CommitSide heading="Latest on main" side={view.main} />
      </div>

      {!blocked && view.lastFailure && (
        <div className="rounded-lg border border-error/40 bg-error/10 p-3 text-xs text-error break-words" role="status">
          {view.lastFailure}
        </div>
      )}
      {error && (
        <div className="rounded-lg border border-error/40 bg-error/10 p-3 text-xs text-error break-words" role="alert">
          {error}
        </div>
      )}
    </div>
  );
}
