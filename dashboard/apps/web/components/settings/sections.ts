export type SettingsGroupId = "workspace" | "integrations" | "data";

export type SettingsSectionId =
  | "general"
  | "prompts"
  | "orchestration"
  | "opencode"
  | "host-defaults"
  | "factory-test-user"
  | "connections"
  | "devices"
  | "providers"
  | "quota-refresher"
  | "deployment"
  | "backup-transfer";

/** Query parameters that select the sub-tab holding an entry: `provider`, `schema`, or `sandbox`. */
export type SettingsParams = Readonly<Record<string, string>>;

export interface SettingsEntryMeta {
  /** Element ID of the card or control inside the section, used for search jump targets. */
  id: string;
  /** Real element ID to reveal when the entry indexes content that has no element named by `id`. */
  targetId?: string;
  label: string;
  description: string;
  keywords: readonly string[];
  /** Sub-tab selection the entry needs, applied to the URL when the entry is opened (e.g. `provider=claude`). */
  params?: SettingsParams;
}

/** What every Factory Settings section panel receives: the URL's sub-tab parameters and a way to change one. */
export interface SettingsPanelProps {
  params?: SettingsParams;
  setParam?: (name: string, value: string) => void;
}

/** Runtime search entries (Orchestration Spec sections and fields, Host Defaults items) keyed by the section that shows them. */
export type SettingsIndexExtras = Readonly<Partial<Record<SettingsSectionId, readonly SettingsEntryMeta[]>>>;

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
    description: "Writing Model selection and catalog, Default Repository, and applying settings to running sandboxes.",
    entries: [
      {
        id: "settings-writing-model",
        label: "Writing Model",
        description: "Model and thinking effort for Scratchpad Issues and T3 Code text generation in new sandboxes.",
        keywords: ["model", "writing", "effort", "thinking", "t3", "antigravity", "codex", "claude", "opencode"],
      },
      {
        id: "settings-writing-catalog",
        label: "Writing Model catalog",
        description: "Override, add custom, hide, or reset Writing Model catalog entries.",
        keywords: ["catalog", "writing", "model", "override", "custom", "hide", "reset", "antigravity", "codex", "claude", "opencode"],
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
    description: "Shared instruction the Writing Model follows when it improves a Scratchpad Issue Draft.",
    entries: [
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
    description: "T3 runtime defaults and the advanced whole-spec Raw YAML editor.",
    entries: [
      { id: "settings-orchestration-structured", label: "T3 defaults", description: "T3 thread environment, driver order, auto-settle, favorites, and curated model defaults.", keywords: ["t3", "thread", "environment", "mode", "sandbox", "default", "worktree", "driver", "order", "auto-settle", "favorites", "models"] },
      { id: "settings-orchestration-yaml", label: "Raw YAML editor", description: "Edit, validate, compare, upload, download, and save the whole Orchestration Spec.", keywords: ["yaml", "validate", "diff", "upload", "download", "raw", "spec"] },
    ],
  },
  {
    id: "opencode",
    group: "workspace",
    label: "OpenCode",
    description: "Non-secret OpenCode MCP, formatter, web search, language server, and provider settings.",
    entries: [
      {
        id: "settings-opencode-settings",
        label: "OpenCode settings",
        description: "Structured controls for non-secret OpenCode MCP, formatter, and provider configuration.",
        keywords: ["opencode", "settings", "mcp", "formatter", "websearch", "lsp", "provider", "configuration", "non-secret"],
      },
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
      {
        id: "settings-host-sandbox-resources",
        label: "Sandbox resources",
        description: "CPU and memory limits for new Modal gVisor, Modal VM, OpenShell and Docker Cloud sandboxes.",
        keywords: ["cpu", "memory", "ram", "gib", "limit", "resources", "size", "gvisor", "vm", "openshell", "docker"],
      },
    ],
  },
  {
    id: "factory-test-user",
    group: "workspace",
    label: "Factory Test User",
    description: "One local-only sign-in identity that run-project uses on local sandboxes. Every connected Factory Project shares it, and it is never created in staging or production.",
    entries: [
      {
        id: "settings-factory-test-user-enabled",
        label: "Enabled",
        description: "Let run-project sign in as the Factory Test User on local sandboxes.",
        keywords: ["enable", "switch", "sign-in", "login", "local", "test", "user"],
      },
      {
        id: "settings-factory-test-user-email",
        label: "Email",
        description: "The address the Factory Test User signs in with. A non-.test address shows a warning.",
        keywords: ["email", "address", "login", "test", "user"],
      },
      {
        id: "settings-factory-test-user-name",
        label: "Name",
        description: "The display name of the Factory Test User.",
        keywords: ["name", "display", "test", "user"],
      },
      {
        id: "settings-factory-test-user-password",
        label: "Password",
        description: "Write-only password for the Factory Test User. A saved password is never shown again.",
        keywords: ["password", "secret", "write-only", "test", "user", "login"],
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
        id: "settings-credential-health",
        label: "Credential health",
        description: "Read-only status for each credential name, and a Refresh that checks the Resource Plane admin token once.",
        keywords: ["credential", "health", "status", "saved", "set", "unset", "refresh", "admin token", "check"],
      },
      {
        id: "settings-vercel",
        label: "Vercel hosting",
        description: "Sign in to Vercel and choose the team used for on-request Factory Project deployments.",
        keywords: ["vercel", "sign-in", "login", "team", "deploy", "hosting", "production"],
      },
      {
        id: "settings-opencode",
        label: "OpenCode, Exa, and Context7",
        description: "OpenCode Go, Exa web search, and Context7 credentials used by new sandboxes and snapshot restores.",
        keywords: ["opencode", "exa", "context7", "web", "search", "mcp", "api key"],
      },
      {
        id: "settings-exa",
        label: "Exa API key",
        description: "Native Exa web search in OpenCode.",
        keywords: ["exa", "web", "search", "api key", "mcp"],
      },
      {
        id: "settings-context7",
        label: "Context7 API key",
        description: "Context7 MCP documentation lookups in OpenCode.",
        keywords: ["context7", "documentation", "docs", "mcp", "api key"],
      },
      {
        id: "settings-docker",
        label: "Docker",
        description: "Docker Cloud Sandboxes use a browser-approved Docker account and a public Docker Hub image mirror. The session stays on the Factory Host.",
        keywords: ["docker", "cloud sandbox", "sign-in", "login", "account", "session", "browser", "approval", "docker hub", "image", "registry", "mirror"],
      },
      {
        id: "settings-factory-host",
        label: "Factory Host",
        description: "Address, SSH user, port, and write-only private key for the host this Factory uses, confirmed by fingerprint before it is activated.",
        keywords: ["factory host", "host", "ssh", "fingerprint", "address", "port", "private key", "activate", "probe"],
      },
      {
        id: "settings-modal-profiles",
        label: "Modal Profiles",
        description: "Modal workspaces and tokens sandboxes run in.",
        keywords: ["modal", "profile", "token", "workspace"],
      },
      {
        id: "settings-github-access",
        label: "GitHub Organization Connection",
        description: "One GitHub App and organization for the Repository Catalog, Issues, and runtime access.",
        keywords: ["github", "app", "organization", "org", "catalog", "connection"],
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
        id: "settings-staging-key",
        label: "Staging key",
        description: "The age secret key for staging.env, delivered only to new sandboxes launched for the software-factory repository.",
        keywords: ["staging", "staging.env", "age", "decryption", "secret", "sops", "private key"],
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
    id: "devices",
    group: "integrations",
    label: "Devices",
    description: "Computers that run T3 Code and have operator-approved Factory Host SSH and GitHub access installed by Factory.",
    entries: [
      {
        id: "settings-tailscale",
        label: "Tailscale network",
        description: "Join the Factory Host to your tailnet, scan devices, and start a scanned device's Connect.",
        keywords: ["tailscale", "tailnet", "network", "scan", "device", "connect", "oauth"],
      },
      {
        id: "settings-trusted-devices-add",
        label: "Add a device",
        description: "Connect with a T3 Pairing URL, confirm the device, and install Factory Host and GitHub access.",
        keywords: ["device", "computer", "t3", "pairing", "url", "ssh", "github", "install"],
      },
      {
        id: "settings-trusted-devices",
        label: "Trusted Devices",
        description: "Test, refresh, or remove access installed on a computer.",
        keywords: ["device", "access", "test", "refresh", "remove", "trusted"],
      },
    ],
  },
  {
    id: "providers",
    group: "integrations",
    label: "Providers",
    description: "Provider accounts and their Sign-ins, held by the Factory Host for sandboxes and the Quota Refresher. Credentials are never shown again after saving.",
    entries: [
      {
        id: "provider-tab-codex",
        label: "Codex accounts",
        description: "ChatGPT accounts and their Sign-ins for sandboxes and the Quota Refresher, plus Device Sign-ins.",
        keywords: ["codex", "chatgpt", "openai", "sign-in", "login", "device", "sandbox", "quota", "account"],
        params: { provider: "codex" },
      },
      {
        id: "provider-tab-claude",
        label: "Claude accounts",
        description: "Anthropic accounts and their Sign-ins for sandboxes and the Quota Refresher.",
        keywords: ["claude", "anthropic", "sign-in", "login", "sandbox", "quota", "account"],
        params: { provider: "claude" },
      },
      {
        id: "provider-tab-antigravity",
        label: "Antigravity accounts",
        description: "Google accounts, each with one shared Sign-in that sandboxes use together.",
        keywords: ["antigravity", "google", "gemini", "sign-in", "login", "account"],
        params: { provider: "antigravity" },
      },
      {
        id: "provider-tab-opencode",
        label: "OpenCode Sign-in",
        description: "The OpenCode Go API key, shared by sandboxes.",
        keywords: ["opencode", "api key", "sign-in", "key", "go"],
        params: { provider: "opencode" },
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
    id: "deployment",
    group: "data",
    label: "Deployment",
    description: "Upgrade the Core Deployment Stack — Deployment Backend, Deployment Dashboard and deployment workers/images — so the Deployment Dashboard and deployment jobs stay current.",
    entries: [
      {
        id: "settings-deployment-stack",
        label: "Core Deployment Stack",
        description: "Deploy one pinned commit of the Deployment Backend and Deployment Dashboard (Vercel) and update deployment workers/images.",
        keywords: ["deployment", "deployer", "deployment stack", "backend", "core deployment stack", "upgrade", "workers", "images", "vercel"],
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
        description: "Download secret-free JSON of host defaults, Writing Model, prompts, and Quota Refresher.",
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
  ["settings-orchestration-", "orchestration"],
  ["settings-host-", "host-defaults"],
  ["settings-factory-test-user", "factory-test-user"],
  ["settings-providers", "providers"],
  ["settings-quota-", "quota-refresher"],
];

const HASH_TO_SECTION: Record<string, SettingsSectionId> = {
  "settings-general": "general",
  "settings-writing-model": "general",
  "settings-writing-catalog": "general",
  "settings-subagent-model": "general",
  "settings-default-repository": "general",
  "settings-apply-results": "general",
  "settings-apply-btn": "general",
  "settings-prompts": "prompts",
  "settings-orchestration-structured": "orchestration",
  "settings-orchestration-schema-subagents": "orchestration",
  "settings-orchestration-schema-t3": "orchestration",
  "settings-orchestration-schema-models": "general",
  "settings-orchestration-schema-writing_model": "general",
  "settings-orchestration-schema-prompts": "prompts",
  "settings-orchestration-schema-opencode": "opencode",
  "settings-orchestration-yaml": "orchestration",
  "settings-orchestration-apply": "general",
  "settings-issue-improvement": "prompts",
  "settings-opencode-settings": "opencode",
  "settings-host-defaults": "host-defaults",
  "settings-connections": "connections",
  "settings-vercel": "connections",
  "settings-tailscale": "devices",
  "settings-trusted-devices": "devices",
  "settings-trusted-devices-add": "devices",
  "settings-providers": "providers",
  "settings-opencode": "connections",
  "settings-opencode-go": "connections",
  "settings-exa": "connections",
  "settings-context7": "connections",
  "settings-docker": "connections",
  "settings-modal-profiles": "connections",
  "settings-github-access": "connections",
  "settings-cloudflare-tunnel": "connections",
  "settings-config-store": "connections",
  "settings-factory-host": "connections",
  "settings-staging-key": "connections",
  "settings-resource-plane": "connections",
  "settings-credential-health": "connections",
  "settings-quota-refresher": "quota-refresher",
  "settings-deployment": "deployment",
  "settings-deployment-stack": "deployment",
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

/** Settings URL for a section, with a sub-tab's query parameters and an optional arrival anchor. */
export function settingsSectionHref(id: SettingsSectionId, hash?: string, params?: SettingsParams): string {
  const pairs: [string, string][] = [["section", id], ...Object.entries(params ?? {})];
  const query = pairs.map(([key, value]) => `${encodeURIComponent(key)}=${encodeURIComponent(value)}`).join("&");
  const base = `${SETTINGS_PATH}?${query}`;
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

/** Legacy `?schema=` values from the retired Orchestration schema tabs, and the section that now owns each. */
const LEGACY_SCHEMA_SECTIONS: Record<string, SettingsSectionId> = {
  models: "general",
  writing_model: "general",
  prompts: "prompts",
  opencode: "opencode",
  t3: "orchestration",
};

/** Legacy moved anchors and the real element each now reveals. */
const LEGACY_ANCHOR_TARGETS: Record<string, string> = {
  "settings-orchestration-schema-models": "settings-writing-catalog",
  "settings-orchestration-schema-writing_model": "settings-writing-model",
  "settings-orchestration-schema-prompts": "settings-issue-improvement",
  "settings-orchestration-schema-opencode": "settings-opencode-settings",
  "settings-orchestration-apply": "settings-apply-btn",
  "settings-orchestration-schema-t3": "settings-orchestration-structured",
};

export function resolveLegacySchemaSection(schema: string | null | undefined): SettingsSectionId | null {
  return schema ? LEGACY_SCHEMA_SECTIONS[schema] ?? null : null;
}

/** The real element ID a legacy anchor now reveals, or the cleaned anchor itself. */
export function canonicalSettingsAnchor(hash: string | null | undefined): string | null {
  if (!hash) return null;
  const clean = hash.startsWith("#") ? hash.slice(1) : hash;
  return clean ? LEGACY_ANCHOR_TARGETS[clean] ?? clean : null;
}

export interface SettingsLocation {
  sectionId: SettingsSectionId;
  targetId: string | null;
  /** Whether the URL still carries a legacy section, anchor, or obsolete `schema` parameter to rewrite. */
  rewrite: boolean;
}

/** Resolve `?section=`, legacy `?schema=`, and `#settings-*` anchors to the current section and real anchor. */
export function resolveSettingsLocation({
  section,
  schema,
  hash,
}: {
  section?: string | null;
  schema?: string | null;
  hash?: string | null;
}): SettingsLocation {
  const explicit = SETTINGS_SECTIONS.find((entry) => entry.id === section)?.id;
  const schemaSection = resolveLegacySchemaSection(schema);
  const cleanHash = hash ? (hash.startsWith("#") ? hash.slice(1) : hash) : "";
  const hashSection = resolveSectionFromHash(hash);
  const canonicalTarget = canonicalSettingsAnchor(hash);
  const movedAnchor = Boolean(cleanHash) && canonicalTarget !== cleanHash;

  let sectionId: SettingsSectionId;
  if (explicit) {
    if (schemaSection && explicit === "orchestration") sectionId = schemaSection;
    else if (hashSection && explicit === "orchestration" && hashSection !== explicit) sectionId = hashSection;
    else if (hashSection && movedAnchor && explicit !== hashSection && explicit === "orchestration") sectionId = hashSection;
    else sectionId = explicit;
  } else if (schemaSection) {
    sectionId = schemaSection;
  } else if (hashSection) {
    sectionId = hashSection;
  } else {
    sectionId = SETTINGS_SECTIONS[0].id;
  }

  const rewrite =
    (schema !== null && schema !== undefined) ||
    Boolean(hashSection && !explicit) ||
    Boolean(hashSection && explicit === "orchestration" && hashSection !== explicit) ||
    Boolean(movedAnchor && explicit && explicit === hashSection);

  return {
    sectionId,
    targetId: canonicalTarget ?? (cleanHash || null),
    rewrite,
  };
}

/** Resolve `?section=` with optional legacy `?schema=` and `#settings-*` fallback, defaulting to `general`. */
export function resolveSettingsSection(
  sectionParam: string | null | undefined,
  hash?: string | null,
  schemaParam?: string | null,
): SettingsSectionId {
  return resolveSettingsLocation({ section: sectionParam, schema: schemaParam, hash }).sectionId;
}

export interface FilteredSettingsSection {
  section: SettingsSectionMeta;
  matchingEntries: readonly SettingsEntryMeta[];
}

function matchesAllTerms(text: string, terms: readonly string[]): boolean {
  return terms.every((term) => text.includes(term));
}

/** Filter sections and their sub-entries for the Settings sidebar search input. */
export function filterSettingsSections(query: string, extras: SettingsIndexExtras = {}): FilteredSettingsSection[] {
  const normalized = query.trim().toLowerCase();
  if (!normalized) {
    return SETTINGS_SECTIONS.map((section) => ({ section, matchingEntries: [] }));
  }
  const terms = normalized.split(/\s+/).filter(Boolean);
  const results: FilteredSettingsSection[] = [];
  for (const section of SETTINGS_SECTIONS) {
    const groupText = settingsGroupLabel(section.group).toLowerCase();
    const sectionText = `${section.label} ${section.description} ${groupText}`.toLowerCase();
    const matchingEntries = settingsSectionEntries(section, extras).filter((entry) => {
      const ownText = `${entry.label} ${entry.description} ${entry.keywords.join(" ")}`.toLowerCase();
      return terms.some((term) => ownText.includes(term)) && matchesAllTerms(`${sectionText} ${ownText}`, terms);
    });
    if (matchesAllTerms(sectionText, terms) || matchingEntries.length > 0) {
      results.push({ section, matchingEntries });
    }
  }
  return results;
}

/** A section's static entries plus runtime entries whose ids the registry does not declare; the static entry wins a shared id. */
export function settingsSectionEntries(
  section: SettingsSectionMeta,
  extras: SettingsIndexExtras = {},
): readonly SettingsEntryMeta[] {
  const declared = new Set(section.entries.map((entry) => entry.id));
  const runtime = (extras[section.id] ?? []).filter((entry) => {
    if (declared.has(entry.id)) return false;
    declared.add(entry.id);
    return true;
  });
  return runtime.length === 0 ? section.entries : [...section.entries, ...runtime];
}

/** The entry a Settings target id names within its section, including runtime entries. */
export function findSettingsEntry(
  sectionId: SettingsSectionId,
  entryId: string,
  extras: SettingsIndexExtras = {},
): SettingsEntryMeta | undefined {
  return settingsSectionEntries(settingsSectionMeta(sectionId), extras).find((entry) => entry.id === entryId);
}

/** Sub-tab parameters a legacy `#settings-*` anchor implies, such as `provider=claude` for a Provider tab. */
export function settingsHashParams(targetId: string): SettingsParams | undefined {
  return SETTINGS_SECTIONS.flatMap((section) => section.entries).find((entry) => entry.id === targetId)?.params;
}

/** The current sub-tab parameters in a Settings URL: every query parameter except `section` and obsolete `schema`. */
export function settingsSubTabParams(search: URLSearchParams): SettingsParams {
  const params: Record<string, string> = {};
  search.forEach((value, key) => {
    if (key !== "section" && key !== "schema") params[key] = value;
  });
  return params;
}

/** Element id of an Orchestration Spec field, built from its schema path with the section name first. */
export function orchestrationFieldElementId(path: readonly (string | number)[]): string {
  return `settings-orchestration-field-${path.map(String).join("-")}`;
}

export interface SettingsSearchResult {
  sectionId: SettingsSectionId;
  groupLabel: string;
  sectionLabel: string;
  sectionDescription: string;
  /** The matching sub-entry, or null when only the section's own heading matched. */
  entry: SettingsEntryMeta | null;
  href: string;
}

/** Flat results for the cross-section results list, in registry order: each matching sub-entry, or the section when only its heading matched. */
export function searchSettings(query: string, extras: SettingsIndexExtras = {}): SettingsSearchResult[] {
  if (!query.trim()) return [];
  return filterSettingsSections(query, extras).flatMap(({ section, matchingEntries }): SettingsSearchResult[] => {
    const base = {
      sectionId: section.id,
      groupLabel: settingsGroupLabel(section.group),
      sectionLabel: section.label,
      sectionDescription: section.description,
    };
    if (matchingEntries.length === 0) {
      return [{ ...base, entry: null, href: settingsSectionHref(section.id) }];
    }
    return matchingEntries.map((entry) => ({
      ...base,
      entry,
      href: settingsSectionHref(section.id, entry.targetId ?? entry.id, entry.params),
    }));
  });
}
