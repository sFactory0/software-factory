import { useEffect, useRef, useState } from "react";
import type { HostConfigItem } from "@dashboard/types";
import {
  fetchAgentConfigSchema,
  resolveSchemaRef,
  schemaFieldTitle,
  type JsonSchema,
  type SectionSchema,
} from "@/lib/agent-config";
import {
  HOST_DEFAULT_HELP,
  SANDBOX_TYPE_LABELS,
  hostDefaultRows,
  hostSettingElementId,
  sandboxResourceRows,
} from "./host-defaults-model";
import {
  orchestrationFieldElementId,
  type SettingsEntryMeta,
  type SettingsIndexExtras,
  type SettingsSectionId,
} from "./sections";

/** DOM id of the results listbox the search fields point at with `aria-controls`. */
export const SETTINGS_RESULTS_ID = "settings-search-results";

/** DOM id of one result option, for `aria-activedescendant` and scrolling the highlighted result into view. */
export const settingsSearchOptionId = (index: number): string => `settings-search-option-${index}`;

/** How deep the index descends into Orchestration Spec objects; deeper fields stay reachable through their section. */
const MAX_FIELD_DEPTH = 4;

interface SchemaOwner {
  section: SettingsSectionId;
  /** Real element the section's schema fields now reveal when no form renders those field IDs. */
  targetId?: string;
}

/** The Settings section that owns each loaded Orchestration Spec schema section. */
const SCHEMA_OWNERS: Record<string, SchemaOwner> = {
  t3: { section: "orchestration" },
  models: { section: "general", targetId: "settings-writing-catalog" },  // only models.writing remains
  writing_model: { section: "general", targetId: "settings-writing-model" },
  prompts: { section: "prompts", targetId: "settings-issue-improvement" },
  opencode: { section: "opencode" },
};

/** Runtime entries for what the static registry cannot list: loaded Schema fields and Host Defaults items. */
export function settingsIndexExtras({
  hostItems,
  schemas,
}: {
  hostItems: readonly HostConfigItem[];
  schemas: readonly SectionSchema[];
}): SettingsIndexExtras {
  const extras: Partial<Record<SettingsSectionId, SettingsEntryMeta[]>> = {
    "host-defaults": hostDefaultEntries(hostItems),
  };
  for (const section of schemas) {
    const owner = SCHEMA_OWNERS[section.name];
    if (!owner) continue;
    extras[owner.section] = [
      ...(extras[owner.section] ?? []),
      ...fieldEntries(section, section.schema, [section.name], 1, owner),
    ];
  }
  return extras;
}

/** Fields are the object properties the form renders. Array items and dynamic maps have no stable name, so they are not indexed. */
function fieldEntries(
  section: SectionSchema,
  schema: JsonSchema,
  path: readonly string[],
  depth: number,
  owner: SchemaOwner,
): SettingsEntryMeta[] {
  const definitions = section.schema.$defs ?? {};
  return Object.entries(objectProperties(schema, definitions)).flatMap(([key, child]) => {
    const childPath = [...path, key];
    const resolved = resolveSchemaRef(child, definitions);
    const entry: SettingsEntryMeta = {
      id: orchestrationFieldElementId(childPath),
      ...(owner.targetId ? { targetId: owner.targetId } : {}),
      label: schemaFieldTitle(key, resolved),
      description: resolved.description ?? `${section.title} setting in the Orchestration Spec.`,
      keywords: [key, section.title],
    };
    return depth < MAX_FIELD_DEPTH
      ? [entry, ...fieldEntries(section, child, childPath, depth + 1, owner)]
      : [entry];
  });
}

/** Properties the form draws for an object: its own, or those of the single non-null branch of a nullable object. */
function objectProperties(schema: JsonSchema, definitions: Record<string, JsonSchema>): Record<string, JsonSchema> {
  const resolved = resolveSchemaRef(schema, definitions);
  if (resolved.properties) return resolved.properties;
  const branches = resolved.anyOf ?? [];
  const nonNull = branches.filter((branch) => branch.type !== "null");
  const [only] = nonNull;
  if (branches.some((branch) => branch.type === "null") && nonNull.length === 1 && only) {
    return resolveSchemaRef(only, definitions).properties ?? {};
  }
  return {};
}

function hostDefaultEntries(items: readonly HostConfigItem[]): SettingsEntryMeta[] {
  const defaults = hostDefaultRows(items).map(
    (item): SettingsEntryMeta => ({
      id: hostSettingElementId(item.key),
      label: item.label,
      description: HOST_DEFAULT_HELP[item.key]?.description ?? item.label,
      keywords: [item.key, item.type],
    }),
  );
  const resources = sandboxResourceRows(items).map((item): SettingsEntryMeta => {
    const sandboxType = item.sandbox_type ?? "";
    return {
      id: hostSettingElementId(item.key),
      label: item.label,
      description: HOST_DEFAULT_HELP[item.key]?.description ?? item.label,
      keywords: [item.key, sandboxType, SANDBOX_TYPE_LABELS[sandboxType] ?? ""],
      params: { sandbox: sandboxType },
    };
  });
  return [...defaults, ...resources];
}

/** Loads the Orchestration Spec schema on the first search, so its sections and fields match without opening that section. */
export function useOrchestrationSchemas(enabled: boolean): SectionSchema[] {
  const [schemas, setSchemas] = useState<SectionSchema[]>([]);
  const requested = useRef(false);
  useEffect(() => {
    if (!enabled || requested.current) return;
    requested.current = true;
    fetchAgentConfigSchema().then(
      (body) => setSchemas(body.sections),
      () => {
        // A failed load leaves the static index in place and allows another attempt on the next search.
        requested.current = false;
      },
    );
  }, [enabled]);
  return schemas;
}

export type SearchKeyOutcome = { type: "move"; index: number } | { type: "jump"; index: number } | { type: "clear" };

/** What a key does in the search field: arrows move the highlighted result and wrap, Enter opens it, Escape clears the query. */
export function searchKeyOutcome(key: string, index: number, count: number): SearchKeyOutcome | null {
  if (key === "Escape") return { type: "clear" };
  if (count === 0) return null;
  if (key === "ArrowDown") return { type: "move", index: (index + 1) % count };
  if (key === "ArrowUp") return { type: "move", index: (index - 1 + count) % count };
  if (key === "Enter") return { type: "jump", index };
  return null;
}

/** `/`, or Cmd/Ctrl+K, opens the search. Other modifier combinations stay with the browser. */
export function isSearchShortcut(event: Pick<KeyboardEvent, "key" | "metaKey" | "ctrlKey" | "altKey">): boolean {
  if (event.altKey) return false;
  if (event.key === "/") return !event.metaKey && !event.ctrlKey;
  return (event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k";
}

/** Whether a field takes typed text, so a shortcut must leave the key to it. */
export function isEditableElement(element: { tagName?: string; isContentEditable?: boolean } | null): boolean {
  if (!element) return false;
  if (element.isContentEditable) return true;
  return ["INPUT", "TEXTAREA", "SELECT"].includes((element.tagName ?? "").toUpperCase());
}

/** Focuses the search field for the current layout: the sidebar field at 1280px and wider, the compact field below it. */
export function focusSettingsSearch(): void {
  const wide = typeof window.matchMedia === "function" && window.matchMedia("(min-width: 1280px)").matches;
  const field = document.getElementById(wide ? "settings-search" : "settings-mobile-search");
  if (field instanceof HTMLInputElement) {
    field.focus();
    field.select();
  }
}
