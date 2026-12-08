export type SettingsGroupId = "workspace" | "integrations" | "data";

export type SettingsSectionId =
  | "general"
  | "orchestration"
  | "prompts"
  | "host-defaults"
  | "connections"
  | "model-fallback"
  | "quota-refresher"
  | "backup-transfer";

export interface SettingsEntryMeta {
  /** Element ID of the card or control inside the section, used for search jump targets. */
  id: string;
  label: string;
  description: string;
  keywords: readonly string[];
}

export interface SettingsSectionMeta {
  id: SettingsSectionId;
  group: SettingsGroupId;
  label: string;
  description: string;
  entries: readonly SettingsEntryMeta[];
}

export const SETTINGS_PATH = "/settings";

export const SETTINGS_GROUPS: readonly { id: SettingsGroupId; label: string }[] = [
  { id: "workspace", label: "Workspace" },
  { id: "integrations", label: "Integrations" },
  { id: "data", label: "Data" },
];

/** Ordered registry of Factory Settings sections (ADR 0145). First entry is the default. */
export const SETTINGS_SECTIONS: readonly SettingsSectionMeta[] = [
  {
    id: "general",
    group: "workspace",
    label: "General",
    description: "Writing Model, Default Subagent Model, and Default Repository used for new sandboxes and Scratchpad Issues.",
    entries: [
      {
        id: "settings-writing-model",
        label: "Writing Model",
        description: "Model and thinking effort for Scratchpad Issues and T3 Code text generation in new sandboxes.",
        keywords: ["model", "writing", "effort", "thinking", "t3", "antigravity", "codex", "claude", "opencode"],
      },
      {
        id: "settings-subagent-model",
        label: "Default Subagent Model",
        description: "Default model and thinking effort for T3 delegated subagents in new sandboxes.",
        keywords: ["subagent", "delegate", "model", "effort", "thinking", "luna", "haiku", "hydrogen", "deepseek"],
      },
      {
        id: "settings-default-repository",
        label: "Default Repository",
        description: "Preselected in the Builder, Launch Sandbox form, and new Issue Drafts.",
        keywords: ["repository", "repo", "catalog", "builder", "default"],
      },
      {
        id: "settings-apply-btn",
        label: "Apply to running sandboxes",
        description: "Apply the saved Orchestration Spec to running sandboxes and report session requirements.",
        keywords: ["apply", "running", "sandboxes", "session"],
      },
    ],
  },
  {
    id: "prompts",
    group: "workspace",
    label: "Prompts",
    description: "Shared templates and instructions used by the Scratchpad and Builder.",
    entries: [
      {
        id: "settings-work-on-issues",
        label: "Work on Issues",
        description: "Prompt placed in the Builder when opening GitHub issues from the Scratchpad.",
        keywords: ["template", "issues", "builder", "scratchpad", "open in builder"],
      },
      {
        id: "settings-issue-improvement",
        label: "Issue Improvement Prompt",
        description: "Instructions followed by the Writing Model when improving a Scratchpad Issue Draft.",
        keywords: ["improve", "prompt", "scratchpad", "draft"],
      },
    ],
  },
  {
    id: "orchestration",
    group: "workspace",
    label: "Orchestration",
    description: "Agent roles, model catalogs, prompts, and runtime defaults for new sandboxes.",
    entries: [
      { id: "settings-orchestration-structured", label: "Structured controls", description: "Schema-driven controls for every Orchestration Spec section.", keywords: ["agents", "subagents", "roles", "delegate", "models", "t3", "opencode"] },
      { id: "settings-orchestration-schema-subagents", label: "Subagents", description: "Agent roles, delegate provider/model/effort, native models, ordered fallbacks, and model enforcement.", keywords: ["roles", "default", "lookup", "add", "edit", "remove", "provider", "model", "effort", "native", "fallback", "force_subagent_model", "off"] },
      { id: "settings-orchestration-schema-t3", label: "T3 defaults", description: "Default T3 Code thread and runtime settings.", keywords: ["thread", "environment", "mode", "sandbox", "default", "worktree"] },
      { id: "settings-orchestration-schema-models", label: "Model catalogs", description: "Writing and provider model catalog entries.", keywords: ["catalog", "writing", "provider", "model", "effort", "antigravity", "codex", "claude", "opencode"] },
      { id: "settings-orchestration-schema-writing_model", label: "Writing Model spec", description: "Selected Writing Model catalog entry.", keywords: ["writing", "selected", "model", "scratchpad", "builder"] },
      { id: "settings-orchestration-schema-fallback", label: "Model Fallback spec", description: "Ordered model fallback defaults for new enrollments.", keywords: ["fallback", "rules", "provider", "model", "sequence", "quota"] },
      { id: "settings-orchestration-schema-prompts", label: "Prompt spec", description: "Work on Issues and Issue Improvement prompts.", keywords: ["prompts", "template", "work_on_issues_template", "issue_improvement_prompt", "scratchpad", "builder"] },
      { id: "settings-orchestration-schema-opencode", label: "OpenCode spec", description: "OpenCode defaults and configuration.", keywords: ["opencode", "default", "provider", "model", "configuration"] },
      { id: "settings-orchestration-yaml", label: "Raw YAML editor", description: "Edit, validate, compare, upload, and download the Orchestration Spec.", keywords: ["yaml", "validate", "diff", "upload", "download"] },
      { id: "settings-orchestration-apply", label: "Apply to running sandboxes", description: "Apply the saved Orchestration Spec to running sandboxes.", keywords: ["apply", "running", "sandbox", "session", "relaunch"] },
    ],
  },
  {
    id: "host-defaults",
    group: "workspace",
    label: "Host Defaults",
    description: "Host settings affect newly launched sandboxes. Each value saves on its own; running sandboxes keep what they started with.",
    entries: [
      {
        id: "settings-host-git_name",
        label: "Git name",
        description: "Author name on commits made in newly launched sandboxes.",
        keywords: ["git", "name", "author", "commit"],
      },
      {
        id: "settings-host-git_email",
        label: "Git email",
        description: "Author email on commits made in newly launched sandboxes.",
        keywords: ["git", "email", "author", "commit"],
      },
      {
        id: "settings-host-timezone",
        label: "Timezone",
        description: "IANA timezone newly launched sandboxes run in.",
        keywords: ["timezone", "tz", "iana", "utc", "clock"],
      },
      {
        id: "settings-host-ssh_public_key",
        label: "Sandbox SSH public key",
        description: "Public key sandboxes accept for SSH access.",
        keywords: ["ssh", "key", "public", "ed25519", "authorized"],
      },
    ],
  },
  {
    id: "connections",
    group: "integrations",
    label: "Connections",
    description: "Credentials the factory uses for external services. They are never shown again after saving.",
    entries: [
      {
        id: "settings-modal-profiles",
        label: "Modal Profiles",
        description: "Modal workspaces and tokens sandboxes run in.",
        keywords: ["modal", "profile", "token", "workspace"],
      },
      {
        id: "settings-github-access",
        label: "GitHub access",
        description: "Runtime GitHub token and organization for Repository Catalog and Issues.",
        keywords: ["github", "token", "organization", "org", "catalog"],
      },
      {
        id: "settings-cloudflare-tunnel",
        label: "Cloudflare tunnel",
        description: "Tunnel token and desktop link domain for sandboxes.",
        keywords: ["cloudflare", "tunnel", "domain", "xfce"],
      },
      {
        id: "settings-config-store",
        label: "Configuration store",
        description: "Age decryption key for encrypted environment files in Central Config Store.",
        keywords: ["age", "sops", "decryption", "key", "central config store"],
      },
      {
        id: "settings-resource-plane",
        label: "Resource Plane",
        description: "Admin token and optional domain override for databases and S3 storage.",
        keywords: ["resource", "plane", "database", "postgres", "s3", "storage"],
      },
    ],
  },
  {
    id: "model-fallback",
    group: "integrations",
    label: "Model Fallback",
    description: "Continue enrolled coding conversations after a confirmed quota limit. Each conversation keeps its saved sequence until you explicitly update it.",
    entries: [
      {
        id: "settings-model-fallback",
        label: "Fallback defaults",
        description: "Ordered fallback sequences per starting Provider and model for new enrollments.",
        keywords: ["fallback", "model", "quota", "sequence", "recovery", "limit", "provider"],
      },
    ],
  },
  {
    id: "quota-refresher",
    group: "integrations",
    label: "Quota Refresher",
    description: "Scheduled runs check every provider's quota and send a Quota Ping only to start an unused five-hour window. These settings save on their own.",
    entries: [
      {
        id: "settings-quota-refresher",
        label: "Quota Pings",
        description: "Per-provider switches for Codex, Claude, Antigravity, and OpenCode.",
        keywords: ["ping", "quota", "codex", "claude", "antigravity", "opencode"],
      },
      {
        id: "settings-quota-interval",
        label: "Ping interval",
        description: "How often scheduled runs check quotas and send eligible pings.",
        keywords: ["interval", "minutes", "schedule"],
      },
      {
        id: "settings-quota-no-ping-enabled",
        label: "No-ping period",
        description: "Daily window and timezone when scheduled runs send no pings.",
        keywords: ["no-ping", "quiet", "period", "timezone"],
      },
    ],
  },
  {
    id: "backup-transfer",
    group: "data",
    label: "Backup & Transfer",
    description: "Protect T3 usage in Google Drive, or move your configuration or encrypted credentials to another Factory Dashboard.",
    entries: [
      {
        id: "settings-drive-backup",
        label: "Google Drive backup",
        description: "Connect Google Drive, run a backup, and check the daily 03:00 UTC snapshot and its failures.",
        keywords: ["google", "drive", "backup", "usage", "snapshot", "oauth", "daily", "encrypted"],
      },
      {
        id: "settings-drive-restore",
        label: "Restore T3 usage",
        description: "Validate a Drive or uploaded archive, review its summary, and replace the T3 usage store.",
        keywords: ["restore", "usage", "archive", "passphrase", "preview", "replace"],
      },
      {
        id: "settings-export",
        label: "Settings Export",
        description: "Download secret-free JSON of host defaults, Writing Model, prompts, Model Fallback defaults, and Quota Refresher.",
        keywords: ["export", "download", "json", "backup"],
      },
      {
        id: "settings-import",
        label: "Import settings",
        description: "Preview and apply sections from a Settings Export file.",
        keywords: ["import", "restore", "preview", "json"],
      },
      {
        id: "settings-credentials-transfer",
        label: "Credentials Transfer",
        description: "Passphrase-encrypted archive of Connections, Antigravity Sign-ins, and OpenCode Sign-in.",
        keywords: ["credentials", "transfer", "age", "passphrase", "encrypted"],
      },
    ],
  },
];

const HASH_SECTION_PREFIXES: readonly [string, SettingsSectionId][] = [
  ["settings-host-", "host-defaults"],
  ["settings-quota-", "quota-refresher"],
];

const HASH_TO_SECTION: Record<string, SettingsSectionId> = {
  "settings-general": "general",
  "settings-writing-model": "general",
  "settings-subagent-model": "general",
  "settings-default-repository": "general",
  "settings-apply-results": "general",
  "settings-apply-btn": "general",
  "settings-prompts": "prompts",
  "settings-orchestration-structured": "orchestration",
  "settings-orchestration-schema-subagents": "orchestration",
  "settings-orchestration-schema-t3": "orchestration",
  "settings-orchestration-schema-models": "orchestration",
  "settings-orchestration-schema-writing_model": "orchestration",
  "settings-orchestration-schema-fallback": "orchestration",
  "settings-orchestration-schema-prompts": "orchestration",
  "settings-orchestration-schema-opencode": "orchestration",
  "settings-orchestration-yaml": "orchestration",
  "settings-orchestration-apply": "orchestration",
  "settings-work-on-issues": "prompts",
  "settings-issue-improvement": "prompts",
  "settings-host-defaults": "host-defaults",
  "settings-connections": "connections",
  "settings-modal-profiles": "connections",
  "settings-github-access": "connections",
  "settings-cloudflare-tunnel": "connections",
  "settings-config-store": "connections",
  "settings-resource-plane": "connections",
  "settings-model-fallback": "model-fallback",
  "settings-quota-refresher": "quota-refresher",
  "settings-backup-transfer": "backup-transfer",
  "settings-drive-backup": "backup-transfer",
  "settings-drive-restore": "backup-transfer",
  "settings-export": "backup-transfer",
  "settings-import": "backup-transfer",
  "settings-credentials-transfer": "backup-transfer",
};

export function settingsSectionMeta(id: SettingsSectionId): SettingsSectionMeta {
  return SETTINGS_SECTIONS.find((section) => section.id === id) ?? SETTINGS_SECTIONS[0];
}

export function settingsGroupLabel(group: SettingsGroupId): string {
  return SETTINGS_GROUPS.find((g) => g.id === group)?.label ?? "";
}

export function settingsSectionHref(id: SettingsSectionId, hash?: string): string {
  const base = `${SETTINGS_PATH}?section=${encodeURIComponent(id)}`;
  if (!hash) return base;
  const cleanHash = hash.startsWith("#") ? hash.slice(1) : hash;
  return cleanHash ? `${base}#${cleanHash}` : base;
}

/** Resolve legacy `#settings-*` anchors to their owning section, or null if unrecognized. */
export function resolveSectionFromHash(hash: string | null | undefined): SettingsSectionId | null {
  if (!hash) return null;
  const clean = hash.startsWith("#") ? hash.slice(1) : hash;
  if (clean in HASH_TO_SECTION) return HASH_TO_SECTION[clean];
  for (const [prefix, sectionId] of HASH_SECTION_PREFIXES) {
    if (clean.startsWith(prefix)) return sectionId;
  }
  return null;
}

/** Resolve `?section=` with optional legacy `#settings-*` fallback, defaulting to `general`. */
export function resolveSettingsSection(
  sectionParam: string | null | undefined,
  hash?: string | null,
): SettingsSectionId {
  const match = SETTINGS_SECTIONS.find((section) => section.id === sectionParam);
  if (match) return match.id;
  return resolveSectionFromHash(hash) ?? SETTINGS_SECTIONS[0].id;
}

export interface FilteredSettingsSection {
  section: SettingsSectionMeta;
  matchingEntries: readonly SettingsEntryMeta[];
}

function matchesAllTerms(text: string, terms: readonly string[]): boolean {
  return terms.every((term) => text.includes(term));
}

/** Filter sections and their sub-entries for the Settings sidebar search input. */
export function filterSettingsSections(query: string): FilteredSettingsSection[] {
  const normalized = query.trim().toLowerCase();
  if (!normalized) {
    return SETTINGS_SECTIONS.map((section) => ({ section, matchingEntries: [] }));
  }
  const terms = normalized.split(/\s+/).filter(Boolean);
  const results: FilteredSettingsSection[] = [];
  for (const section of SETTINGS_SECTIONS) {
    const groupText = settingsGroupLabel(section.group).toLowerCase();
    const sectionText = `${section.label} ${section.description} ${groupText}`.toLowerCase();
    const matchingEntries = section.entries.filter((entry) => {
      const ownText = `${entry.label} ${entry.description} ${entry.keywords.join(" ")}`.toLowerCase();
      return terms.some((term) => ownText.includes(term)) && matchesAllTerms(`${sectionText} ${ownText}`, terms);
    });
    if (matchesAllTerms(sectionText, terms) || matchingEntries.length > 0) {
      results.push({ section, matchingEntries });
    }
  }
  return results;
}
