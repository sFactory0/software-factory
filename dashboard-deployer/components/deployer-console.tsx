"use client";

import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import {
  AlertTriangle,
  BookOpen,
  CheckCircle2,
  Database,
  ExternalLink,
  FlaskConical,
  GitBranch,
  Globe,
  Loader2,
  RefreshCw,
  Rocket,
  Terminal,
  X,
  XCircle,
} from "lucide-react";
import {
  extractApiError,
  isActiveDashboardDeploy,
  isActiveDeployStatus,
  isActiveDocsDeploy,
  isActiveResourcesDeploy,
  isActiveStagingDeploy,
  waitingRefreshAction,
  waitingRefreshLabel,
  type AnyDeployRecord,
  type AnyDeployStatus,
  type DashboardDeployRecord,
  type DeployerStatusPayload,
  type DocsDeployRecord,
  type ResourcesDeployRecord,
  type StagingDeployRecord,
  type WaitingCheckpoint,
} from "@/lib/deploy-types";
import {
  getDeploymentBlockers,
  getHostHealthWarnings,
  type DeploymentTarget,
} from "@/lib/deployment-controls";
import { pollDeployRecord } from "@/lib/deploy-poll";
import { useDeploymentWebMcp } from "@/lib/webmcp/use-deployment-webmcp";
import { InstallAppButton } from "./pwa/install-app-button";
import { CommitComparisonPanel } from "./commit-comparison-panel";

type ConfirmTarget = "dashboard" | "resources" | "docs" | "staging" | "retry" | null;

function useDeployPolling<T extends AnyDeployRecord>(
  runningId: string | null,
  urlPrefix: string,
  onUpdate: (record: T) => void,
  onComplete: () => void,
) {
  // The validator belongs to one job: a new job starts without one, whatever the callers' identities.
  const validator = useRef<{ jobId: string | null; etag: string | null }>({ jobId: null, etag: null });
  useEffect(() => {
    if (!runningId) return;
    let cancelled = false;
    const timer = setInterval(async () => {
      try {
        const etag = validator.current.jobId === runningId ? validator.current.etag : null;
        const result = await pollDeployRecord<T>(`${urlPrefix}/${encodeURIComponent(runningId)}`, etag);
        if (result.kind !== "updated" || cancelled) return;
        validator.current = { jobId: runningId, etag: result.etag };
        onUpdate(result.record);
        if (!isActiveDeployStatus(result.record.status)) {
          onComplete();
        }
      } catch {
        // Polling is best-effort; retry on next tick.
      }
    }, 2500);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [runningId, urlPrefix, onUpdate, onComplete]);
}

function formatTimestamp(raw: string | null | undefined): string {
  if (!raw) return "—";
  const parsed = new Date(raw);
  if (Number.isNaN(parsed.getTime())) return raw;
  return parsed.toLocaleString();
}

function StatusBadge({ status }: { status: AnyDeployStatus }) {
  switch (status) {
    case "ready":
      return (
        <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium bg-success/15 text-success border border-success/30">
          <CheckCircle2 className="w-3.5 h-3.5" />
          Ready
        </span>
      );
    case "waiting":
      return (
        <span
          data-deploy-status="waiting"
          className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium bg-warning/10 text-ink border border-warning/30"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          Waiting
        </span>
      );
    case "partial":
    case "failed":
      return (
        <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium bg-error/15 text-error border border-error/30">
          <XCircle className="w-3.5 h-3.5" />
          {status === "partial" ? "Partial deployment" : "Failed"}
        </span>
      );
    default:
      return (
        <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium bg-primary/15 text-primary-active border border-primary/30">
          <Loader2 className="w-3.5 h-3.5 animate-spin" />
          {status.charAt(0).toUpperCase() + status.slice(1)}
        </span>
      );
  }
}

export function WaitingCheckpointPanel({
  checkpoint,
  refreshing,
  onRefreshClick,
}: {
  checkpoint: WaitingCheckpoint;
  refreshing: boolean;
  onRefreshClick: () => void;
}) {
  const action = checkpoint.wait_kind;
  const deploymentIds = Object.entries(checkpoint.deployment_ids);
  const workflowRun = checkpoint.workflow_run_id
    ? `#${checkpoint.workflow_run_id}${checkpoint.workflow_run_url ? ` · ${checkpoint.workflow_run_url}` : ""}`
    : "Not recorded yet";
  return (
    <div
      data-waiting-checkpoint={action}
      className="rounded-xl border border-warning/40 bg-warning/10 p-3.5 space-y-3 text-sm"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <div className="font-medium text-ink">
            Waiting for {action === "build" ? "GitHub image build" : "Vercel deployment"}
          </div>
          <div className="text-xs text-muted">
            No automatic provider polling. This checkpoint survives browser reloads and worker restarts.
          </div>
        </div>
        <button
          type="button"
          data-deploy-refresh-action={action}
          disabled={refreshing}
          onClick={onRefreshClick}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-surface-card border border-hairline text-xs font-medium text-ink hover:bg-canvas transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
        >
          {refreshing ? (
            <Loader2 className="w-3.5 h-3.5 animate-spin" />
          ) : (
            <RefreshCw className="w-3.5 h-3.5" />
          )}
          <span>{refreshing ? "Refreshing…" : waitingRefreshLabel(action)}</span>
        </button>
      </div>
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-xs">
        <div className="rounded-lg bg-canvas border border-hairline p-2.5">
          <div className="text-muted">Pinned commit</div>
          <div className="font-mono text-ink break-all">{checkpoint.commit}</div>
        </div>
        <div className="rounded-lg bg-canvas border border-hairline p-2.5">
          <div className="text-muted">Stack / kind</div>
          <div className="font-mono text-ink">
            {checkpoint.stack ?? "—"} · {checkpoint.kind}
          </div>
        </div>
        <div className="rounded-lg bg-canvas border border-hairline p-2.5">
          <div className="text-muted">
            {action === "build" ? "Workflow run" : "Deployment IDs"}
          </div>
          <div className="font-mono text-ink break-all">
            {action === "build"
              ? workflowRun
              : deploymentIds.length > 0
                ? deploymentIds.map(([kind, id]) => `${kind}: ${id}`).join(", ")
                : "Not recorded yet"}
          </div>
        </div>
        <div className="rounded-lg bg-canvas border border-hairline p-2.5">
          <div className="text-muted">Provider state</div>
          <div className="font-mono text-ink break-all">
            {checkpoint.provider_state ?? checkpoint.deployment_states[checkpoint.kind] ?? "Waiting"}
          </div>
        </div>
        <div className="rounded-lg bg-canvas border border-hairline p-2.5">
          <div className="text-muted">Dispatched / submitted</div>
          <div className="text-ink">
            {formatTimestamp(checkpoint.workflow_dispatched_at ?? checkpoint.started_at)}
          </div>
        </div>
        <div className="rounded-lg bg-canvas border border-hairline p-2.5">
          <div className="text-muted">Last explicit Refresh</div>
          <div className="text-ink">
            {checkpoint.last_refresh_at ? formatTimestamp(checkpoint.last_refresh_at) : "Not refreshed yet"}
          </div>
        </div>
      </div>
      {action === "build" && checkpoint.artifact_components.length > 0 && (
        <div className="text-xs text-body">
          Required artifacts: <span className="font-mono">{checkpoint.artifact_components.join(", ")}</span>
        </div>
      )}
      {checkpoint.error && (
        <div role="alert" className="rounded-lg border border-error/40 bg-error/10 p-2.5 text-xs text-error break-words">
          {checkpoint.error}
        </div>
      )}
    </div>
  );
}

interface DeployStackSectionProps {
  eyebrowIcon: ReactNode;
  eyebrow: string;
  title: string;
  description: ReactNode;
  buttonLabel: string;
  buttonDisabled: boolean;
  deployRunning: boolean;
  activeDeploy: AnyDeployRecord | null;
  onDeployClick: () => void;
  onRetryClick?: () => void;
  onRefreshClick?: () => void;
  refreshing?: boolean;
  domainTileLabel: string;
  domainText: string | null;
  targetUrl: string | null;
  liveCommitLabel: string;
  liveCommit: string | null;
  liveReachable: boolean;
  loading: boolean;
  latestTitle: string;
  emptyText: string;
  openLabel: string;
  /** When defined, replaces the live-commit tile. `null` renders nothing until it is ready. */
  commitPanel?: ReactNode | null;
}

function DeployStackSection({
  eyebrowIcon,
  eyebrow,
  title,
  description,
  buttonLabel,
  buttonDisabled,
  deployRunning,
  activeDeploy,
  onDeployClick,
  onRetryClick,
  onRefreshClick,
  refreshing = false,
  domainTileLabel,
  domainText,
  targetUrl,
  liveCommitLabel,
  liveCommit,
  liveReachable,
  loading,
  latestTitle,
  emptyText,
  openLabel,
  commitPanel,
}: DeployStackSectionProps) {
  const logBoxRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (logBoxRef.current) {
      logBoxRef.current.scrollTop = logBoxRef.current.scrollHeight;
    }
  }, [activeDeploy?.logs.length]);

  const resolvedOpenUrl = activeDeploy?.target_url || targetUrl;

  return (
    <section className="rounded-2xl border border-hairline bg-surface-soft p-5 sm:p-6 shadow-2xs space-y-5">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div className="space-y-1.5 min-w-0">
          <div className="flex items-center gap-2 text-xs font-medium uppercase tracking-wide text-muted">
            {eyebrowIcon}
            <span>{eyebrow}</span>
          </div>
          <h2 className="text-xl font-semibold text-ink">{title}</h2>
          <p className="text-sm text-body">{description}</p>
        </div>

        <button
          type="button"
          disabled={buttonDisabled}
          onClick={onDeployClick}
          className="inline-flex items-center justify-center gap-2 px-5 py-3 rounded-xl bg-primary hover:bg-primary-active text-on-primary text-sm font-semibold shadow-sm transition-colors disabled:opacity-50 disabled:cursor-not-allowed flex-shrink-0"
        >
          {deployRunning ? (
            <>
              <Loader2 className="w-4 h-4 animate-spin" />
              <span>{activeDeploy?.current_label || "Deploying..."}</span>
            </>
          ) : (
            <>
              <Rocket className="w-4 h-4" />
              <span>{buttonLabel}</span>
            </>
          )}
        </button>
      </div>

      <div className={`grid grid-cols-1 ${commitPanel === undefined ? "sm:grid-cols-3" : "sm:grid-cols-2"} gap-3 pt-2 border-t border-hairline`}>
        <div className="rounded-xl bg-canvas border border-hairline p-3.5 space-y-1">
          <div className="text-xs text-muted">{domainTileLabel}</div>
          {targetUrl && domainText ? (
            <a
              href={targetUrl}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1.5 text-sm font-mono font-medium text-primary-active hover:underline break-all"
            >
              <span>{domainText}</span>
              <ExternalLink className="w-3.5 h-3.5 flex-shrink-0" />
            </a>
          ) : (
            <div className="text-sm font-mono text-muted">Not configured</div>
          )}
        </div>

        <div className="rounded-xl bg-canvas border border-hairline p-3.5 space-y-1">
          <div className="text-xs text-muted">Source Branch</div>
          <div className="inline-flex items-center gap-1.5 text-sm font-mono font-medium text-ink">
            <GitBranch className="w-3.5 h-3.5 text-muted" />
            <span>main</span>
          </div>
        </div>

        {commitPanel === undefined && (
          <div className="rounded-xl bg-canvas border border-hairline p-3.5 space-y-1">
            <div className="text-xs text-muted">{liveCommitLabel}</div>
            <div className="text-sm font-mono font-medium text-ink">
              {loading
                ? "Checking..."
                : liveCommit
                  ? liveCommit
                  : liveReachable
                    ? "Live (commit unknown)"
                    : "Unreachable"}
            </div>
          </div>
        )}
      </div>

      {commitPanel}

      <div className="rounded-2xl border border-hairline bg-canvas p-4 sm:p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="space-y-0.5">
            <h3 className="text-base font-semibold text-ink">{latestTitle}</h3>
            <p className="text-xs text-muted">
              {activeDeploy
                ? `Job ${activeDeploy.deploy_id} · Updated ${formatTimestamp(activeDeploy.updated_at)}`
                : emptyText}
            </p>
          </div>
          {activeDeploy && (activeDeploy.recovery_required
            ? <span className="text-sm font-medium text-error">Recovery required</span>
            : <StatusBadge status={activeDeploy.status} />)}
        </div>

        {activeDeploy?.recovery_required && (
          <div className="rounded-lg border border-error/40 bg-error/10 p-3 space-y-2 text-sm" role="alert">
            <p>This deployment was interrupted. Inspect the target and select its verified outcome in the recovery command before deploying this target again.</p>
            {activeDeploy.recovery_command && <code className="block break-all font-mono text-xs">{activeDeploy.recovery_command}</code>}
          </div>
        )}

        {activeDeploy && (
          <>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-sm">
              <div className="rounded-lg bg-surface-soft border border-hairline p-3">
                <div className="text-xs text-muted mb-0.5">Current Step</div>
                <div className="font-medium text-ink break-words">{activeDeploy.current_label}</div>
              </div>
              <div className="rounded-lg bg-surface-soft border border-hairline p-3">
                <div className="text-xs text-muted mb-0.5">Deployed Commit</div>
                <div className="font-mono text-ink">{activeDeploy.commit_short ?? "—"}</div>
              </div>
              <div className="rounded-lg bg-surface-soft border border-hairline p-3">
                <div className="text-xs text-muted mb-0.5">Started</div>
                <div className="text-ink">{formatTimestamp(activeDeploy.created_at)}</div>
              </div>
            </div>

            {activeDeploy.error && (
              <div className="rounded-xl border border-error/40 bg-error/10 p-3.5 text-sm text-error break-words">
                {activeDeploy.error}
              </div>
            )}

            {activeDeploy.waiting_checkpoint &&
              activeDeploy.status === "waiting" &&
              onRefreshClick && (
              <WaitingCheckpointPanel
                checkpoint={activeDeploy.waiting_checkpoint}
                refreshing={refreshing}
                onRefreshClick={onRefreshClick}
              />
            )}

            {activeDeploy.status === "partial" && onRetryClick && (
              <button type="button" disabled={buttonDisabled} onClick={onRetryClick}
                className="px-4 py-2 rounded-lg bg-primary text-on-primary disabled:opacity-50">
                Retry Core Factory Stack at {activeDeploy.commit_short}
              </button>
            )}
            <div className="space-y-2">
              <div className="flex items-center justify-between text-xs text-muted">
                <span className="inline-flex items-center gap-1.5 font-medium">
                  <Terminal className="w-3.5 h-3.5" />
                  Deployment Logs
                </span>
                {activeDeploy.status === "ready" && resolvedOpenUrl && (
                  <a
                    href={resolvedOpenUrl}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 text-primary-active font-medium hover:underline"
                  >
                    <span>{openLabel}</span>
                    <ExternalLink className="w-3 h-3" />
                  </a>
                )}
              </div>
              <div
                ref={logBoxRef}
                className="rounded-xl bg-surface-dark text-on-dark font-mono text-xs p-4 h-56 overflow-y-auto space-y-1 border border-surface-dark-elevated"
              >
                {activeDeploy.logs.length > 0 ? (
                  activeDeploy.logs.map((line, idx) => (
                    <div key={idx} className="whitespace-pre-wrap break-words leading-relaxed">
                      {line}
                    </div>
                  ))
                ) : (
                  <div className="text-on-dark-soft italic">Waiting for deployment output...</div>
                )}
              </div>
            </div>
          </>
        )}
      </div>
    </section>
  );
}

export function DeployerConsole() {
  const [status, setStatus] = useState<DeployerStatusPayload | null>(null);
  const [activeDeploy, setActiveDeploy] = useState<DashboardDeployRecord | null>(null);
  const [activeResourcesDeploy, setActiveResourcesDeploy] = useState<ResourcesDeployRecord | null>(null);
  const [activeDocsDeploy, setActiveDocsDeploy] = useState<DocsDeployRecord | null>(null);
  const [activeStagingDeploy, setActiveStagingDeploy] = useState<StagingDeployRecord | null>(null);
  const [loading, setLoading] = useState(true);
  const [submittingDashboard, setSubmittingDashboard] = useState(false);
  const [submittingResources, setSubmittingResources] = useState(false);
  const [submittingDocs, setSubmittingDocs] = useState(false);
  const [submittingStaging, setSubmittingStaging] = useState(false);
  const [includeTestingWorker, setIncludeTestingWorker] = useState(false);
  const [refreshingTarget, setRefreshingTarget] = useState<DeploymentTarget | null>(null);
  const [confirmTarget, setConfirmTarget] = useState<ConfirmTarget>(null);
  const [bannerError, setBannerError] = useState<string | null>(null);

  useDeploymentWebMcp();

  const loadStatus = useCallback(async (withSpinner = false) => {
    if (withSpinner) setLoading(true);
    try {
      const res = await fetch("/api/status", { cache: "no-store" });
      if (!res.ok) {
        throw new Error(await extractApiError(res));
      }
      const data = (await res.json()) as DeployerStatusPayload;
      setStatus(data);
      setActiveDeploy(data.latest_deploy);
      setActiveResourcesDeploy(data.latest_resources_deploy);
      setActiveDocsDeploy(data.latest_docs_deploy);
      setActiveStagingDeploy(data.latest_staging_deploy);
      setBannerError(data.control_plane_error);
    } catch (err) {
      setBannerError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, []);

  const reloadStatus = useCallback(() => void loadStatus(), [loadStatus]);

  useEffect(() => {
    let cancelled = false;
    fetch("/api/status", { cache: "no-store" })
      .then(async (res) => {
        if (!res.ok) throw new Error(await extractApiError(res));
        return (await res.json()) as DeployerStatusPayload;
      })
      .then((data) => {
        if (cancelled) return;
        setStatus(data);
        setActiveDeploy(data.latest_deploy);
        setActiveResourcesDeploy(data.latest_resources_deploy);
        setActiveDocsDeploy(data.latest_docs_deploy);
        setActiveStagingDeploy(data.latest_staging_deploy);
        setBannerError(data.control_plane_error);
      })
      .catch((err) => {
        if (!cancelled) {
          setBannerError(err instanceof Error ? err.message : String(err));
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const refreshAfterComplete = useCallback(() => {
    void loadStatus(false);
  }, [loadStatus]);

  const runningDeployId = !activeDeploy?.recovery_required && isActiveDashboardDeploy(activeDeploy)
    ? (activeDeploy?.deploy_id ?? null)
    : null;

  const runningResourcesDeployId = !activeResourcesDeploy?.recovery_required && isActiveResourcesDeploy(activeResourcesDeploy)
    ? (activeResourcesDeploy?.deploy_id ?? null)
    : null;

  const runningDocsDeployId = !activeDocsDeploy?.recovery_required && isActiveDocsDeploy(activeDocsDeploy)
    ? (activeDocsDeploy?.deploy_id ?? null)
    : null;

  const runningStagingDeployId = !activeStagingDeploy?.recovery_required && isActiveStagingDeploy(activeStagingDeploy)
    ? (activeStagingDeploy?.deploy_id ?? null)
    : null;

  useDeployPolling<DashboardDeployRecord>(runningDeployId, "/api/deploy", setActiveDeploy, refreshAfterComplete);
  useDeployPolling<ResourcesDeployRecord>(
    runningResourcesDeployId,
    "/api/resources/deploy",
    setActiveResourcesDeploy,
    refreshAfterComplete,
  );
  useDeployPolling<DocsDeployRecord>(runningDocsDeployId, "/api/docs/deploy", setActiveDocsDeploy, refreshAfterComplete);
  useDeployPolling<StagingDeployRecord>(
    runningStagingDeployId,
    "/api/staging/deploy",
    setActiveStagingDeploy,
    refreshAfterComplete,
  );

  const triggerDashboardDeploy = useCallback(async (retry = false) => {
    setConfirmTarget(null);
    setSubmittingDashboard(true);
    setBannerError(null);
    try {
      const endpoint = retry && activeDeploy
        ? `/api/deploy/${encodeURIComponent(activeDeploy.deploy_id)}/retry` : "/api/deploy";
      const supersede = !retry && activeDeploy?.status === "waiting";
      const res = await fetch(endpoint, {
        method: "POST",
        ...(supersede
          ? { headers: { "Content-Type": "application/json" }, body: JSON.stringify({ supersede: true }) }
          : {}),
      });
      if (!res.ok) {
        throw new Error(await extractApiError(res));
      }
      const record = (await res.json()) as DashboardDeployRecord;
      setActiveDeploy(record);
    } catch (err) {
      setBannerError(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmittingDashboard(false);
    }
  }, [activeDeploy]);

  const triggerResourcesDeploy = useCallback(async () => {
    setConfirmTarget(null);
    setSubmittingResources(true);
    setBannerError(null);
    try {
      const supersede = activeResourcesDeploy?.status === "waiting";
      const res = await fetch("/api/resources/deploy", {
        method: "POST",
        ...(supersede
          ? { headers: { "Content-Type": "application/json" }, body: JSON.stringify({ supersede: true }) }
          : {}),
      });
      if (!res.ok) {
        throw new Error(await extractApiError(res));
      }
      const record = (await res.json()) as ResourcesDeployRecord;
      setActiveResourcesDeploy(record);
    } catch (err) {
      setBannerError(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmittingResources(false);
    }
  }, [activeResourcesDeploy]);

  const triggerDocsDeploy = useCallback(async () => {
    setConfirmTarget(null);
    setSubmittingDocs(true);
    setBannerError(null);
    try {
      const supersede = activeDocsDeploy?.status === "waiting";
      const res = await fetch("/api/docs/deploy", {
        method: "POST",
        ...(supersede
          ? { headers: { "Content-Type": "application/json" }, body: JSON.stringify({ supersede: true }) }
          : {}),
      });
      if (!res.ok) {
        throw new Error(await extractApiError(res));
      }
      const record = (await res.json()) as DocsDeployRecord;
      setActiveDocsDeploy(record);
    } catch (err) {
      setBannerError(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmittingDocs(false);
    }
  }, [activeDocsDeploy]);

  const triggerStagingDeploy = useCallback(async (withTestingWorker: boolean) => {
    setConfirmTarget(null);
    setSubmittingStaging(true);
    setBannerError(null);
    try {
      // The browser names no commit: Deployment Backend pins main when the job is created.
      const body: { with_testing_worker: boolean; supersede?: true } = {
        with_testing_worker: withTestingWorker,
      };
      if (activeStagingDeploy?.status === "waiting") body.supersede = true;
      const res = await fetch("/api/staging/deploy", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      if (!res.ok) {
        throw new Error(await extractApiError(res));
      }
      const record = (await res.json()) as StagingDeployRecord;
      setActiveStagingDeploy(record);
    } catch (err) {
      setBannerError(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmittingStaging(false);
    }
  }, [activeStagingDeploy]);

  const refreshWaiting = useCallback(async (target: DeploymentTarget, record: AnyDeployRecord | null) => {
    const action = waitingRefreshAction(record);
    if (!record || !action) return;
    const prefixes: Record<DeploymentTarget, string> = {
      dashboard: "/api/deploy",
      resources: "/api/resources/deploy",
      docs: "/api/docs/deploy",
      staging: "/api/staging/deploy",
    };
    setRefreshingTarget(target);
    setBannerError(null);
    try {
      const res = await fetch(`${prefixes[target]}/${encodeURIComponent(record.deploy_id)}/refresh`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action }),
      });
      if (!res.ok) throw new Error(await extractApiError(res));
      const next = await res.json();
      if (target === "dashboard") setActiveDeploy(next as DashboardDeployRecord);
      else if (target === "resources") setActiveResourcesDeploy(next as ResourcesDeployRecord);
      else if (target === "docs") setActiveDocsDeploy(next as DocsDeployRecord);
      else setActiveStagingDeploy(next as StagingDeployRecord);
    } catch (err) {
      setBannerError(err instanceof Error ? err.message : String(err));
    } finally {
      setRefreshingTarget(null);
    }
  }, []);

  const dashboardDeployRunning = submittingDashboard || isActiveDashboardDeploy(activeDeploy);
  const resourcesDeployRunning = submittingResources || isActiveResourcesDeploy(activeResourcesDeploy);
  const docsDeployRunning = submittingDocs || isActiveDocsDeploy(activeDocsDeploy);
  const stagingDeployRunning = submittingStaging || isActiveStagingDeploy(activeStagingDeploy);
  const latestDeployments = {
    dashboard: activeDeploy,
    resources: activeResourcesDeploy,
    docs: activeDocsDeploy,
    staging: activeStagingDeploy,
  };
  const hostWarnings = Array.from(new Set([
    ...getHostHealthWarnings(status, "dashboard"),
    ...getHostHealthWarnings(status, "resources"),
    ...getHostHealthWarnings(status, "docs"),
    ...getHostHealthWarnings(status, "staging"),
  ]));
  const deploymentBlockers = (target: DeploymentTarget) =>
    getDeploymentBlockers(target, status, latestDeployments, {
      loading,
      submitting: {
        dashboard: submittingDashboard,
        resources: submittingResources,
        docs: submittingDocs,
        staging: submittingStaging,
      },
    });
  const targetDomain = status?.apps_base_domain ?? "App Base Domain";
  const resourcesDomain = status?.apps_base_domain
    ? `resources.${status.apps_base_domain}`
    : "resources.<APPS_BASE_DOMAIN>";
  const docsDomain = status?.apps_base_domain
    ? `docs.${status.apps_base_domain}`
    : "docs.<APPS_BASE_DOMAIN>";
  const stagingDomain = status?.apps_base_domain
    ? `staging.${status.apps_base_domain}`
    : "staging.<APPS_BASE_DOMAIN>";
  const targetUrl = status?.target_url ?? activeDeploy?.target_url ?? null;
  const resourcesTargetUrl = status?.resources_target_url ?? activeResourcesDeploy?.target_url ?? null;
  const docsTargetUrl = status?.docs_target_url ?? activeDocsDeploy?.target_url ?? null;
  const stagingTargetUrl = status?.staging_target_url ?? activeStagingDeploy?.target_url ?? null;
  const cpVersion = status?.control_plane_version;

  return (
    <div className="min-h-screen flex flex-col bg-canvas text-ink">
      <header data-dashboard-header className="border-b border-hairline bg-surface-soft/90 backdrop-blur sticky top-0 z-30">
        <div className="max-w-4xl mx-auto px-4 sm:px-6 py-3 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3 min-w-0">
            <div className="h-9 w-9 rounded-lg bg-primary flex items-center justify-center text-on-primary shadow-sm flex-shrink-0">
              <Rocket className="w-5 h-5" />
            </div>
            <div className="min-w-0">
              <h1 className="text-base sm:text-lg font-semibold tracking-tight text-ink flex flex-wrap items-center gap-2">
                <span>Deployment Dashboard</span>
                {cpVersion?.commit_short && cpVersion.commit_short !== "unknown" && (
                  <span
                    title={`Factory Backend Ref: ${cpVersion.ref} | Commit: ${cpVersion.commit}`}
                    className="text-[11px] px-2 py-0.5 rounded-full bg-surface-card text-muted font-mono border border-hairline"
                  >
                    Backend {cpVersion.commit_short}
                    {cpVersion.dirty ? "*" : ""}
                  </span>
                )}
                {status?.deployer_commit && status.deployer_commit !== "unknown" && (
                  <span
                    title={`Deployment Dashboard Commit: ${status.deployer_commit}`}
                    className="text-[11px] px-2 py-0.5 rounded-full bg-surface-card text-muted font-mono border border-hairline"
                  >
                    Deployer {status.deployer_commit.slice(0, 7)}
                  </span>
                )}
              </h1>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <InstallAppButton />
            <button
              type="button"
              disabled={loading}
              onClick={() => void loadStatus(true)}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-canvas hover:bg-surface-card border border-hairline text-xs sm:text-sm font-medium text-ink transition-colors disabled:opacity-50"
            >
              <RefreshCw className={`w-4 h-4 ${loading ? "animate-spin text-primary" : ""}`} />
              <span>Refresh</span>
            </button>
          </div>
        </div>
      </header>

      <main className="flex-1 max-w-4xl w-full mx-auto px-4 sm:px-6 py-6 sm:py-10 space-y-6">
        {(bannerError || status?.deployment_backend_error) && (
          <div className="rounded-xl border border-error/40 bg-error/10 p-4 text-sm text-error flex items-start gap-3">
            <AlertTriangle className="w-4 h-4 mt-0.5 flex-shrink-0" />
            <div className="min-w-0 break-words">{bannerError || status?.deployment_backend_error}</div>
          </div>
        )}

        {hostWarnings.length > 0 && (
          <div className="rounded-xl border border-error/40 bg-error/10 p-4 text-sm text-error flex items-start gap-3">
            <AlertTriangle className="w-4 h-4 mt-0.5 flex-shrink-0" />
            <div className="min-w-0 space-y-1">
              <div className="font-medium">Deployment Backend health</div>
              {hostWarnings.map((warning) => (
                <div key={warning} className="break-words">{warning}</div>
              ))}
            </div>
          </div>
        )}

        <DeployStackSection
          eyebrowIcon={<Globe className="w-3.5 h-3.5" />}
          eyebrow="Target Core Factory Stack"
          title="Core Factory Stack"
          description={
            <>
              Deploys the Core Factory Stack from one pinned commit on{" "}
              <span className="font-mono text-ink">main</span>: Factory Backend first, verified, then
              Factory Dashboard (Vercel). Deployment machinery is not changed;
              running sandboxes stay available. If deployment machinery is out of date, the deploy is
              refused and points to Factory Settings → Deployment in the Factory Dashboard.
            </>
          }
          buttonLabel="Deploy Core Factory Stack"
          buttonDisabled={deploymentBlockers("dashboard").length > 0}
          deployRunning={dashboardDeployRunning}
          activeDeploy={activeDeploy}
          onDeployClick={() => setConfirmTarget("dashboard")}
          onRetryClick={() => setConfirmTarget("retry")}
          onRefreshClick={() => void refreshWaiting("dashboard", activeDeploy)}
          refreshing={refreshingTarget === "dashboard"}
          domainTileLabel="App Base Domain"
          domainText={status?.apps_base_domain ? targetDomain : null}
          targetUrl={targetUrl}
          liveCommitLabel="Live Dashboard Commit"
          liveCommit={status?.live_dashboard_commit ?? null}
          liveReachable={status?.live_dashboard_reachable ?? false}
          loading={loading}
          latestTitle="Latest Core Factory Stack Deployment"
          emptyText="No Core Factory Stack deployments recorded yet."
          openLabel="Open Factory Dashboard"
          commitPanel={
            status ? (
              <CommitComparisonPanel
                target="dashboard"
                targetLabel="Factory Dashboard"
                liveCommit={status.live_dashboard_commit}
                liveReachable={status.live_dashboard_reachable}
                reloadSignal={status}
                onRefreshed={reloadStatus}
              />
            ) : null
          }
        />

        <DeployStackSection
          eyebrowIcon={<Database className="w-3.5 h-3.5" />}
          eyebrow="Target Resource Plane Stack"
          title="Resources Dashboard"
          description={
            <>
              Builds and deploys the single-unit <span className="font-mono text-ink">resource-plane</span>{" "}
              stack (Resources Dashboard and Resources API) from{" "}
              <span className="font-mono text-ink">main</span> to{" "}
              <span className="font-mono text-ink">{resourcesDomain}</span> while preserving{" "}
              <span className="font-mono text-ink">.env</span> and{" "}
              <span className="font-mono text-ink">.data/</span>. Factory Backend stays online;
              requires prior CLI bootstrap.
            </>
          }
          buttonLabel="Deploy Resources Dashboard"
          buttonDisabled={deploymentBlockers("resources").length > 0}
          deployRunning={resourcesDeployRunning}
          activeDeploy={activeResourcesDeploy}
          onDeployClick={() => setConfirmTarget("resources")}
          onRefreshClick={() => void refreshWaiting("resources", activeResourcesDeploy)}
          refreshing={refreshingTarget === "resources"}
          domainTileLabel="Resources Domain"
          domainText={status?.apps_base_domain ? resourcesDomain : null}
          targetUrl={resourcesTargetUrl}
          liveCommitLabel="Live Resources Commit"
          liveCommit={status?.live_resources_commit ?? null}
          liveReachable={status?.live_resources_reachable ?? false}
          loading={loading}
          latestTitle="Latest Resources Deployment"
          emptyText="No resources deployments recorded yet."
          openLabel="Open Resources Dashboard"
          commitPanel={
            status ? (
              <CommitComparisonPanel
                target="resources"
                targetLabel="Resources Dashboard"
                liveCommit={status.live_resources_commit}
                liveReachable={status.live_resources_reachable}
                reloadSignal={status}
                onRefreshed={reloadStatus}
              />
            ) : null
          }
        />

        <DeployStackSection
          eyebrowIcon={<BookOpen className="w-3.5 h-3.5" />}
          eyebrow="Target Vercel Project"
          title="Factory Docs"
          description={
            <>
              Clones the latest <span className="font-mono text-ink">main</span> branch from GitHub
              through Deployment Backend, builds{" "}
              <span className="font-mono text-ink">docs/</span> with Zensical, and publishes to
              Vercel at <span className="font-mono text-ink">{docsDomain}</span>.
            </>
          }
          buttonLabel="Deploy Factory Docs"
          buttonDisabled={deploymentBlockers("docs").length > 0}
          deployRunning={docsDeployRunning}
          activeDeploy={activeDocsDeploy}
          onDeployClick={() => setConfirmTarget("docs")}
          onRefreshClick={() => void refreshWaiting("docs", activeDocsDeploy)}
          refreshing={refreshingTarget === "docs"}
          domainTileLabel="Docs Domain"
          domainText={status?.apps_base_domain ? docsDomain : null}
          targetUrl={docsTargetUrl}
          liveCommitLabel="Live Docs Commit"
          liveCommit={status?.live_docs_commit ?? null}
          liveReachable={status?.live_docs_reachable ?? false}
          loading={loading}
          latestTitle="Latest Docs Deployment"
          emptyText="No docs deployments recorded yet."
          openLabel="Open Factory Docs"
          commitPanel={
            status ? (
              <CommitComparisonPanel
                target="docs"
                targetLabel="Factory Docs"
                liveCommit={status.live_docs_commit}
                liveReachable={status.live_docs_reachable}
                reloadSignal={status}
                onRefreshed={reloadStatus}
              />
            ) : null
          }
        />
        <DeployStackSection
          eyebrowIcon={<FlaskConical className="w-3.5 h-3.5" />}
          eyebrow="Target Staging Factory Stack"
          title="Staging Factory"
          description={
            <>
              Deploys the isolated Staging Factory from the latest{" "}
              <span className="font-mono text-ink">main</span> commit to{" "}
              <span className="font-mono text-ink">{stagingDomain}</span>. Its own data and factory.db
              are kept, and the Live Factory is not touched. Factory Dashboard and Resources Dashboard
              wait while it runs.
            </>
          }
          buttonLabel="Deploy Staging Factory"
          buttonDisabled={deploymentBlockers("staging").length > 0}
          deployRunning={stagingDeployRunning}
          activeDeploy={activeStagingDeploy}
          onDeployClick={() => {
            setIncludeTestingWorker(false);
            setConfirmTarget("staging");
          }}
          onRefreshClick={() => void refreshWaiting("staging", activeStagingDeploy)}
          refreshing={refreshingTarget === "staging"}
          domainTileLabel="Staging Domain"
          domainText={status?.apps_base_domain ? stagingDomain : null}
          targetUrl={stagingTargetUrl}
          liveCommitLabel="Live Staging Commit"
          liveCommit={status?.live_staging_commit ?? null}
          liveReachable={status?.live_staging_reachable ?? false}
          loading={loading}
          latestTitle="Latest Staging Deployment"
          emptyText="No staging deployments recorded yet."
          openLabel="Open Staging Factory"
          commitPanel={
            status ? (
              <CommitComparisonPanel
                target="staging"
                targetLabel="Staging Factory"
                liveCommit={status.live_staging_commit}
                liveReachable={status.live_staging_reachable}
                reloadSignal={status}
                onRefreshed={reloadStatus}
              />
            ) : null
          }
        />
      </main>

      {confirmTarget && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="deploy-confirm-title"
          className="fixed inset-0 z-50 overflow-y-auto bg-ink/50 backdrop-blur-xs flex items-end sm:items-center justify-center p-3 sm:p-4"
          onClick={() => setConfirmTarget(null)}
        >
          <div
            className="bg-canvas border border-hairline rounded-2xl max-w-md w-full p-5 sm:p-6 shadow-2xl space-y-4"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-start justify-between gap-3">
              <h3 id="deploy-confirm-title" className="text-base font-semibold text-ink">
                {confirmTarget === "docs"
                  ? "Deploy Factory Docs"
                  : confirmTarget === "resources"
                    ? "Deploy Resources Dashboard"
                    : confirmTarget === "staging"
                      ? "Deploy Staging Factory"
                    : confirmTarget === "retry"
                      ? "Retry Core Factory Stack"
                      : "Deploy Core Factory Stack"}
              </h3>
              <button
                type="button"
                onClick={() => setConfirmTarget(null)}
                aria-label="Close confirmation"
                className="p-1 text-muted hover:text-ink rounded"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <p className="text-sm text-body">
              {confirmTarget === "retry" ? (
                <>Retry the remaining Core Factory Stack components at commit {activeDeploy?.commit_short}?
                  The verified Factory Backend stays deployed; retry deploys the remaining core stack
                  components.</>
              ) : confirmTarget === "dashboard" ? (
                <>Deploy the Core Factory Stack (Factory Backend and Factory Dashboard) from one commit
                  on main? Backend operations pause while existing work drains, for up to 15 minutes,
                  and while the backend is replaced. A failed backend replacement rolls back to the
                  previous image tag before admission reopens. Running sandboxes keep running.</>
              ) : confirmTarget === "resources" ? (
                <>Deploy Resources Dashboard and Resources API from main to {resourcesDomain}?
                  Existing .env and .data/ persistence stay intact; Factory Backend remains online.</>
              ) : confirmTarget === "staging" ? (
                <>Deploy main to the Staging Factory at {stagingDomain}? Its containers are replaced; its own
                  .data and factory.db stay. The Live Factory is not touched.</>
              ) : (
                <>Build Factory Docs from main and publish to {docsDomain}?</>
              )}
            </p>

            {activeDeploy?.status === "waiting" && confirmTarget !== "retry" && (
              <p className="rounded-lg border border-warning/40 bg-warning/10 p-3 text-xs text-body">
                This deploy explicitly supersedes the waiting checkpoint{" "}
                <span className="font-mono text-ink">{activeDeploy.deploy_id}</span>. Prefer the kind-scoped
                Refresh action when you only want to check provider readiness.
              </p>
            )}

            {confirmTarget === "staging" && (
              <label className="flex items-start gap-3 rounded-lg border border-hairline bg-surface-soft p-3 text-sm text-body">
                <input
                  type="checkbox"
                  className="mt-0.5 h-4 w-4 accent-primary"
                  checked={includeTestingWorker}
                  onChange={(e) => setIncludeTestingWorker(e.target.checked)}
                />
                <span>
                  <span className="font-medium text-ink">Include Testing Worker</span>. Leave it off to stop a
                  Testing Worker that an operator started earlier on the Staging Factory.
                </span>
              </label>
            )}

            <div className="flex flex-col-reverse sm:flex-row justify-end gap-2 pt-2 border-t border-hairline">
              <button
                type="button"
                onClick={() => setConfirmTarget(null)}
                className="px-4 py-2 rounded-lg bg-surface-soft hover:bg-surface-card border border-hairline text-sm font-medium text-ink"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={() =>
                  void (confirmTarget === "docs"
                    ? triggerDocsDeploy()
                    : confirmTarget === "resources"
                      ? triggerResourcesDeploy()
                      : confirmTarget === "staging"
                        ? triggerStagingDeploy(includeTestingWorker)
                        : triggerDashboardDeploy(confirmTarget === "retry"))
                }
                className="px-4 py-2 rounded-lg bg-primary hover:bg-primary-active text-sm font-semibold text-on-primary"
              >
                Deploy Now
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
