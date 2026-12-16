import { createElement, isValidElement, type ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { HostConfigItem } from "@dashboard/types";
import { ConnectionsSection } from "@/components/settings/connections-section";
import { DockerConnectionPanel, type DockerConnectionPanelProps } from "@/components/settings/docker-connection-card";
import { filterSettingsSections, resolveSectionFromHash } from "@/components/settings/sections";
import { createDashboard } from "@/lib/dashboard";
import {
  DOCKER_LOGIN_PATH,
  DOCKER_UNAVAILABLE_MESSAGE,
  cancelDockerConnection,
  createDockerConnection,
  disconnectDockerConnection,
  isDockerImageRepository,
  loadDockerConnection,
  pollDockerConnection,
  startDockerConnection,
  type DockerConnectionClient,
} from "@/lib/docker-connection";
import { formatDate } from "@/lib/format";
import { renderWithDashboard } from "./support/render";

const disconnected = { connected: false, account: null, expires_at: null, scope: null };
const connected = { connected: true, account: "octocat", expires_at: "2026-12-15T09:00:00Z", scope: "build" };
const pending = {
  user_code: "ABCD-EFGH",
  verification_uri: "https://login.docker.com/device",
  verification_uri_complete: "https://login.docker.com/device?user_code=ABCD-EFGH",
  expires_at: "2026-12-14T12:00:00Z",
  interval: 5,
};
const waiting = { connection: disconnected, pending };
const pollPending = { pending, status: "pending", connected: false, account: null, expires_at: null, scope: null };
const pollConnected = { pending: null, status: "connected", ...connected };

const fetchMock = vi.fn();
const reply = (body: unknown, status = 200) => fetchMock.mockResolvedValueOnce(Response.json(body, { status }));
const stub = () => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
};
afterEach(() => vi.unstubAllGlobals());

/** The panel with the client's own actions, so a click runs exactly what the card wires up. */
function panel(client: DockerConnectionClient, actions: Partial<DockerConnectionPanelProps> = {}) {
  const snapshot = client.snapshot();
  return DockerConnectionPanel({
    view: snapshot.view,
    busy: snapshot.busy,
    error: snapshot.error,
    onSignIn: () => void client.start(),
    onPoll: () => void client.poll(),
    onCancel: () => void client.cancel(),
    onDisconnect: () => void client.disconnect(),
    ...actions,
  });
}

const html = (client: DockerConnectionClient) => renderToStaticMarkup(panel(client));

type Element = ReactElement<Record<string, unknown>>;
function findAll(node: unknown, match: (element: Element) => boolean): Element[] {
  if (Array.isArray(node)) return node.flatMap((child) => findAll(child, match));
  if (!isValidElement<Record<string, unknown>>(node)) return [];
  return [...(match(node) ? [node] : []), ...findAll(node.props.children, match)];
}

/** Click a button by its visible label in the tree the panel returned. */
function click(tree: ReactElement, label: string) {
  const button = findAll(tree, (element) => element.type === "button" && element.props.children === label)[0];
  if (!button) throw new Error(`No ${label} button in the Docker card.`);
  (button.props.onClick as () => void)();
}

describe("Docker connection client", () => {
  it("uses the documented routes with no caching", async () => {
    stub();

    reply({ connection: disconnected, pending: null });
    await loadDockerConnection();
    expect(fetchMock).toHaveBeenLastCalledWith(DOCKER_LOGIN_PATH, { cache: "no-store", signal: undefined });

    reply(waiting);
    expect((await startDockerConnection()).pending?.user_code).toBe("ABCD-EFGH");
    expect(fetchMock).toHaveBeenLastCalledWith(DOCKER_LOGIN_PATH, { cache: "no-store", method: "POST" });

    reply(pollPending);
    expect((await pollDockerConnection()).status).toBe("pending");
    expect(fetchMock).toHaveBeenLastCalledWith(`${DOCKER_LOGIN_PATH}/poll`, { cache: "no-store", method: "POST" });

    reply({ pending: null });
    expect((await cancelDockerConnection()).pending).toBeNull();
    expect(fetchMock).toHaveBeenLastCalledWith(`${DOCKER_LOGIN_PATH}/cancel`, { cache: "no-store", method: "POST" });

    reply({ connection: disconnected });
    expect((await disconnectDockerConnection()).connected).toBe(false);
    expect(fetchMock).toHaveBeenLastCalledWith(DOCKER_LOGIN_PATH, { cache: "no-store", method: "DELETE" });
  });

  it("validates the view and drops a token the server should never return", async () => {
    stub();
    reply({ connection: { ...connected, access_token: "docker-secret-token" }, pending: null });
    const view = await loadDockerConnection();
    expect(view.connection.account).toBe("octocat");
    expect(JSON.stringify(view)).not.toContain("docker-secret-token");

    reply({ connection: { connected: true }, pending: null });
    await expect(loadDockerConnection()).rejects.toThrow();
  });
});

describe("Docker card", () => {
  it("starts from the sign-in button and shows the code Docker returned", async () => {
    stub();
    const client = createDockerConnection();
    reply({ connection: disconnected, pending: null });
    await client.load();
    expect(html(client)).toContain("Sign in with Docker");

    reply(waiting);
    let signIn: Promise<void> | undefined;
    click(
      panel(client, {
        onSignIn: () => {
          signIn = client.start();
        },
      }),
      "Sign in with Docker",
    );
    await signIn;

    expect(fetchMock).toHaveBeenLastCalledWith(DOCKER_LOGIN_PATH, { cache: "no-store", method: "POST" });
    const shown = html(client);
    expect(shown).toContain("ABCD-EFGH");
    expect(shown).toContain(`href="${pending.verification_uri_complete}"`);
    expect(shown).toContain("Open Docker");
    expect(shown).toContain("Waiting for approval…");
    expect(shown).toContain("Cancel");
    expect(shown).not.toContain("Sign in with Docker");
  });

  it("falls back to the plain verification URI when there is no complete link", async () => {
    stub();
    const client = createDockerConnection();
    reply({ connection: disconnected, pending: { ...pending, verification_uri_complete: null } });
    await client.start();
    expect(html(client)).toContain(`href="${pending.verification_uri}"`);
  });

  it("polls a pending flow and shows the account once Docker approves", async () => {
    stub();
    const client = createDockerConnection();
    reply(waiting);
    await client.start();

    reply(pollPending);
    let check: Promise<void> | undefined;
    click(
      panel(client, {
        onPoll: () => {
          check = client.poll();
        },
      }),
      "Check now",
    );
    await check;
    expect(html(client)).toContain("ABCD-EFGH");

    reply(pollConnected);
    await client.poll();
    const shown = html(client);
    expect(shown).toContain("octocat");
    expect(shown).toContain(formatDate(connected.expires_at));
    expect(shown).toContain("Reconnect");
    expect(shown).toContain("Disconnect");
    expect(shown).not.toContain("Waiting for approval…");
    expect(shown).not.toContain("ABCD-EFGH");
  });

  it("cancels a pending flow", async () => {
    stub();
    const client = createDockerConnection();
    reply(waiting);
    await client.start();

    reply({ pending: null });
    let cancel: Promise<void> | undefined;
    click(
      panel(client, {
        onCancel: () => {
          cancel = client.cancel();
        },
      }),
      "Cancel",
    );
    await cancel;

    expect(fetchMock).toHaveBeenLastCalledWith(`${DOCKER_LOGIN_PATH}/cancel`, { cache: "no-store", method: "POST" });
    expect(html(client)).toContain("Sign in with Docker");
    expect(html(client)).not.toContain("ABCD-EFGH");
  });

  it("disconnects a connected account with DELETE", async () => {
    stub();
    const client = createDockerConnection();
    reply({ connection: connected, pending: null });
    await client.load();
    expect(html(client)).toContain("octocat");

    reply({ connection: disconnected });
    let disconnect: Promise<void> | undefined;
    click(
      panel(client, {
        onDisconnect: () => {
          disconnect = client.disconnect();
        },
      }),
      "Disconnect",
    );
    await disconnect;

    expect(fetchMock).toHaveBeenLastCalledWith(DOCKER_LOGIN_PATH, { cache: "no-store", method: "DELETE" });
    expect(html(client)).toContain("Sign in with Docker");
  });

  it("shows fixed text, never the server detail, when Docker is unavailable", async () => {
    stub();
    const client = createDockerConnection();
    reply({ connection: disconnected, pending: null });
    await client.load();

    reply({ detail: "Docker refused the request for token docker-secret-token." }, 503);
    let signIn: Promise<void> | undefined;
    click(
      panel(client, {
        onSignIn: () => {
          signIn = client.start();
        },
      }),
      "Sign in with Docker",
    );
    await signIn;

    const shown = html(client);
    expect(shown).toContain(DOCKER_UNAVAILABLE_MESSAGE);
    expect(shown).not.toContain("docker-secret-token");
    expect(shown).not.toContain("Docker refused the request");
  });
});

describe("Docker connection routing", () => {
  afterEach(() => {
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
    vi.resetModules();
  });

  it.each([
    { dashboard: "hosted", hostOrigin: "https://api.apps.example.com" },
    { dashboard: "local", hostOrigin: "" },
  ])("routes every action through the same-origin proxy on a $dashboard dashboard", async ({ hostOrigin }) => {
    vi.stubEnv("NEXT_PUBLIC_FACTORY_HOST_API_ORIGIN", hostOrigin);
    const calls: Array<{ url: string; init?: RequestInit }> = [];
    const routed = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      calls.push({ url, init });
      if (url === "/api/host-grants") {
        return Response.json({ detail: "This route is not a direct-transfer route." }, { status: 403 });
      }
      if (hostOrigin && !url.startsWith("/")) {
        return Response.json({ detail: "Unexpected direct host request." }, { status: 500 });
      }
      if (url === `${DOCKER_LOGIN_PATH}/poll`) return Response.json(pollPending);
      if (url === `${DOCKER_LOGIN_PATH}/cancel`) return Response.json({ pending: null });
      if (url === DOCKER_LOGIN_PATH) {
        if (init?.method === "POST") return Response.json(waiting);
        if (init?.method === "DELETE") return Response.json({ connection: disconnected });
        return Response.json({ connection: disconnected, pending: null });
      }
      return Response.json({ detail: `Unexpected request to ${url}` }, { status: 404 });
    });
    vi.stubGlobal("fetch", routed);
    vi.resetModules();
    const docker = await import("@/lib/docker-connection");
    const client = docker.createDockerConnection();

    await client.load();
    expect(client.snapshot().error).toBe("");
    await client.start();
    expect(client.snapshot().error).toBe("");
    expect(client.snapshot().view?.pending?.user_code).toBe("ABCD-EFGH");
    await client.poll();
    expect(client.snapshot().error).toBe("");
    await client.cancel();
    expect(client.snapshot().error).toBe("");
    expect(client.snapshot().view?.pending).toBeNull();
    await client.disconnect();
    expect(client.snapshot().error).toBe("");
    expect(client.snapshot().view?.connection.connected).toBe(false);

    expect(calls.map((call) => call.url)).toEqual([
      DOCKER_LOGIN_PATH,
      DOCKER_LOGIN_PATH,
      `${DOCKER_LOGIN_PATH}/poll`,
      `${DOCKER_LOGIN_PATH}/cancel`,
      DOCKER_LOGIN_PATH,
    ]);
    expect(calls.map((call) => call.init?.method ?? "GET")).toEqual([
      "GET",
      "POST",
      "POST",
      "POST",
      "DELETE",
    ]);
    expect(calls.every((call) => call.init?.cache === "no-store")).toBe(true);
  });
});

const dockerRepositoryItem = (value: string | null): HostConfigItem => ({
  key: "docker_image_repository",
  label: "Docker image repository",
  type: "text",
  secret: false,
  exportable: true,
  section: "connections",
  configured: Boolean(value),
  source: value ? "saved" : null,
  updated_at: null,
  value,
});

describe("Docker in Factory Settings", () => {
  it("renders in Connections before the Factory Host and registers its search entry", () => {
    const html = renderWithDashboard(
      createElement(ConnectionsSection),
      createDashboard({ initial: { hostConfig: { status: "ready", credentials: [], settings: [] } } }),
    );
    expect(html).toContain("Docker Cloud Sandboxes use a browser-approved Docker account. The session stays on the Factory Host.");
    expect(html.indexOf('id="settings-docker"')).toBeGreaterThan(-1);
    expect(html.indexOf('id="settings-docker"')).toBeLessThan(html.indexOf('id="settings-factory-host"'));
    expect(resolveSectionFromHash("#settings-docker")).toBe("connections");
    expect(
      filterSettingsSections("docker").flatMap((result) => result.matchingEntries.map((entry) => entry.id)),
    ).toContain("settings-docker");
  });

  it("lets the operator save the public Docker Hub mirror beside the Docker sign-in", () => {
    const html = renderWithDashboard(
      createElement(ConnectionsSection),
      createDashboard({
        initial: {
          hostConfig: {
            status: "ready",
            credentials: [],
            settings: [dockerRepositoryItem("docker.io/example-owner/software-factory-environment")],
          },
        },
      }),
    );
    expect(html).toContain('id="settings-docker-image-repository"');
    expect(html).toContain("Docker image repository");
    expect(html).toContain("docker.io/example-owner/software-factory-environment");
    expect(html).toContain("DOCKERHUB_USERNAME");
    expect(html).toContain("DOCKERHUB_TOKEN");
    expect(html).toContain("docker.io/&lt;account&gt;/software-factory-environment");
  });

  it("uses the standard Connections loading and retry states", () => {
    const html = renderWithDashboard(
      createElement(ConnectionsSection),
      createDashboard({ initial: { hostConfig: { status: "unavailable", credentials: [], settings: [] } } }),
    );
    expect(html).toContain("Docker could not be loaded from the Factory Backend.");
    expect(html).toContain("Try again");
  });

  it("recognizes Docker Hub references and accepts its aliases for the pre-launch notice", () => {
    for (const value of [
      "docker.io/example-owner/software-factory-environment",
      "registry-1.docker.io/example-owner/software-factory-environment",
      "index.docker.io/example-owner/software-factory-environment",
      " docker.io/example-owner/software-factory-environment ",
    ]) {
      expect(isDockerImageRepository(value)).toBe(true);
    }
    for (const value of [
      "",
      "ghcr.io/sfactory0/software-factory-environment",
      "dhi.io/owner/repo",
      "docker.io/owner/repo:tag",
      "docker.io/owner/repo@sha256:abc",
      "docker.io/Owner/repo",
      "docker.io/owner",
    ]) {
      expect(isDockerImageRepository(value)).toBe(false);
    }
  });
});
