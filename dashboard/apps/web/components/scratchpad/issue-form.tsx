"use client";

import type { IssueDraft, IssueFields } from "@dashboard/types";
import { issuePublicationBody } from "@dashboard/types";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";

const input = "w-full rounded-lg border border-hairline bg-canvas px-3 py-2 text-sm text-ink disabled:opacity-60";
const button = "rounded-lg border border-hairline px-3 py-2 text-sm font-medium disabled:opacity-40 disabled:cursor-not-allowed hover:bg-surface-soft";

export function IssueDraftForm({ draft, fields, repos, busy, saving, dirty, conflict, onChange, onAct }: {
  draft: IssueDraft; fields: IssueFields; repos: { full_name: string }[];
  busy: string; saving: boolean; dirty: boolean; conflict: boolean;
  onChange: (patch: Partial<IssueFields>) => void;
  onAct: (action: "improve" | "publish" | "reconcile" | "discard") => void;
}) {
  const locked = draft.status !== "draft" || (!!busy && busy !== "improve");
  const sameTarget = fields.repo === draft.repo && fields.kind === draft.kind && fields.raw_text === draft.raw_text;
  const ready = draft.improved && sameTarget && fields.kind !== "auto" && !!fields.title.trim() && !!fields.body.trim();
  const questions = sameTarget ? draft.questions : [];
  const canCreate = ready && (!questions.length || fields.acknowledge_unknowns) && !busy && !conflict;
  const preview = issuePublicationBody({ ...draft, questions }, fields);
  if (draft.status === "published") return (
    <div role="status" className="rounded-xl border border-hairline bg-surface-card p-6 space-y-3">
      <h3 className="font-semibold text-ink">GitHub issue created</h3>
      <p className="text-sm text-muted">{draft.repo} · #{draft.issue_number}</p>
      <a className="text-primary-active underline" href={draft.issue_url!} target="_blank" rel="noreferrer">Open issue on GitHub ↗</a>
    </div>
  );
  if (draft.status === "discarded") return <p role="status" className="text-muted p-6">Draft discarded. Choose or start another draft.</p>;
  return (
    <section aria-label="Issue draft editor" className="space-y-5 rounded-xl border border-hairline bg-surface-card p-4 sm:p-5">
      <div className="flex flex-wrap justify-between items-center gap-2">
        <h3 className="font-semibold text-ink">{draft.improved ? "Review issue draft" : "Describe an issue or feature"}</h3>
        <span role="status" className="text-xs text-muted">{draft.status !== "draft" ? "Needs verification" : conflict ? "Save conflict" : saving ? "Saving…" : dirty ? "Unsaved changes" : "Saved · shared draft"}</span>
      </div>
      {draft.improved && draft.status === "draft" && <p className="text-sm text-muted">Does this look correct? Edit the draft or Improve again, then create the issue when you are satisfied.</p>}
      {draft.status !== "draft" && <div className="rounded-lg bg-surface-soft p-3 text-sm space-y-2" role="status">
        <p>Needs verification. GitHub may already have created this issue. Another creation attempt is blocked.</p>
        <button className={button} disabled={!!busy} onClick={() => onAct("reconcile")}>{busy === "reconcile" ? "Checking GitHub…" : "Check GitHub again"}</button>
      </div>}
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="text-xs text-muted space-y-1">Destination repository
          <select aria-label="Destination repository" className={input} value={fields.repo} disabled={locked} onChange={(e) => onChange({ repo: e.target.value, acknowledge_unknowns: false })}>
            {!repos.some((r) => r.full_name === fields.repo) && <option value={fields.repo}>{fields.repo}</option>}
            {repos.map((repo) => <option key={repo.full_name} value={repo.full_name}>{repo.full_name}</option>)}
          </select>
        </label>
        <label className="text-xs text-muted space-y-1">Issue type
          <select aria-label="Issue type" className={input} value={fields.kind} disabled={locked} onChange={(e) => onChange({ kind: e.target.value as IssueFields["kind"], acknowledge_unknowns: false })}>
            <option value="auto">Let AI suggest a type</option><option value="bug">Bug</option><option value="feature">Feature</option>
          </select>
        </label>
      </div>
      <label className="block text-xs text-muted space-y-1">Original request
        <textarea aria-label="Original request" className={input} rows={5} maxLength={32000} value={fields.raw_text} disabled={locked}
          placeholder="Describe what is broken or what you want to build…" onChange={(e) => onChange({ raw_text: e.target.value })} />
      </label>
      <label className="block text-xs text-muted space-y-1">Issue title
        <input className={input} aria-label="Issue title" maxLength={256} value={fields.title} disabled={locked} onChange={(e) => onChange({ title: e.target.value })} />
      </label>
      <div className={questions.length ? "grid gap-4 xl:grid-cols-[minmax(0,1.4fr)_minmax(14rem,1fr)]" : "space-y-4"}>
      <label className="block text-xs text-muted space-y-1">Issue body · Markdown
        <textarea className={`${input} font-mono`} aria-label="Issue body" rows={13} maxLength={50000} value={fields.body} disabled={locked} onChange={(e) => onChange({ body: e.target.value })} />
      </label>
      {questions.length > 0 && <div className="rounded-lg bg-surface-soft p-4 space-y-3">
        <h4 className="text-sm font-semibold text-ink">Details to clarify</h4>
        <ul className="list-disc pl-5 text-sm text-ink space-y-1">{questions.map((q, i) => <li key={`${i}-${q}`}>{q}</li>)}</ul>
        <label className="block text-xs text-muted space-y-1">Answers or corrections
          <textarea className={input} aria-label="Answers or corrections" rows={4} maxLength={16000} disabled={locked} value={fields.answers} onChange={(e) => onChange({ answers: e.target.value })} />
        </label>
        <label className="flex gap-2 text-sm text-ink items-start">
          <input type="checkbox" className="mt-1" checked={fields.acknowledge_unknowns} disabled={locked}
            onChange={(e) => onChange({ acknowledge_unknowns: e.target.checked })} />
          I acknowledge the remaining questions as unknown. Include them in the issue.
        </label>
      </div>}
      </div>
      {questions.length === 0 && draft.improved && <label className="block text-xs text-muted space-y-1">Further instructions for Improve
        <textarea className={input} aria-label="Further instructions for Improve" rows={3} maxLength={16000} disabled={locked} value={fields.answers} onChange={(e) => onChange({ answers: e.target.value })} />
      </label>}
      <div className="flex flex-wrap gap-2">
        <button className={`${button} bg-surface-soft`} disabled={locked || !!busy || conflict || !(fields.raw_text.trim() || fields.body.trim())} onClick={() => onAct("improve")}>
          {busy === "improve" ? "Improving…" : "Improve"}
        </button>
        <button className={`${button} bg-primary text-on-primary`} disabled={!canCreate || locked} onClick={() => onAct("publish")}>
          {busy === "publish" ? "Creating issue…" : "Create GitHub issue"}
        </button>
        <button className={`${button} ml-auto`} disabled={locked || !!busy || conflict} onClick={() => onAct("discard")}>Discard draft</button>
      </div>
      {!ready && draft.status === "draft" && <p className="text-xs text-muted">Improve and review this request for the selected repository and type before creating it.</p>}
      {draft.model && <p className="text-xs text-muted break-all">{draft.model} · {draft.template}</p>}
      <details open={!!fields.body} className="border-t border-hairline pt-4">
        <summary className="cursor-pointer text-sm font-medium text-ink">GitHub issue preview</summary>
        <div className="mt-4 space-y-3 text-sm text-ink break-words [&_h2]:text-base [&_h2]:font-semibold [&_h2]:mt-5 [&_h3]:font-semibold [&_p]:my-2 [&_ul]:list-disc [&_ul]:pl-5 [&_ol]:list-decimal [&_ol]:pl-5 [&_pre]:overflow-x-auto [&_pre]:bg-surface-soft [&_pre]:p-3 [&_a]:underline [&_table]:border-collapse [&_td]:border [&_td]:p-2 [&_th]:border [&_th]:p-2">
          <p className="text-xs text-muted">{fields.repo} · {fields.kind === "auto" ? "Type pending" : fields.kind}</p>
          <h4 className="text-lg font-semibold">{fields.title || "Untitled issue"}</h4>
          <Markdown remarkPlugins={[remarkGfm]} skipHtml components={{ img: ({ alt }) => <span>[Image: {alt || "attachment"}]</span>, a: ({ href, children }) => <a href={href} target="_blank" rel="noreferrer">{children}</a> }}>{preview}</Markdown>
        </div>
      </details>
    </section>
  );
}
