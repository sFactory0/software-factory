import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { DeployerConsole, WaitingCheckpointPanel } from "../components/deployer-console";
import { WaitingCheckpointSchema } from "../lib/deploy-types";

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

const buildCheckpoint = WaitingCheckpointSchema.parse({
  wait_kind: "build",
  kind: "dashboard",
  stack: "core-factory",
  commit: "a".repeat(40),
  plan: {},
  workflow_file: "images.yml",
  workflow_run_id: 7,
  workflow_run_url: "https://github.com/acme/repo/actions/runs/7",
  workflow_dispatched_at: "2026-12-20T09:00:00Z",
  artifact_components: ["factory-backend"],
  provider_state: "in_progress",
  started_at: "2026-12-20T09:00:00Z",
  updated_at: "2026-12-20T09:01:00Z",
  last_refresh_at: "2026-12-20T09:02:00Z",
  error: null,
});

describe("Deployment Dashboard waiting checkpoint UI", () => {
  it("shows build checkpoint fields honestly with a kind-scoped Refresh build status button", () => {
    const onClick = vi.fn();
    const html = renderToStaticMarkup(
      <WaitingCheckpointPanel checkpoint={buildCheckpoint} refreshing={false} onRefreshClick={onClick} />,
    );
    expect(html).toContain('data-waiting-checkpoint="build"');
    expect(html).toContain("Waiting for GitHub image build");
    expect(html).toContain("No automatic provider polling");
    expect(html).toContain("a".repeat(40));
    expect(html).toContain("core-factory · dashboard");
    expect(html).toContain("#7");
    expect(html).toContain("in_progress");
    expect(html).toContain("Required artifacts");
    expect(html).toContain("factory-backend");
    expect(html).toContain("Refresh build status");
    expect(html).not.toContain('disabled=""');
  });

  it("shows deployment IDs, pending Refresh state, and checkpoint errors", () => {
    const deployment = WaitingCheckpointSchema.parse({
      ...buildCheckpoint,
      wait_kind: "deployment",
      kind: "dashboard",
      workflow_run_id: null,
      deployment_ids: { dashboard: "dpl-1" },
      deployment_states: { dashboard: "BUILDING" },
      provider_state: "BUILDING",
      error: "Vercel dashboard check failed",
    });
    const idle = renderToStaticMarkup(
      <WaitingCheckpointPanel checkpoint={deployment} refreshing={false} onRefreshClick={vi.fn()} />,
    );
    expect(idle).toContain('data-waiting-checkpoint="deployment"');
    expect(idle).toContain("Refresh deployment status");
    expect(idle).toContain("dashboard: dpl-1");
    expect(idle).toContain("Vercel dashboard check failed");

    const pending = renderToStaticMarkup(
      <WaitingCheckpointPanel checkpoint={deployment} refreshing onRefreshClick={vi.fn()} />,
    );
    expect(pending).toContain("Refreshing…");
    expect(pending).toContain('disabled=""');
  });
});
