"use client";

import { applySettingsImport, createSettingsVisit } from "@/lib/settings-visit";
import { useSettingsVisit, useSettingsOperation } from "./settings-visit";
import { useConfirm, useDashboardModules, useNotify } from "@/hooks/use-dashboard";
import { CredentialsTransferCard } from "./credentials-transfer-card";
import { useRef } from "react";
import type { SettingsTransferField, SettingsTransferSection, SettingsTransferStatus } from "@dashboard/types";
import { Download, Loader2, Upload } from "lucide-react";
import { BACKUP_TRANSFER_SECTION_ID, SettingsSection } from "@/components/settings/section-nav";
import { useSettingsTransfer } from "@/hooks/use-dashboard";

const card = "bg-surface-soft border border-hairline rounded-2xl p-4 sm:p-6 shadow-sm space-y-3 text-sm";
const button =
  "inline-flex items-center justify-center gap-2 px-4 py-2.5 sm:py-2 rounded-lg text-sm font-semibold transition-colors disabled:opacity-50";
const MAX_SHOWN = 80;

const STATUS_LABELS: Record<SettingsTransferStatus, string> = {
  new: "New",
  changed: "Changed",
  unchanged: "Unchanged",
};
const STATUS_STYLES: Record<SettingsTransferStatus, string> = {
  new: "bg-success/15 border-success/40 text-ink",
  changed: "bg-primary/10 border-primary/40 text-ink",
  unchanged: "bg-canvas border-hairline text-muted",
};
const OUTCOME_LABELS = { applied: "Imported", unchanged: "Already up to date", failed: "Not imported" } as const;

/** A value as the operator reads it: switches as On/Off, a missing value by what it means, long text shortened. */
export function showValue(value: unknown, missing = "Not set"): string {
  if (value === null || value === undefined) return missing;
  if (typeof value === "boolean") return value ? "On" : "Off";
  const text = String(value);
  return text.length > MAX_SHOWN ? `${text.slice(0, MAX_SHOWN)}…` : text;
}

function FieldRow({ field }: { field: SettingsTransferField }) {
  // A prompt or template that is null follows the built-in default, so say that rather than "Not set".
  const missing = field.key.endsWith("template") || field.key.endsWith("prompt") ? "Built-in default" : "Not set";
  return (
    <li className="flex flex-wrap items-baseline gap-x-2 text-xs sm:text-sm break-words">
      <span className="font-medium text-ink">{field.label}</span>
      {field.change === "unchanged" ? (
        <span className="text-muted">{showValue(field.incoming, missing)} (same)</span>
      ) : (
        <span className="text-muted">
          {showValue(field.current, missing)} →{" "}
          <span className="text-ink">
            {field.change === "removed" ? "Cleared" : showValue(field.incoming, missing)}
          </span>
        </span>
      )}
    </li>
  );
}

/** One section of the file: its status, the settings it carries, what could not be imported, and warnings. */
function SectionCard({
  section,
  checked,
  disabled,
  outcome,
  onToggle,
}: {
  section: SettingsTransferSection;
  checked: boolean;
  disabled: boolean;
  outcome?: keyof typeof OUTCOME_LABELS;
  onToggle: () => void;
}) {
  const inputId = `settings-import-${section.id}`;
  return (
    <li className="border border-hairline rounded-xl p-3 space-y-2 bg-surface-card">
      <div className="flex flex-wrap items-center gap-2">
        <input
          id={inputId}
          type="checkbox"
          checked={checked}
          disabled={disabled}
          onChange={onToggle}
          className="h-4 w-4"
        />
        <label htmlFor={inputId} className="font-semibold text-ink">
          {section.label}
        </label>
        <span className={`px-2 py-0.5 rounded-full border text-[11px] ${STATUS_STYLES[section.status]}`}>
          {STATUS_LABELS[section.status]}
        </span>
        {outcome && <span className="text-xs font-medium text-ink">{OUTCOME_LABELS[outcome]}</span>}
      </div>
      {section.fields.length > 0 && (
        <ul className="space-y-1" aria-label={`${section.label} settings`}>
          {section.fields.map((field) => (
            <FieldRow key={field.key} field={field} />
          ))}
        </ul>
      )}
      {section.skipped.length > 0 && (
        <ul className="space-y-1" aria-label={`${section.label} skipped`}>
          {section.skipped.map((item) => (
            <li key={item.field} className="text-xs text-error break-words">
              <span className="font-semibold">Skipped {item.field}:</span> {item.reason}
            </li>
          ))}
        </ul>
      )}
      {section.warnings.map((warning) => (
        <p key={warning} role="status" className="text-xs text-muted break-words">
          Warning: {warning}
        </p>
      ))}
    </li>
  );
}

/** Backup and Transfer: a Settings Export that is safe to share (ADR 0132); an encrypted Credentials Transfer. */
export function BackupTransferSection() {
  const transfer = useSettingsTransfer();
  const modules = useDashboardModules();
  const visit = useSettingsVisit();
  const operation = useSettingsOperation();
  const confirm = useConfirm();
  const notify = useNotify();

  async function applyImport() {
    try {
      await applySettingsImport({
        visit: visit ?? createSettingsVisit(),
        sections: (transfer.preview?.sections ?? []).filter((s) => transfer.selected.includes(s.id)),
        confirm: () =>
          confirm({
            title: "Discard affected unsaved edits?",
            message:
              "Importing will replace settings with unsaved edits, including edits in other categories. Only successfully imported fields will discard their drafts.",
            confirmLabel: "Import and discard affected edits",
          }),
        apply: async () => {
          await transfer.apply();
          return modules.settingsTransfer.snapshot().result;
        },
        refresh: async (accepted) => {
          const factoryLoaded = await modules.factorySettings.load();
          const hostLoaded = await modules.hostConfig.load();
          if (!factoryLoaded || !hostLoaded)
            notify(
              "Some imported settings could not be refreshed; their drafts were retained. Reload Settings to see the saved values.",
              "error",
            );
          return accepted.filter((s) =>
            s.id === "factory_settings" ? factoryLoaded : s.id === "host_settings" ? hostLoaded : true,
          );
        },
      });
    } catch (err) {
      notify(`Import completed, but refresh failed: ${err instanceof Error ? err.message : String(err)}`, "error");
    }
  }

  const input = useRef<HTMLInputElement>(null);
  const busy = transfer.phase === "reading" || transfer.phase === "applying";
  const previewed = transfer.phase === "previewed" || transfer.phase === "applying" || transfer.phase === "applied";
  const results = new Map((transfer.result?.sections ?? []).map((s) => [s.id, s]));
  const sections = transfer.result?.sections ?? transfer.preview?.sections ?? [];

  async function choose(file: File | undefined) {
    if (!file) return;
    try {
      await transfer.choose(file.name, await file.text());
    } catch {
      notify("That file could not be read. Choose it again or try another file.", "error");
    }
    // Allow choosing the same file again after a change.
    if (input.current) input.current.value = "";
  }

  return (
    <SettingsSection
      id={BACKUP_TRANSFER_SECTION_ID}
      title="Backup and Transfer"
      description="Move your configuration to another Factory Dashboard."
    >
      <div id="settings-export" className={card}>
        <div>
          <h4 className="text-base font-semibold text-ink">Settings Export</h4>
          <p className="text-xs sm:text-sm text-muted">
            Download your host defaults, Writing Model, Default Repository, prompts and Quota Refresher settings as one
            file. It never contains a Connection or a Sign-in, so it is safe to share or attach to an issue.
          </p>
        </div>
        <button
          id="settings-export-btn"
          type="button"
          disabled={transfer.exporting}
          onClick={() => void operation(() => transfer.exportSettings())}
          className={`${button} bg-primary hover:bg-primary-active text-on-primary`}
        >
          {transfer.exporting ? <Loader2 className="w-4 h-4 animate-spin" /> : <Download className="w-4 h-4" />}
          {transfer.exporting ? "Preparing…" : "Download Settings Export"}
        </button>
      </div>

      <div id="settings-import" className={card}>
        <div>
          <h4 className="text-base font-semibold text-ink">Import settings</h4>
          <p className="text-xs sm:text-sm text-muted">
            Choose a Settings Export to see what it would change. Each section you import replaces that section here; it
            is never merged. Settings that cannot be used on this Factory are skipped and listed. Connections and
            Sign-ins are never imported.
          </p>
        </div>
        <input
          ref={input}
          id="settings-import-file"
          type="file"
          accept="application/json,.json"
          aria-label="Settings Export file"
          disabled={busy}
          onChange={(e) => {
            const file = e.target.files?.[0];
            void operation(() => choose(file));
          }}
          className="block w-full text-xs sm:text-sm text-muted file:mr-3 file:rounded-lg file:border file:border-hairline file:bg-surface-card file:px-3 file:py-2 file:text-sm file:font-semibold file:text-ink"
        />
        {transfer.phase === "reading" && <p className="text-xs text-muted">Reading {transfer.fileName}…</p>}
        {transfer.error && (
          <div
            role="alert"
            className="p-3 rounded-lg bg-error/10 border border-error/30 text-xs text-error break-words"
          >
            {transfer.error}
          </div>
        )}
        {previewed && (
          <>
            <p className="text-xs text-muted">
              <span className="font-mono text-ink">{transfer.fileName}</span>
              {transfer.phase !== "applied" && " — choose what to import."}
            </p>
            {sections.length === 0 ? (
              <p className="text-xs text-muted">This file has no sections this Factory can import.</p>
            ) : (
              <ul className="space-y-2" aria-label="Sections in the file">
                {sections.map((section) => (
                  <SectionCard
                    key={section.id}
                    section={section}
                    checked={transfer.selected.includes(section.id)}
                    disabled={transfer.phase !== "previewed" || section.status === "unchanged"}
                    outcome={results.get(section.id)?.outcome}
                    onToggle={() => transfer.toggle(section.id)}
                  />
                ))}
              </ul>
            )}
            {(transfer.preview?.ignored_sections.length ?? 0) > 0 && (
              <p className="text-xs text-muted">
                Ignored sections this Factory does not know: {transfer.preview?.ignored_sections.join(", ")}.
              </p>
            )}
            <div className="flex flex-col sm:flex-row gap-2.5">
              {transfer.phase !== "applied" && (
                <button
                  id="settings-import-apply-btn"
                  type="button"
                  disabled={transfer.phase !== "previewed" || transfer.selected.length === 0}
                  onClick={() => void operation(applyImport)}
                  className={`${button} bg-primary hover:bg-primary-active text-on-primary`}
                >
                  {transfer.phase === "applying" ? (
                    <Loader2 className="w-4 h-4 animate-spin" />
                  ) : (
                    <Upload className="w-4 h-4" />
                  )}
                  {transfer.phase === "applying" ? "Importing…" : "Import selected sections"}
                </button>
              )}
              <button
                id="settings-import-reset-btn"
                type="button"
                disabled={transfer.phase === "applying"}
                onClick={() => transfer.reset()}
                className={`${button} bg-surface-card border border-hairline text-ink hover:bg-canvas`}
              >
                {transfer.phase === "applied" ? "Done" : "Cancel"}
              </button>
            </div>
          </>
        )}
      </div>

      <CredentialsTransferCard />
    </SettingsSection>
  );
}
