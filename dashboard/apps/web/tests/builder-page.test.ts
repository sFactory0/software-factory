import { createElement } from "react";
import { describe, expect, it } from "vitest";

import BuilderPage from "@/app/page";
import { createDashboard } from "@/lib/dashboard";
import { initialDraft, type BuilderDraftState } from "@/lib/dashboard/builder/draft";
import { renderWithDashboard } from "./support/render";

const app = (app_id: string, title: string) =>
  ({
    app_id,
    slug: app_id,
    title,
    prompt: "Build it",
    repo: null,
    branch: null,
    model: "gemini-4-hydrogen",
    status: "ready",
    runtime_status: "stopped",
    workspace_ready: true,
  }) as never;

describe("Builder page", () => {
  it("starts in new-app mode and lists the Builder Workspaces from Inventory", () => {
    const html = renderWithDashboard(
      createElement(BuilderPage),
      createDashboard({
        initial: { inventory: { apps: [app("a-1", "Todo App")] } },
      }),
    );
    expect(html).toContain("Todo App");
    expect(html).not.toContain('aria-label="Target branch"');
  });

  it("shows the repository and branch the Builder draft holds, such as the Default Repository", () => {
    const html = renderWithDashboard(
      createElement(BuilderPage),
      createDashboard({
        initial: {
          builder: { draft: { ...initialDraft(), repo: "sFactory0/software-factory", branch: "develop" } },
        },
      }),
    );
    expect(html).toContain("sFactory0/software-factory");
    expect(html).toMatch(/aria-label="Target branch"[^>]*value="develop"|value="develop"[^>]*aria-label="Target branch"/);
  });

  it("calls the launch button Create App in every mode, and shows progress while a launch is being sent", () => {
    const render = (builder: object) =>
      renderWithDashboard(createElement(BuilderPage), createDashboard({ initial: { builder } }));
    const newApp = render({ draft: initialDraft() });
    expect(newApp).toMatch(/id="builder-submit-btn"[\s\S]*Create App/);
    expect(newApp).not.toMatch(/Build App|Open Repo/);
    expect(newApp).toMatch(/id="builder-submit-btn"[^>]*disabled=""/);

    const repo = render({ draft: { ...initialDraft(), repo: "sFactory0/app" } });
    expect(repo).toMatch(/id="builder-submit-btn"[\s\S]*Create App/);
    expect(repo).not.toMatch(/id="builder-submit-btn"[^>]*disabled=""/);

    const sending = render({ draft: { ...initialDraft(), prompt: "go" }, submitting: true });
    expect(sending).toMatch(/id="builder-submit-btn"[\s\S]*Starting\.\.\./);
  });

  it("starts with Grill with Docs checked and Web App unchecked, and shows what the draft holds", () => {
    const checkbox = (html: string, id: string) =>
      html.match(new RegExp(`<input[^>]*id="${id}"[^>]*>`))?.[0] ?? "";
    const render = (draft: BuilderDraftState) =>
      renderWithDashboard(createElement(BuilderPage), createDashboard({ initial: { builder: { draft } } }));

    const fresh = render(initialDraft());
    expect(fresh).toContain("Grill with Docs");
    expect(checkbox(fresh, "builder-grill-checkbox")).toContain('checked=""');
    expect(checkbox(fresh, "builder-webapp-checkbox")).not.toContain('checked=""');

    const flipped = render({ ...initialDraft(), grill_with_docs: false, web_app: true });
    expect(checkbox(flipped, "builder-grill-checkbox")).not.toContain('checked=""');
    expect(checkbox(flipped, "builder-webapp-checkbox")).toContain('checked=""');
  });

  describe("sandbox picker", () => {
    const features = (patch: Record<string, unknown> = {}) => ({
      sandbox_id: "sb-1", t3: true, vm: true, modal: true, sops: true, t3_persist: true, browser: true,
      status: "ready", origin: "sandboxes", ...patch,
    });
    const sandbox = (id: string, patch: Record<string, unknown> = {}) =>
      ({ id, name: `demo-${id}`, running: true, booting: false, workspace_count: 2, features: features({ sandbox_id: id }), ...patch }) as never;
    const render = (initial: object) =>
      renderWithDashboard(createElement(BuilderPage), createDashboard({ initial }));

    it("offers Launch new sandbox beside the running sandboxes that cover the selection", () => {
      const html = render({
        inventory: { sandboxes: [sandbox("sb-1"), sandbox("sb-other", { features: null })] },
      });
      expect(html).toContain('id="builder-sandbox-select"');
      expect(html).toContain("Launch new sandbox");
      expect(html).toContain("demo-sb-1");
      expect(html).not.toContain("demo-sb-other");
      expect(html).not.toContain("Prime");
    });

    it("preselects the sandbox the last workspace used and summarises it read-only", () => {
      const html = render({
        inventory: {
          sandboxes: [sandbox("sb-1")],
          apps: [{ ...(app("a-1", "Todo App") as object), created_at: "2026-11-30T10:00:00+00:00", requested_sandbox_id: "sb-1" }],
        },
      });
      expect(html).toMatch(/<option value="sb-1" selected/);
      expect(html).toContain("2 workspaces share this sandbox");
    });

    it("selects Launch new sandbox, and says why, when no running sandbox covers the selection", () => {
      const html = render({ inventory: { sandboxes: [sandbox("sb-1", { features: features({ vm: false }) })] }, builder: { draft: { ...initialDraft(), react_native: true } } });
      expect(html).toMatch(/<option value="" selected/);
      expect(html).toContain("No running sandbox has the selected features");
    });

    it("lists a sandbox that is still booting so a second prompt can queue behind it", () => {
      const html = render({
        inventory: { sandboxes: [sandbox("booting-req_1", { running: false, booting: true, workspace_count: 1, features: features({ status: "booting" }) })] },
      });
      expect(html).toContain("booting");
    });
  });
});
