import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { SandboxContextResponseSchema, type SandboxSummary } from "@dashboard/types";

import SandboxesPage from "@/app/sandboxes/page";
import { SandboxContextModal } from "@/components/modals/sandbox-context-modal";
import { SandboxContextView } from "@/components/sandbox-context-view";
import { createDashboard } from "@/lib/dashboard";
import {
  asObject,
  buildSandboxContextPath,
  INITIAL_CONTEXT_LOAD,
  instructionStateView,
  orientationSections,
  readSandboxContext,
  reduceContextLoad,
  supportsSandboxContext,
  workstationRows,
} from "@/lib/sandbox-context";
import { renderWithDashboard } from "./support/render";

const storedDocument = {
  kind: "modal-vm-sandbox",
  label: "Modal VM Sandbox",
  backend: "modal",
  isolation: "vm",
  sandbox_id: "sb-1",
  repository: "acme/app",
  manifest: { version: 1, digest: "sha256:0123" },
  capabilities: ["docker", "t3"],
  access: { github: "available", factory_host: "available" },
  unknown: [],
};

const orientationReport = {
  schema: 1,
  sandbox: { name: "alpha", sandbox_id: "sb-1", app: "alpha-app", profile: "alpha", region: "us-east" },
  launch: { flags: { ENABLE_T3: "1" }, ports: { PORT: "3000" }, resumed_snapshot: false },
  preview: { url: "http://localhost:3000", listening: true },
  repository: {
    target_dir: "/root/software-factory",
    working_directory: "/root/software-factory",
    linked: false,
    inside: true,
    branch: "main",
    commit_short: "4e93062",
    dirty: false,
    version_recorded: true,
    version_file: "/etc/software-factory-version.json",
  },
  python: {
    selected: "/root/software-factory/.venv/bin/python",
    selected_version: "Python 3.12.3",
    selected_source: "nearest Worktree Virtualenv",
    modal: "/root/software-factory/.venv/bin/modal",
    modal_version: "modal client version: 1.7.0",
  },
  credentials: {
    items: [
      { name: "GH_TOKEN", state: "set", source: "process environment" },
      { name: "AGE_PRIVATE_KEY", state: "unset", source: "unset" },
    ],
  },
  persistence: {
    t3_usage: "enabled",
    t3_storage: { path: "/root/.t3-storage", present: true },
    snapshot_resumed: false,
    boundaries: ["A worktree and its .venv live in this sandbox's filesystem."],
  },
  unknowns: ["Credential source metadata is absent."],
};

const response = SandboxContextResponseSchema.parse({
  sandbox_id: "sb-1",
  available: true,
  observed_at: "2026-12-15T10:00:00Z",
  inspected_from: "/root/software-factory",
  workstation: { document: storedDocument, markdown: "## Workstation Context\n\nYou are on a **Modal VM Sandbox**.\n", error: null },
  instructions: [
    { agent: "claude", path: "/etc/claude-code/CLAUDE.md", state: "matches", markdown: "## Workstation Context\n\nClaude copy.\n" },
    { agent: "codex", path: "/etc/codex/config.toml", state: "differs", markdown: "## Older Context\n\nCodex copy.\n" },
  ],
  orientation: { report: orientationReport, error: null },
});

const runningModal: SandboxSummary = { id: "sb-1", name: "Alpha", running: true, profile: "alpha", app_name: "alpha-app" };

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("View context targets and paths", () => {
  it("builds the per-sandbox context path with an encoded profile", () => {
    expect(buildSandboxContextPath("sb 1", "team a")).toBe("/api/sandboxes/sb%201/context?profile=team%20a");
    expect(buildSandboxContextPath("sb-1", null)).toBe("/api/sandboxes/sb-1/context");
  });

  it("offers the viewer for a running Modal or Docker Cloud sandbox, including legacy records without a backend", () => {
    expect(supportsSandboxContext(runningModal)).toBe(true);
    expect(supportsSandboxContext({ ...runningModal, backend: "modal" })).toBe(true);
    expect(supportsSandboxContext({ ...runningModal, backend: "docker" })).toBe(true);
    expect(supportsSandboxContext({ ...runningModal, backend: "openshell" })).toBe(false);
    expect(supportsSandboxContext({ ...runningModal, running: false })).toBe(false);
    expect(supportsSandboxContext({ ...runningModal, booting: true })).toBe(false);
  });

  it("gives each instruction-copy state its own label and tone", () => {
    const views = (["matches", "differs", "no_block", "file_missing", "unknown"] as const).map(instructionStateView);
    expect(new Set(views.map((view) => view.label)).size).toBe(5);
    expect(views.map((view) => view.tone)).toEqual(["ok", "warn", "warn", "muted", "muted"]);
  });
});

describe("View context rows", () => {
  it("reads the stored Workstation Context into readable rows and leaves absent facts out", () => {
    const rows = Object.fromEntries(workstationRows(storedDocument).map((row) => [row.label, row.value]));

    expect(rows).toEqual({
      Kind: "Modal VM Sandbox",
      Backend: "modal / vm",
      "Sandbox ID": "sb-1",
      Repository: "acme/app",
      "Image Manifest": "revision 1 (sha256:0123)",
      CPU: "request unknown, limit unknown",
      Memory: "request unknown, limit unknown",
      Burst: "unknown",
      Capabilities: "docker, t3",
      Access: "factory_host=available, github=available",
    });
    expect(workstationRows(asObject({}))).toEqual([
      { label: "Kind", value: "unknown" },
      { label: "Backend", value: "unknown" },
      { label: "CPU", value: "request unknown, limit unknown" },
      { label: "Memory", value: "request unknown, limit unknown" },
      { label: "Burst", value: "unknown" },
    ]);
  });

  it("shows the launch-time CPU, memory and burst a Modal context reports, and the size a Docker Cloud context reports", () => {
    const modal = Object.fromEntries(
      workstationRows({
        ...storedDocument,
        resources: {
          cpu: { request: 0.125, limit: 6 },
          memory: { request_mib: 128, limit_mib: 12288 },
          burst: "CPU and memory burst elastically from the request up to the hard limit.",
        },
      }).map((row) => [row.label, row.value]),
    );
    expect(modal.CPU).toBe("request 0.125 CPU, limit 6 CPU");
    expect(modal.Memory).toBe("request 128 MiB, limit 12288 MiB");
    expect(modal.Burst).toMatch(/elastically from the request up to the hard limit/);
    expect(modal).not.toHaveProperty("Size");

    const docker = Object.fromEntries(
      workstationRows({
        ...storedDocument,
        resources: {
          size: "medium",
          cpu: { request: "unknown", limit: 4 },
          memory: { request_mib: "unknown", limit_mib: 8192 },
          burst: "unknown",
        },
      }).map((row) => [row.label, row.value]),
    );
    expect(docker.Size).toBe("medium");
    expect(docker.CPU).toBe("request unknown, limit 4 CPU");
    expect(docker.Memory).toBe("request unknown, limit 8192 MiB");
    expect(docker.Burst).toBe("unknown");
  });

  it("groups the orientation report into the sections check-sf reports and names credentials without values", () => {
    const sections = orientationSections(orientationReport);
    const byTitle = Object.fromEntries(sections.map((section) => [section.title, section]));

    expect(sections.map((section) => section.title)).toEqual([
      "Sandbox",
      "Launch",
      "Preview",
      "Repository",
      "Python",
      "Credentials (names and sources only)",
      "Persistence",
      "Unknowns",
    ]);
    expect(byTitle.Repository.rows).toContainEqual({ label: "Branch", value: "main" });
    expect(byTitle.Repository.rows).toContainEqual({ label: "Dirty", value: "no" });
    expect(byTitle.Python.rows).toContainEqual({
      label: "Modal CLI",
      value: "/root/software-factory/.venv/bin/modal (modal client version: 1.7.0)",
    });
    expect(byTitle["Credentials (names and sources only)"].rows).toEqual([
      { label: "GH_TOKEN", value: "set (process environment)" },
      { label: "AGE_PRIVATE_KEY", value: "unset" },
    ]);
    expect(byTitle.Unknowns.notes).toEqual(["Credential source metadata is absent."]);
  });

  it("names every missing report fact as unknown and drops sections with nothing to show", () => {
    const sections = orientationSections({ schema: 1 });
    const titles = sections.map((section) => section.title);

    expect(titles).not.toContain("Credentials (names and sources only)");
    expect(titles).not.toContain("Unknowns");
    expect(sections.find((section) => section.title === "Repository")?.rows).toContainEqual({
      label: "Branch",
      value: "unknown",
    });
  });
});

describe("View context rendering", () => {
  it("renders the stored context, each agent's copy with its state, and the orientation report", () => {
    const html = renderToStaticMarkup(
      createElement(SandboxContextView, { response, onCopy: () => undefined }),
    );

    expect(html).toContain("Workstation Context");
    expect(html).toContain("/etc/factory/workstation.json");
    expect(html).toContain("Modal VM Sandbox");
    expect(html).toContain("Matches the stored context");
    expect(html).toContain("Differs from the stored context");
    expect(html).toContain('aria-label="Copy Context text"');
    expect(html).toContain('aria-label="Copy Claude copy"');
    expect(html).toContain('aria-label="Copy Codex copy"');
    expect(html).toContain("check-sf --context --json, run from /root/software-factory.");
    expect(html).toContain("Copy report JSON");
  });

  it("shows the paths a Docker Cloud sandbox reports and marks an unreadable T3 storage as unknown", () => {
    const docker = SandboxContextResponseSchema.parse({
      ...response,
      inspected_from: "/sandbox/software-factory",
      workstation: {
        ...response.workstation,
        json_path: "/sandbox/.config/software-factory/workstation.json",
        markdown_path: "/sandbox/.config/software-factory/workstation.md",
      },
      orientation: {
        ...response.orientation,
        report: {
          ...orientationReport,
          persistence: {
            ...orientationReport.persistence,
            t3_storage: { path: "/root/.t3-storage", present: null },
          },
        },
      },
    });
    const html = renderToStaticMarkup(createElement(SandboxContextView, { response: docker, onCopy: () => undefined }));

    expect(html).toContain("/sandbox/.config/software-factory/workstation.json");
    expect(html).toContain("/sandbox/.config/software-factory/workstation.md");
    expect(html).not.toContain("/etc/factory/workstation.json");
    expect(html).toContain("/root/.t3-storage (unknown)");
  });

  it("shows a failed orientation report beside the stored context instead of hiding either", () => {
    const failed = SandboxContextResponseSchema.parse({
      ...response,
      orientation: { report: null, error: "check-sf exited with status 1: no launch record" },
    });
    const html = renderToStaticMarkup(createElement(SandboxContextView, { response: failed, onCopy: () => undefined }));

    expect(html).toContain("check-sf exited with status 1: no launch record");
    expect(html).toContain("Modal VM Sandbox");
    expect(html).not.toContain("Copy report JSON");
  });

  it("explains an unavailable sandbox with its reason and no sections", () => {
    const stopped = SandboxContextResponseSchema.parse({ sandbox_id: "sb-1", available: false, reason: "Sandbox is not running." });
    const html = renderToStaticMarkup(createElement(SandboxContextView, { response: stopped, onCopy: () => undefined }));

    expect(html).toContain("Sandbox is not running.");
    expect(html).not.toContain("Workstation Context");
  });

  it("opens a loading viewer for the target and renders nothing without one", () => {
    const html = renderToStaticMarkup(
      createElement(SandboxContextModal, { target: runningModal, onClose: () => undefined, onToast: () => undefined }),
    );
    expect(html).toContain('aria-label="Workstation Context"');
    expect(html).toContain("Reading the sandbox");
    expect(html).toContain("Refresh");

    expect(
      renderToStaticMarkup(createElement(SandboxContextModal, { target: null, onClose: () => undefined, onToast: () => undefined })),
    ).toBe("");
  });

  it("offers View context on each running Modal and Docker Cloud sandbox card and table row, and nowhere else", () => {
    const html = renderWithDashboard(
      createElement(SandboxesPage),
      createDashboard({
        path: "/sandboxes",
        initial: {
          inventory: {
            sandboxes: [
              { id: "sb-m", name: "Modal", running: true, profile: "alpha", app_name: "alpha-app", backend: "modal" },
              { id: "sb-d", name: "Docker", running: true, backend: "docker" },
              { id: "sb-o", name: "OpenShell", running: true, backend: "openshell" },
            ],
          },
        },
      }),
    );

    // The Modal and the Docker Cloud sandboxes each show it on their card and their row; OpenShell shows none.
    expect(html.match(/View context/g)?.length).toBe(4);
  });
});

describe("readSandboxContext", () => {
  it("reads the context for the sandbox's profile without caching and parses it", async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify(response), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);

    const parsed = await readSandboxContext({ id: "sb-1", profile: "alpha" });

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/sandboxes/sb-1/context?profile=alpha",
      expect.objectContaining({ cache: "no-store" }),
    );
    expect(parsed.instructions.map((item) => item.state)).toEqual(["matches", "differs"]);
  });

  it("rejects with the API's message when the read fails, so the viewer can say why", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        new Response(JSON.stringify({ detail: "Could not read the Workstation Context from the sandbox: sandbox terminated" }), {
          status: 502,
        }),
      ),
    );

    await expect(readSandboxContext({ id: "sb-1", profile: null })).rejects.toThrow("sandbox terminated");
  });
});

describe("reduceContextLoad", () => {
  it("opens with no reading and loading, and a failed first read has an error and no reading", () => {
    expect(INITIAL_CONTEXT_LOAD).toEqual({ response: null, loading: true, error: null });
    expect(reduceContextLoad(INITIAL_CONTEXT_LOAD, { type: "failed", message: "not reachable" })).toEqual({
      response: null,
      loading: false,
      error: "not reachable",
    });
  });

  it("keeps the last successful reading when a Refresh fails, and clears the error on the next success", () => {
    const loaded = reduceContextLoad(INITIAL_CONTEXT_LOAD, { type: "loaded", response });
    expect(loaded).toEqual({ response, loading: false, error: null });

    const refreshing = reduceContextLoad(loaded, { type: "started" });
    expect(refreshing).toEqual({ response, loading: true, error: null });

    const failed = reduceContextLoad(refreshing, { type: "failed", message: "sandbox terminated" });
    expect(failed).toEqual({ response, loading: false, error: "sandbox terminated" });

    expect(reduceContextLoad(failed, { type: "loaded", response }).error).toBeNull();
  });
});
