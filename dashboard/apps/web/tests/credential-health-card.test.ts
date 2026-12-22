import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { CredentialHealthItem, CredentialHealthReport } from "@dashboard/types";
import {
  CredentialHealthCard,
  CredentialHealthView,
  credentialHealthText,
} from "@/components/settings/credential-health-card";

const admin: CredentialHealthItem = {
  group: "Resource Plane",
  label: "RESOURCE_PLANE_ADMIN_TOKEN",
  state: "set",
  ok: true,
  origin: "saved",
  probe: "accepted",
};
const report = (patch: Partial<CredentialHealthReport> = {}): CredentialHealthReport => ({
  probe_run: true,
  needs_attention: 0,
  items: [admin],
  ...patch,
});

type ViewProps = Parameters<typeof CredentialHealthView>[0];

function render(props: Partial<ViewProps> = {}): string {
  return renderToStaticMarkup(
    createElement(CredentialHealthView, { status: "ready", report: report(), onRefresh: () => undefined, ...props }),
  );
}

const buttons = (markup: string) => markup.match(/<button\b/g)?.length ?? 0;

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("the credential health card text (ADR 0227)", () => {
  it.each([
    [{ ...admin, state: "set", origin: "saved", probe: "accepted" }, "Set · saved in Factory Settings · accepted by the Resource Plane"],
    [{ ...admin, state: "set", origin: "environment", probe: "rejected" }, "Set · from the process environment · rejected by the Resource Plane"],
    [{ ...admin, state: "set", origin: "dashboard", probe: "unreachable" }, "Set · delivered by the Factory Dashboard · the Resource Plane could not be reached"],
    [{ ...admin, state: "set", origin: "saved", probe: "not-checked" }, "Set · saved in Factory Settings · not checked: no admin token or Resource Plane domain to call with"],
    [{ ...admin, state: "set", origin: "saved", probe: "not-run" }, "Set · saved in Factory Settings · not checked yet; Refresh checks it"],
    [{ ...admin, state: "unset", origin: null, probe: "not-checked" }, "Unset · not checked: no admin token or Resource Plane domain to call with"],
    [{ ...admin, group: "Factory Host SSH", label: "Factory Host SSH host key", state: "pinned", origin: null, probe: null }, "Pinned"],
    [{ ...admin, state: "unpinned", origin: null, probe: null }, "Not pinned"],
    [{ ...admin, state: "unknown", origin: null, probe: null }, "Unknown"],
    [{ ...admin, state: "set", origin: "derived", probe: null }, "Set · derived from the App Base Domain"],
    [{ ...admin, state: "set", origin: "default", probe: null }, "Set · default"],
  ] as const)("names the state, origin, and probe for %j", (item, expected) => {
    expect(credentialHealthText(item)).toBe(expected);
  });
});

describe("the credential health card view (ADR 0227)", () => {
  it("a fresh panel says it is loading and offers one action, Refresh", () => {
    const markup = render({ status: "idle", report: null });
    expect(markup).toContain("Loading credential status…");
    expect(markup).toContain(">Refresh<");
    expect(buttons(markup)).toBe(1);
  });

  it("lists each credential under its group with its state, origin, and probe", () => {
    const markup = render();
    expect(markup).toContain("Resource Plane");
    expect(markup).toContain("RESOURCE_PLANE_ADMIN_TOKEN");
    expect(markup).toContain("Set · saved in Factory Settings · accepted by the Resource Plane");
    expect(markup).toContain("Nothing needs attention.");
  });

  it("says when the admin token has not been checked on this page", () => {
    const markup = render({
      report: report({ probe_run: false, items: [{ ...admin, probe: "not-run" }] }),
    });
    expect(markup).toContain("not checked yet; Refresh checks it");
    expect(markup).toContain("The admin token has not been checked on this page.");
  });

  it("names the items that need attention", () => {
    const markup = render({
      report: report({
        needs_attention: 2,
        items: [{ ...admin, state: "unset", ok: false, origin: null, probe: "not-checked" }],
      }),
    });
    expect(markup).toContain("2 item(s) need attention.");
  });

  it("a failed read keeps the last status and says so", () => {
    const markup = render({ status: "failed", report: report() });
    expect(markup).toContain('role="alert"');
    expect(markup).toContain("The last status read is shown below.");
    expect(markup).toContain("RESOURCE_PLANE_ADMIN_TOKEN");
  });

  it("a failed read with no status yet asks for another Refresh", () => {
    const markup = render({ status: "failed", report: null });
    expect(markup).toContain("Try Refresh again.");
  });

  it("disables the Refresh control while a refresh runs", () => {
    const markup = render({ status: "refreshing" });
    expect(markup).toContain("Refreshing…");
    expect(markup).toMatch(/<button[^>]*disabled/);
  });

  it("offers no control other than Refresh, in any state", () => {
    for (const status of ["idle", "loading", "ready", "refreshing", "failed"] as const) {
      const markup = render({ status, report: status === "idle" ? null : report() });
      expect(buttons(markup)).toBe(1);
      expect(markup).not.toMatch(/\b(Save|Remove|Reveal|Copy|Import|Replace)\b/);
    }
  });
});

describe("the credential health card container (ADR 0227)", () => {
  it("renders the panel without making any request, because mounting happens only in an effect", () => {
    const fetchMock = vi.fn(async () => Response.json({}));
    vi.stubGlobal("fetch", fetchMock);
    const markup = renderToStaticMarkup(createElement(CredentialHealthCard));
    expect(markup).toContain("Loading credential status…");
    expect(buttons(markup)).toBe(1);
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
