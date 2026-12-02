import { afterEach, describe, expect, it, vi } from "vitest";
import type { FactorySettingsView, RepositoryCatalogCache } from "@dashboard/types";
import { createFactorySettings } from "@/lib/dashboard/factory-settings";
import { deferred } from "./support/render";

const option = (id: string, patch: Record<string, unknown> = {}) => ({
  id,
  provider: "codex",
  model: id,
  label: `Label ${id}`,
  is_default: false,
  thought_levels: [],
  issues_ready: true,
  issues_detail: "ready",
  ...patch,
});
const settings = (patch: Partial<FactorySettingsView> = {}): FactorySettingsView => ({
  writing_model: "codex-luna",
  default_repository: "sFactory0/software-factory",
  org: "sFactory0",
  updated_at: "2026-11-30T10:00:00Z",
  work_on_issues_template: "Work on these:\n{{issues}}",
  work_on_issues_default: "Default:\n{{issues}}",
  issue_improvement_prompt: "Be terse.",
  issue_improvement_default: "Default prompt.",
  options: [option("codex-luna"), option("codex-bad", { issues_ready: false, issues_detail: "signed out" })],
  ...patch,
});
const repo = (full_name: string, default_branch = "main") => ({
  full_name,
  name: full_name.split("/")[1],
  owner: full_name.split("/")[0],
  private: false,
  default_branch,
});
const catalog = (repos = [repo("sFactory0/software-factory", "develop"), repo("sFactory0/app")]): RepositoryCatalogCache => ({
  org: "sFactory0",
  refreshed_at: "2026-11-30T09:00:00Z",
  repos,
});

function setup(initial = {}) {
  const notify = vi.fn();
  const fs = createFactorySettings({ notify }, initial);
  return { notify, fs };
}

afterEach(() => vi.unstubAllGlobals());

describe("Factory Settings loading", () => {
  it("loads settings and the cached Repository Catalog independently", async () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    vi.stubGlobal("fetch", vi.fn(async (url: string) =>
      url === "/api/settings" ? Response.json(settings()) : new Response("nope", { status: 500 }),
    ));
    const { fs } = setup();
    await fs.load();
    expect(fs.snapshot().settings?.writing_model).toBe("codex-luna");
    expect(fs.snapshot().catalog.repos).toEqual([]);
  });
});

describe("Default Repository preselection", () => {
  it("preselects the repository on its catalog default branch, case-insensitively", () => {
    const { fs } = setup({ settings: settings(), catalog: catalog() });
    expect(fs.defaultSelection()).toEqual({ repo: "sFactory0/software-factory", branch: "develop" });
    const upper = setup({ settings: settings({ default_repository: "SFACTORY0/APP" }), catalog: catalog() });
    expect(upper.fs.defaultSelection()?.branch).toBe("main");
  });

  it("falls back to main before the catalog knows the repository, and to nothing when unset", () => {
    const unknown = setup({ settings: settings({ default_repository: "sFactory0/other" }), catalog: catalog() });
    expect(unknown.fs.defaultSelection()).toEqual({ repo: "sFactory0/other", branch: "main" });
    expect(setup({ settings: settings({ default_repository: null }) }).fs.defaultSelection()).toBeNull();
    expect(setup({ settings: settings({ default_repository: "  " }) }).fs.defaultSelection()).toBeNull();
    expect(setup().fs.defaultSelection()).toBeNull();
  });
});

describe("Repository Catalog refresh", () => {
  it("replaces the catalog, toasts the count, and runs one refresh at a time", async () => {
    const reply = deferred<Response>();
    const fetchMock = vi.fn(() => reply.promise);
    vi.stubGlobal("fetch", fetchMock);
    const { fs, notify } = setup();
    const first = fs.refreshRepositories();
    expect(fs.snapshot().refreshingRepositories).toBe(true);
    await fs.refreshRepositories();
    expect(fetchMock).toHaveBeenCalledTimes(1);

    reply.resolve(Response.json(catalog()));
    await first;
    expect(fs.snapshot()).toMatchObject({ refreshingRepositories: false, catalog: { repos: expect.any(Array) } });
    expect(fs.snapshot().catalog.repos).toHaveLength(2);
    expect(notify).toHaveBeenCalledWith("Loaded 2 repositories.");
  });

  it("keeps the catalog and reports the failure", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Response.json({ detail: "GitHub is unavailable" }, { status: 502 })));
    const { fs, notify } = setup({ catalog: catalog() });
    await fs.refreshRepositories();
    expect(fs.snapshot().catalog.repos).toHaveLength(2);
    expect(notify).toHaveBeenCalledWith("Repo refresh failed: GitHub is unavailable", "error");
    expect(fs.snapshot().refreshingRepositories).toBe(false);
  });
});

describe("saving Factory Settings", () => {
  it("sends the Writing Model and Default Repository, adopts the saved record and confirms", async () => {
    const fetchMock = vi.fn(async (_url: string, init?: RequestInit) => {
      void init;
      return Response.json(settings({ default_repository: null }));
    });
    vi.stubGlobal("fetch", fetchMock);
    const { fs, notify } = setup({ settings: settings() });
    const outcome = await fs.save({ writingModel: "codex-luna", defaultRepository: "" });
    expect(outcome).toEqual({ ok: true });
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/settings");
    expect(init?.method).toBe("PATCH");
    expect(JSON.parse(String(init?.body))).toEqual({ writing_model: "codex-luna", default_repository: null });
    expect(fs.snapshot().settings?.default_repository).toBeNull();
    expect(notify).toHaveBeenCalledWith("Factory Settings saved.", "success");
  });

  it("saves prompts without sending General fields", async () => {
    const fetchMock = vi.fn(async (_url: string, _init?: RequestInit) => { void _url; void _init; return Response.json(settings()); });
    vi.stubGlobal("fetch", fetchMock);
    const { fs } = setup({ settings: settings() });
    await fs.save({ issueImprovementPrompt: "Only this prompt." });
    expect(JSON.parse(String(fetchMock.mock.calls[0][1]?.body))).toEqual({ issue_improvement_prompt: "Only this prompt." });
  });

  it("sends the Work on Issues Template only when the page passes one", async () => {
    const fetchMock = vi.fn(async (_url: string, init?: RequestInit) => {
      void init;
      return Response.json(settings({ work_on_issues_template: "Mine {{issues}}" }));
    });
    vi.stubGlobal("fetch", fetchMock);
    const { fs } = setup({ settings: settings() });
    await fs.save({ writingModel: "codex-luna", defaultRepository: "", workOnIssuesTemplate: "Mine {{issues}}" });
    expect(JSON.parse(String(fetchMock.mock.calls[0][1]?.body))).toEqual({
      writing_model: "codex-luna",
      default_repository: null,
      work_on_issues_template: "Mine {{issues}}",
    });
    expect(fs.snapshot().settings?.work_on_issues_template).toBe("Mine {{issues}}");
  });

  it("sends the Issue Improvement Prompt only when the page passes one", async () => {
    const fetchMock = vi.fn(async (_url: string, init?: RequestInit) => {
      void init;
      return Response.json(settings({ issue_improvement_prompt: "Mine." }));
    });
    vi.stubGlobal("fetch", fetchMock);
    const { fs } = setup({ settings: settings() });
    await fs.save({ writingModel: "codex-luna", defaultRepository: "", issueImprovementPrompt: "Mine." });
    expect(JSON.parse(String(fetchMock.mock.calls[0][1]?.body))).toEqual({
      writing_model: "codex-luna",
      default_repository: null,
      issue_improvement_prompt: "Mine.",
    });
    expect(fs.snapshot().settings?.issue_improvement_prompt).toBe("Mine.");
  });

  it("warns, without failing, when the saved model cannot draft Scratchpad Issues yet", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Response.json(settings({ writing_model: "codex-bad" }))));
    const { fs, notify } = setup({ settings: settings() });
    expect(await fs.save({ writingModel: "codex-bad", defaultRepository: "x/y" })).toEqual({ ok: true });
    expect(notify).toHaveBeenCalledWith("Saved. Scratchpad Issues cannot use Label codex-bad yet: signed out", "info");
  });

  it("returns the failure and leaves the saved settings alone", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Response.json({ detail: "Unknown Writing Model" }, { status: 422 })));
    const { fs, notify } = setup({ settings: settings() });
    const outcome = await fs.save({ writingModel: "nope", defaultRepository: "" });
    expect(outcome).toEqual({ ok: false, error: "Unknown Writing Model" });
    expect(fs.snapshot().settings?.writing_model).toBe("codex-luna");
    expect(notify).toHaveBeenCalledWith("Saving Factory Settings failed: Unknown Writing Model", "error");
  });

  it("rejects a malformed settings response instead of adopting it", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Response.json({ writing_model: 7 })));
    const { fs } = setup({ settings: settings() });
    expect((await fs.save({ writingModel: "codex-luna", defaultRepository: "" })).ok).toBe(false);
    expect(fs.snapshot().settings?.writing_model).toBe("codex-luna");
  });
});

describe("applying the Writing Model to running sandboxes", () => {
  it("returns each sandbox's result and toasts how many were applied", async () => {
    const results = [
      { sandbox_id: "sb-1", name: "a", status: "applied", detail: "ok" },
      { sandbox_id: "sb-2", name: "b", status: "unreachable", detail: "timeout" },
    ];
    vi.stubGlobal("fetch", vi.fn(async () => Response.json({ results })));
    const { fs, notify } = setup({ settings: settings() });
    const outcome = await fs.applyToRunning();
    expect(outcome.ok && outcome.results).toHaveLength(2);
    expect(notify).toHaveBeenCalledWith("Writing Model applied to 1 of 2 running sandbox(es).");
  });

  it("returns and toasts a failure", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Response.json({ detail: "Backend unavailable" }, { status: 503 })));
    const { fs, notify } = setup({ settings: settings() });
    expect(await fs.applyToRunning()).toEqual({ ok: false, error: "Backend unavailable" });
    expect(notify).toHaveBeenCalledWith("Apply failed: Backend unavailable", "error");
  });
});
