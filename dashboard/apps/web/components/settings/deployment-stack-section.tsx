"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import type { DeploymentStackRun, DeploymentStackStatus } from "@dashboard/types";
import { Loader2, Rocket } from "lucide-react";
import {
  DEPLOYMENT_STACK_POLL_INTERVAL_MS,
  applyDeploymentStackRun,
  deployCoreDeploymentStack,
  loadDeploymentStack,
  refreshDeploymentStackRun,
  retryDeploymentStackRun,
} from "@/lib/deployment-stack";
import { formatDate } from "@/lib/format";
import { SettingsSection } from "./section-nav";
import { settingsSectionHref, settingsSectionMeta } from "./sections";

export const DEPLOYMENT_SECTION_ID = "settings-deployment";
export const DEPLOYMENT_STACK_CARD_ID = "settings-deployment-stack";
export const DEPLOYMENT_STACK_DEPLOY_BUTTON_ID = "settings-deployment-stack-deploy";
export const DEPLOYMENT_STACK_CONFIRM_BUTTON_ID = "settings-deployment-stack-confirm";
export const DEPLOYMENT_STACK_RETRY_BUTTON_ID = "settings-deployment-stack-retry";
export const DEPLOYMENT_STACK_REFRESH_BUTTON_ID = "settings-deployment-stack-refresh";

const card = "bg-surface-soft border border-hairline rounded-2xl p-4 sm:p-6 shadow-sm space-y-4 text-sm";
const button =
  "inline-flex items-center justify-center gap-2 px-4 py-2.5 sm:py-2 rounded-lg text-sm font-semibold transition-colors disabled:opacity-50";
const primaryButton = `${button} bg-primary hover:bg-primary-active text-on-primary`;
const quietButton = `${button} bg-surface-card border border-hairline text-ink hover:bg-canvas`;

const RUN_STATUS_LABELS: Record<DeploymentStackRun["status"], string> = {
  running: "Running",
  waiting: "Waiting",
  ready: "Ready",
  failed: "Failed",
  partial: "Partial",
};

const RUN_STATUS_STYLES: Record<DeploymentStackRun["status"], string> = {
  running: "bg-primary/10 border-primary/40 text-ink",
  waiting: "bg-warning/10 border-warning/30 text-ink",
  ready: "bg-success/15 border-success/40 text-ink",
  failed: "bg-error/10 border-error/30 text-error",
  partial: "bg-warning/10 border-warning/30 text-ink",
};

function ShortValue({
  value,
  length = 7,
  empty = "Unknown",
}: {
  value: string | null;
  length?: number;
  empty?: string;
}) {
  if (!value) return <span className="text-muted">{empty}</span>;
  const short = value.length > length ? `${value.slice(0, length)}…` : value;
  return (
    <span className="font-mono text-ink break-all" title={value}>
      {short}
    </span>
  );
}

function RunSummary({ run, title }: { run: DeploymentStackRun; title: string }) {
  return (
    <div
      className="rounded-lg border border-hairline bg-surface-card p-3 space-y-2"
      data-deployment-stack-run={run.run_id}
    >
      <div className="flex flex-wrap items-center gap-2">
        <p className="text-xs font-semibold text-ink">{title}</p>
        <span
          className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[11px] font-medium ${RUN_STATUS_STYLES[run.status]}`}
        >
          {run.status === "running" && <Loader2 className="mr-1 h-3 w-3 animate-spin" />}
          {RUN_STATUS_LABELS[run.status]}
        </span>
        <span className="font-mono text-xs text-muted" title={run.commit}>
          {run.commit_short}
        </span>
      </div>
      <p className="text-xs text-ink">{run.current_label}</p>
      <p className="text-[11px] text-muted">
        Started {formatDate(run.started_at)} · Updated {formatDate(run.updated_at)}
      </p>
      <div className="flex flex-wrap gap-2 text-[11px]">
        <span
          data-deployment-stack-host-verified={String(run.host_verified)}
          className={`inline-flex items-center rounded-full border px-2 py-0.5 ${
            run.host_verified
              ? "border-success/40 bg-success/15 text-ink"
              : "border-hairline bg-canvas text-muted"
          }`}
        >
          {run.host_verified ? "Host verified" : "Host not verified"}
        </span>
        <span
          data-deployment-stack-vercel-verified={String(run.vercel_verified)}
          className={`inline-flex items-center rounded-full border px-2 py-0.5 ${
            run.vercel_verified
              ? "border-success/40 bg-success/15 text-ink"
              : "border-hairline bg-canvas text-muted"
          }`}
        >
          {run.vercel_verified ? "Vercel verified" : "Vercel not verified"}
        </span>
      </div>
      {run.waiting_checkpoint && (
        <div
          data-deployment-stack-waiting-checkpoint={run.waiting_checkpoint.wait_kind}
          className="rounded-lg border border-warning/30 bg-canvas p-3 space-y-2 text-xs"
        >
          <p className="font-semibold text-ink">
            {run.waiting_checkpoint.wait_kind === "build"
              ? "Waiting for GitHub image build"
              : "Waiting for Vercel Deployment Dashboard"}
          </p>
          <p className="text-muted">
            No automatic provider polling. Refresh only the waiting scope to check it once.
          </p>
          <div className="grid gap-2 sm:grid-cols-2">
            <div>
              <span className="text-muted">Pinned commit </span>
              <span className="font-mono text-ink break-all">{run.waiting_checkpoint.commit}</span>
            </div>
            <div>
              <span className="text-muted">Stack / kind </span>
              <span className="font-mono text-ink">
                {run.waiting_checkpoint.stack ?? "—"} · {run.waiting_checkpoint.kind}
              </span>
            </div>
            <div>
              <span className="text-muted">
                {run.waiting_checkpoint.wait_kind === "build" ? "Workflow run " : "Deployment IDs "}
              </span>
              <span className="font-mono text-ink break-all">
                {run.waiting_checkpoint.wait_kind === "build"
                  ? run.waiting_checkpoint.workflow_run_id
                    ? `#${run.waiting_checkpoint.workflow_run_id}`
                    : "Not recorded yet"
                  : Object.entries(run.waiting_checkpoint.deployment_ids)
                      .map(([kind, id]) => `${kind}: ${id}`)
                      .join(", ") || "Not recorded yet"}
              </span>
            </div>
            <div>
              <span className="text-muted">Provider state </span>
              <span className="font-mono text-ink">
                {run.waiting_checkpoint.provider_state ??
                  run.waiting_checkpoint.deployment_states[run.waiting_checkpoint.kind] ??
                  "Waiting"}
              </span>
            </div>
            <div>
              <span className="text-muted">Dispatched / submitted </span>
              <span className="text-ink">
                {formatDate(run.waiting_checkpoint.workflow_dispatched_at ?? run.waiting_checkpoint.started_at)}
              </span>
            </div>
            <div>
              <span className="text-muted">Last Refresh </span>
              <span className="text-ink">
                {run.waiting_checkpoint.last_refresh_at
                  ? formatDate(run.waiting_checkpoint.last_refresh_at)
                  : "Not refreshed yet"}
              </span>
            </div>
          </div>
          {run.waiting_checkpoint.wait_kind === "build" &&
            run.waiting_checkpoint.artifact_components.length > 0 && (
              <p className="text-muted">
                Required artifacts:{" "}
                <span className="font-mono text-ink">
                  {run.waiting_checkpoint.artifact_components.join(", ")}
                </span>
              </p>
            )}
          {run.waiting_checkpoint.error && (
            <p role="alert" className="text-error break-words">
              {run.waiting_checkpoint.error}
            </p>
          )}
        </div>
      )}
      {run.error && (
        <p role="alert" className="text-xs text-error break-words">
          {run.error}
        </p>
      )}
      {run.logs.length > 0 && (
        <pre
          id={`settings-deployment-stack-logs-${run.run_id}`}
          className="max-h-64 overflow-auto whitespace-pre-wrap break-words rounded-lg border border-hairline bg-canvas p-2 font-mono text-[11px] text-ink"
        >
          {run.logs.join("\n")}
        </pre>
      )}
    </div>
  );
}

/** The visible state of the Deployment section, also mirrored in `data-deployment-stack-state`. */
export function deploymentStackState(status: DeploymentStackStatus | null, loading = false): string {
  if (!status) return loading ? "loading" : "error";
  if (!status.available) return "unavailable";
  if (!status.configured) return "unconfigured";
  if (status.active_run) return status.active_run.status;
  return status.latest_run?.status ?? "idle";
}

/**
 * A waiting run whose Factory Host stack is verified, on the run or its checkpoint: only Vercel remains, and the
 * Factory Backend refuses an explicit supersede of it (ADR 0215), so the panel offers none.
 */
export function waitingRunHostVerified(run: DeploymentStackRun | null | undefined): boolean {
  return run?.status === "waiting" && (run.host_verified || run.waiting_checkpoint?.host_verified === true);
}

export interface DeploymentStackPanelProps {
  status: DeploymentStackStatus | null;
  loading: boolean;
  loadError: string;
  actionError: string;
  notice: string;
  action: "deploy" | "retry" | "refresh" | null;
  confirming: boolean;
  onRequestDeploy: () => void;
  onConfirmDeploy: () => void;
  onCancelDeploy: () => void;
  onRetry: () => void;
  onRefresh: () => void;
  onReload: () => void;
}

/** Presentational Core Deployment Stack panel: status, confirmation, progress, and retry/Refresh controls. */
export function DeploymentStackPanel({
  status,
  loading,
  loadError,
  actionError,
  notice,
  action,
  confirming,
  onRequestDeploy,
  onConfirmDeploy,
  onCancelDeploy,
  onRetry,
  onRefresh,
  onReload,
}: DeploymentStackPanelProps) {
  const meta = settingsSectionMeta("deployment");
  const state = deploymentStackState(status, loading);
  const activeRun = status?.active_run?.status === "running" ? status.active_run : null;
  const activeRunning = activeRun !== null;
  const blockedReasons = status?.blocked_reasons ?? [];
  const verifiedWait = waitingRunHostVerified(status?.latest_run);
  const deployDisabled =
    !status ||
    loading ||
    !status.available ||
    !status.configured ||
    activeRunning ||
    blockedReasons.length > 0 ||
    verifiedWait ||
    action !== null ||
    confirming;
  const retryRun = status?.latest_run?.status === "partial" ? status.latest_run : null;
  const retryDisabled =
    !status || !status.available || !status.configured || activeRunning || action !== null;
  const waitingRun =
    status?.latest_run?.status === "waiting" && status.latest_run.waiting_checkpoint
      ? status.latest_run
      : null;
  const refreshDisabled = !status || loading || !status.available || !status.configured || action !== null;
  const waitingKind = waitingRun?.waiting_checkpoint?.wait_kind ?? null;
  const refreshLabel =
    waitingKind === "build"
      ? "Refresh build status"
      : waitingKind === "deployment"
        ? "Refresh deployment status"
        : "Refresh status";
  const latestRun =
    status?.latest_run && status.latest_run.run_id !== activeRun?.run_id ? status.latest_run : null;

  return (
    <SettingsSection
      id={DEPLOYMENT_SECTION_ID}
      title={meta.label}
      groupLabel="Data"
      description={meta.description}
    >
      <div id={DEPLOYMENT_STACK_CARD_ID} className={card} data-deployment-stack-state={state}>
        <div>
          <div className="flex items-center gap-2">
            <Rocket className="w-4 h-4 text-primary" />
            <h4 className="text-base font-semibold text-ink">Core Deployment Stack</h4>
          </div>
          <p className="text-xs sm:text-sm text-muted">
            Upgrade the Deployment Backend, Deployment Dashboard (Vercel), and deployment
            workers/images at one pinned commit. Consumer hosts verify the Official Release Channel channel
            and pull public digest-pinned images without a GitHub credential.
          </p>
          {status?.deployment_channel && (
            <p className="text-xs text-muted" data-deployment-channel={status.deployment_channel}>
              Channel: <span className="font-mono text-ink">{status.deployment_channel}</span>
              {status.target_release_version ? ` · Release ${status.target_release_version}` : ""}
            </p>
          )}
        </div>

        {loading && !status && (
          <p role="status" className="text-sm text-muted">
            Loading Core Deployment Stack status…
          </p>
        )}

        {status && !status.available && (
          <div className="rounded-lg border border-hairline bg-surface-card p-3 space-y-1">
            <p className="text-sm font-medium text-ink">
              Core Deployment Stack deployment is available only on a Factory Host.
            </p>
            <p className="text-xs text-muted">
              This Factory Dashboard is not running on a Factory Host, so it cannot deploy the Core Deployment Stack.
            </p>
          </div>
        )}

        {status?.available && !status.configured && (
          <div className="rounded-lg border border-hairline bg-surface-card p-3 space-y-1">
            <p className="text-sm font-medium text-ink">
              A saved Factory Host connection is required to deploy the Core Deployment Stack.
            </p>
            <p className="text-xs text-muted">
              Save and verify a Factory Host connection in Connections first.{" "}
              <Link
                href={settingsSectionHref("connections", "settings-factory-host")}
                className="text-primary hover:underline"
              >
                Open Factory Host connection
              </Link>
              .
            </p>
          </div>
        )}

        {status?.available && (
          <div className="space-y-2">
            <div className="grid gap-3 sm:grid-cols-2">
              <div className="rounded-lg border border-hairline bg-surface-card p-3 space-y-1">
                <p className="text-xs font-semibold text-ink">Running Deployment Backend</p>
                <p className="text-xs text-muted">
                  Commit <ShortValue value={status.running_backend_commit} />
                </p>
                <p className="text-xs text-muted">
                  Fingerprint <ShortValue value={status.running_backend_fingerprint} length={12} />
                </p>
              </div>
              <div className="rounded-lg border border-hairline bg-surface-card p-3 space-y-1">
                <p className="text-xs font-semibold text-ink">Running Deployment Dashboard</p>
                <p className="text-xs text-muted">
                  Commit <ShortValue value={status.running_dashboard_commit} />
                </p>
                <p className="text-xs text-muted">
                  Fingerprint <ShortValue value={status.running_dashboard_fingerprint} length={12} />
                </p>
              </div>
            </div>
            {status.target_commit && (
              <p className="text-xs text-muted">
                Target commit <ShortValue value={status.target_commit} />
              </p>
            )}
          </div>
        )}

        {blockedReasons.length > 0 && (
          <div className="rounded-lg border border-error/30 bg-error/10 p-3 space-y-1">
            <p className="text-xs font-semibold text-error">Deployment is blocked</p>
            <ul className="list-disc pl-4 space-y-0.5 text-xs text-error">
              {blockedReasons.map((reason, index) => (
                <li key={`${index}-${reason}`} className="break-words">
                  {reason}
                </li>
              ))}
            </ul>
          </div>
        )}

        {activeRun && <RunSummary run={activeRun} title="Active run" />}
        {latestRun && <RunSummary run={latestRun} title="Latest run" />}

        {retryRun && (
          <p className="text-xs text-muted">
            Retry only the Vercel Deployment Dashboard release of this partial run.
          </p>
        )}
        {waitingRun && (
          <p className="text-xs text-muted">
            {refreshLabel} queries only the waiting {waitingKind === "build" ? "image build" : "Deployment Dashboard"} scope once.
            {verifiedWait
              ? " The Factory Host stack is already verified, so a new deploy is unavailable until Refresh finishes this run."
              : " A new Core Deployment Stack deploy supersedes this waiting run."}
          </p>
        )}

        <div className="flex flex-col sm:flex-row sm:flex-wrap gap-2.5">
          <button
            id={DEPLOYMENT_STACK_DEPLOY_BUTTON_ID}
            type="button"
            disabled={deployDisabled}
            onClick={onRequestDeploy}
            className={primaryButton}
          >
            {action === "deploy" ? (
              <Loader2 className="w-4 h-4 animate-spin" />
            ) : (
              <Rocket className="w-4 h-4" />
            )}
            {action === "deploy" ? "Deploying…" : "Deploy Core Deployment Stack"}
          </button>
          {waitingRun && (
            <button
              id={DEPLOYMENT_STACK_REFRESH_BUTTON_ID}
              type="button"
              disabled={refreshDisabled}
              onClick={onRefresh}
              className={quietButton}
            >
              {action === "refresh" && <Loader2 className="w-4 h-4 animate-spin" />}
              {action === "refresh" ? "Refreshing…" : refreshLabel}
            </button>
          )}
          {retryRun && (
            <button
              id={DEPLOYMENT_STACK_RETRY_BUTTON_ID}
              type="button"
              disabled={retryDisabled}
              onClick={onRetry}
              className={quietButton}
            >
              {action === "retry" && <Loader2 className="w-4 h-4 animate-spin" />}
              {action === "retry" ? "Retrying…" : "Retry Vercel Deployment Dashboard"}
            </button>
          )}
        </div>

        {confirming && (
          <div
            id="settings-deployment-stack-confirm-panel"
            role="dialog"
            aria-labelledby="settings-deployment-stack-confirm-title"
            className="rounded-lg border border-primary/40 bg-primary/10 p-3 sm:p-4 space-y-3"
          >
            <p id="settings-deployment-stack-confirm-title" className="text-sm font-semibold text-ink">
              Confirm Core Deployment Stack upgrade
            </p>
            <p className="text-xs text-muted">
              This upgrades the Deployment Backend and Deployment Dashboard (Vercel) at one
              pinned commit of main, and updates deployment workers/images. The latest main commit is pinned
              when you confirm.
              {waitingRun && !verifiedWait ? " This explicitly supersedes the waiting run." : ""}
            </p>
            <div className="flex flex-col sm:flex-row gap-2">
              <button
                id={DEPLOYMENT_STACK_CONFIRM_BUTTON_ID}
                type="button"
                disabled={action !== null || verifiedWait}
                onClick={onConfirmDeploy}
                className={primaryButton}
              >
                {action === "deploy" && <Loader2 className="w-4 h-4 animate-spin" />}
                {action === "deploy" ? "Deploying…" : "Confirm deploy"}
              </button>
              <button
                id="settings-deployment-stack-cancel"
                type="button"
                disabled={action !== null}
                onClick={onCancelDeploy}
                className={quietButton}
              >
                Cancel
              </button>
            </div>
          </div>
        )}

        {actionError && (
          <div role="alert" className="p-3 rounded-lg bg-error/10 border border-error/30 text-xs text-error break-words">
            {actionError}
          </div>
        )}
        {loadError && (
          <div role="alert" className="p-3 rounded-lg bg-error/10 border border-error/30 text-xs text-error break-words space-y-2">
            <p>{loadError}</p>
            <button
              id="settings-deployment-stack-reload"
              type="button"
              onClick={onReload}
              className={quietButton}
            >
              Try again
            </button>
          </div>
        )}
        {notice && (
          <p role="status" className="text-xs text-muted">
            {notice}
          </p>
        )}
      </div>
    </SettingsSection>
  );
}

/** Factory Settings → Deployment: deploy or retry the Core Deployment Stack with live progress. */
export function DeploymentStackSection() {
  const [status, setStatus] = useState<DeploymentStackStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [actionError, setActionError] = useState("");
  const [notice, setNotice] = useState("");
  const [action, setAction] = useState<"deploy" | "retry" | "refresh" | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let live = true;
    const controller = new AbortController();
    loadDeploymentStack(controller.signal)
      .then((next) => {
        if (!live) return;
        setStatus(next);
        setLoadError("");
      })
      .catch((error) => {
        if (!live) return;
        if (error instanceof Error && error.name === "AbortError") return;
        setLoadError(
          error instanceof Error ? error.message : "Core Deployment Stack status could not be loaded.",
        );
      })
      .finally(() => {
        if (live) setLoading(false);
      });
    return () => {
      live = false;
      controller.abort();
    };
  }, [attempt]);

  const activeRunId = status?.active_run?.status === "running" ? status.active_run.run_id : null;

  useEffect(() => {
    if (!activeRunId) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;

    async function poll() {
      let stillRunning = true;
      try {
        const next = await loadDeploymentStack();
        if (cancelled) return;
        setStatus(next);
        setLoadError("");
        stillRunning = next.active_run?.status === "running";
      } catch (error) {
        if (cancelled) return;
        setLoadError(
          error instanceof Error ? error.message : "Core Deployment Stack status could not be refreshed.",
        );
      }
      if (!cancelled && stillRunning) {
        timer = setTimeout(() => void poll(), DEPLOYMENT_STACK_POLL_INTERVAL_MS);
      }
    }

    timer = setTimeout(() => void poll(), DEPLOYMENT_STACK_POLL_INTERVAL_MS);
    return () => {
      cancelled = true;
      if (timer !== undefined) clearTimeout(timer);
    };
  }, [activeRunId]);

  function reload() {
    setLoading(true);
    setLoadError("");
    setAttempt((count) => count + 1);
  }

  async function confirmDeploy() {
    if (action || waitingRunHostVerified(status?.latest_run)) return;
    setAction("deploy");
    setActionError("");
    setNotice("");
    try {
      const supersede = status?.latest_run?.status === "waiting";
      const run = await deployCoreDeploymentStack(supersede);
      setStatus((previous) => applyDeploymentStackRun(previous, run));
      setConfirming(false);
      setNotice(`Core Deployment Stack deployment run at ${run.commit_short}.`);
    } catch (error) {
      setActionError(
        error instanceof Error ? error.message : "Deploying the Core Deployment Stack failed.",
      );
    } finally {
      setAction(null);
    }
  }

  async function retryPartialRun() {
    const run = status?.latest_run;
    if (!run || run.status !== "partial" || action) return;
    setAction("retry");
    setActionError("");
    setNotice("");
    try {
      const next = await retryDeploymentStackRun(run.run_id);
      setStatus((previous) => applyDeploymentStackRun(previous, next));
      setNotice("Retrying the Vercel Deployment Dashboard release.");
    } catch (error) {
      setActionError(
        error instanceof Error ? error.message : "Retrying the Vercel Deployment Dashboard release failed.",
      );
    } finally {
      setAction(null);
    }
  }

  async function refreshWaitingRun() {
    const run = status?.latest_run;
    const actionName = run?.waiting_checkpoint?.wait_kind;
    if (!run || run.status !== "waiting" || !actionName || action) return;
    setAction("refresh");
    setActionError("");
    setNotice("");
    try {
      const next = await refreshDeploymentStackRun(run.run_id, actionName);
      setStatus((previous) => applyDeploymentStackRun(previous, next));
      setNotice(
        actionName === "build"
          ? "Refreshing image build status."
          : "Refreshing Vercel Deployment Dashboard status.",
      );
    } catch (error) {
      setActionError(
        error instanceof Error
          ? error.message
          : actionName === "build"
            ? "Refreshing image build status failed."
            : "Refreshing Vercel Deployment Dashboard status failed.",
      );
    } finally {
      setAction(null);
    }
  }

  return (
    <DeploymentStackPanel
      status={status}
      loading={loading}
      loadError={loadError}
      actionError={actionError}
      notice={notice}
      action={action}
      confirming={confirming}
      onRequestDeploy={() => {
        setActionError("");
        setConfirming(true);
      }}
      onConfirmDeploy={() => void confirmDeploy()}
      onCancelDeploy={() => setConfirming(false)}
      onRetry={() => void retryPartialRun()}
      onRefresh={() => void refreshWaitingRun()}
      onReload={reload}
    />
  );
}
