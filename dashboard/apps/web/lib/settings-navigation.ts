/** Stable destinations, including the field links published before the menu existed. */
export const CONNECTION_PANELS = [
  { id: "settings-modal-profiles", label: "Modal Profiles", aliases: ["modal-profile-"] },
  { id: "settings-github-access", label: "GitHub access", aliases: ["settings-github-", "settings-gh-"] },
  { id: "settings-cloudflare-tunnel", label: "Cloudflare tunnel", aliases: ["settings-tunnel-"] },
  { id: "settings-config-store", label: "Configuration store", aliases: ["settings-age-"] },
  { id: "settings-resource-plane", label: "Resource Plane", aliases: ["settings-resource-plane-"] },
] as const;
export const SETTINGS_CATEGORIES = [
  { id: "settings-general", label: "General" },
  { id: "settings-issue-prompts", label: "Issue prompts" },
  { id: "settings-host-defaults", label: "Host defaults" },
  { id: "settings-connections", label: "Connections" },
  { id: "settings-quota-refresher", label: "Quota Refresher" },
  { id: "settings-backup-transfer", label: "Backup and Transfer" },
] as const;

export function settingsPanel(hash: string): string {
  const id = hash.replace(/^#/, "");
  if (id === "settings-connections") return CONNECTION_PANELS[0].id;
  const connection = CONNECTION_PANELS.find((p) => p.id === id || p.aliases.some((a) => id.startsWith(a)));
  if (connection) return connection.id;
  if (SETTINGS_CATEGORIES.some((p) => p.id === id)) return id;
  if (id.startsWith("settings-work-on-issues") || id.startsWith("settings-issue-improvement"))
    return "settings-issue-prompts";
  if (id.startsWith("settings-host-")) return "settings-host-defaults";
  if (id.startsWith("settings-quota-")) return "settings-quota-refresher";
  if (["settings-export", "settings-import", "settings-credentials-transfer"].some((p) => id.startsWith(p)))
    return "settings-backup-transfer";
  return "settings-general";
}
