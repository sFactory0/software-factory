import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { ProviderPlanPreview } from "@/components/modals/provider-plan-preview";

describe("ProviderPlanPreview", () => {
  it("renders the OpenShell Provider plan section before the availability read resolves", () => {
    const html = renderToStaticMarkup(<ProviderPlanPreview disabled={false} />);
    expect(html).toContain("Providers for this sandbox");
    expect(html).toContain("Checking Factory Host sign-ins");
    expect(html).toContain("Refresh providers");
  });
});
