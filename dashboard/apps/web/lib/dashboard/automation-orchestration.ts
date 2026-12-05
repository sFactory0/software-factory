/**
 * Design-preview types and seeded data for the Automation Run orchestration canvas.
 *
 * The live projection is backed by the T3 shell snapshot: the orchestrator is the
 * run's T3 thread, and delegated subagents are child threads whose lineage says
 * `relationshipToParent: "subagent"`. Until that projection is wired, this module
 * gives the design review a realistic, self-contained run.
 */

export type RunStatus = "running" | "needs_decision" | "completed" | "failed" | "cancelled";
export type SubtaskStatus = "done" | "running" | "queued" | "blocked";
export type SubtaskPhase = "discover" | "implement" | "verify";
export type EventKind = "spawn" | "delegate" | "start" | "complete" | "test" | "decision";

export interface OrchestrationSubtask {
  id: string;
  title: string;
  role: string;
  model: string;
  provider: string;
  status: SubtaskStatus;
  phase?: SubtaskPhase | null;
  duration: string;
  dependsOn: string[];
  threadId: string;
  summary: string;
  files?: string[];
  artifacts?: string[];
}

export interface OrchestrationEvent {
  at: string;
  actor: string;
  kind: EventKind;
  text: string;
  subtaskId?: string;
}

export interface ReviewCheck {
  label: string;
  state: "passed" | "pending" | "failed";
  detail: string;
}

export interface OrchestrationReview {
  checks: ReviewCheck[];
  prUrl?: string;
  decision?: { question: string; detail: string };
}

export interface AutomationOrchestrationRun {
  id: string;
  taskName: string;
  repo: string;
  branch: string;
  baseCommit: string;
  status: RunStatus;
  statusLabel?: string;
  source: string;
  startedAt: string;
  deadlineAt: string;
  elapsed: string;
  elapsedPercent: number;
  orchestrator: {
    threadId: string;
    model: string;
    signIn: string;
    status: "planning" | "running" | "waiting" | "completed" | "cancelled";
    plan: string;
    rationale: string;
    subtaskCount: number;
  };
  subtasks: OrchestrationSubtask[];
  events: OrchestrationEvent[];
  review: OrchestrationReview;
  summary?: string;
  imageDigest: string;
  containerId: string;
  live?: boolean;
  capturedAt?: string | null;
  planPublished?: boolean;
}

export type DemoRunKey = "running" | "needs_decision" | "completed";

const repo = "sFactory0/software-factory";
const branch = "factory/automation-7f3a91c2";
const baseCommit = "04fe602c";
const imageDigest = "sha256:9a3c1f0e7b2d";
const containerId = "factory-automation-7f3a91c2";

const subtasks = (statuses: {
  authority: SubtaskStatus;
  routes: SubtaskStatus;
  review: SubtaskStatus;
}): OrchestrationSubtask[] => [
  {
    id: "map",
    title: "Map the dual-write path",
    role: "Lookup",
    model: "Claude · Haiku 5.5",
    provider: "claude",
    status: "done",
    phase: "discover",
    duration: "3m 12s",
    dependsOn: [],
    threadId: "thread:sub-map-4c1",
    summary:
      "Read the settings route, the state mixin, and the settings-transfer adapter. Recorded the two write points and the reader split.",
    files: ["writing_model/_settings.py", "agent_config/_state.py"],
    artifacts: ["notes/dual-write.md"],
  },
  {
    id: "migration",
    title: "Write the migration regression test",
    role: "Default",
    model: "Codex · GPT-6.2 Sol",
    provider: "codex",
    status: "done",
    phase: "discover",
    duration: "5m 48s",
    dependsOn: ["map"],
    threadId: "thread:sub-test-9a2",
    summary:
      "Added an old-record fixture and proved the one-time import runs before the compatibility fields disappear.",
    files: ["tests/test_agent_config.py"],
    artifacts: ["tests/test_agent_config.py"],
  },
  {
    id: "authority",
    title: "Move authority into the Orchestration Spec",
    role: "Default",
    model: "Codex · GPT-6.2 Sol",
    provider: "codex",
    status: statuses.authority,
    phase: "implement",
    duration: statuses.authority === "running" ? "4m 21s" : "11m 06s",
    dependsOn: ["map", "migration"],
    threadId: "thread:sub-move-7b3",
    summary:
      "Reduce FactorySettings to the Default Repository, route the Writing Model and prompts through the spec, and keep the HTTP request shape.",
    files: ["writing_model/_settings.py", "_routes.py", "settings_transfer/_factory.py"],
  },
  {
    id: "routes",
    title: "Update routes and transfer tests",
    role: "Default",
    model: "Claude · Opus 5.5",
    provider: "claude",
    status: statuses.routes,
    phase: "verify",
    duration: statuses.routes === "queued" ? "—" : "6m 31s",
    dependsOn: ["authority"],
    threadId: "thread:sub-routes-1d4",
    summary:
      "Keep /api/settings and the Settings Export stable, then assert the route reads only the Orchestration Spec.",
    files: ["writing_model/_routes.py", "tests/test_wm_settings_routes.py"],
  },
  {
    id: "review",
    title: "Verify one write, one read",
    role: "Reviewer",
    model: "Claude · Opus 5.5",
    provider: "claude",
    status: statuses.review,
    phase: "verify",
    duration: statuses.review === "done" ? "7m 02s" : "—",
    dependsOn: ["authority", "routes"],
    threadId: "thread:sub-review-2e5",
    summary:
      "Run the full suite, check the migration on an old database, and prepare the PR evidence.",
    artifacts: ["PR body", "pytest report"],
  },
];

const runningEvents: OrchestrationEvent[] = [
  { at: "12:01", actor: "Orchestrator", kind: "spawn", text: "Created the run and selected 5 subtasks." },
  {
    at: "12:02",
    actor: "Orchestrator",
    kind: "delegate",
    text: "Delegated “Map the dual-write path” to Lookup · Claude Haiku 5.5.",
    subtaskId: "map",
  },
  {
    at: "12:05",
    actor: "Map the dual-write path",
    kind: "complete",
    text: "3 findings attached; the authority split is confirmed.",
    subtaskId: "map",
  },
  {
    at: "12:06",
    actor: "Orchestrator",
    kind: "delegate",
    text: "Delegated the migration regression test to Default · Codex GPT-6.2 Sol.",
    subtaskId: "migration",
  },
  {
    at: "12:11",
    actor: "Migration regression test",
    kind: "complete",
    text: "Old-record fixture passes; the one-time import is safe.",
    subtaskId: "migration",
  },
  {
    at: "12:12",
    actor: "Orchestrator",
    kind: "start",
    text: "Started “Move authority into the Orchestration Spec”.",
    subtaskId: "authority",
  },
  {
    at: "12:16",
    actor: "Move authority into the Orchestration Spec",
    kind: "test",
    text: "Editing _settings.py and _state.py; 2 files changed.",
    subtaskId: "authority",
  },
  {
    at: "12:18",
    actor: "Orchestrator",
    kind: "decision",
    text: "No operator decision needed; route tests are next.",
  },
];

const decisionEvents: OrchestrationEvent[] = [
  ...runningEvents.slice(0, 6),
  {
    at: "12:14",
    actor: "Move authority into the Orchestration Spec",
    kind: "complete",
    text: "One write path implemented; the route tests are waiting on a decision.",
    subtaskId: "authority",
  },
  {
    at: "12:16",
    actor: "Orchestrator",
    kind: "decision",
    text: "Needs decision: the migration deletes the old JSON fields. Keep them for one release or remove now?",
    subtaskId: "routes",
  },
];

const completedEvents: OrchestrationEvent[] = [
  ...runningEvents.slice(0, 6),
  {
    at: "12:14",
    actor: "Move authority into the Orchestration Spec",
    kind: "complete",
    text: "One write path implemented; route tests are running.",
    subtaskId: "authority",
  },
  {
    at: "12:20",
    actor: "Update routes and transfer tests",
    kind: "complete",
    text: "All settings and transfer tests pass against the Orchestration Spec.",
    subtaskId: "routes",
  },
  {
    at: "12:27",
    actor: "Verify one write, one read",
    kind: "complete",
    text: "Full pytest, line budget, and the old-record migration check pass.",
    subtaskId: "review",
  },
  {
    at: "12:31",
    actor: "Orchestrator",
    kind: "decision",
    text: "PR opened for review; no operator decision is outstanding.",
    subtaskId: "review",
  },
];

export const DEMO_RUNS: Record<DemoRunKey, AutomationOrchestrationRun> = {
  running: {
    id: "run_7f3a91c2",
    taskName: "One authority for the Writing Model and prompts",
    repo,
    branch,
    baseCommit,
    status: "running",
    source: "Run now",
    startedAt: "12:01",
    deadlineAt: "13:31",
    elapsed: "18m",
    elapsedPercent: 20,
    imageDigest,
    containerId,
    orchestrator: {
      threadId: "thread:orc-7f3a91c2",
      model: "Codex · GPT-6.2 Sol",
      signIn: "Factory Host / Work",
      status: "running",
      plan: "Split by authority boundary: discover the writes, protect the migration, move the writer, update the readers, then verify.",
      rationale: "The route and transfer contracts are stable, so the orchestrator can parallelize discovery and keep the implementation behind it.",
      subtaskCount: 5,
    },
    subtasks: subtasks({ authority: "running", routes: "queued", review: "queued" }),
    events: runningEvents,
    review: {
      checks: [
        { label: "One write per save", state: "pending", detail: "authority in progress" },
        { label: "One read source", state: "pending", detail: "route tests next" },
        { label: "Legacy migration", state: "passed", detail: "old-record fixture" },
        { label: "Full pytest", state: "pending", detail: "after route tests" },
      ],
    },
  },
  needs_decision: {
    id: "run_7f3a91c2",
    taskName: "One authority for the Writing Model and prompts",
    repo,
    branch,
    baseCommit,
    status: "needs_decision",
    source: "Run now",
    startedAt: "12:01",
    deadlineAt: "13:31",
    elapsed: "21m",
    elapsedPercent: 23,
    imageDigest,
    containerId,
    orchestrator: {
      threadId: "thread:orc-7f3a91c2",
      model: "Codex · GPT-6.2 Sol",
      signIn: "Factory Host / Work",
      status: "waiting",
      plan: "Paused before the route tests: the migration shape is an operator decision, not an implementation detail.",
      rationale: "The orchestrator finished the write path and stopped rather than guessing how long the compatibility fields must survive.",
      subtaskCount: 5,
    },
    subtasks: subtasks({ authority: "done", routes: "blocked", review: "queued" }),
    events: decisionEvents,
    review: {
      checks: [
        { label: "One write per save", state: "passed", detail: "single transaction" },
        { label: "One read source", state: "passed", detail: "settings route" },
        { label: "Legacy migration", state: "passed", detail: "old-record fixture" },
        { label: "Full pytest", state: "passed", detail: "no failures" },
        { label: "Operator decision", state: "failed", detail: "migration window" },
      ],
      decision: {
        question: "Keep the old JSON fields for one release, or remove them now?",
        detail: "The one-time import is safe. Removing the fields immediately makes the migration irreversible; keeping them for one release adds a compatibility period.",
      },
    },
  },
  completed: {
    id: "run_7f3a91c2",
    taskName: "One authority for the Writing Model and prompts",
    repo,
    branch,
    baseCommit,
    status: "completed",
    source: "Run now",
    startedAt: "12:01",
    deadlineAt: "13:31",
    elapsed: "46m",
    elapsedPercent: 51,
    imageDigest,
    containerId,
    orchestrator: {
      threadId: "thread:orc-7f3a91c2",
      model: "Codex · GPT-6.2 Sol",
      signIn: "Factory Host / Work",
      status: "completed",
      plan: "All five subtasks completed; the route and transfer contracts stayed stable.",
      rationale: "The orchestrator kept discovery parallel, then serialized the authority move behind the migration test.",
      subtaskCount: 5,
    },
    subtasks: subtasks({ authority: "done", routes: "done", review: "done" }),
    events: completedEvents,
    review: {
      checks: [
        { label: "One write per save", state: "passed", detail: "single transaction" },
        { label: "One read source", state: "passed", detail: "settings route" },
        { label: "Legacy migration", state: "passed", detail: "old-record fixture" },
        { label: "Full pytest", state: "passed", detail: "no failures" },
        { label: "PR evidence", state: "passed", detail: "flowchart attached" },
      ],
      prUrl: "https://github.com/sFactory0/software-factory/pull/999",
    },
  },
};

export const DEMO_RUN_ORDER: DemoRunKey[] = ["running", "needs_decision", "completed"];

export const DEMO_RUN_LABELS: Record<DemoRunKey, string> = {
  running: "Running",
  needs_decision: "Needs decision",
  completed: "Completed",
};

/* ------------------------------------------------------------------ */
/* Live payloads from GET /api/automation-runs/{id}/canvas             */
/* ------------------------------------------------------------------ */

export interface BackendOrchestrationSubtask {
  id?: string;
  title?: string;
  status?: string;
  phase?: string | null;
  role?: string;
  model?: string;
  provider?: string;
  thread_id?: string;
  duration?: string;
  depends_on?: string[];
  summary?: string;
}

export interface BackendOrchestrationEvent {
  at?: string;
  kind?: string;
  actor?: string;
  text?: string;
  thread_id?: string | null;
}

export interface BackendOrchestration {
  captured_at?: string | null;
  live?: boolean;
  orchestrator?: {
    thread_id?: string;
    status?: string;
    model?: string;
    provider?: string;
    title?: string;
  };
  subtasks?: BackendOrchestrationSubtask[];
  events?: BackendOrchestrationEvent[];
  plan?: { subtasks?: unknown[] } | null;
}

export interface AutomationCanvasPayload {
  run: {
    id: string;
    task_id: string;
    status: string;
    source: string;
    started_at?: string | null;
    finished_at?: string | null;
    deadline_at?: string | null;
    branch?: string | null;
    base_commit?: string | null;
    container_id?: string | null;
    pr_url?: string | null;
    summary?: string | null;
    error?: string | null;
    thread_id?: string | null;
    orchestration?: BackendOrchestration | null;
  };
  task: {
    name?: string;
    repo?: string;
    branch?: string | null;
    image_digest?: string | null;
  };
}

const CLOCK = new Intl.DateTimeFormat(undefined, { hour: "2-digit", minute: "2-digit" });

function asClock(value?: string | null): string {
  if (!value) return "—";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : CLOCK.format(parsed);
}

function asDuration(start?: string | null, end?: string | null): string {
  if (!start) return "—";
  const began = Date.parse(start);
  if (Number.isNaN(began)) return "—";
  const stopped = end ? Date.parse(end) : Date.now();
  const seconds = Math.max(0, Math.floor((stopped - began) / 1000));
  if (seconds < 60) return `${seconds}s`;
  const minutes = Math.floor(seconds / 60);
  const remainder = seconds % 60;
  if (minutes < 60) return `${minutes}m ${String(remainder).padStart(2, "0")}s`;
  return `${Math.floor(minutes / 60)}h ${String(minutes % 60).padStart(2, "0")}m`;
}

function asPercent(start?: string | null, deadline?: string | null, end?: string | null): number {
  const began = start ? Date.parse(start) : NaN;
  const ends = deadline ? Date.parse(deadline) : NaN;
  if (Number.isNaN(began) || Number.isNaN(ends) || ends <= began) return 0;
  const current = end ? Date.parse(end) : Date.now();
  return Math.min(100, Math.max(0, Math.round(((current - began) / (ends - began)) * 100)));
}

function asRunStatus(value?: string | null): RunStatus {
  if (value === "needs_decision") return "needs_decision";
  if (value === "cancelled") return "cancelled";
  if (["failed", "timed_out", "interrupted", "missed", "quota_blocked"].includes(value ?? "")) return "failed";
  if (["completed", "no_change", "skipped", "needs_verification"].includes(value ?? "")) return "completed";
  return "running";
}

function statusLabel(value: string): string | undefined {
  const labels: Record<string, string> = {
    cancelled: "Cancelled",
    timed_out: "Timed out",
    interrupted: "Interrupted",
    quota_blocked: "Quota blocked",
    no_change: "No change",
    skipped: "Skipped",
    needs_verification: "Needs verification",
  };
  return labels[value];
}

function asSubtaskStatus(value?: string | null): SubtaskStatus {
  return value === "done" || value === "running" || value === "queued" || value === "blocked" ? value : "queued";
}

function asPhase(value?: string | null): SubtaskPhase | null {
  return value === "discover" || value === "implement" || value === "verify" ? value : null;
}

function asEventKind(value?: string | null): EventKind {
  return value === "spawn" || value === "delegate" || value === "start" || value === "complete"
    || value === "test" || value === "decision" ? value : "spawn";
}

export function orchestrationFromPayload(payload: AutomationCanvasPayload): AutomationOrchestrationRun {
  const run = payload.run;
  const task = payload.task;
  const source = run.orchestration ?? {};
  const status = asRunStatus(run.status);
  const subtasks: OrchestrationSubtask[] = (source.subtasks ?? []).map((row, index) => ({
    id: row.id || row.thread_id || `subtask-${index + 1}`,
    title: row.title || "Subagent thread",
    role: row.role || "Subagent",
    model: row.model || "T3 Code",
    provider: row.provider || "",
    status: asSubtaskStatus(row.status),
    phase: asPhase(row.phase),
    duration: row.duration || "—",
    dependsOn: Array.isArray(row.depends_on) ? row.depends_on : [],
    threadId: row.thread_id || "—",
    summary: row.summary || "No summary published by the subagent yet.",
  }));
  const planPublished = Boolean(source.plan?.subtasks?.length);
  const live = Boolean(source.live) && status === "running";
  const events: OrchestrationEvent[] = (source.events ?? []).map((row) => ({
    at: asClock(row.at),
    kind: asEventKind(row.kind),
    actor: row.actor || "Orchestrator",
    text: row.text || "",
    subtaskId: row.thread_id ?? undefined,
  }));
  if (!events.length) {
    events.push({
      at: asClock(run.started_at),
      kind: "spawn",
      actor: "Orchestrator",
      text: "Run started; waiting for the T3 shell snapshot.",
    });
  }
  const finalState: ReviewCheck["state"] = status === "completed" ? "passed" : status === "failed" || status === "needs_decision" ? "failed" : "pending";
  const checks: ReviewCheck[] = [
    { label: "Run outcome", state: finalState, detail: run.status.replaceAll("_", " ") },
    {
      label: "Subagent threads",
      state: subtasks.length ? "passed" : "pending",
      detail: subtasks.length ? `${subtasks.length} mapped` : "none delegated yet",
    },
    {
      label: "Pull request",
      state: run.pr_url || run.status === "no_change" ? "passed" : "pending",
      detail: run.pr_url ? "opened" : run.status === "no_change" ? "not required" : "not opened",
    },
    {
      label: "T3 snapshot",
      state: source.captured_at ? "passed" : "pending",
      detail: source.captured_at ? `captured ${asClock(source.captured_at)}` : "waiting for the shell",
    },
  ];
  return {
    id: run.id,
    taskName: task.name || "Automation run",
    repo: task.repo || "—",
    branch: run.branch || task.branch || "—",
    baseCommit: (run.base_commit || "").slice(0, 8) || "—",
    status,
    statusLabel: statusLabel(run.status),
    source: run.source || "manual",
    startedAt: asClock(run.started_at),
    deadlineAt: asClock(run.deadline_at),
    elapsed: asDuration(run.started_at, run.finished_at),
    elapsedPercent: asPercent(run.started_at, run.deadline_at, run.finished_at),
    orchestrator: {
      threadId: source.orchestrator?.thread_id || run.thread_id || "—",
      model: source.orchestrator?.model || "T3 Code",
      signIn: "Factory Host",
      status: status === "running" ? "running" : status === "needs_decision" ? "waiting" : status === "completed" ? "completed" : status === "cancelled" ? "cancelled" : "planning",
      plan: planPublished
        ? "The orchestrator published a phase plan; subagent threads are mapped to it."
        : "No phase plan was published; the board is showing T3 thread status.",
      rationale: planPublished
        ? "The plan is the source of truth. Each delegated thread keeps its own model and status."
        : "The dashboard does not infer phases. It shows the orchestrator and the threads T3 actually created.",
      subtaskCount: subtasks.length,
    },
    subtasks,
    events,
    review: {
      checks,
      prUrl: run.pr_url ?? undefined,
      decision: status === "needs_decision" ? {
        question: run.summary || "Operator decision required",
        detail: run.error || "The run stopped before publishing. Open the orchestrator thread to resolve it.",
      } : undefined,
    },
    summary: run.summary ?? undefined,
    imageDigest: task.image_digest || "—",
    containerId: run.container_id || "—",
    live,
    capturedAt: source.captured_at ?? null,
    planPublished,
  };
}
