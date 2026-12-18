import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { DeployerConsole } from "../components/deployer-console";

describe("DeployerConsole Core Factory Stack copy", () => {
  it("labels the dashboard target as the Core Factory Stack", () => {
    const html = renderToStaticMarkup(<DeployerConsole />);

    expect(html).toContain("Target Core Factory Stack");
    expect(html).toContain("Core Factory Stack");
    expect(html).toContain("Deploy Core Factory Stack");
    expect(html).toContain("Factory Settings → Deployment");
    expect(html).toContain("Latest Core Factory Stack Deployment");
    expect(html).toContain("No Core Factory Stack deployments recorded yet.");
    expect(html).toContain("data-dashboard-header");
    expect(html).not.toContain("Target Production Stack");
    expect(html).not.toContain("Deploy Factory Dashboard");
    expect(html).not.toContain("Latest Dashboard Deployment");
  });
});
