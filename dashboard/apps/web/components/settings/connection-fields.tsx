"use client";

import { useState, type ReactNode } from "react";
import { Loader2 } from "lucide-react";
import { useHostConfig } from "@/hooks/use-dashboard";
import { formatDate } from "@/lib/format";
import { useOptionalSettingsDrafts } from "./settings-drafts";

const field =
  "w-full bg-canvas border border-hairline focus:border-primary rounded-lg px-3 py-2.5 sm:py-2 text-base sm:text-sm text-ink focus:outline-none";
const button =
  "inline-flex items-center justify-center gap-2 px-4 py-2.5 sm:py-2 rounded-lg text-sm font-semibold transition-colors disabled:opacity-50";
export const quietButton = `${button} bg-surface-card border border-hairline text-ink hover:bg-canvas`;
export const primaryButton = `${button} bg-primary hover:bg-primary-active text-on-primary`;

const SOURCE = { imported: "Imported from the environment", saved: "Saved", default: "Built-in default" } as const;

/**
 * The frame of a Connections card: title, what it is used for, and the load states of Host Configuration.
 * The children render only once the backend has answered.
 */
export function ConnectionCard({ id, title, description, children }: { id: string; title: string; description: ReactNode; children: ReactNode }) {
  const { status, load } = useHostConfig();
  return (
    <section id={id} className="bg-surface-soft border border-hairline rounded-2xl p-4 sm:p-6 shadow-sm space-y-4 scroll-mt-4">
      <div>
        <h4 className="text-base font-semibold text-ink">{title}</h4>
        <p className="text-xs sm:text-sm text-muted">{description}</p>
      </div>
      {status === "idle" && <p className="text-sm text-muted">Loading {title}…</p>}
      {status === "unavailable" && (
        <div role="alert" className="space-y-2 text-xs sm:text-sm text-error">
          <p>{title} could not be loaded from the Factory Backend.</p>
          <button type="button" className={quietButton} onClick={() => void load()}>
            Try again
          </button>
        </div>
      )}
      {status === "ready" && <div className="space-y-5">{children}</div>}
    </section>
  );
}

interface FieldProps {
  /** The registered Host Configuration key. */
  itemKey: string;
  label: string;
  help: string;
  placeholder: string;
  /** Label for a derived public value, when the key has one. */
  publicKeyLabel?: string;
}

/** The value a secret control sends: trimmed, except a verbatim secret (the Factory Test User password) keeps every character (ADR 0234). */
export function submittedSecret(draft: string, verbatim: boolean): string {
  return verbatim ? draft : draft.trim();
}

/**
 * A write-only Connection value: shown only as its `…last4` hint, never read back. Saving replaces it; nothing is
 * checked over the network, so a saved value is well formed but not proven to work. A secret with no hint (ADR 0234)
 * shows only that it is saved.
 */
export function SecretField({
  itemKey,
  label,
  help,
  placeholder,
  publicKeyLabel = "Public key",
  verbatim = false,
}: FieldProps & { verbatim?: boolean }) {
  const hostConfig = useHostConfig();
  const drafts = useOptionalSettingsDrafts();
  const item = hostConfig.credentials.find((entry) => entry.key === itemKey);
  const [localDraft, setLocalDraft] = useState("");
  const [busy, setBusy] = useState<"save" | "remove" | null>(null);
  const [error, setError] = useState("");
  const id = `settings-${itemKey.replaceAll("_", "-")}`;
  const draft = drafts ? (drafts.secretValues[itemKey] ?? "") : localDraft;
  const setDraft = (value: string) =>
    drafts ? drafts.setSecretValue(itemKey, value) : setLocalDraft(value);

  async function run(action: "save" | "remove") {
    setBusy(action);
    setError("");
    const outcome =
      action === "save"
        ? await hostConfig.save(itemKey, submittedSecret(draft, verbatim))
        : await hostConfig.remove(itemKey);
    if (!outcome.ok) setError(outcome.error);
    else if (action === "save") setDraft("");
    setBusy(null);
  }

  return (
    <div className="space-y-2">
      <label htmlFor={id} className="block text-sm font-semibold text-ink">
        {label}
      </label>
      <p className="text-xs text-muted">{help}</p>
      <p className="text-xs text-muted" data-secret-state={item?.configured ? "saved" : "missing"}>
        {item?.configured ? (
          <>
            {item.hint ? (
              <>
                Saved <span className="font-mono text-ink">{item.hint}</span>
              </>
            ) : (
              "Saved"
            )}
            {/* A secret with no hint says "Saved" once: its source is that same saved value. */}
            {item.source && (item.hint || item.source !== "saved") ? ` · ${SOURCE[item.source]}` : ""}
            {item.updated_at ? ` · ${formatDate(item.updated_at)}` : ""}. Paste a new one to replace it.
          </>
        ) : (
          "Not saved."
        )}
      </p>
      {item?.public_key && (
        <p className="text-xs text-muted" data-public-key={itemKey}>
          {publicKeyLabel}: <span className="font-mono text-ink break-all">{item.public_key}</span>
        </p>
      )}
      <input
        id={id}
        type="password"
        className={`${field} font-mono`}
        value={draft}
        placeholder={placeholder}
        spellCheck={false}
        autoComplete="new-password"
        onChange={(e) => setDraft(e.target.value)}
      />
      <div className="flex flex-col sm:flex-row gap-2">
        <button type="button" id={`${id}-save`} className={primaryButton} disabled={busy !== null || !draft.trim()} onClick={() => void run("save")}>
          {busy === "save" && <Loader2 className="w-4 h-4 animate-spin" />}
          {busy === "save" ? "Saving…" : item?.configured ? "Replace" : "Save"}
        </button>
        {item?.configured && (
          <button type="button" id={`${id}-remove`} className={quietButton} disabled={busy !== null} onClick={() => void run("remove")}>
            {busy === "remove" ? "Removing…" : "Remove"}
          </button>
        )}
      </div>
      {error && (
        <p role="alert" className="text-xs text-error break-words">
          {error}
        </p>
      )}
    </div>
  );
}

/**
 * A plain setting that sits beside its Connection: shown, editable, and removable once saved. `note` may warn about the
 * value as shown; a warning never blocks Save.
 */
export function SettingField({ itemKey, label, help, placeholder, note }: FieldProps & { note?: (value: string) => string | null }) {
  const hostConfig = useHostConfig();
  const drafts = useOptionalSettingsDrafts();
  const item = hostConfig.settings.find((entry) => entry.key === itemKey);
  const [localDraft, setLocalDraft] = useState<string | null>(null);
  const [busy, setBusy] = useState<"save" | "remove" | null>(null);
  const [error, setError] = useState("");
  const id = `settings-${itemKey.replaceAll("_", "-")}`;
  const draft = drafts ? (itemKey in drafts.hostValues ? drafts.hostValues[itemKey] : null) : localDraft;
  const setDraft = (value: string | null) =>
    drafts ? drafts.setHostValue(itemKey, value) : setLocalDraft(value);
  const shown = draft ?? item?.value ?? "";
  const warning = note?.(shown) ?? null;
  const dirty = shown.trim() !== "" && shown.trim() !== (item?.value ?? "");
  const removable = item?.source === "saved" || item?.source === "imported";

  async function run(action: "save" | "remove") {
    setBusy(action);
    setError("");
    const outcome = action === "save" ? await hostConfig.save(itemKey, shown.trim()) : await hostConfig.remove(itemKey);
    if (outcome.ok) setDraft(null);
    else setError(outcome.error);
    setBusy(null);
  }

  return (
    <div className="space-y-2">
      <label htmlFor={id} className="block text-sm font-semibold text-ink">
        {label}
      </label>
      <p className="text-xs text-muted">{help}</p>
      <input
        id={id}
        className={field}
        value={shown}
        placeholder={placeholder}
        spellCheck={false}
        autoComplete="off"
        onChange={(e) => setDraft(e.target.value)}
      />
      {warning && (
        <p role="status" className="text-xs text-warning">
          {warning}
        </p>
      )}
      <div className="flex flex-col sm:flex-row sm:items-center gap-2">
        <button type="button" id={`${id}-save`} className={primaryButton} disabled={busy !== null || !dirty} onClick={() => void run("save")}>
          {busy === "save" && <Loader2 className="w-4 h-4 animate-spin" />}
          {busy === "save" ? "Saving…" : "Save"}
        </button>
        {removable && (
          <button type="button" id={`${id}-remove`} className={quietButton} disabled={busy !== null} onClick={() => void run("remove")}>
            {busy === "remove" ? "Removing…" : "Remove saved value"}
          </button>
        )}
        <span className="text-xs text-muted sm:ml-auto">
          {item?.source ? SOURCE[item.source] : "Not set"}
          {item?.updated_at ? ` · ${formatDate(item.updated_at)}` : ""}
        </span>
      </div>
      {error && (
        <p role="alert" className="text-xs text-error break-words">
          {error}
        </p>
      )}
    </div>
  );
}
