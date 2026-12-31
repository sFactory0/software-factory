import { createElement, type ComponentType, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({
  usePathname: () => "/sandboxes",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}));

import { DashboardHost } from "@/components/dashboard-host";
import { useDialogs } from "@/hooks/use-dialogs";
import { createDashboard, type Dashboard } from "@/lib/dashboard";

describe("DashboardHost", () => {
  it("provides the dialog openers to its children and keeps every dialog closed at first", () => {
    function Probe() {
      const dialogs = useDialogs();
      return createElement("p", null, Object.keys(dialogs).sort().join(","));
    }
    const Host = DashboardHost as ComponentType<{ dashboard: Dashboard; children?: ReactNode }>;
    const html = renderToStaticMarkup(createElement(Host, { dashboard: createDashboard() }, createElement(Probe)));
    expect(html).toContain("openFreshLaunch,openHostT3Links,openLaunchFromSnapshot,openSandboxContext,openSnapshot,openSshConnections,openT3Favorites,openT3Links");
    expect(html).not.toContain('role="dialog"');
  });

  it("mounts its children with the shared viewports and renders pending feedback", () => {
    const dashboard = createDashboard({
      path: "/sandboxes",
      initial: {
        feedback: {
          toast: { id: 1, message: "Sandbox sb-1 terminated.", type: "success" },
          confirmation: { title: "Terminate Sandbox", message: "Sure?", destructive: true },
        },
      },
    });
    const Host = DashboardHost as ComponentType<{ dashboard: Dashboard; children?: ReactNode }>;
    const html = renderToStaticMarkup(
      createElement(Host, { dashboard }, createElement("p", null, "page body")),
    );
    expect(html).toContain("page body");
    expect(html).toContain("Sandbox sb-1 terminated.");
    expect(html).toContain("Terminate Sandbox");
  });
});
