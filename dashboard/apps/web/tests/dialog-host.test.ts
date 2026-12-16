import { createElement } from "react";
import { describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({
  usePathname: () => "/sandboxes",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}));

vi.mock("@/components/modals/fresh-sandbox-modal", () => ({
  FreshSandboxModal: (props: { defaultRepository?: string }) =>
    createElement("p", { "data-default-repository": props.defaultRepository ?? "" }),
}));

import { DialogHost } from "@/components/dialog-host";
import { createDashboard } from "@/lib/dashboard";
import { renderWithDashboard } from "./support/render";

describe("DialogHost", () => {
  it("does not fall back to the cached catalog org when deriving the Launch form default repository", () => {
    const dashboard = createDashboard({
      initial: {
        factorySettings: {
          settings: { default_repository: "cached-owner/software-factory", org: null } as never,
          catalog: { org: "cached-owner", refreshed_at: null, repos: [] },
        },
      },
    });
    const html = renderWithDashboard(
      createElement(DialogHost, null, createElement("div")),
      dashboard,
    );
    expect(html).toContain('data-default-repository="cached-owner/software-factory"');
  });
});
