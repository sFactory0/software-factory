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

  constructor(message: string, validation: AgentConfigValidationResult | null = null) {
    super(message);
    this.name = "AgentConfigSaveError";
    this.validation = validation;
  }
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
      );
    }
  } catch (err) {
    if (err instanceof AgentConfigSaveError) throw err;
  }
  const apiError = await extractApiError(response);
  throw new AgentConfigSaveError(apiError.message || fallback);
}

export async function fetchAgentConfig(): Promise<AgentConfigResponse> {
  const response = await fetch("/api/agent-config", { cache: "no-store" });
  if (!response.ok) return readErrorOrThrow(response, "Unable to load Orchestration Spec.");
  return response.json() as Promise<AgentConfigResponse>;
}

/** Orchestration Spec sections retired with Model Fallback (ADR 0239), hidden from every Settings surface until the backend stops serving them. */
const RETIRED_SPEC_SECTIONS = new Set(["fallback"]);

export async function fetchAgentConfigSchema(): Promise<{ sections: SectionSchema[] }> {
  const response = await fetch("/api/agent-config/schema", { cache: "no-store" });
  if (!response.ok) return readErrorOrThrow(response, "Unable to load Orchestration Spec schema.");
  const body = (await response.json()) as { sections: SectionSchema[] };
  return { ...body, sections: body.sections.filter((section) => !RETIRED_SPEC_SECTIONS.has(section.name)) };
}

export async function validateAgentConfigYaml(yaml: string): Promise<AgentConfigValidationResult> {
  const response = await fetch("/api/agent-config/validate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ yaml }),
  });
  if (!response.ok) return readErrorOrThrow(response, "Validation request failed.");
  return response.json() as Promise<AgentConfigValidationResult>;
}

export async function saveAgentConfigSections(
  sections: Record<string, unknown>,
  replace = false,
): Promise<AgentConfigResponse> {
  const response = await fetch("/api/agent-config", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ sections, replace }),
  });
  if (!response.ok) return readErrorOrThrow(response, "Unable to save Orchestration Spec section.");
  return response.json() as Promise<AgentConfigResponse>;
}

export async function saveAgentConfigYaml(yaml: string): Promise<AgentConfigResponse> {
  const response = await fetch("/api/agent-config", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ yaml }),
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

/**
 * Save the Issue Improvement Prompt into the Orchestration Spec and refresh Factory Settings state. The backend's
 * Prompts model still requires the retired Work on Issues Template (ADR 0239), so the value the spec already holds
 * goes back unchanged; this save never edits it.
 */
export async function savePromptsViaSpec({
  retiredWorkOnIssuesTemplate,
  issueImprovementPrompt,
  reloadSettings,
  notify,
}: {
  retiredWorkOnIssuesTemplate: string;
  issueImprovementPrompt: string;
  reloadSettings: () => Promise<void>;
  notify: Notify;
}): Promise<AgentConfigResponse> {
  const saved = await saveAgentConfigSections({
    prompts: {
      work_on_issues_template: retiredWorkOnIssuesTemplate,
      issue_improvement_prompt: issueImprovementPrompt,
    },
  });
  await reloadSettings();
  notify("Prompts saved.", "success");
  return saved;
}
