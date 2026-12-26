import { createElement, isValidElement, type ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  DeploymentStackStatusSchema,
  type DeploymentStackRun,
  type DeploymentStackStatus,
} from "@dashboard/types";

const nav = vi.hoisted(() => ({ search: "section=deployment", replace: vi.fn() }));
vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(nav.search),
  useRouter: () => ({ replace: nav.replace, push: vi.fn() }),
}));

import SettingsPage from "@/app/settings/page";
import {
  DEPLOYMENT_STACK_CONFIRM_BUTTON_ID,
  DEPLOYMENT_STACK_DEPLOY_BUTTON_ID,
  DEPLOYMENT_STACK_REFRESH_BUTTON_ID,
  DEPLOYMENT_STACK_RETRY_BUTTON_ID,
  DeploymentStackPanel,
  DeploymentStackSection,
  deploymentStackState,
  type DeploymentStackPanelProps,
} from "@/components/settings/deployment-stack-section";
import { createDashboard } from "@/lib/dashboard";
import {
  DEPLOYMENT_STACK_PATH,
  deployCoreDeploymentStack,
  loadDeploymentStack,
  refreshDeploymentStackRun,
  retryDeploymentStackRun,
} from "@/lib/deployment-stack";
import { renderWithDashboard } from "./support/render";

const checkpoint = (
  patch: Partial<NonNullable<DeploymentStackRun["waiting_checkpoint"]>> = {},
): NonNullable<DeploymentStackRun["waiting_checkpoint"]> => ({
  wait_kind: "build",
  kind: "deployer",
  stack: "core-deployment",
  commit: "1234567890abcdef1234567890abcdef12345678",
  plan: {},
  workflow_file: "images.yml",
  workflow_run_id: 42,
  workflow_run_url: "https://github.com/acme/repo/actions/runs/42",
  workflow_dispatched_at: "2026-12-20T09:00:00Z",
  workflow_ref: "main",
  artifact_components: ["deployment-backend-api", "deployment-backend-worker"],
  artifact_references: [],
  deployment_ids: {},
  deployment_commits: {},
  deployment_states: {},
  backend_verified: false,
  host_verified: false,
  compatibility_verified: false,
  provider_state: "in_progress",
  started_at: "2026-12-20T09:00:00Z",
  updated_at: "2026-12-20T09:05:00Z",
  last_refresh_at: "2026-12-20T09:06:00Z",
  refresh_requested_at: null,
  error: null,
  ...patch,
});

const run = (patch: Partial<DeploymentStackRun> = {}): DeploymentStackRun => ({
  run_id: "run-1",
  status: "ready",
  commit: "1234567890abcdef",
  commit_short: "1234567",
  current_label: "Verified Vercel Deployment Dashboard",
  error: null,
  logs: ["host deployed", "vercel deployed"],
  started_at: "2026-12-16T09:00:00Z",
  updated_at: "2026-12-16T09:05:00Z",
  host_verified: true,
  vercel_verified: true,
  waiting_checkpoint: null,
  ...patch,
});

const status = (patch: Partial<DeploymentStackStatus> = {}): DeploymentStackStatus =>
  DeploymentStackStatusSchema.parse({
    available: true,
    configured: true,
    running_backend_commit: "abcdef1234567890",
    running_backend_fingerprint: "backendfingerprint1234567890",
    running_dashboard_commit: "fedcba0987654321",
    running_dashboard_fingerprint: "dashboardfingerprint1234567890",
    target_commit: "1234567890abcdef",
    active_run: null,
    latest_run: run(),
    blocked_reasons: [],
    ...patch,
  });

function panel(
  value: DeploymentStackStatus | null,
  overrides: Partial<DeploymentStackPanelProps> = {},
) {
  return DeploymentStackPanel({
    status: value,
    loading: value === null,
    loadError: "",
    actionError: "",
    notice: "",
    action: null,
    confirming: false,
    onRequestDeploy: vi.fn(),
    onConfirmDeploy: vi.fn(),
    onCancelDeploy: vi.fn(),
    onRetry: vi.fn(),
    onRefresh: vi.fn(),
    onReload: vi.fn(),
    ...overrides,
  });
}

const html = (tree: ReactElement) => renderToStaticMarkup(tree);
const control = (markup: string, id: string) =>
  markup.match(new RegExp(`<button[^>]*id="${id}"[^>]*>`))?.[0] ?? "";

type Element = ReactElement<Record<string, unknown>>;
function findAll(node: unknown, match: (element: Element) => boolean): Element[] {
  if (Array.isArray(node)) return node.flatMap((child) => findAll(child, match));
  if (!isValidElement<Record<string, unknown>>(node)) return [];
  return [...(match(node) ? [node] : []), ...findAll(node.props.children, match)];
}

function click(tree: ReactElement, id: string) {
  const button = findAll(tree, (element) => element.type === "button" && element.props.id === id)[0];
  if (!button) throw new Error(`No ${id} button.`);
  (button.props.onClick as () => void)();
}

const fetchMock = vi.fn();
const reply = (body: unknown, statusCode = 200) =>
  fetchMock.mockResolvedValueOnce(Response.json(body, { status: statusCode }));
const stubFetch = () => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
};

beforeEach(() => {
  nav.search = "section=deployment";
  nav.replace.mockClear();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("Deployment Stack API contract", () => {
  it("parses status and run shapes and rejects an unknown run status", () => {
    const parsed = DeploymentStackStatusSchema.parse(status());
    expect(parsed.available).toBe(true);
    expect(parsed.latest_run?.status).toBe("ready");
    expect(() =>
      DeploymentStackStatusSchema.parse(status({ latest_run: run({ status: "broken" as never }) })),
    ).toThrow();
    expect(() =>
      DeploymentStackStatusSchema.parse(status({
        latest_run: run({ status: "waiting", waiting_checkpoint: null }),
      })),
    ).toThrow(/waiting_checkpoint/);
  });

  it("loads the status without caching, deploys, retries a partial run, and surfaces detail errors", async () => {
    stubFetch();

    reply(status());
    const loaded = await loadDeploymentStack();
    expect(loaded.configured).toBe(true);
    expect(fetchMock).toHaveBeenLastCalledWith(
      DEPLOYMENT_STACK_PATH,
      expect.objectContaining({ cache: "no-store" }),
    );

    reply(run({ status: "running" }));
    const deployed = await deployCoreDeploymentStack();
    expect(deployed.status).toBe("running");
    expect(fetchMock).toHaveBeenLastCalledWith(
      `${DEPLOYMENT_STACK_PATH}/deploy`,
      expect.objectContaining({ method: "POST", cache: "no-store" }),
    );

    reply(run({ status: "running" }));
    await retryDeploymentStackRun("run/1");
    expect(fetchMock).toHaveBeenLastCalledWith(
      `${DEPLOYMENT_STACK_PATH}/run%2F1/retry`,
      expect.objectContaining({ method: "POST", cache: "no-store" }),
    );

    reply(run({ status: "waiting", waiting_checkpoint: checkpoint() }));
    const refreshed = await refreshDeploymentStackRun("run/1", "build");
    expect(refreshed.waiting_checkpoint?.wait_kind).toBe("build");
    expect(fetchMock).toHaveBeenLastCalledWith(
      `${DEPLOYMENT_STACK_PATH}/run%2F1/refresh`,
      expect.objectContaining({
        method: "POST",
        cache: "no-store",
        body: JSON.stringify({ action: "build" }),
      }),
    );

    reply(run({ status: "running" }));
    await deployCoreDeploymentStack(true);
    expect(fetchMock).toHaveBeenLastCalledWith(
      `${DEPLOYMENT_STACK_PATH}/deploy`,
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ supersede: true }),
      }),
    );

    reply({ detail: "A saved Factory Host connection is required." }, 409);
    await expect(deployCoreDeploymentStack()).rejects.toThrow(
      "A saved Factory Host connection is required.",
    );
  });
});

describe("Deployment Stack panel", () => {
  it("renders running versions, latest run status, and an enabled deploy button", () => {
    const markup = html(panel(status()));
    expect(markup).toContain('id="settings-deployment"');
    expect(markup).toContain('id="settings-deployment-stack"');
    expect(markup).toContain('data-deployment-stack-state="ready"');
    expect(markup).toContain("Running Deployment Backend");
    expect(markup).toContain('title="abcdef1234567890"');
    expect(markup).toContain("abcdef1");
    expect(markup).toContain('title="backendfingerprint1234567890"');
    expect(markup).toContain("Running Deployment Dashboard");
    expect(markup).toContain('title="fedcba0987654321"');
    expect(markup).toContain('title="dashboardfingerprint1234567890"');
    expect(markup).toContain("Target commit");
    expect(markup).toContain('title="1234567890abcdef"');
    expect(markup).toContain("Latest run");
    expect(markup).toContain("Verified Vercel Deployment Dashboard");
    expect(markup).toContain("host deployed");
    expect(markup).toContain("vercel deployed");
    expect(markup).toContain("Host verified");
    expect(markup).toContain("Vercel verified");
    expect(control(markup, DEPLOYMENT_STACK_DEPLOY_BUTTON_ID)).not.toContain('disabled=""');
    expect(markup).toContain("Deploy Core Deployment Stack");
  });

  it("requests confirmation and confirms the upgrade copy", () => {
    const onRequestDeploy = vi.fn();
    const tree = panel(status(), { onRequestDeploy });
    click(tree, DEPLOYMENT_STACK_DEPLOY_BUTTON_ID);
    expect(onRequestDeploy).toHaveBeenCalledOnce();

    const onConfirmDeploy = vi.fn();
    const onCancelDeploy = vi.fn();
    const confirming = panel(status({ latest_run: null }), {
      confirming: true,
      onConfirmDeploy,
      onCancelDeploy,
    });
    const markup = html(confirming);
    expect(markup).toContain('role="dialog"');
    expect(markup).toContain("Deployment Backend");
    expect(markup).toContain("Deployment Dashboard");
    expect(markup).toContain("Deployment Dashboard (Vercel)");
    expect(markup).toContain("one");
    expect(markup).toContain("pinned commit");
    expect(control(markup, DEPLOYMENT_STACK_DEPLOY_BUTTON_ID)).toContain('disabled=""');
    click(confirming, DEPLOYMENT_STACK_CONFIRM_BUTTON_ID);
    expect(onConfirmDeploy).toHaveBeenCalledOnce();
    click(confirming, "settings-deployment-stack-cancel");
    expect(onCancelDeploy).toHaveBeenCalledOnce();
  });

  it("shows unavailable and unconfigured states with the deploy button disabled", () => {
    const unavailable = html(panel(status({ available: false, configured: false })));
    expect(unavailable).toContain('data-deployment-stack-state="unavailable"');
    expect(unavailable).toContain("available only on a Factory Host");
    expect(control(unavailable, DEPLOYMENT_STACK_DEPLOY_BUTTON_ID)).toContain('disabled=""');

    const unconfigured = html(panel(status({ configured: false })));
    expect(unconfigured).toContain('data-deployment-stack-state="unconfigured"');
    expect(unconfigured).toContain("saved Factory Host connection is required");
    expect(unconfigured).toContain("/settings?section=connections#settings-factory-host");
    expect(control(unconfigured, DEPLOYMENT_STACK_DEPLOY_BUTTON_ID)).toContain('disabled=""');
  });

  it("disables deploy while an active run is running and shows its progress", () => {
    const active = run({
      run_id: "run-active",
      status: "running",
      current_label: "Deploying Vercel Deployment Dashboard",
      logs: ["step 1"],
      host_verified: false,
      vercel_verified: false,
    });
    const markup = html(panel(status({ active_run: active, latest_run: null })));
    expect(markup).toContain('data-deployment-stack-state="running"');
    expect(markup).toContain("Active run");
    expect(markup).toContain("Deploying Vercel Deployment Dashboard");
    expect(markup).toContain("step 1");
    expect(markup).toContain("Host not verified");
    expect(markup).toContain("Vercel not verified");
    expect(control(markup, DEPLOYMENT_STACK_DEPLOY_BUTTON_ID)).toContain('disabled=""');
  });

  it("disables deploy when blocked reasons are present", () => {
    const markup = html(panel(status({ blocked_reasons: ["Vercel is not connected", "Dirty checkout"] })));
    expect(markup).toContain("Deployment is blocked");
    expect(markup).toContain("Vercel is not connected");
    expect(markup).toContain("Dirty checkout");
    expect(control(markup, DEPLOYMENT_STACK_DEPLOY_BUTTON_ID)).toContain('disabled=""');
  });

  it("offers retrying the Vercel Dashboard release after a partial run", () => {
    const partial = run({
      status: "partial",
      host_verified: true,
      vercel_verified: false,
      error: "Vercel deployment failed",
      logs: ["host verified"],
    });
    const onRetry = vi.fn();
    const tree = panel(status({ latest_run: partial }), { onRetry });
    const markup = html(tree);
    expect(markup).toContain('data-deployment-stack-state="partial"');
    expect(markup).toContain('id="settings-deployment-stack-retry"');
    expect(markup).toContain("Retry Vercel Deployment Dashboard");
    expect(markup).toContain("Host verified");
    expect(markup).toContain("Vercel not verified");
    expect(markup).toContain("Vercel deployment failed");
    expect(control(markup, DEPLOYMENT_STACK_RETRY_BUTTON_ID)).not.toContain('disabled=""');
    click(tree, DEPLOYMENT_STACK_RETRY_BUTTON_ID);
    expect(onRetry).toHaveBeenCalledOnce();
  });

  it("shows the waiting build checkpoint honestly and exposes Refresh build status", () => {
    const waiting = run({
      status: "waiting",
      host_verified: false,
      vercel_verified: false,
      waiting_checkpoint: checkpoint(),
    });
    const onRefresh = vi.fn();
    const tree = panel(status({ latest_run: waiting }), { onRefresh });
    const markup = html(tree);
    expect(markup).toContain('data-deployment-stack-state="waiting"');
    expect(markup).toContain('data-deployment-stack-waiting-checkpoint="build"');
    expect(markup).toContain("Waiting for GitHub image build");
    expect(markup).toContain("No automatic provider polling");
    expect(markup).toContain("1234567890abcdef1234567890abcdef12345678");
    expect(markup).toContain("#42");
    expect(markup).toContain("in_progress");
    expect(markup).toContain("deployment-backend-api, deployment-backend-worker");
    expect(markup).toContain("Refresh build status");
    expect(control(markup, DEPLOYMENT_STACK_REFRESH_BUTTON_ID)).not.toContain('disabled=""');
    click(tree, DEPLOYMENT_STACK_REFRESH_BUTTON_ID);
    expect(onRefresh).toHaveBeenCalledOnce();
    // The deploy button stays available for an explicit supersede via confirmation.
    expect(control(markup, DEPLOYMENT_STACK_DEPLOY_BUTTON_ID)).not.toContain('disabled=""');
    expect(markup).toContain("supersedes this waiting run");
    const confirming = html(panel(status({ latest_run: waiting }), { confirming: true }));
    expect(confirming).toContain("explicitly supersedes the waiting run");
    expect(control(confirming, DEPLOYMENT_STACK_CONFIRM_BUTTON_ID)).not.toContain('disabled=""');
  });

  it("shows a waiting deployment checkpoint with Refresh deployment status and pending/error states", () => {
    const waiting = run({
      status: "waiting",
      host_verified: true,
      vercel_verified: false,
      waiting_checkpoint: checkpoint({
        wait_kind: "deployment",
        workflow_run_id: null,
        deployment_ids: { deployer: "dpl-deployer-1" },
        deployment_states: { deployer: "BUILDING" },
        provider_state: "BUILDING",
        error: "Vercel refresh failed",
      }),
    });
    const markup = html(panel(status({ latest_run: waiting })));
    expect(markup).toContain('data-deployment-stack-waiting-checkpoint="deployment"');
    expect(markup).toContain("Waiting for Vercel Deployment Dashboard");
    expect(markup).toContain("deployer: dpl-deployer-1");
    expect(markup).toContain("Refresh deployment status");
    expect(markup).toContain("Vercel refresh failed");

    const refreshing = html(panel(status({ latest_run: waiting }), { action: "refresh" }));
    expect(control(refreshing, DEPLOYMENT_STACK_REFRESH_BUTTON_ID)).toContain('disabled=""');
    expect(refreshing).toContain("Refreshing…");

    // A verified host stack leaves no supersede: the deploy and confirm controls stay disabled, with no supersede copy.
    expect(control(markup, DEPLOYMENT_STACK_DEPLOY_BUTTON_ID)).toContain('disabled=""');
    expect(markup).not.toMatch(/supersed/i);
    expect(markup).toContain("new deploy is unavailable until Refresh finishes this run");
    const confirming = html(panel(status({ latest_run: waiting }), { confirming: true }));
    expect(control(confirming, DEPLOYMENT_STACK_CONFIRM_BUTTON_ID)).toContain('disabled=""');
    expect(confirming).not.toMatch(/supersed/i);
  });

  it("offers no supersede when only the saved checkpoint records a verified host stack", () => {
    const waiting = run({
      status: "waiting",
      host_verified: false,
      vercel_verified: false,
      waiting_checkpoint: checkpoint({ wait_kind: "deployment", host_verified: true, workflow_run_id: null }),
    });
    const markup = html(panel(status({ latest_run: waiting })));
    expect(control(markup, DEPLOYMENT_STACK_DEPLOY_BUTTON_ID)).toContain('disabled=""');
    expect(markup).not.toMatch(/supersed/i);
    expect(markup).toContain("new deploy is unavailable until Refresh finishes this run");
  });

  it("shows server error detail and retries a failed initial load", () => {
    const actionError = html(panel(status(), { actionError: "Missing permission to deploy." }));
    expect(actionError).toMatch(/role="alert"[^>]*>Missing permission to deploy\./);

    const onReload = vi.fn();
    const tree = panel(null, { loading: false, loadError: "Backend is unavailable", onReload });
    const markup = html(tree);
    expect(markup).toContain('data-deployment-stack-state="error"');
    expect(markup).toContain("Backend is unavailable");
    click(tree, "settings-deployment-stack-reload");
    expect(onReload).toHaveBeenCalledOnce();
  });

  it("renders the section loading state without an effect before mount data arrives", () => {
    const markup = renderToStaticMarkup(createElement(DeploymentStackSection));
    expect(markup).toContain('id="settings-deployment"');
    expect(markup).toContain("Deployment");
    expect(markup).toContain('data-deployment-stack-state="loading"');
    expect(markup).toContain("Loading Core Deployment Stack status…");
    expect(control(markup, DEPLOYMENT_STACK_DEPLOY_BUTTON_ID)).toContain('disabled=""');
    expect(deploymentStackState(null, true)).toBe("loading");
  });
});

describe("Deployment Settings navigation", () => {
  it("mounts the Deployment section from ?section=deployment within Data", () => {
    nav.search = "section=deployment";
    const markup = renderWithDashboard(createElement(SettingsPage), createDashboard());
    expect(markup).toContain('id="settings-deployment"');
    expect(markup).toContain('id="settings-nav-deployment"');
    expect(markup).toMatch(/id="settings-nav-deployment"[^>]*aria-current="page"/);
    expect(markup).toContain("Data");
    expect(markup).toContain(">Deployment<");
    expect(markup).not.toContain('id="settings-backup-transfer"');
  });
});
