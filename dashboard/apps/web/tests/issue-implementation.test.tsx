import { describe, expect, it, vi } from "vitest";
import IssueWorkspacePage from "@/components/issue-workspace-page";
import {
  ImplementationForm,
  ImplementationModelPicker,
} from "@/components/issue-implementation-panel";
import { createDashboard } from "@/lib/dashboard";
import {
  canResumePublication,
  createIssueWorkspace,
  implementationReady,
  implementationStage,
  orchestratorPrefill,
  planSubtasks,
} from "@/lib/dashboard/issue-workspace";
import type {
  ImplementationRun,
  SessionProgress,
} from "@/lib/dashboard/issue-workspace";
import type { AutomationSelection } from "@/lib/dashboard/automations";
import { renderWithDashboard } from "./support/render";
import {
  automations,
  findings,
  issue,
  response,
  selection,
  session,
  timerHarness,
} from "./support/issue-verification";

const claudeModel = {
  provider: "claude" as const,
  model: "claude-subagent",
  label: "Claude · Subagent",
  option_key: "effort" as const,
  options: ["low", "high"],
  default_option: "low",
};
const claudeSignIn = {
  id: "claude-ready",
  account_id: "claude-account",
  provider: "claude" as const,
  name: "Claude Account",
  state: "ready",
  eligible: true,
  reason: "eligible",
  account_name: "Claude Account",
  account_reason: "eligible",
};
const models = [...automations.models, claudeModel];
const signIns = [...automations.signIns, claudeSignIn];
const subagent: AutomationSelection = {
  provider: "claude",
  sign_in_id: "claude-ready",
  model: "claude-subagent",
  options: { effort: "high" },
};

function run(patch: Partial<ImplementationRun> = {}): ImplementationRun {
  return {
    id: "run-1",
    status: "queued",
    started_at: "2026-12-07T03:00:00Z",
    finished_at: null,
    error: null,
    summary: null,
    pr_url: null,
    pending_inputs: [],
    input_answers: [],
    logs: ["Run queued"],
    orchestration: null,
    orchestrator: selection,
    subagent,
    issue_authorized: true,
    source_session_id: "session-1",
    ...patch,
  };
}

const progress = (patch: Partial<SessionProgress> = {}): SessionProgress => ({
  session: session({ state: "implementing", run_id: "run-1" }),
  run: run(),
  publication: null,
  ...patch,
});

describe("Issue implementation domain", () => {
  it("posts both role selections and an optional brief, then polls the linked run", async () => {
    const listed = run();
    const request = vi.fn(async () =>
      response(
        progress({
          session: session({ state: "implementing", run_id: "run-1" }),
          run: listed,
        }),
      ),
    );
    const { polls, interval, clearInterval } = timerHarness();
    const subject = createIssueWorkspace({
      request: request as typeof fetch,
      interval,
      clearInterval,
    });

    await subject.implement("session-1", selection, subagent, "Keep the route");

    const calls = request.mock.calls as unknown as Array<[string, RequestInit]>;
    expect(calls[0]?.[0]).toBe(
      "/api/issue-workspace/sessions/session-1/implement",
    );
    expect(calls[0]?.[1]).toMatchObject({ method: "POST" });
    expect(JSON.parse(String(calls[0]?.[1]?.body))).toEqual({
      orchestrator: selection,
      subagent,
      brief: "Keep the route",
    });
    expect(subject.snapshot().session?.state).toBe("implementing");
    expect(subject.snapshot().progress?.run?.id).toBe("run-1");
    expect(subject.snapshot().implementing).toBe(false);
    expect(polls).toHaveLength(1);
  });

  it("keeps a dispatch error actionable without creating progress", async () => {
    const request = vi.fn(async () =>
      response({ detail: "The Issue changed since it was verified" }, 409),
    );
    const subject = createIssueWorkspace({ request: request as typeof fetch });

    await subject.implement("session-1", selection, subagent);

    expect(subject.snapshot().session).toBeNull();
    expect(subject.snapshot().progress).toBeNull();
    expect(subject.snapshot().implementing).toBe(false);
    expect(subject.snapshot().implementationError).toBe(
      "The Issue changed since it was verified",
    );
  });

  it("answers an implementation question through the existing run route and resumes it", async () => {
    const request = vi
      .fn()
      .mockResolvedValueOnce(response({ id: "run-1", status: "queued" }))
      .mockResolvedValueOnce(
        response(
          progress({
            session: session({ state: "implementing", run_id: "run-1" }),
            run: run({ status: "queued" }),
          }),
        ),
      );
    const { interval, clearInterval } = timerHarness();
    const subject = createIssueWorkspace(
      { request: request as typeof fetch, interval, clearInterval },
      { session: session({ state: "implementing", run_id: "run-1" }) },
    );

    await subject.answerImplementation("run-1", "req-1", {
      scope: "Keep the route",
    });

    const calls = request.mock.calls as unknown as Array<[string, RequestInit]>;
    expect(calls[0]?.[0]).toBe("/api/automation-runs/run-1/answer");
    expect(JSON.parse(String(calls[0]?.[1]?.body))).toEqual({
      request_id: "req-1",
      answers: { scope: "Keep the route" },
    });
    expect(calls[1]?.[0]).toBe(
      "/api/issue-workspace/sessions/session-1/progress",
    );
    expect(subject.snapshot().progress?.run?.status).toBe("queued");
    expect(subject.snapshot().implementationAnswering).toBe(false);
  });

  it("resumes only the missing publication receipt and then polls progress", async () => {
    const request = vi
      .fn()
      .mockResolvedValueOnce(response({ id: "run-1", status: "queued" }))
      .mockResolvedValueOnce(
        response(
          progress({
            session: session({ state: "completed", run_id: "run-1" }),
            run: run({
              status: "completed",
              pr_url: "https://github.com/org/repo/pull/9",
              comment_state: "commented",
            }),
          }),
        ),
      );
    const { interval, clearInterval } = timerHarness();
    const subject = createIssueWorkspace(
      { request: request as typeof fetch, interval, clearInterval },
      { session: session({ state: "partial", run_id: "run-1" }) },
    );

    await subject.resumePublication("run-1");

    const calls = request.mock.calls as unknown as Array<[string, RequestInit]>;
    expect(calls[0]?.[0]).toBe("/api/automation-runs/run-1/resume");
    expect(calls[0]?.[1]).toMatchObject({ method: "POST" });
    expect(calls[1]?.[0]).toBe(
      "/api/issue-workspace/sessions/session-1/progress",
    );
    expect(subject.snapshot().resumingPublication).toBe(false);
    expect(subject.snapshot().progress?.run?.status).toBe("completed");
    expect(subject.snapshot().progress?.run?.comment_state).toBe("commented");
  });

  it("offers comment recovery only for a resumable run with a published PR", () => {
    expect(
      canResumePublication(
        run({ status: "partial", pr_url: "https://github.com/org/repo/pull/9" }),
      ),
    ).toBe(true);
    expect(
      canResumePublication(
        run({
          status: "needs_verification",
          pr_url: "https://github.com/org/repo/pull/9",
        }),
      ),
    ).toBe(true);
    expect(
      canResumePublication(
        run({ status: "publishing", pr_url: "https://github.com/org/repo/pull/9" }),
      ),
    ).toBe(false);
    expect(
      canResumePublication(
        run({ status: "completed", pr_url: "https://github.com/org/repo/pull/9" }),
      ),
    ).toBe(false);
    expect(
      canResumePublication(
        run({
          status: "partial",
          pr_url: "https://github.com/org/repo/pull/9",
          comment_state: "commented",
        }),
      ),
    ).toBe(false);
  });

  it("requires two valid catalogued and ready role selections", () => {
    expect(implementationReady(selection, null, models, signIns)).toBe(false);
    expect(implementationReady(selection, subagent, models, signIns)).toBe(true);
    expect(
      implementationReady(selection, { ...subagent, sign_in_id: "missing" }, models, signIns),
    ).toBe(false);
    expect(
      implementationReady(selection, { ...subagent, model: "unknown" }, models, signIns),
    ).toBe(false);
    expect(
      implementationReady(selection, subagent, models, [
        ...automations.signIns,
        { ...claudeSignIn, state: "unknown", eligible: false, reason: "unknown_held" },
      ]),
    ).toBe(false);
    expect(orchestratorPrefill(session({ model: selection }))).toEqual(selection);
    expect(implementationStage("running").label).toBe("Implementing");
    expect(implementationStage("awaiting_input").label).toBe("Awaiting input");
    expect(implementationStage("completed").label).toBe("Terminal");
  });
});

describe("Issue implementation rendering", () => {
  it("prefills the orchestrator and keeps Start disabled until the subagent is chosen", () => {
    const html = renderWithDashboard(
      <ImplementationForm
        session={session({ state: "ready", findings })}
        submitting={false}
        error=""
        onStart={() => undefined}
      />,
      createDashboard({ initial: { automations: { models, signIns } } }),
    );

    expect(html).toContain('aria-label="Implementation setup"');
    expect(html).toContain('aria-label="Orchestrator Provider"');
    expect(html).toContain('aria-label="Subagent model"');
    expect(html).toContain('value="sign-in-1"');
    expect(html).toContain('value="gpt-verification"');
    expect(html).toContain('aria-label="Implementation brief"');
    expect(html).toContain("Start implementation");
    expect(html).toContain('disabled=""');
  });

  it("renders the Implement action before the form is opened", () => {
    const html = renderWithDashboard(
      <IssueWorkspacePage repo="org/repo" number={4} />,
      createDashboard({
        initial: {
          issueWorkspace: {
            repo: "org/repo",
            number: 4,
            issue,
            session: session({ state: "ready", findings }),
          },
          automations: { models, signIns },
        },
      }),
    );

    expect(html).toContain("Implement Issue");
    expect(html).toContain('aria-expanded="false"');
    expect(html).not.toContain('aria-label="Implementation setup"');
  });

  it("renders durable progress, the plan, questions, and a confirmed PR link", () => {
    const active = run({
      status: "awaiting_input",
      summary: "Implementing the reviewed plan",
      orchestration: {
        orchestrator: { status: "running", model: "gpt-verification" },
        plan: { subtasks: [{ id: "task-1", title: "Update the route" }] },
        subtasks: [
          {
            id: "child-1",
            title: "Update the route",
            status: "running",
            provider: "claude",
            model: "claude-subagent",
            depends_on: ["task-0"],
          },
        ],
        events: [],
      },
      pending_inputs: [
        {
          id: "req-1",
          question_id: "scope",
          question: "Keep the legacy route?",
          state: "pending",
        },
      ],
    });
    const html = renderWithDashboard(
      <IssueWorkspacePage repo="org/repo" number={4} />,
      createDashboard({
        initial: {
          issueWorkspace: {
            repo: "org/repo",
            number: 4,
            issue,
            session: session({ state: "implementing", run_id: "run-1" }),
            progress: progress({ session: session({ state: "implementing", run_id: "run-1" }), run: active }),
          },
          automations: { models, signIns },
        },
      }),
    );

    expect(html).toContain("Implementation progress");
    expect(html).toContain('aria-label="Implementation lifecycle"');
    expect(html).toContain("Awaiting input");
    expect(html).toContain("Update the route");
    expect(html).toContain("Depends on task-0");
    expect(html).toContain("Keep the legacy route?");
    expect(html).toContain("Send answer");
    expect(html).toContain("No pull request is confirmed yet");
    expect(html).not.toContain("Implementation failed");
  });

  it("shows a completed run with its PR link and publication receipt", () => {
    const done = run({
      status: "completed",
      finished_at: "2026-12-07T04:00:00Z",
      summary: "Published the reviewed change",
      pr_url: "https://github.com/org/repo/pull/9",
      verification: [
        { command: ["pytest", "-q"], exit_code: 0 },
        { command: ["pnpm", "lint"], exit_code: 0 },
      ],
      comment_state: "commented",
      comment_url: "https://github.com/org/repo/issues/4#issuecomment-501",
    });
    const html = renderWithDashboard(
      <IssueWorkspacePage repo="org/repo" number={4} />,
      createDashboard({
        initial: {
          issueWorkspace: {
            repo: "org/repo",
            number: 4,
            issue,
            session: session({ state: "completed", run_id: "run-1" }),
            progress: progress({
              session: session({ state: "completed", run_id: "run-1" }),
              run: done,
              publication: {
                state: "published",
                pr_url: done.pr_url,
                comment_state: "commented",
                comment_url: done.comment_url,
              },
            }),
          },
          automations: { models, signIns },
        },
      }),
    );

    expect(html).toContain("Open pull request");
    expect(html).toContain("https://github.com/org/repo/pull/9");
    expect(html).toContain("Publication receipt: published");
    expect(html).toContain("Published the reviewed change");
    expect(html).toContain("Required checks");
    expect(html).toContain("pytest -q — passed");
    expect(html).toContain("pnpm lint — passed");
    expect(html).toContain("Completion comment posted");
    expect(html).toContain("Open completion comment");
    expect(html).not.toContain("Partial completion");
  });

  it("does not offer comment recovery while publishing or for a legacy completed run", () => {
    const publishing = renderWithDashboard(
      <IssueWorkspacePage repo="org/repo" number={4} />,
      createDashboard({
        initial: {
          issueWorkspace: {
            repo: "org/repo",
            number: 4,
            issue,
            session: session({ state: "publishing", run_id: "run-1" }),
            progress: progress({
              session: session({ state: "publishing", run_id: "run-1" }),
              run: run({
                status: "publishing",
                pr_url: "https://github.com/org/repo/pull/9",
              }),
            }),
          },
          automations: { models, signIns },
        },
      }),
    );
    expect(publishing).toContain("Open pull request");
    expect(publishing).not.toContain("Resume completion comment");

    const legacy = renderWithDashboard(
      <IssueWorkspacePage repo="org/repo" number={4} />,
      createDashboard({
        initial: {
          issueWorkspace: {
            repo: "org/repo",
            number: 4,
            issue,
            session: session({ state: "completed", run_id: "run-1" }),
            progress: progress({
              session: session({ state: "completed", run_id: "run-1" }),
              run: run({
                status: "completed",
                pr_url: "https://github.com/org/repo/pull/9",
              }),
            }),
          },
          automations: { models, signIns },
        },
      }),
    );
    expect(legacy).toContain("Open pull request");
    expect(legacy).not.toContain("Resume completion comment");
  });

  it("shows partial completion with the retained PR, failed stage, and comment recovery", () => {
    const partial = run({
      status: "partial",
      finished_at: "2026-12-07T04:00:00Z",
      summary: "Published the reviewed change",
      pr_url: "https://github.com/org/repo/pull/9",
      comment_state: "needs_verification",
      failed_stage: "commenting",
      verification: [{ command: ["pytest", "-q"], exit_code: 0 }],
      error:
        "The pull request was published, but the Issue completion comment was not confirmed",
    });
    const html = renderWithDashboard(
      <IssueWorkspacePage repo="org/repo" number={4} />,
      createDashboard({
        initial: {
          issueWorkspace: {
            repo: "org/repo",
            number: 4,
            issue,
            session: session({ state: "partial", run_id: "run-1" }),
            progress: progress({
              session: session({ state: "partial", run_id: "run-1" }),
              run: partial,
              publication: {
                state: "published",
                pr_url: partial.pr_url,
                comment_state: "needs_verification",
              },
            }),
          },
          automations: { models, signIns },
        },
      }),
    );

    expect(html).toContain("Partial completion");
    expect(html).toContain("Open pull request");
    expect(html).toContain("https://github.com/org/repo/pull/9");
    expect(html).toContain("Failed stage: commenting");
    expect(html).toContain("Completion comment not confirmed");
    expect(html).toContain("Resume completion comment");
    expect(html).toContain("Required checks");
  });

  it("distinguishes a status transport error from a confirmed run failure", () => {
    const unavailable = renderWithDashboard(
      <IssueWorkspacePage repo="org/repo" number={4} />,
      createDashboard({
        initial: {
          issueWorkspace: {
            repo: "org/repo",
            number: 4,
            issue,
            session: session({ state: "implementing", run_id: "run-1" }),
            progress: progress(),
            progressError: "Backend unavailable",
          },
          automations: { models, signIns },
        },
      }),
    );
    const failed = renderWithDashboard(
      <IssueWorkspacePage repo="org/repo" number={4} />,
      createDashboard({
        initial: {
          issueWorkspace: {
            repo: "org/repo",
            number: 4,
            issue,
            session: session({ state: "failed", run_id: "run-1" }),
            progress: progress({
              session: session({ state: "failed", run_id: "run-1" }),
              run: run({ status: "failed", error: "The subagent could not finish" }),
            }),
          },
          automations: { models, signIns },
        },
      }),
    );

    expect(unavailable).toContain("Progress could not be refreshed");
    expect(unavailable).toContain("Backend unavailable");
    expect(unavailable).toContain("not a confirmed run failure");
    expect(failed).toContain("Implementation failed");
    expect(failed).toContain("The subagent could not finish");
  });

  it("renders both model pickers with accessible labels", () => {
    const html = renderWithDashboard(
      <ImplementationModelPicker
        role="subagent"
        selection={subagent}
        models={models}
        signIns={signIns}
        onChange={() => undefined}
      />,
      createDashboard({ initial: { automations: { models, signIns } } }),
    );

    expect(html).toContain('aria-label="Subagent Provider"');
    expect(html).toContain('id="subagent-implementation-sign-in"');
    expect(html).toContain('aria-label="Subagent model"');
    expect(html).toContain('aria-label="Subagent reasoning"');
    expect(html).toContain("Claude Account");
  });

  it("keeps plan helpers tolerant of a missing orchestration projection", () => {
    expect(planSubtasks(run({ orchestration: null }))).toEqual([]);
  });
});
