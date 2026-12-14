"use client";

import { useState } from "react";
import type { HostConfigItem } from "@dashboard/types";
import { Loader2 } from "lucide-react";
import { useHostConfig } from "@/hooks/use-dashboard";
import { CONNECTION_SETTING_KEYS } from "@/lib/dashboard/connections";
import { formatDate } from "@/lib/format";
import { SettingsSection } from "./section-nav";
import { settingsSectionMeta } from "./sections";
import { useOptionalSettingsDrafts } from "./settings-drafts";

export const HOST_DEFAULTS_SECTION_ID = "settings-host-defaults";

const field =
  "w-full bg-canvas border border-hairline focus:border-primary rounded-lg px-3 py-2.5 sm:py-2 text-base sm:text-sm text-ink focus:outline-none";
const button =
  "inline-flex items-center justify-center gap-2 px-4 py-2.5 sm:py-2 rounded-lg text-sm font-semibold transition-colors disabled:opacity-50";

const HELP: Record<string, { description: string; placeholder: string }> = {
  git_name: { description: "The author name on commits made in newly launched sandboxes.", placeholder: "Ada Lovelace" },
  git_email: { description: "The author email on commits made in newly launched sandboxes.", placeholder: "ada@example.com" },
  timezone: {
    description: "The IANA timezone newly launched sandboxes run in. Until one is saved they run in UTC.",
    placeholder: "Europe/Berlin",
  },
  ssh_public_key: {
    description:
      "The public key sandboxes accept for SSH. Without one saved, sandboxes accept the repository's built-in key.",
    placeholder: "ssh-ed25519 AAAA… you@laptop",
  },
  modal_gvisor_cpu_limit: { description: "The most CPU cores a new Modal gVisor sandbox may use.", placeholder: "8" },
  modal_gvisor_memory_limit_gib: { description: "The most memory, in GiB, a new Modal gVisor sandbox may use.", placeholder: "16" },
  modal_vm_cpu_limit: { description: "The most CPU cores a new Modal VM sandbox may use.", placeholder: "8" },
  modal_vm_memory_limit_gib: { description: "The most memory, in GiB, a new Modal VM sandbox may use.", placeholder: "16" },
  openshell_cpu_limit: {
    description: "Leave unset to use the Trusted Device's or gateway's default for new OpenShell sandboxes.",
    placeholder: "Device default",
  },
  openshell_memory_limit_gib: {
    description: "Leave unset to use the Trusted Device's or gateway's default for new OpenShell sandboxes.",
    placeholder: "Device default",
  },
  docker_cloud_size: { description: "CPU and memory come as one pair for each new Docker Cloud sandbox.", placeholder: "" },
};

/** Presentation of the sandbox types the registry declares; the types themselves come from the saved view. */
const SANDBOX_TYPE_LABELS: Record<string, string> = {
  "modal-gvisor": "Modal gVisor",
  "modal-vm": "Modal VM",
  openshell: "OpenShell (Trusted Device)",
  "docker-cloud": "Docker Cloud",
};

const SOURCE_LABELS = { imported: "Imported from the environment", saved: "Saved", default: "Built-in default" } as const;

/** Where the shown value comes from, in words. */
function sourceLabel(item: HostConfigItem, proposed: string | null): string {
  if (item.source) return SOURCE_LABELS[item.source];
  return proposed ? "Suggested from your browser, not saved yet" : "Not set";
}

function SettingRow({ item }: { item: HostConfigItem }) {
  const hostConfig = useHostConfig();
  const drafts = useOptionalSettingsDrafts();
  const [localDraft, setLocalDraft] = useState<string | null>(null);
  const [busy, setBusy] = useState<"save" | "remove" | null>(null);
  const [error, setError] = useState("");
  const help = HELP[item.key];
  const id = `settings-host-${item.key}`;
  const proposed = hostConfig.proposal(item.key);
  const draft = drafts ? (item.key in drafts.hostValues ? drafts.hostValues[item.key] : null) : localDraft;
  const setDraft = (value: string | null) =>
    drafts ? drafts.setHostValue(item.key, value) : setLocalDraft(value);
  const shown = draft ?? hostConfig.startingValue(item.key);
  const dirty = shown.trim() !== "" && shown.trim() !== (item.value ?? "");
  const removable = item.source === "saved" || item.source === "imported";
  const multiline = item.type === "ssh-public-key";
  const numeric = item.type === "cpu-count" || item.type === "memory-gib";
  const Input = multiline ? "textarea" : "input";

  async function run(action: "save" | "remove") {
    setBusy(action);
    setError("");
    const outcome = action === "save" ? await hostConfig.save(item.key, shown.trim()) : await hostConfig.remove(item.key);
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
      {item.type === "sandbox-size" ? (
        <select id={id} className={field} value={shown} onChange={(e) => setDraft(e.target.value)}>
          {(item.options ?? []).map((choice) => (
            <option key={choice.value} value={choice.value}>
              {choice.label}
            </option>
          ))}
        </select>
      ) : (
        <Input
          id={id}
          className={`${field} ${multiline ? "font-mono resize-y min-h-[4.5rem]" : ""}`}
          value={shown}
          placeholder={help?.placeholder}
          spellCheck={false}
          autoComplete="off"
          {...(multiline ? { rows: 3 } : {})}
          {...(numeric ? { type: "number", inputMode: "numeric", min: 1, step: 1 } : {})}
          onChange={(e: React.ChangeEvent<HTMLInputElement & HTMLTextAreaElement>) => setDraft(e.target.value)}
        />
      )}
      <div className="flex flex-col sm:flex-row sm:items-center gap-2">
        <button
          type="button"
          id={`${id}-save`}
          className={`${button} bg-primary hover:bg-primary-active text-on-primary`}
          disabled={busy !== null || !dirty}
          onClick={() => void run("save")}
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
            onClick={() => void run("remove")}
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
 * Host Configuration defaults (ADR 0130, decision 3; ADR 0145): git identity, timezone, and the
 * sandbox SSH public key. Each value saves on its own.
 */
export function HostDefaultsSection() {
  const { settings, status, load } = useHostConfig();
  const meta = settingsSectionMeta("host-defaults");
  const sandboxItems = settings.filter((item) => item.sandbox_type);
  return (
    <SettingsSection
      id={HOST_DEFAULTS_SECTION_ID}
      title={meta.label}
      groupLabel="Workspace"
      description={meta.description}
    >
      <div className="bg-surface-soft border border-hairline rounded-2xl p-4 sm:p-6 shadow-sm space-y-4">
        {status === "idle" && <p className="text-sm text-muted">Loading host defaults…</p>}
        {status === "unavailable" && (
          <div role="alert" className="space-y-2 text-xs sm:text-sm text-error">
            <p>Host defaults could not be loaded from the Factory Backend.</p>
            <button
              type="button"
              className={`${button} bg-surface-card border border-hairline text-ink hover:bg-canvas`}
              onClick={() => void load()}
            >
              Try again
            </button>
          </div>
        )}
        {status === "ready" && (
          <>
            <ul className="space-y-5" aria-label="Host defaults">
              {settings
                .filter(
                  (item) =>
                    (item.section ?? "general") === "general" &&
                    !item.sandbox_type &&
                    !CONNECTION_SETTING_KEYS.includes(item.key),
                )
                .map((item) => (
                  <SettingRow key={item.key} item={item} />
                ))}
            </ul>
            {sandboxItems.length > 0 && <SandboxResources items={sandboxItems} />}
          </>
        )}
      </div>
    </SettingsSection>
  );
}

/**
 * Sandbox resources (ADR 0148): one dropdown chooses the sandbox type, and its limits are edited in place. Each value
 * saves on its own, like every Host Default, and applies to that type's next launch, including a snapshot restore.
 */
function SandboxResources({ items }: { items: HostConfigItem[] }) {
  const types = [...new Set(items.map((item) => item.sandbox_type ?? ""))];
  const [chosen, setChosen] = useState<string | null>(null);
  const current = chosen && types.includes(chosen) ? chosen : types[0];
  return (
    <div id="settings-host-sandbox-resources" className="space-y-4 border-t border-hairline pt-5">
      <div className="space-y-1">
        <h3 className="text-sm font-semibold text-ink">Sandbox resources</h3>
        <p className="text-xs text-muted">
          CPU and memory limits for each sandbox type. Running sandboxes keep what they started with.
        </p>
      </div>
      <label htmlFor="sandbox-resource-type" className="block text-sm font-semibold text-ink">
        Sandbox type
      </label>
      <select
        id="sandbox-resource-type"
        className={field}
        value={current}
        onChange={(e) => setChosen(e.target.value)}
      >
        {types.map((type) => (
          <option key={type} value={type}>
            {SANDBOX_TYPE_LABELS[type] ?? type}
          </option>
        ))}
      </select>
      <ul className="space-y-5" aria-label="Sandbox resources for the selected type">
        {items
          .filter((item) => item.sandbox_type === current)
          .map((item) => (
            <SettingRow key={item.key} item={item} />
          ))}
      </ul>
    </div>
  );
}
