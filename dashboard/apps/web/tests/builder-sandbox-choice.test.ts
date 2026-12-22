import { afterEach, describe, expect, it, vi } from "vitest";
import type { FactoryAppView, SandboxSummary } from "@dashboard/types";
import { createBuilder, type BuilderDraftState, type BuilderState } from "@/lib/dashboard/builder";
import { initialDraft } from "@/lib/dashboard/builder/draft";
import { createModelCatalog } from "@/lib/dashboard/launches";
import { launchRequestBody } from "@/lib/dashboard/builder/launch-request";
import {
  eligibleSandboxes,
  lastUsedSandboxId,
  requirementsFor,
  resolveChoice,
} from "@/lib/dashboard/builder/sandbox-choice";

const features = (patch: Record<string, unknown> = {}) => ({
  sandbox_id: "sb-1",
  profile: null,
  testing: false,
  origin: "sandboxes",
  status: "ready",
  t3: true,
  vm: true,
  react_native: false,
  xfce: false,
  modal: true,
  sops: true,
  created_at: "2026-11-30T10:00:00+00:00",
  updated_at: "2026-11-30T10:00:00+00:00",
  ...patch,
});

const sandbox = (id: string, patch: Omit<Partial<SandboxSummary>, "features"> & { features?: Record<string, unknown> | null } = {}) =>
  ({
    id,
    running: true,
    booting: false,
    workspace_count: 0,
    ...patch,
    features: patch.features === null ? null : features({ sandbox_id: id, ...patch.features }),
  }) as SandboxSummary;

const app = (id: string, createdAt: string, patch: Partial<FactoryAppView> = {}) =>
  ({ app_id: id, created_at: createdAt, ...patch }) as FactoryAppView;

const draftWith = (patch: Partial<BuilderDraftState>): BuilderDraftState => ({ ...initialDraft(), ...patch });
const required = (patch: Partial<BuilderDraftState> = {}, selected = "all") =>
  requirementsFor(launchRequestBody(draftWith(patch), selected));

afterEach(() => vi.unstubAllGlobals());

describe("what the Builder requires of a sandbox", () => {
  it("does not send retired T3 or browser controls in the launch request", () => {
    const body = launchRequestBody(draftWith({}), "all");
    for (const field of ["t3", "no_t3_persist", "t3_usage_volume", "t3_port", "t3_ssh_host", "browser"]) {
      expect(body).not.toHaveProperty(field);
    }
  });

  it("is the default selection: a VM with Modal and SOPS", () => {
    expect(required()).toEqual({
      profile: null, testing: false, vm: true, react_native: false, xfce: false,
      modal: true, sops: true,
    });
  });

  it("folds XFCE into the VM and a new mobile app into React Native, as the backend does", () => {
    expect(required({ xfce: true, vm: false })).toMatchObject({ vm: true, xfce: true });
    expect(required({ mobile_app: true })).toMatchObject({ react_native: true });
    expect(required({ mobile_app: true, repo: "org/app" })).toMatchObject({ react_native: false });
  });

  it("takes the Modal Profile from the draft, else from the selected profile unless that is all", () => {
    expect(required({}, "alpha").profile).toBe("alpha");
    expect(required({ profile: "beta" }, "alpha").profile).toBe("beta");
    expect(required({}, "all").profile).toBeNull();
  });

});

describe("which sandboxes the Builder offers", () => {
  it("offers running sandboxes whose features cover the selection, including ones with more", () => {
    const offered = eligibleSandboxes(
      [sandbox("sb-plain"), sandbox("sb-rich", { features: { react_native: true, xfce: true } })],
      required(),
    );
    expect(offered.map((s) => s.id)).toEqual(["sb-plain", "sb-rich"]);
  });

  it("hides a sandbox lacking a selected feature, with no record, without T3, or not running", () => {
    const hidden = [
      sandbox("sb-no-rn"),
      sandbox("sb-unknown", { features: null }),
      sandbox("sb-no-t3", { features: { t3: false } }),
      sandbox("sb-legacy-t3-unknown", { features: { t3: undefined } }),
      sandbox("sb-exited", { running: false }),
    ];
    expect(eligibleSandboxes(hidden, required({ mobile_app: true }))).toEqual([]);
    expect(eligibleSandboxes(hidden, required()).map((s) => s.id)).toEqual(["sb-no-rn"]);
  });

  it("requires the Modal Profile and testing mode to match exactly", () => {
    const list = [sandbox("sb-alpha", { features: { profile: "alpha" } }), sandbox("sb-test", { features: { testing: true } })];
    expect(eligibleSandboxes(list, required({}, "alpha")).map((s) => s.id)).toEqual(["sb-alpha"]);
    expect(eligibleSandboxes(list, required({ testing: true })).map((s) => s.id)).toEqual(["sb-test"]);
    expect(eligibleSandboxes(list, required())).toEqual([]);
  });

  it("offers a sandbox that is still booting", () => {
    const booting = sandbox("booting-req_1", { running: false, booting: true, features: { status: "booting" } });
    expect(eligibleSandboxes([booting], required()).map((s) => s.id)).toEqual(["booting-req_1"]);
  });

  it("never offers a non-Modal sandbox to the Builder's Modal launch flow", () => {
    const list = [
      sandbox("openshell:device:one", { backend: "openshell", features: { backend: "openshell" } }),
      sandbox("docker-one", { backend: "docker", features: { backend: "docker" } }),
      sandbox("sb-modal"),
    ];
    expect(eligibleSandboxes(list, required()).map((s) => s.id)).toEqual(["sb-modal"]);
  });

  it("ignores settings: memory, ports and the like never filter", () => {
    const list = [sandbox("sb-1", { features: { memory: 1 } })];
    expect(eligibleSandboxes(list, required({ memory: 8, full_clone: true }))).toHaveLength(1);
  });
});

describe("which sandbox is selected", () => {
  const eligible = [sandbox("sb-old"), sandbox("sb-new")];
  const apps = [
    app("older", "2026-11-30T09:00:00+00:00", { requested_sandbox_id: "sb-old" }),
    app("newer", "2026-11-30T11:00:00+00:00", { requested_sandbox_id: "sb-new" }),
  ];

  it("the last used sandbox is that of the newest workspace that has one", () => {
    expect(lastUsedSandboxId(apps)).toBe("sb-new");
    expect(lastUsedSandboxId([app("fresh", "2026-11-30T12:00:00+00:00"), ...apps])).toBe("sb-new");
    expect(lastUsedSandboxId([app("legacy", "2026-11-30T12:00:00+00:00", { sandbox_id: "sb-attached" })])).toBe("sb-attached");
    expect(lastUsedSandboxId([])).toBeNull();
  });

  it("by default preselects the last used sandbox while it is offered, else Launch new sandbox", () => {
    expect(resolveChoice({ mode: "auto" }, eligible, apps)).toBe("sb-new");
    expect(resolveChoice({ mode: "auto" }, [sandbox("sb-old")], apps)).toBeNull();
    expect(resolveChoice({ mode: "auto" }, eligible, [])).toBeNull();
  });

  it("keeps an explicit choice while it is offered", () => {
    expect(resolveChoice({ mode: "existing", sandboxId: "sb-old" }, eligible, apps)).toBe("sb-old");
    expect(resolveChoice({ mode: "new" }, eligible, apps)).toBeNull();
  });

  it("falls back to the default when a filter change excludes the chosen sandbox", () => {
    expect(resolveChoice({ mode: "existing", sandboxId: "sb-gone" }, eligible, apps)).toBe("sb-new");
    expect(resolveChoice({ mode: "existing", sandboxId: "sb-gone" }, [], apps)).toBeNull();
  });
});

describe("the Builder module", () => {
  function setup({ sandboxes = [] as SandboxSummary[], apps = [] as FactoryAppView[], initial = {} as Partial<BuilderState> } = {}) {
    const inventory = { reloadSilently: vi.fn(async () => undefined), snapshot: () => ({ sandboxes, apps }) as never };
    const builder = createBuilder(
      {
        inventory,
        profile: { current: () => "all" },
        defaultRepository: { defaultSelection: () => null },
        notify: vi.fn(),
        confirm: vi.fn(async () => true),
        browser: { setLaunchId: vi.fn() },
        models: createModelCatalog(),
      },
      initial,
    );
    const posted: Record<string, unknown>[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init?: RequestInit) => {
        if (init?.method === "POST") posted.push(JSON.parse(String(init.body)));
        return Response.json({ request_id: "req_1" });
      }),
    );
    return { builder, posted, inventory };
  }

  it("offers the eligible sandboxes for the current draft and preselects the last used one", () => {
    const { builder } = setup({
      sandboxes: [sandbox("sb-1"), sandbox("sb-mobile-less", { features: { vm: false } })],
      apps: [app("a", "2026-11-30T09:00:00+00:00", { requested_sandbox_id: "sb-1" })],
    });
    expect(builder.sandboxSelection()).toMatchObject({ selectedId: "sb-1" });
    expect(builder.sandboxSelection().eligible.map((s) => s.id)).toEqual(["sb-1"]);

    builder.update({ prompt: "x" });
    builder.chooseSandbox(null);
    expect(builder.sandboxSelection().selectedId).toBeNull();
  });

  it("changing a feature that the chosen sandbox lacks moves the selection back to the default", () => {
    const { builder } = setup({ sandboxes: [sandbox("sb-1")] });
    builder.chooseSandbox("sb-1");
    expect(builder.sandboxSelection().selectedId).toBe("sb-1");

    builder.update({ react_native: true });

    expect(builder.sandboxSelection()).toMatchObject({ selectedId: null, eligible: [] });
  });

  it("launches on the chosen sandbox, then returns to the default selection", async () => {
    const { builder, posted } = setup({ sandboxes: [sandbox("sb-1")] });
    builder.update({ prompt: "Build it" });
    builder.chooseSandbox("sb-1");

    await builder.submit();

    expect(posted[0]).toMatchObject({ prompt: "Build it", sandbox_id: "sb-1" });
    expect(builder.snapshot().sandboxChoice).toEqual({ mode: "auto" });
  });

  it("launches a new sandbox by sending no sandbox id", async () => {
    const { builder, posted } = setup({ sandboxes: [sandbox("sb-1")] });
    builder.update({ prompt: "Build it" });
    builder.chooseSandbox(null);

    await builder.submit();

    expect(posted[0]).toMatchObject({ prompt: "Build it", sandbox_id: null });
  });
});
