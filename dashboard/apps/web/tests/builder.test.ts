import { afterEach, describe, expect, it, vi } from "vitest";
import type { ModelChoice } from "@dashboard/types";
import { createBuilder, type BuilderDraftState, type BuilderState } from "@/lib/dashboard/builder";
import { deferred } from "./support/render";

const model = (provider: string, name: string, extra: Partial<ModelChoice> = {}): ModelChoice => ({
  provider,
  model: name,
  label: `${provider} ${name}`,
  is_default: false,
  thought_levels: [],
  ...extra,
});

function setup({
  initial = {} as Partial<BuilderState>,
  selection = null as { repo: string; branch: string } | null,
  profile = "all",
} = {}) {
  const inventory = { reloadSilently: vi.fn(async () => undefined), snapshot: () => ({ sandboxes: [], apps: [] }) as never };
  const notify = vi.fn();
  const confirm = vi.fn(async () => true);
  const browser = { setLaunchId: vi.fn() };
  const defaults = { selection };
  const builder = createBuilder(
    {
      inventory,
      profile: { current: () => profile },
      defaultRepository: { defaultSelection: () => defaults.selection },
      notify,
      confirm,
      browser,
    },
    initial,
  );
  const draft = () => builder.snapshot().draft;
  return { builder, inventory, notify, confirm, browser, defaults, draft };
}

const draftWith = (patch: Partial<BuilderDraftState>) => ({ ...setup().draft(), ...patch });

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("Builder draft rules", () => {
  it("starts as a new Next.js app with Web App unchecked and Grill with Docs checked", () => {
    expect(setup().draft()).toMatchObject({
      repo: null,
      template: "nextjs",
      web_app: false,
      grill_with_docs: true,
      mobile_app: false,
      vm: true,
      memory: 1,
      provider: "antigravity",
    });
  });

  it("selecting a repository replaces new-app mode and takes its catalog default branch", () => {
    const { builder, draft } = setup({ initial: { draft: draftWith({ mobile_app: true }) } });
    builder.toggleRepository({ full_name: "sFactory0/app", default_branch: "develop" });
    expect(draft()).toMatchObject({ repo: "sFactory0/app", branch: "develop", web_app: false, mobile_app: false });
    builder.toggleRepository({ full_name: "sFactory0/other", default_branch: null });
    expect(draft()).toMatchObject({ repo: "sFactory0/other", branch: "main" });
  });

  it("selecting the repository again returns to new-app mode, with Web App unchecked", () => {
    const { builder, draft } = setup();
    builder.toggleRepository({ full_name: "sFactory0/app", default_branch: "main" });
    builder.toggleRepository({ full_name: "sFactory0/app", default_branch: "main" });
    expect(draft()).toMatchObject({ repo: null, branch: "", web_app: false });

    builder.selectTemplate("blank");
    builder.toggleRepository({ full_name: "sFactory0/app" });
    builder.clearRepository();
    expect(draft()).toMatchObject({ repo: null, web_app: false });
  });

  it("uses a typed repository, keeping a branch already entered and ignoring blank input", () => {
    const { builder, draft } = setup();
    expect(builder.selectCustomRepository("   ")).toBe(false);
    expect(draft().repo).toBeNull();
    expect(builder.selectCustomRepository("  someone/else ")).toBe(true);
    expect(draft()).toMatchObject({ repo: "someone/else", branch: "main", web_app: false });
    builder.update({ branch: "feature" });
    builder.selectCustomRepository("someone/other");
    expect(draft().branch).toBe("feature");
  });

  it("choosing a model resets thinking to that model's default, or to none", () => {
    const { builder, draft } = setup();
    builder.selectModel(model("codex", "gpt-6", { thought_levels: [{ id: "low", label: "Low" }], default_thought_level: "low" }));
    expect(draft()).toMatchObject({ provider: "codex", model: "gpt-6", thought_level: "low" });
    builder.selectModel(model("claude", "opus"));
    expect(draft()).toMatchObject({ provider: "claude", model: "opus", thought_level: "" });
  });

  it("switching template never ticks Web App, and blank also turns the mobile flavour off", () => {
    const { builder, draft } = setup({ initial: { draft: draftWith({ mobile_app: true, web_app: true }) } });
    builder.selectTemplate("nextjs");
    expect(draft()).toMatchObject({ template: "nextjs", web_app: false, mobile_app: true });
    builder.selectTemplate("blank");
    expect(draft()).toMatchObject({ template: "blank", web_app: false, mobile_app: false });
  });

  it("the VM switch carries its memory, and the XFCE desktop forces a VM", () => {
    const { builder, draft } = setup({ initial: { draft: draftWith({ memory: 4 }) } });
    builder.setVm(false);
    expect(draft()).toMatchObject({ vm: false, memory: null });
    builder.setVm(true);
    expect(draft()).toMatchObject({ vm: true, memory: 1 });

    builder.setVm(false);
    builder.setXfce(true);
    expect(draft()).toMatchObject({ xfce: true, vm: true, memory: 1 });
    builder.setXfce(false);
    expect(draft()).toMatchObject({ xfce: false, vm: true });
  });

  it("replaces the prompt with a loaded note and updates independent fields", () => {
    const { builder, draft } = setup();
    builder.loadPrompt("from a note");
    builder.update({ name: "My app", testing: true });
    expect(draft()).toMatchObject({ prompt: "from a note", name: "My app", testing: true });
  });
});

describe("models and the Default Repository", () => {
  it("makes the default model the selected one and keeps a thinking level that is still valid", async () => {
    const items = [
      model("codex", "a"),
      model("antigravity", "gemini-4-hydrogen", { is_default: true, default_thought_level: "high", thought_levels: [{ id: "high", label: "High" }] }),
    ];
    vi.stubGlobal("fetch", vi.fn(async () => Response.json(items)));
    const { builder, draft } = setup({ initial: { draft: draftWith({ thought_level: "medium" }) } });
    await builder.loadModels();
    expect(builder.snapshot().models).toHaveLength(2);
    expect(draft()).toMatchObject({ provider: "antigravity", model: "gemini-4-hydrogen", thought_level: "medium" });

    const other = setup();
    vi.stubGlobal("fetch", vi.fn(async () => Response.json([model("codex", "a", { is_default: true, default_thought_level: "low" })])));
    await other.builder.loadModels();
    expect(other.draft()).toMatchObject({ provider: "codex", model: "a", thought_level: "low" });
  });

  it("keeps the built-in model when none can be loaded", async () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    vi.stubGlobal("fetch", vi.fn(async () => Response.json([])));
    const { builder } = setup();
    await builder.loadModels();
    expect(builder.snapshot().models).toHaveLength(1);
    vi.stubGlobal("fetch", vi.fn(async () => { throw new Error("offline"); }));
    await builder.loadModels();
    expect(builder.snapshot().models).toHaveLength(1);
  });

  it("starts on the Default Repository, but never replaces a repository already chosen", () => {
    const selection = { repo: "sFactory0/software-factory", branch: "develop" };
    const fresh = setup({ selection });
    fresh.builder.preselectDefaultRepository();
    expect(fresh.draft()).toMatchObject(selection);

    const chosen = setup({ selection, initial: { draft: draftWith({ repo: "mine/own", branch: "x" }) } });
    chosen.builder.preselectDefaultRepository();
    expect(chosen.draft()).toMatchObject({ repo: "mine/own", branch: "x" });

    const none = setup();
    none.builder.preselectDefaultRepository();
    expect(none.draft().repo).toBeNull();
  });
});

function launchBackend(launchStatus = "failed") {
  const calls: { url: string; init?: RequestInit }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url, init });
    if (url === "/api/apps") return Response.json({ request_id: "req-1" });
    if (url.endsWith("/relaunch") || url.includes("/relaunch?")) return Response.json({ request_id: "req-2" });
    if (url.startsWith("/api/launches/")) {
      return Response.json({
        request: { request_id: url.split("/").pop(), app_id: "a", kind: "create", status: launchStatus, current_label: launchStatus, steps: [], logs: [], created_at: "t", updated_at: "t" },
        app: null,
      });
    }
    return Response.json({});
  }));
  return calls;
}

describe("launching", () => {
  it("does nothing for an empty draft or one that is already submitting", async () => {
    const calls = launchBackend();
    const empty = setup();
    await empty.builder.submit();
    const busy = setup({ initial: { submitting: true, draft: draftWith({ prompt: "build it" }) } });
    await busy.builder.submit();
    expect(calls).toHaveLength(0);
  });

  it("sends a cleaned request for a prompt, then resets the draft to the Default Repository and follows the launch", async () => {
    const calls = launchBackend("failed");
    const { builder, inventory, browser, draft } = setup({
      profile: "alpha",
      selection: { repo: "sFactory0/software-factory", branch: "develop" },
      initial: { draft: draftWith({ prompt: "  make a todo app  ", name: " Todo ", vm: false, memory: 4, mobile_app: true, t3_ssh_host: "  ", xfce_password: "" }) },
    });
    await builder.submit();

    const body = JSON.parse(String(calls.find((c) => c.url === "/api/apps")?.init?.body));
    expect(body).toMatchObject({
      prompt: "make a todo app",
      name: "Todo",
      repo: null,
      branch: null,
      vm: false,
      memory: null,
      mobile_app: true,
      react_native: true,
      t3_ssh_host: null,
      xfce_password: null,
      t3_usage_volume: "t3code-usage-v1",
      profile: "alpha",
    });
    expect(draft()).toMatchObject({ prompt: "", name: "", repo: "sFactory0/software-factory", branch: "develop", web_app: false, grill_with_docs: true });
    expect(browser.setLaunchId).toHaveBeenCalledWith("req-1");
    expect(inventory.reloadSilently).toHaveBeenCalled();
    expect(builder.snapshot()).toMatchObject({ submitting: false, activeLaunch: { request: { status: "failed" } } });
  });

  it("sends Web App and Grill with Docs exactly as chosen", async () => {
    const calls = launchBackend("failed");
    const posted = async (patch: Partial<BuilderDraftState>) => {
      const { builder } = setup({ initial: { draft: draftWith({ prompt: "go", ...patch }) } });
      await builder.submit();
      return JSON.parse(String(calls.filter((c) => c.url === "/api/apps").at(-1)?.init?.body));
    };
    expect(await posted({})).toMatchObject({ web_app: false, grill_with_docs: true });
    expect(await posted({ web_app: true, grill_with_docs: false })).toMatchObject({ web_app: true, grill_with_docs: false });
  });

  it("launches an existing repository on its branch, and the draft's profile beats the selected one", async () => {
    const calls = launchBackend();
    const { builder } = setup({
      profile: "alpha",
      initial: { draft: draftWith({ repo: " sFactory0/app ", branch: " dev ", mobile_app: true, vm: false, xfce: true, profile: "beta" }) },
    });
    await builder.submit();
    const body = JSON.parse(String(calls.find((c) => c.url === "/api/apps")?.init?.body));
    expect(body).toMatchObject({ repo: "sFactory0/app", branch: "dev", mobile_app: false, vm: true, memory: 1, profile: "beta" });
  });

  it("reports a failed launch and keeps the draft so nothing typed is lost", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Response.json({ detail: "Quota exhausted" }, { status: 429 })));
    const { builder, notify, draft } = setup({ initial: { draft: draftWith({ prompt: "keep me" }) } });
    await builder.submit();
    expect(notify).toHaveBeenCalledWith("Launch failed: Quota exhausted", "error");
    expect(draft().prompt).toBe("keep me");
    expect(builder.snapshot().submitting).toBe(false);
  });

  it("shows submitting while the request is in flight and ignores a second submit", async () => {
    const reply = deferred<Response>();
    const fetchMock = vi.fn(() => reply.promise);
    vi.stubGlobal("fetch", fetchMock);
    const { builder } = setup({ initial: { draft: draftWith({ prompt: "go" }) } });
    const first = builder.submit();
    expect(builder.snapshot().submitting).toBe(true);
    await builder.submit();
    expect(fetchMock).toHaveBeenCalledTimes(1);
    reply.resolve(Response.json({ detail: "no" }, { status: 400 }));
    await first;
  });

  it("relaunches or resumes a Builder Workspace, then follows the new launch", async () => {
    const calls = launchBackend();
    const { builder, inventory, browser } = setup();
    await builder.relaunch({ app_id: "app 1" });
    await builder.relaunch({ app_id: "app-1" }, { resume: true });
    expect(calls.map((c) => c.url).filter((u) => u.includes("relaunch"))).toEqual([
      "/api/apps/app%201/relaunch",
      "/api/apps/app-1/relaunch?resume=true",
    ]);
    expect(inventory.reloadSilently).toHaveBeenCalled();
    expect(browser.setLaunchId).toHaveBeenCalledWith("req-2");
  });

  it("reports a failed relaunch", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Response.json({ detail: "Sandbox gone" }, { status: 404 })));
    const { builder, notify } = setup();
    await builder.relaunch({ app_id: "app-1" });
    expect(notify).toHaveBeenCalledWith("Relaunch failed: Sandbox gone", "error");
  });
});

describe("following a launch", () => {
  it("publishes progress, refreshes inventory when it ends, and can be dismissed", async () => {
    launchBackend("failed");
    const { builder, inventory, browser } = setup();
    await builder.track("req-9");
    expect(builder.snapshot().activeLaunch?.request.request_id).toBe("req-9");
    expect(inventory.reloadSilently).toHaveBeenCalledTimes(1);

    builder.dismissLaunch();
    expect(builder.snapshot().activeLaunch).toBeNull();
    expect(browser.setLaunchId).toHaveBeenLastCalledWith(null);
  });

  it("shows a ready launch without opening anything, and stops carrying it in the URL", async () => {
    launchBackend("ready");
    const { builder, browser, inventory } = setup();
    await builder.track("req-9");
    expect(builder.snapshot().activeLaunch?.request.status).toBe("ready");
    expect(inventory.reloadSilently).toHaveBeenCalledTimes(1);
    expect(browser.setLaunchId).toHaveBeenLastCalledWith(null);
  });

  it("stops following when the module is stopped", async () => {
    vi.useFakeTimers();
    const calls = launchBackend("queued");
    const { builder } = setup();
    const stop = builder.start();
    await builder.track("req-9");
    expect(calls).toHaveLength(1);
    stop();
    await vi.advanceTimersByTimeAsync(10_000);
    expect(calls).toHaveLength(1);
  });
});

describe("Builder: handing over selected issues (ADR 0123)", () => {
  const work = {
    repo: "sFactory0/app",
    branch: "develop",
    prompt: "Work on:\n- #12 Crash — https://github.com/sFactory0/app/issues/12",
    name: "Issues #12",
  };

  it("fills repository, branch, prompt and name, and turns Web App and Grill with Docs off so the prompt is all that is sent", async () => {
    const { builder, confirm, draft } = setup({ initial: { draft: draftWith({ web_app: true, grill_with_docs: true }) } });
    expect(await builder.loadIssueWork(work)).toBe(true);
    expect(confirm).not.toHaveBeenCalled();
    expect(draft()).toMatchObject({
      repo: "sFactory0/app",
      branch: "develop",
      prompt: work.prompt,
      name: "Issues #12",
      web_app: false,
      grill_with_docs: false,
      mobile_app: false,
    });
  });

  it("keeps the model and sandbox features as last used", async () => {
    const { builder, draft } = setup({
      initial: { draft: draftWith({ provider: "codex", model: "gpt-6", vm: false, browser: true }) },
    });
    await builder.loadIssueWork(work);
    expect(draft()).toMatchObject({ provider: "codex", model: "gpt-6", vm: false, browser: true });
  });

  it("asks before replacing a different prompt and changes nothing when declined", async () => {
    const { builder, confirm, draft } = setup({ initial: { draft: draftWith({ prompt: "my own idea" }) } });
    confirm.mockResolvedValueOnce(false);
    expect(await builder.loadIssueWork(work)).toBe(false);
    expect(confirm).toHaveBeenCalledWith(expect.objectContaining({ title: "Replace Builder prompt?" }));
    expect(draft()).toMatchObject({ prompt: "my own idea", repo: null });
    expect(await builder.loadIssueWork(work)).toBe(true);
    expect(draft().prompt).toBe(work.prompt);
  });

  it("does not ask when the prompt is already the same", async () => {
    const { builder, confirm } = setup({ initial: { draft: draftWith({ prompt: work.prompt }) } });
    expect(await builder.loadIssueWork(work)).toBe(true);
    expect(confirm).not.toHaveBeenCalled();
  });
});
