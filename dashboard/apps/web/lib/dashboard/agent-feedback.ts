import { FACTORY_DEFAULT_TIMEZONE } from "@dashboard/types";
import { extractApiError } from "@/lib/format";
import { formatTimeZoneShort } from "./automation-draft";

/** Reports per page, as the control plane pages them. */
export const AGENT_FEEDBACK_PAGE_SIZE = 3;

/** The longest resolution note the control plane accepts, counted in characters after trimming. */
export const RESOLUTION_NOTE_MAX_LENGTH = 2000;

export type AgentFeedbackReportType = "problem_report" | "improvement_proposal";
export type AgentFeedbackStatus = "open" | "resolved" | "dismissed";
/** The statuses an operator sets. Every report starts `open`. */
export type AgentFeedbackTriageStatus = Exclude<AgentFeedbackStatus, "open">;

/** Where a report came from. Each field is null when the agent did not know it. */
export interface AgentFeedbackProvenance {
  implementation_summary: string | null;
  target_repository: string | null;
  branch: string | null;
  source_revision: string | null;
  uncommitted_changes: boolean | null;
  pull_request_url: string | null;
  merge_commit: string | null;
  sandbox_id: string | null;
}

export interface AgentFeedbackReport {
  id: string;
  type: AgentFeedbackReportType;
  category: string;
  title: string;
  status: AgentFeedbackStatus;
  observation: string;
  expected_behavior: string | null;
  impact: string;
  suspected_cause: string | null;
  evidence: string | null;
  recommendation: string | null;
  observed_at: string | null;
  provenance: AgentFeedbackProvenance;
  credential_id: string;
  created_at: string;
  triaged_at: string | null;
  resolution_note: string | null;
}

export interface AgentFeedbackReportsPage {
  page: number;
  page_size: number;
  total: number;
  pages: number;
  reports: AgentFeedbackReport[];
}

/** The fetch the page injects. Paths are relative and go through the dashboard's API proxy. */
export type AgentFeedbackFetch = (input: string, init?: RequestInit) => Promise<Response>;

export type ResolutionNoteCheck = { ok: true; note: string } | { ok: false; error: string };

const UNKNOWN = "Unknown";
const NOTHING = "—";
const REPORTS_PATH = "/api/agent-feedback/reports";

const TYPE_LABELS: Record<string, string> = {
  problem_report: "Problem report",
  improvement_proposal: "Improvement proposal",
};
const STATUS_LABELS: Record<string, string> = {
  open: "Open",
  resolved: "Resolved",
  dismissed: "Dismissed",
};
const CATEGORY_LABELS: Record<string, string> = {
  tooling: "Tooling",
  environment: "Environment",
  agent_context: "Agent context",
  test_performance: "Test performance",
  artifact_size: "Artifact size",
  architecture: "Architecture",
  other: "Other",
};

function labelOf(labels: Record<string, string>, key: string | null | undefined): string {
  return key && Object.hasOwn(labels, key) ? labels[key] : valueOrUnknown(key);
}

export function reportTypeLabel(type: string | null | undefined): string {
  return labelOf(TYPE_LABELS, type);
}

export function reportStatusLabel(status: string | null | undefined): string {
  return labelOf(STATUS_LABELS, status);
}

/** A category in words. Unlisted categories are shown with their underscores spaced out. */
export function reportCategoryLabel(category: string | null | undefined): string {
  if (category && Object.hasOwn(CATEGORY_LABELS, category)) return CATEGORY_LABELS[category];
  return valueOrUnknown(category?.replaceAll("_", " "));
}

/** Optional free text as written, or a dash when the agent left it out. */
export function textOrDash(value: string | null | undefined): string {
  return value && value.trim() ? value : NOTHING;
}

/** A required field or provenance value as written, or Unknown when it is missing. */
export function valueOrUnknown(value: string | null | undefined): string {
  return value && value.trim() ? value : UNKNOWN;
}

export function uncommittedChangesLabel(value: boolean | null | undefined): string {
  if (value === true) return "Yes";
  if (value === false) return "No";
  return UNKNOWN;
}

/** The pull request is a link only when its URL is https. Any other value is shown as plain text. */
export function pullRequestHref(url: string | null | undefined): string | null {
  return url && url.startsWith("https://") ? url : null;
}

/**
 * A UTC timestamp in the factory timezone: `YYYY-MM-DD HH:MM:SS` and the zone's short label.
 * Returns `missing` when the timestamp is absent or unreadable.
 */
export function formatFactoryTime(iso: string | null | undefined, missing = NOTHING): string {
  if (!iso) return missing;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return missing;
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: FACTORY_DEFAULT_TIMEZONE,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hourCycle: "h23",
  }).formatToParts(date);
  const field = (type: Intl.DateTimeFormatPartTypes) =>
    parts.find((part) => part.type === type)?.value ?? "";
  const clock = `${field("year")}-${field("month")}-${field("day")} ${field("hour")}:${field("minute")}:${field("second")}`;
  return `${clock} ${formatTimeZoneShort(FACTORY_DEFAULT_TIMEZONE, date)}`;
}

/** Pages the reports fill: `ceil(total / pageSize)`, which is 0 when there are none. */
export function pageCount(total: number, pageSize: number): number {
  return total > 0 ? Math.ceil(total / pageSize) : 0;
}

/** The first and last report a page shows, counted across all pages. Both are 0 when the page is empty. */
export function pageRange(page: number, pageSize: number, total: number): { first: number; last: number } {
  const first = (page - 1) * pageSize + 1;
  if (total <= 0 || first > total) return { first: 0, last: 0 };
  return { first, last: Math.min(page * pageSize, total) };
}

/** After a delete the operator stays on the same page. A page now past the last one moves to the last page, or page 1. */
export function pageAfterDelete(page: number, pages: number): number {
  const last = Math.max(1, pages);
  return page > last ? last : page;
}

/** The resolution note is required: trimmed, not empty, and at most 2000 characters, counted as the control plane counts them. */
export function checkResolutionNote(raw: string): ResolutionNoteCheck {
  const note = raw.trim();
  if (!note) return { ok: false, error: "Write a resolution note before saving." };
  if (resolutionNoteLength(note) > RESOLUTION_NOTE_MAX_LENGTH) {
    return {
      ok: false,
      error: `The resolution note must be ${RESOLUTION_NOTE_MAX_LENGTH} characters or fewer.`,
    };
  }
  return { ok: true, note };
}

/** The length of the trimmed note in characters, for the counter. */
export function resolutionNoteLength(raw: string): number {
  return Array.from(raw.trim()).length;
}

export function agentFeedbackReportsPath(page: number): string {
  return `${REPORTS_PATH}?page=${page}`;
}

export function agentFeedbackReportPath(reportId: string): string {
  return `${REPORTS_PATH}/${encodeURIComponent(reportId)}`;
}

export function agentFeedbackTriagePath(reportId: string): string {
  return `${agentFeedbackReportPath(reportId)}/triage`;
}

async function failureFrom(response: Response): Promise<Error> {
  return new Error((await extractApiError(response)).message);
}

/** One page of reports, newest first. */
export async function fetchAgentFeedbackPage(
  fetchImpl: AgentFeedbackFetch,
  page: number,
): Promise<AgentFeedbackReportsPage> {
  const response = await fetchImpl(agentFeedbackReportsPath(page), { cache: "no-store" });
  if (!response.ok) throw await failureFrom(response);
  return (await response.json()) as AgentFeedbackReportsPage;
}

/** Re-read the page after a delete, moving to the last page when this one is now past the end. */
export async function reloadPageAfterDelete(
  fetchImpl: AgentFeedbackFetch,
  page: number,
): Promise<AgentFeedbackReportsPage> {
  const current = await fetchAgentFeedbackPage(fetchImpl, page);
  const target = pageAfterDelete(page, current.pages);
  return target === page ? current : fetchAgentFeedbackPage(fetchImpl, target);
}

/** Resolve or dismiss a report with its note. Throws with the message to show the operator. */
export async function triageAgentFeedbackReport(
  fetchImpl: AgentFeedbackFetch,
  reportId: string,
  status: AgentFeedbackTriageStatus,
  rawNote: string,
): Promise<AgentFeedbackReport> {
  const checked = checkResolutionNote(rawNote);
  if (!checked.ok) throw new Error(checked.error);
  const response = await fetchImpl(agentFeedbackTriagePath(reportId), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ status, resolution_note: checked.note }),
  });
  if (!response.ok) throw await failureFrom(response);
  return (await response.json()) as AgentFeedbackReport;
}

/** Remove a report. Its receipts stay, so a retried submission does not bring it back. */
export async function deleteAgentFeedbackReport(
  fetchImpl: AgentFeedbackFetch,
  reportId: string,
): Promise<void> {
  const response = await fetchImpl(agentFeedbackReportPath(reportId), { method: "DELETE" });
  if (!response.ok) throw await failureFrom(response);
}
