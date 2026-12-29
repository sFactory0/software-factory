import type { ModalProfilesState } from "../connections";
import type { HostConfigState } from "../host-config";
import type { ToolsReportState } from "../tools-report";
import { connectionRules } from "./connections";
import { hostDefaultRules } from "./host-defaults";
import { toolRules } from "./tools";

/** A Factory Dashboard feature that a missing item blocks or degrades. */
export interface ChecklistFeature {
  id: string;
  label: string;
}

/** What the rules read. Each slice that adds a module with checklist-relevant state adds it here. */
export interface ChecklistFacts {
  hostConfig: HostConfigState;
  modalProfiles: Pick<ModalProfilesState, "profiles" | "defaultName" | "status">;
  toolsReport: ToolsReportState;
  /** The GitHub Organization Connection module; absent in tests that only exercise host defaults. */
  githubConnection?: {
    status: "idle" | "ready" | "unavailable";
    view: { connection: { state: string } } | null;
  };
}

/**
 * One Setup Checklist item as data (ADR 0130, decision 13). A later slice registers its own item by
 * adding a rule in its own file and spreading it into `SETUP_CHECKLIST_RULES` here; nothing else
 * changes. A rule says only whether its value is missing: while a module has not loaded, its rules
 * report nothing rather than a false "missing".
 */
export interface ChecklistRule {
  id: string;
  title: string;
  /** The features that do not work, or work worse, while this is missing. */
  blocks: readonly ChecklistFeature[];
  /** What to do about it, naming where; shown beside the item and wherever a blocked feature explains itself. A function builds it from the facts (the tool report carries its own detail). */
  message: string | ((facts: ChecklistFacts) => string);
  action: { label: string; href: string };
  missing(facts: ChecklistFacts): boolean;
}

export type ChecklistEntry = Omit<ChecklistRule, "missing" | "message"> & { message: string };

/**
 * Every Setup Checklist item, in display order. A slice that adds a Connection or setting adds its
 * rules in its own file and spreads them here.
 */
export const SETUP_CHECKLIST_RULES: readonly ChecklistRule[] = [...hostDefaultRules, ...connectionRules, ...toolRules];

/** The items that are still missing, in rule order. */
export function evaluateChecklist(
  facts: ChecklistFacts,
  rules: readonly ChecklistRule[] = SETUP_CHECKLIST_RULES,
): ChecklistEntry[] {
  return rules
    .filter((rule) => rule.missing(facts))
    .map(({ id, title, blocks, message, action }) => ({
      id,
      title,
      blocks,
      message: typeof message === "function" ? message(facts) : message,
      action,
    }));
}

/** The checklist entries that block a feature, in rule order, each carrying where to fix it. */
export function blockedEntries(entries: readonly ChecklistEntry[], featureId: string): ChecklistEntry[] {
  return entries.filter((entry) => entry.blocks.some((feature) => feature.id === featureId));
}

/**
 * Why a feature is limited right now, as an actionable message, or null when nothing blocks it.
 * A disabled control or warning uses this instead of writing its own text.
 */
export function blockedReason(entries: readonly ChecklistEntry[], featureId: string): string | null {
  const blockers = blockedEntries(entries, featureId);
  return blockers.length ? blockers.map((entry) => entry.message).join(" ") : null;
}
