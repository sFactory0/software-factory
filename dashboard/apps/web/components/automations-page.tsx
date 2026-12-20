"use client";

import Link from "next/link";
import { CANCELLABLE_RUN_STATUSES, RESUMABLE_RUN_STATUSES } from "@dashboard/types";
import { useState } from "react";
import AutomationRegistrationCredentials from "@/components/automation-registration-credentials";
import AutomationRunDetails from "@/components/automation-run-details";
import { SignInSelect } from "@/components/sign-ins/sign-in-select";
import type { AutomationRunDetail } from "@/lib/dashboard/automation-inbox";
import { choiceOf, isUsable, signInIdOf } from "@/lib/sign-ins/selection";
import { useAutomationInbox, useAutomations, useFactorySettings } from "@/hooks/use-dashboard";
import {
  AUTOMATION_PROVIDERS,
  OPTION_LABELS,
  PROVIDER_LABELS,
  addAutomationModel,
  automationDraft,
  formatNextExecution,
  formatTimeZoneShort,
  isTaskEnableable,
  setAutomationReasoningOption,
  switchAutomationModel,
  switchAutomationProvider,
  type AutomationProvider,
  type AutomationSelection,
  type AutomationTask,
} from "@/lib/dashboard/automations";

const input = "w-full rounded-lg border border-hairline bg-canvas px-3 py-2 text-sm text-ink";
const button = "rounded-lg border border-hairline px-3 py-2 text-sm font-medium disabled:opacity-40";
const card = "space-y-3 rounded-xl border border-hairline bg-surface-soft p-4";
const toText = (v: unknown) => JSON.stringify(v ?? {}, null, 2);

export default function AutomationsPage() {
  const auto = useAutomations();
  const inbox = useAutomationInbox();
  const { catalog } = useFactorySettings();
  const [selectedId, setSelectedId] = useState("");
  const [draftState, setDraft] = useState<Partial<AutomationTask>>({});
  const [isNew, setIsNew] = useState(false);
  const [fileEdit, setFileEdit] = useState({ key: "", value: "{}" });
  const [toolEdit, setToolEdit] = useState({ key: "", value: "[]" });
  const [checksEdit, setChecksEdit] = useState({ key: "", value: "[]" });
  const [labelEdit, setLabelEdit] = useState({ key: "", value: "" });
  const [formError, setFormError] = useState("");

  const task = isNew ? null : (auto.tasks.find((t) => t.id === selectedId) ?? auto.tasks[0] ?? null);
  const draft = draftState.id === task?.id ? draftState : (!isNew && task ? automationDraft(task, auto.timezone) : draftState);
  const editorKey = `${draft.id ?? "new"}:${draft.revision ?? 0}`;
  const filesText = fileEdit.key === editorKey ? fileEdit.value : toText(draft.files);
  const toolsText = toolEdit.key === editorKey ? toolEdit.value : JSON.stringify(draft.required_tools ?? [], null, 2);
  const checksText = checksEdit.key === editorKey ? checksEdit.value : JSON.stringify(draft.required_checks ?? [], null, 2);
  const labelsText = labelEdit.key === editorKey ? labelEdit.value : (draft.issue_labels ?? []).join(", ");
  const setFilesText = (value: string) => setFileEdit({ key: editorKey, value });
  const setToolsText = (value: string) => setToolEdit({ key: editorKey, value });
  const setChecksText = (value: string) => setChecksEdit({ key: editorKey, value });

  function editTask(next: AutomationTask | Partial<AutomationTask> | null) {
    setIsNew(!next);
    setSelectedId(next?.id ?? "");
    setDraft(automationDraft(next as AutomationTask | undefined, auto.timezone));
    const key = `${next?.id ?? "new"}:${next?.revision ?? 0}`;
    setFileEdit({ key, value: toText(next?.files) });
    setToolEdit({ key, value: JSON.stringify(next?.required_tools ?? [], null, 2) });
    setChecksEdit({ key, value: JSON.stringify(next?.required_checks ?? [], null, 2) });
    setLabelEdit({ key, value: (next?.issue_labels ?? []).join(", ") });
    setFormError("");
  }

  function currentDraft(previous: Partial<AutomationTask>) {
    return previous.id === task?.id ? previous : (!isNew && task ? automationDraft(task, auto.timezone) : previous);
  }

  function field<K extends keyof AutomationTask>(key: K, value: AutomationTask[K]) {
    setDraft((d) => ({ ...currentDraft(d), [key]: value }));
  }

  function changeModel(i: number, patch: Partial<AutomationSelection>) {
    setDraft((d) => {
      const current = currentDraft(d);
      return { ...current, models: (current.models ?? []).map((m, n) => (n === i ? { ...m, ...patch } : m)) };
    });
  }

  function addModel() {
    setDraft((d) => {
      const current = currentDraft(d);
      return { ...current, models: addAutomationModel(current.models ?? [], auto.models, auto.signIns) };
    });
  }

  async function save() {
    const result = await auto.saveDraft(
      isNew ? null : task?.id ?? null,
      draft,
      filesText,
      toolsText,
      labelsText,
      draft.revision ?? task?.revision,
      checksText,
    );
    setFormError(result.error);
    if (result.task) {
      setSelectedId(result.task.id);
      setDraft(automationDraft(result.task, auto.timezone));
      setIsNew(false);
    }
  }

  const selectedRepo = catalog.repos.find((r) => r.full_name === draft.repo);
  const availableFor = (provider: string) => auto.signIns.filter((s) => s.provider === provider);
  const choicesFor = (provider: string) => auto.models.filter((m) => m.provider === provider);
  const canEnable = isTaskEnableable(task, auto.signIns);
  const nextRunText = formatNextExecution(task, auto.nextRuns, auto.timezone);

  return <div className="space-y-5">
    <header className="flex flex-wrap items-start justify-between gap-3">
      <div>
        <div className="mb-2 flex flex-wrap gap-2"><Link className={button} href="/automations">Issues</Link><span className={`${button} bg-primary/10 text-primary-active`}>Saved tasks</span><Link className={button} href="/automations/runs">Runs</Link></div>
        <h2 className="text-2xl font-bold">Saved tasks</h2>
        <p className="mt-1 text-sm text-muted">Reusable manual and scheduled work. Issue implementation runs are started from the Issues page, not here. Tasks reuse repository settings unless they override them; a run keeps its starting snapshot.</p>
      </div>
      <div className="flex flex-wrap gap-2">
        <Link className={button} href="/automations/runs/demo">Preview orchestration</Link>
        <button className={button} onClick={() => void auto.load(true)}>Refresh</button>
      </div>
    </header>
    {auto.error && <p role="alert" className="rounded-lg border border-error/40 p-3 text-sm text-error">{auto.error}</p>}
    {auto.catalogError && <p role="status" className="rounded-lg border border-warning/40 p-3 text-sm">Some Provider sign-in catalogs are unavailable: {auto.catalogError}. Tasks using missing sign-ins cannot be enabled.</p>}
    <AutomationRegistrationCredentials repos={catalog.repos.map((repo) => ({ full_name: repo.full_name }))} />
    <div className="grid gap-5 xl:grid-cols-[minmax(15rem,0.7fr)_minmax(0,2fr)]">
      <aside className={card}>
        <div className="flex items-center justify-between">
          <h3 className="font-semibold">Saved tasks</h3>
          <button className={button} onClick={() => editTask(null)}>New task</button>
        </div>
        {auto.loading && !auto.tasks.length && <p className="text-sm text-muted">Loading tasks…</p>}
        {!auto.tasks.length && !auto.loading && <p className="text-sm text-muted">No automation tasks yet.</p>}
        <div className="space-y-2">
          {auto.tasks.map((t) => (
            <button key={t.id} onClick={() => editTask(t)} className={`w-full rounded-lg border p-3 text-left ${t.id === task?.id ? "border-primary bg-primary/10" : "border-hairline bg-canvas"}`}>
              <span className="block font-medium">{t.name || "Untitled task"}</span>
              <span className="block text-xs text-muted">{t.repo} · {t.schedule_time} {formatTimeZoneShort(t.timezone || auto.timezone)} · r{t.revision}{t.enabled ? " · Enabled" : " · Paused"}</span>
            </button>
          ))}
        </div>
      </aside>
      <main className="space-y-5 min-w-0">
        {(task || isNew) && <section className={card}>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-lg font-semibold">{isNew ? "Create task" : task?.name || "Automation task"}</h3>
              {task && <p className="text-xs text-muted">Revision {task.revision}{task.image_digest ? ` · image ${task.image_digest}` : " · no checked image"} · Next run: {nextRunText}</p>}
            </div>
            {task && <div className="flex flex-wrap gap-2">
              <button className={button} disabled={auto.busy} onClick={() => void auto.check(task.id)}>Check / Rebuild</button>
              <button className={button} disabled={auto.busy || (!task.enabled && !canEnable)} onClick={() => void auto.enable(task.id, !task.enabled)}>{task.enabled ? "Pause" : "Enable"}</button>
              <button className={button} disabled={auto.busy} onClick={() => void auto.runNow(task.id)}>Run now</button>
            </div>}
          </div>
          <div className="grid gap-3 md:grid-cols-2">
            <label className="text-sm">Task name<input className={`${input} mt-1`} value={draft.name ?? ""} onChange={(e) => field("name", e.target.value)} /></label>
            <label className="text-sm">Target repository<select className={`${input} mt-1`} value={draft.repo ?? ""} onChange={(e) => { field("repo", e.target.value); field("branch", ""); }}><option value="">Choose a catalog repository</option>{catalog.repos.map((r) => <option key={r.full_name} value={r.full_name}>{r.full_name}</option>)}</select></label>
            <label className="text-sm">Base branch<input className={`${input} mt-1`} value={draft.branch ?? ""} placeholder={selectedRepo?.default_branch ?? "Repository default"} onChange={(e) => field("branch", e.target.value)} /></label>
            <label className="text-sm">Daily time ({draft.timezone || auto.timezone})<input className={`${input} mt-1`} type="time" value={draft.schedule_time ?? "09:00"} onChange={(e) => field("schedule_time", e.target.value)} /></label>
            <label className="text-sm">Grace period (minutes)<input className={`${input} mt-1`} type="number" min="0" value={draft.grace_minutes ?? 30} onChange={(e) => field("grace_minutes", Number(e.target.value))} /></label>
            <label className="text-sm">Run deadline (minutes)<input className={`${input} mt-1`} type="number" min="1" value={draft.deadline_minutes ?? 90} onChange={(e) => field("deadline_minutes", Number(e.target.value))} /></label>
          </div>
          <label className="block text-sm">Invoked skill (optional)<input className={`${input} mt-1 font-mono`} value={draft.skill ?? ""} placeholder="Skill name or instructions (bundle files under /state/task-inputs/)" onChange={(e) => field("skill", e.target.value)} /></label>
          <label className="block text-sm">Task prompt<textarea className={`${input} mt-1 font-mono`} rows={8} value={draft.prompt ?? ""} onChange={(e) => field("prompt", e.target.value)} /></label>
          <label className="block text-sm">Supporting files <span className="text-muted">(JSON object: relative path → text)</span><textarea className={`${input} mt-1 font-mono`} rows={5} value={filesText} onChange={(e) => setFilesText(e.target.value)} /></label>
          <label className="block text-sm">Dockerfile extension<textarea className={`${input} mt-1 font-mono`} rows={5} value={draft.dockerfile ?? ""} onChange={(e) => field("dockerfile", e.target.value)} /></label>
          <label className="block text-sm">Required runtime tools <span className="text-muted">(JSON list of name, command, optional expected)</span><textarea className={`${input} mt-1 font-mono`} rows={4} value={toolsText} onChange={(e) => setToolsText(e.target.value)} /></label>
          <label className="block text-sm">Required verification checks <span className="text-muted">(JSON list of argv lists; Issue-page runs execute only these)</span><textarea className={`${input} mt-1 font-mono`} rows={4} value={checksText} onChange={(e) => setChecksText(e.target.value)} /></label>
          <fieldset className="space-y-3 rounded-lg border border-hairline p-3">
            <legend className="px-1 text-sm font-semibold">Primary and ordered fallback models</legend>
            {(draft.models ?? []).map((m, i) => {
              const list = choicesFor(m.provider);
              const signIns = availableFor(m.provider);
              const selectedChoice = list.find((c) => c.model === m.model);
              const optionValue = selectedChoice ? String(m.options[selectedChoice.option_key] ?? "") : "";
              return <div key={`${m.provider}-${i}`} className="grid gap-2 md:grid-cols-[1fr_1fr_1.3fr_auto]">
                <label className="text-xs">Provider
                  <select className={`${input} mt-1`} value={m.provider} disabled={!auto.models.length} onChange={(e) => changeModel(i, switchAutomationProvider(e.target.value as AutomationProvider, auto.models))}>
                    {AUTOMATION_PROVIDERS.map((p) => <option key={p} value={p}>{PROVIDER_LABELS[p]}</option>)}
                  </select>
                </label>
                <SignInSelect
                  id={`automation-sign-in-${i}`}
                  label="Sign-in"
                  providerTitle={PROVIDER_LABELS[m.provider] ?? m.provider}
                  entries={signIns}
                  pendingLabel="Checking Sign-ins…"
                  value={choiceOf(m.sign_in_id)}
                  disabled={false}
                  onChange={(choice) => changeModel(i, { sign_in_id: signInIdOf(choice) })}
                />
                <label className="text-xs">Model
                  <select className={`${input} mt-1`} value={m.model} disabled={!auto.models.length} onChange={(e) => changeModel(i, switchAutomationModel(m.provider, e.target.value, auto.models))}>
                    <option value="">Select model</option>
                    {m.model && !list.some((c) => c.model === m.model) && <option value={m.model}>{m.model}</option>}
                    {list.map((choice) => <option key={choice.model} value={choice.model}>{choice.label}</option>)}
                  </select>
                </label>
                <button type="button" className={button + " self-end"} onClick={() => setDraft((d) => { const current = currentDraft(d); return { ...current, models: (current.models ?? []).filter((_, n) => n !== i) }; })}>Remove</button>
                {selectedChoice && selectedChoice.options.length > 0 && (
                  <label className="text-xs md:col-start-3">
                    {OPTION_LABELS[selectedChoice.option_key] ?? "Reasoning option"}
                    <select className={`${input} mt-1`} value={optionValue} onChange={(e) => changeModel(i, { options: setAutomationReasoningOption(m, selectedChoice, e.target.value) })}>
                      <option value="">Default ({selectedChoice.default_option})</option>
                      {selectedChoice.options.map((opt) => <option key={opt} value={opt}>{opt}</option>)}
                    </select>
                  </label>
                )}
                {!signIns.length && <p className="md:col-span-3 text-xs text-error">No {PROVIDER_LABELS[m.provider] ?? m.provider} Sign-ins are saved. Add and sign in one in Settings → Providers.</p>}
                {m.sign_in_id !== null && signIns.length > 0 && !signIns.some((s) => s.id === m.sign_in_id && isUsable(s)) && <p className="md:col-span-3 text-xs text-warning">The chosen Sign-in is missing or not ready. Enable will be blocked until it is verified.</p>}
                {(m.sign_in_id ?? null) === null && signIns.length > 0 && !signIns.some(isUsable) && <p className="md:col-span-3 text-xs text-warning">No {PROVIDER_LABELS[m.provider] ?? m.provider} Sign-in is ready. Automatic runs wait until one is.</p>}
              </div>;
            })}
            <button type="button" className={button} onClick={addModel} disabled={!auto.models.length || !auto.signIns.length}>Add model selection</button>
            {!auto.models.length && <p className="text-xs text-muted">{auto.modelsLoaded ? "The backend Orchestration Spec declares no models." : "Model choices are loading from the backend Orchestration Spec. Controls stay disabled until the catalog is available."}</p>}
            {!auto.signIns.length && <p className="text-xs text-muted">No Provider Sign-ins are saved yet. Automatic stays unavailable until one is added in Settings → Providers.</p>}
          </fieldset>
          <div className="flex flex-wrap gap-2">
            <button className="rounded-lg bg-primary px-4 py-2 text-sm font-semibold text-on-primary disabled:opacity-40" disabled={auto.busy || !draft.name || !draft.repo} onClick={() => void save()}>{isNew ? "Save draft" : "Save revision"}</button>
            {!isNew && task && <button className={button} onClick={() => editTask(task)}>Discard edits</button>}
          </div>
          {formError && <p role="alert" className="text-sm text-error">{formError}</p>}
          {task && <div className="rounded-lg border border-hairline bg-canvas p-3">
            <h4 className="font-medium">Readiness report</h4>
            <p className="text-sm">{task.readiness?.ready ? "Ready" : "Not checked or blocked"}: {task.readiness?.detail ?? "Run Check / Rebuild to verify the runtime image and required tools."}</p>
            {(task.readiness?.checks?.length ?? 0) > 0 && <pre className="mt-2 max-h-48 overflow-auto whitespace-pre-wrap text-xs">{JSON.stringify(task.readiness?.checks, null, 2)}</pre>}
          </div>}
        </section>}
        <section className={card}>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="font-semibold">Run history</h3>
            {task && <p className="text-xs text-muted">Next scheduled run: {nextRunText}</p>}
          </div>
          {!auto.runs.length && <p className="text-sm text-muted">No runs recorded.</p>}
          <div className="space-y-2">
            {auto.runs.filter((r) => !selectedId || r.task_id === selectedId).map((r) => (
              <div key={r.id} className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-hairline bg-canvas p-3">
                <button className="min-w-0 flex-1 text-left" onClick={() => void auto.inspect(r.id)}>
                  <span className="font-medium">{r.status}</span> · {r.source} · revision {r.task_revision}
                  <span className="block text-xs text-muted">{r.started_at ?? r.scheduled_at ?? "Not started"}{r.deadline_at ? ` · deadline ${r.deadline_at}` : ""}</span>
                  {(r.checkout_survived != null || r.conversation_survived != null) && (
                    <span className="block text-xs text-muted">
                      Checkout: {r.checkout_survived === true ? "survived" : r.checkout_survived === false ? "lost" : "not checked"}
                      {" · "}T3 conversation: {r.conversation_survived === true ? "survived" : r.conversation_survived === false ? "lost" : "not checked"}
                    </span>
                  )}
                </button>
                <a className="text-sm text-primary-active underline" href={`/automations/runs/${r.id}`}>Run canvas ↗</a>
                {r.pr_url && <a className="text-sm text-primary-active underline" href={r.pr_url} target="_blank" rel="noreferrer">Pull request ↗</a>}
              </div>
            ))}
          </div>
          {auto.selectedRun && <div className="space-y-2 rounded-lg border border-hairline bg-canvas p-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h4 className="font-medium">Run {auto.selectedRun.id} · {auto.selectedRun.status}</h4>
              <div className="flex gap-2">
                {CANCELLABLE_RUN_STATUSES.includes(auto.selectedRun.status) && <button className={button} disabled={auto.busy} onClick={() => void auto.cancel(auto.selectedRun!.id)}>Cancel</button>}
                {RESUMABLE_RUN_STATUSES.includes(auto.selectedRun.status) && <button className={button} disabled={auto.busy} onClick={() => void auto.resume(auto.selectedRun!.id)}>Resume</button>}
                {RESUMABLE_RUN_STATUSES.includes(auto.selectedRun.status) && <button className={button} disabled={auto.busy} onClick={() => void auto.restart(auto.selectedRun!.id)}>Restart</button>}
              </div>
            </div>
            <p className="text-sm">{auto.selectedRun.summary || auto.selectedRun.error || "No run summary yet."}</p>
            {(auto.selectedRun.checkout_survived != null || auto.selectedRun.conversation_survived != null) && <p role="status" aria-label="Run survival" className="text-xs text-muted">
              Checkout: {auto.selectedRun.checkout_survived === true ? "survived" : auto.selectedRun.checkout_survived === false ? "lost" : "not checked"}
              {" · "}T3 conversation: {auto.selectedRun.conversation_survived === true ? "survived" : auto.selectedRun.conversation_survived === false ? "lost" : "not checked"}
            </p>}
            {auto.selectedRun.artifact_path && <p className="break-all text-xs text-muted">Preserved host bundle: <code className="font-mono">{auto.selectedRun.artifact_path}</code></p>}
            {auto.selectedRun.abandoned_at && <p className="text-xs text-muted">Automation-owned runtime resources were marked abandoned; host artifacts were retained.</p>}
            {auto.selectedRun.artifact_path && <p className="text-xs text-muted">Restart rebuilds the checkout from this preserved host bundle (or the recorded base) while preserving publication identity and receipts.</p>}
            {auto.selectedRun.status === "awaiting_input" && inbox.error && <p role="alert" className="text-sm text-error">{inbox.error}</p>}
            {auto.selectedRun.status === "awaiting_input" && <AutomationRunDetails
              run={auto.selectedRun as AutomationRunDetail} busy={inbox.answerBusy}
              onAnswer={async (requestId, answers) => {
                const runId = auto.selectedRun!.id;
                await inbox.answerRun(runId, requestId, answers);
                await auto.inspect(runId);
              }}
              onCancel={async () => { await auto.cancel(auto.selectedRun!.id); }} />}
            {(auto.selectedRun.attempts?.length ?? 0) > 0 && <div>
              <h5 className="text-sm font-medium">Attempts and fallback decisions</h5>
              <pre className="overflow-auto whitespace-pre-wrap text-xs">{JSON.stringify(auto.selectedRun.attempts, null, 2)}</pre>
            </div>}
            <details>
              <summary className="cursor-pointer text-sm">Logs</summary>
              <pre className="max-h-72 overflow-auto whitespace-pre-wrap text-xs">{auto.selectedRun.logs?.join("\n") || "No logs available."}</pre>
            </details>
            <p className="text-xs text-muted">Branch: {auto.selectedRun.branch || "—"} · base commit: {auto.selectedRun.base_commit || "—"} · thread: {auto.selectedRun.thread_id || "—"}</p>
          </div>}
        </section>
      </main>
    </div>
  </div>;
}
