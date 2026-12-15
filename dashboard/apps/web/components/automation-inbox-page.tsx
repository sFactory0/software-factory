"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { ArrowUpRight, ChevronRight, CircleHelp, LoaderCircle, RefreshCw, Settings2 } from "lucide-react";
import AutomationDependencyGraph from "@/components/automation-dependency-graph";
import AutomationRunDetails from "@/components/automation-run-details";
import { useAutomationInbox, useAutomations, useFactorySettings } from "@/hooks/use-dashboard";
import {
  AUTOMATION_PROVIDERS,
  addAutomationModel,
  OPTION_LABELS,
  PROVIDER_LABELS,
  selectionUsable,
  setAutomationReasoningOption,
  switchAutomationModel,
  switchAutomationProvider,
  type AutomationSelection,
  type AutomationTask,
} from "@/lib/dashboard/automations";
import { SignInSelect } from "@/components/sign-ins/sign-in-select";
import { choiceOf, signInIdOf } from "@/lib/sign-ins/selection";
import type { AutomationIssue, RepositorySettings } from "@/lib/dashboard/automation-inbox";
import { issueWorkspaceHref } from "@/lib/dashboard/issue-links";
import { PROVIDERS_SETTINGS_PATH } from "@/lib/provider-links";

const field = "w-full rounded-lg border border-hairline bg-canvas px-3 py-2 text-sm text-ink";
const button = "inline-flex items-center justify-center gap-2 rounded-lg border border-hairline bg-canvas px-3 py-2 text-sm font-medium hover:bg-surface-soft disabled:cursor-not-allowed disabled:opacity-45";
const primary = "inline-flex items-center justify-center gap-2 rounded-lg bg-primary px-4 py-2 text-sm font-semibold text-on-primary hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-45";
const card = "rounded-2xl border border-hairline bg-surface-card p-4 shadow-sm";
const busyStatuses = new Set(["queued", "preparing", "running", "checking", "publishing", "awaiting_input", "cancel_requested"]);

function updatedAt(value: string, withTime = false) {
  if (!value || Number.isNaN(new Date(value).getTime())) return "Unknown";
  return `${new Intl.DateTimeFormat("en-US", {
    timeZone: "UTC",
    ...(withTime ? { dateStyle: "medium" as const, timeStyle: "short" as const } : { dateStyle: "medium" as const }),
  }).format(new Date(value))} UTC`;
}

function runLabel(status: string) {
  return status.replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}

export default function AutomationInboxPage({ initialRepo = "" }: { initialRepo?: string }) {
  const inbox = useAutomationInbox();
  const auto = useAutomations();
  const factory = useFactorySettings();
  const defaultRepo = factory.settings?.default_repository ?? "";
  const [view, setView] = useState<"list" | "dependencies">("list");
  const [readyOnly, setReadyOnly] = useState(true);
  const [showSettings, setShowSettings] = useState(false);
  const [draft, setDraft] = useState<Partial<RepositorySettings>>({});
  const [advancedDraft, setAdvancedDraft] = useState<{ key: string; toolsText: string; checksText: string; dockerfile: string } | null>(null);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [settingsFormError, setSettingsFormError] = useState("");

  const settingsDraft = draft.repo === inbox.repo ? draft : (inbox.settings ?? { repo: inbox.repo });
  const settingsKey = `${inbox.repo}:${inbox.settings?.revision ?? 0}`;
  const toolsText = advancedDraft?.key === settingsKey ? advancedDraft.toolsText : JSON.stringify(inbox.settings?.required_tools ?? [], null, 2);
  const checksText = advancedDraft?.key === settingsKey ? advancedDraft.checksText : JSON.stringify(inbox.settings?.required_checks ?? [], null, 2);
  const dockerfile = advancedDraft?.key === settingsKey ? advancedDraft.dockerfile : (inbox.settings?.dockerfile ?? "");

  const ensureRepository = inbox.seedDefaultRepository;
  const selectRepository = inbox.selectRepository;

  useEffect(() => {
    if (initialRepo) selectRepository(initialRepo);
    else ensureRepository(defaultRepo);
  }, [defaultRepo, initialRepo, ensureRepository, selectRepository]);

  function chooseRepo(repo: string) {
    selectRepository(repo);
    setShowSettings(false);
    setDraft({});
  }

  const credentialsReady = Boolean(inbox.settings?.models.length && inbox.settings.models.every((selection) => selectionUsable(selection, auto.signIns)));
  const isReady = Boolean(inbox.settings?.readiness?.ready && credentialsReady);
  const runsForRepo = inbox.runs.filter((run) => run.issue?.repo === inbox.repo).sort((a, b) => (b.started_at ?? b.scheduled_at ?? "").localeCompare(a.started_at ?? a.scheduled_at ?? ""));
  const activeRunFor = (issue: AutomationIssue) => runsForRepo.find((run) => run.issue?.number === issue.number && busyStatuses.has(run.status));
  const latestRunFor = (issue: AutomationIssue) => runsForRepo.find((run) => run.issue?.number === issue.number);
  const visibleIssues = useMemo(() => {
    const issues = inbox.snapshot?.issues ?? [];
    return readyOnly ? issues.filter((issue) => issue.ready) : issues;
  }, [inbox.snapshot, readyOnly]);

  function addModel() {
    return setDraft((previous) => {
      const current = previous.repo === inbox.repo ? previous : (inbox.settings ?? { repo: inbox.repo });
      return { ...current, models: addAutomationModel((current.models ?? []) as AutomationSelection[], auto.models, auto.signIns) };
    });
  }

  function updateModel(index: number, patch: Partial<AutomationSelection>) {
    setDraft((previous) => {
      const current = previous.repo === inbox.repo ? previous : (inbox.settings ?? { repo: inbox.repo });
      return { ...current, models: (current.models ?? []).map((model, i) => i === index ? { ...model, ...patch } : model) };
    });
  }

  async function saveSettings() {
    let requiredTools: unknown;
    let requiredChecks: unknown;
    try { requiredTools = JSON.parse(toolsText); }
    catch { setSettingsFormError("Required tools must be valid JSON."); return; }
    if (!Array.isArray(requiredTools)) { setSettingsFormError("Required tools must be a JSON list."); return; }
    try { requiredChecks = JSON.parse(checksText); }
    catch { setSettingsFormError("Required checks must be valid JSON."); return; }
    if (
      !Array.isArray(requiredChecks) ||
      requiredChecks.some(
        (argv) =>
          !Array.isArray(argv) ||
          !argv.length ||
          argv.some((part) => typeof part !== "string" || !part.trim()),
      )
    ) {
      setSettingsFormError("Required checks must be a list of nonempty argv string lists.");
      return;
    }
    setSettingsFormError("");
    const payload: Partial<RepositorySettings> = {
      ...settingsDraft,
      repo: inbox.repo,
      branch: settingsDraft.branch || null,
      dockerfile,
      required_tools: requiredTools as RepositorySettings["required_tools"],
      required_checks: requiredChecks as RepositorySettings["required_checks"],
      deadline_minutes: Number(settingsDraft.deadline_minutes ?? 90),
      models: settingsDraft.models ?? [],
    };
    await inbox.saveSettings(payload);
    setDraft(payload);
  }

  function inspect(runId: string) {
    setSelectedRunId(runId);
    void inbox.inspectRun(runId);
  }

  return <div className="space-y-5">
    <header className="flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
      <div>
        <div className="mb-2 flex flex-wrap gap-2">
          <span className={`${button} border-primary/30 bg-primary/10 text-primary-active`}>Issues</span>
          <Link className={button} href="/automations/tasks">Saved tasks</Link>
          <Link className={button} href="/automations/runs">Runs</Link>
        </div>
        <p className="text-xs font-semibold uppercase tracking-[0.16em] text-primary-active">Factory Automations</p>
        <h1 className="mt-1 text-2xl font-bold tracking-tight sm:text-3xl">Issues</h1>
        <p className="mt-2 max-w-3xl text-sm text-muted">One repository snapshot for List and Dependencies. Choose an Issue to review it, answer questions, and explicitly update, close, or implement it.</p>
      </div>
      <button type="button" className={button} onClick={() => void auto.load(true)}><RefreshCw className="h-4 w-4" />Refresh run status</button>
    </header>

    <section className={`${card} grid gap-4 lg:grid-cols-[minmax(0,1fr)_auto] lg:items-end`}>
      <label className="block text-sm font-medium">Repository
        <select className={`${field} mt-1.5`} value={inbox.repo} onChange={(event) => chooseRepo(event.target.value)}>
          <option value="">Choose a catalog repository</option>
          {factory.catalog.repos.map((repository) => <option value={repository.full_name} key={repository.full_name}>{repository.full_name}{repository.full_name === defaultRepo ? " · Default Repository" : ""}</option>)}
        </select>
      </label>
      <div className="flex flex-wrap gap-2">
        <button type="button" className={primary} disabled={!inbox.repo || inbox.loading || inbox.refreshing} onClick={() => void inbox.refreshIssues()}>{inbox.loading || inbox.refreshing ? <LoaderCircle className="h-4 w-4 animate-spin" /> : <RefreshCw className="h-4 w-4" />}{inbox.refreshing ? "Refreshing Issues…" : "Refresh Issues"}</button>
        {inbox.repo && <button type="button" className={button} onClick={() => setShowSettings((open) => !open)}><Settings2 className="h-4 w-4" />Repository settings</button>}
      </div>
      {inbox.repo && <div className="text-xs text-muted lg:col-span-2">{inbox.snapshot?.refreshed_at ? `Snapshot refreshed ${updatedAt(inbox.snapshot.refreshed_at, true)}` : "No saved Issue snapshot yet. Refresh Issues to load the complete repository view."}{inbox.error && inbox.snapshot ? ` Showing the last successful refresh from ${updatedAt(inbox.snapshot.refreshed_at, true)}.` : ""}</div>}
    </section>

    {showSettings && <section className={`${card} space-y-4`} aria-label="Repository settings">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div><h2 className="text-lg font-semibold">Repository settings · {inbox.repo}</h2><p className="mt-1 text-sm text-muted">Runtime requirements, required checks, deadline and saved model defaults are shared by Issue work and Saved tasks. Saving never schedules or starts work.</p></div>
        {inbox.settings && <button type="button" className={button} disabled={inbox.settingsSaving} onClick={() => void inbox.checkSettings()}>Check / Rebuild runtime</button>}
      </div>
      {inbox.settingsLoading && <p className="text-sm text-muted">Loading repository settings…</p>}
      {inbox.settingsError && <p role="alert" className="rounded-lg border border-error/40 bg-error/5 p-3 text-sm text-error">{inbox.settingsError} {/sign-?in|credential|provider/i.test(inbox.settingsError) ? <Link className="underline" href={PROVIDERS_SETTINGS_PATH}>Open Providers</Link> : null}</p>}
      {!inbox.settingsLoading && !inbox.settings && !inbox.settingsError && <p className="rounded-lg border border-warning/40 bg-warning/5 p-3 text-sm">This repository has no saved settings yet. Select a Provider Sign-in and model, then save once to enable Issue work.</p>}
      {(inbox.settings || !inbox.settingsLoading) && <div className="space-y-4">
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="text-sm">Base branch<input className={`${field} mt-1`} value={settingsDraft.branch ?? ""} placeholder={factory.catalog.repos.find((item) => item.full_name === inbox.repo)?.default_branch ?? "Repository default"} onChange={(e) => setDraft({ ...settingsDraft, repo: inbox.repo, branch: e.target.value })} /></label>
          <label className="text-sm">Run deadline (minutes)<input className={`${field} mt-1`} type="number" min="1" value={settingsDraft.deadline_minutes ?? 90} onChange={(e) => setDraft({ ...settingsDraft, repo: inbox.repo, deadline_minutes: Number(e.target.value) })} /></label>
        </div>
        <fieldset className="space-y-3 rounded-xl border border-hairline p-3">
          <legend className="px-1 text-sm font-semibold">Saved Provider Sign-in and model defaults</legend>
          {(settingsDraft.models ?? []).map((selection, index) => {
            const models = auto.models.filter((model) => model.provider === selection.provider);
            const selectedModel = models.find((model) => model.model === selection.model);
            const signIns = auto.signIns.filter((item) => item.provider === selection.provider);
            return <div className="grid gap-2 sm:grid-cols-2" key={`${selection.provider}-${index}`}>
              <label className="text-xs">Provider<select className={`${field} mt-1`} value={selection.provider} disabled={!auto.models.length} onChange={(e) => updateModel(index, switchAutomationProvider(e.target.value as AutomationTask["models"][number]["provider"], auto.models) as Partial<AutomationSelection>)}>{AUTOMATION_PROVIDERS.map((provider) => <option key={provider} value={provider}>{PROVIDER_LABELS[provider as keyof typeof PROVIDER_LABELS]}</option>)}</select></label>
              <div className="min-w-0 text-xs">
                <SignInSelect
                  id={`inbox-sign-in-${index}`}
                  label="Sign-in"
                  providerTitle={PROVIDER_LABELS[selection.provider] ?? selection.provider}
                  entries={signIns}
                  pendingLabel="Checking Sign-ins…"
                  value={choiceOf(selection.sign_in_id)}
                  disabled={false}
                  onChange={(choice) => updateModel(index, { sign_in_id: signInIdOf(choice) })}
                />
                {!selectionUsable(selection, auto.signIns) && <Link className="mt-1 inline-block text-primary-active underline" href={PROVIDERS_SETTINGS_PATH}>Set up this Provider</Link>}
              </div>
              <label className="text-xs sm:col-span-2">Model<select className={`${field} mt-1`} value={selection.model} disabled={!auto.models.length} onChange={(e) => updateModel(index, switchAutomationModel(selection.provider as AutomationSelection["provider"], e.target.value, auto.models))}>{models.map((choice) => <option key={choice.model} value={choice.model}>{choice.label}</option>)}</select></label>
              {selectedModel && <label className="text-xs sm:col-span-2">{OPTION_LABELS[selectedModel.option_key] ?? "Reasoning option"}<select className={`${field} mt-1`} value={String(selection.options[selectedModel.option_key] ?? "")} onChange={(e) => updateModel(index, { options: setAutomationReasoningOption(selection as AutomationSelection, selectedModel, e.target.value) })}><option value="">Default ({selectedModel.default_option})</option>{selectedModel.options.map((option) => <option key={option} value={option}>{option}</option>)}</select></label>}
              <button type="button" className={`${button} text-xs sm:col-span-2 sm:justify-self-start`} onClick={() => setDraft((previous) => {
                const current = previous.repo === inbox.repo ? previous : (inbox.settings ?? { repo: inbox.repo });
                return { ...current, models: (current.models ?? []).filter((_, modelIndex) => modelIndex !== index) };
              })}>Remove this model</button>
            </div>;
          })}
          {!settingsDraft.models?.length && <p className="text-sm text-muted">No model selected. Add one to configure Issue work.</p>}
          <button type="button" className={button} onClick={addModel} disabled={!auto.models.length || !auto.signIns.length}>Add Provider Sign-in</button>
          {!auto.models.length && <p className="text-xs text-muted">{auto.modelsLoaded ? "The backend Orchestration Spec declares no models." : "Model choices are loading from the backend Orchestration Spec. Controls stay disabled until the catalog is available."}</p>}
          {!auto.signIns.length && <p className="text-xs text-warning">No saved Sign-ins are available. <Link className="underline" href={PROVIDERS_SETTINGS_PATH}>Open Providers to sign in</Link>, then return here.</p>}
        </fieldset>
        <details className="rounded-xl border border-hairline p-3">
          <summary className="cursor-pointer text-sm font-semibold">Advanced runtime tools and checks</summary>
          <p className="mt-2 text-xs text-muted">Dockerfile additions and required tool checks define the checked runtime. Required checks are the only commands that authorize publication.</p>
          <label className="mt-3 block text-sm">Dockerfile extension<textarea className={`${field} mt-1 font-mono`} rows={4} value={dockerfile} onChange={(e) => setAdvancedDraft({ key: settingsKey, toolsText, checksText, dockerfile: e.target.value })} /></label>
          <label className="mt-3 block text-sm">Required tools (JSON list)<textarea className={`${field} mt-1 font-mono`} rows={4} value={toolsText} onChange={(e) => setAdvancedDraft({ key: settingsKey, toolsText: e.target.value, checksText, dockerfile })} /></label>
          <label className="mt-3 block text-sm">Required verification checks (JSON list of argv lists)<textarea className={`${field} mt-1 font-mono`} rows={4} value={checksText} onChange={(e) => setAdvancedDraft({ key: settingsKey, toolsText, checksText: e.target.value, dockerfile })} /></label>
        </details>
        {settingsFormError && <p role="alert" className="text-sm text-error">{settingsFormError}</p>}
        {inbox.settings?.readiness && <p className={`text-sm ${isReady ? "text-success" : "text-warning"}`}>{isReady ? "Runtime and Sign-ins ready" : !credentialsReady ? "A selected Provider Sign-in is missing or not ready. " : "Runtime needs a check: "}{!credentialsReady && <Link className="underline" href={PROVIDERS_SETTINGS_PATH}>Open Providers</Link>}{" · "}{inbox.settings.readiness.detail}</p>}
        <div className="flex flex-wrap gap-2"><button type="button" className={primary} disabled={inbox.settingsSaving || !settingsDraft.models?.length} onClick={() => void saveSettings()}>{inbox.settingsSaving ? "Saving…" : "Save repository settings"}</button>{inbox.settings && <button type="button" className={button} onClick={() => void inbox.checkSettings()}>Check / Rebuild</button>}</div>
      </div>}
    </section>}

    {inbox.error && <p role="alert" className="rounded-xl border border-error/40 bg-error/5 p-3 text-sm text-error">{inbox.error}{/sign-?in|credential|provider/i.test(inbox.error) && <> <Link className="underline" href={PROVIDERS_SETTINGS_PATH}>Open Providers</Link></>}</p>}

    <div className="flex flex-wrap items-center justify-between gap-3">
      <div role="tablist" aria-label="Issue views" className="flex gap-1 rounded-xl border border-hairline bg-surface-soft p-1">
        <button type="button" role="tab" aria-selected={view === "list"} className={`rounded-lg px-3 py-1.5 text-sm font-medium ${view === "list" ? "bg-canvas text-ink shadow-sm" : "text-muted"}`} onClick={() => setView("list")}>List</button>
        <button type="button" role="tab" aria-selected={view === "dependencies"} className={`rounded-lg px-3 py-1.5 text-sm font-medium ${view === "dependencies" ? "bg-canvas text-ink shadow-sm" : "text-muted"}`} onClick={() => setView("dependencies")}>Dependencies</button>
      </div>
      {view === "list" && <label className="flex items-center gap-2 text-sm text-muted"><input type="checkbox" checked={readyOnly} onChange={(event) => setReadyOnly(event.target.checked)} />Only ready-for-agent</label>}
    </div>

    {view === "list" && <section className="grid gap-4 lg:grid-cols-[minmax(0,1.35fr)_minmax(18rem,0.65fr)]">
      <div className="space-y-3">
        {!inbox.repo && <div className={`${card} flex items-start gap-3`}><CircleHelp className="mt-0.5 h-5 w-5 text-primary-active" /><p className="text-sm text-muted">Choose a repository to begin. Your Default Repository is preselected when configured.</p></div>}
        {inbox.repo && !inbox.snapshot && !inbox.loading && <div className={card}><h2 className="font-medium">No saved Issue snapshot</h2><p className="mt-1 text-sm text-muted">Refresh Issues to load every open Issue and its dependency context from {inbox.repo}. Refreshing never starts work.</p></div>}
        {inbox.loading && <div role="status" className={`${card} flex items-center gap-2 text-sm text-muted`}><LoaderCircle className="h-4 w-4 animate-spin" />Loading the saved Issue snapshot…</div>}
        {inbox.snapshot && !visibleIssues.length && <div className={card}><h2 className="font-medium">{readyOnly ? "No ready Issues found" : "No open Issues found"}</h2><p className="mt-1 text-sm text-muted">{readyOnly ? "Clear the ready-for-agent filter to see every open Issue, or label an Issue in GitHub." : `There are no open Issues in ${inbox.repo}.`}</p></div>}
        <div className="space-y-2">{visibleIssues.map((issue) => {
          const active = activeRunFor(issue);
          const latest = active ?? latestRunFor(issue);
          return <article key={issue.number} className="rounded-xl border border-hairline bg-surface-card p-3">
            <Link className="group flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between" href={issueWorkspaceHref(inbox.repo, issue.number)}>
              <span className="min-w-0 flex-1">
                <span className="flex flex-wrap items-center gap-2 text-xs text-muted"><span className="font-mono">#{issue.number}</span><time dateTime={issue.updated_at}>Updated {updatedAt(issue.updated_at)}</time>{issue.ready && <span className="rounded-full bg-success/10 px-2 py-0.5 text-success">ready-for-agent</span>}{issue.blocked && <span className="rounded-full bg-warning/10 px-2 py-0.5 text-warning">Blocked</span>}{latest && <span className="rounded-full bg-surface-soft px-2 py-0.5">{runLabel(latest.status)}</span>}</span>
                <span className="mt-1 block font-semibold text-ink group-hover:underline">{issue.title}</span>
                <span className="mt-2 flex flex-wrap gap-1">{issue.labels.map((label) => <span key={label} className="rounded-full border border-hairline bg-canvas px-2 py-0.5 text-[11px] text-muted">{label}</span>)}</span>
              </span>
              <span className={`${button} self-start`}>Open Issue <ChevronRight className="h-4 w-4" /></span>
            </Link>
          </article>;
        })}</div>
      </div>

      <aside className="space-y-4">
        <section className={`${card} space-y-3`}>
          <div><h2 className="font-semibold">Runs</h2><p className="mt-1 text-xs text-muted">Saved run state updates automatically; this does not refresh the Issue snapshot.</p></div>
          {!runsForRepo.length && <p className="text-sm text-muted">No runs saved for this repository yet.</p>}
          {runsForRepo.map((run) => <div className="rounded-lg border border-hairline bg-canvas p-3" key={run.id}>
            <div className="flex items-center justify-between gap-2"><span className="text-sm font-medium">{run.issue?.number ? `#${run.issue.number} ` : ""}{run.issue?.title ?? `Run ${run.id.slice(0, 8)}`}</span><span className="rounded-full bg-surface-soft px-2 py-1 text-[10px]">{runLabel(run.status)}</span></div>
            <div className="mt-2 flex gap-3 text-xs"><button type="button" className="text-primary-active underline" onClick={() => inspect(run.id)}>Open run</button><Link className="text-primary-active underline" href={`/automations/runs/${encodeURIComponent(run.id)}`}>Run canvas</Link>{run.pr_url && <a className="text-primary-active underline" href={run.pr_url} target="_blank" rel="noreferrer">Open PR</a>}</div>
          </div>)}
        </section>
        {Object.values(inbox.runDetails).filter((run) => run.issue?.repo === inbox.repo && (run.status === "awaiting_input" || run.id === selectedRunId)).map((run) => <AutomationRunDetails key={run.id}
          run={run} busy={inbox.answerBusy} onAnswer={async (requestId, answers) => {
            setSelectedRunId(run.id);
            await inbox.answerRun(run.id, requestId, answers);
          }}
          onCancel={() => inbox.cancelRun(run.id)} />)}
        {inbox.repo && <section className={`${card} space-y-2`}><p className="text-xs font-semibold uppercase tracking-wide text-muted">Repository readiness</p><p className="text-sm">{isReady ? "Ready to review and implement" : "Setup required"}</p>{!isReady && <button type="button" className={button} onClick={() => setShowSettings(true)}>{inbox.settings ? "Finish repository settings" : "Set up repository settings"}</button>}</section>}
      </aside>
    </section>}

    {view === "dependencies" && <AutomationDependencyGraph repo={inbox.repo} graph={inbox.snapshot} loading={inbox.loading} error={inbox.error} />}

    {inbox.snapshot?.refreshed_at && <p className="text-xs text-muted">This snapshot is historical. Each Issue page and every implementation revalidates live GitHub state before acting. <a className="inline-flex items-center gap-1 underline" href={`https://github.com/${inbox.repo}/issues`} target="_blank" rel="noreferrer">Open Issues on GitHub <ArrowUpRight className="h-3 w-3" /></a></p>}
  </div>;
}
