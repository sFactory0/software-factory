import { z } from "zod";
import raw from "./launch-options.json";

/** One Launch Option as `GET /api/launch-options` serves it (ADR 0150): structural facts only. */
export const LaunchOptionManifestEntrySchema = z.object({
  name: z.string(),
  flag: z.string(),
  aliases: z.array(z.string()),
  kind: z.enum(["switch", "value"]),
  default: z.union([z.boolean(), z.number(), z.string(), z.null()]),
  help: z.string(),
  value_type: z.enum(["flag", "integer", "string"]),
  matched: z.boolean(),
  feature: z.string().nullable(),
  feature_rank: z.number().int().nullable(),
  requires: z.array(z.string()),
  implies: z.array(z.string()),
  conflicts: z.array(z.string()),
});

export const LaunchOptionsManifestSchema = z.array(LaunchOptionManifestEntrySchema);

export type LaunchOptionManifestEntry = z.infer<typeof LaunchOptionManifestEntrySchema>;

/**
 * The manifest fixture (pinned to `GET /api/launch-options` by a Python test). The dashboard derives
 * every launch-option list from this table: feature flags, draft defaults, request fields and payload schemas.
 */
export const LAUNCH_OPTIONS = LaunchOptionsManifestSchema.parse(raw);

export const LAUNCH_OPTION_NAMES = LAUNCH_OPTIONS.map((option) => option.name);

/** Sandbox Features the Builder matches on, in the backend's match order (ADR 0121, ADR 0150). */
export const FEATURE_FLAGS = [...LAUNCH_OPTIONS]
  .filter((option) => option.matched)
  .sort((a, b) => (a.feature_rank ?? 0) - (b.feature_rank ?? 0))
  .map((option) => option.feature ?? option.name);

const optionValue = (option: LaunchOptionManifestEntry) =>
  option.kind === "switch"
    ? z.boolean().optional()
    : option.value_type === "integer"
      ? z.number().int().nullable().optional()
      : z.string().nullable().optional();

/** The launch-option half of a request payload or draft, derived from the manifest. */
export const LaunchOptionValuesSchema = z.object(
  Object.fromEntries(LAUNCH_OPTIONS.map((option) => [option.name, optionValue(option)])),
);
