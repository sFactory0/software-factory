import { afterEach, describe, expect, it, vi } from "vitest";
import { GET as readSaved } from "../app/api/commits/route";
import { POST as refreshSaved } from "../app/api/commits/refresh/route";
import { buildCommitPanel, firstLine, formatIst } from "../lib/commit-comparison";
import { gatherDeployerStatus, refreshCommitComparison } from "../lib/control-plane";
import { CommitComparisonSchema, type CommitComparison } from "../lib/deploy-types";

const MAIN = "1".repeat(40);
const OLD = "2".repeat(40);
const ENV = {
  NODE_ENV: "test",
  DEPLOYMENT_BACKEND_URL: "http://deployment-backend-api:8000",
  SANDBOX_CONTROL_PLANE_URL: "http://factory-backend:8000",
  WEB_UI_USERNAME: "admin",
  WEB_UI_PASSWORD: "secret",
  APPS_BASE_DOMAIN: "apps.example.com",
} as NodeJS.ProcessEnv;

function commit(sha: string, message: string, at: string) {
  return { sha, short: sha.slice(0, 7), message, committed_at: at, url: `https://github.com/acme/software-factory/commit/${sha}` };
}

function saved(overrides: Partial<CommitComparison> = {}): CommitComparison {
  return CommitComparisonSchema.parse({
    repository: "acme/software-factory",
    last_success_at: "2026-12-01T10:59:10Z",
    last_attempt_at: "2026-12-01T10:59:10Z",
    main: commit(MAIN, "feat: newest\n\nbody", "2026-12-01T10:59:03Z"),
    deployed: { requested: OLD, dirty: false, commit: commit(OLD, "feat: older", "2026-11-30T20:30:00Z") },
    comparison: { state: "behind", deployed_sha: OLD, main_sha: MAIN, behind_main: 12, ahead_of_main: 0 },
    ...overrides,
  });
}

afterEach(() => vi.unstubAllGlobals());

describe("formatIst", () => {
  it("renders Indian Standard Time regardless of the process timezone", () => {
    expect(formatIst("2026-12-01T10:59:03Z")).toBe("1 Dec 2026, 4:29 PM IST");
    expect(formatIst("2026-11-30T20:30:00Z")).toBe("1 Dec 2026, 2:00 AM IST");
    expect(formatIst("2026-12-01T18:30:00Z")).toBe("2 Dec 2026, 12:00 AM IST");
    expect(formatIst("2026-12-01T10:59:03+05:30")).toBe("1 Dec 2026, 10:59 AM IST");
  });

  it("handles missing and unreadable values", () => {
    expect(formatIst(null)).toBe("—");
    expect(formatIst("not a date")).toBe("not a date");
  });

  it("keeps only the first line of a commit message", () => {
    expect(firstLine("feat: subject\n\nlong body")).toBe("feat: subject");
  });
});

describe("buildCommitPanel", () => {
  it("shows both commits, their IST times, and how far behind main the dashboard is", () => {
    const view = buildCommitPanel({ liveCommit: OLD, liveReachable: true, saved: saved() });
    expect(view.main).toMatchObject({ status: "ready", hash: "1111111", subject: "feat: newest", committedAt: "1 Dec 2026, 4:29 PM IST" });
    expect(view.deployed).toMatchObject({ status: "ready", hash: "2222222", fullHash: OLD, subject: "feat: older", modified: false });
    expect(view.badge).toEqual({ tone: "warn", text: "12 commits behind main" });
    expect(view.lastChecked).toBe("Last checked GitHub: 1 Dec 2026, 4:29 PM IST");
    expect(view.lastFailure).toBeNull();
  });

  it.each([
    [{ state: "up_to_date", behind_main: 0, ahead_of_main: 0 }, "ok", "Up to date"],
    [{ state: "behind", behind_main: 1, ahead_of_main: 0 }, "warn", "1 commit behind main"],
    [{ state: "diverged", behind_main: 5, ahead_of_main: 2 }, "warn", "Diverged: 5 behind, 2 ahead"],
    [{ state: "ahead", behind_main: 0, ahead_of_main: 3 }, "info", "Ahead of main by 3 commits"],
  ] as const)("describes %j as %s %s", (comparison, tone, text) => {
    const view = buildCommitPanel({
      liveCommit: OLD,
      liveReachable: true,
      saved: saved({ comparison: { ...comparison, deployed_sha: OLD, main_sha: MAIN } }),
    });
    expect(view.badge).toEqual({ tone, text });
  });

  it("never shows a stale comparison for a commit that is no longer the live one", () => {
    const newer = "3".repeat(40);
    const view = buildCommitPanel({ liveCommit: newer, liveReachable: true, saved: saved() });
    expect(view.deployed).toMatchObject({ status: "not_checked", hash: "3333333", note: "Not checked for this commit — click Refresh." });
    expect(view.badge).toBeNull();
    expect(view.main.status).toBe("ready");
  });

  it("marks a live label with local modifications and resolves its base commit", () => {
    const view = buildCommitPanel({
      liveCommit: `${OLD.slice(0, 7)}*`,
      liveReachable: true,
      saved: saved({ deployed: { requested: `${OLD.slice(0, 7)}*`, dirty: true, commit: commit(OLD, "feat: older", "2026-11-30T20:30:00Z"), failure: null } }),
    });
    expect(view.deployed).toMatchObject({ status: "ready", hash: "2222222", modified: true });
  });

  it("reports a deployed commit GitHub does not have without hiding main", () => {
    const requested = "deadbee*";
    const view = buildCommitPanel({
      liveCommit: requested,
      liveReachable: true,
      saved: saved({
        deployed: {
          requested,
          dirty: true,
          commit: null,
          failure: { reason: "commit_not_found", message: "The commit was not found on GitHub.", at: "2026-12-01T10:59:10Z", reset_at: null },
        },
        comparison: null,
      }),
    });
    expect(view.deployed).toMatchObject({ status: "unavailable", hash: "deadbee", modified: true, note: "The commit was not found on GitHub." });
    expect(view.main.status).toBe("ready");
    expect(view.badge).toBeNull();
  });

  it("says never checked before the first refresh and still shows the live hash", () => {
    const view = buildCommitPanel({
      liveCommit: OLD,
      liveReachable: true,
      saved: CommitComparisonSchema.parse({ repository: "acme/software-factory" }),
    });
    expect(view.lastChecked).toBe("Never checked — click Refresh.");
    expect(view.deployed).toMatchObject({ status: "not_checked", hash: "2222222", note: "Never checked — click Refresh." });
    expect(view.main).toMatchObject({ status: "not_checked" });
  });

  it("keeps saved data and reports the failed attempt with the reset time in IST", () => {
    const view = buildCommitPanel({
      liveCommit: OLD,
      liveReachable: true,
      saved: saved({
        last_failure: { reason: "rate_limited", message: "GitHub rate limit reached.", at: "2026-12-01T11:30:00Z", reset_at: "2026-12-01T12:00:00Z" },
      }),
    });
    expect(view.lastChecked).toBe("Last checked GitHub: 1 Dec 2026, 4:29 PM IST");
    expect(view.lastFailure).toBe("Latest attempt failed 1 Dec 2026, 5:00 PM IST: GitHub rate limit reached. Try again after 1 Dec 2026, 5:30 PM IST.");
    expect(view.main.status).toBe("ready");
  });

  it("explains an unreachable or silent dashboard", () => {
    expect(buildCommitPanel({ liveCommit: null, liveReachable: false, saved: saved() }).deployed)
      .toMatchObject({ status: "unavailable", note: "The running Factory Dashboard could not be reached." });
    expect(buildCommitPanel({ liveCommit: null, liveReachable: true, saved: saved() }).deployed)
      .toMatchObject({ status: "unavailable", note: "The running Factory Dashboard did not report a commit." });
  });

  it("falls back to unavailable for main when the very first lookup failed", () => {
    const view = buildCommitPanel({
      liveCommit: OLD,
      liveReachable: true,
      saved: CommitComparisonSchema.parse({
        repository: "acme/software-factory",
        last_failure: { reason: "unreachable", message: "GitHub could not be reached (ConnectError).", at: "2026-12-01T11:00:00Z" },
      }),
    });
    expect(view.main).toMatchObject({ status: "unavailable", note: "GitHub could not be reached (ConnectError)." });
    expect(view.lastChecked).toBe("Never checked — click Refresh.");
  });
});

describe("GitHub is contacted only by an explicit refresh", () => {
  function recordingFetch() {
    const calls: { url: string; method: string; body?: string }[] = [];
    const impl = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      calls.push({ url, method: init?.method ?? "GET", body: init?.body as string | undefined });
      if (url.endsWith("/api/health")) return Response.json({ dashboard_commit: `${OLD}` });
      if (url.endsWith("/api/commits/refresh")) return Response.json(saved());
      return Response.json(saved());
    });
    return { calls, impl: impl as unknown as typeof fetch };
  }

  it("serves the saved comparison without any health probe or GitHub call", async () => {
    const { calls, impl } = recordingFetch();
    vi.stubGlobal("fetch", impl);
    vi.stubEnv("DEPLOYMENT_BACKEND_URL", ENV.DEPLOYMENT_BACKEND_URL!);
    vi.stubEnv("WEB_UI_USERNAME", "admin");
    vi.stubEnv("WEB_UI_PASSWORD", "secret");
    const response = await readSaved(new Request("http://localhost/api/commits"));
    expect(response.status).toBe(200);
    expect(calls.map((c) => [c.method, c.url])).toEqual([["GET", "http://deployment-backend-api:8000/api/commits"]]);
  });

  it("loading page status never asks the backend to refresh commits", async () => {
    const { calls, impl } = recordingFetch();
    await gatherDeployerStatus({ fetchImpl: impl, env: ENV });
    expect(calls.some((c) => c.url.includes("/api/commits"))).toBe(false);
    expect(calls.some((c) => c.url.includes("github"))).toBe(false);
  });

  it("refresh reads the live commit server-side and posts it to the backend", async () => {
    const { calls, impl } = recordingFetch();
    const response = await refreshCommitComparison({ fetchImpl: impl, env: ENV });
    expect(response.status).toBe(200);
    expect(calls[0].url).toBe("https://apps.example.com/api/health");
    const post = calls.find((c) => c.url.endsWith("/api/commits/refresh"));
    expect(post).toMatchObject({ method: "POST", url: "http://deployment-backend-api:8000/api/commits/refresh" });
    expect(JSON.parse(post!.body!)).toEqual({ live_commit: OLD });
  });

  it("refresh still looks up main when the dashboard cannot be reached", async () => {
    const calls: string[] = [];
    const impl = (async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      calls.push(url);
      if (url.endsWith("/api/health")) throw new Error("connection refused");
      return Response.json(saved(), { status: init?.method === "POST" ? 200 : 200 });
    }) as typeof fetch;
    const response = await refreshCommitComparison({ fetchImpl: impl, env: ENV });
    expect(response.status).toBe(200);
    expect(calls.at(-1)).toBe("http://deployment-backend-api:8000/api/commits/refresh");
  });

  it("the refresh route is the one that asks the backend to call GitHub", async () => {
    const { calls, impl } = recordingFetch();
    vi.stubGlobal("fetch", impl);
    for (const [key, value] of Object.entries(ENV)) vi.stubEnv(key, value as string);
    const response = await refreshSaved(new Request("http://localhost/api/commits/refresh", { method: "POST" }));
    expect(response.status).toBe(200);
    expect(calls.filter((c) => c.method === "POST").map((c) => c.url)).toEqual([
      "http://deployment-backend-api:8000/api/commits/refresh",
    ]);
  });
});
