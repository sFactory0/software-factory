"use client";

import { Loader2 } from "lucide-react";
import type { AgentConfigApplyResult, AgentConfigValidationResult } from "@/lib/agent-config";
import { diffLines } from "@/lib/text-diff";

const button =
  "inline-flex items-center justify-center gap-2 rounded-lg px-4 py-2 text-sm font-medium transition-colors disabled:opacity-50";
const field =
  "w-full rounded-lg border border-hairline bg-surface-card px-3 py-2 text-sm text-ink focus:border-primary focus:outline-none";

export function DriftNotice({
  savedYaml,
  defaultYaml,
  busy = false,
  onKeep,
  onReset,
}: {
  savedYaml: string;
  defaultYaml: string;
  busy?: boolean;
  onKeep?: () => void;
  onReset?: () => void;
}) {
  return (
    <div className="rounded-xl border border-warning/40 bg-warning/10 p-3.5 space-y-2.5">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <strong className="text-sm font-semibold text-ink">Built-in Default changed</strong>
          <p className="text-xs text-muted">
            The Built-in Default moved since this Customized Section was saved. Review the diff and
            choose whether to keep your copy or reset to the default.
          </p>
        </div>
        {(onKeep || onReset) && (
          <div className="flex flex-wrap gap-2">
            {onKeep && (
              <button
                type="button"
                disabled={busy}
                onClick={onKeep}
                className="rounded-lg border border-hairline bg-surface-card px-3 py-1.5 text-xs font-medium text-ink hover:bg-canvas disabled:opacity-50"
              >
                Keep current copy
              </button>
            )}
            {onReset && (
              <button
                type="button"
                disabled={busy}
                onClick={onReset}
                className="rounded-lg border border-warning/50 bg-surface-card px-3 py-1.5 text-xs font-medium text-ink hover:bg-canvas disabled:opacity-50"
              >
                Reset to default
              </button>
            )}
          </div>
        )}
      </div>
      <pre className="max-h-56 overflow-auto rounded-lg bg-canvas p-2.5 whitespace-pre-wrap font-mono text-xs text-ink">
        {diffLines(savedYaml, defaultYaml, "saved", "default")}
      </pre>
    </div>
  );
}

export function ApplyResultsList({ results }: { results: AgentConfigApplyResult[] }) {
  if (results.length === 0) {
    return <p className="text-sm text-muted">No running sandboxes.</p>;
  }
  return (
    <ul className="space-y-3">
      {results.map((result) => (
        <li
          key={result.sandbox.id}
          className="rounded-xl border border-hairline bg-surface-soft p-3.5 text-sm space-y-1.5"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <strong className="text-ink">{result.sandbox.name || result.sandbox.id}</strong>
            <span
              className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${
                result.ok
                  ? "bg-success/15 text-ink border border-success/30"
                  : "bg-error/10 text-error border border-error/30"
              }`}
            >
              {result.ok ? "Applied" : "Failed"}
            </span>
          </div>
          {result.message && <p className="text-xs text-muted">{result.message}</p>}
          <p className="text-xs text-ink">
            <span className="font-medium">Applied:</span> {result.applied.join(", ") || "none"}
          </p>
          <p className="text-xs text-ink">
            <span className="font-medium">Needs new session:</span>{" "}
            {result.needs_new_session.join(", ") || "none"}
          </p>
          <p className="text-xs text-ink">
            <span className="font-medium">Needs relaunch:</span>{" "}
            {result.needs_relaunch.join(", ") || "none"}
          </p>
          <p className="text-xs text-ink">
            <span className="font-medium">Needs new sandbox:</span>{" "}
            {result.needs_new_sandbox.join(", ") || "none"}
          </p>
        </li>
      ))}
    </ul>
  );
}

export function RawYamlEditor({
  raw,
  storedYaml,
  defaultYaml,
  validation,
  saving,
  validating = false,
  onChange,
  onValidate,
  onSave,
}: {
  raw: string;
  storedYaml: string;
  defaultYaml: string;
  validation: AgentConfigValidationResult | null;
  saving: boolean;
  validating?: boolean;
  onChange: (value: string) => void;
  onValidate: () => void;
  onSave: () => void;
}) {
  return (
    <section id="settings-orchestration-yaml" className="space-y-3 border-t border-hairline pt-5">
      <div>
        <h3 className="text-lg font-semibold text-ink">Raw YAML editor</h3>
        <p className="text-sm text-muted">
          This advanced editor holds the complete Orchestration Spec: T3 defaults, the Writing Model catalog
          (<code>models</code>) and selection, Prompts, and OpenCode settings. <code>models.writing</code> is
          shown as its stored delta: overrides, additions and hides. Edit the merged Writing Model catalog in
          Workspace → General; this editor remains read-only for that merged list.
        </p>
      </div>
      <textarea
        className={`${field} min-h-80 font-mono text-xs resize-y`}
        aria-label="Orchestration Spec YAML"
        value={raw}
        onChange={(event) => onChange(event.target.value)}
      />
      <div className="flex flex-wrap gap-2">
        <button
          className={`${button} border border-hairline bg-surface-card text-ink hover:bg-canvas`}
          type="button"
          onClick={onValidate}
          disabled={validating || saving}
        >
          {validating && <Loader2 className="h-4 w-4 animate-spin" />}
          {validating ? "Validating…" : "Validate YAML"}
        </button>
        <button
          className={`${button} bg-primary text-on-primary hover:bg-primary-active`}
          type="button"
          onClick={onSave}
          disabled={saving || validating}
        >
          {saving && <Loader2 className="h-4 w-4 animate-spin" />}
          {saving ? "Saving…" : "Save YAML"}
        </button>
        <button
          className={`${button} border border-hairline bg-surface-card text-ink hover:bg-canvas`}
          type="button"
          onClick={() => {
            const blob = new Blob([raw], { type: "text/yaml" });
            const url = URL.createObjectURL(blob);
            const anchor = window.document.createElement("a");
            anchor.href = url;
            anchor.download = "agent-config.yaml";
            anchor.click();
            URL.revokeObjectURL(url);
          }}
        >
          Download
        </button>
        <label className={`${button} cursor-pointer border border-hairline bg-surface-card text-ink hover:bg-canvas`}>
          Upload
          <input
            type="file"
            accept=".yaml,.yml,text/yaml"
            className="sr-only"
            onChange={(event) => {
              const file = event.target.files?.[0];
              event.target.value = "";
              if (file) void file.text().then(onChange);
            }}
          />
        </label>
      </div>
      {validation && (
        <div role="status" className="rounded-xl border border-hairline bg-surface-soft p-3 text-sm">
          {validation.valid ? (
            <span className="text-ink">YAML is valid.</span>
          ) : (
            <ul className="space-y-1 text-error">
              {validation.errors.map((item, index) => (
                <li key={`${item.path}-${index}`}>
                  <strong>{item.section}</strong> · {item.path}: {item.message}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      <details>
        <summary className="cursor-pointer text-sm text-ink">Diff against stored spec</summary>
        <pre className="mt-2 max-h-56 overflow-auto rounded-lg border border-hairline bg-canvas p-2.5 whitespace-pre-wrap font-mono text-xs text-ink">
          {diffLines(storedYaml, raw, "stored", "editor")}
        </pre>
      </details>
      <details>
        <summary className="cursor-pointer text-sm text-ink">Diff against Built-in Default</summary>
        <pre className="mt-2 max-h-56 overflow-auto rounded-lg border border-hairline bg-canvas p-2.5 whitespace-pre-wrap font-mono text-xs text-ink">
          {diffLines(defaultYaml, raw, "default", "editor")}
        </pre>
      </details>
    </section>
  );
}
