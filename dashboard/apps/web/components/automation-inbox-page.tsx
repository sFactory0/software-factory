"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { ArrowUpRight, CircleHelp, LoaderCircle, RefreshCw, Settings2 } from "lucide-react";
import { useAutomationInbox, useAutomations, useFactorySettings } from "@/hooks/use-dashboard";
import { addAutomationModel, OPTION_LABELS, PROVIDER_LABELS, setAutomationReasoningOption, switchAutomationModel, switchAutomationProvider, type AutomationSelection, type AutomationTask } from "@/lib/dashboard/automations";
import type { AutomationIssue, AutomationTaskSettings } from "@/lib/dashboard/automation-inbox";

const field = "w-full rounded-lg border border-hairline bg-canvas px-3 py-2 text-sm text-ink";
const button = "inline-flex items-center justify-center gap-2 rounded-lg border border-hairline bg-canvas px-3 py-2 text-sm font-medium hover:bg-surface-soft disabled:cursor-not-allowed disabled:opacity-45";
const primary = "inline-flex items-center justify-center gap-2 rounded-lg bg-primary px-4 py-2 text-sm font-semibold text-on-primary hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-45";
const card = "rounded-2xl border border-hairline bg-surface-card p-4 shadow-sm";
const busyStatuses = new Set(["queued", "running", "preparing", "checking", "publishing", "awaiting_input", "cancel_requested"]);

function runLabel(status: string) {
  return status.replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function updatedAt(value: string, withTime = false) {
  return `${new Intl.DateTimeFormat("en-US", {
    timeZone: "UTC",
    ...(withTime ? { dateStyle: "medium" as const, timeStyle: "short" as const } : { dateStyle: "medium" as const }),
  }).format(new Date(value))} UTC`;
}

function IssueAction({ issue, onRun, onInspect, canRun }: { issue: AutomationIssue; onRun: () => void; onInspect: () => void; canRun: boolean }) {
  const blocked = issue.blocked_by.length > 0 || issue.status === "blocked";
  if (issue.pr_url || issue.status === "pr_open") return <a className={button} href={issue.pr_url ?? undefined} target="_blank" rel="noreferrer" aria-label={`Open pull request for issue ${issue.number}`}>Open PR <ArrowUpRight className="h-4 w-4" /></a>;
  if (busyStatuses.has(issue.status) && issue.run_id) return <button className={button} onClick={onInspect}>Open run</button>;
  return <button className={primary} disabled={blocked || !canRun} title={blocked ? "Resolve the blockers or restore the issue’s ready-for-agent state." : !canRun ? "Configure and check repository run settings first." : undefined} onClick={onRun}>Run issue</button>;
}

export default function AutomationInboxPage() {
  const inbox = useAutomationInbox();
  const auto = useAutomations();
  const factory = useFactorySettings();
  const defaultRepo = factory.settings?.default_repository ?? "";
  const [showSettings, setShowSettings] = useState(false);
  const [draft, setDraft] = useState<Partial<AutomationTaskSettings>>({});
  const [advancedDraft, setAdvancedDraft] = useState<{ key: string; toolsText: string; dockerfile: string } | null>(null);
  const [advanced, setAdvanced] = useState(false);
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [settingsFormError, setSettingsFormError] = useState("");
  const seedDefaultRepository = inbox.seedDefaultRepository;
  const settingsDraft = draft.repo === inbox.repo ? draft : (inbox.settings ?? { repo: inbox.repo });
  const settingsKey = `${inbox.repo}:${inbox.settings?.id ?? "new"}:${inbox.settings?.revision ?? 0}`;
  const toolsText = advancedDraft?.key === settingsKey ? advancedDraft.toolsText : JSON.stringify(inbox.settings?.required_tools ?? [], null, 2);
  const dockerfile = advancedDraft?.key === settingsKey ? advancedDraft.dockerfile : (inbox.settings?.dockerfile ?? "");

  useEffect(() => { seedDefaultRepository(defaultRepo); }, [defaultRepo, seedDefaultRepository]);

  function chooseRepo(repo: string) {
    inbox.selectRepository(repo);
    setShowSettings(false);
  }

  const credentialsReady = Boolean(inbox.settings?.models.length && inbox.settings.models.every((selection) => auto.signIns.some((signIn) => signIn.id === selection.sign_in_id && signIn.provider === selection.provider && signIn.ready)));
  const isReady = Boolean(inbox.settings?.readiness?.ready && credentialsReady);
  const runsForRepo = inbox.runs.filter((run) => run.issue?.repo === inbox.repo).sort((a, b) => (b.started_at ?? b.scheduled_at ?? "").localeCompare(a.started_at ?? a.scheduled_at ?? ""));
  function issueWithRun(item: AutomationIssue): AutomationIssue {
    const run = inbox.runs.find((candidate) => candidate.issue?.repo === inbox.repo && candidate.issue.number === item.number);
    return run ? { ...item, status: run.status, run_id: run.id, pr_url: run.pr_url ?? item.pr_url } : item;
  }

  function addModel() {
    setDraft((previous) => {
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
    try { requiredTools = JSON.parse(toolsText); }
    catch { setSettingsFormError("Required tools must be valid JSON."); return; }
    if (!Array.isArray(requiredTools)) { setSettingsFormError("Required tools must be a JSON list."); return; }
    setSettingsFormError("");
    const taskPayload = {
      ...settingsDraft,
      name: settingsDraft.name || `${inbox.repo} issue automation`,
      repo: inbox.repo,
      branch: settingsDraft.branch || null,
      prompt: settingsDraft.prompt || "Implement the selected ready-for-agent issue. Read its complete specification, make the requested change, run appropriate checks, and open a pull request for review.",
      files: settingsDraft.files ?? {},
      dockerfile: advanced ? dockerfile : (settingsDraft.dockerfile ?? ""),
      required_tools: advanced ? requiredTools : (settingsDraft.required_tools ?? []),
      schedule_time: settingsDraft.schedule_time ?? "09:00",
      timezone: "Asia/Kolkata",
      grace_minutes: settingsDraft.grace_minutes ?? 30,
      deadline_minutes: Number(settingsDraft.deadline_minutes ?? 90),
      models: settingsDraft.models ?? [],
    };
    await inbox.saveSettings(taskPayload);
    setDraft(taskPayload);
  }

  async function checkSettings() {
    await inbox.checkSettings();
    await auto.load(true);
  }

  function inspect(runId: string) { void inbox.inspectRun(runId); setAnswers({}); }

  return <main className="mx-auto w-full max-w-7xl space-y-5 px-3 py-5 sm:px-6 lg:px-8">
    <header className="flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
      <div>
        <div className="mb-2 flex flex-wrap gap-2"><span className="rounded-full border border-primary/30 bg-primary/10 px-3 py-1 text-xs font-semibold text-primary-active">Issue inbox</span><Link className={button} href="/automations/tasks">Tasks and run history</Link></div>
        <p className="text-xs font-semibold uppercase tracking-[0.16em] text-primary-active">Factory Automations</p>
        <h1 className="mt-1 text-2xl font-bold tracking-tight sm:text-3xl">Ready for an agent</h1>
        <p className="mt-2 max-w-2xl text-sm text-muted">Choose one repository, fetch its open ready-for-agent issues, review the complete spec, then run one issue at a time.</p>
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
        <button type="button" className={primary} disabled={!inbox.repo || inbox.loading} onClick={() => void inbox.fetchIssues()}>{inbox.loading ? <LoaderCircle className="h-4 w-4 animate-spin" /> : <RefreshCw className="h-4 w-4" />}{inbox.fetched ? "Refresh issues" : "Fetch issues"}</button>
        {inbox.repo && <button type="button" className={button} onClick={() => { setShowSettings((open) => !open); }}><Settings2 className="h-4 w-4" />Repository settings</button>}
      </div>
      {inbox.repo && <div className="text-xs text-muted lg:col-span-2">{inbox.fetchedAt ? `Fetched ${updatedAt(inbox.fetchedAt, true)}` : "Issues have not been fetched yet."}</div>}
    </section>

    {showSettings && <section className={`${card} space-y-4`}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div><h2 className="text-lg font-semibold">Run settings · {inbox.repo}</h2><p className="mt-1 text-sm text-muted">These saved settings apply to issues in this repository. Saving never schedules or starts a run.</p></div>
        {inbox.settings && <button type="button" className={button} disabled={inbox.settingsSaving} onClick={() => void checkSettings()}>Check / Rebuild runtime</button>}
      </div>
      {inbox.settingsLoading && <p className="text-sm text-muted">Loading repository settings…</p>}
      {inbox.settingsError && <p role="alert" className="rounded-lg border border-error/40 bg-error/5 p-3 text-sm text-error">{inbox.settingsError} {inbox.settingsError.toLowerCase().includes("sign-in") || inbox.settingsError.toLowerCase().includes("credential") ? <Link className="underline" href="/providers">Open Providers</Link> : null}</p>}
      {!inbox.settingsLoading && !inbox.settings && !inbox.settingsError && <p className="rounded-lg border border-warning/40 bg-warning/5 p-3 text-sm">This repository has no saved run settings yet. Select a Provider Sign-in and model, then save once to enable issue runs.</p>}
      {(inbox.settings || !inbox.settingsLoading) && <div className="space-y-4">
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="text-sm">Base branch<input className={`${field} mt-1`} value={settingsDraft.branch ?? ""} placeholder={factory.catalog.repos.find((item) => item.full_name === inbox.repo)?.default_branch ?? "Repository default"} onChange={(e) => setDraft({ ...settingsDraft, branch: e.target.value })} /></label>
          <label className="text-sm">Run deadline (minutes)<input className={`${field} mt-1`} type="number" min="1" value={settingsDraft.deadline_minutes ?? 90} onChange={(e) => setDraft({ ...settingsDraft, deadline_minutes: Number(e.target.value) })} /></label>
        </div>
        <fieldset className="space-y-3 rounded-xl border border-hairline p-3">
          <legend className="px-1 text-sm font-semibold">Provider Sign-in and model</legend>
          {(settingsDraft.models ?? []).map((selection, index) => {
            const models = auto.models.filter((model) => model.provider === selection.provider);
            const selectedModel = models.find((model) => model.model === selection.model);
            const signIns = auto.signIns.filter((item) => item.provider === selection.provider);
            return <div className="grid gap-2 sm:grid-cols-2" key={`${selection.provider}-${index}`}>
              <label className="text-xs">Provider<select className={`${field} mt-1`} value={selection.provider} onChange={(e) => updateModel(index, switchAutomationProvider(e.target.value as AutomationTask["models"][number]["provider"], auto.models, auto.signIns) as Partial<AutomationSelection>)}>{["codex", "claude", "antigravity"].map((provider) => <option key={provider} value={provider}>{PROVIDER_LABELS[provider as keyof typeof PROVIDER_LABELS]}</option>)}</select></label>
              <label className="text-xs">Saved Sign-in<select className={`${field} mt-1`} value={selection.sign_in_id} onChange={(e) => updateModel(index, { sign_in_id: e.target.value })}><option value="">Select Sign-in</option>{signIns.map((item) => <option key={item.id} value={item.id}>{item.name}{item.ready ? "" : " · needs setup"}</option>)}</select>{!signIns.some((item) => item.id === selection.sign_in_id && item.ready) && <Link className="mt-1 inline-block text-primary-active underline" href="/providers">Set up this Provider</Link>}</label>
              <label className="text-xs sm:col-span-2">Model<select className={`${field} mt-1`} value={selection.model} onChange={(e) => updateModel(index, switchAutomationModel(selection.provider as AutomationSelection["provider"], e.target.value, auto.models))}>{models.map((choice) => <option key={choice.model} value={choice.model}>{choice.label}</option>)}</select></label>
              {selectedModel && <label className="text-xs sm:col-span-2">{OPTION_LABELS[selectedModel.option_key] ?? "Reasoning option"}<select className={`${field} mt-1`} value={String(selection.options[selectedModel.option_key] ?? "")} onChange={(e) => updateModel(index, { options: setAutomationReasoningOption(selection as AutomationSelection, selectedModel, e.target.value) })}>{selectedModel.options.map((option) => <option key={option} value={option}>{option}</option>)}</select></label>}
              <button type="button" className={`${button} text-xs sm:col-span-2 sm:justify-self-start`} onClick={() => setDraft((previous) => {
                const current = previous.repo === inbox.repo ? previous : (inbox.settings ?? { repo: inbox.repo });
                return { ...current, models: (current.models ?? []).filter((_, modelIndex) => modelIndex !== index) };
              })}>Remove this model</button>
            </div>;
          })}
          {!settingsDraft.models?.length && <p className="text-sm text-muted">No model selected. Add one to configure the run.</p>}
          <button type="button" className={button} onClick={addModel} disabled={!auto.signIns.length}>Add Provider Sign-in</button>
          {!auto.signIns.length && <p className="text-xs text-warning">No saved Sign-ins are available. <Link className="underline" href="/providers">Open Providers to sign in</Link>, then return here.</p>}
        </fieldset>
        <details open={advanced} onToggle={(e) => setAdvanced(e.currentTarget.open)} className="rounded-xl border border-hairline p-3">
          <summary className="cursor-pointer text-sm font-semibold">Advanced runtime tools</summary>
          <p className="mt-2 text-xs text-muted">Optional Dockerfile additions and required tool checks for this repository’s checked runtime.</p>
          <label className="mt-3 block text-sm">Dockerfile extension<textarea className={`${field} mt-1 font-mono`} rows={4} value={dockerfile} onChange={(e) => setAdvancedDraft({ key: settingsKey, toolsText, dockerfile: e.target.value })} /></label>
          <label className="mt-3 block text-sm">Required tools (JSON list)<textarea className={`${field} mt-1 font-mono`} rows={4} value={toolsText} onChange={(e) => setAdvancedDraft({ key: settingsKey, toolsText: e.target.value, dockerfile })} /></label>
        </details>
        {settingsFormError && <p role="alert" className="text-sm text-error">{settingsFormError}</p>}
        {inbox.settings?.readiness && <p className={`text-sm ${isReady ? "text-success" : "text-warning"}`}>{isReady ? "Runtime and Sign-ins ready" : !credentialsReady ? "A selected Provider Sign-in is missing or not ready. " : "Runtime needs a check: "}{!credentialsReady && <Link className="underline" href="/providers">Open Providers</Link>}{inbox.settings.readiness.detail}</p>}
        <div className="flex flex-wrap gap-2"><button type="button" className={primary} disabled={inbox.settingsSaving || !settingsDraft.models?.length} onClick={() => void saveSettings()}>{inbox.settingsSaving ? "Saving…" : "Save run settings"}</button>{inbox.settings && <button type="button" className={button} onClick={() => void checkSettings()}>Check / Rebuild</button>}</div>
      </div>}
    </section>}

    {inbox.error && <p role="alert" className="rounded-xl border border-error/40 bg-error/5 p-3 text-sm text-error">{inbox.error}{/sign-?in|credential|provider/i.test(inbox.error) && <> <Link className="underline" href="/providers">Open Providers</Link></>}</p>}

    <section className="grid gap-4 lg:grid-cols-[minmax(0,1.35fr)_minmax(18rem,0.65fr)]">
      <div className="space-y-3">
        <div className="flex items-end justify-between gap-3"><div><h2 className="text-lg font-semibold">Issue inbox</h2><p className="text-xs text-muted">Open issues labelled ready-for-agent, newest activity first.</p></div>{inbox.fetched && <span className="text-xs text-muted">{inbox.issues.length} shown</span>}</div>
        {!inbox.repo && <div className={`${card} flex items-start gap-3`}><CircleHelp className="mt-0.5 h-5 w-5 text-primary-active" /><p className="text-sm text-muted">Choose a repository to begin. Your Default Repository is preselected when configured.</p></div>}
        {inbox.repo && !inbox.fetched && !inbox.loading && <div className={card}><h3 className="font-medium">Ready when you are</h3><p className="mt-1 text-sm text-muted">Fetch issues to load the current open, ready-for-agent specs from {inbox.repo}. The list is never fetched automatically.</p></div>}
        {inbox.loading && <div role="status" className={`${card} flex items-center gap-2 text-sm text-muted`}><LoaderCircle className="h-4 w-4 animate-spin" />Fetching issues from GitHub…</div>}
        {inbox.fetched && !inbox.loading && !inbox.issues.length && <div className={card}><h3 className="font-medium">No ready issues found</h3><p className="mt-1 text-sm text-muted">There are no open issues labelled ready-for-agent in this repository. Create and review a spec first, then apply the label in GitHub.</p></div>}
        <div className="space-y-2">{inbox.issues.map((raw) => {
          const item = issueWithRun(raw);
          const selected = item.number === inbox.selectedNumber;
          return <article key={item.number} className={`rounded-xl border p-3 transition-colors ${selected ? "border-primary/50 bg-primary/5" : "border-hairline bg-surface-card"}`}>
            <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
              <button type="button" className="min-w-0 flex-1 text-left" onClick={() => inbox.selectIssue(selected ? null : item.number)} aria-expanded={selected}>
                <span className="flex flex-wrap items-center gap-2 text-xs text-muted"><span className="font-mono">#{item.number}</span><time dateTime={item.updated_at}>Updated {updatedAt(item.updated_at)}</time><span className="rounded-full bg-surface-soft px-2 py-0.5">{runLabel(item.status)}</span></span>
                <span className="mt-1 block font-semibold text-ink">{item.title}</span>
                <span className="mt-2 flex flex-wrap gap-1">{item.labels.map((label) => <span key={label} className="rounded-full border border-hairline bg-canvas px-2 py-0.5 text-[11px] text-muted">{label}</span>)}</span>
              </button>
              <div className="flex flex-wrap items-center gap-2"><IssueAction issue={item} canRun={isReady} onRun={() => void inbox.runIssue(item)} onInspect={() => item.run_id && inspect(item.run_id)} />{!isReady && !item.run_id && <button type="button" className="text-xs text-primary-active underline" onClick={() => setShowSettings(true)}>Configure settings</button>}</div>
            </div>
            {item.blocked_by.length > 0 && <p className="mt-3 text-xs text-warning">Blocked by {item.blocked_by.map((blocker) => <a key={blocker.number} href={blocker.url} target="_blank" rel="noreferrer" className="ml-1 underline">#{blocker.number} {blocker.title}</a>)}</p>}
            {selected && <div className="mt-4 space-y-3 border-t border-hairline pt-4">
              <div className="flex flex-wrap justify-between gap-2 text-xs text-muted"><a className="inline-flex items-center gap-1 text-primary-active underline" href={item.url} target="_blank" rel="noreferrer">Open issue on GitHub <ArrowUpRight className="h-3 w-3" /></a><span>Updated {updatedAt(item.updated_at, true)}</span></div>
              <pre className="max-h-[65vh] overflow-auto whitespace-pre-wrap break-words rounded-xl border border-hairline bg-canvas p-4 font-sans text-sm leading-6 text-ink">{item.body || "This issue has no body."}</pre>
              {item.status === "review_required" && <div role="status" className="rounded-lg border border-warning/40 bg-warning/5 p-3 text-sm">The issue changed since it was fetched. Review this refreshed specification, then choose Run issue again to confirm the new version.</div>}
              <IssueAction issue={item} canRun={isReady} onRun={() => void inbox.runIssue(item)} onInspect={() => item.run_id && inspect(item.run_id)} />
            </div>}
          </article>;
        })}</div>
        {inbox.nextCursor && <button type="button" className={`${button} w-full`} disabled={inbox.loadingMore} onClick={() => void inbox.loadMore()}>{inbox.loadingMore ? "Loading more issues…" : "Load more issues"}</button>}
      </div>

      <aside className="space-y-4">
        <section className={`${card} space-y-3`}>
          <div><h2 className="font-semibold">Execution queue</h2><p className="mt-1 text-xs text-muted">Local Factory run state updates automatically; this does not refresh GitHub issues.</p></div>
          {!runsForRepo.length && <p className="text-sm text-muted">No runs saved for this repository yet.</p>}
          {runsForRepo.map((run) => <div className="rounded-lg border border-hairline bg-canvas p-3" key={run.id}>
            <div className="flex items-center justify-between gap-2"><span className="text-sm font-medium">{run.issue?.number ? `#${run.issue.number} ` : ""}{run.issue?.title ?? `Run ${run.id.slice(0, 8)}`}</span><span className="rounded-full bg-surface-soft px-2 py-1 text-[10px]">{runLabel(run.status)}</span></div>
            <div className="mt-2 flex gap-3 text-xs"><button type="button" className="text-primary-active underline" onClick={() => inspect(run.id)}>Open run</button><Link className="text-primary-active underline" href={`/automations/runs/${encodeURIComponent(run.id)}`}>Run canvas</Link>{run.pr_url && <a className="text-primary-active underline" href={run.pr_url} target="_blank" rel="noreferrer">Open PR</a>}</div>
          </div>)}
        </section>
        {Object.values(inbox.runDetails).filter((run) => run.status === "awaiting_input").map((run) => <section key={run.id} className={`${card} space-y-3`}>
          <div><p className="text-xs font-semibold uppercase tracking-wide text-warning">Operator input needed</p><h2 className="mt-1 font-semibold">Run {run.id.slice(0, 8)} is waiting</h2><p className="mt-1 text-xs text-muted">Its deadline is paused while you answer.</p></div>
          {(run.pending_inputs ?? []).map((pending) => <fieldset className="space-y-2 rounded-lg border border-hairline p-3" key={pending.id}>
            <legend className="px-1 text-sm font-medium">{pending.header || pending.question}</legend>
            {pending.header && <p className="text-sm">{pending.question}</p>}
            {pending.options?.length ? <div className="space-y-2">{pending.options.map((option) => <label className="flex items-start gap-2 text-sm" key={option.label}><input type="radio" name={`${run.id}-${pending.id}`} value={option.label} checked={answers[pending.id] === option.label} onChange={() => setAnswers({ ...answers, [pending.id]: option.label })} /><span>{option.label}{option.description ? <span className="block text-xs text-muted">{option.description}</span> : null}</span></label>)}</div> : <textarea className={field} value={answers[pending.id] ?? ""} onChange={(e) => setAnswers({ ...answers, [pending.id]: e.target.value })} aria-label={pending.question} />}
            <button type="button" className={primary} disabled={inbox.answerBusy || !answers[pending.id]?.trim()} onClick={() => void inbox.answerRun(run.id, pending.id, { [pending.id]: answers[pending.id] })}>Send answer</button>
          </fieldset>)}
          <button type="button" className={button} onClick={() => void inbox.cancelRun(run.id)}>Cancel run</button>
        </section>)}
        {inbox.repo && <section className={`${card} space-y-2`}><p className="text-xs font-semibold uppercase tracking-wide text-muted">Repository readiness</p><p className="text-sm">{isReady ? "Ready to run" : "Setup required"}</p>{!isReady && <button type="button" className={button} onClick={() => setShowSettings(true)}>{inbox.settings ? "Finish run settings" : "Set up run settings"}</button>}</section>}
      </aside>
    </section>
  </main>;
}
