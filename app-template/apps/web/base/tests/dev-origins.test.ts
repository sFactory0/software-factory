import { afterEach, describe, expect, it, vi } from "vitest";
import { parseAllowedDevOrigins } from "../lib/dev-origins";

async function configFor(value: string | undefined) {
  vi.resetModules();
  if (value === undefined) delete process.env.NEXT_ALLOWED_DEV_ORIGINS;
  else process.env.NEXT_ALLOWED_DEV_ORIGINS = value;
  return (await import("../next.config")).default;
}

afterEach(() => {
  delete process.env.NEXT_ALLOWED_DEV_ORIGINS;
  vi.resetModules();
});

describe("parseAllowedDevOrigins", () => {
  it("splits, trims and drops blank entries", () => {
    expect(parseAllowedDevOrigins(" local-origin.dev, *.tunnel.example.com ,, ")).toEqual([
      "local-origin.dev",
      "*.tunnel.example.com",
    ]);
  });

  it("returns no origins for an unset or blank value", () => {
    expect(parseAllowedDevOrigins(undefined)).toEqual([]);
    expect(parseAllowedDevOrigins("  ,  ")).toEqual([]);
  });
});

describe("next.config allowedDevOrigins", () => {
  it("carries the configured origins into the Next config", async () => {
    const config = await configFor("local-origin.dev, *.tunnel.example.com");
    expect(config.allowedDevOrigins).toEqual([
      "local-origin.dev",
      "*.tunnel.example.com",
    ]);
  });

  it("carries no origins when the variable is unset or empty", async () => {
    expect((await configFor(undefined)).allowedDevOrigins).toEqual([]);
    expect((await configFor("")).allowedDevOrigins).toEqual([]);
  });
});
