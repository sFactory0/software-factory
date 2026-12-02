"use client";

import { useSettingsDraft, useSettingsOperation } from "./settings-visit";

import { useState } from "react";
import type { HostConfigItem } from "@dashboard/types";
import { Loader2 } from "lucide-react";
import { useHostConfig } from "@/hooks/use-dashboard";
import { CONNECTION_SETTING_KEYS } from "@/lib/dashboard/connections";
import { formatDate } from "@/lib/format";

export const HOST_DEFAULTS_SECTION_ID = "settings-host-defaults";

const field =
  "w-full bg-canvas border border-hairline focus:border-primary rounded-lg px-3 py-2.5 sm:py-2 text-base sm:text-sm text-ink focus:outline-none";
const button =
  "inline-flex items-center justify-center gap-2 px-4 py-2.5 sm:py-2 rounded-lg text-sm font-semibold transition-colors disabled:opacity-50";

const HELP: Record<string, { description: string; placeholder: string }> = {
  git_name: {
    description: "The author name on commits made in newly launched sandboxes.",
    placeholder: "Ada Lovelace",
  },
  git_email: {
    description: "The author email on commits made in newly launched sandboxes.",
    placeholder: "ada@example.com",
  },
  timezone: {
    description: "The IANA timezone newly launched sandboxes run in. Until one is saved they run in UTC.",
    placeholder: "Europe/Berlin",
  },
  ssh_public_key: {
    description:
      "The public key sandboxes accept for SSH. Without one saved, sandboxes accept the repository's built-in key.",
    placeholder: "ssh-ed25519 AAAA… you@laptop",
  },
};

const SOURCE_LABELS = {
  imported: "Imported from the environment",
  saved: "Saved",
  default: "Built-in default",
} as const;

/** Where the shown value comes from, in words. */
function sourceLabel(item: HostConfigItem, proposed: string | null): string {
  if (item.source) return SOURCE_LABELS[item.source];
  return proposed ? "Suggested from your browser, not saved yet" : "Not set";
}

function SettingRow({ item }: { item: HostConfigItem }) {
  const operation = useSettingsOperation();
  const hostConfig = useHostConfig();
  const [draft, setDraft] = useState<string | null>(null);
  const [busy, setBusy] = useState<"save" | "remove" | null>(null);
  const [error, setError] = useState("");
  const help = HELP[item.key];
  const id = `settings-host-${item.key}`;
  const proposed = hostConfig.proposal(item.key);
  const shown = draft ?? hostConfig.startingValue(item.key);
  useSettingsDraft(`host_settings.${item.key}`, draft !== null && shown !== (item.value ?? ""), () => setDraft(null));
  const dirty = shown.trim() !== "" && shown.trim() !== (item.value ?? "");
  const removable = item.source === "saved" || item.source === "imported";
  const multiline = item.type === "ssh-public-key";
  const Input = multiline ? "textarea" : "input";

  async function run(action: "save" | "remove") {
    setBusy(action);
    setError("");
    const outcome =
      action === "save" ? await hostConfig.save(item.key, shown.trim()) : await hostConfig.remove(item.key);
    if (outcome.ok) setDraft(null);
    else setError(outcome.error);
    setBusy(null);
  }

  return (
    <li className="space-y-2">
      <label htmlFor={id} className="block text-sm font-semibold text-ink">
        {item.label}
      </label>
      {help && <p className="text-xs text-muted">{help.description}</p>}
      <Input
        id={id}
        className={`${field} ${multiline ? "font-mono resize-y min-h-[4.5rem]" : ""}`}
        value={shown}
        placeholder={help?.placeholder}
        spellCheck={false}
        autoComplete="off"
        {...(multiline ? { rows: 3 } : {})}
        onChange={(e: React.ChangeEvent<HTMLInputElement & HTMLTextAreaElement>) => setDraft(e.target.value)}
      />
      <div className="flex flex-col sm:flex-row sm:items-center gap-2">
        <button
          type="button"
          id={`${id}-save`}
          className={`${button} bg-primary hover:bg-primary-active text-on-primary`}
          disabled={busy !== null || !dirty}
          onClick={() => void operation(() => run("save"))}
        >
          {busy === "save" && <Loader2 className="w-4 h-4 animate-spin" />}
          {busy === "save" ? "Saving…" : "Save"}
        </button>
        {removable && (
          <button
            type="button"
            id={`${id}-remove`}
            className={`${button} bg-surface-card border border-hairline text-ink hover:bg-canvas`}
            disabled={busy !== null}
            onClick={() => void operation(() => run("remove"))}
          >
            {busy === "remove" ? "Removing…" : "Remove saved value"}
          </button>
        )}
        <span className="text-xs text-muted sm:ml-auto">
          {sourceLabel(item, proposed && draft === null ? proposed : null)}
          {item.updated_at ? ` · ${formatDate(item.updated_at)}` : ""}
        </span>
      </div>
      {error && (
        <p role="alert" className="text-xs text-error break-words">
          {error}
        </p>
      )}
    </li>
  );
}

/**
 * Host defaults: git identity, timezone, and the sandbox SSH public key.
 * Each saves independently of General and Issue prompts.
 */
export function HostDefaultsSection() {
  const operation = useSettingsOperation();
  const { settings, status, load } = useHostConfig();
  return (
    <section
      id={HOST_DEFAULTS_SECTION_ID}
      className="bg-surface-soft border border-hairline rounded-2xl p-4 sm:p-6 shadow-sm space-y-4 scroll-mt-4"
    >
      <div>
        <h3 className="text-lg sm:text-xl font-bold tracking-tight text-ink">Host defaults</h3>
        <p className="text-xs sm:text-sm text-muted">
          Used by every sandbox launched afterwards. Each value saves on its own; running sandboxes keep what they
          started with.
        </p>
      </div>
      {status === "idle" && <p className="text-sm text-muted">Loading host defaults…</p>}
      {status === "unavailable" && (
        <div role="alert" className="space-y-2 text-xs sm:text-sm text-error">
          <p>Host defaults could not be loaded from the Factory Backend.</p>
          <button
            type="button"
            className={`${button} bg-surface-card border border-hairline text-ink hover:bg-canvas`}
            onClick={() => void operation(() => load())}
          >
            Try again
          </button>
        </div>
      )}
        <ul hidden={status !== "ready"} className="space-y-5" aria-label="Host defaults">
          {settings
            .filter((item) => (item.section ?? "general") === "general" && !CONNECTION_SETTING_KEYS.includes(item.key))
            .map((item) => (
              <SettingRow key={item.key} item={item} />
            ))}
        </ul>
    </section>
  );
}
