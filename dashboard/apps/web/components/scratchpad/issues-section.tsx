"use client";

import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { useFactorySettings, useIssueEditor, useNotify } from "@/hooks/use-dashboard";
import { copyToClipboard, formatDate } from "@/lib/format";
import { IssueDraftForm } from "./issue-form";
import { OpenIssuesPanel } from "./open-issues-panel";

const button = "rounded-lg border border-hairline px-3 py-2 text-sm font-medium disabled:opacity-40 hover:bg-surface-soft";

/** Drafts are unpublished Issue Drafts; Open on GitHub lists published issues to work on (ADR 0123). */
type IssuesMode = "drafts" | "open";
const MODES: { id: IssuesMode; label: string }[] = [
  { id: "drafts", label: "Drafts" },
  { id: "open", label: "Open on GitHub" },
];

export function IssuesSection() {
  const editor = useIssueEditor();
  const { catalog: repoCatalog, settings: factorySettings, refreshingRepositories, refreshRepositories } = useFactorySettings();
  const showToast = useNotify();
  const view = useSyncExternalStore(editor.subscribe, editor.snapshot, editor.snapshot);
  const defaultRepository = factorySettings?.default_repository ?? "";
  const [repo, setRepo] = useState(defaultRepository);
  const repoChosen = useRef(false);
  // New drafts start on the Default Repository (even if Factory Settings load after this view);
  // choosing another repository, or "All repositories", always wins.
  useEffect(() => {
    if (!repoChosen.current && defaultRepository) setRepo(defaultRepository);
  }, [defaultRepository]);
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<IssuesMode>("drafts");
  useEffect(() => {
    let backup: Storage | undefined;
    try { backup = window.sessionStorage; } catch {}
    void editor.start(backup);
  }, [editor]);
  const groups = new Map<string, typeof view.drafts>();
  for (const draft of view.drafts) {
    if (repo && draft.repo !== repo) continue;
    if (query && !`${draft.title} ${draft.raw_text} ${draft.repo}`.toLowerCase().includes(query.toLowerCase())) continue;
    groups.set(draft.repo, [...(groups.get(draft.repo) || []), draft]);
  }
  const destination = view.fields?.repo || repo;
  return <div className="space-y-5">
    <div role="group" aria-label="Issues view" className="inline-flex w-full sm:w-auto bg-surface-soft p-0.5 rounded-lg border border-hairline">
      {MODES.map((m) => <button key={m.id} id={`issues-mode-${m.id}`} type="button" aria-pressed={mode === m.id} onClick={() => setMode(m.id)}
        className={`flex-1 sm:flex-initial px-3.5 py-2 sm:py-1.5 rounded-md text-xs sm:text-sm font-medium transition-colors ${mode === m.id ? "bg-primary text-on-primary" : "text-muted hover:text-ink"}`}>{m.label}</button>)}
    </div>
    <div className="flex flex-wrap gap-2 items-center">
      <select aria-label={mode === "drafts" ? "Filter issue drafts by repository" : "Repository to list open issues from"} className="rounded-lg border border-hairline bg-canvas text-sm p-2 text-ink" value={repo} onChange={(e) => { repoChosen.current = true; setRepo(e.target.value); }}>
        <option value="">{mode === "drafts" ? "All repositories · choose one for a new draft" : "Choose a repository"}</option>
        {repo && !repoCatalog.repos.some((r) => r.full_name === repo) && <option value={repo}>{repo}</option>}
        {repoCatalog.repos.map((r) => <option key={r.full_name} value={r.full_name}>{r.full_name}</option>)}
      </select>
      <button className={button} disabled={refreshingRepositories} onClick={() => void refreshRepositories()}>{refreshingRepositories ? "Refreshing…" : "Refresh repositories"}</button>
      {mode === "drafts" && <button className={`${button} bg-primary text-on-primary`} disabled={!repo || !!view.busy || !view.loaded} onClick={() => void editor.create(repo)}>New issue draft</button>}
      {destination && <a className="text-sm text-primary-active underline sm:ml-auto" href={`https://github.com/${destination}/issues`} target="_blank" rel="noreferrer">Browse issues on GitHub ↗</a>}
    </div>
    {mode === "open" ? <OpenIssuesPanel repo={repo} /> : <>
    {view.error && <div role="alert" className="rounded-xl border border-hairline bg-surface-soft p-4 text-sm text-ink space-y-3">
      <p>{view.error}</p>
      {view.conflict && <div className="flex flex-wrap gap-2">
        <button className={button} onClick={async () => { if (await copyToClipboard(JSON.stringify(view.fields, null, 2))) showToast("Local draft copied."); }}>Copy local draft</button>
        <button className={button} disabled={!!view.busy} onClick={() => void editor.loadSaved()}>Load saved version</button>
      </div>}
      {!view.conflict && <button className={button} disabled={!!view.busy} onClick={() => { void (editor.dirty ? editor.flush() : editor.refresh()).catch((error) => showToast(String(error), "error")); }}>Retry saving / refresh drafts</button>}
    </div>}
    <div className="grid gap-5 lg:grid-cols-[17rem_minmax(0,1fr)] items-start">
      <aside className="rounded-xl border border-hairline bg-surface-card p-4 space-y-4">
        <div className="flex items-center justify-between"><h3 className="font-semibold text-ink">Saved drafts</h3>
          <button className="text-xs text-primary-active underline" onClick={() => void editor.refresh().catch((e) => showToast(String(e), "error"))}>Refresh</button></div>
        <input aria-label="Search issue drafts" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search drafts…" className="w-full rounded-lg border border-hairline bg-canvas p-2 text-sm text-ink" />
        {!view.loaded ? <p className="text-sm text-muted">Loading drafts…</p> : !groups.size ? <p className="text-sm text-muted">No saved drafts for this selection.</p> : null}
        {[...groups.entries()].sort(([a], [b]) => a.localeCompare(b)).map(([name, drafts]) => <div key={name} className="space-y-2">
          <h4 className="text-xs font-mono text-muted break-all">{name}</h4>
          {drafts.map((d) => <button key={d.id} className={`block text-left w-full rounded-lg p-3 border ${view.current?.id === d.id ? "border-primary bg-surface-soft" : "border-hairline"}`} disabled={!!view.busy} onClick={() => void editor.open(d.id)}>
            <span className="block text-sm text-ink font-medium break-words">{d.title || d.raw_text.slice(0, 70) || "Untitled issue"}</span>
            <span className="block text-xs text-muted mt-1">{d.status !== "draft" ? "Needs verification" : d.kind === "auto" ? "Unrefined" : d.kind} · {formatDate(d.updated_at)}</span>
          </button>)}
        </div>)}
      </aside>
      <div className="min-w-0">{view.current && view.fields ? <IssueDraftForm draft={view.current} fields={view.fields} repos={repoCatalog.repos}
        busy={view.busy} saving={view.saving} dirty={editor.dirty} conflict={view.conflict} onChange={(patch) => editor.change(patch)} onAct={(action) => void editor.act(action)} />
        : <div className="rounded-xl border border-dashed border-hairline p-10 text-center text-sm text-muted">Select a repository and start a new issue draft, or open a saved draft.</div>}
      </div>
    </div>
    </>}
  </div>;
}
