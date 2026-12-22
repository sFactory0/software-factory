import { z } from "zod";
import { ModelChoiceSchema } from "./apps";

/** The longest Issue Improvement Prompt the Factory Backend accepts (ADR 0128). */
export const ISSUE_IMPROVEMENT_PROMPT_MAX_LENGTH = 8000;

/** A selectable Writing Model, with whether Scratchpad Issues can run it right now. */
export const WritingModelOptionSchema = ModelChoiceSchema.extend({
  id: z.string(),
  issues_ready: z.boolean().optional().default(true),
  issues_detail: z.string().optional().default(""),
});
export type WritingModelOption = z.infer<typeof WritingModelOptionSchema>;

/** Set when the saved Writing Model left the catalog and the Built-in Default selection is in use (ADR 0235). */
export const WritingModelFallbackSchema = z.object({
  removed: z.string(),
  to: z.string(),
  reason: z.string(),
});
export type WritingModelFallback = z.infer<typeof WritingModelFallbackSchema>;

/** Factory Settings: shared by all operators; there is no per-user actor (single Basic Auth login). */
export const FactorySettingsViewSchema = z.object({
  writing_model: z.string(),
  writing_model_fallback: WritingModelFallbackSchema.nullable().optional(),
  writing_effort: z.string().nullable().optional(),
  default_repository: z.string().nullable().optional(),
  org: z.string().nullable().optional(),
  /** The saved Work on Issues Template, or the built-in default (ADR 0123). */
  work_on_issues_template: z.string().optional().default(""),
  /** The built-in default, for Reset to default. */
  work_on_issues_default: z.string().optional().default(""),
  /** The saved Issue Improvement Prompt, or the built-in default (ADR 0128). */
  issue_improvement_prompt: z.string().optional().default(""),
  /** The built-in Issue Improvement Prompt, for Reset to default. */
  issue_improvement_default: z.string().optional().default(""),
  updated_at: z.string().nullable().optional(),
  options: z.array(WritingModelOptionSchema).optional().default([]),
});
export type FactorySettingsView = z.infer<typeof FactorySettingsViewSchema>;

export const ApplyWritingModelStatusSchema = z.enum([
  "applied",
  "unchanged",
  "skipped",
  "no_t3",
  "unreachable",
]);
export type ApplyWritingModelStatus = z.infer<typeof ApplyWritingModelStatusSchema>;

export const ApplyWritingModelResultSchema = z.object({
  sandbox_id: z.string(),
  name: z.string(),
  profile: z.string().nullable().optional(),
  status: ApplyWritingModelStatusSchema,
  message: z.string().optional().default(""),
});
export type ApplyWritingModelResult = z.infer<typeof ApplyWritingModelResultSchema>;

export const ApplyWritingModelResponseSchema = z.object({
  results: z.array(ApplyWritingModelResultSchema),
});
export type ApplyWritingModelResponse = z.infer<typeof ApplyWritingModelResponseSchema>;

/** The Default Repository as it is typed into the Launch Sandbox form: bare name inside the org. */
export function launchRepositoryName(defaultRepository: string | null | undefined, org?: string | null): string {
  const full = (defaultRepository ?? "").trim();
  if (!full) return "";
  const [owner, name] = full.split("/");
  return name && org && owner.toLowerCase() === org.toLowerCase() ? name : full;
}
