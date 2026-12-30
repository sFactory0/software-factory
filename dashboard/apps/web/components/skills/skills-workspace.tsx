"use client";

import { FileCode2, FileText, Plus, RefreshCw, Save } from "lucide-react";
import { MarkdownPreview } from "@/components/skills/markdown-preview";
import type { SkillsState, VisibleSkill } from "@/lib/skills-store";
import { diffLines } from "@/lib/text-diff";

export type SkillsWorkspaceProps = SkillsState & {
  skills: VisibleSkill[];
  onReload: () => void;
  onSelectSkill: (name: string) => void;
  onSelectPath: (path: string) => void;
  onEditFile: (path: string, content: string) => void;
  onAddFile: (skill: string, relative: string) => boolean;
  onRemoveFile: (path: string) => void;
  onResetFile: (path: string) => void;
  onCreateSkill: (name: string) => boolean;
  onDeleteSkill: (name: string) => void;
  onDiscardSkillChanges: () => void;
  onUpdateCommitMessage: (message: string) => void;
  onCommit: () => void;
};

export function SkillsWorkspace(props: SkillsWorkspaceProps) {
  const {
    snapshot,
    loading,
    committing,
    error,
    conflict,
    validationErrors,
    committedNotice,
    selectedSkill,
    selectedPath,
    commitMessage,
    skills,
    onReload,
    onSelectSkill,
    onSelectPath,
    onEditFile,
    onAddFile,
    onRemoveFile,
    onResetFile,
    onCreateSkill,
    onDeleteSkill,
    onDiscardSkillChanges,
    onUpdateCommitMessage,
    onCommit,
  } = props;

  const activeSkill = skills.find((skill) => skill.name === selectedSkill) ?? null;
  const activeFile = activeSkill?.files.find((file) => file.path === selectedPath) ?? null;
  const serverFile = snapshot?.skills
    .find((skill) => skill.name === selectedSkill)
    ?.files.find((file) => file.path === selectedPath);
  const committedContent = serverFile?.content ?? "";
  const draftContent = activeFile?.content ?? "";
  const changed = activeFile ? draftContent !== committedContent || activeFile.isNew : false;
  const markdown = Boolean(activeFile && activeFile.path.endsWith(".md"));
  const headShort = snapshot?.head_sha ? snapshot.head_sha.slice(0, 7) : "";

  return (
    <div className="space-y-4">
      <section className="rounded-xl border border-hairline bg-surface-soft px-4 py-3 shadow-2xs">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0 space-y-1">
            <h2 className="text-base font-semibold tracking-tight text-ink">Shared Agent Skills</h2>
            <p className="max-w-3xl text-xs text-muted">
              Fresh launches inject the committed bundle from the GitHub <code>config</code> repository{" "}
              <code>skills/</code> path before agent services start. Running sandboxes and Filesystem Snapshot
              launches keep the skills they already have.
            </p>
            {snapshot && (
              <p className="font-mono text-[11px] text-muted" data-testid="skills-repository">
                {snapshot.repository} · {snapshot.path} · {snapshot.branch} @ {headShort}
                {snapshot.seeded ? " · seeded from public defaults" : ""}
              </p>
            )}
          </div>
          <button
            type="button"
            disabled={loading}
            onClick={onReload}
            className="inline-flex items-center gap-1.5 rounded-lg border border-hairline bg-canvas px-2.5 py-1.5 text-xs font-medium text-ink transition-colors hover:bg-surface-card disabled:opacity-50"
          >
            <RefreshCw className={`h-3 w-3 ${loading ? "animate-spin text-primary" : ""}`} aria-hidden="true" />
            <span>{loading ? "Refreshing…" : "Refresh"}</span>
          </button>
        </div>
      </section>

      {error && (
        <div role="alert" className="rounded-xl border border-error/25 bg-error/10 px-4 py-3 text-xs text-error">
          {error}
        </div>
      )}

      {conflict && (
        <div role="alert" className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-warning/30 bg-warning/10 px-4 py-3 text-xs text-ink">
          <div className="min-w-0 space-y-1">
            <p className="font-semibold text-warning">Conflict: the config repository moved.</p>
            <p>{conflict}</p>
          </div>
          <button
            type="button"
            onClick={onReload}
            className="rounded-lg border border-hairline bg-canvas px-2.5 py-1.5 font-medium text-ink hover:bg-surface-card"
          >
            Reload latest commit
          </button>
        </div>
      )}

      {validationErrors.length > 0 && (
        <div role="alert" data-testid="skills-validation-errors" className="rounded-xl border border-error/25 bg-error/10 px-4 py-3 text-xs text-error">
          <p className="font-semibold">The skill was not committed.</p>
          <ul className="mt-1 list-disc space-y-1 pl-5">
            {validationErrors.map((message, index) => (
              <li key={`${index}-${message}`}>{message}</li>
            ))}
          </ul>
        </div>
      )}

      {committedNotice && (
        <div role="status" className="rounded-xl border border-success/30 bg-success/10 px-4 py-2.5 text-xs text-ink">
          {committedNotice}
        </div>
      )}

      {snapshot && snapshot.validation_errors.length > 0 && (
        <div role="status" aria-label="Stored skill validation warnings" className="rounded-xl border border-warning/30 bg-warning/10 px-4 py-3 text-xs text-ink">
          <p className="font-semibold text-warning">
            The stored skills have validation errors. Fresh launches fail until these are fixed.
          </p>
          <ul className="mt-1 list-disc space-y-1 pl-5 font-mono">
            {snapshot.validation_errors.map((message) => (
              <li key={message}>{message}</li>
            ))}
          </ul>
        </div>
      )}

      {loading && !snapshot && <p className="text-sm text-muted">Loading Shared Agent Skills…</p>}

      {snapshot && (
        <div className="grid gap-4 lg:grid-cols-[17rem_minmax(0,1fr)]">
          <aside aria-label="Skills and files" className="min-w-0 space-y-4 rounded-xl border border-hairline bg-surface-soft p-3 shadow-2xs">
            <section>
              <h3 className="mb-1.5 text-[11px] font-semibold uppercase tracking-wider text-muted">Skills</h3>
              <div className="space-y-1">
                {skills.map((skill) => (
                  <div key={skill.name} className="flex items-center gap-1">
                    <button
                      type="button"
                      aria-pressed={selectedSkill === skill.name}
                      onClick={() => onSelectSkill(skill.name)}
                      className={`min-w-0 flex-1 truncate rounded-lg px-2 py-1.5 text-left text-sm font-medium transition-colors ${
                        selectedSkill === skill.name
                          ? "bg-primary text-on-primary"
                          : "text-ink hover:bg-surface-card"
                      }`}
                    >
                      {skill.name}
                      {skill.hasChanges ? " *" : ""}
                    </button>
                    <button
                      type="button"
                      aria-label={`Delete skill ${skill.name}`}
                      title={`Delete skill ${skill.name}`}
                      onClick={() => onDeleteSkill(skill.name)}
                      className="rounded-md px-2 py-1 text-[11px] text-muted hover:bg-error/10 hover:text-error"
                    >
                      Delete
                    </button>
                  </div>
                ))}
                {skills.length === 0 && <p className="text-xs text-muted">No skills in the config repository yet.</p>}
              </div>
              <form
                className="mt-2 flex gap-1.5"
                onSubmit={(event) => {
                  event.preventDefault();
                  const data = new FormData(event.currentTarget);
                  onCreateSkill(String(data.get("newSkill") ?? ""));
                  event.currentTarget.reset();
                }}
              >
                <input
                  type="text"
                  name="newSkill"
                  aria-label="New skill name"
                  placeholder="new-skill"
                  className="min-w-0 flex-1 rounded-lg border border-hairline bg-canvas px-2 py-1.5 text-xs text-ink"
                />
                <button
                  type="submit"
                  className="inline-flex items-center gap-1 rounded-lg border border-hairline bg-canvas px-2 py-1.5 text-xs font-medium text-ink hover:bg-surface-card"
                >
                  <Plus className="h-3 w-3" aria-hidden="true" />
                  New skill
                </button>
              </form>
            </section>

            {activeSkill && (
              <section className="border-t border-hairline pt-3">
                <h3 className="mb-1.5 text-[11px] font-semibold uppercase tracking-wider text-muted">
                  Files in {activeSkill.name}
                </h3>
                <div className="space-y-1">
                  {activeSkill.files.map((file) => (
                    <div key={file.path} className="flex items-center gap-1">
                      <button
                        type="button"
                        aria-pressed={selectedPath === file.path}
                        onClick={() => onSelectPath(file.path)}
                        className={`flex min-w-0 flex-1 items-center gap-1.5 truncate rounded-lg px-2 py-1.5 text-left text-xs font-mono transition-colors ${
                          selectedPath === file.path
                            ? "bg-surface-card text-ink"
                            : "text-muted hover:bg-surface-card hover:text-ink"
                        }`}
                      >
                        {file.path.endsWith(".md")
                          ? <FileText className="h-3.5 w-3.5 flex-shrink-0" aria-hidden="true" />
                          : <FileCode2 className="h-3.5 w-3.5 flex-shrink-0" aria-hidden="true" />}
                        <span className="truncate">{file.name}</span>
                        {file.isNew && <span className="rounded bg-success/15 px-1 text-[10px] text-success">new</span>}
                        {file.modified && !file.isNew && <span className="rounded bg-warning/20 px-1 text-[10px] text-warning">edited</span>}
                      </button>
                      <button
                        type="button"
                        aria-label={`Remove file ${file.name}`}
                        title={`Remove ${file.name}`}
                        onClick={() => onRemoveFile(file.path)}
                        className="rounded-md px-2 py-1 text-[11px] text-muted hover:bg-error/10 hover:text-error"
                      >
                        Remove
                      </button>
                    </div>
                  ))}
                  {activeSkill.files.length === 0 && (
                    <p className="text-xs text-muted">
                      {activeSkill.deleted
                        ? "Every file is marked for deletion. Commit to delete the skill, or discard changes."
                        : "This skill has no files."}
                    </p>
                  )}
                </div>
                <form
                  className="mt-2 flex gap-1.5"
                  onSubmit={(event) => {
                    event.preventDefault();
                    const data = new FormData(event.currentTarget);
                    onAddFile(activeSkill.name, String(data.get("newFile") ?? ""));
                    event.currentTarget.reset();
                  }}
                >
                  <input
                    type="text"
                    name="newFile"
                    aria-label="New file path"
                    placeholder="references/guide.md"
                    className="min-w-0 flex-1 rounded-lg border border-hairline bg-canvas px-2 py-1.5 text-xs text-ink"
                  />
                  <button
                    type="submit"
                    className="rounded-lg border border-hairline bg-canvas px-2 py-1.5 text-xs font-medium text-ink hover:bg-surface-card"
                  >
                    Add file
                  </button>
                </form>
              </section>
            )}
          </aside>

          <section aria-label="Skill editor" className="min-w-0 space-y-4 rounded-xl border border-hairline bg-surface-soft p-4 shadow-2xs">
            {!activeSkill && (
              <p className="text-sm text-muted">Choose a skill from the list or create a new one.</p>
            )}
            {activeSkill && !activeFile && (
              <p className="text-sm text-muted">
                {activeSkill.deleted
                  ? "All files are marked for deletion. Enter a commit message and commit to delete this skill."
                  : "Choose a file or add one to start editing."}
              </p>
            )}
            {activeSkill && activeFile && (
              <>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="min-w-0">
                    <h3 className="truncate font-mono text-sm font-semibold text-ink">{activeFile.path}</h3>
                    <p className="text-[11px] text-muted">
                      {activeFile.binary
                        ? "Binary file"
                        : markdown
                          ? "Markdown skill file"
                          : "Text file"}
                      {activeFile.isNew ? " · new file" : changed ? " · unsaved changes" : ""}
                    </p>
                  </div>
                  {changed && !activeFile.binary && (
                    <button
                      type="button"
                      onClick={() => onResetFile(activeFile.path)}
                      className="rounded-lg border border-hairline bg-canvas px-2.5 py-1.5 text-xs font-medium text-ink hover:bg-surface-card"
                    >
                      Reset file
                    </button>
                  )}
                </div>

                {activeFile.binary ? (
                  <p className="rounded-lg border border-hairline bg-canvas px-3 py-2 text-xs text-muted">
                    This binary file is injected on fresh launches but cannot be edited in the dashboard.
                  </p>
                ) : (
                  <>
                    <div className={`grid gap-3 ${markdown ? "xl:grid-cols-2" : ""}`}>
                      <div className="min-w-0 space-y-1.5">
                        <label htmlFor="skill-file-editor" className="block text-[11px] font-semibold uppercase tracking-wider text-muted">
                          Editor
                        </label>
                        <textarea
                          id="skill-file-editor"
                          aria-label={`Editor for ${activeFile.name}`}
                          value={draftContent}
                          onChange={(event) => onEditFile(activeFile.path, event.target.value)}
                          spellCheck={false}
                          className="min-h-[20rem] w-full resize-y rounded-lg border border-hairline bg-canvas p-3 font-mono text-xs leading-relaxed text-ink focus:border-primary focus:outline-none"
                        />
                      </div>
                      {markdown && (
                        <div className="min-w-0 space-y-1.5" aria-label="Markdown preview">
                          <span className="block text-[11px] font-semibold uppercase tracking-wider text-muted">
                            Preview
                          </span>
                          <div className="min-h-[20rem] overflow-auto rounded-lg border border-hairline bg-canvas p-3">
                            <MarkdownPreview content={draftContent} />
                          </div>
                        </div>
                      )}
                    </div>

                    <div className="min-w-0 space-y-1.5">
                      <span className="block text-[11px] font-semibold uppercase tracking-wider text-muted">
                        Line diff against committed file
                      </span>
                      <pre
                        aria-label="Line diff"
                        className="max-h-72 overflow-auto whitespace-pre rounded-lg border border-hairline bg-canvas p-3 font-mono text-[11px] leading-relaxed text-ink"
                      >
                        {diffLines(committedContent, draftContent, "committed", "working")}
                      </pre>
                    </div>
                  </>
                )}
              </>
            )}

            {activeSkill && (
              <div className="space-y-3 border-t border-hairline pt-4">
                <div className="space-y-1.5">
                  <label htmlFor="skill-commit-message" className="block text-[11px] font-semibold uppercase tracking-wider text-muted">
                    Commit message
                  </label>
                  <input
                    id="skill-commit-message"
                    type="text"
                    aria-label="Commit message"
                    value={commitMessage}
                    onChange={(event) => onUpdateCommitMessage(event.target.value)}
                    className="w-full rounded-lg border border-hairline bg-canvas px-3 py-2 text-sm text-ink focus:border-primary focus:outline-none"
                  />
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    disabled={committing}
                    onClick={onCommit}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-primary px-3 py-2 text-xs font-semibold text-on-primary transition-colors hover:bg-primary-active disabled:opacity-50"
                  >
                    <Save className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>{committing ? "Committing…" : "Commit skill"}</span>
                  </button>
                  <button
                    type="button"
                    disabled={committing}
                    onClick={onDiscardSkillChanges}
                    className="rounded-lg border border-hairline bg-canvas px-3 py-2 text-xs font-medium text-ink hover:bg-surface-card disabled:opacity-50"
                  >
                    Discard changes
                  </button>
                  <p className="text-[11px] text-muted">
                    One atomic commit of {activeSkill.name}&apos;s pending changes to the config repository&apos;s{" "}
                    {snapshot.branch} branch.
                  </p>
                </div>
              </div>
            )}
          </section>
        </div>
      )}
    </div>
  );
}
