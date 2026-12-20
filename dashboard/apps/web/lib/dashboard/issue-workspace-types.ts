import type { Observable } from "./store";
import type { AutomationSelection } from "./automations";

/** One GitHub Issue relationship shown as context on the issue page. */
export interface IssueDependency {
  repo: string;
  number: number;
  title: string;
  url: string;
  state: string;
}

/** A direct Issue read, independent of Inbox eligibility or the retained graph. */
export interface IssueDetail {
  repo: string;
  number: number;
  title: string;
  body: string;
  state: string;
  labels: string[];
  url: string;
  updated_at: string;
  fingerprint: string;
  blocked_by: IssueDependency[];
  blocking: IssueDependency[];
  dependencies_known: boolean;
  dependency_error: string | null;
  fetched_at: string;
}

export type VerificationState =
  | "queued"
  | "preparing"
  | "verifying"
  | "awaiting_answers"
  | "ready"
  | "implementing"
  | "checking"
  | "publishing"
  | "completed"
  | "partial"
  | "needs_decision"
  | "quota_blocked"
  | "failed"
  | "cancelled";

export interface VerificationIssueVersion {
  title: string;
  body: string;
  labels: string[];
  fingerprint: string;
  updated_at: string;
}

export interface VerificationBaseline {
  ref: string;
  commit: string;
  verified_at: string;
}

export interface VerificationEvidence {
  file: string;
  lines?: string | null;
  code?: string | null;
  note?: string | null;
}

export interface VerificationAnswer {
  mode: "yes" | "custom";
  text: string;
}

export interface VerificationQuestion {
  id: string;
  round: number;
  text: string;
  recommended_answer: string;
  state: "pending" | "answered";
  answer?: VerificationAnswer | null;
}

export interface VerificationFindings {
  recommendation: "valid" | "close" | "update";
  summary: string;
  evidence: VerificationEvidence[];
  proposed_title?: string | null;
  proposed_body?: string | null;
  close_comment?: string | null;
  questions: VerificationQuestion[];
}

export interface VerificationRound {
  index: number;
  state: "pending" | "awaiting" | "submitted";
  questions: VerificationQuestion[];
  findings: VerificationFindings | null;
  created_at: string;
  submitted_at: string | null;
}

export interface OperatorQuestion {
  id: string;
  text: string;
  state: "queued" | "answered";
  reply?: string | null;
  asked_at: string;
  answered_at?: string | null;
}

export type ActionName = "close" | "update";

export type ActionReceiptState =
  | "intent"
  | "comment_posted"
  | "closed"
  | "update_applied"
  | "failed"
  | "needs_verification";

/** The exact reviewed payloads the backend will apply on explicit confirmation. */
export interface ReviewedActions {
  close_comment: string | null;
  update_title: string | null;
  update_body: string | null;
  stale: boolean;
  stale_reason: string | null;
}

/** Durable idempotency receipt for one reviewed action and version. */
export interface ActionReceipt {
  id: string;
  session_id: string;
  action: ActionName;
  reviewed_version: string;
  state: ActionReceiptState;
  payload: Record<string, string>;
  marker: string | null;
  detail: string | null;
  created_at: string;
  updated_at: string;
}

export interface ReviewedActionOutcome {
  action: ActionName;
  receipt: ActionReceipt;
  applied: boolean;
  partial: boolean;
  message: string;
}

export interface ReviewedActionInput {
  action: ActionName;
  expectedVersion: string;
  comment?: string;
  title?: string;
  body?: string;
}

export interface UpdatePreview {
  field: "title" | "body";
  before: string;
  after: string;
  changed: boolean;
}

export interface VerificationSession {
  id: string;
  repo: string;
  number: number;
  state: VerificationState;
  issue_version: VerificationIssueVersion;
  baseline: VerificationBaseline | null;
  model: AutomationSelection;
  findings: VerificationFindings | null;
  /** The linked implementation run, once the operator explicitly authorizes it. */
  run_id?: string | null;
  /** The current round's questions, kept in sync by the backend. */
  questions: VerificationQuestion[];
  rounds: VerificationRound[];
  operator_questions: OperatorQuestion[];
  stale?: boolean;
  stale_reason?: string | null;
  reviewed_actions?: ReviewedActions | null;
  action_receipts?: ActionReceipt[];
  image_digest?: string | null;
  error: string | null;
  failure_stage: "preparation" | "execution" | null;
  thread_id?: string | null;
  container_id?: string | null;
  workspace_path?: string | null;
  project_id?: string | null;
  continue_pending?: boolean;
  pending_round?: number | null;
  pending_question_id?: string | null;
  remaining_seconds?: number | null;
  execution_location?: "host" | "sandbox";
  sandbox_id?: string | null;
  sandbox_name?: string | null;
  sandbox_profile?: string | null;
  checkout_survived?: boolean | null;
  conversation_survived?: boolean | null;
  artifact_path?: string | null;
  artifact_head?: string | null;
  abandoned_at?: string | null;
  restart_pending?: boolean;
  restarted_at?: string | null;
  previous_session_id?: string | null;
  history_lost?: boolean;
  created_at: string;
  updated_at: string;
  claimed_at: string | null;
  verified_at: string | null;
  finished_at: string | null;
  deadline_at: string | null;
}

export interface ImplementationPendingInput {
  id: string;
  question_id?: string;
  question: string;
  state?: string;
  required?: boolean;
  header?: string;
  options?: Array<{ label: string; description?: string }>;
}

export interface ImplementationSubtask {
  id: string;
  title: string;
  status: string;
  phase?: string | null;
  role?: string;
  model?: string;
  provider?: string;
  thread_id?: string;
  duration?: string;
  depends_on?: string[];
  summary?: string;
}

export interface ImplementationEvent {
  at: string;
  kind: string;
  actor: string;
  text: string;
}

export interface ImplementationOrchestration {
  orchestrator?: {
    thread_id?: string;
    status?: string;
    model?: string;
    provider?: string;
    title?: string;
  };
  plan?: { subtasks?: Array<Record<string, unknown>> } | null;
  subtasks?: ImplementationSubtask[];
  events?: ImplementationEvent[];
  captured_at?: string;
  live?: boolean;
}

export interface ImplementationRun {
  id: string;
  status: string;
  started_at?: string | null;
  finished_at?: string | null;
  deadline_at?: string | null;
  error?: string | null;
  summary?: string | null;
  pr_url?: string | null;
  publication_id?: string | null;
  verification?: Array<{ command?: string[]; exit_code?: number; source?: string }>;
  comment_url?: string | null;
  comment_state?: string | null;
  failed_stage?: string | null;
  pending_inputs?: ImplementationPendingInput[];
  input_answers?: Array<Record<string, unknown>>;
  awaiting_input_since?: string | null;
  remaining_seconds?: number | null;
  continue_pending?: boolean;
  logs?: string[];
  orchestration?: ImplementationOrchestration | null;
  orchestrator?: AutomationSelection | null;
  subagent?: AutomationSelection | null;
  issue_authorized?: boolean;
  source_session_id?: string | null;
  attempts?: Array<Record<string, unknown>>;
  base_commit?: string | null;
  branch?: string | null;
  thread_id?: string | null;
  resume_of?: string | null;
  restart_of?: string | null;
  execution_location?: "host" | "sandbox";
  sandbox_id?: string | null;
  sandbox_name?: string | null;
  sandbox_profile?: string | null;
  checkout_survived?: boolean | null;
  conversation_survived?: boolean | null;
  artifact_path?: string | null;
  artifact_head?: string | null;
  abandoned_at?: string | null;
}

export interface PublicationReceipt {
  state?: string;
  branch?: string | null;
  commit_sha?: string | null;
  pr_url?: string | null;
  detail?: string | null;
  comment_state?: string | null;
  comment_id?: number | null;
  comment_url?: string | null;
}

export interface SessionProgress {
  session: VerificationSession;
  run: ImplementationRun | null;
  publication: PublicationReceipt | null;
}

export interface AnswerDraft {
  mode: "yes" | "custom";
  custom: string;
}

export interface AnswerInput {
  question_id: string;
  mode: "yes" | "custom";
  custom_answer?: string;
}

export interface IssueWorkspaceState {
  repo: string;
  number: number | null;
  issue: IssueDetail | null;
  loading: boolean;
  error: string;
  session: VerificationSession | null;
  sessionLoading: boolean;
  sessionStarting: boolean;
  sessionRestarting: boolean;
  sessionAnswering: boolean;
  sessionAsking: boolean;
  sessionError: string;
  progress: SessionProgress | null;
  progressError: string;
  implementing: boolean;
  implementationError: string;
  implementationAnswering: boolean;
  resumingPublication: boolean;
  resumingRun: boolean;
  restartingRun: boolean;
  actionBusy: ActionName | null;
  actionError: string;
  lastAction: ReviewedActionOutcome | null;
}

export interface IssueWorkspaceDeps {
  request?: typeof fetch;
  interval?: (fn: () => void, ms: number) => ReturnType<typeof setInterval>;
  clearInterval?: (handle: ReturnType<typeof setInterval>) => void;
}

export interface IssueWorkspace extends Observable<IssueWorkspaceState> {
  /** Read the Issue for the current route; a successful read for the same route is reused. */
  load(repo: string, number: number): Promise<void>;
  /** Re-read only the Issue, keeping the previous read visible while the request is in flight. */
  refresh(): Promise<void>;
  /** Load the latest verification session for the route, or null. */
  loadSession(repo: string, number: number): Promise<void>;
  /** Start a session, or return the blocking one. A terminal session is history. */
  startVerification(
    repo: string,
    number: number,
    selection: AutomationSelection,
  ): Promise<void>;
  /** Explicitly restart verification; preserves identity/history when host artifacts can rebuild. */
  restartVerification(sessionId: string): Promise<void>;
  /** Explicitly resume a resumable implementation run after artifact verification. */
  resumeRun(runId: string): Promise<void>;
  /** Explicitly restart an implementation run from preserved host bundle/base. */
  restartRun(runId: string): Promise<void>;
  /** Answer every pending question in one round and continue the same session. */
  answerRound(
    sessionId: string,
    round: number,
    answers: AnswerInput[],
  ): Promise<void>;
  /** Ask an operator question or challenge against ready findings. */
  askQuestion(sessionId: string, text: string): Promise<boolean>;
  /** Apply exactly one explicitly confirmed reviewed Close or Update action. */
  applyAction(
    sessionId: string,
    input: ReviewedActionInput,
  ): Promise<ReviewedActionOutcome | null>;
  /** Explicitly authorize one implementation run with both role selections. */
  implement(
    sessionId: string,
    orchestrator: AutomationSelection,
    subagent: AutomationSelection,
    brief?: string,
  ): Promise<void>;
  /** Answer one pending implementation question through the existing run route. */
  answerImplementation(
    runId: string,
    requestId: string,
    answers: Record<string, string>,
  ): Promise<void>;
  /** Resume only a missing publication receipt; implementation is never restarted. */
  resumePublication(runId: string): Promise<void>;
  /** Fetch one progress update while verification or implementation is active. */
  pollSession(): Promise<void>;
  stopPolling(): void;
}
