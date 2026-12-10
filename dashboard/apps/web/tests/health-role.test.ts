import { afterEach, describe, expect, it, vi } from "vitest";

import { GET } from "@/app/api/health/route";

afterEach(() => vi.unstubAllEnvs());

describe("Factory health instance role", () => {
  it("reports the Staging Factory role from FACTORY_INSTANCE_ROLE", async () => {
    vi.stubEnv("FACTORY_INSTANCE_ROLE", "staging");
    const body = await (await GET()).json();
    expect(body.instance_role).toBe("staging");
  });

  it("defaults an unset role to live", async () => {
    vi.stubEnv("FACTORY_INSTANCE_ROLE", "");
    const body = await (await GET()).json();
    expect(body.instance_role).toBe("live");
  });
});
