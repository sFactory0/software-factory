import { createElement } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ModelFallbackSection } from "../components/settings/model-fallback-section";
import { SettingsDraftsProvider, fallbackPoliciesEqual } from "../components/settings/settings-drafts";
import { createDashboard } from "../lib/dashboard";
import { createModelFallback } from "../lib/dashboard/model-fallback";
import { renderWithDashboard } from "./support/render";

const policy = { enabled: true, rules: [{ provider: "codex", model: "primary", sequence: [
  { provider: "codex", instance_id: "codex", model: "secondary", options: { reasoningEffort: "high" } },
] }] };
const discovery = { environment_id: "environment", server_version: "0.1.11", providers: [], threads: [] };
const response = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status });

afterEach(() => vi.unstubAllGlobals());

describe("Model Fallback module", () => {
  it("saves explicit policy edits through /api/agent-config without applying them to existing conversations", async () => {
    const fetcher = vi.fn(async (url: string, init: RequestInit) => {
      expect(url).toBe("/api/agent-config");
      expect(init.method).toBe("PUT");
      expect(JSON.parse(init.body as string)).toEqual({ sections: { fallback: policy } });
      return response({ document: { fallback: policy } });
    });
    vi.stubGlobal("fetch", fetcher);
    const fallbackModule = createModelFallback(vi.fn());
    await fallbackModule.savePolicy(policy);
    expect(fallbackModule.snapshot().policy).toEqual(policy);
    expect(fetcher).toHaveBeenCalledTimes(1);
  });

  it("drops thread lists from a previous sandbox when requests finish out of order", async () => {
    let finishOld: (result: Response) => void = () => {};
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      if (url === "/api/agent-config") return response({ document: { fallback: policy } });
      if (url.includes("sandbox-old")) return new Promise<Response>(resolve => { finishOld = resolve; });
      return response(discovery);
    }));
    const fallbackModule = createModelFallback(vi.fn());
    const old = fallbackModule.discover("sandbox-old");
    await fallbackModule.discover("sandbox-new");
    finishOld(response({ ...discovery, threads: [{ id: "old-thread" }] }));
    await old;
    expect(fallbackModule.snapshot().discovery?.sandbox_id).toBe("sandbox-new");
    expect(fallbackModule.snapshot().discovery?.threads).toEqual([]);
  });

  it("registers an existing thread with its selected fallback, without launching an app", async () => {
    const calls: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit) => {
      calls.push(url);
      if (url.includes("/t3-threads/")) {
        expect(init.method).toBe("POST");
        expect(JSON.parse(init.body as string)).toEqual({ mode: "default", sequence: [] });
        return response({ app: { app_id: "existing-app" }, created: true });
      }
      return response({ state: null, sequence: [], request: { mode: "default", sequence: [] } });
    }));
    const reload = vi.fn(async () => {});
    const fallbackModule = createModelFallback(reload);
    await fallbackModule.register("sandbox", "thread", { mode: "default", sequence: [] });
    expect(calls).toEqual(["/api/sandboxes/sandbox/t3-threads/thread", "/api/apps/existing-app/fallback"]);
    expect(reload).toHaveBeenCalledOnce();
  });

  it("exposes registration errors instead of claiming success", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => response({ detail: "Conversation is now waiting" }, 409)));
    const reload = vi.fn();
    const fallbackModule = createModelFallback(reload);
    expect(await fallbackModule.register("sandbox", "thread", { mode: "off", sequence: [] })).toBeUndefined();
    expect(fallbackModule.snapshot().error).toBe("Conversation is now waiting");
    expect(reload).not.toHaveBeenCalled();
  });
});

it("offers a saved starting-model rule even when the host launch catalog is older", async () => {
  const { fallbackStartingModels } = await import("../lib/fallback-models");
  const choices = fallbackStartingModels([], policy, []);
  expect(choices.map(c => [c.provider, c.model])).toEqual([["codex", "primary"]]);
});

it("keeps the selected starting model visible when switching sandbox catalogs", async () => {
  const { fallbackStartingModels } = await import("../lib/fallback-models");
  const choices = fallbackStartingModels([], null, [], { provider: "codex", model: "selected-model" });
  expect(choices[0]).toMatchObject({ provider: "codex", model: "selected-model" });
});

it("renders ModelFallbackSection inside SettingsDraftsProvider with Integrations badge and disabled clean Save", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url === "/api/agent-config") return response({ document: { fallback: policy } });
    return response({});
  }));
  const dashboard = createDashboard();
  await dashboard.modelFallback.loadPolicy();
  const html = renderWithDashboard(
    createElement(SettingsDraftsProvider, null, createElement(ModelFallbackSection)),
    dashboard,
  );
  expect(html).toContain('id="settings-model-fallback"');
  expect(html).toContain("Integrations");
  expect(html).toMatch(/id="settings-model-fallback-save-btn"[^>]*disabled=""/);
  expect(fallbackPoliciesEqual(policy, { ...policy })).toBe(true);
  expect(fallbackPoliciesEqual(policy, { ...policy, enabled: false })).toBe(false);
});
