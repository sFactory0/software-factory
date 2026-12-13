import type { CommitComparison, CommitDetails, LookupFailure } from "./deploy-types";
import type { DeploymentTarget } from "./deployment-controls";

const IST_ZONE = "Asia/Kolkata";
const LIVE_LABEL = /^([0-9a-f]{4,40})(\*?)$/i;

/** Renders an instant in Indian Standard Time, whatever the viewer's browser timezone is. */
export function formatIst(raw: string | null | undefined): string {
  if (!raw) return "—";
  const instant = new Date(raw);
  if (Number.isNaN(instant.getTime())) return raw;
  const parts = Object.fromEntries(
    new Intl.DateTimeFormat("en-US", {
      timeZone: IST_ZONE,
      day: "numeric",
      month: "short",
      year: "numeric",
      hour: "numeric",
      minute: "2-digit",
      hour12: true,
    })
      .formatToParts(instant)
      .map((part) => [part.type, part.value]),
  );
  return `${parts.day} ${parts.month} ${parts.year}, ${parts.hour}:${parts.minute} ${String(parts.dayPeriod).toUpperCase()} IST`;
}

export function firstLine(message: string): string {
  return message.split("\n", 1)[0].trim();
}

function pluralCommits(count: number): string {
  return `${count} ${count === 1 ? "commit" : "commits"}`;
}

type SideStatus = "ready" | "unavailable" | "not_checked";

export interface CommitSideView {
  status: SideStatus;
  hash: string | null;
  fullHash: string | null;
  url: string | null;
  subject: string | null;
  fullMessage: string | null;
  committedAt: string | null;
  note: string | null;
  modified: boolean;
}

export type BadgeTone = "ok" | "warn" | "info";

interface CommitPanelView {
  deployed: CommitSideView;
  main: CommitSideView;
  badge: { tone: BadgeTone; text: string } | null;
  lastChecked: string;
  lastFailure: string | null;
  /** The backend has no per-Deploy-Kind record for this target, so this panel needs an upgrade. */
  needsUpgrade: boolean;
}

const FAILURE_HINTS: Record<string, string> = {
  rate_limited: "GitHub rate limit reached.",
  unreachable: "GitHub could not be reached.",
  repository_not_found: "The GitHub repository or its main branch was not found.",
  forbidden: "GitHub refused the request.",
  github_error: "GitHub returned an error.",
  commit_not_found: "The commit was not found on GitHub.",
  no_live_commit: "No live commit was reported.",
  invalid_live_commit: "The running deployment target reported an unreadable commit.",
};

function failureText(failure: LookupFailure, targetLabel?: string): string {
  const targetSpecific =
    failure.reason === "no_live_commit" && targetLabel
      ? `The running ${targetLabel} did not report a commit.`
      : failure.reason === "invalid_live_commit" && targetLabel
        ? `The running ${targetLabel} reported an unreadable commit.`
        : null;
  const text =
    targetSpecific ||
    failure.message.trim() ||
    FAILURE_HINTS[failure.reason] ||
    "GitHub lookup failed.";
  return failure.reset_at ? `${text} Try again after ${formatIst(failure.reset_at)}.` : text;
}

const emptySide = (status: SideStatus, note: string | null): CommitSideView => ({
  status, hash: null, fullHash: null, url: null, subject: null,
  fullMessage: null, committedAt: null, note, modified: false,
});

function readySide(commit: CommitDetails, modified = false): CommitSideView {
  return {
    status: "ready",
    hash: commit.sha.slice(0, 7),
    fullHash: commit.sha,
    url: commit.url,
    subject: firstLine(commit.message),
    fullMessage: commit.message.trim(),
    committedAt: formatIst(commit.committed_at),
    note: null,
    modified,
  };
}

interface CommitPanelInput {
  target: DeploymentTarget;
  targetLabel: string;
  liveCommit: string | null;
  liveReachable: boolean;
  saved: CommitComparison | null;
}

export function buildCommitPanel({
  target,
  targetLabel,
  liveCommit,
  liveReachable,
  saved,
}: CommitPanelInput): CommitPanelView {
  const neverChecked = !saved?.last_success_at;
  const live = liveCommit?.trim() || null;
  const parsedLive = live ? LIVE_LABEL.exec(live) : null;
  const liveHash = parsedLive ? parsedLive[1].slice(0, 7).toLowerCase() : live;
  const liveModified = Boolean(parsedLive?.[2]);

  const savedSide =
    saved?.targets?.[target] ??
    (target === "dashboard" && saved
      ? { deployed: saved.deployed, comparison: saved.comparison }
      : null);
  const needsUpgrade = target !== "dashboard" && Boolean(saved && !(target in saved.targets));

  let deployed: CommitSideView;
  const savedDeployed = savedSide?.deployed ?? null;
  const covered = Boolean(live && savedDeployed?.requested === live);
  if (!live) {
    deployed = emptySide("unavailable", liveReachable
      ? `The running ${targetLabel} did not report a commit.`
      : `The running ${targetLabel} could not be reached.`);
  } else if (covered && savedDeployed?.commit) {
    deployed = readySide(savedDeployed.commit, savedDeployed.dirty);
  } else if (covered && savedDeployed?.failure) {
    deployed = { ...emptySide("unavailable", failureText(savedDeployed.failure, targetLabel)), hash: liveHash, modified: liveModified };
  } else {
    deployed = {
      ...emptySide("not_checked", neverChecked ? "Never checked — click Refresh." : "Not checked for this commit — click Refresh."),
      hash: liveHash, modified: liveModified,
    };
  }

  const main = saved?.main
    ? readySide(saved.main)
    : emptySide(saved?.last_failure ? "unavailable" : "not_checked",
        saved?.last_failure ? failureText(saved.last_failure) : "Never checked — click Refresh.");

  let badge: CommitPanelView["badge"] = null;
  const comparison = savedSide?.comparison;
  if (comparison && covered && saved?.main && comparison.main_sha === saved.main.sha) {
    if (comparison.state === "up_to_date") badge = { tone: "ok", text: "Up to date" };
    else if (comparison.state === "behind") badge = { tone: "warn", text: `${pluralCommits(comparison.behind_main)} behind main` };
    else if (comparison.state === "ahead") badge = { tone: "info", text: `Ahead of main by ${pluralCommits(comparison.ahead_of_main)}` };
    else badge = { tone: "warn", text: `Diverged: ${comparison.behind_main} behind, ${comparison.ahead_of_main} ahead` };
  }

  return {
    deployed,
    main,
    badge,
    lastChecked: saved?.last_success_at
      ? `Last checked GitHub: ${formatIst(saved.last_success_at)}`
      : "Never checked — click Refresh.",
    lastFailure: saved?.last_failure
      ? `Latest attempt failed ${formatIst(saved.last_failure.at)}: ${failureText(saved.last_failure)}`
      : null,
    needsUpgrade,
  };
}
