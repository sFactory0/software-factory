"use client";

import { useMemo, useState } from "react";
import type {
  CatalogFeature,
  FactoryAppView,
  LaunchStatusResponse,
  ModelChoice,
  SandboxSummary,
} from "@dashboard/types";
import { ExternalLink, Loader2, Rocket, Terminal } from "lucide-react";
import { LaunchProgressCard } from "@/components/builder/launch-progress-card";
import type { ConfirmedAdoption } from "@/lib/projects";

export function ProjectIntegrationPanel({
  repo,
  confirmedAdoption,
  catalog,
  integrationApps,
  activeLaunch,
  launching,
  models,
  sandboxes,
  defaultBranch,
  onLaunch,
  onDismissLaunch,
  onOpenApp,
  onRelaunchApp,
}: {
  repo: string;
  confirmedAdoption: ConfirmedAdoption | null;
  catalog: CatalogFeature[];
  integrationApps: FactoryAppView[];
  activeLaunch: LaunchStatusResponse | null;
  launching: boolean;
  models: ModelChoice[];
  sandboxes: SandboxSummary[];
  defaultBranch: string;
  onLaunch: (payload: {
    features: string[];
    signup_emails: string[];
    signup_open: boolean;
    detection: ConfirmedAdoption["detection"];
    expected_sha256: string;
    branch?: string;
    sandbox_id?: string;
    provider?: string;
    model?: string;
    thought_level?: string;
  }) => void | Promise<unknown>;
  onDismissLaunch: () => void;
  onOpenApp: (appId: string) => void;
  onRelaunchApp: (appId: string) => void;
}) {
  const [branch, setBranch] = useState("");
  const [sandboxId, setSandboxId] = useState("");
  const [modelKey, setModelKey] = useState("");

  const confirmedFeatures = useMemo(
    () => confirmedAdoption?.features ?? [],
    [confirmedAdoption],
  );

  const verifiableFeatures = useMemo(() => {
    const byId = new Map(catalog.map((c) => [c.id, c]));
    return confirmedFeatures.filter((fid) => byId.get(fid)?.verifiable ?? true);
  }, [confirmedFeatures, catalog]);

  const vmSandboxes = useMemo(
    () =>
      sandboxes.filter(
        (sb) =>
          sb.running &&
          sb.features &&
          sb.features.vm &&
          sb.features.t3,
      ),
    [sandboxes],
  );

  const selectedModel = useMemo(() => {
    if (modelKey) {
      const found = models.find((m) => `${m.provider}:${m.model}` === modelKey);
      if (found) return found;
    }
    return models.find((m) => m.is_default) ?? models[0] ?? null;
  }, [models, modelKey]);

  const verifyCommand = `modal-sandbox projects verify ${repo}${
    verifiableFeatures.length > 0 ? ` ${verifiableFeatures.join(" ")}` : ""
  }`;

  async function handleLaunch() {
    if (!confirmedAdoption || launching) return;
    await onLaunch({
      features: confirmedAdoption.features,
      signup_emails: confirmedAdoption.signup_emails,
      signup_open: confirmedAdoption.signup_open,
      detection: confirmedAdoption.detection,
      expected_sha256: confirmedAdoption.sha256,
      ...(branch.trim() ? { branch: branch.trim() } : defaultBranch ? { branch: defaultBranch } : {}),
      ...(sandboxId ? { sandbox_id: sandboxId } : {}),
      ...(selectedModel
        ? {
            provider: selectedModel.provider,
            model: selectedModel.model,
            ...(selectedModel.default_thought_level
              ? { thought_level: selectedModel.default_thought_level }
              : {}),
          }
        : {}),
    });
  }

  return (
    <section className="rounded-2xl border border-hairline bg-surface-soft p-4 sm:p-5 space-y-4">
      <div>
        <h3 className="text-sm font-semibold text-ink">Step 6 — Launch integration sandbox ($adopt-project)</h3>
        <p className="text-xs text-muted">
          Launches a VM Development Sandbox with the <code className="font-mono">$adopt-project</code> skill to install the confirmed packages, sync payload files, write glue, run checks, and open a pull request.
        </p>
      </div>

      {!confirmedAdoption ? (
        <div className="rounded-xl border border-hairline bg-canvas p-3.5 text-xs text-muted">
          Review and confirm the feature selection above to launch the Step-6 integration sandbox. Confirmation is kept only for this page session.
        </div>
      ) : (
        <div className="space-y-3">
          <div className="rounded-xl border border-hairline bg-canvas p-3 text-xs text-muted">
            Confirmed features:{" "}
            <span className="font-mono text-ink">{confirmedAdoption.features.join(", ") || "none"}</span>
            <span className="ml-2 font-mono text-[11px]">
              sha256 {confirmedAdoption.sha256.slice(0, 12)}…
            </span>
          </div>

          <div className="grid gap-2.5 sm:grid-cols-2">
            <label className="block text-xs font-medium text-body min-w-0">
              <span>Target branch</span>
              <input
                type="text"
                aria-label="Integration target branch"
                value={branch}
                onChange={(e) => setBranch(e.target.value)}
                placeholder={defaultBranch || "main"}
                className="mt-1 w-full rounded-lg border border-hairline bg-canvas px-3 py-2 font-mono text-base sm:text-xs text-ink placeholder:text-muted-soft focus:outline-none focus:border-primary"
              />
            </label>

            <label className="block text-xs font-medium text-body min-w-0">
              <span>Sandbox &amp; model</span>
              <select
                aria-label="Integration sandbox target"
                value={sandboxId}
                onChange={(e) => setSandboxId(e.target.value)}
                className="mt-1 w-full rounded-lg border border-hairline bg-canvas px-3 py-2 text-base sm:text-xs text-ink focus:outline-none focus:border-primary"
              >
                <option value="">Launch new VM sandbox</option>
                {vmSandboxes.map((sb) => (
                  <option key={sb.id} value={sb.id}>
                    Reuse {sb.name} ({sb.id})
                  </option>
                ))}
              </select>
            </label>
          </div>

          {models.length > 0 && (
            <label className="block text-xs font-medium text-body max-w-sm">
              <span>Builder model</span>
              <select
                aria-label="Integration builder model"
                value={selectedModel ? `${selectedModel.provider}:${selectedModel.model}` : ""}
                onChange={(e) => setModelKey(e.target.value)}
                className="mt-1 w-full rounded-lg border border-hairline bg-canvas px-3 py-2 text-base sm:text-xs text-ink focus:outline-none focus:border-primary"
              >
                {models.map((m) => (
                  <option key={`${m.provider}:${m.model}`} value={`${m.provider}:${m.model}`}>
                    {m.label}
                  </option>
                ))}
              </select>
            </label>
          )}

          <div className="flex justify-end">
            <button
              type="button"
              disabled={launching}
              onClick={() => void handleLaunch()}
              className="inline-flex items-center justify-center gap-1.5 px-4 py-2 rounded-lg bg-primary hover:bg-primary-active text-on-primary text-xs font-semibold disabled:opacity-45 disabled:cursor-not-allowed"
            >
              {launching ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Rocket className="w-3.5 h-3.5" />}
              <span>{launching ? "Starting integration sandbox…" : "Launch Step-6 integration sandbox"}</span>
            </button>
          </div>
        </div>
      )}

      {activeLaunch && (
        <LaunchProgressCard
          launch={activeLaunch}
          onDismiss={onDismissLaunch}
          onRetry={onRelaunchApp}
          onOpen={onOpenApp}
        />
      )}

      {integrationApps.length > 0 && (
        <div className="space-y-2">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-muted">
            Integration sandbox runs
          </div>
          <ul className="space-y-2">
            {integrationApps.map((app) => (
              <li
                key={app.app_id}
                className="rounded-xl border border-hairline bg-canvas p-3 text-xs flex flex-col sm:flex-row sm:items-center justify-between gap-2.5"
              >
                <div className="min-w-0 space-y-0.5">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="font-semibold text-ink">{app.title}</span>
                    <span className="px-2 py-0.5 rounded-full bg-surface-soft border border-hairline font-mono text-[10px]">
                      {app.status} · {app.runtime_status}
                    </span>
                    {app.worktree_branch && (
                      <span className="font-mono text-[11px] text-muted">{app.worktree_branch}</span>
                    )}
                  </div>
                  <div className="text-[11px] text-muted font-mono break-all">
                    {app.app_id}
                    {app.sandbox_id ? ` · ${app.sandbox_id}` : ""}
                    {app.adoption_sha256 ? ` · sha256 ${app.adoption_sha256.slice(0, 12)}…` : ""}
                  </div>
                  {app.last_error && <div className="text-error">{app.last_error}</div>}
                </div>

                <div className="flex flex-wrap gap-2 flex-shrink-0">
                  {app.status === "ready" && app.runtime_status === "running" && (
                    <button
                      type="button"
                      onClick={() => onOpenApp(app.app_id)}
                      className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-primary hover:bg-primary-active text-on-primary font-semibold"
                    >
                      <span>Open in T3</span>
                      <ExternalLink className="w-3 h-3" />
                    </button>
                  )}
                  {app.status === "failed" && (
                    <button
                      type="button"
                      onClick={() => onRelaunchApp(app.app_id)}
                      className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-hairline bg-surface-soft hover:bg-surface-card text-ink font-semibold"
                    >
                      <span>Retry launch</span>
                    </button>
                  )}
                </div>
              </li>
            ))}
          </ul>
        </div>
      )}

      {confirmedAdoption && (
        <div className="rounded-xl border border-hairline bg-canvas p-3 text-xs space-y-1">
          <div className="font-semibold text-ink flex items-center gap-1.5">
            <Terminal className="w-3.5 h-3.5 text-muted" />
            <span>Step 5 — Post-merge verification (run after merging the integration PR)</span>
          </div>
          <code className="block font-mono text-[11px] text-body break-all">{verifyCommand}</code>
        </div>
      )}
    </section>
  );
}
