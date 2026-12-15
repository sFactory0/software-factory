import { AUTOMATION_TIMEZONE } from "@dashboard/types";
import { isUsable } from "@/lib/sign-ins/selection";
import {
  AUTOMATION_PROVIDERS,
  type AutomationModelChoice,
  type AutomationProvider,
  type AutomationSelection,
  type AutomationSignIn,
  type AutomationTask,
} from "./automation-types";

const emptyTask = (timezone = AUTOMATION_TIMEZONE): Partial<AutomationTask> => ({
  name: "",
  repo: "",
  branch: "",
  skill: "",
  prompt: "",
  files: {},
  dockerfile: "",
  required_tools: [],
  required_checks: [],
  schedule_time: "09:00",
  timezone,
  grace_minutes: 30,
  deadline_minutes: 90,
  models: [],
  issue_labels: [],
  enabled: false,
});

export function automationDraft(task?: AutomationTask, timezone = AUTOMATION_TIMEZONE): Partial<AutomationTask> {
  return task ? structuredClone(task) : emptyTask(timezone);
}

export function defaultOptionForChoice(choice?: AutomationModelChoice): Record<string, unknown> {
  return choice?.default_option ? { [choice.option_key]: choice.default_option } : {};
}

/** A Provider's first choice is Automatic (`sign_in_id: null`): the run leases whichever Sign-in is eligible when it starts. */
export function switchAutomationProvider(
  provider: AutomationProvider,
  modelChoices: AutomationModelChoice[],
): Partial<AutomationSelection> {
  const model = modelChoices.find((m) => m.provider === provider);
  return {
    provider,
    model: model?.model ?? "",
    sign_in_id: null,
    options: defaultOptionForChoice(model),
  };
}

export function switchAutomationModel(
  provider: AutomationProvider,
  modelId: string,
  modelChoices: AutomationModelChoice[],
): Partial<AutomationSelection> {
  const choice = modelChoices.find((m) => m.provider === provider && m.model === modelId);
  return { model: modelId, options: defaultOptionForChoice(choice) };
}

export function setAutomationReasoningOption(
  selection: AutomationSelection,
  choice: AutomationModelChoice | undefined,
  value: string,
): Record<string, unknown> {
  if (!choice) return {};
  return value ? { [choice.option_key]: value } : {};
}

/** Prefers a Provider with a usable Sign-in, then any Provider with a configured Sign-in; a model choice must exist. */
export function addAutomationModel(
  current: AutomationSelection[],
  modelChoices: AutomationModelChoice[],
  signIns: AutomationSignIn[],
): AutomationSelection[] {
  const offered = AUTOMATION_PROVIDERS.filter((p) => modelChoices.some((m) => m.provider === p) && signIns.some((s) => s.provider === p));
  const chosenProvider = offered.find((p) => signIns.some((s) => s.provider === p && isUsable(s))) ?? offered[0];
  if (!chosenProvider) return current;
  const patch = switchAutomationProvider(chosenProvider, modelChoices);
  if (!patch.model) return current;
  return [...current, {
    provider: chosenProvider,
    sign_in_id: null,
    model: patch.model,
    options: patch.options ?? {},
  }];
}

/**
 * One model choice has a usable Sign-in: any Sign-in of its Provider for Automatic, or the named one. A Sign-in that
 * is merely busy now still counts; the run waits for it.
 */
export function selectionUsable(selection: Pick<AutomationSelection, "provider" | "sign_in_id">, signIns: AutomationSignIn[]): boolean {
  const pinned = selection.sign_in_id ?? null;
  return signIns.some((s) => s.provider === selection.provider && isUsable(s) && (pinned === null || s.id === pinned));
}

/** A task can be enabled when its readiness passes and every model choice has a usable Sign-in. */
export function isTaskEnableable(task: AutomationTask | null, signIns: AutomationSignIn[]): boolean {
  if (!task || !task.readiness?.ready || !task.prompt.trim() || !task.models.length) return false;
  return task.models.every((m) => selectionUsable(m, signIns));
}

export function formatTimeZoneShort(timeZone: string, date = new Date()): string {
  try {
    const part = new Intl.DateTimeFormat("en-IN", {
      timeZone,
      timeZoneName: "short",
    })
      .formatToParts(date)
      .find((item) => item.type === "timeZoneName")?.value;
    return part || timeZone;
  } catch {
    return timeZone;
  }
}

export function formatNextExecution(
  task: AutomationTask | null,
  nextRuns: Record<string, string | null>,
  fallbackTimezone = AUTOMATION_TIMEZONE,
): string {
  if (!task) return "—";
  if (!task.enabled) return "Paused";
  const timeZone = task.timezone || fallbackTimezone;
  const nextIso = nextRuns[task.id];
  if (!nextIso) return `${task.schedule_time} ${formatTimeZoneShort(timeZone)} (daily)`;
  const parsed = new Date(nextIso);
  if (Number.isNaN(parsed.getTime())) return nextIso;
  try {
    const formatted = new Intl.DateTimeFormat("en-IN", {
      timeZone,
      dateStyle: "medium",
      timeStyle: "short",
    }).format(parsed);
    return `${formatted} ${formatTimeZoneShort(timeZone, parsed)}`;
  } catch {
    return nextIso;
  }
}

export function parseTaskDraftPayload(
  draft: Partial<AutomationTask>,
  filesText: string,
  toolsText: string,
  labelsText: string,
  checksText?: string,
  defaultTimezone = AUTOMATION_TIMEZONE,
): Partial<AutomationTask> {
  const files = JSON.parse(filesText) as unknown;
  const tools = JSON.parse(toolsText) as unknown;
  if (!files || Array.isArray(files) || typeof files !== "object" || !Array.isArray(tools)) {
    throw new Error("Files must be an object and required tools must be a list.");
  }
  let requiredChecks = draft.required_checks ?? [];
  if (checksText !== undefined) {
    const checks = JSON.parse(checksText) as unknown;
    if (
      !Array.isArray(checks) ||
      checks.some(
        (argv) =>
          !Array.isArray(argv) ||
          !argv.length ||
          argv.some((part) => typeof part !== "string" || !part.trim()),
      )
    ) {
      throw new Error("Required checks must be a list of nonempty argv string lists.");
    }
    requiredChecks = checks as string[][];
  }
  return {
    ...draft,
    files: files as Record<string, string>,
    required_tools: tools as AutomationTask["required_tools"],
    required_checks: requiredChecks,
    issue_labels: labelsText.split(",").map((x) => x.trim()).filter(Boolean),
    timezone: draft.timezone || defaultTimezone,
    enabled: false,
  };
}
