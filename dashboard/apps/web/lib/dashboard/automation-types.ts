import { providerLabelsFor, providersFor } from "@/lib/provider-ui";
import type { EligibilitySignIn } from "@/lib/sign-ins/types";
import type { Notify } from "./feedback";
import type { Route } from "./route";
import type { Observable } from "./store";

export type AutomationProvider = "codex" | "claude" | "antigravity" | "opencode";
export type AutomationStatus = string;

const automationProviderIds = providersFor("automation");
export const AUTOMATION_PROVIDERS: readonly AutomationProvider[] = automationProviderIds;
export const PROVIDER_LABELS: Record<AutomationProvider, string> = providerLabelsFor(automationProviderIds);
export const OPTION_LABELS: Record<string, string> = {
  reasoningEffort: "Reasoning effort",
  effort: "Effort",
  thought_level: "Thought level",
  variant: "Variant",
};

export interface AutomationModelChoice {
  provider: AutomationProvider;
  model: string;
  label: string;
  option_key: "reasoningEffort" | "effort" | "thought_level" | "variant";
  options: string[];
  default_option: string;
}

// The effective Orchestration Spec catalog is served by GET /api/automations.
// The dashboard never ships a second copy: it starts empty and disables the
// model controls until the backend answers.

/** One model choice of a task. `sign_in_id: null` is Automatic: the run leases the first eligible Sign-in of the Provider. */
export interface AutomationSelection {
  provider: AutomationProvider;
  sign_in_id: string | null;
  model: string;
  options: Record<string, unknown>;
}

export interface AutomationTask {
  id: string;
  revision: number;
  name: string;
  repo: string;
  branch?: string | null;
  skill?: string;
  prompt: string;
  files: Record<string, string>;
  dockerfile: string;
  required_tools: Array<{ name: string; command: string[]; expected?: string }>;
  required_checks?: string[][];
  image_digest?: string | null;
  readiness?: { ready: boolean; detail: string; checks?: unknown[] };
  schedule_time: string;
  timezone: string;
  grace_minutes: number;
  deadline_minutes: number;
  models: AutomationSelection[];
  issue_labels?: string[];
  enabled: boolean;
  created_at?: string;
  updated_at?: string;
}

export interface AutomationAttempt {
  provider?: string;
  model?: string;
  status?: string;
  reason?: string;
  [key: string]: unknown;
}

export interface AutomationRun {
  id: string;
  task_id: string;
  task_revision: number;
  source: string;
  status: AutomationStatus;
  scheduled_at?: string | null;
  started_at?: string | null;
  finished_at?: string | null;
  deadline_at?: string | null;
  container_id?: string | null;
  workspace_path?: string | null;
  branch?: string | null;
  base_commit?: string | null;
  thread_id?: string | null;
  attempts?: AutomationAttempt[];
  logs?: string[];
  summary?: string | null;
  error?: string | null;
  pr_url?: string | null;
  comment_url?: string | null;
  comment_state?: string | null;
  failed_stage?: string | null;
  verification?: Array<{ command?: string[]; exit_code?: number; source?: string }>;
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
  issue?: { repo: string; number: number; title?: string } | null;
}

/** A Sign-in a model choice can name, with the eligibility `GET /api/sign-ins/eligibility` reports for it. */
export type AutomationSignIn = EligibilitySignIn & { provider: AutomationProvider };

export interface RegistrationCredential {
  id: string;
  repositories: string[];
  revoked: boolean;
}

export interface IssuedRegistrationCredential {
  id: string;
  credential: string;
  repositories: string[];
}

export interface AutomationState {
  tasks: AutomationTask[];
  runs: AutomationRun[];
  nextRuns: Record<string, string | null>;
  timezone: string;
  models: AutomationModelChoice[];
  modelsLoaded: boolean;
  selectedRun: AutomationRun | null;
  signIns: AutomationSignIn[];
  credentials: RegistrationCredential[];
  issuedCredential: IssuedRegistrationCredential | null;
  credentialMessage: string;
  loading: boolean;
  busy: boolean;
  error: string;
  catalogError: string;
}

export interface AutomationDeps {
  route?: Pick<Route, "path" | "subscribe">;
  notify?: Notify;
  request?: typeof fetch;
  interval?: (fn: () => void, ms: number) => ReturnType<typeof setInterval>;
  clearInterval?: (handle: ReturnType<typeof setInterval>) => void;
}

export interface Automations extends Observable<AutomationState> {
  load(force?: boolean): Promise<void>;
  start(): () => void;
  create(task: Partial<AutomationTask>): Promise<AutomationTask | null>;
  save(id: string, task: Partial<AutomationTask>, expected_revision: number): Promise<AutomationTask | null>;
  saveDraft(
    editingId: string | null,
    draft: Partial<AutomationTask>,
    filesText: string,
    toolsText: string,
    labelsText: string,
    expectedRevision?: number,
    checksText?: string,
  ): Promise<{ task: AutomationTask | null; error: string }>;
  check(id: string): Promise<void>;
  enable(id: string, enabled: boolean): Promise<void>;
  runNow(id: string): Promise<void>;
  cancel(runId: string): Promise<void>;
  resume(runId: string): Promise<void>;
  restart(runId: string): Promise<void>;
  inspect(runId: string): Promise<void>;
  issueCredential(repositories: string[]): Promise<void>;
  revokeCredential(id: string): Promise<void>;
  clearError(): void;
}
