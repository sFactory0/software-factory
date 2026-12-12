import { describe, expect, it } from "vitest";
import { ProjectDetailSchema, VercelConnectionSchema, VercelHostingSchema } from "../src/index";

describe("Vercel Hosting contracts", () => {
  it("parses a connection and a link without requiring a token field", () => {
    const connection = VercelConnectionSchema.parse({
      connected: true,
      account: { id: "user_1", name: "Operator", email: "op@example.test" },
      team: { id: "team_1", slug: "acme", name: "Acme" },
      teams: [{ id: "team_1", slug: "acme", name: "Acme" }],
      attempt: null,
      error: null,
    });
    expect(connection.connected).toBe(true);
    expect(connection.team?.slug).toBe("acme");

    const hosting = VercelHostingSchema.parse({
      repo: "my-app",
      linked: true,
      connected: true,
      project: {
        project_id: "prj_1",
        project_name: "my-app",
        repo_id: "123456789",
        team_id: "team_1",
        team_slug: "acme",
        branch: "main",
        automatic_deployments: false,
        linked_at: "2026-12-12T00:00:00Z",
      },
      latest: {
        id: "dpl_1",
        commit: "a".repeat(40),
        url: "https://my-app-abc.vercel.app",
        state: "READY",
        target: "production",
        error: null,
        created_at: "2026-12-12T00:00:00Z",
        updated_at: "2026-12-12T00:01:00Z",
      },
      warning: null,
    });
    expect(hosting.latest?.state).toBe("READY");
    expect(hosting.project?.automatic_deployments).toBe(false);
  });

  it("accepts the hosting field on a Project Detail response", () => {
    const detail = ProjectDetailSchema.parse({
      repo: "my-app",
      features: [],
      provision_readiness: { ready: true, missing: [] },
      environments: [],
      vercel: { repo: "my-app", linked: false, connected: false, latest: null, warning: null },
    });
    expect(detail.vercel?.linked).toBe(false);
  });
});
