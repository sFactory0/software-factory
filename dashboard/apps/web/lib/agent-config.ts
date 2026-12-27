import type { WritingModelOption } from "@dashboard/types";
import type { Notify } from "@/lib/dashboard/feedback";
import { extractApiError } from "@/lib/format";

export type JsonSchema = {
  type?: string;
  title?: string;
  description?: string;
  default?: unknown;
  enum?: unknown[];
  const?: unknown;
  minLength?: number;
  maxLength?: number;
  properties?: Record<string, JsonSchema>;
  additionalProperties?: JsonSchema | boolean;
  items?: JsonSchema;
  $ref?: string;
  $defs?: Record<string, JsonSchema>;
  anyOf?: JsonSchema[];
};

export interface SectionSchema {
  name: string;
  title: string;
  description: string;
  schema: JsonSchema;
}

export interface AgentConfigValidationError {
  section: string;
  path: string;
  message: string;
}

export interface AgentConfigValidationResult {
  valid: boolean;
  errors: AgentConfigValidationError[];
}

export interface AgentConfigSectionStatus {
  state: "following" | "customized" | string;
  default_changed: boolean;
}

export interface AgentConfigResponse {
  yaml: string;
  sections: Record<string, AgentConfigSectionStatus>;
  document: Record<string, Record<string, unknown>>;
  default_yaml: string;
  default_document: Record<string, Record<string, unknown>>;
  section_yaml: Record<string, string>;
  default_section_yaml: Record<string, string>;
  /**
   * Built-in Writing Model IDs the one-time catalog migration brought back (ADR 0235 decision 4).
   * Cleared by any models save, including a hide, and by Reset. Absent on older responses.
   */
  models_reappeared?: string[];
  /**
   * Hash of the Built-in Default Writing Model catalog and the stored delta. A save or validation of the Writing Model
   * catalog sends it back, and the backend refuses a stale one (409) so a built-in entry or another session's change is
   * not overwritten (ADR 0235 decision 2).
   */
  writing_base_hash?: string;
  /** Stored additions whose IDs a later Built-in Default added; each now replaces that entry as an override (ADR 0235 decision 3). */
  writing_shadowed_additions?: string[];
}

export interface AgentConfigApplyResult {
  sandbox: { id: string; name?: string; profile?: string };
  ok: boolean;
  applied: string[];
  needs_new_session: string[];
  needs_relaunch: string[];
  needs_new_sandbox: string[];
  message?: string;
}

export class AgentConfigSaveError extends Error {
  validation: AgentConfigValidationResult | null;
  status: number;

  constructor(message: string, validation: AgentConfigValidationResult | null = null, status = 0) {
    super(message);
    this.name = "AgentConfigSaveError";
    this.validation = validation;
    this.status = status;
  }
}

/** Whether a save was refused because the Writing Model catalog view was missing (428) or stale (409). */
export function isStaleWritingCatalogError(reason: unknown): boolean {
  return reason instanceof AgentConfigSaveError && (reason.status === 409 || reason.status === 428);
}

function stableSortValue(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(stableSortValue);
  if (value && typeof value === "object") {
    const sorted: Record<string, unknown> = {};
    for (const key of Object.keys(value as Record<string, unknown>).sort()) {
      sorted[key] = stableSortValue((value as Record<string, unknown>)[key]);
    }
    return sorted;
  }
  return value;
}

/** Order-insensitive equality helper for structured spec sections. */
export function canonicalEqual(left: unknown, right: unknown): boolean {
  return JSON.stringify(stableSortValue(left)) === JSON.stringify(stableSortValue(right));
}

export function resolveSchemaRef(
  schema: JsonSchema,
  definitions: Record<string, JsonSchema>,
): JsonSchema {
  if (!schema.$ref) return schema;
  const target = definitions[schema.$ref.split("/").at(-1) ?? ""];
  return target ? { ...target, ...schema } : schema;
}

/** The heading an Orchestration Spec field shows: its schema title, or its key in words. */
export function schemaFieldTitle(key: string, schema: JsonSchema): string {
  return schema.title || key.replaceAll("_", " ").replace(/^./, (value) => value.toUpperCase());
}

/** Build an initial valid-shaped placeholder value when adding an item or entry from JSON Schema. */
export function scaffoldSchemaValue(
  rawSchema: JsonSchema | boolean | undefined,
  definitions: Record<string, JsonSchema> = {},
): unknown {
  if (!rawSchema || typeof rawSchema === "boolean") return {};
  const schema = resolveSchemaRef(rawSchema, definitions);
  if (schema.default !== undefined) return JSON.parse(JSON.stringify(schema.default));
  if (schema.const !== undefined) return schema.const;
  if (schema.enum?.length) return schema.enum[0];
  if (schema.anyOf?.length) {
    if (schema.anyOf.some((branch) => branch.type === "null")) return null;
    return scaffoldSchemaValue(schema.anyOf[0], definitions);
  }
  if (schema.type === "boolean") return false;
  if (schema.type === "integer" || schema.type === "number") return 0;
  if (schema.type === "array") return [];
  if (schema.type === "string") return "";
  if (schema.type === "object" || schema.properties || schema.additionalProperties) {
    if (!schema.properties) return {};
    const out: Record<string, unknown> = {};
    for (const [key, child] of Object.entries(schema.properties)) {
      out[key] = scaffoldSchemaValue(child, definitions);
    }
    return out;
  }
  return "";
}

async function readErrorOrThrow(response: Response, fallback: string): Promise<never> {
  const cloned = response.clone();
  try {
    const payload = await cloned.json() as { detail?: unknown; valid?: boolean; errors?: AgentConfigValidationError[] };
    const candidate = payload?.detail && typeof payload.detail === "object"
      ? (payload.detail as { valid?: boolean; errors?: AgentConfigValidationError[] })
      : payload;
    if (Array.isArray(candidate?.errors) && candidate.errors.length > 0) {
      throw new AgentConfigSaveError(
        candidate.errors.map((err) => `${err.section} · ${err.path}: ${err.message}`).join("; "),
        { valid: false, errors: candidate.errors },
        response.status,
      );
    }
  } catch (err) {
    if (err instanceof AgentConfigSaveError) throw err;
  }
  const apiError = await extractApiError(response);
  throw new AgentConfigSaveError(apiError.message || fallback, null, response.status);
}

export async function fetchAgentConfig(): Promise<AgentConfigResponse> {
  const response = await fetch("/api/agent-config", { cache: "no-store" });
  if (!response.ok) return readErrorOrThrow(response, "Unable to load Orchestration Spec.");
  return response.json() as Promise<AgentConfigResponse>;
}

export async function fetchAgentConfigSchema(): Promise<{ sections: SectionSchema[] }> {
  const response = await fetch("/api/agent-config/schema", { cache: "no-store" });
  if (!response.ok) return readErrorOrThrow(response, "Unable to load Orchestration Spec schema.");
  return response.json() as Promise<{ sections: SectionSchema[] }>;
}

/**
 * Validates raw YAML with the `writing_base_hash` of the view it was edited from. Validation refuses a stale or unnamed
 * Writing Model catalog exactly as a save does (ADR 0235 decision 6), so the base must travel with the text.
 */
export async function validateAgentConfigYaml(yaml: string, baseWritingHash?: string): Promise<AgentConfigValidationResult> {
  const response = await fetch("/api/agent-config/validate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ yaml, base_writing_hash: baseWritingHash }),
  });
  if (!response.ok) return readErrorOrThrow(response, "Validation request failed.");
  return response.json() as Promise<AgentConfigValidationResult>;
}

/**
 * Saves named sections. A save that carries the whole `models.writing` catalog must pass the
 * `writing_base_hash` of the view it was edited from (the backend refuses it without one, or when stale).
 */
export async function saveAgentConfigSections(
  sections: Record<string, unknown>,
  replace = false,
  baseWritingHash?: string,
): Promise<AgentConfigResponse> {
  const response = await fetch("/api/agent-config", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ sections, replace, base_writing_hash: baseWritingHash }),
  });
  if (!response.ok) return readErrorOrThrow(response, "Unable to save Orchestration Spec section.");
  return response.json() as Promise<AgentConfigResponse>;
}

export async function saveAgentConfigYaml(yaml: string, baseWritingHash?: string): Promise<AgentConfigResponse> {
  const response = await fetch("/api/agent-config", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ yaml, base_writing_hash: baseWritingHash }),
  });
  if (!response.ok) return readErrorOrThrow(response, "The Orchestration Spec could not be saved.");
  return response.json() as Promise<AgentConfigResponse>;
}

export async function resetAgentConfigSection(name: string): Promise<AgentConfigResponse> {
  const response = await fetch(`/api/agent-config/sections/${encodeURIComponent(name)}/reset`, {
    method: "POST",
  });
  if (!response.ok) return readErrorOrThrow(response, `Could not reset ${name}.`);
  return response.json() as Promise<AgentConfigResponse>;
}

export async function keepAgentConfigSection(name: string): Promise<AgentConfigResponse> {
  const response = await fetch(`/api/agent-config/sections/${encodeURIComponent(name)}/keep`, {
    method: "POST",
  });
  if (!response.ok) return readErrorOrThrow(response, `Could not keep ${name}.`);
  return response.json() as Promise<AgentConfigResponse>;
}

export async function applyAgentConfig(): Promise<AgentConfigApplyResult[]> {
  const response = await fetch("/api/agent-config/apply", { method: "POST" });
  if (!response.ok) return readErrorOrThrow(response, "Apply to running sandboxes failed.");
  const body = await response.json() as { results: AgentConfigApplyResult[] };
  return body.results;
}

/** Resolve Thinking Effort when selecting a model: keep current if supported, else model default. */
export function nextEffortForModel(
  option: WritingModelOption | undefined,
  currentEffort: string,
): string {
  if (!option || option.thought_levels.length === 0) return "";
  const supported = option.thought_levels.map((level) => level.id);
  if (currentEffort && supported.includes(currentEffort)) return currentEffort;
  if (option.default_thought_level && supported.includes(option.default_thought_level)) {
    return option.default_thought_level;
  }
  return supported[0] ?? "";
}

/** Save Writing Model directly into the Orchestration Spec and refresh Factory Settings state. */
export async function saveWritingModelViaSpec({
  writingModel,
  writingEffort,
  options,
  reloadSettings,
  notify,
}: {
  writingModel: string;
  writingEffort?: string;
  options: WritingModelOption[];
  reloadSettings: () => Promise<void>;
  notify: Notify;
}): Promise<AgentConfigResponse> {
  const section: Record<string, string> = { selected: writingModel };
  if (writingEffort) section.effort = writingEffort;
  const saved = await saveAgentConfigSections({ writing_model: section });
  await reloadSettings();
  const option = options.find((item) => item.id === saved.document.writing_model?.selected);
  notify(
    option && !option.issues_ready
      ? `Saved. Scratchpad Issues cannot use ${option.label} yet: ${option.issues_detail}`
      : "Writing Model saved.",
    option && !option.issues_ready ? "info" : "success",
  );
  return saved;
}

/** Save the Issue Improvement Prompt into the Orchestration Spec and refresh Factory Settings state. */
export async function savePromptsViaSpec({
  issueImprovementPrompt,
  reloadSettings,
  notify,
}: {
  issueImprovementPrompt: string;
  reloadSettings: () => Promise<void>;
  notify: Notify;
}): Promise<AgentConfigResponse> {
  const saved = await saveAgentConfigSections({
    prompts: { issue_improvement_prompt: issueImprovementPrompt },
  });
  await reloadSettings();
  notify("Prompts saved.", "success");
  return saved;
}

/** One Writing Model catalog entry as the Orchestration Spec stores it (ADR 0235). */
export interface WritingCatalogEntry {
  id: string;
  [field: string]: unknown;
}

export interface GeneralAgentConfigWrite {
  writingModelChanged: boolean;
  catalogChanged: boolean;
  writingModel: string;
  writingEffort?: string;
  /** The full merged Writing Model catalog; the backend converts it to its stored delta (ADR 0235). */
  writingCatalog?: WritingCatalogEntry[];
  /** The current Builder catalog, sent unchanged while Slice B (#1025) keeps models.builder. */
  builderCatalog?: unknown[];
  /** The writing_base_hash the catalog draft was edited against. */
  writingBaseHash?: string | null;
}

export interface GeneralAgentConfigPayload {
  sections: Record<string, unknown>;
  baseWritingHash?: string;
}

/**
 * One combined PUT /api/agent-config body for General's Save. A catalog-only change omits
 * writing_model so the backend's selected-entry fallback applies (ADR 0235 decision 5).
 */
export function buildGeneralAgentConfigWrite(input: GeneralAgentConfigWrite): GeneralAgentConfigPayload {
  const sections: Record<string, unknown> = {};
  if (input.catalogChanged) {
    sections.models = {
      builder: Array.isArray(input.builderCatalog) ? input.builderCatalog : [],
      writing: input.writingCatalog ?? [],
    };
  }
  if (input.writingModelChanged) {
    const writingModel: Record<string, string> = { selected: input.writingModel };
    if (input.writingEffort) writingModel.effort = input.writingEffort;
    sections.writing_model = writingModel;
  }
  return {
    sections,
    baseWritingHash: input.catalogChanged && input.writingBaseHash ? input.writingBaseHash : undefined,
  };
}

export interface SaveGeneralAgentConfigInput extends GeneralAgentConfigWrite {
  options: WritingModelOption[];
  reloadSettings: () => Promise<void>;
  notify: Notify;
}

/** Save General's Writing Model and/or catalog in one request, then refresh Factory Settings. */
export async function saveGeneralAgentConfig(
  input: SaveGeneralAgentConfigInput,
): Promise<{ response: AgentConfigResponse; writtenSections: string[] }> {
  const { sections, baseWritingHash } = buildGeneralAgentConfigWrite(input);
  const writtenSections = Object.keys(sections);
  const response = await saveAgentConfigSections(sections, false, baseWritingHash);
  await input.reloadSettings();
  const option = input.options.find((o) => o.id === response.document.writing_model?.selected);
  input.notify(
    option && !option.issues_ready
      ? `Saved. Scratchpad Issues cannot use ${option.label} yet: ${option.issues_detail}`
      : input.catalogChanged && !input.writingModelChanged
        ? "Writing Model catalog saved."
        : "Writing Model saved.",
    option && !option.issues_ready ? "info" : "success",
  );
  return { response, writtenSections };
}

/** How a Writing Model row resolves: its Built-in Default entry, changed, hidden, or operator-only. */
export type WritingCatalogRowKind = "built_in" | "overridden" | "hidden" | "custom";

export type WritingCatalogAction = "override" | "edit" | "revert" | "hide" | "show" | "remove";

export interface WritingCatalogRow {
  id: string;
  kind: WritingCatalogRowKind;
  label: string;
  selected: boolean;
  /** The effective entry; null while a built-in entry is hidden. */
  entry: WritingCatalogEntry | null;
  /** The Built-in Default entry with this ID; null for an operator-only entry. */
  builtIn: WritingCatalogEntry | null;
  /** Actions the row offers, in display order. */
  actions: WritingCatalogAction[];
  /** The reason each offered action is unavailable. */
  disabled: Partial<Record<WritingCatalogAction, string>>;
}

const DEFAULT_SELECTION_HIDE = "The Built-in Default Writing Model cannot be hidden.";

function copyEntry<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

/** The catalog entries of a `models.writing` value, ignoring anything that is not an entry. */
export function writingCatalogEntries(value: unknown): WritingCatalogEntry[] {
  if (!Array.isArray(value)) return [];
  return value.filter(
    (item): item is WritingCatalogEntry =>
      Boolean(item) && typeof item === "object" && typeof (item as { id?: unknown }).id === "string",
  );
}

/** Orders a catalog as the Built-in Default lists it, with operator-only entries after (ADR 0235 decision 1). */
export function orderWritingCatalog(
  entries: WritingCatalogEntry[],
  builtIn: WritingCatalogEntry[],
): WritingCatalogEntry[] {
  const present = new Map(entries.map((entry) => [entry.id, entry]));
  const builtInIds = new Set(builtIn.map((entry) => entry.id));
  const ordered = builtIn.flatMap((entry) => {
    const current = present.get(entry.id);
    return current ? [current] : [];
  });
  return [...ordered, ...entries.filter((entry) => !builtInIds.has(entry.id))];
}

/**
 * Derives the one General → Writing Model catalog table from the effective catalog (`document`) and the
 * Built-in Default (`default_document`). A built-in ID missing from the effective catalog is hidden;
 * one that differs from its default is overridden; any other ID is operator-only (ADR 0235 decision 2).
 */
export function deriveWritingCatalogRows({
  entries,
  builtIn,
  selected,
  defaultSelected,
}: {
  entries: WritingCatalogEntry[];
  builtIn: WritingCatalogEntry[];
  selected: string;
  defaultSelected: string;
}): WritingCatalogRow[] {
  const present = new Map(entries.map((entry) => [entry.id, entry]));
  const builtInIds = new Set(builtIn.map((entry) => entry.id));
  const builtInRows = builtIn.map((base): WritingCatalogRow => {
    const current = present.get(base.id) ?? null;
    const isSelected = base.id === selected;
    const kind: WritingCatalogRowKind =
      current === null ? "hidden" : canonicalEqual(current, base) ? "built_in" : "overridden";
    let actions: WritingCatalogAction[] = ["override", "hide"];
    if (kind === "hidden") actions = ["show"];
    if (kind === "overridden") actions = ["edit", "revert", "hide"];
    // Hiding the selected Writing Model is allowed: the backend falls back to the Built-in Default with a notice (ADR 0235 decision 5).
    return {
      id: base.id,
      kind,
      label: String((current ?? base).label ?? base.id),
      selected: isSelected,
      entry: current,
      builtIn: base,
      actions,
      disabled: kind !== "hidden" && base.id === defaultSelected ? { hide: DEFAULT_SELECTION_HIDE } : {},
    };
  });
  const customRows = entries
    .filter((entry) => !builtInIds.has(entry.id))
    .map((entry): WritingCatalogRow => ({
      id: entry.id,
      kind: "custom",
      label: String(entry.label ?? entry.id),
      selected: entry.id === selected,
      entry,
      builtIn: null,
      actions: ["edit", "remove"],
      disabled: {},
    }));
  return [...builtInRows, ...customRows];
}

/** Puts a Built-in Default entry back: a Show after a hide, or a Revert of an override. */
export function restoreWritingEntry(
  entries: WritingCatalogEntry[],
  builtIn: WritingCatalogEntry[],
  id: string,
): WritingCatalogEntry[] {
  const base = builtIn.find((entry) => entry.id === id);
  const others = entries.filter((entry) => entry.id !== id);
  return orderWritingCatalog(base ? [...others, copyEntry(base)] : others, builtIn);
}

/** Removes an entry: a Hide for a built-in ID, or a Remove for an operator-only one. */
export function removeWritingEntry(
  entries: WritingCatalogEntry[],
  builtIn: WritingCatalogEntry[],
  id: string,
): WritingCatalogEntry[] {
  return orderWritingCatalog(entries.filter((entry) => entry.id !== id), builtIn);
}

/** Replaces the entry with the same ID, or appends it. A built-in ID stays in its place as an Override. */
export function upsertWritingEntry(
  entries: WritingCatalogEntry[],
  builtIn: WritingCatalogEntry[],
  entry: WritingCatalogEntry,
): WritingCatalogEntry[] {
  const next = entries.some((item) => item.id === entry.id)
    ? entries.map((item) => (item.id === entry.id ? copyEntry(entry) : item))
    : [...entries, copyEntry(entry)];
  return orderWritingCatalog(next, builtIn);
}

/** The first reason a Writing Model entry cannot be saved, or null. Adding also requires a new ID. */
export function writingEntryProblem(
  entry: WritingCatalogEntry,
  entries: WritingCatalogEntry[],
  builtIn: WritingCatalogEntry[],
  adding: boolean,
): string | null {
  const id = String(entry.id ?? "").trim();
  if (!id) return "Enter an ID.";
  if (adding && builtIn.some((item) => item.id === id)) {
    return `"${id}" is a built-in ID. Show it again or override it instead.`;
  }
  if (adding && entries.some((item) => item.id === id)) return `"${id}" is already in the catalog.`;
  for (const field of ["provider", "model", "label"]) {
    if (!String(entry[field] ?? "").trim()) return `Enter a ${field}.`;
  }
  return null;
}

/**
 * The `builder` half of a `models` section's YAML. The drift notice compares Builder catalogs only,
 * because Writing Model entries are per-entry deltas (ADR 0235). The backend writes the section with
 * `builder` first and `writing` after, so the Builder text ends before the top-level `writing:` key.
 */
export function builderSectionYaml(sectionYaml: string): string {
  const index = sectionYaml.search(/^  writing:$/m);
  return index < 0 ? sectionYaml : sectionYaml.slice(0, index).trimEnd();
}
