import { z } from "zod";
import raw from "./launch-options.json";

export const DashboardControlSchema = z.object({
  label: z.string(),
  description: z.string(),
  order: z.number().int(),
  fresh: z.enum(["editable", "hidden"]),
  snapshot: z.enum(["editable", "readonly", "omitted"]),
  fresh_default: z.union([z.boolean(), z.number(), z.string(), z.null()]),
  fresh_scope: z.enum(["all", "repo", "standalone"]),
  retained: z.boolean(),
  applies_when: z.string().nullable(),
  min_value: z.number().int().nullable(),
  max_value: z.number().int().nullable(),
  placeholder: z.string().nullable(),
  inverted_label: z.boolean(),
  secret: z.boolean(),
  omit_when_hidden_in_fresh: z.boolean(),
  /** Sandbox Backends whose Fresh Launch dialog shows the control; an empty list means every backend. */
  backends: z.array(z.enum(["modal", "openshell", "docker"])),
  /** The Host Configuration key whose saved value the control falls back to, shown beside the default choice. */
  host_default: z.string().nullable(),
});

export type DashboardControl = z.infer<typeof DashboardControlSchema>;

/** One choice a value Launch Option accepts (for example a Docker Cloud size). */
export const LaunchChoiceSchema = z.object({ value: z.string(), label: z.string() });

export type LaunchChoice = z.infer<typeof LaunchChoiceSchema>;

/** One Launch Option as `GET /api/launch-options` serves it (ADR 0150, ADR 0166). */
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
  choices: z.array(LaunchChoiceSchema),
  dashboard: DashboardControlSchema,
});

export const LaunchOptionsManifestSchema = z.array(LaunchOptionManifestEntrySchema);

export type LaunchOptionManifestEntry = z.infer<typeof LaunchOptionManifestEntrySchema>;

/**
 * The manifest fixture (pinned to `GET /api/launch-options` by a Python test). The dashboard derives
 * every launch-option list from this table: feature flags, draft defaults, request fields and payload schemas.
 */
export const LAUNCH_OPTIONS = LaunchOptionsManifestSchema.parse(raw);

export const DASHBOARD_ORDERED_OPTIONS = [...LAUNCH_OPTIONS].sort(
  (a, b) => a.dashboard.order - b.dashboard.order,
);

export const FRESH_DIALOG_OPTIONS = DASHBOARD_ORDERED_OPTIONS.filter(
  (option) => option.dashboard.fresh === "editable",
);

export const SNAPSHOT_EDITABLE_OPTIONS = DASHBOARD_ORDERED_OPTIONS.filter(
  (option) => option.dashboard.snapshot === "editable",
);

export const SNAPSHOT_READONLY_OPTIONS = DASHBOARD_ORDERED_OPTIONS.filter(
  (option) => option.dashboard.snapshot === "readonly",
);

export const RETAINED_LAUNCH_OPTION_NAMES = DASHBOARD_ORDERED_OPTIONS.filter(
  (option) => option.dashboard.retained,
).map((option) => option.name);

export function launchOptionByName(name: string): LaunchOptionManifestEntry | undefined {
  return LAUNCH_OPTIONS.find((option) => option.name === name);
}

export type LaunchOptionValues = Record<string, boolean | number | string | null>;

export function initialFreshOptionValues(): LaunchOptionValues {
  return Object.fromEntries(
    LAUNCH_OPTIONS.map((option) => [option.name, option.dashboard.fresh_default]),
  );
}

export function isOptionApplicable(
  option: LaunchOptionManifestEntry,
  values: Record<string, unknown>,
): boolean {
  const parent = option.dashboard.applies_when;
  if (!parent) return true;
  return Boolean(values[parent]);
}

export function buildFreshOptionPayload(
  values: LaunchOptionValues,
  mode: "repo" | "standalone",
): LaunchOptionValues {
  const out: LaunchOptionValues = {};
  for (const option of LAUNCH_OPTIONS) {
    const dash = option.dashboard;
    if (dash.fresh === "hidden") {
      if (!dash.omit_when_hidden_in_fresh && option.name === "no_cloudflare") {
        out[option.name] = dash.fresh_default;
      }
      continue;
    }
    if (dash.fresh_scope !== "all" && dash.fresh_scope !== mode) {
      if (option.kind === "switch") out[option.name] = false;
      continue;
    }
    if (!isOptionApplicable(option, values)) {
      out[option.name] = null;
      continue;
    }
    const rawVal = values[option.name];
    if (option.name === "profile") {
      out[option.name] = typeof rawVal === "string" && rawVal.trim() ? rawVal : null;
    } else {
      out[option.name] = rawVal ?? dash.fresh_default;
    }
  }
  return out;
}

/**
 * The Sandbox Features an app's requirements are matched against, in the backend's match order.
 * A chosen sandbox must provide each one the app requires (ADR 0121, ADR 0150).
 */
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
