import { afterEach, describe, expect, it, vi } from "vitest";

import { GET } from "@/app/api/health/route";

afterEach(() => vi.unstubAllEnvs());

describe("Factory health instance role", () => {
  it("reports the Staging Factory role from FACTORY_INSTANCE_ROLE", async () => {
    vi.stubEnv("FACTORY_INSTANCE_ROLE", "staging");
    const response = await GET();
    expect(response.status).toBe(200);
    expect((await response.json()).instance_role).toBe("staging");
  });

  it("reports the Live Factory role only when it is set explicitly", async () => {
    vi.stubEnv("FACTORY_INSTANCE_ROLE", "live");
    const response = await GET();
    expect(response.status).toBe(200);
    expect((await response.json()).instance_role).toBe("live");
  });

  it("fails closed when the role is unset: an error with no claimed role", async () => {
    vi.stubEnv("FACTORY_INSTANCE_ROLE", "");
    const response = await GET();
    const body = await response.json();
    expect(response.status).toBe(503);
    expect(body.status).toBe("error");
    expect(body).not.toHaveProperty("instance_role");
  });

  it("fails closed on an unrecognized role instead of mapping it to live", async () => {
    vi.stubEnv("FACTORY_INSTANCE_ROLE", "prod");
    const response = await GET();
    const body = await response.json();
    expect(response.status).toBe(503);
    expect(body).not.toHaveProperty("instance_role");
  });
});
