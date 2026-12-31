import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { SshConnectionEntry } from "@dashboard/types";

import { SshConnectionsList, SshConnectionsModal } from "@/components/modals/ssh-connections-modal";
import { copyToClipboard } from "@/lib/format";
import {
  buildSandboxSshConnectionDeletePath,
  buildSandboxSshConnectionsPath,
  deleteSshConnection,
  fetchSshConnections,
  generateSshConnection,
} from "@/lib/ssh-connections-api";

const first: SshConnectionEntry = {
  username: "sf-a1b2c3d4",
  host: "modal.host",
  port: 22,
  password: "pw-first-32chars-url-safe-value",
  created_at: "2026-12-31T10:00:00Z",
  command: "ssh sf-a1b2c3d4@modal.host -p 22",
};
const second: SshConnectionEntry = {
  username: "sf-e5f60718",
  host: "modal.host",
  port: 22,
  password: "pw-second-32chars-url-safe-val",
  created_at: "2026-12-31T10:05:00Z",
  command: "ssh sf-e5f60718@modal.host -p 22",
};

const target = { id: "sb-1", name: "Alpha", running: true, profile: "alpha" } as never;

function listMarkup(overrides: Partial<Parameters<typeof SshConnectionsList>[0]> = {}): string {
  return renderToStaticMarkup(
    createElement(SshConnectionsList, {
      connections: [],
      loading: false,
      available: true,
      unavailableReason: null,
      loadError: null,
      busyUsernames: [],
      onDelete: () => {},
      onToast: () => {},
      ...overrides,
    }),
  );
}

afterEach(() => vi.unstubAllGlobals());

describe("SSH Connections BFF API", () => {
  it("builds sandbox-scoped paths with encoded identifiers and never embeds a password", () => {
    expect(buildSandboxSshConnectionsPath("sb / 1")).toBe(
      "/api/sandboxes/sb%20%2F%201/ssh-connections",
    );
    expect(buildSandboxSshConnectionDeletePath("sb-1", first.username)).toBe(
      "/api/sandboxes/sb-1/ssh-connections?username=sf-a1b2c3d4",
    );
    expect(buildSandboxSshConnectionDeletePath("sb-1", first.username)).not.toContain(first.password);
  });

  it("fetches the GET contract with availability, reason, and active connections", async () => {
    const fetchMock = vi.fn().mockImplementation(() =>
      Promise.resolve(
        Response.json({
          sandbox_id: "sb-1",
          available: true,
          reason: null,
          connections: [first, second],
        }),
      ),
    );
    vi.stubGlobal("fetch", fetchMock);
    const parsed = await fetchSshConnections("sb-1");
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/sandboxes/sb-1/ssh-connections",
      expect.objectContaining({ cache: "no-store" }),
    );
    expect(parsed.available).toBe(true);
    expect(parsed.connections.map((c) => c.username)).toEqual([first.username, second.username]);
    expect(parsed.connections[0].command).toBe(first.command);
  });

  it("surfaces unavailable reason and backend error details without logging passwords", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(
        Response.json({
          sandbox_id: "sb-1",
          available: false,
          reason: "Sandbox is not a running Modal sandbox",
          connections: [],
        }),
      )
      .mockResolvedValueOnce(Response.json({ detail: "SSH tunnel unavailable" }, { status: 502 }));
    vi.stubGlobal("fetch", fetchMock);

    const unavailable = await fetchSshConnections("sb-1");
    expect(unavailable.available).toBe(false);
    expect(unavailable.reason).toBe("Sandbox is not a running Modal sandbox");
    await expect(fetchSshConnections("sb-1")).rejects.toThrow("SSH tunnel unavailable");
  });

  it("parses POST creation, DELETE acknowledgement, and rejects malformed entries", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(Response.json(first, { status: 201 }))
      .mockResolvedValueOnce(Response.json({ deleted: true, username: first.username }))
      .mockResolvedValueOnce(Response.json({ ...first, command: undefined }));
    vi.stubGlobal("fetch", fetchMock);

    const created = await generateSshConnection("sb-1");
    expect(created).toEqual(first);
    expect(fetchMock.mock.calls[0]).toEqual([
      "/api/sandboxes/sb-1/ssh-connections",
      { method: "POST" },
    ]);

    const deleted = await deleteSshConnection("sb-1", first.username);
    expect(deleted).toEqual({ deleted: true, username: first.username });
    expect(fetchMock.mock.calls[1]).toEqual([
      "/api/sandboxes/sb-1/ssh-connections?username=sf-a1b2c3d4",
      { method: "DELETE" },
    ]);

    await expect(generateSshConnection("sb-1")).rejects.toThrow();
  });

  it("rejects a 404 on deleting an unknown username", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(Response.json({ detail: "Connection not found" }, { status: 404 })),
    );
    await expect(deleteSshConnection("sb-1", "sf-00000000")).rejects.toThrow("Connection not found");
  });
});

describe("SSH Connections modal and list", () => {
  it("renders the dialog in loading state with Generate disabled and no password leaks", () => {
    const html = renderToStaticMarkup(
      createElement(SshConnectionsModal, { target, onClose: () => {}, onToast: () => {} }),
    );
    expect(html).toContain('role="dialog"');
    expect(html).toContain('aria-modal="true"');
    expect(html).toContain('aria-label="SSH Connections"');
    expect(html).toContain("Loading SSH connections...");
    expect(html).toMatch(/<button[^>]*disabled=""[^>]*>[\s\S]*?>Generate<\/span><\/button>/);
    expect(html).not.toContain(first.password);
  });

  it("shows the unavailable reason and keeps Generate disabled", () => {
    const html = listMarkup({
      available: false,
      unavailableReason: "Only running Modal sandboxes expose SSH connections",
    });
    expect(html).toContain("Only running Modal sandboxes expose SSH connections");
    expect(html).not.toContain("No SSH connections yet");
  });

  it("shows load errors as an alert", () => {
    const html = listMarkup({ loadError: "SSH tunnel unavailable" });
    expect(html).toContain('role="alert"');
    expect(html).toContain("SSH tunnel unavailable");
  });

  it("renders host, port, username, password, command, and copy/delete actions for active connections", () => {
    const html = listMarkup({ connections: [first, second] });
    expect(html).toContain(first.command);
    expect(html).toContain(first.password);
    expect(html).toContain("modal.host:22");
    expect(html).toContain(second.command);
    expect(html).toContain(second.password);
    expect(html.match(/Copy command/g)?.length).toBe(2);
    expect(html.match(/Copy password/g)?.length).toBe(2);
    expect(html.match(/>Delete<\/span><\/button>/g)?.length).toBe(2);
    expect(html).toContain('title="Copy SSH command"');
    expect(html).toContain('title="Copy SSH password"');
    expect(html).toContain(`title="Delete SSH connection ${first.username}"`);
  });

  it("disables actions only for the connection being deleted", () => {
    const html = listMarkup({ connections: [first, second], busyUsernames: [first.username] });
    const firstBlock = html.slice(html.indexOf(first.username), html.indexOf(second.username));
    const secondBlock = html.slice(html.indexOf(second.username));
    expect(firstBlock.match(/disabled=""/g)?.length).toBe(3);
    expect(secondBlock).not.toContain('disabled=""');
  });

  it("walks generate, copy command/password, and delete against mocked BFF responses", async () => {
    const clipboardWriteText = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal("navigator", { clipboard: { writeText: clipboardWriteText } });

    const calls: { url: string; method: string }[] = [];
    let active: SshConnectionEntry[] = [];
    const fetchMock = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      calls.push({ url, method });
      if (method === "GET") {
        return Promise.resolve(
          Response.json({
            sandbox_id: "sb-1",
            available: true,
            reason: null,
            connections: active,
          }),
        );
      }
      if (method === "POST") {
        active = [...active, first];
        return Promise.resolve(Response.json(first, { status: 201 }));
      }
      if (method === "DELETE") {
        active = active.filter((entry) => !url.includes(entry.username));
        return Promise.resolve(Response.json({ deleted: true, username: first.username }));
      }
      return Promise.reject(new Error(`Unexpected ${method}`));
    });
    vi.stubGlobal("fetch", fetchMock);

    // Initial load, generate, refresh after generate.
    const initial = await fetchSshConnections("sb-1");
    expect(initial.connections).toEqual([]);
    expect(listMarkup({ connections: initial.connections })).toContain("No SSH connections yet");

    await generateSshConnection("sb-1");
    const afterGenerate = await fetchSshConnections("sb-1");
    const generatedHtml = listMarkup({ connections: afterGenerate.connections });
    expect(generatedHtml).toContain(first.username);
    expect(generatedHtml).toContain(first.command);
    expect(generatedHtml).toContain(first.password);

    // Copy command and password use the same clipboard helper as the modal buttons.
    expect(await copyToClipboard(first.command)).toBe(true);
    expect(await copyToClipboard(first.password)).toBe(true);
    expect(clipboardWriteText.mock.calls.map(([value]) => value)).toEqual([
      first.command,
      first.password,
    ]);

    // Delete, then refresh; command/password disappear from the rendered list.
    await deleteSshConnection("sb-1", first.username);
    const afterDelete = await fetchSshConnections("sb-1");
    expect(afterDelete.connections).toEqual([]);
    expect(listMarkup({ connections: afterDelete.connections })).not.toContain(first.password);

    expect(calls.map((c) => `${c.method} ${c.url}`)).toEqual([
      "GET /api/sandboxes/sb-1/ssh-connections",
      "POST /api/sandboxes/sb-1/ssh-connections",
      "GET /api/sandboxes/sb-1/ssh-connections",
      "DELETE /api/sandboxes/sb-1/ssh-connections?username=sf-a1b2c3d4",
      "GET /api/sandboxes/sb-1/ssh-connections",
    ]);
    for (const call of calls) expect(call.url).not.toContain(first.password);
  });
});
