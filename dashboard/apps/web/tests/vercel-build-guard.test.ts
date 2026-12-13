import { describe, expect, it } from "vitest";
import { assertVercelDashboardBuild } from "@/lib/env";

describe("Vercel dashboard build guard", () => {
  it("does nothing for a Factory Host build", () => {
    expect(() => assertVercelDashboardBuild({} as NodeJS.ProcessEnv)).not.toThrow();
    expect(() =>
      assertVercelDashboardBuild({
        NEXT_PUBLIC_FACTORY_HOST_API_ORIGIN: "https://api.example.com",
      } as unknown as NodeJS.ProcessEnv),
    ).not.toThrow();
  });

  it("refuses a Vercel build without the direct host origin", () => {
    expect(() =>
      assertVercelDashboardBuild({ VERCEL: "1" } as unknown as NodeJS.ProcessEnv),
    ).toThrow(/NEXT_PUBLIC_FACTORY_HOST_API_ORIGIN is required/);
  });

  it("accepts one valid host origin on a Vercel build", () => {
    expect(() =>
      assertVercelDashboardBuild({
        VERCEL: "1",
        NEXT_PUBLIC_FACTORY_HOST_API_ORIGIN: "https://api.example.com",
      } as unknown as NodeJS.ProcessEnv),
    ).not.toThrow();
  });

  it("rejects a host value with a path", () => {
    expect(() =>
      assertVercelDashboardBuild({
        VERCEL: "1",
        NEXT_PUBLIC_FACTORY_HOST_API_ORIGIN: "https://api.example.com/path",
      } as unknown as NodeJS.ProcessEnv),
    ).toThrow(/must be one origin/);
  });
});
