import { describe, expect, it, vi } from "vitest";
import IssueWorkspacePage from "@/components/issue-workspace-page";
import AutomationRunsPage from "@/app/automations/runs/page";
import { createDashboard } from "@/lib/dashboard";
import {
  createIssueWorkspace,
  type ImplementationRun,
  type SessionProgress,
} from "@/lib/dashboard/issue-workspace";
import { renderWithDashboard } from "./support/render";
import {
  automations,
  issue,
  response,
  session,
} from "./support/issue-verification";

function run(patch: Partial<ImplementationRun> = {}): ImplementationRun {
  return {
    id: "run-1",
    status: "interrupted",
    started_at: "2026-12-07T03:00:00Z",
    finished_at: "2026-12-07T03:05:00Z",
    error: "Resume is unavailable: Automation checkout is unavailable.",
    summary: null,
    pr_url: null,
    pending_inputs: [],
    input_answers: [],
    logs: ["Run interrupted"],
    orchestration: null,
    checkout_survived: false,
    conversation_survived: true,
    artifact_path: "/data/automations/runs/run-1/artifacts/result.bundle",
    artifact_head: "b".repeat(40),
    abandoned_at: "2026-12-07T03:05:00Z",
    ...patch,
  };
}

const progress = (patch: Partial<SessionProgress> = {}): SessionProgress => ({
  session: session({ state: "failed", run_id: "run-1" }),
  run: run(),
  publication: null,
  ...patch,
});

describe("Issue recovery controls domain", () => {
  it("restarts verification and accepts an honest new lost-history session", async () => {
    const replacement = session({
      id: "session-2",
      state: "queued",
      previous_session_id: "session-1",
      history_lost: true,
      error: "Previous verification history was lost.",
      checkout_survived: false,
      conversation_survived: false,
    });
    const request = vi.fn(async () => response(replacement));
    const subject = createIssueWorkspace(
      { request: request as typeof fetch },
      { session: session({ id: "session-1", state: "failed" }) },
    );

    await subject.restartVerification("session-1");

    const calls = request.mock.calls as unknown as Array<[string, RequestInit]>;
    expect(calls[0]?.[0]).toBe(
      "/api/issue-workspace/sessions/session-1/restart",
    );
    expect(calls[0]?.[1]).toMatchObject({ method: "POST" });
    expect(subject.snapshot().session?.id).toBe("session-2");
    expect(subject.snapshot().session?.history_lost).toBe(true);
    expect(subject.snapshot().session?.previous_session_id).toBe("session-1");
    expect(subject.snapshot().sessionRestarting).toBe(false);
  });

  it("resumes and restarts a run through explicit recovery routes and refreshes progress", async () => {
    for (const action of ["resume", "restart"] as const) {
      const request = vi
        .fn()
        .mockResolvedValueOnce(response({ id: "run-2", status: "queued" }))
        .mockResolvedValueOnce(
          response(
            progress({
              session: session({ state: "implementing", run_id: "run-2" }),
              run: run({ id: "run-2", status: "queued", error: null }),
            }),
          ),
        );
      const subject = createIssueWorkspace(
        { request: request as typeof fetch },
        {
          session: session({ state: "failed", run_id: "run-1" }),
          progress: progress(),
        },
      );

      if (action === "resume") await subject.resumeRun("run-1");
      else await subject.restartRun("run-1");

      const calls = request.mock.calls as unknown as Array<[string, RequestInit]>;
      expect(calls[0]?.[0]).toBe(`/api/automation-runs/run-1/${action}`);
      expect(calls[0]?.[1]).toMatchObject({ method: "POST" });
      expect(calls[1]?.[0]).toBe(
        "/api/issue-workspace/sessions/session-1/progress",
      );
      expect(subject.snapshot().progress?.run?.id).toBe("run-2");
      expect(subject.snapshot().resumingRun).toBe(false);
      expect(subject.snapshot().restartingRun).toBe(false);
    }
  });

  it("keeps a resume rejection visible and reloads persisted lost flags", async () => {
    const request = vi
      .fn()
      .mockResolvedValueOnce(
        response({ detail: "Resume is unavailable: Automation checkout is unavailable. Use Restart." }, 400),
      )
      .mockResolvedValueOnce(
        response(
          progress({
            run: run({
              error: "Resume is unavailable: Automation checkout is unavailable. Use Restart.",
            }),
          }),
        ),
      );
    const subject = createIssueWorkspace(
      { request: request as typeof fetch },
      {
        session: session({ state: "failed", run_id: "run-1" }),
        progress: progress({ run: run({ checkout_survived: null, conversation_survived: null }) }),
      },
    );

    await subject.resumeRun("run-1");

    expect(subject.snapshot().implementationError).toContain("Resume is unavailable");
    expect(subject.snapshot().progress?.run?.checkout_survived).toBe(false);
    expect(subject.snapshot().resumingRun).toBe(false);
  });
});

describe("Issue recovery UI", () => {
  it("surfaces lost checkout/conversation and explicit Restart verification on a failed session", () => {
    const html = renderWithDashboard(
      <IssueWorkspacePage repo="org/repo" number={4} />,
      createDashboard({
        initial: {
          issueWorkspace: {
            repo: "org/repo",
            number: 4,
            issue,
            session: session({
              state: "failed",
              error: "The saved verification workspace is unavailable; Restart rebuilds it.",
              checkout_survived: false,
              conversation_survived: false,
              artifact_path: "/data/automations/runs/session-1/artifacts/result.bundle",
              abandoned_at: "2026-12-07T03:05:00Z",
            }),
          },
          automations,
        },
      }),
    );

    expect(html).toContain("Review failed");
    expect(html).toContain("Restart verification");
    expect(html).toContain("Verification runtime recovery");
    expect(html).toContain("Checkout: lost · T3 conversation: lost");
    expect(html).toContain("Preserved host bundle");
    expect(html).toContain("marked abandoned");
    expect(html).toContain("The saved verification workspace is unavailable");
  });

  it("shows an honest new session notice when previous verification history was lost", () => {
    const html = renderWithDashboard(
      <IssueWorkspacePage repo="org/repo" number={4} />,
      createDashboard({
        initial: {
          issueWorkspace: {
            repo: "org/repo",
            number: 4,
            issue,
            session: session({
              id: "session-2",
              state: "queued",
              previous_session_id: "session-old",
              history_lost: true,
              error:
                "Previous verification history (session session-old) was lost and could not be rebuilt.",
              checkout_survived: false,
              conversation_survived: false,
            }),
          },
          automations,
        },
      }),
    );

    expect(html).toContain("Previous history lost");
    expect(html).toContain("session-old");
    expect(html).toContain("was lost and could not be rebuilt");
    expect(html).toContain("new session without its earlier rounds or findings");
  });

  it("surfaces interrupted implementation survival facts with Resume and Restart controls", () => {
    const html = renderWithDashboard(
      <IssueWorkspacePage repo="org/repo" number={4} />,
      createDashboard({
        initial: {
          issueWorkspace: {
            repo: "org/repo",
            number: 4,
            issue,
            session: session({ state: "failed", run_id: "run-1" }),
            progress: progress(),
          },
          automations,
        },
      }),
    );

    expect(html).toContain("Implementation interrupted");
    expect(html).toContain("Resume is unavailable");
    expect(html).toContain("Runtime survival and recovery");
    expect(html).toContain("Checkout: lost · T3 conversation: survived");
    expect(html).toContain("Preserved host bundle");
    expect(html).toContain("Run recovery controls");
    expect(html).toContain(">Resume<");
    expect(html).toContain(">Restart<");
    expect(html).toContain("marked abandoned");
  });

  it("keeps comment-only recovery explicit and offers explicit Restart on partial runs", () => {
    const partial = run({
      status: "partial",
      pr_url: "https://github.com/org/repo/pull/9",
      comment_state: "needs_verification",
      failed_stage: "commenting",
      error: "The pull request was published, but the completion comment was not confirmed.",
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
          automations,
        },
      }),
    );

    expect(html).toContain("Resume completion comment");
    expect(html).toContain(">Restart<");
    expect(html).toContain("never reruns implementation");
  });

  it("shows survival state and preserved bundle in the Runs list", () => {
    const html = renderWithDashboard(
      <AutomationRunsPage />,
      createDashboard({
        initial: {
          automations: {
            runs: [
              {
                id: "run-1",
                task_id: "task-1",
                task_revision: 1,
                source: "manual",
                status: "interrupted",
                error: "Resume is unavailable",
                checkout_survived: false,
                conversation_survived: true,
                artifact_path: "/data/automations/runs/run-1/artifacts/result.bundle",
              },
            ],
          },
        },
      }),
    );

    expect(html).toContain("Interrupted");
    expect(html).toContain("Checkout: lost · T3 conversation: survived");
    expect(html).toContain("Preserved host bundle");
    expect(html).toContain("Resume is unavailable");
  });
});
