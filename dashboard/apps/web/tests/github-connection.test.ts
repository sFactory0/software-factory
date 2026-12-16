import { afterEach, describe, expect, it, vi } from "vitest";
import type { GitHubConnectionView } from "@dashboard/types";
import { createGithubConnection } from "@/lib/dashboard/github-connection";

const view = (state: GitHubConnectionView["state"] = "not_connected", patch: Partial<GitHubConnectionView> = {}): GitHubConnectionView => ({
  configured: state === "connected",
  state,
  connection: {
    state,
    organization: state === "connected" ? "acme" : null,
    app_id: state === "connected" ? "123" : null,
    app_slug: state === "connected" ? "sf-app" : null,
    installation_id: state === "connected" ? "456" : null,
    repository_selection: state === "connected" ? "selected" : null,
    permissions: state === "connected" ? { contents: "write", metadata: "read" } : {},
    repositories_count: state === "connected" ? 4 : null,
    verified_at: state === "connected" ? "2026-12-16T10:00:00Z" : null,
    error: state === "error" ? "Reconnect the GitHub App." : null,
    updated_at: null,
  },
  pending_flow: null,
  pending_cleanup: [],
  error: state === "error" ? "Reconnect the GitHub App." : null,
  settings: [],
  private_key: { key: "github_app_private_key", label: "GitHub App private key", type: "github-app-private-key", secret: true, exportable: false, section: "connections", configured: false, source: null, updated_at: null, hint: null },
  ...patch,
});

const stubFetch = (handler: (url: string, init?: RequestInit) => Response | Promise<Response>) => {
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => handler(url, init));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
};

afterEach(() => vi.unstubAllGlobals());

function setup(confirmAnswer = true) {
  const notify = vi.fn();
  const confirm = vi.fn(async () => confirmAnswer);
  const github = createGithubConnection({ notify, confirm });
  return { github, notify, confirm };
}

describe("GitHub Organization Connection module", () => {
  it("loads the connection view and never keeps the private key value", async () => {
    const fetchMock = stubFetch(() => Response.json(view("connected")));
    const { github } = setup();
    expect(github.snapshot().status).toBe("idle");
    await github.load();
    expect(fetchMock).toHaveBeenCalledWith("/api/github-app", { cache: "no-store" });
    expect(github.snapshot().status).toBe("ready");
    expect(github.snapshot().view?.connection.organization).toBe("acme");
    expect(github.snapshot().view?.private_key).not.toHaveProperty("value");
  });

  it("becomes unavailable when the backend cannot be reached", async () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    stubFetch(() => { throw new TypeError("offline"); });
    const { github } = setup();
    await github.load();
    expect(github.snapshot().status).toBe("unavailable");
  });

  it("starts a manifest flow and stores the GitHub form it returns", async () => {
    const fetchMock = stubFetch(() => Response.json({
      flow_state: "flow-123",
      manifest: { name: "Software Factory (acme)", default_permissions: { contents: "write" } },
      manifest_url: "https://github.com/organizations/acme/settings/apps/new",
      expires_at: "2026-12-16T12:00:00Z",
      callback_url: "https://factory.example.com/api/github-app/connection/callback",
    }));
    const { github } = setup();
    expect(await github.startManifest("organization", " acme ")).toEqual({ ok: true });
    expect(fetchMock).toHaveBeenCalledWith("/api/github-app/connection/manifest", expect.objectContaining({
      method: "POST",
      body: JSON.stringify({ account_type: "organization", organization: "acme" }),
    }));
    expect(github.snapshot().manifestForm).toEqual({
      manifest_url: "https://github.com/organizations/acme/settings/apps/new",
      manifest: { name: "Software Factory (acme)", default_permissions: { contents: "write" } },
      state: "flow-123",
    });
    github.clearManifestForm();
    expect(github.snapshot().manifestForm).toBeNull();
  });

  it("verifies and imports App credentials through their backend actions", async () => {
    const fetchMock = stubFetch((url, init) => {
      if (url === "/api/github-app" && init?.method === "PUT") return Response.json(view("connected"));
      return Response.json(view("connected"));
    });
    const { github, notify } = setup();
    expect(await github.importApp(" 123 ", " 456 ", "-----BEGIN PRIVATE KEY-----\nkey\n-----END PRIVATE KEY-----")).toEqual({ ok: true });
    expect(fetchMock.mock.calls[0][1]?.body).toBe(JSON.stringify({
      app_id: "123", installation_id: "456",
      private_key: "-----BEGIN PRIVATE KEY-----\nkey\n-----END PRIVATE KEY-----",
    }));
    expect(await github.verify()).toEqual({ ok: true });
    expect(fetchMock).toHaveBeenCalledWith("/api/github-app/connection/verify", { cache: "no-store", method: "POST" });
    expect(github.snapshot().view?.state).toBe("connected");
    expect(notify).toHaveBeenCalled();
    expect(JSON.stringify(github.snapshot())).not.toContain("PRIVATE KEY");
  });

  it("asks before removing and reloads the connection after deletion", async () => {
    let removed = false;
    const fetchMock = stubFetch((_url, init) => {
      if (init?.method === "DELETE") {
        removed = true;
        return Response.json({ removed: true });
      }
      return Response.json(view(removed ? "not_connected" : "connected"));
    });
    const { github, confirm } = setup();
    await github.load();
    expect(await github.remove()).toEqual({ ok: true });
    expect(confirm).toHaveBeenCalledWith(expect.objectContaining({ destructive: true }));
    expect(fetchMock).toHaveBeenCalledWith("/api/github-app/connection", { cache: "no-store", method: "DELETE" });
    expect(github.snapshot().view?.state).toBe("not_connected");
  });

  it("does not call the backend when removal is cancelled", async () => {
    const fetchMock = stubFetch(() => Response.json(view("connected")));
    const { github } = setup(false);
    await github.load();
    expect(await github.remove()).toEqual({ ok: false, error: "Cancelled." });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("returns backend errors without throwing", async () => {
    stubFetch(() => Response.json({ detail: "The GitHub App installation is suspended." }, { status: 409 }));
    const { github, notify } = setup();
    expect(await github.verify()).toEqual({ ok: false, error: "The GitHub App installation is suspended." });
    expect(notify).toHaveBeenCalledWith("Verifying the GitHub Organization Connection failed: The GitHub App installation is suspended.", "error");
  });
});
