"use client";

import { useEffect, useMemo, useState, useSyncExternalStore } from "react";
import type { ApplyWritingModelResult } from "@dashboard/types";
import { Loader2, RefreshCw } from "lucide-react";
import { BackupTransferSection } from "@/components/settings/backup-transfer-section";
import { BlockedNotice } from "@/components/blocked-notice";
import { ConnectionsSection } from "@/components/settings/connections-section";
import { HostDefaultsSection } from "@/components/settings/host-defaults-section";
import { IssueImprovementSection } from "@/components/settings/issue-improvement-section";
import { QuotaRefresherSection } from "@/components/settings/quota-refresher-section";
import { GENERAL_SECTION_ID, SettingsSection, SettingsSectionNav } from "@/components/settings/section-nav";
import { WorkOnIssuesSection } from "@/components/settings/work-on-issues-section";
import { useFactorySettings, useHostConfig, useConnections } from "@/hooks/use-dashboard";
import {
  SettingsVisit,
  SettingsPanel,
  useSettingsDraft,
  useSettingsOperation,
  useSettingsVisit,
} from "@/components/settings/settings-visit";
import { settingsPanel, CONNECTION_PANELS } from "@/lib/settings-navigation";
import { formatDate } from "@/lib/format";

const STATUS_LABELS: Record<ApplyWritingModelResult["status"], string> = {
  applied: "Applied",
  unchanged: "Already set",
  skipped: "Skipped — model not usable there",
  no_t3: "No T3 Code",
  unreachable: "Unreachable",
};

const field =
  "w-full bg-canvas border border-hairline focus:border-primary rounded-lg px-3 py-2.5 sm:py-2 text-base sm:text-sm text-ink focus:outline-none";
const button =
  "inline-flex items-center justify-center gap-2 px-4 py-2.5 sm:py-2 rounded-lg text-sm font-semibold transition-colors disabled:opacity-50";

const subscribeHash = (listener: () => void) => {
  window.addEventListener("hashchange", listener);
  window.addEventListener("popstate", listener);
  return () => {
    window.removeEventListener("hashchange", listener);
    window.removeEventListener("popstate", listener);
  };
};

export default function SettingsPage() {
  return (
    <SettingsVisit>
      <SettingsContent />
    </SettingsVisit>
  );
}

function SettingsContent() {
  const hash = useSyncExternalStore(
    subscribeHash,
    () => window.location.hash,
    () => "",
  );
  const panel = settingsPanel(hash);
  const operation = useSettingsOperation();
  const visit = useSettingsVisit()!;
  const busy = useSyncExternalStore(visit.subscribe, () => visit.snapshot().busy, () => false);
  const settings = useFactorySettings();
  const saved = settings.settings;
  const hostStatus = useHostConfig().status;
  const connectionsStatus = useConnections().status;
  const loaded = saved !== null;
  useEffect(() => {
    if (!hash) return;
    const target = document.getElementById(hash.slice(1));
    if (target && !target.closest("[hidden]")) target.scrollIntoView({ block: "start" });
  }, [hash, panel, loaded, hostStatus, connectionsStatus]);
  const repoCatalog = settings.catalog;
  // Unsaved edits overlay the saved record; clearing the draft returns the form to what is saved.
  const [draft, setDraft] = useState<{
    writingModel?: string;
    defaultRepo?: string;
    workOnIssues?: string;
    issueImprovement?: string;
  }>({});
  const writingModel = draft.writingModel ?? saved?.writing_model ?? "";
  const defaultRepo = draft.defaultRepo ?? saved?.default_repository ?? "";
  const workOnIssues = draft.workOnIssues ?? saved?.work_on_issues_template ?? "";
  const issueImprovement = draft.issueImprovement ?? saved?.issue_improvement_prompt ?? "";
  const setWritingModel = (value: string) => setDraft((d) => ({ ...d, writingModel: value }));
  const setDefaultRepo = (value: string) => setDraft((d) => ({ ...d, defaultRepo: value }));
  const setWorkOnIssues = (value: string) => setDraft((d) => ({ ...d, workOnIssues: value }));
  const setIssueImprovement = (value: string) => setDraft((d) => ({ ...d, issueImprovement: value }));
  const [saving, setSaving] = useState<"general" | "prompts" | null>(null);
  const [promptError, setPromptError] = useState("");
  const [applying, setApplying] = useState(false);
  const [error, setError] = useState("");
  const [results, setResults] = useState<ApplyWritingModelResult[] | null>(null);

  const options = saved?.options ?? [];
  const selected = options.find((o) => o.id === writingModel);
  const modelDirty = !!saved && writingModel !== saved.writing_model;
  const repoDirty = !!saved && defaultRepo !== (saved.default_repository ?? "");
  const workDirty = !!saved && workOnIssues !== (saved.work_on_issues_template ?? "");
  const improvementDirty = !!saved && issueImprovement !== (saved.issue_improvement_prompt ?? "");
  const dirty = modelDirty || repoDirty;
  const promptsDirty = workDirty || improvementDirty;
  const textEmpty = !workOnIssues.trim() || !issueImprovement.trim();
  useSettingsDraft("factory_settings.writing_model", modelDirty, () =>
    setDraft((d) => ({ ...d, writingModel: undefined })),
  );
  useSettingsDraft("factory_settings.default_repository", repoDirty, () =>
    setDraft((d) => ({ ...d, defaultRepo: undefined })),
  );
  useSettingsDraft("factory_settings.work_on_issues_template", workDirty, () =>
    setDraft((d) => ({ ...d, workOnIssues: undefined })),
  );
  useSettingsDraft("factory_settings.issue_improvement_prompt", improvementDirty, () =>
    setDraft((d) => ({ ...d, issueImprovement: undefined })),
  );
  const repoChoices = useMemo(() => {
    const names = repoCatalog.repos.map((r) => r.full_name);
    if (defaultRepo && !names.includes(defaultRepo)) names.unshift(defaultRepo);
    return names;
  }, [repoCatalog.repos, defaultRepo]);

  async function save(category: "general" | "prompts") {
    if (!saved || saving || (category === "prompts" && textEmpty)) return;
    setSaving(category);
    const report = category === "general" ? setError : setPromptError;
    report("");
    const outcome = await settings.save(
      category === "general"
        ? { writingModel, defaultRepository: defaultRepo }
        : { workOnIssuesTemplate: workOnIssues, issueImprovementPrompt: issueImprovement },
    );
    if (outcome.ok)
      setDraft((d) =>
        category === "general"
          ? { ...d, writingModel: undefined, defaultRepo: undefined }
          : { ...d, workOnIssues: undefined, issueImprovement: undefined },
      );
    else report(outcome.error);
    setSaving(null);
  }

  async function applyToRunning() {
    if (applying || modelDirty) return;
    setApplying(true);
    setError("");
    const outcome = await settings.applyToRunning();
    if (outcome.ok) setResults(outcome.results);
    else setError(outcome.error);
    setApplying(false);
  }

  return (
    <div className="space-y-5 sm:space-y-6 max-w-6xl">
      <div className="space-y-1">
        <h2 className="text-xl sm:text-2xl font-bold tracking-tight text-ink">Factory Settings</h2>
        <p className="text-xs sm:text-sm text-muted">
          Shared by every operator. Last saved:{" "}
          <span id="settings-last-saved" className="text-ink">
            {saved?.updated_at ? formatDate(saved.updated_at) : "not saved yet — using defaults"}
          </span>
        </p>
      </div>

      {busy && <p role="status" className="text-sm text-muted">A Settings operation is in progress. You can keep browsing categories.</p>}

      <div className="grid gap-6 md:grid-cols-[13rem_minmax(0,1fr)]">
        <SettingsSectionNav selected={panel} />
        <div className="min-w-0">
          <SettingsPanel selected={panel} id="settings-general">
            <SettingsSection
              id={GENERAL_SECTION_ID}
              title="General"
              description="The Writing Model and Default Repository shared by every operator."
            >
              {!saved ? (
                <div className="py-10 text-center text-sm text-muted">Loading settings…</div>
              ) : (
                <>
                  <section
                    id="settings-writing-model"
                    className="bg-surface-soft border border-hairline rounded-2xl p-4 sm:p-6 shadow-sm space-y-4"
                  >
                    <div>
                      <h3 className="text-base font-semibold text-ink">Writing Model</h3>
                      <p className="text-xs sm:text-sm text-muted">
                        One model, no fallback. It drafts Scratchpad Issues and is selected in T3 Code for
                        source-control writing and text generation in newly launched sandboxes.
                      </p>
                    </div>
                    <select
                      id="settings-writing-model-select"
                      aria-label="Writing Model"
                      className={field}
                      value={writingModel}
                      onChange={(e) => setWritingModel(e.target.value)}
                    >
                      {options.map((o) => (
                        <option key={o.id} value={o.id}>
                          {o.label}
                        </option>
                      ))}
                    </select>
                    <ul className="space-y-1.5" aria-label="Provider readiness for Scratchpad Issues">
                      {options.map((o) => (
                        <li key={o.id} className="flex flex-wrap items-baseline gap-x-2 text-xs sm:text-sm">
                          <span
                            className={`inline-block px-2 py-0.5 rounded-full border text-[11px] ${
                              o.issues_ready
                                ? "bg-success/15 border-success/40 text-ink"
                                : "bg-error/10 border-error/30 text-error"
                            }`}
                          >
                            {o.issues_ready ? "Ready" : "Needs attention"}
                          </span>
                          <span className="text-ink">{o.label}</span>
                          <span className="text-muted break-words">{o.issues_detail}</span>
                        </li>
                      ))}
                    </ul>
                    {selected && !selected.issues_ready && (
                      <p role="status" className="text-xs text-error">
                        Scratchpad Issues will fail with this model until its credentials are ready. Sandboxes can still
                        use it where the provider is signed in.
                      </p>
                    )}
                    <p className="text-xs text-muted">
                      Saving affects Scratchpad Issues immediately and every sandbox launched afterwards, including
                      snapshot resumes. Running sandboxes keep their current T3 settings until you apply it below.
                    </p>
                  </section>

                  <section
                    id="settings-default-repository"
                    className="bg-surface-soft border border-hairline rounded-2xl p-4 sm:p-6 shadow-sm space-y-4"
                  >
                    <div>
                      <h3 className="text-base font-semibold text-ink">Default Repository</h3>
                      <p className="text-xs sm:text-sm text-muted">
                        Preselected in the Launch Sandbox form, the Builder, and new Issue Drafts. Choose another
                        repository there at any time, or clear it here for no preselection.
                      </p>
                    </div>
                    <div className="flex flex-col sm:flex-row gap-2">
                      <select
                        id="settings-default-repository-select"
                        aria-label="Default Repository"
                        className={field}
                        value={defaultRepo}
                        onChange={(e) => setDefaultRepo(e.target.value)}
                      >
                        <option value="">None — no preselection</option>
                        {repoChoices.map((name) => (
                          <option key={name} value={name}>
                            {name}
                          </option>
                        ))}
                      </select>
                      <button
                        type="button"
                        className={`${button} bg-surface-card border border-hairline text-ink hover:bg-canvas`}
                        disabled={settings.refreshingRepositories}
                        onClick={() => void operation(() => settings.refreshRepositories())}
                      >
                        <RefreshCw className={`w-3.5 h-3.5 ${settings.refreshingRepositories ? "animate-spin" : ""}`} />
                        {settings.refreshingRepositories ? "Refreshing…" : "Refresh repositories"}
                      </button>
                    </div>
                    <BlockedNotice featureId="repository-catalog" />
                  </section>

                  {error && (
                    <div
                      role="alert"
                      className="p-3 rounded-lg bg-error/10 border border-error/30 text-xs text-error break-words"
                    >
                      {error}
                    </div>
                  )}

                  <div className="flex flex-col sm:flex-row gap-2.5">
                    <button
                      id="settings-save-btn"
                      type="button"
                      disabled={saving !== null || !dirty}
                      onClick={() => void operation(() => save("general"))}
                      className={`${button} bg-primary hover:bg-primary-active text-on-primary`}
                    >
                      {saving === "general" && <Loader2 className="w-4 h-4 animate-spin" />}
                      {saving === "general" ? "Saving…" : "Save General"}
                    </button>
                    <button
                      id="settings-apply-btn"
                      type="button"
                      disabled={applying || modelDirty}
                      title={modelDirty ? "Save your changes first" : undefined}
                      onClick={() => void operation(applyToRunning)}
                      className={`${button} bg-surface-card border border-hairline text-ink hover:bg-canvas`}
                    >
                      {applying && <Loader2 className="w-4 h-4 animate-spin" />}
                      {applying ? "Applying…" : "Apply saved Writing Model to running sandboxes"}
                    </button>
                  </div>

                  {results && (
                    <section
                      id="settings-apply-results"
                      className="bg-surface-soft border border-hairline rounded-2xl p-4 space-y-2"
                    >
                      <h3 className="text-sm font-semibold text-ink">Apply results</h3>
                      {results.length === 0 ? (
                        <p className="text-xs text-muted">No running sandboxes.</p>
                      ) : (
                        <ul className="space-y-1.5">
                          {results.map((r) => (
                            <li key={r.sandbox_id} className="text-xs sm:text-sm break-words">
                              <span className="font-mono text-ink">{r.name}</span>{" "}
                              <span className="font-medium text-ink">{STATUS_LABELS[r.status]}</span>
                              {r.message && <span className="text-muted"> — {r.message}</span>}
                            </li>
                          ))}
                        </ul>
                      )}
                    </section>
                  )}
                </>
              )}
            </SettingsSection>
          </SettingsPanel>
          <SettingsPanel selected={panel} id="settings-issue-prompts">
            <SettingsSection
              id="settings-issue-prompts"
              title="Issue prompts"
              description="Instructions for preparing Issue Drafts and working on published issues."
            >
              {!saved ? (
                <p className="text-sm text-muted">Loading settings…</p>
              ) : (
                <>
                  <WorkOnIssuesSection
                    value={workOnIssues}
                    defaultText={saved.work_on_issues_default ?? ""}
                    onChange={setWorkOnIssues}
                  />

                  <IssueImprovementSection
                    value={issueImprovement}
                    defaultText={saved.issue_improvement_default ?? ""}
                    onChange={setIssueImprovement}
                  />

                  {promptError && (
                    <p role="alert" className="text-sm text-error">
                      {promptError}
                    </p>
                  )}
                  <button
                    id="settings-prompts-save-btn"
                    type="button"
                    disabled={saving !== null || !promptsDirty || textEmpty}
                    onClick={() => void operation(() => save("prompts"))}
                    className={`${button} bg-primary text-on-primary`}
                  >
                    {saving === "prompts" ? "Saving…" : "Save Issue prompts"}
                  </button>
                </>
              )}
            </SettingsSection>
          </SettingsPanel>
          <SettingsPanel selected={panel} id="settings-host-defaults">
            <HostDefaultsSection />
          </SettingsPanel>
          <div hidden={!CONNECTION_PANELS.some((p) => p.id === panel)}>
            <ConnectionsSection selected={panel} />
          </div>
          <SettingsPanel selected={panel} id="settings-quota-refresher">
            <QuotaRefresherSection />
          </SettingsPanel>
          <SettingsPanel selected={panel} id="settings-backup-transfer">
            <BackupTransferSection />
          </SettingsPanel>
        </div>
      </div>
    </div>
  );
}
