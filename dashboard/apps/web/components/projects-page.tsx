"use client";

import { useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import type {
  AdoptionPreview,
  CachedGitHubRepo,
  AdoptProjectSkill,
  Decision,
  LaunchStatusResponse,
  ModelChoice,
  Project,
  ProjectDetail,
  ProjectDetection,
  ProjectProvisionResult,
  ProjectStatus,
  ProjectWorkflow,
  SandboxSummary,
} from "@dashboard/types";
import { GitBranch, Layers, RefreshCw } from "lucide-react";
import { DecisionCard } from "@/components/decision-card";
import { ConnectRepoPanel } from "@/components/projects/connect-repo-panel";
import { ProjectComparisonPanel } from "@/components/projects/project-comparison-panel";
import { ProjectDetectionPanel } from "@/components/projects/project-detection-panel";
import { ProjectEnvironmentsPanel } from "@/components/projects/project-environments-panel";
import { ProjectIntegrationPanel } from "@/components/projects/project-integration-panel";
import { ProjectMethodPanel } from "@/components/projects/project-method-panel";
import { ProjectStatusPanel } from "@/components/projects/project-status-panel";
import { ProjectVercelPanel } from "@/components/projects/project-vercel-panel";
import { useSearchQuery } from "@/components/search-query";
import { DashboardContext } from "@/hooks/use-dashboard";
import { useModule } from "@/hooks/use-module";
import { useProjects } from "@/hooks/use-projects";
import type { Dashboard } from "@/lib/dashboard";
import { createLaunchObserver, type LaunchObserver } from "@/lib/launch-observer";
import {
  connectProject,
  createProjectDecision,
  detectProjectFeatures,
  fetchProjectDetail,
  fetchProjectStatus,
  importProjectRecords,
  launchProjectIntegration,
  previewProjectAdoption,
  provisionProject,
} from "@/lib/projects";

export interface ProjectsPageProps {
  projects?: Project[] | null;
  error?: string | null;
  initialRepo?: string | null;
  initialDetail?: ProjectDetail | null;
  initialDetection?: ProjectDetection | null;
  initialProvisionResult?: ProjectProvisionResult | null;
  initialWorkflow?: ProjectWorkflow | null;
  initialSkill?: AdoptProjectSkill | null;
}

function ProjectsWithDashboard({
  dashboard,
  initialRepo,
}: {
  dashboard: Dashboard;
  initialRepo?: string | null;
}) {
  const { projects, error, reload: reloadProjects } = useProjects();
  const settings = useModule(dashboard.factorySettings);
  const builder = useModule(dashboard.builder);
  const inventory = useModule(dashboard.inventory);
  const decisionsState = useModule(dashboard.decisions);

  return (
    <ProjectsWorkspace
      projects={projects}
      error={error}
      initialRepo={initialRepo}
      catalogRepos={settings.catalog.repos ?? []}
      refreshingCatalog={settings.refreshingRepositories}
      models={builder.models}
      sandboxes={inventory.sandboxes}
      answeringId={decisionsState.answeringId}
      onRefreshCatalog={() => dashboard.factorySettings.refreshRepositories()}
      onReloadProjects={reloadProjects}
      onReloadInventory={() => dashboard.inventory.reloadSilently()}
      onOpenApp={(appId) => void dashboard.inventory.openFactoryApp({ app_id: appId })}
      onAnswerDecision={(id, payload) => dashboard.decisions.answer(id, payload)}
      onUpsertDecision={(d) => dashboard.decisions.upsert(d)}
      onNotify={dashboard.feedback.notify}
    />
  );
}

function ProjectsWorkspace({
  projects,
  error,
  initialRepo = null,
  initialDetail = null,
  initialDetection = null,
  initialProvisionResult = null,
  initialWorkflow = null,
  initialSkill = null,
  catalogRepos = [],
  refreshingCatalog = false,
  models = [],
  sandboxes = [],
  answeringId = null,
  onRefreshCatalog,
  onReloadProjects,
  onReloadInventory,
  onOpenApp,
  onAnswerDecision,
  onUpsertDecision,
  onNotify,
}: ProjectsPageProps & {
  catalogRepos?: CachedGitHubRepo[];
  refreshingCatalog?: boolean;
  models?: ModelChoice[];
  sandboxes?: SandboxSummary[];
  answeringId?: string | null;
  onRefreshCatalog?: () => Promise<unknown>;
  onReloadProjects?: () => Promise<void>;
  onReloadInventory?: () => Promise<void>;
  onOpenApp?: (appId: string) => void;
  onAnswerDecision?: (
    id: string,
    payload: { decision: "approved" | "declined"; expected_sha256: string; note?: string },
  ) => Promise<Decision | null>;
  onUpsertDecision?: (d: Decision) => void;
  onNotify?: (message: string, type?: "success" | "error" | "info") => void;
}) {
  const { searchQuery } = useSearchQuery();
  const [selectedRepo, setSelectedRepo] = useState<string | null>(initialRepo);
  const [detail, setDetail] = useState<ProjectDetail | null>(initialDetail);
  const [detailRefreshing, setDetailRefreshing] = useState(false);
  const [detailError, setDetailError] = useState<{ repo: string; message: string } | null>(null);
  const [connecting, setConnecting] = useState(false);
  const [detecting, setDetecting] = useState(false);
  const [detection, setDetection] = useState<ProjectDetection | null>(initialDetection);
  const [status, setStatus] = useState<ProjectStatus | null>(null);
  const [statusLoading, setStatusLoading] = useState(false);
  const [statusError, setStatusError] = useState<string | null>(null);
  const [preview, setPreview] = useState<AdoptionPreview | null>(null);
  const [previewing, setPreviewing] = useState(false);
  const [savingDecision, setSavingDecision] = useState(false);
  const [provisioning, setProvisioning] = useState(false);
  const [provisionResult, setProvisionResult] = useState<ProjectProvisionResult | null>(initialProvisionResult);
  const [actionError, setActionError] = useState<string | null>(null);
  const [launchingIntegration, setLaunchingIntegration] = useState(false);
  const [activeLaunch, setActiveLaunch] = useState<LaunchStatusResponse | null>(null);
  const [importingRecords, setImportingRecords] = useState(false);

  const observerRef = useRef<LaunchObserver | null>(null);

  const filteredProjects = useMemo(() => {
    if (!projects) return projects;
    const q = searchQuery.toLowerCase().trim();
    if (!q) return projects;
    return projects.filter(
      (p) =>
        p.repo.toLowerCase().includes(q) ||
        p.features.some((f) => f.id.toLowerCase().includes(q)),
    );
  }, [projects, searchQuery]);

  const activeRepo = useMemo(() => {
    if (selectedRepo && projects?.some((p) => p.repo === selectedRepo)) return selectedRepo;
    if (initialRepo && projects?.some((p) => p.repo === initialRepo)) return initialRepo;
    return projects && projects.length > 0 ? projects[0].repo : null;
  }, [initialRepo, projects, selectedRepo]);

  const selectRepo = useCallback((repo: string) => {
    setSelectedRepo(repo);
    setDetection(null);
    setPreview(null);
    setProvisionResult(null);
    setStatus(null);
    setStatusError(null);
    setActionError(null);
  }, []);

  const loadDetail = useCallback(async (repo: string) => {
    setDetailRefreshing(true);
    setDetailError(null);
    try {
      const loaded = await fetchProjectDetail(repo);
      setDetail(loaded);
    } catch (err) {
      setDetailError({ repo, message: err instanceof Error ? err.message : String(err) });
    } finally {
      setDetailRefreshing(false);
    }
  }, []);

  useEffect(() => {
    if (!activeRepo || initialDetail?.repo === activeRepo) return;
    const controller = new AbortController();
    void fetchProjectDetail(activeRepo, controller.signal).then(
      (loaded) => {
        if (!controller.signal.aborted) {
          setDetail(loaded);
          setDetailError(null);
        }
      },
      (err) => {
        if (!controller.signal.aborted) {
          setDetailError({ repo: activeRepo, message: err instanceof Error ? err.message : String(err) });
        }
      },
    );
    return () => controller.abort();
  }, [activeRepo, initialDetail?.repo]);

  const activeDetail = activeRepo && detail?.repo === activeRepo ? detail : null;
  const activeDetailError =
    activeRepo && detailError?.repo === activeRepo ? detailError.message : null;
  const detailLoading =
    detailRefreshing ||
    (Boolean(activeRepo) && activeDetail === null && activeDetailError === null);

  useEffect(() => {
    const observer = createLaunchObserver({
      request: async (id, signal) => {
        const res = await fetch(`/api/launches/${encodeURIComponent(id)}`, { signal, cache: "no-store" });
        return { ok: res.ok, status: res.status, json: () => res.json() as Promise<LaunchStatusResponse> };
      },
      publish: (status) => setActiveLaunch(status),
      refresh: async () => {
        if (activeRepo) await loadDetail(activeRepo);
        if (onReloadInventory) await onReloadInventory();
      },
      setRequestId: () => undefined,
    });
    observerRef.current = observer;
    return () => {
      observer.destroy();
      observerRef.current = null;
    };
  }, [activeRepo, loadDetail, onReloadInventory]);

  const activeProject = useMemo(
    () => projects?.find((p) => p.repo === activeRepo) ?? null,
    [projects, activeRepo],
  );
  const projectDecisions = useMemo(() => activeDetail?.decisions ?? [], [activeDetail?.decisions]);
  const approvedDecisions = useMemo(
    () => projectDecisions.filter((d) => d.kind === "project-feature-adoption" && d.state === "approved"),
    [projectDecisions],
  );

  async function handleConnect(rawRepo: string) {
    setConnecting(true);
    setActionError(null);
    try {
      const created = await connectProject(rawRepo);
      if (onReloadProjects) await onReloadProjects();
      selectRepo(created.repo);
      onNotify?.(`Connected ${created.repo}`, "success");
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setActionError(msg);
      onNotify?.(`Connect failed: ${msg}`, "error");
    } finally {
      setConnecting(false);
    }
  }

  async function handleImportRecords() {
    setImportingRecords(true);
    setActionError(null);
    try {
      const result = await importProjectRecords();
      await onReloadProjects?.();
      const summary = `Imported ${result.imported}, skipped ${result.skipped}`;
      onNotify?.(
        result.conflicts.length
          ? `${summary}; ${result.conflicts.length} conflict(s) left unchanged.`
          : summary,
        result.conflicts.length ? "error" : "success",
      );
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setActionError(msg);
      onNotify?.(`Import failed: ${msg}`, "error");
    } finally {
      setImportingRecords(false);
    }
  }

  async function handleStatus() {
    if (!activeRepo) return;
    setStatusLoading(true);
    setStatusError(null);
    try {
      setStatus(await fetchProjectStatus(activeRepo));
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setStatusError(msg);
      onNotify?.(`Status failed: ${msg}`, "error");
    } finally {
      setStatusLoading(false);
    }
  }

  async function handleDetect() {
    if (!activeRepo) return;
    setDetecting(true);
    setActionError(null);
    setPreview(null);
    try {
      const report = await detectProjectFeatures(activeRepo);
      setDetection(report);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setActionError(msg);
      onNotify?.(`Detection failed: ${msg}`, "error");
    } finally {
      setDetecting(false);
    }
  }

  async function handlePreview(payload: {
    features: string[];
    signup_emails: string[];
    signup_open: boolean;
    detection: ProjectDetection | null;
  }): Promise<AdoptionPreview | null> {
    if (!activeRepo) return null;
    setPreviewing(true);
    setActionError(null);
    try {
      const next = await previewProjectAdoption(activeRepo, payload);
      setPreview(next);
      return next;
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setActionError(msg);
      return null;
    } finally {
      setPreviewing(false);
    }
  }

  async function handleSavePendingDecision(payload: {
    features: string[];
    signup_emails: string[];
    signup_open: boolean;
    detection: ProjectDetection | null;
  }): Promise<Decision | null> {
    if (!activeRepo) return null;
    setSavingDecision(true);
    setActionError(null);
    try {
      const created = await createProjectDecision(activeRepo, payload);
      onUpsertDecision?.(created);
      await loadDetail(activeRepo);
      onNotify?.(`Saved pending decision ${created.id}`, "success");
      return created;
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setActionError(msg);
      onNotify?.(`Failed saving decision: ${msg}`, "error");
      return null;
    } finally {
      setSavingDecision(false);
    }
  }

  async function handleApproveAndProvision(payload: {
    features: string[];
    signup_emails: string[];
    signup_open: boolean;
    detection: ProjectDetection | null;
    expected_sha256: string;
  }) {
    if (!activeRepo || !onAnswerDecision) return;
    setProvisioning(true);
    setActionError(null);
    try {
      const created = await createProjectDecision(activeRepo, {
        features: payload.features,
        signup_emails: payload.signup_emails,
        signup_open: payload.signup_open,
        detection: payload.detection,
      });
      onUpsertDecision?.(created);
      const approved = await onAnswerDecision(created.id, {
        decision: "approved",
        expected_sha256: payload.expected_sha256,
      });
      if (!approved) return;
      const result = await provisionProject(activeRepo, {
        decision_id: approved.id,
        expected_sha256: approved.sha256,
      });
      setProvisionResult(result);
      await loadDetail(activeRepo);
      onNotify?.(`Provisioned ${activeRepo}`, "success");
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setActionError(msg);
      onNotify?.(`Provisioning failed: ${msg}`, "error");
    } finally {
      setProvisioning(false);
    }
  }

  async function handleApproveExistingAndProvision(decision: Decision, note?: string) {
    if (!activeRepo || !onAnswerDecision) return;
    setProvisioning(true);
    setActionError(null);
    try {
      const approved = await onAnswerDecision(decision.id, {
        decision: "approved",
        expected_sha256: decision.sha256,
        ...(note ? { note } : {}),
      });
      if (!approved) return;
      const result = await provisionProject(activeRepo, {
        decision_id: approved.id,
        expected_sha256: approved.sha256,
      });
      setProvisionResult(result);
      await loadDetail(activeRepo);
      onNotify?.(`Provisioned ${activeRepo}`, "success");
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setActionError(msg);
      onNotify?.(`Provisioning failed: ${msg}`, "error");
    } finally {
      setProvisioning(false);
    }
  }

  async function handleProvisionForDecision(decision: Decision) {
    if (!activeRepo) return;
    setProvisioning(true);
    setActionError(null);
    try {
      const result = await provisionProject(activeRepo, {
        decision_id: decision.id,
        expected_sha256: decision.sha256,
      });
      setProvisionResult(result);
      await loadDetail(activeRepo);
      onNotify?.(`Provisioned ${activeRepo}`, "success");
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setActionError(msg);
      onNotify?.(`Provisioning failed: ${msg}`, "error");
    } finally {
      setProvisioning(false);
    }
  }

  async function handleLaunchIntegration(payload: {
    decision_id: string;
    branch?: string;
    sandbox_id?: string;
    provider?: string;
    model?: string;
    thought_level?: string;
  }) {
    if (!activeRepo) return;
    setLaunchingIntegration(true);
    setActionError(null);
    try {
      const accepted = await launchProjectIntegration(activeRepo, payload);
      await loadDetail(activeRepo);
      onReloadInventory?.();
      void observerRef.current?.track(accepted.request_id);
      onNotify?.(`Launched integration sandbox for ${activeRepo}`, "success");
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setActionError(msg);
      onNotify?.(`Integration launch failed: ${msg}`, "error");
    } finally {
      setLaunchingIntegration(false);
    }
  }

  async function handleRelaunchApp(appId: string) {
    try {
      const res = await fetch(`/api/apps/${encodeURIComponent(appId)}/relaunch`, { method: "POST" });
      if (!res.ok) throw new Error(`Relaunch failed (${res.status})`);
      const accepted = (await res.json()) as { request_id: string };
      void observerRef.current?.track(accepted.request_id);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setActionError(msg);
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-2">
        <div>
          <h2 className="text-base sm:text-lg font-semibold text-ink">Projects</h2>
          <p className="mt-1 text-xs text-muted">
            Adopt existing repositories, scan their default branch, run the Implementation Comparison, confirm Factory Features, provision Resource Plane resources on the Factory Host, and launch Step-6 integration sandboxes.
          </p>
        </div>
        {onReloadProjects && (
          <button
            type="button"
            onClick={() => void onReloadProjects()}
            className="inline-flex items-center justify-center gap-1.5 px-3 py-1.5 rounded-lg border border-hairline bg-surface-soft hover:bg-surface-card text-xs font-medium text-ink self-start sm:self-auto"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            <span>Refresh projects</span>
          </button>
        )}
      </div>

      <ConnectRepoPanel
        connectedProjects={projects ?? []}
        catalogRepos={catalogRepos}
        refreshingCatalog={refreshingCatalog}
        connecting={connecting}
        onRefreshCatalog={onRefreshCatalog}
        onConnect={handleConnect}
      />

      {error ? (
        <div role="alert" className="rounded-xl border border-danger/40 bg-danger/10 px-4 py-3 text-xs text-ink">
          Projects could not be loaded: {error}
        </div>
      ) : projects === null || projects === undefined ? (
        <div className="rounded-xl border border-hairline bg-surface-soft px-4 py-8 text-center text-xs text-muted">
          Loading connected projects...
        </div>
      ) : projects.length === 0 ? (
        <div className="rounded-xl border border-hairline bg-surface-soft px-4 py-8 text-center text-xs text-muted space-y-3">
          <p>No projects are connected yet. Connect an existing repository above to begin detection and adoption.</p>
          <button
            type="button"
            disabled={importingRecords}
            onClick={() => void handleImportRecords()}
            className="inline-flex items-center justify-center px-3 py-1.5 rounded-lg border border-hairline bg-canvas hover:bg-surface-card text-ink font-semibold disabled:opacity-45"
          >
            {importingRecords ? "Importing…" : "Import existing project records"}
          </button>
          <p className="text-[11px]">
            Copies the old <code className="font-mono">projects/</code>, <code className="font-mono">env/</code>,{" "}
            <code className="font-mono">decisions/</code>, <code className="font-mono">raw/</code> notes, and the pinned
            host key from the GitHub config repository once. Existing host records are never overwritten.
          </p>
        </div>
      ) : (
        <div className="space-y-4">
          <ul className="grid gap-3 lg:grid-cols-2" aria-label="Connected projects">
            {(filteredProjects ?? projects).map((project) => {
              const selected = project.repo === activeRepo;
              return (
                <li
                  key={project.repo}
                  className={`rounded-xl border p-4 space-y-3 transition-colors ${
                    selected
                      ? "border-primary/60 bg-primary/5"
                      : "border-hairline bg-surface-soft"
                  }`}
                >
                  <div className="flex items-start justify-between gap-2 min-w-0">
                    <div className="flex items-start gap-2 min-w-0">
                      <Layers className="mt-0.5 h-4 w-4 flex-shrink-0 text-primary" />
                      <div className="min-w-0">
                        <h3 className="truncate font-mono text-sm font-semibold text-ink" title={project.repo}>
                          {project.repo}
                        </h3>
                        <p className="text-[11px] text-muted">
                          {project.features.length} recorded feature{project.features.length === 1 ? "" : "s"}
                        </p>
                      </div>
                    </div>

                    <button
                      type="button"
                      onClick={() => selectRepo(project.repo)}
                      aria-pressed={selected}
                      className={`px-2.5 py-1 rounded-lg text-xs font-semibold flex-shrink-0 ${
                        selected
                          ? "bg-primary text-on-primary"
                          : "border border-hairline bg-canvas hover:bg-surface-card text-ink"
                      }`}
                    >
                      {selected ? "Selected" : "Manage"}
                    </button>
                  </div>

                  {project.features.length === 0 ? (
                    <p className="text-xs text-muted">No features recorded yet.</p>
                  ) : (
                    <div className="overflow-x-auto">
                      <table className="w-full text-left text-xs">
                        <thead className="text-[10px] uppercase tracking-wider text-muted">
                          <tr>
                            <th className="pb-1 pr-3 font-semibold">Feature</th>
                            <th className="pb-1 pr-3 font-semibold">Version</th>
                            <th className="pb-1 font-semibold">Verified commit</th>
                          </tr>
                        </thead>
                        <tbody className="font-mono text-body">
                          {project.features.map((feature) => (
                            <tr key={feature.id} className="border-t border-hairline/70">
                              <td className="py-1.5 pr-3 text-ink">{feature.id}</td>
                              <td className="py-1.5 pr-3">{feature.version}</td>
                              <td className="py-1.5" title={feature.verified_commit}>
                                <span className="inline-flex items-center gap-1">
                                  <GitBranch className="h-3 w-3 text-muted" />
                                  {feature.verified_commit.slice(0, 7)}
                                </span>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </li>
              );
            })}
          </ul>

          {activeProject && (
            <div className="space-y-4 pt-2 border-t border-hairline">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-sm sm:text-base font-semibold text-ink font-mono">
                  Project Adoption workspace · {activeProject.repo}
                </h3>
                {detailLoading && <span className="text-xs text-muted">Refreshing project details…</span>}
              </div>

              {activeDetailError && (
                <div role="alert" className="rounded-xl border border-error/40 bg-error/10 px-4 py-3 text-xs text-error">
                  Project details could not be loaded: {activeDetailError}
                </div>
              )}

              <ProjectStatusPanel
                key={`status-${activeProject.repo}`}
                repo={activeProject.repo}
                status={status}
                loading={statusLoading}
                error={statusError}
                onCheck={() => void handleStatus()}
              />

              <ProjectVercelPanel
                key={`vercel-${activeProject.repo}`}
                repo={activeProject.repo}
                initial={activeDetail?.vercel ?? null}
                onReload={() => loadDetail(activeProject.repo)}
                onNotify={onNotify}
              />

              <ProjectDetectionPanel
                key={activeProject.repo}
                repo={activeProject.repo}
                adoptedFeatures={activeProject.features}
                catalog={activeDetail?.feature_catalog ?? []}
                detection={detection}
                detecting={detecting}
                preview={preview}
                previewing={previewing}
                savingDecision={savingDecision}
                provisioning={provisioning}
                provisionResult={provisionResult}
                provisionReadiness={activeDetail?.provision_readiness ?? { ready: true, missing: [] }}
                error={actionError}
                onDetect={handleDetect}
                onPreview={handlePreview}
                onSavePendingDecision={handleSavePendingDecision}
                onApproveAndProvision={handleApproveAndProvision}
              />

              {activeDetail?.comparison && (
                <ProjectComparisonPanel
                  repo={activeProject.repo}
                  comparison={activeDetail.comparison}
                  onReload={() => loadDetail(activeProject.repo)}
                  onNotify={onNotify}
                />
              )}

              <ProjectEnvironmentsPanel environments={activeDetail?.environments ?? []} />

              {projectDecisions.length > 0 && (
                <section className="space-y-3">
                  <h4 className="text-xs font-semibold uppercase tracking-wider text-muted">
                    Decisions for {activeProject.repo} ({projectDecisions.length})
                  </h4>
                  <div className="space-y-3">
                    {projectDecisions.map((decision) => (
                      <DecisionCard
                        key={decision.id}
                        decision={decision}
                        busy={answeringId === decision.id || provisioning}
                        onAnswer={
                          onAnswerDecision
                            ? async (id, payload) => {
                                const updated = await onAnswerDecision(id, payload);
                                if (updated) await loadDetail(activeProject.repo);
                                return updated;
                              }
                            : undefined
                        }
                        onApproveAndProvision={handleApproveExistingAndProvision}
                        footer={
                          decision.kind === "project-feature-adoption" && decision.state === "approved" ? (
                            <div className="pt-2 border-t border-hairline flex flex-wrap items-center justify-between gap-2 text-xs">
                              <span className="text-muted">
                                Decision approved. Run or re-run Resource Plane provisioning on the Factory Host if needed.
                              </span>
                              <button
                                type="button"
                                disabled={provisioning}
                                onClick={() => void handleProvisionForDecision(decision)}
                                className="inline-flex items-center px-3 py-1.5 rounded-lg border border-hairline bg-canvas hover:bg-surface-card text-ink font-semibold disabled:opacity-45"
                              >
                                {provisioning ? "Provisioning…" : "Provision with this decision"}
                              </button>
                            </div>
                          ) : undefined
                        }
                      />
                    ))}
                  </div>
                </section>
              )}

              <ProjectIntegrationPanel
                key={`integration-${activeProject.repo}`}
                repo={activeProject.repo}
                approvedDecisions={approvedDecisions}
                catalog={activeDetail?.feature_catalog ?? []}
                integrationApps={activeDetail?.integration_apps ?? []}
                activeLaunch={activeLaunch}
                launching={launchingIntegration}
                models={models}
                sandboxes={sandboxes}
                defaultBranch={detection?.default_branch ?? "main"}
                onLaunch={handleLaunchIntegration}
                onDismissLaunch={() => observerRef.current?.dismiss()}
                onOpenApp={(appId) => onOpenApp?.(appId)}
                onRelaunchApp={(appId) => void handleRelaunchApp(appId)}
              />
            </div>
          )}
        </div>
      )}

      <ProjectMethodPanel initialWorkflow={initialWorkflow} initialSkill={initialSkill} />
    </div>
  );
}

export function ProjectsPage(props: ProjectsPageProps) {
  const dashboard = useContext(DashboardContext);
  if (props.projects !== undefined || !dashboard) {
    return <ProjectsWorkspace {...props} />;
  }
  return <ProjectsWithDashboard dashboard={dashboard} initialRepo={props.initialRepo} />;
}
