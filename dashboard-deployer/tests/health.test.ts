import { afterEach, describe, expect, it, vi } from "vitest";
import { GET as readHealth } from "../app/api/health/route";

// The release writes FACTORY_DEPLOYER_VERCEL_FINGERPRINT to this project (issue #946; ADR 0215).
describe("health route deployer fingerprint", () => {
  afterEach(() => {
    vi.unstubAllEnvs();
  });

  it("reports the marker the release writes to FACTORY_DEPLOYER_VERCEL_FINGERPRINT", async () => {
    vi.stubEnv("FACTORY_DEPLOYER_VERCEL_FINGERPRINT", "e".repeat(64));

    const body = await (await readHealth()).json();

    expect(body.deployer_fingerprint).toBe("e".repeat(64));
  });

  it("reports null for the empty marker an unmarked release writes", async () => {
    vi.stubEnv("FACTORY_DEPLOYER_VERCEL_FINGERPRINT", "");

    const body = await (await readHealth()).json();

    expect(body.deployer_fingerprint).toBeNull();
  });
});
