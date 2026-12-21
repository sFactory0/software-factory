import {
  SandboxContextResponseSchema,
  type InstructionCopyState,
  type SandboxContextResponse,
  type SandboxSummary,
} from "@dashboard/types";
import { extractApiError } from "@/lib/format";

/** The launcher's context files, which the viewer names in its headings (ADR 0189). */
export const WORKSTATION_JSON_PATH = "/etc/factory/workstation.json";
export const WORKSTATION_MARKDOWN_PATH = "/etc/factory/workstation.md";

export type JsonObject = Record<string, unknown>;

export interface DetailRow {
  label: string;
  value: string;
}

export interface DetailSection {
  title: string;
  rows: DetailRow[];
  notes: string[];
}

export function buildSandboxContextPath(sandboxId: string, profile?: string | null): string {
  const query = profile ? `?profile=${encodeURIComponent(profile)}` : "";
  return `/api/sandboxes/${encodeURIComponent(sandboxId)}/context${query}`;
}

/** A running Modal or Docker Cloud sandbox holds the context files and check-sf report the viewer reads (ADR 0190, ADR 0210). */
export function supportsSandboxContext(sandbox: SandboxSummary): boolean {
  const backend = sandbox.backend ?? "modal";
  return Boolean(sandbox.running) && !sandbox.booting && (backend === "modal" || backend === "docker");
}

/** Fetches what a sandbox holds now. A failed response throws the API's message, so the viewer can show it. */
export async function readSandboxContext(
  sandbox: { id: string; profile?: string | null },
  signal?: AbortSignal,
): Promise<SandboxContextResponse> {
  const res = await fetch(buildSandboxContextPath(sandbox.id, sandbox.profile), { cache: "no-store", signal });
  if (!res.ok) {
    const err = await extractApiError(res, "Failed reading the Workstation Context");
    throw new Error(err.message);
  }
  return SandboxContextResponseSchema.parse(await res.json());
}

export interface ContextLoadState {
  response: SandboxContextResponse | null;
  loading: boolean;
  error: string | null;
}

export type ContextLoadEvent =
  | { type: "started" }
  | { type: "loaded"; response: SandboxContextResponse }
  | { type: "failed"; message: string };

export const INITIAL_CONTEXT_LOAD: ContextLoadState = { response: null, loading: true, error: null };

/** A failed read keeps the last successful reading on screen, so a failed Refresh never blanks the viewer. */
export function reduceContextLoad(state: ContextLoadState, event: ContextLoadEvent): ContextLoadState {
  switch (event.type) {
    case "started":
      return { ...state, loading: true };
    case "loaded":
      return { response: event.response, loading: false, error: null };
    case "failed":
      return { ...state, loading: false, error: event.message };
  }
}

export function instructionStateView(state: InstructionCopyState): { label: string; tone: "ok" | "warn" | "muted" } {
  switch (state) {
    case "matches":
      return { label: "Matches the stored context", tone: "ok" };
    case "differs":
      return { label: "Differs from the stored context", tone: "warn" };
    case "no_block":
      return { label: "No Workstation Context block", tone: "warn" };
    case "file_missing":
      return { label: "Instruction file not installed", tone: "muted" };
    case "unknown":
      return { label: "Cannot compare with the stored context", tone: "muted" };
  }
}

function isJsonObject(value: unknown): value is JsonObject {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

export function asObject(value: unknown): JsonObject {
  return isJsonObject(value) ? value : {};
}

export function asRecords(value: unknown): JsonObject[] {
  return Array.isArray(value) ? value.filter(isJsonObject) : [];
}

function asText(value: unknown): string | null {
  return typeof value === "string" && value.trim() !== "" ? value : null;
}

function asFlag(value: unknown): boolean | null {
  return typeof value === "boolean" ? value : null;
}

function asList(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((item): item is string => typeof item === "string") : [];
}

function yesNo(value: boolean | null): string | null {
  return value === null ? null : value ? "yes" : "no";
}

function joined(parts: Array<string | null>, separator: string): string | null {
  const present = parts.filter((part): part is string => part !== null);
  return present.length > 0 ? present.join(separator) : null;
}

/** A row that names an unknown value explicitly, as the check-sf report does. */
function field(label: string, value: string | null): DetailRow {
  return { label, value: value ?? "unknown" };
}

/** A row that is omitted when the fact is absent from the stored document. */
function optional(label: string, value: string | null): DetailRow[] {
  return value === null ? [] : [{ label, value }];
}

/** A launch-time CPU or memory amount with its unit; a document without a number for it reports unknown (ADR 0189). */
function amountText(value: unknown, unit: string): string {
  return typeof value === "number" ? `${value} ${unit}` : "unknown";
}

export function workstationRows(document: JsonObject): DetailRow[] {
  const manifest = asObject(document.manifest);
  const version = typeof manifest.version === "number" ? `revision ${manifest.version}` : null;
  const digest = asText(manifest.digest);
  const access = asObject(document.access);
  const accessText = Object.keys(access)
    .sort()
    .map((name) => `${name}=${String(access[name])}`)
    .join(", ");
  const resources = asObject(document.resources);
  const cpu = asObject(resources.cpu);
  const memory = asObject(resources.memory);
  const capabilities = asList(document.capabilities).join(", ");
  const unknown = asList(document.unknown).join(", ");
  return [
    field("Kind", asText(document.label) ?? asText(document.kind)),
    field("Backend", joined([asText(document.backend), asText(document.isolation)], " / ")),
    ...optional("Parent device", asText(document.parent_device)),
    ...optional("Sandbox ID", asText(document.sandbox_id)),
    ...optional("Repository", asText(document.repository)),
    ...optional("Image Manifest", joined([version, digest ? `(${digest})` : null], " ")),
    ...optional("Size", asText(resources.size)),
    field("CPU", `request ${amountText(cpu.request, "CPU")}, limit ${amountText(cpu.limit, "CPU")}`),
    field("Memory", `request ${amountText(memory.request_mib, "MiB")}, limit ${amountText(memory.limit_mib, "MiB")}`),
    field("Burst", asText(resources.burst)),
    ...optional("Capabilities", capabilities || null),
    ...optional("Access", accessText || null),
    ...optional("Unknown here", unknown || null),
  ];
}

function credentialValue(item: JsonObject): string {
  const source = asText(item.source);
  const state = asText(item.state) ?? "unknown";
  return source && source !== "unset" ? `${state} (${source})` : state;
}

export function orientationSections(report: JsonObject): DetailSection[] {
  const sandbox = asObject(report.sandbox);
  const launch = asObject(report.launch);
  const preview = asObject(report.preview);
  const repo = asObject(report.repository);
  const python = asObject(report.python);
  const persistence = asObject(report.persistence);
  const storage = asObject(persistence.t3_storage);
  const flags = Object.entries(asObject(launch.flags)).map(([name, value]) => `${name}=${String(value)}`);
  const ports = Object.entries(asObject(launch.ports)).map(([name, value]) => `${name}=${String(value)}`);
  const modal = asText(python.modal);
  const storagePath = asText(storage.path);
  const storagePresent = asFlag(storage.present);
  const storageState = storagePresent === null ? "unknown" : storagePresent ? "present" : "absent";
  const sections: DetailSection[] = [
    {
      title: "Sandbox",
      rows: [
        field("Name", asText(sandbox.name)),
        field("Sandbox ID", asText(sandbox.sandbox_id)),
        field("App", asText(sandbox.app)),
        field("Profile / region", joined([asText(sandbox.profile), asText(sandbox.region)], " / ")),
        field("Image", asText(sandbox.image)),
        field("Runtime", asText(sandbox.runtime)),
      ],
      notes: [],
    },
    {
      title: "Launch",
      rows: [
        field("Flags", flags.join(", ") || "none recorded"),
        field("Ports", ports.join(", ") || "none recorded"),
        field("Snapshot resumed", yesNo(asFlag(launch.resumed_snapshot))),
      ],
      notes: [],
    },
    {
      title: "Preview",
      rows: [field("URL", asText(preview.url)), field("Listening", yesNo(asFlag(preview.listening)))],
      notes: [],
    },
    {
      title: "Repository",
      rows: [
        field("Checkout", asText(repo.target_dir) ?? asText(repo.main_checkout)),
        field("Working directory", asText(repo.working_directory)),
        field("Worktree", asText(repo.worktree)),
        field("Linked worktree", yesNo(asFlag(repo.linked))),
        field("Branch", asText(repo.branch)),
        field("Commit", asText(repo.commit_short)),
        field("Dirty", yesNo(asFlag(repo.dirty))),
        field("Launch record", asFlag(repo.version_recorded) ? asText(repo.version_file) : "missing"),
      ],
      notes: [],
    },
    {
      title: "Python",
      rows: [
        field("Selected", asText(python.selected)),
        field("Version", asText(python.selected_version)),
        field("Selection", asText(python.selected_source)),
        field("VIRTUAL_ENV", asText(python.virtual_env)),
        field("Worktree venv", asText(python.worktree_venv)),
        field("Sandbox venv", asText(python.sandbox_python)),
        field("Modal CLI", modal ? `${modal} (${asText(python.modal_version) ?? "version unknown"})` : "not installed"),
      ],
      notes: [],
    },
    {
      title: "Credentials (names and sources only)",
      rows: asRecords(asObject(report.credentials).items).map((item) => ({
        label: asText(item.name) ?? "unnamed",
        value: credentialValue(item),
      })),
      notes: [],
    },
    {
      title: "Persistence",
      rows: [
        field("T3 usage", asText(persistence.t3_usage)),
        field("T3 storage", storagePath ? `${storagePath} (${storageState})` : null),
        field("Snapshot resumed", yesNo(asFlag(persistence.snapshot_resumed))),
      ],
      notes: asList(persistence.boundaries),
    },
    { title: "Unknowns", rows: [], notes: asList(report.unknowns) },
  ];
  return sections.filter((section) => section.rows.length > 0 || section.notes.length > 0);
}
