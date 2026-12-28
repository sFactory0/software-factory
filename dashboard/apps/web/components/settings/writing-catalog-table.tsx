"use client";

import { useState } from "react";
import {
  deriveWritingCatalogRows,
  removeWritingEntry,
  resolveSchemaRef,
  restoreWritingEntry,
  scaffoldSchemaValue,
  upsertWritingEntry,
  writingEntryProblem,
  type JsonSchema,
  type WritingCatalogAction,
  type WritingCatalogEntry,
  type WritingCatalogRow,
} from "@/lib/agent-config";
import { SchemaField, setAtPath } from "./orchestration-schema-field";
import { WritingReappearedNotice, type ReappearedWritingEntry } from "./writing-reappeared-notice";

const ACTION_LABELS: Record<WritingCatalogAction, string> = {
  override: "Override",
  edit: "Edit",
  revert: "Revert to default",
  hide: "Hide",
  show: "Show again",
  remove: "Remove",
};

const KIND_LABELS: Record<WritingCatalogRow["kind"], string> = {
  built_in: "Built-in",
  overridden: "Overridden",
  hidden: "Hidden",
  custom: "Custom",
};

type Editor = {
  mode: "override" | "edit" | "add";
  draft: WritingCatalogEntry;
  error: string;
};

/** The entry editor keeps a built-in or operator-only ID fixed; only a new entry names its ID. */
function editorSchema(schema: JsonSchema, adding: boolean): JsonSchema {
  const properties = schema.properties ?? {};
  if (adding) {
    return { ...schema, properties: { ...properties, id: { ...properties.id, title: "ID" } } };
  }
  return {
    ...schema,
    properties: Object.fromEntries(Object.entries(properties).filter(([key]) => key !== "id")),
  };
}

/** One General → Writing Model catalog table for `models.writing`: built-in rows, overrides, hides and custom entries (ADR 0235 decision 8). */
export function WritingCatalogTable({
  entries,
  builtIn,
  selected,
  defaultSelected,
  entrySchema,
  definitions,
  reappeared = [],
  shadowed = [],
  busy = false,
  canReset,
  onChange,
  onReset,
}: {
  entries: WritingCatalogEntry[];
  builtIn: WritingCatalogEntry[];
  selected: string;
  defaultSelected: string;
  entrySchema: JsonSchema;
  definitions: Record<string, JsonSchema>;
  /** Built-in IDs the one-time migration brought back (ADR 0235 decision 4); the notice names them above the table. */
  reappeared?: string[];
  /** Custom IDs that a newly built-in entry now matches; each replaces that entry as an override (ADR 0235 decision 8). */
  shadowed?: string[];
  busy?: boolean;
  canReset: boolean;
  onChange: (next: WritingCatalogEntry[]) => void;
  onReset: () => void;
}) {
  const [editor, setEditor] = useState<Editor | null>(null);
  const rows = deriveWritingCatalogRows({ entries, builtIn, selected, defaultSelected });
  const itemSchema = resolveSchemaRef(entrySchema, definitions);
  // Each reappeared entry's Hide runs the same row action as the table's own Hide button.
  const reappearedEntries = reappeared.map((id): ReappearedWritingEntry => {
    const row = rows.find((item) => item.id === id);
    return {
      id,
      label: row?.label ?? id,
      onHide: row?.actions.includes("hide") ? () => act(row, "hide") : undefined,
      hideDisabledReason: row?.disabled.hide,
    };
  });

  function openEditor(mode: Editor["mode"], draft: WritingCatalogEntry) {
    setEditor({ mode, draft: JSON.parse(JSON.stringify(draft)) as WritingCatalogEntry, error: "" });
  }

  function act(row: WritingCatalogRow, action: WritingCatalogAction) {
    if (action === "override" || action === "edit") {
      openEditor(action, row.entry ?? row.builtIn ?? { id: row.id });
    } else if (action === "revert" || action === "show") {
      setEditor(null);
      onChange(restoreWritingEntry(entries, builtIn, row.id));
    } else {
      setEditor(null);
      onChange(removeWritingEntry(entries, builtIn, row.id));
    }
  }

  function saveEditor() {
    if (!editor) return;
    const draft = { ...editor.draft, id: String(editor.draft.id ?? "").trim() };
    const problem = writingEntryProblem(draft, entries, builtIn, editor.mode === "add");
    if (problem) {
      setEditor({ ...editor, error: problem });
      return;
    }
    onChange(upsertWritingEntry(entries, builtIn, draft));
    setEditor(null);
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h4 className="text-base font-semibold text-ink">Writing Model catalog</h4>
          <p className="text-sm text-muted">
            Built-in rows follow the Built-in Default on deploy. Overrides, custom entries and hides stay until
            you reset them.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            disabled={busy}
            onClick={() => openEditor("add", scaffoldSchemaValue(itemSchema, definitions) as WritingCatalogEntry)}
            className="rounded-lg border border-hairline bg-surface-card px-3 py-1.5 text-xs font-medium text-ink hover:bg-canvas disabled:opacity-50"
          >
            Add custom model
          </button>
          <button
            type="button"
            disabled={busy || !canReset}
            onClick={onReset}
            className="rounded-lg border border-warning/50 bg-surface-card px-3 py-1.5 text-xs font-medium text-ink hover:bg-canvas disabled:opacity-50"
          >
            Reset to default
          </button>
        </div>
      </div>

      <WritingReappearedNotice entries={reappearedEntries} busy={busy} />

      {shadowed.length > 0 && (
        <div role="status" className="space-y-1.5 rounded-xl border border-warning/40 bg-warning/10 p-3.5">
          <strong className="text-sm font-semibold text-ink">A custom entry now matches a built-in entry</strong>
          <p className="text-xs text-muted">
            The Built-in Default added a Writing Model with the same ID as your custom entry, so your entry now replaces
            it as an override. Edit it to keep your version, or revert it to restore the built-in entry.
          </p>
          <ul className="space-y-0.5 text-xs text-ink">
            {shadowed.map((id) => (
              <li key={id}>
                <span className="font-mono">{id}</span> · {rows.find((row) => row.id === id)?.label ?? id}
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="overflow-x-auto rounded-xl border border-hairline">
        <table aria-label="Writing Model catalog" className="w-full min-w-[40rem] text-left text-sm">
          <thead className="bg-surface-soft text-xs text-muted">
            <tr>
              <th scope="col" className="px-3 py-2 font-medium">Writing Model</th>
              <th scope="col" className="px-3 py-2 font-medium">Provider · model</th>
              <th scope="col" className="px-3 py-2 font-medium">Source</th>
              <th scope="col" className="px-3 py-2 font-medium">Actions</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => {
              const shown = row.entry ?? row.builtIn;
              return (
                <tr key={row.id} className="border-t border-hairline align-top">
                  <td className="px-3 py-2">
                    <div className={`font-medium ${row.kind === "hidden" ? "text-muted line-through" : "text-ink"}`}>
                      {row.label}
                    </div>
                    <div className="font-mono text-xs text-muted break-all">{row.id}</div>
                    <div className="mt-1 flex flex-wrap gap-1">
                      {row.selected && (
                        <span className="rounded-full bg-primary/15 px-2 py-0.5 text-[10px] font-semibold text-ink">
                          Selected
                        </span>
                      )}
                      {row.id === defaultSelected && (
                        <span className="rounded-full bg-canvas px-2 py-0.5 text-[10px] font-semibold text-muted">
                          Built-in Default
                        </span>
                      )}
                    </div>
                  </td>
                  <td className="px-3 py-2 text-muted break-all">
                    {shown ? `${String(shown.provider ?? "")} · ${String(shown.model ?? "")}` : "—"}
                  </td>
                  <td className="px-3 py-2 text-ink">{KIND_LABELS[row.kind]}</td>
                  <td className="px-3 py-2">
                    <div className="flex flex-wrap gap-x-3 gap-y-1.5 text-xs font-medium">
                      {row.actions.map((action) => {
                        const reason = row.disabled[action];
                        return (
                          <button
                            key={action}
                            type="button"
                            disabled={busy || Boolean(reason)}
                            title={reason}
                            onClick={() => act(row, action)}
                            className={`hover:underline disabled:opacity-40 disabled:no-underline ${
                              action === "hide" || action === "remove" ? "text-error" : "text-ink"
                            }`}
                          >
                            {ACTION_LABELS[action]}
                          </button>
                        );
                      })}
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {editor && (
        <section
          aria-label="Writing Model entry editor"
          className="space-y-3 rounded-xl border border-hairline bg-surface-soft p-4"
        >
          <h5 className="text-sm font-semibold text-ink">
            {editor.mode === "add"
              ? "Add custom model"
              : editor.mode === "override"
                ? `Override ${String(editor.draft.label ?? editor.draft.id)}`
                : `Edit ${String(editor.draft.label ?? editor.draft.id)}`}
          </h5>
          {editor.mode !== "add" && (
            <p className="text-xs text-muted">
              The ID <span className="font-mono">{editor.draft.id}</span> stays fixed. Save a changed built-in entry as
              an override; it keeps following the Built-in Default for everything you leave unchanged.
            </p>
          )}
          <SchemaField
            name="entry"
            schema={editorSchema(itemSchema, editor.mode === "add")}
            value={editor.draft}
            path={[]}
            definitions={definitions}
            isRoot
            onChange={(path, value) =>
              setEditor((current) =>
                current
                  ? { ...current, draft: setAtPath(current.draft, path, value) as WritingCatalogEntry, error: "" }
                  : current,
              )
            }
          />
          {editor.error && (
            <p role="alert" className="text-sm text-error">
              {editor.error}
            </p>
          )}
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              disabled={busy}
              onClick={saveEditor}
              className="inline-flex items-center justify-center rounded-lg bg-primary px-4 py-2 text-sm font-medium text-on-primary transition-colors hover:bg-primary-active disabled:opacity-50"
            >
              Save entry
            </button>
            <button
              type="button"
              onClick={() => setEditor(null)}
              className="inline-flex items-center justify-center rounded-lg border border-hairline bg-surface-card px-4 py-2 text-sm font-medium text-ink transition-colors hover:bg-canvas"
            >
              Cancel
            </button>
          </div>
        </section>
      )}
    </div>
  );
}
