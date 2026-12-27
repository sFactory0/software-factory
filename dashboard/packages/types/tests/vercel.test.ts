import { describe, expect, it } from "vitest";
import { VercelConnectionSchema, VercelUsageSchema } from "../src/index";

describe("Vercel contracts", () => {
  it("parses a connection and usage without requiring a token field", () => {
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

    const usage = VercelUsageSchema.parse({ available: true, scope: "team" });
    expect(usage.available).toBe(true);
  });
});
