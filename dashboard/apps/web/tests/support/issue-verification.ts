import { vi } from "vitest";
import type {
  AutomationModelChoice,
  AutomationSelection,
  AutomationSignIn,
} from "@/lib/dashboard/automations";
import type {
  IssueDetail,
  VerificationQuestion,
  VerificationRound,
  VerificationSession,
} from "@/lib/dashboard/issue-workspace";

export const issue: IssueDetail = {
  repo: "org/repo",
  number: 4,
  title: "Verify this Issue",
  body: "## Details\n\nFull Markdown body",
  state: "open",
  labels: ["bug"],
  url: "https://github.com/org/repo/issues/4",
  updated_at: "2026-12-06T12:00:00Z",
  fingerprint: "fingerprint-1234567890",
  blocked_by: [],
  blocking: [],
  dependencies_known: true,
  dependency_error: null,
  fetched_at: "2026-12-07T01:02:03Z",
};

export const model: AutomationModelChoice = {
  provider: "codex",
  model: "gpt-verification",
  label: "Codex · Verification",
  option_key: "reasoningEffort",
  options: ["low", "high"],
  default_option: "high",
};

export const signIn: AutomationSignIn = {
  id: "sign-in-1",
  account_id: "account-1",
  provider: "codex",
  name: "Codex Account",
  state: "ready",
  eligible: true,
  reason: "eligible",
  account_name: "Codex Account",
  account_reason: "eligible",
};

export const selection: AutomationSelection = {
  provider: "codex",
  sign_in_id: "sign-in-1",
  model: "gpt-verification",
  options: { reasoningEffort: "high" },
};

export const automations = {
  models: [model],
  signIns: [signIn],
};

export const session = (
  patch: Partial<VerificationSession> = {},
): VerificationSession => ({
  id: "session-1",
  repo: "org/repo",
  number: 4,
  state: "verifying",
  issue_version: {
    title: "Verify this Issue",
    body: "Full Markdown body",
    labels: ["bug"],
    fingerprint: "fingerprint-1234567890",
    updated_at: "2026-12-06T12:00:00Z",
  },
  baseline: {
    ref: "refs/heads/main",
    commit: "abcdef1234567890abcdef1234567890abcdef12",
    verified_at: "2026-12-07T02:03:04Z",
  },
  model: selection,
  findings: null,
  questions: [],
  rounds: [],
  operator_questions: [],
  image_digest: null,
  error: null,
  failure_stage: null,
  created_at: "2026-12-07T01:00:00Z",
  updated_at: "2026-12-07T01:00:00Z",
  claimed_at: "2026-12-07T01:00:01Z",
  verified_at: null,
  finished_at: null,
  deadline_at: "2026-12-07T02:30:00Z",
  ...patch,
});

export const findings = {
  recommendation: "valid" as const,
  summary: "The endpoint still exists and the Issue remains valid.",
  evidence: [
    {
      file: "src/app.py",
      lines: "10-20",
      code: "def app(): ...",
      note: "The endpoint is still registered.",
    },
  ],
  proposed_title: null,
  proposed_body: null,
  close_comment: null,
  questions: [],
};

export const question = (
  patch: Partial<VerificationQuestion> = {},
): VerificationQuestion => ({
  id: "r1-1",
  round: 1,
  text: "Should the old endpoint be removed?",
  recommended_answer: "Yes, remove it in the update",
  state: "pending",
  answer: null,
  ...patch,
});

export const round = (patch: Partial<VerificationRound> = {}): VerificationRound => ({
  index: 1,
  state: "awaiting",
  questions: [question()],
  findings: { ...findings, questions: [] },
  created_at: "2026-12-07T02:00:00Z",
  submitted_at: null,
  ...patch,
});

export const response = (data: unknown, status = 200) =>
  Response.json(data, { status });

export function timerHarness() {
  const polls: Array<() => void> = [];
  const interval = vi.fn((fn: () => void) => {
    polls.push(fn);
    return polls.length as unknown as ReturnType<typeof setInterval>;
  });
  const clearInterval = vi.fn();
  return { polls, interval, clearInterval };
}
